#!/bin/bash
# Build and deploy the network-sim ECS service (netsim device simulator + otelcol).
# Idempotent: creates missing ECR repos, SSM scenario parameter, task role and
# Cloud Map service, then registers a new task definition and (re)deploys.
#
# The Observe token is read from the live wire-orchestrator task definition so it
# is never stored in this repo.

set -euo pipefail

REGION=us-west-2
CLUSTER=wire-transfer-cluster
SERVICE=network-sim
NAMESPACE_ID=ns-bifsd74lzxww4nfi
SCENARIO_PARAM=/wire-transfer/network-scenario
TASK_ROLE=wire-transfer-network-sim-task-role
EXEC_ROLE_ARN=arn:aws:iam::384876807807:role/wire-transfer-ecs-execution-role
SUBNETS=subnet-034b7988c63c1e409,subnet-08843f50f13693466
SECURITY_GROUP=sg-095aaddfa854e9094

ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGISTRY="${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com"
DIR="$(cd "$(dirname "$0")/../network-sim" && pwd)"

echo "== ECR repos"
for repo in wire-transfer/network-sim wire-transfer/network-otelcol; do
  aws ecr describe-repositories --region "$REGION" --repository-names "$repo" >/dev/null 2>&1 ||
    aws ecr create-repository --region "$REGION" --repository-name "$repo" >/dev/null
done

echo "== Build and push images"
aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "$REGISTRY" >/dev/null
docker buildx build --platform linux/amd64 -t "${REGISTRY}/wire-transfer/network-sim:latest" --push "${DIR}/netsim" -q
docker buildx build --platform linux/amd64 -t "${REGISTRY}/wire-transfer/network-otelcol:latest" --push "${DIR}/otelcol" -q

echo "== Scenario parameter"
aws ssm get-parameter --region "$REGION" --name "$SCENARIO_PARAM" >/dev/null 2>&1 ||
  aws ssm put-parameter --region "$REGION" --name "$SCENARIO_PARAM" --type String --value auto >/dev/null

echo "== Task role"
if ! aws iam get-role --role-name "$TASK_ROLE" >/dev/null 2>&1; then
  aws iam create-role --role-name "$TASK_ROLE" --assume-role-policy-document '{
    "Version": "2012-10-17",
    "Statement": [{"Effect": "Allow", "Principal": {"Service": "ecs-tasks.amazonaws.com"}, "Action": "sts:AssumeRole"}]
  }' >/dev/null
fi
aws iam put-role-policy --role-name "$TASK_ROLE" --policy-name read-network-scenario --policy-document "{
  \"Version\": \"2012-10-17\",
  \"Statement\": [{\"Effect\": \"Allow\", \"Action\": \"ssm:GetParameter\",
    \"Resource\": \"arn:aws:ssm:${REGION}:${ACCOUNT}:parameter${SCENARIO_PARAM}\"}]
}"
TASK_ROLE_ARN=$(aws iam get-role --role-name "$TASK_ROLE" --query Role.Arn --output text)

echo "== Cloud Map service"
REGISTRY_ARN=$(aws servicediscovery list-services --region "$REGION" \
  --filters "Name=NAMESPACE_ID,Values=${NAMESPACE_ID},Condition=EQ" \
  --query "Services[?Name=='${SERVICE}'].Arn | [0]" --output text)
if [ "$REGISTRY_ARN" = "None" ] || [ -z "$REGISTRY_ARN" ]; then
  REGISTRY_ARN=$(aws servicediscovery create-service --region "$REGION" --name "$SERVICE" \
    --namespace-id "$NAMESPACE_ID" \
    --dns-config "NamespaceId=${NAMESPACE_ID},RoutingPolicy=MULTIVALUE,DnsRecords=[{Type=A,TTL=10}]" \
    --health-check-custom-config FailureThreshold=1 --query Service.Arn --output text)
fi

echo "== Task definition"
OBSERVE_TOKEN=$(aws ecs describe-task-definition --region "$REGION" --task-definition wire-orchestrator \
  --query "taskDefinition.containerDefinitions[0].environment[?name=='OBSERVE_TOKEN'].value | [0]" --output text)
OBSERVE_CUSTOMER_ID=$(aws ecs describe-task-definition --region "$REGION" --task-definition wire-orchestrator \
  --query "taskDefinition.containerDefinitions[0].environment[?name=='OBSERVE_CUSTOMER_ID'].value | [0]" --output text)

TASKDEF=$(jq -n \
  --arg exec "$EXEC_ROLE_ARN" --arg task "$TASK_ROLE_ARN" --arg reg "$REGISTRY" --arg region "$REGION" \
  --arg param "$SCENARIO_PARAM" --arg token "$OBSERVE_TOKEN" --arg cust "$OBSERVE_CUSTOMER_ID" \
  --arg auth "${AUTH_FAILURES_PER_HOUR:-1}" --arg saves "${CONFIG_SAVES_PER_HOUR:-0.125}" \
  --arg flaps "${OOB_FLAPS_PER_HOUR:-0.33}" '
  def logs($p): {logDriver: "awslogs", options: {"awslogs-group": "/ecs/wire-transfer",
    "awslogs-create-group": "true", "awslogs-region": $region, "awslogs-stream-prefix": $p}};
  {
    family: "network-sim",
    networkMode: "awsvpc",
    requiresCompatibilities: ["FARGATE"],
    cpu: "512", memory: "1024",
    executionRoleArn: $exec,
    taskRoleArn: $task,
    containerDefinitions: [
      {
        name: "netsim", image: "\($reg)/wire-transfer/network-sim:latest", essential: true,
        portMappings: [{containerPort: 8080, protocol: "tcp"}],
        environment: [
          {name: "SCENARIO_PARAM", value: $param},
          {name: "AWS_REGION", value: $region},
          {name: "COLLECTOR_HOST", value: "127.0.0.1"},
          {name: "AUTH_FAILURES_PER_HOUR", value: $auth},
          {name: "CONFIG_SAVES_PER_HOUR", value: $saves},
          {name: "OOB_FLAPS_PER_HOUR", value: $flaps}
        ],
        dependsOn: [{containerName: "otelcol", condition: "START"}],
        logConfiguration: logs("network-sim")
      },
      {
        name: "otelcol", image: "\($reg)/wire-transfer/network-otelcol:latest", essential: true,
        environment: [
          {name: "OBSERVE_TOKEN", value: $token},
          {name: "OBSERVE_CUSTOMER_ID", value: $cust},
          {name: "DEPLOYMENT_ENVIRONMENT", value: "banking-demo-prod"},
          {name: "METRICS_EXPORTER", value: "otlphttp/metrics"},
          {name: "LOGS_EXPORTER", value: "otlphttp/logs"},
          {name: "DEBUG_VERBOSITY", value: "basic"}
        ],
        logConfiguration: logs("network-otelcol")
      }
    ]
  }')
TD_ARN=$(aws ecs register-task-definition --region "$REGION" --cli-input-json "$TASKDEF" \
  --query taskDefinition.taskDefinitionArn --output text)
echo "   $TD_ARN"

echo "== Service"
STATUS=$(aws ecs describe-services --region "$REGION" --cluster "$CLUSTER" --services "$SERVICE" \
  --query 'services[0].status' --output text 2>/dev/null || true)
if [ "$STATUS" = "ACTIVE" ]; then
  aws ecs update-service --region "$REGION" --cluster "$CLUSTER" --service "$SERVICE" \
    --task-definition "$TD_ARN" --force-new-deployment >/dev/null
else
  aws ecs create-service --region "$REGION" --cluster "$CLUSTER" --service-name "$SERVICE" \
    --task-definition "$TD_ARN" --desired-count 1 --launch-type FARGATE \
    --network-configuration "awsvpcConfiguration={subnets=[${SUBNETS}],securityGroups=[${SECURITY_GROUP}],assignPublicIp=ENABLED}" \
    --service-registries "registryArn=${REGISTRY_ARN}" >/dev/null
fi
echo "Deployed ${SERVICE}. Scenario: aws ssm put-parameter --overwrite --name ${SCENARIO_PARAM} --value <name>"

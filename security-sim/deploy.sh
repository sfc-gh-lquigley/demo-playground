#!/usr/bin/env bash
# Deploy the dedicated security simulator from a reviewed local configuration.
# Does not fetch or print the Observe token. Set SECRET_ARN after creating the
# secret separately. A new deployment starts in dry-run mode by default.
set -euo pipefail

REGION=${AWS_REGION:-us-west-2}
CLUSTER=security-sim
SERVICE=security-sim
REPOSITORY=demo-playground/security-sim
PARAMETER=/security-sim/scenario
READY_PARAM=/security-sim/routing-verified
LOG_GROUP=/ecs/security-sim
SUBNETS=${SUBNETS:?Set two comma-separated public subnet IDs}
VPC_ID=${VPC_ID:?Set the VPC ID for the subnets}
OBSERVE_CUSTOMER_ID=${OBSERVE_CUSTOMER_ID:?Set Observe customer ID}
DRY_RUN=${DRY_RUN:-true}
SECRET_ARN=${SECRET_ARN:-}
SIGNING_SECRET_ARN=${SIGNING_SECRET_ARN:-}
if [[ "$DRY_RUN" != true && "$DRY_RUN" != false ]]; then
    echo 'DRY_RUN must be true or false' >&2
    exit 2
fi
if [[ "$DRY_RUN" == false && -z "$SECRET_ARN" ]]; then
    echo 'SECRET_ARN is required when DRY_RUN=false' >&2
    exit 2
fi
if [[ ! "$OBSERVE_CUSTOMER_ID" =~ ^[0-9]{12}$ ]]; then
    echo 'OBSERVE_CUSTOMER_ID must be a 12-digit account ID' >&2
    exit 2
fi
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGISTRY="${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com"
HERE="$(cd "$(dirname "$0")" && pwd)"

# Reuse or create an egress-only security group; there is no inbound access to
# this service. A public IP on each task supplies outbound connectivity.
SECURITY_GROUP=$(aws ec2 describe-security-groups --region "$REGION" \
    --filters "Name=vpc-id,Values=${VPC_ID}" 'Name=group-name,Values=security-sim-egress' \
    --query 'SecurityGroups[0].GroupId' --output text)
if [[ "$SECURITY_GROUP" == None ]]; then
    SECURITY_GROUP=$(aws ec2 create-security-group --region "$REGION" \
        --group-name security-sim-egress --description 'Security simulator outbound only' \
        --vpc-id "$VPC_ID" --query GroupId --output text)
fi

aws ecr describe-repositories --region "$REGION" --repository-names "$REPOSITORY" >/dev/null 2>&1 ||
    aws ecr create-repository --region "$REGION" --repository-name "$REPOSITORY" >/dev/null
aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "$REGISTRY" >/dev/null
IMAGE_TAG=$(date -u +%Y%m%d%H%M%S)
docker buildx build --platform linux/amd64 --push \
    -t "${REGISTRY}/${REPOSITORY}:${IMAGE_TAG}" "$HERE"
IMAGE_DIGEST=$(aws ecr describe-images --region "$REGION" --repository-name "$REPOSITORY" \
    --image-ids "imageTag=${IMAGE_TAG}" --query 'imageDetails[0].imageDigest' --output text)
if [[ ! "$IMAGE_DIGEST" =~ ^sha256:[a-f0-9]{64}$ ]]; then
    echo 'Could not verify pushed image digest' >&2
    exit 1
fi

aws ecs describe-clusters --region "$REGION" --clusters "$CLUSTER" \
    --query 'clusters[0].status' --output text | grep -qx ACTIVE ||
    aws ecs create-cluster --region "$REGION" --cluster-name "$CLUSTER" >/dev/null
aws logs describe-log-groups --region "$REGION" --log-group-name-prefix "$LOG_GROUP" \
    --query "logGroups[?logGroupName=='${LOG_GROUP}'].logGroupName" --output text | grep -qx "$LOG_GROUP" ||
    aws logs create-log-group --region "$REGION" --log-group-name "$LOG_GROUP"
aws logs put-retention-policy --region "$REGION" --log-group-name "$LOG_GROUP" --retention-in-days 7
aws ssm get-parameter --region "$REGION" --name "$PARAMETER" >/dev/null 2>&1 ||
    aws ssm put-parameter --region "$REGION" --name "$PARAMETER" --type String --value paused >/dev/null
CURRENT_MODE=$(aws ssm get-parameter --region "$REGION" --name "$PARAMETER" --query Parameter.Value --output text)
if [[ "$CURRENT_MODE" != paused ]]; then
    echo "Refusing to deploy while scenario mode is not paused; pause it first" >&2
    exit 2
fi
aws ssm get-parameter --region "$REGION" --name "$READY_PARAM" >/dev/null 2>&1 ||
    aws ssm put-parameter --region "$REGION" --name "$READY_PARAM" --type String --value false >/dev/null

TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ecs-tasks.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
for ROLE in security-sim-task-role security-sim-execution-role; do
    aws iam get-role --role-name "$ROLE" >/dev/null 2>&1 ||
        aws iam create-role --role-name "$ROLE" --assume-role-policy-document "$TRUST" >/dev/null
done
aws iam attach-role-policy --role-name security-sim-execution-role \
    --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy
aws iam put-role-policy --role-name security-sim-task-role --policy-name read-scenario \
    --policy-document "$(jq -n --arg arn "arn:aws:ssm:${REGION}:${ACCOUNT}:parameter${PARAMETER}" \
    --arg ready "arn:aws:ssm:${REGION}:${ACCOUNT}:parameter${READY_PARAM}" \
    '{Version:"2012-10-17",Statement:[
      {Effect:"Allow",Action:["ssm:GetParameter"],Resource:[$arn,$ready]},
      {Effect:"Allow",Action:["ssm:PutParameter"],Resource:($arn + "/runs/*")}
    ]}')"
aws iam put-role-policy --role-name security-sim-task-role --policy-name read-task-public-ip \
    --policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":"ec2:DescribeNetworkInterfaces","Resource":"*"}]}'
if [[ -n "$SECRET_ARN" ]]; then
    aws iam put-role-policy --role-name security-sim-execution-role --policy-name read-ingest-secret \
        --policy-document "$(jq -n --arg arn "$SECRET_ARN" \
        '{Version:"2012-10-17",Statement:[{Effect:"Allow",Action:["secretsmanager:GetSecretValue"],Resource:$arn}]}')"
fi
if [[ -n "$SIGNING_SECRET_ARN" ]]; then
    aws iam put-role-policy --role-name security-sim-execution-role --policy-name read-bank-signing-key \
        --policy-document "$(jq -n --arg arn "$SIGNING_SECRET_ARN" \
        '{Version:"2012-10-17",Statement:[{Effect:"Allow",Action:["secretsmanager:GetSecretValue"],Resource:$arn}]}')"
fi

# Allow newly created IAM roles and policies to propagate before registration.
sleep 10

TASKDEF=$(jq -n --arg registry "$REGISTRY" --arg repo "$REPOSITORY" --arg digest "$IMAGE_DIGEST" --arg region "$REGION" \
    --arg account "$ACCOUNT" --arg customer "$OBSERVE_CUSTOMER_ID" --arg secret "$SECRET_ARN" --arg signing "$SIGNING_SECRET_ARN" \
    --arg dry "$DRY_RUN" --arg log "$LOG_GROUP" '
    {family:"security-sim",networkMode:"awsvpc",requiresCompatibilities:["FARGATE"],
     cpu:"256",memory:"512",executionRoleArn:"arn:aws:iam::\($account):role/security-sim-execution-role",
     taskRoleArn:"arn:aws:iam::\($account):role/security-sim-task-role",
     containerDefinitions:[{name:"security-sim",essential:true,image:"\($registry)/\($repo)@\($digest)",
       environment:[{name:"AWS_REGION",value:$region},{name:"DRY_RUN",value:$dry},
         {name:"ROUTING_READY_PARAM",value:"/security-sim/routing-verified"},
         {name:"OBSERVE_COLLECT_URL",value:"https://\($customer).collect.observeinc.com/v1/http/security-sim/findings"}],
       secrets:((if $secret == "" then [] else [{name:"OBSERVE_TOKEN",valueFrom:$secret}] end) +
                (if $signing == "" then [] else [{name:"SECURITY_DEMO_SIGNING_KEY",valueFrom:$signing}] end)),
       logConfiguration:{logDriver:"awslogs",options:{"awslogs-group":$log,
          "awslogs-region":$region,"awslogs-stream-prefix":"security-sim"}}}]}')
TASK_ARN=$(aws ecs register-task-definition --region "$REGION" --cli-input-json "$TASKDEF" \
    --query taskDefinition.taskDefinitionArn --output text)
EXISTING=$(aws ecs describe-services --region "$REGION" --cluster "$CLUSTER" --services "$SERVICE" \
    --query 'services[0].status' --output text)
if [[ "$EXISTING" == ACTIVE ]]; then
    aws ecs update-service --region "$REGION" --cluster "$CLUSTER" --service "$SERVICE" \
        --task-definition "$TASK_ARN" --force-new-deployment >/dev/null
else
    aws ecs create-service --region "$REGION" --cluster "$CLUSTER" --service-name "$SERVICE" \
        --task-definition "$TASK_ARN" --launch-type FARGATE --desired-count 1 \
        --network-configuration "awsvpcConfiguration={subnets=[${SUBNETS}],securityGroups=[${SECURITY_GROUP}],assignPublicIp=ENABLED}" >/dev/null
fi
aws ecs wait services-stable --region "$REGION" --cluster "$CLUSTER" --services "$SERVICE"
echo "Service ready: ${CLUSTER}/${SERVICE}, dry_run=${DRY_RUN}; SSM mode remains paused until explicitly enabled."
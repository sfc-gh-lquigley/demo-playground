#!/bin/bash
# Pin each service to a simulated host/region via OTEL_RESOURCE_ATTRIBUTES.
# Registers a new task-definition revision from the live one and redeploys.
# Usage: ./set_host_attributes.sh [service ...]   (default: all)

set -euo pipefail

CLUSTER=wire-transfer-cluster
REGION=us-west-2

ALL=(wire-orchestrator auth-service fraud-service compliance-service account-service
     payment-gateway audit-service notification-service analytics-service mainframe-api)

host_for() {
  case $1 in
    wire-orchestrator|auth-service) echo wt-app-01 ;;
    fraud-service|compliance-service) echo wt-app-02 ;;
    account-service|payment-gateway) echo wt-app-03 ;;
    audit-service|notification-service|analytics-service) echo wt-app-04 ;;
    mainframe-api) echo ZPRD01 ;;
    *) echo "unknown service: $1" >&2; exit 1 ;;
  esac
}

region_for() {
  case $1 in
    wt-app-01|wt-app-02) echo us-west-2 ;;
    *) echo us-east-1 ;;
  esac
}

ip_for() {
  case $1 in
    wt-app-01) echo 10.10.1.11 ;;
    wt-app-02) echo 10.10.1.12 ;;
    wt-app-03) echo 10.20.1.13 ;;
    wt-app-04) echo 10.20.1.14 ;;
    ZPRD01) echo 10.50.0.10 ;;
  esac
}

SERVICES=("$@")
[ ${#SERVICES[@]} -eq 0 ] && SERVICES=("${ALL[@]}")

for SERVICE in "${SERVICES[@]}"; do
  H=$(host_for "$SERVICE")
  IP=$(ip_for "$H")
  if [ "$SERVICE" = "mainframe-api" ]; then
    # Non-OTel: app.py reads HOST_NAME into each log record
    ADD="{\"HOST_NAME\":\"$H\",\"HOST_IP\":\"$IP\"}"
    ATTRS=""
  else
    R=$(region_for "$H")
    ADD="{}"
    ATTRS="host.name=$H,host.id=$H,host.ip=$IP,aws.region=$R,cloud.region=$R,cloud.provider=aws"
  fi

  # Services with the netfault hook read simulated network impact from network-sim
  case "$SERVICE" in
    wire-orchestrator|fraud-service|mainframe-api)
      ADD=$(echo "$ADD" | jq -c '. + {NETSIM_URL: "http://network-sim.wire-transfer.local:8080"}') ;;
  esac

  TD=$(aws ecs describe-services --region $REGION --cluster $CLUSTER --services "$SERVICE" \
    --query 'services[0].taskDefinition' --output text)

  NEW=$(aws ecs describe-task-definition --region $REGION --task-definition "$TD" --query taskDefinition \
    | jq --argjson add "$ADD" --arg attrs "$ATTRS" '
      def setenv($k; $v): (map(select(.name != $k)) + [{name: $k, value: $v}]);
      .containerDefinitions[0].environment |= (
        . as $env
        | ($env | map(select(.name == "OTEL_RESOURCE_ATTRIBUTES")) | .[0].value // "") as $cur
        # Drop any previous host/cloud keys, keep the rest
        | ($cur | split(",") | map(select(. != "" and (test("^(host|aws|cloud)\\.") | not)))) as $keep
        | (if $attrs == "" then . else setenv("OTEL_RESOURCE_ATTRIBUTES"; ($keep + [$attrs] | join(","))) end)
        | reduce ($add | to_entries[]) as $e (.; setenv($e.key; $e.value))
      )
      | {family, taskRoleArn, executionRoleArn, networkMode, containerDefinitions, volumes,
         placementConstraints, requiresCompatibilities, cpu, memory, runtimePlatform}
      | with_entries(select(.value != null))')

  ARN=$(aws ecs register-task-definition --region $REGION --cli-input-json "$NEW" \
    --query 'taskDefinition.taskDefinitionArn' --output text)
  aws ecs update-service --region $REGION --cluster $CLUSTER --service "$SERVICE" \
    --task-definition "$ARN" --force-new-deployment >/dev/null
  echo "$SERVICE -> $H  ($ARN)"
done

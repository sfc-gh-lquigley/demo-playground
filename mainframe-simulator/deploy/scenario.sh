#!/bin/bash
# OPTIONAL manual override of the simulated network. The demo does not need this:
# by default network-sim (in ECS) follows its built-in schedule ("auto"):
#   always            west_chronic  - Direct Connect A marginal optic, no wire-transfer impact
#   02:00-04:00 ET    batch_east    - ledger batch replication saturates Direct Connect B
# Anything other than "auto" replaces the schedule until you set "auto" again.
#
# region_outage_east simulates losing all of us-east-1: network-sim silences the east
# devices and hosts, and the east-region ECS services (hosts wt-app-03 / wt-app-04) are
# scaled to 0 so callers get real connection errors. Any other scenario restores them
# to the desired counts saved when the outage started.
# Usage: ./scenario.sh [auto|normal|west_chronic|batch_east|tor_degraded|wan_degraded_east|wan_degraded_west|unapproved_change|region_outage_east]

set -euo pipefail

REGION=us-west-2
CLUSTER=wire-transfer-cluster
SCENARIOS="auto|normal|west_chronic|batch_east|tor_degraded|wan_degraded_east|wan_degraded_west|unapproved_change|region_outage_east"
EAST_SERVICES=(account-service payment-gateway audit-service notification-service analytics-service)
SAVED_PARAM=/wire-transfer/region-east-desired-counts

case "${1:-}" in
  auto|normal|west_chronic|batch_east|tor_degraded|wan_degraded_east|wan_degraded_west|unapproved_change|region_outage_east) ;;
  *) echo "usage: $0 $SCENARIOS" >&2; exit 1 ;;
esac

saved_counts() {
  aws ssm get-parameter --region $REGION --name $SAVED_PARAM --query Parameter.Value --output text 2>/dev/null || true
}

if [ "$1" = "region_outage_east" ]; then
  if [ -z "$(saved_counts)" ]; then
    COUNTS=$(aws ecs describe-services --region $REGION --cluster $CLUSTER --services "${EAST_SERVICES[@]}" \
      --query 'services[].[serviceName,desiredCount]' --output json | jq -c 'map({(.[0]): .[1]}) | add')
    aws ssm put-parameter --region $REGION --name $SAVED_PARAM --type String --overwrite --value "$COUNTS" >/dev/null
    echo "saved east desired counts: $COUNTS"
  fi
fi

aws ssm put-parameter --region $REGION --name /wire-transfer/network-scenario \
  --type String --overwrite --value "$1" >/dev/null
echo "network scenario -> $1"

if [ "$1" = "region_outage_east" ]; then
  for S in "${EAST_SERVICES[@]}"; do
    aws ecs update-service --region $REGION --cluster $CLUSTER --service "$S" --desired-count 0 >/dev/null
    echo "  $S -> 0 tasks"
  done
else
  COUNTS=$(saved_counts)
  if [ -n "$COUNTS" ]; then
    for S in "${EAST_SERVICES[@]}"; do
      N=$(echo "$COUNTS" | jq -r --arg s "$S" '.[$s] // 1')
      aws ecs update-service --region $REGION --cluster $CLUSTER --service "$S" --desired-count "$N" >/dev/null
      echo "  $S -> $N tasks"
    done
    aws ssm delete-parameter --region $REGION --name $SAVED_PARAM
    echo "east region restored"
  fi
fi

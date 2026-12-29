#!/bin/bash
set -e

REGION="us-west-2"
ACCOUNT_ID="384876807807"
REGISTRY="${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com"

SERVICES=(
  "compliance-service"
  "account-service"
  "mainframe-api"
  "payment-gateway"
  "notification-service"
  "analytics-service"
  "audit-service"
)

for SERVICE in "${SERVICES[@]}"; do
  echo "=========================================="
  echo "Building $SERVICE..."
  echo "=========================================="
  
  cd "services/$SERVICE"
  docker build -t "$SERVICE:latest" .
  docker tag "$SERVICE:latest" "$REGISTRY/wire-transfer/$SERVICE:latest"
  docker push "$REGISTRY/wire-transfer/$SERVICE:latest"
  cd ../..
  
  echo "✓ $SERVICE complete"
done

echo ""
echo "All remaining services built and pushed!"

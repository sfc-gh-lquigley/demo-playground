# AWS Deployment Checklist

## Prerequisites

✅ AWS CLI installed and configured (v2.34.2)
✅ Terraform installed (v1.5.7)
✅ Docker installed
✅ Observe account credentials ready

## Configuration Updated

✅ OTel Collector configured with correct Observe APM headers:
- Traces: `x-observe-target-package: "Tracing"` header
- Separate exporters for traces/logs/metrics
- Endpoint: `https://collect.observeinc.com/v2/otel`

## Deployment Steps

### 1. Set Environment Variables

```bash
export OBSERVE_CUSTOMER_ID=your_customer_id
export OBSERVE_TOKEN=your_token
export AWS_REGION=us-east-1  # or your preferred region
```

### 2. Deploy Infrastructure (Terraform)

```bash
cd infrastructure/terraform

terraform init

terraform plan \
  -var="observe_customer_id=$OBSERVE_CUSTOMER_ID" \
  -var="observe_token=$OBSERVE_TOKEN" \
  -var="aws_region=$AWS_REGION"

terraform apply \
  -var="observe_customer_id=$OBSERVE_CUSTOMER_ID" \
  -var="observe_token=$OBSERVE_TOKEN" \
  -var="aws_region=$AWS_REGION"
```

**Creates:**
- VPC with public/private subnets
- ECS cluster: `wire-transfer-cluster`
- 10 ECR repositories
- MSK Kafka cluster (2 brokers)
- ElastiCache Redis (1 node)
- Security groups, IAM roles, NAT Gateway

**Estimated time:** 15-20 minutes

### 3. Build and Push Docker Images

```bash
cd ../../deploy
./build_and_push.sh
```

**Builds and pushes 10 services:**
- wire-orchestrator (Python)
- auth-service (Node.js)
- fraud-service (Python)
- compliance-service (Go)
- account-service (Java)
- mainframe-api (Python)
- payment-gateway (Python)
- notification-service (Python)
- analytics-service (Python)
- audit-service (Python)

**Estimated time:** 10-15 minutes

### 4. Get Infrastructure Outputs

```bash
cd ../infrastructure/terraform
terraform output -json > outputs.json

# Extract key values
KAFKA_BROKERS=$(terraform output -raw msk_bootstrap_brokers)
REDIS_ENDPOINT=$(terraform output -raw redis_endpoint)
```

### 5. Create ECS Task Definitions

For each service, create a JSON file in `task-definitions/` directory.

**Key configuration:**
- Include OTel collector sidecar with updated config
- Set environment variables (KAFKA_BROKERS, REDIS_ENDPOINT, etc.)
- Configure CloudWatch logging

### 6. Register Task Definitions

```bash
cd ../../task-definitions
for service in wire-orchestrator auth-service fraud-service compliance-service account-service mainframe-api payment-gateway notification-service analytics-service audit-service; do
  aws ecs register-task-definition --cli-input-json file://${service}.json
done
```

### 7. Create ECS Services

```bash
aws ecs create-service \
  --cluster wire-transfer-cluster \
  --service-name wire-orchestrator \
  --task-definition wire-orchestrator:1 \
  --desired-count 1 \
  --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[SUBNET_ID],securityGroups=[SG_ID]}"

# Repeat for all 10 services
```

### 8. Deploy Traffic Generator

**Option A: ECS Scheduled Task**
- Create task definition for traffic-generator
- Create EventBridge rule (every 1 minute)
- Target: wire-orchestrator service

**Option B: Lambda**
- Package traffic-generator as Lambda
- Create EventBridge schedule
- Configure to call wire-orchestrator endpoint

### 9. Verify Deployment

```bash
# Check service status
aws ecs list-services --cluster wire-transfer-cluster

# Check task status
aws ecs list-tasks --cluster wire-transfer-cluster

# View logs
aws logs tail /ecs/wire-transfer/wire-orchestrator --follow
```

### 10. Verify in Observe

1. Go to Observe account
2. Navigate to APM Explorer
3. Filter: `service.namespace = "wire-transfer"`
4. Should see service map with all 10 services
5. Click into traces to see distributed tracing
6. Check logs have trace_id correlation

## Estimated Total Deployment Time

- Infrastructure: 15-20 min
- Docker builds/push: 10-15 min
- ECS setup: 10-15 min
- **Total: 35-50 minutes**

## Estimated Monthly Cost

- ECS Fargate (10 services): ~$150
- MSK (2 brokers): ~$100
- Redis: ~$15
- Data transfer: ~$20
- **Total: ~$285/month**

## Cleanup

```bash
# Delete ECS services
aws ecs delete-service --cluster wire-transfer-cluster --service wire-orchestrator --force
# Repeat for all services

# Destroy infrastructure
cd infrastructure/terraform
terraform destroy \
  -var="observe_customer_id=$OBSERVE_CUSTOMER_ID" \
  -var="observe_token=$OBSERVE_TOKEN"
```

## Troubleshooting

**Traces not appearing in APM?**
- Verify OTel collector has `x-observe-target-package: "Tracing"` header
- Check collector logs for export errors
- Verify `OBSERVE_CUSTOMER_ID` and `OBSERVE_TOKEN` are correct

**Services failing to start?**
- Check CloudWatch logs: `/ecs/wire-transfer/<service-name>`
- Verify security groups allow inter-service communication
- Check IAM execution role has ECR pull permissions

**Can't connect to Kafka/Redis?**
- Verify services are in same VPC
- Check security group rules
- Verify MSK/Redis endpoints are correct

## Next Steps After Deployment

1. Access wire-orchestrator via ALB (if created)
2. Start traffic generator
3. View real-time traces in Observe APM
4. Demo mainframe log correlation
5. Show failure scenarios (fraud, timeout, etc.)

---

**Repository**: https://github.com/sfc-gh-lquigley/mainframe-simulator
**Latest commit**: da17988 (OTel APM fix)

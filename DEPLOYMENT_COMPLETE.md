# Wells Fargo Wire Transfer Demo - Deployment Summary

## ✅ Infrastructure Deployed

### AWS Resources Created
- **ECS Cluster**: `wire-transfer-cluster` (ACTIVE)
- **VPC**: Using existing `observe-demo-cluster-vpc` (vpc-05a63447b0091c079)
- **Subnets**: 
  - subnet-034b7988c63c1e409 (us-west-2a)
  - subnet-08843f50f13693466 (us-west-2b)
- **Security Group**: sg-095aaddfa854e9094
- **Redis (ElastiCache)**: wire-transfer-redis.1fzi44.0001.usw2.cache.amazonaws.com:6379
- **MSK (Kafka)**: 
  - b-1.wiretransferkafka.3elzk7.c3.kafka.us-west-2.amazonaws.com:9094
  - b-2.wiretransferkafka.3elzk7.c3.kafka.us-west-2.amazonaws.com:9094

### ECR Repositories & Docker Images
All 9 services built and pushed to ECR:
1. ✅ wire-orchestrator (Python)
2. ✅ auth-service (Node.js)
3. ✅ fraud-service (Python)
4. ✅ compliance-service (Go)
5. ✅ mainframe-api (Python)
6. ✅ payment-gateway (Python)
7. ✅ notification-service (Python)
8. ✅ analytics-service (Python)
9. ✅ audit-service (Python)

*Note: account-service (Java) was skipped due to long Maven build time*

### ECS Task Definitions Created
- ✅ wire-orchestrator:1
- ✅ auth-service:1
- ✅ fraud-service:1
- ⏳ Remaining 6 services need task definitions

## 🚀 Next Steps to Complete Deployment

### 1. Create Remaining Task Definitions
```bash
cd /Users/lquigley/Downloads/postgres-otel-demo/wire-transfer-demo/deploy
# Create task definitions for:
# - compliance-service
# - mainframe-api
# - payment-gateway
# - notification-service
# - analytics-service
# - audit-service
```

### 2. Create ECS Services
For each service, run:
```bash
aws ecs create-service \
  --cluster wire-transfer-cluster \
  --service-name <SERVICE_NAME> \
  --task-definition <SERVICE_NAME>:1 \
  --desired-count 1 \
  --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={
    subnets=[subnet-034b7988c63c1e409,subnet-08843f50f13693466],
    securityGroups=[sg-095aaddfa854e9094],
    assignPublicIp=ENABLED
  }" \
  --region us-west-2
```

### 3. Deploy Traffic Generator
```bash
# Build and deploy traffic-generator container
cd traffic-generator
docker build -t traffic-generator .
# Push to ECR and create ECS task
```

### 4. Verify in Observe
1. Log into Observe: https://observe.observeinc.com
2. Navigate to APM Explorer
3. Look for traces from services:
   - Service namespace: `wellsfargo-wire-transfer`
   - Environment: `demo-prod`
4. Query for wire transfer transactions:
   ```
   trace.attributes:wire_transfer_id
   ```

## 🔧 Key Configuration

### Environment Variables Set
- `SERVICE_NAME`: Service identifier
- `REDIS_HOST`: wire-transfer-redis.1fzi44.0001.usw2.cache.amazonaws.com:6379
- `KAFKA_BROKERS`: MSK bootstrap brokers
- `OTEL_EXPORTER_OTLP_ENDPOINT`: https://collect.observeinc.com/v2/otel
- `OBSERVE_CUSTOMER_ID`: 146268791759
- `OBSERVE_TOKEN`: supply from an approved secret store; never commit its value

### OTel Configuration
- **Traces**: Sent directly to Observe with `x-observe-target-package: "Tracing"` header
- **Service Namespace**: `wellsfargo-wire-transfer`
- **Deployment Environment**: `demo-prod`
- **Log-Trace Correlation**: 
  - Modern services: Automatic `trace_id` injection
  - Mainframe: Business transaction ID (WTX-YYYYMMDD-RANDOM6)

## 📊 Demo Features

### Realistic Failure Scenarios
- MFA timeout: 5%
- Fraud detection: 10%
- OFAC match: 3%
- Mainframe timeout: 2%
- DB2 deadlock: 1%
- SWIFT timeout: 5%
- Kafka failure: 1%

### Traffic Patterns
- 10-50 TPS (configurable)
- Peak hours: 9am-5pm ET
- Multiple customer profiles
- Various wire transfer amounts

## 🔗 Repository
https://github.com/sfc-gh-lquigley/mainframe-simulator

## 📝 Notes
- MSK cluster creation took ~15-20 minutes
- Used existing VPC to avoid account VPC limit
- OTel Collector configured for direct Observe export
- All services use CloudWatch Logs with `/ecs/wire-transfer` log group

# Wire Transfer Demo - Current Status & Next Steps

## ✅ What's Deployed (as of July 28, 2026 6:30pm ET)

### Infrastructure
- **ECS Cluster**: wire-transfer-cluster (ACTIVE)
- **Redis**: wire-transfer-redis.1fzi44.0001.usw2.cache.amazonaws.com:6379 (ACTIVE)
- **MSK Kafka**: b-1/b-2.wiretransferkafka.3elzk7.c3.kafka.us-west-2.amazonaws.com:9094 (ACTIVE)
- **AWS Cloud Map Namespace**: wire-transfer.local (ns-bifsd74lzxww4nfi)
- **CloudWatch Logs**: /ecs/wire-transfer (permissions fixed)

### Services Deployed (9/9)
All services have ECS task definitions and services created, currently deploying:
1. wire-orchestrator (port 8000)
2. auth-service (port 8001)
3. fraud-service (port 8002)
4. compliance-service (port 8003)
5. mainframe-api (port 8005)
6. payment-gateway (port 8006)
7. notification-service (port 8007)
8. analytics-service (port 8008)
9. audit-service (port 8009)

## ⚠️ Current Issues

### 1. Services Can't Communicate
**Problem**: Services are isolated - no service discovery configured
**Status**: AWS Cloud Map namespace created but not integrated with ECS services
**Solution Needed**: Re-create ECS services with service discovery configuration

### 2. No Traffic Generator
**Problem**: No way to trigger wire transfer requests
**Status (July 2026 snapshot)**: Code exists at `mainframe-simulator/traffic-generator/` but was not yet deployed at the time
**Solution Needed**: Build Docker image and deploy as ECS task

### 3. Initial Deployment Had IAM Issue
**Problem**: ECS execution role couldn't create CloudWatch log groups
**Status**: ✅ FIXED - Added CloudWatchLogsFullAccess policy
**Action**: Services are redeploying now

## 🚀 Next Steps (In Order)

### Step 1: Verify Services Are Running
```bash
# Wait 2-3 minutes, then check
aws ecs describe-services \
  --cluster wire-transfer-cluster \
  --services wire-orchestrator auth-service fraud-service \
  --region us-west-2 \
  --query 'services[*].[serviceName,runningCount,desiredCount]' \
  --output table

# Check logs for any errors
aws logs tail /ecs/wire-transfer/wire-orchestrator --follow --region us-west-2
```

### Step 2: Integrate Service Discovery
Each service needs to be updated to use Cloud Map. This requires:

**Option A: Update Task Definitions with Service Registry (Recommended)**
```bash
# For each service, add service registry ARN when creating/updating the service
aws ecs update-service \
  --cluster wire-transfer-cluster \
  --service wire-orchestrator \
  --service-registries "registryArn=arn:aws:servicediscovery:us-west-2:384876807807:service/srv-xxx" \
  --region us-west-2
```

**Option B: Use Application Load Balancer**
- Create ALB with target groups for each service
- Services can call each other via ALB DNS

**Option C: Hardcode Private IPs (Quick Test)**
- Get task private IPs
- Update environment variables with service endpoints

### Step 3: Deploy Traffic Generator
```bash
cd demo-playground/mainframe-simulator/traffic-generator

# Build and push Docker image
docker build -t traffic-generator .
docker tag traffic-generator:latest 384876807807.dkr.ecr.us-west-2.amazonaws.com/wire-transfer/traffic-generator:latest
docker push 384876807807.dkr.ecr.us-west-2.amazonaws.com/wire-transfer/traffic-generator:latest

# Create task definition
aws ecs register-task-definition \
  --family traffic-generator \
  --network-mode awsvpc \
  --requires-compatibilities FARGATE \
  --cpu 256 \
  --memory 512 \
  --execution-role-arn arn:aws:iam::384876807807:role/wire-transfer-ecs-execution-role \
  --container-definitions '[{
    "name":"traffic-generator",
    "image":"384876807807.dkr.ecr.us-west-2.amazonaws.com/wire-transfer/traffic-generator:latest",
    "environment":[
      {"name":"WIRE_ORCHESTRATOR_URL","value":"http://wire-orchestrator.wire-transfer.local:8000"},
      {"name":"TARGET_TPS","value":"10"}
    ],
    "logConfiguration":{
      "logDriver":"awslogs",
      "options":{
        "awslogs-group":"/ecs/wire-transfer",
        "awslogs-region":"us-west-2",
        "awslogs-stream-prefix":"traffic-generator",
        "awslogs-create-group":"true"
      }
    }
  }]' \
  --region us-west-2

# Run as ECS task (not a service, just run once)
aws ecs run-task \
  --cluster wire-transfer-cluster \
  --task-definition traffic-generator:1 \
  --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[subnet-034b7988c63c1e409],securityGroups=[sg-095aaddfa854e9094],assignPublicIp=ENABLED}" \
  --region us-west-2
```

### Step 4: Fix Service Discovery Integration

**The Right Way** (requires recreating services):
1. Create Cloud Map service for each microservice
2. Delete existing ECS services
3. Recreate with `--service-registries` parameter

**Quick Script**:
```bash
NAMESPACE_ID="ns-bifsd74lzxww4nfi"

# Create Cloud Map service registry for wire-orchestrator
aws servicediscovery create-service \
  --name wire-orchestrator \
  --namespace-id ${NAMESPACE_ID} \
  --dns-config "NamespaceId=${NAMESPACE_ID},DnsRecords=[{Type=A,TTL=10}]" \
  --health-check-custom-config FailureThreshold=1 \
  --region us-west-2

# Get the service registry ARN
REGISTRY_ARN=$(aws servicediscovery list-services \
  --filters Name=NAMESPACE_ID,Values=${NAMESPACE_ID},Condition=EQ \
  --region us-west-2 \
  --query 'Services[?Name==`wire-orchestrator`].Arn' \
  --output text)

# Delete and recreate ECS service with service discovery
aws ecs delete-service --cluster wire-transfer-cluster --service wire-orchestrator --force --region us-west-2
sleep 10
aws ecs create-service \
  --cluster wire-transfer-cluster \
  --service-name wire-orchestrator \
  --task-definition wire-orchestrator:1 \
  --desired-count 1 \
  --launch-type FARGATE \
  --service-registries "registryArn=${REGISTRY_ARN}" \
  --network-configuration "awsvpcConfiguration={subnets=[subnet-034b7988c63c1e409,subnet-08843f50f13693466],securityGroups=[sg-095aaddfa854e9094],assignPublicIp=ENABLED}" \
  --region us-west-2

# Repeat for all 9 services...
```

## 🔍 Debugging Commands

```bash
# Check service health
aws ecs describe-services --cluster wire-transfer-cluster --services wire-orchestrator --region us-west-2 | jq '.services[0].events[0:5]'

# Get task private IP
aws ecs list-tasks --cluster wire-transfer-cluster --service-name wire-orchestrator --region us-west-2
aws ecs describe-tasks --cluster wire-transfer-cluster --tasks <TASK_ARN> --region us-west-2 --query 'tasks[0].attachments[0].details[?name==`privateIPv4Address`].value' --output text

# View logs
aws logs tail /ecs/wire-transfer --follow --region us-west-2 --filter-pattern "ERROR"

# Test service connectivity (exec into a task)
aws ecs execute-command \
  --cluster wire-transfer-cluster \
  --task <TASK_ID> \
  --container wire-orchestrator \
  --interactive \
  --command "/bin/sh"
```

## 📊 Expected Observe Data

Once traffic is flowing, you should see in Observe APM:
- **Service Name**: wire-orchestrator, auth-service, fraud-service, etc.
- **Service Namespace**: wellsfargo-wire-transfer
- **Environment**: demo-prod
- **Traces**: Complete transaction flows from orchestrator → auth → fraud → compliance → mainframe
- **Logs**: Correlated by trace_id for modern services, wire_transfer_id for mainframe
- **Metrics**: Request rates, error rates, latency percentiles

## 🎯 Success Criteria

✅ All 9 services running (runningCount = desiredCount)
✅ Services can reach each other (test with curl from one task to another)
✅ Traffic generator sending requests successfully
✅ Traces appearing in Observe APM with full transaction flow
✅ Mainframe logs showing up with business transaction IDs
✅ Realistic failure scenarios triggering (MFA timeout, fraud detection, etc.)

#!/bin/bash
set -e

REGION="us-west-2"
REDIS_ENDPOINT="wire-transfer-redis.1fzi44.0001.usw2.cache.amazonaws.com:6379"
KAFKA_BROKERS="b-1.wiretransferkafka.3elzk7.c3.kafka.us-west-2.amazonaws.com:9094,b-2.wiretransferkafka.3elzk7.c3.kafka.us-west-2.amazonaws.com:9094"
OTEL_ENDPOINT="https://collect.observeinc.com/v2/otel"
OBSERVE_CUSTOMER_ID="146268791759"
: "${OBSERVE_TOKEN:?Set OBSERVE_TOKEN from an approved secret store before deployment}"
ACCOUNT_ID="384876807807"
EXECUTION_ROLE_ARN="arn:aws:iam::${ACCOUNT_ID}:role/wire-transfer-ecs-execution-role"

echo "Creating ECS task definitions..."

# wire-orchestrator
SERVICE="wire-orchestrator"
PORT=8000
echo "Creating $SERVICE..."
aws ecs register-task-definition --region ${REGION} --family ${SERVICE} \
  --network-mode awsvpc --requires-compatibilities FARGATE --cpu 256 --memory 512 \
  --execution-role-arn ${EXECUTION_ROLE_ARN} \
  --container-definitions "[{
    \"name\":\"${SERVICE}\",
    \"image\":\"${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com/wire-transfer/${SERVICE}:latest\",
    \"cpu\":256,\"memory\":512,\"essential\":true,
    \"portMappings\":[{\"containerPort\":${PORT},\"protocol\":\"tcp\"}],
    \"environment\":[
      {\"name\":\"SERVICE_NAME\",\"value\":\"${SERVICE}\"},
      {\"name\":\"REDIS_HOST\",\"value\":\"${REDIS_ENDPOINT}\"},
      {\"name\":\"KAFKA_BROKERS\",\"value\":\"${KAFKA_BROKERS}\"},
      {\"name\":\"OTEL_EXPORTER_OTLP_ENDPOINT\",\"value\":\"${OTEL_ENDPOINT}\"},
      {\"name\":\"OBSERVE_CUSTOMER_ID\",\"value\":\"${OBSERVE_CUSTOMER_ID}\"},
      {\"name\":\"OBSERVE_TOKEN\",\"value\":\"${OBSERVE_TOKEN}\"}
    ],
    \"logConfiguration\":{
      \"logDriver\":\"awslogs\",
      \"options\":{
        \"awslogs-group\":\"/ecs/wire-transfer\",
        \"awslogs-region\":\"${REGION}\",
        \"awslogs-stream-prefix\":\"${SERVICE}\",
        \"awslogs-create-group\":\"true\"
      }
    }
  }]" --query 'taskDefinition.taskDefinitionArn' --output text
echo "✓ $SERVICE"

# auth-service
SERVICE="auth-service"
PORT=8001
echo "Creating $SERVICE..."
aws ecs register-task-definition --region ${REGION} --family ${SERVICE} \
  --network-mode awsvpc --requires-compatibilities FARGATE --cpu 256 --memory 512 \
  --execution-role-arn ${EXECUTION_ROLE_ARN} \
  --container-definitions "[{
    \"name\":\"${SERVICE}\",
    \"image\":\"${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com/wire-transfer/${SERVICE}:latest\",
    \"cpu\":256,\"memory\":512,\"essential\":true,
    \"portMappings\":[{\"containerPort\":${PORT},\"protocol\":\"tcp\"}],
    \"environment\":[
      {\"name\":\"SERVICE_NAME\",\"value\":\"${SERVICE}\"},
      {\"name\":\"OTEL_EXPORTER_OTLP_ENDPOINT\",\"value\":\"${OTEL_ENDPOINT}\"}
    ],
    \"logConfiguration\":{
      \"logDriver\":\"awslogs\",
      \"options\":{
        \"awslogs-group\":\"/ecs/wire-transfer\",
        \"awslogs-region\":\"${REGION}\",
        \"awslogs-stream-prefix\":\"${SERVICE}\",
        \"awslogs-create-group\":\"true\"
      }
    }
  }]" --query 'taskDefinition.taskDefinitionArn' --output text
echo "✓ $SERVICE"

# fraud-service
SERVICE="fraud-service"
PORT=8002
echo "Creating $SERVICE..."
aws ecs register-task-definition --region ${REGION} --family ${SERVICE} \
  --network-mode awsvpc --requires-compatibilities FARGATE --cpu 256 --memory 512 \
  --execution-role-arn ${EXECUTION_ROLE_ARN} \
  --container-definitions "[{
    \"name\":\"${SERVICE}\",
    \"image\":\"${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com/wire-transfer/${SERVICE}:latest\",
    \"cpu\":256,\"memory\":512,\"essential\":true,
    \"portMappings\":[{\"containerPort\":${PORT},\"protocol\":\"tcp\"}],
    \"environment\":[
      {\"name\":\"SERVICE_NAME\",\"value\":\"${SERVICE}\"},
      {\"name\":\"OTEL_EXPORTER_OTLP_ENDPOINT\",\"value\":\"${OTEL_ENDPOINT}\"}
    ],
    \"logConfiguration\":{
      \"logDriver\":\"awslogs\",
      \"options\":{
        \"awslogs-group\":\"/ecs/wire-transfer\",
        \"awslogs-region\":\"${REGION}\",
        \"awslogs-stream-prefix\":\"${SERVICE}\",
        \"awslogs-create-group\":\"true\"
      }
    }
  }]" --query 'taskDefinition.taskDefinitionArn' --output text
echo "✓ $SERVICE"

echo ""
echo "Task definitions created! Use these ARNs to create ECS services."

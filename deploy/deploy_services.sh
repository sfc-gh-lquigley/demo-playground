#!/bin/bash
set -e

REGION="us-west-2"
CLUSTER="wire-transfer-cluster"
REDIS_ENDPOINT="wire-transfer-redis.1fzi44.0001.usw2.cache.amazonaws.com:6379"
KAFKA_BROKERS="b-1.wiretransferkafka.3elzk7.c3.kafka.us-west-2.amazonaws.com:9094,b-2.wiretransferkafka.3elzk7.c3.kafka.us-west-2.amazonaws.com:9094"
OTEL_ENDPOINT="otel-collector:4318"
OBSERVE_CUSTOMER_ID="146268791759"
: "${OBSERVE_TOKEN:?Set OBSERVE_TOKEN from an approved secret store before deployment}"
ACCOUNT_ID="384876807807"
EXECUTION_ROLE_ARN="arn:aws:iam::${ACCOUNT_ID}:role/wire-transfer-ecs-execution-role"
SECURITY_GROUP="sg-095aaddfa854e9094"
SUBNETS="subnet-034b7988c63c1e409,subnet-08843f50f13693466"

echo "Deploying services to ECS..."
echo "Cluster: $CLUSTER"
echo "Redis: $REDIS_ENDPOINT"
echo "Kafka: $KAFKA_BROKERS"
echo ""

# Service definitions with their ports
declare -A SERVICES
SERVICES[wire-orchestrator]=8000
SERVICES[auth-service]=8001
SERVICES[fraud-service]=8002
SERVICES[compliance-service]=8003
SERVICES[mainframe-api]=8005
SERVICES[payment-gateway]=8006
SERVICES[notification-service]=8007
SERVICES[analytics-service]=8008
SERVICES[audit-service]=8009

for SERVICE_NAME in "${!SERVICES[@]}"; do
  PORT="${SERVICES[$SERVICE_NAME]}"
  echo "Creating task definition for $SERVICE_NAME (port $PORT)..."
  
  cat > /tmp/${SERVICE_NAME}-task.json << TASKDEF
{
  "family": "${SERVICE_NAME}",
  "networkMode": "awsvpc",
  "requiresCompatibilities": ["FARGATE"],
  "cpu": "256",
  "memory": "512",
  "executionRoleArn": "${EXECUTION_ROLE_ARN}",
  "containerDefinitions": [
    {
      "name": "${SERVICE_NAME}",
      "image": "${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com/wire-transfer/${SERVICE_NAME}:latest",
      "cpu": 256,
      "memory": 512,
      "essential": true,
      "portMappings": [
        {
          "containerPort": ${PORT},
          "protocol": "tcp"
        }
      ],
      "environment": [
        {"name": "SERVICE_NAME", "value": "${SERVICE_NAME}"},
        {"name": "REDIS_HOST", "value": "${REDIS_ENDPOINT}"},
        {"name": "KAFKA_BROKERS", "value": "${KAFKA_BROKERS}"},
        {"name": "OTEL_EXPORTER_OTLP_ENDPOINT", "value": "http://${OTEL_ENDPOINT}"},
        {"name": "OBSERVE_CUSTOMER_ID", "value": "${OBSERVE_CUSTOMER_ID}"},
        {"name": "OBSERVE_TOKEN", "value": "${OBSERVE_TOKEN}"}
      ],
      "logConfiguration": {
        "logDriver": "awslogs",
        "options": {
          "awslogs-group": "/ecs/wire-transfer",
          "awslogs-region": "${REGION}",
          "awslogs-stream-prefix": "${SERVICE_NAME}",
          "awslogs-create-group": "true"
        }
      }
    }
  ]
}
TASKDEF

  # Register task definition
  aws ecs register-task-definition \
    --region ${REGION} \
    --cli-input-json file:///tmp/${SERVICE_NAME}-task.json \
    --query 'taskDefinition.taskDefinitionArn' \
    --output text
    
  echo "✓ Task definition registered for $SERVICE_NAME"
done

echo ""
echo "All task definitions registered!"
echo ""
echo "To create services, you can run:"
echo "aws ecs create-service --cluster $CLUSTER --service-name <SERVICE> --task-definition <SERVICE> --desired-count 1 --launch-type FARGATE --network-configuration \"awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$SECURITY_GROUP],assignPublicIp=ENABLED}\""

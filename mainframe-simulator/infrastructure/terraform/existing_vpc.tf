# Use existing VPC configuration
# This file imports existing VPC resources to work around VPC limit

data "aws_vpc" "existing" {
  id = "vpc-05a63447b0091c079"  # observe-demo-cluster-vpc
}

data "aws_subnets" "existing" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.existing.id]
  }
}

data "aws_subnet" "existing" {
  for_each = toset(data.aws_subnets.existing.ids)
  id       = each.value
}

# Create security group for ECS tasks
resource "aws_security_group" "ecs_tasks_existing_vpc" {
  name        = "wire-transfer-ecs-tasks"
  description = "Security group for Wire Transfer ECS tasks"
  vpc_id      = data.aws_vpc.existing.id

  ingress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = [data.aws_vpc.existing.cidr_block]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name        = "wire-transfer-ecs-tasks"
    Environment = var.environment
  }
}

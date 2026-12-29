"""Roll both bank demo services without exposing live ECS environment in argv.

Needs boto3. Images must already exist under the same reviewed ECR tag.
The previous task definitions remain available for rollback. The existing
banking task definitions still contain legacy plaintext Observe tokens; this
tool neither prints nor moves those values, which should be rotated separately.
"""

import argparse
import copy
import json
import os
import re
import sys


FAMILIES = ("auth-service", "wire-orchestrator")
ALLOWED = ("family", "taskRoleArn", "executionRoleArn", "networkMode",
           "containerDefinitions", "volumes", "placementConstraints",
           "requiresCompatibilities", "cpu", "memory", "runtimePlatform",
           "pidMode", "ipcMode", "proxyConfiguration", "ephemeralStorage")


def prepare(definition, family, digest, account, region, secret_arn):
    if (family not in FAMILIES or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest) or
            definition.get("family") != family or
            len(definition.get("containerDefinitions", [])) != 1 or
            definition["containerDefinitions"][0].get("name") != family):
        raise ValueError("Unexpected task definition or image digest; review before deployment")
    prepared = {key: copy.deepcopy(value) for key, value in definition.items()
                if key in ALLOWED and value is not None}
    container = prepared["containerDefinitions"][0]
    container["image"] = f"{account}.dkr.ecr.{region}.amazonaws.com/wire-transfer/{family}@{digest}"
    container["environment"] = [item for item in container.get("environment", [])
                                if item["name"] != "SECURITY_DEMO_ENABLED"] + [
                                    {"name": "SECURITY_DEMO_ENABLED", "value": "true"}]
    container["secrets"] = [item for item in container.get("secrets", [])
                            if item["name"] != "SECURITY_DEMO_SIGNING_KEY"] + [
                                {"name": "SECURITY_DEMO_SIGNING_KEY", "valueFrom": secret_arn}]
    return prepared


def rollout(ecs, current, digests, account, region, cluster, secret_arn):
    updated = []
    try:
        for family in FAMILIES:
            revision = prepare(ecs.describe_task_definition(
                taskDefinition=current[family])["taskDefinition"],
                family, digests[family], account, region, secret_arn)
            new_arn = ecs.register_task_definition(**revision)["taskDefinition"]["taskDefinitionArn"]
            ecs.update_service(cluster=cluster, service=family, taskDefinition=new_arn)
            updated.append(family)
            print(f"{family}: {current[family]} -> {new_arn}")
            ecs.get_waiter("services_stable").wait(cluster=cluster, services=[family],
                                                     WaiterConfig={"Delay": 15, "MaxAttempts": 40})
            service = ecs.describe_services(cluster=cluster, services=[family])["services"][0]
            if service["taskDefinition"] != new_arn or service["runningCount"] != 1:
                raise RuntimeError(f"{family} did not reach the new revision")
    except Exception:
        for family in reversed(updated):
            ecs.update_service(cluster=cluster, service=family, taskDefinition=current[family])
        print("Deployment failed; rollback requested for all changed services", file=sys.stderr)
        raise


def main():
    import boto3

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", default="us-west-2")
    parser.add_argument("--cluster", default="wire-transfer-cluster")
    parser.add_argument("--image-tag", required=True)
    parser.add_argument("--signing-secret-arn", required=True)
    args = parser.parse_args()
    account = boto3.client("sts", region_name=args.region).get_caller_identity()["Account"]
    ecs = boto3.client("ecs", region_name=args.region)
    ecr = boto3.client("ecr", region_name=args.region)
    digests = {}
    current = {}
    for family in FAMILIES:
        digests[family] = ecr.describe_images(repositoryName=f"wire-transfer/{family}",
                                              imageIds=[{"imageTag": args.image_tag}])["imageDetails"][0]["imageDigest"]
        service = ecs.describe_services(cluster=args.cluster, services=[family])["services"][0]
        if service["status"] != "ACTIVE" or service["desiredCount"] != 1:
            raise RuntimeError(f"{family} must be active with exactly one desired task")
        current[family] = service["taskDefinition"]
    ecs_execution_role = ecs.describe_task_definition(taskDefinition=current["auth-service"])["taskDefinition"]["executionRoleArn"]
    iam = boto3.client("iam", region_name=args.region)
    role_name = ecs_execution_role.split("/")[-1]
    iam.put_role_policy(RoleName=role_name, PolicyName="read-security-demo-signing-key",
        PolicyDocument=json.dumps({"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Action": "secretsmanager:GetSecretValue", "Resource": args.signing_secret_arn}]}))
    rollout(ecs, current, digests, account, args.region, args.cluster, args.signing_secret_arn)


if __name__ == "__main__":
    main()
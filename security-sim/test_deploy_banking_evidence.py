import unittest
from unittest.mock import MagicMock

from deploy_banking_evidence import prepare, rollout


class BankingRolloutTests(unittest.TestCase):
    def test_preserve_live_settings_and_inject_arn_not_key(self):
        original = {"family": "auth-service", "cpu": "256",
                    "containerDefinitions": [{"name": "auth-service", "image": "old",
                      "environment": [{"name": "EXISTING", "value": "preserved"}]}]}
        prepared = prepare(original, "auth-service", "sha256:" + "a" * 64,
                           "123456789012", "us-west-2", "arn:aws:secretsmanager:demo")
        self.assertEqual(original["containerDefinitions"][0]["image"], "old")
        self.assertEqual(prepared["containerDefinitions"][0]["environment"][0]["value"], "preserved")
        self.assertEqual(prepared["containerDefinitions"][0]["secrets"][0]["valueFrom"],
                         "arn:aws:secretsmanager:demo")

    def test_second_failure_restores_first(self):
        ecs = MagicMock()
        ecs.describe_task_definition.side_effect = [
            {"taskDefinition": {"family": name, "containerDefinitions": [{"name": name}]}}
            for name in ("auth-service", "wire-orchestrator")]
        ecs.register_task_definition.side_effect = [
            {"taskDefinition": {"taskDefinitionArn": "auth:2"}},
            RuntimeError("second registration failed")]
        ecs.describe_services.return_value = {"services": [{"taskDefinition": "auth:2", "runningCount": 1}]}
        with self.assertRaisesRegex(RuntimeError, "second registration failed"):
            rollout(ecs, {"auth-service": "auth:1", "wire-orchestrator": "wire:1"},
                    {"auth-service": "sha256:" + "a" * 64, "wire-orchestrator": "sha256:" + "b" * 64},
                    "123456789012", "us-west-2", "wire-transfer-cluster", "arn:secret")
        self.assertEqual(ecs.update_service.call_args.kwargs["taskDefinition"], "auth:1")


if __name__ == "__main__":
    unittest.main()
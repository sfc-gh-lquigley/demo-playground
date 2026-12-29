import unittest
from datetime import datetime, timezone

from sample_events import CASES, make_samples, otlp_logs


class RoutingSampleTests(unittest.TestCase):
    def setUp(self):
        self.events = make_samples(datetime(2026, 12, 29, 12, tzinfo=timezone.utc))

    def test_findings_only_reference_earlier_observations(self):
        observations = {item["event_id"]: item for item in self.events
                        if item["security_stream"] == "observations"}
        findings = [item for item in self.events if item["security_stream"] == "findings"]
        self.assertEqual(len(findings), len(CASES))
        for finding in findings:
            for identifier in finding["evidence_event_ids"]:
                observed = observations[identifier]
                self.assertEqual(observed["run_id"], finding["run_id"])
                self.assertLess(observed["timestamp"], finding["timestamp"])
            self.assertTrue(finding["simulation"])

    def test_stream_is_independent_of_target_service(self):
        for scenario in CASES:
            group = [item for item in self.events if item["scenario_id"] == scenario["scenario"]]
            self.assertEqual({item["security_stream"] for item in group}, {"observations", "findings"})
            self.assertEqual({item["target_service"] for item in group}, {scenario["target_service"]})

    def test_otlp_payload_has_simulator_resource_not_bank_host(self):
        payload = otlp_logs(self.events)
        resource = payload["resourceLogs"][0]["resource"]["attributes"]
        self.assertIn({"key": "service.name", "value": {"stringValue": "security-sim"}}, resource)
        self.assertNotIn("host.name", {item["key"] for item in resource})
        records = payload["resourceLogs"][0]["scopeLogs"][0]["logRecords"]
        self.assertEqual(len(records), len(CASES) * 3)
        self.assertTrue(all(record["timeUnixNano"].isdigit() for record in records))

    def test_fixed_start_is_deterministic(self):
        self.assertEqual(self.events, make_samples(datetime(2026, 12, 29, 12, tzinfo=timezone.utc)))


if __name__ == "__main__":
    unittest.main()
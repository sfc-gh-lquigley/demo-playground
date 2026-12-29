import contextlib
import io
import json
import unittest
from datetime import datetime, timezone

from generate import SCENARIOS, build_events, main


class SecuritySimulationTests(unittest.TestCase):
    def test_every_finding_references_earlier_evidence(self):
        start = datetime(2026, 12, 29, tzinfo=timezone.utc)
        for scenario in SCENARIOS:
            with self.subTest(scenario=scenario["id"]):
                events = build_events(start, scenario)
                evidence, finding = events[:-1], events[-1]
                self.assertEqual(finding["evidence_event_ids"], [e["event_id"] for e in evidence])
                self.assertGreater(finding["timestamp"], evidence[-1]["timestamp"])
                self.assertTrue(all(e["simulation"] for e in events))
                self.assertTrue(all(e["service_name"] == finding["service_name"] for e in evidence))
                self.assertEqual(len({e["event_id"] for e in events}), len(events))

    def test_fixed_start_is_reproducible(self):
        output = []
        for _ in range(2):
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                main(["--start", "2026-12-29T00:00:00Z"])
            output.append(stream.getvalue())
        self.assertEqual(output[0], output[1])
        rows = [json.loads(line) for line in output[0].splitlines()]
        self.assertEqual(sum(row["event_type"] == "simulated_detection" for row in rows), len(SCENARIOS))

    def test_start_requires_timezone(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                main(["--start", "2026-12-29T00:00:00"])
        self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
import unittest
import hashlib
import hmac

from demo_scenario import controlled_marker, demo_marker_supplied


class ControlledMarkerTests(unittest.TestCase):
    def test_gated_and_bounded(self):
        marker = "security-sim-550e8400-e29b-41d4-a716-446655440000"
        issued_at = 1798575000
        signature = hmac.new(b"local-test-key", f"{marker}:CUST-0001:{issued_at}".encode(), hashlib.sha256).hexdigest()
        def check(candidate=marker, customer="CUST-0001", enabled="true", key="local-test-key", now=issued_at):
            return controlled_marker(candidate, customer, signature, issued_at, enabled, key, now=now)
        self.assertEqual(check(), marker)
        self.assertIsNone(check(enabled="false"))
        self.assertIsNone(check(customer="CUST-0002"))
        self.assertIsNone(check(key="wrong-key"))
        self.assertIsNone(check(candidate="x" * 10000))
        self.assertIsNone(check(now=issued_at + 301))

    def test_any_demo_credential_must_fail_closed_when_invalid(self):
        self.assertFalse(demo_marker_supplied(None, None))
        self.assertTrue(demo_marker_supplied("invalid", None))
        self.assertTrue(demo_marker_supplied(None, "invalid"))


if __name__ == "__main__":
    unittest.main()
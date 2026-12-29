"""Exercise the real FastAPI handler without downstream services or Observe."""

import hashlib
import hmac
import os
import time
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import app as banking


class DemoRequestTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(banking.app)
        self.marker = "security-sim-550e8400-e29b-41d4-a716-446655440000"
        self.issued_at = int(time.time())
        self.payload = {
            "customer_id": "CUST-0001",
            "source_account": "1234567890",
            "destination_account": "9876543210",
            "destination_bank_swift": "WFBIUS6S",
            "beneficiary_name": "Demo Training",
            "amount": 1200,
            "currency": "USD",
            "purpose": "Demo security correlation",
            "demo_request_id": self.marker,
            "demo_issued_at": self.issued_at,
            "demo_signature": hmac.new(
                b"test-signing-key",
                f"{self.marker}:CUST-0001:{self.issued_at}".encode(),
                hashlib.sha256,
            ).hexdigest(),
        }

    def test_invalid_signature_never_calls_auth(self):
        caller = AsyncMock()
        payload = {**self.payload, "demo_signature": "0" * 64}
        with patch.dict(os.environ, {"SECURITY_DEMO_ENABLED": "true", "SECURITY_DEMO_SIGNING_KEY": "test-signing-key"}), \
                patch.object(banking.netfault, "host_delay_seconds", return_value=0), \
                patch.object(banking.netfault, "host_should_fail", return_value=False), \
                patch.object(banking, "call_service", caller):
            response = self.client.post("/api/v1/wire-transfer", json=payload)
        self.assertEqual(response.status_code, 403)
        caller.assert_not_awaited()

    def test_valid_marker_stops_even_if_auth_reports_success(self):
        caller = AsyncMock(return_value={"status": "success", "reason": "demo_training_rejection"})
        with patch.dict(os.environ, {"SECURITY_DEMO_ENABLED": "true", "SECURITY_DEMO_SIGNING_KEY": "test-signing-key"}), \
                patch.object(banking.netfault, "host_delay_seconds", return_value=0), \
                patch.object(banking.netfault, "host_should_fail", return_value=False), \
                patch.object(banking, "call_service", caller):
            response = self.client.post("/api/v1/wire-transfer", json=self.payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "REJECTED")
        self.assertEqual(response.json()["details"]["reason"], "demo_guard")
        caller.assert_awaited_once()

    def test_signed_training_rejection_produces_banking_log(self):
        caller = AsyncMock(return_value={
            "status": "failed", "reason": "demo_training_rejection",
            "message": "Demo verification rejected",
        })
        with patch.dict(os.environ, {"SECURITY_DEMO_ENABLED": "true", "SECURITY_DEMO_SIGNING_KEY": "test-signing-key"}), \
                patch.object(banking.netfault, "host_delay_seconds", return_value=0), \
                patch.object(banking.netfault, "host_should_fail", return_value=False), \
                patch.object(banking, "call_service", caller), \
                patch.object(banking.log, "warning") as warning:
            response = self.client.post("/api/v1/wire-transfer", json=self.payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["details"]["reason"], "demo_training_rejection")
        self.assertEqual(caller.await_count, 1)
        self.assertEqual(caller.await_args.args[2]["demo_request_id"], self.marker)
        self.assertEqual(caller.await_args.args[2]["demo_issued_at"], self.issued_at)
        self.assertTrue(any(call.kwargs.get("extra", {}).get("demo_request_id") == self.marker
                            for call in warning.call_args_list))


if __name__ == "__main__":
    unittest.main()
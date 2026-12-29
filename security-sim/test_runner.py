import unittest
import urllib.error
from unittest.mock import patch
from unittest.mock import MagicMock

from runner import bank_transfer, claim_run, observe_events, request_json, routing_ready, run_once, run_scenario, send_with_retry, shop_edge, task_public_ip


class SimulatorTests(unittest.TestCase):
    def test_ingest_probe_never_contacts_application(self):
        events = run_scenario("ingest-probe", "run-1", {}, lambda *a: self.fail("app request"))
        self.assertEqual(events[0]["event_type"], "simulated_ingest_probe")
        self.assertTrue(events[0]["simulation"])

    def test_html_shop_response_does_not_require_json(self):
        response = MagicMock()
        response.status = 200
        response.read.return_value = b"<html>shop</html>"
        response.headers = {"Content-Type": "text/html"}
        response.__enter__.return_value = response
        with patch("runner.urllib.request.build_opener") as build:
            build.return_value.open.return_value.__enter__.return_value = response
            self.assertEqual(request_json("https://shop.example/"), (200, {}))

    def test_ingest_http_4xx_does_not_expose_body(self):
        def fail(*_, **__):
            raise urllib.error.HTTPError("https://123456789012.collect.observeinc.com/v1/http/security-sim",
                                         401, "invalid token", {}, None)
        with patch("runner.urllib.request.build_opener") as build:
            build.return_value.open.side_effect = fail
            with self.assertRaisesRegex(ValueError, "Observe ingest rejected HTTP 401"):
                request_json("https://123456789012.collect.observeinc.com/v1/http/security-sim",
                             [{"simulation": True}], {"Authorization": "Bearer secret"})

    def test_ingest_http_5xx_is_retryable(self):
        def fail(*_, **__):
            raise urllib.error.HTTPError("https://123456789012.collect.observeinc.com/v1/http/security-sim",
                                         503, "unavailable", {}, None)
        with patch("runner.urllib.request.build_opener") as build:
            build.return_value.open.side_effect = fail
            with self.assertRaisesRegex(RuntimeError, "Observe ingest returned HTTP 503"):
                request_json("https://123456789012.collect.observeinc.com/v1/http/security-sim",
                             [{"simulation": True}], {"Authorization": "Bearer secret"})

    def test_authenticated_request_refuses_cross_origin_redirect(self):
        with patch("runner.urllib.request.build_opener") as build:
            response = MagicMock()
            response.status = 200
            response.read.return_value = b'{}'
            response.headers = {"Content-Type": "application/json"}
            response.__enter__.return_value = response
            build.return_value.open.return_value.__enter__.return_value = response
            request_json("https://123456789012.collect.observeinc.com/v1/http/security-sim/findings",
                         [{"simulation": True}], {"Authorization": "Bearer test"})
            handler = build.call_args.args[0]
            self.assertIsNone(handler.redirect_request(None, None, 302, "redirect", {}, "https://example.com/"))

    def test_shop_request_is_correlated_without_fabricating_ingress_evidence(self):
        calls = []

        def transport(url, payload=None, headers=None):
            calls.append(url)
            return 200, {}

        with patch("runner.task_public_ip", return_value="198.51.100.10"):
            events = shop_edge("run-123", "https://astronomyshop.observe-demo.com", transport)
        self.assertIn("demo_request_id=security-sim-run-123", calls[0])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["source_ip"], "198.51.100.10")
        self.assertEqual(events[0]["source_ip_provenance"], "ecs_public_eni")
        self.assertEqual(events[0]["security_stream"], "findings")
        self.assertNotIn("evidence_event_ids", events[0])
        self.assertTrue(all(event["simulation"] for event in events))

    def test_bank_uses_returned_transaction_id(self):
        def transport(url, payload=None, headers=None):
            self.assertEqual(payload["purpose"], "Demo security correlation")
            self.assertEqual(payload["demo_request_id"], "security-sim-550e8400-e29b-41d4-a716-446655440000")
            import hmac
            import hashlib
            self.assertEqual(payload["demo_signature"], hmac.new(b"local-test-key",
                             f"{payload['demo_request_id']}:CUST-0001:{payload['demo_issued_at']}".encode(), hashlib.sha256).hexdigest())
            return 200, {"wire_transfer_id": "WTX-DEMO-123", "status": "REJECTED", "details": {"reason": "demo_training_rejection"}}

        with patch.dict("runner.os.environ", {"SECURITY_DEMO_SIGNING_KEY": "local-test-key"}):
            events = bank_transfer("550e8400-e29b-41d4-a716-446655440000", "http://wire-orchestrator.wire-transfer.local:8000", transport)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["wire_transfer_id"], "WTX-DEMO-123")
        self.assertEqual(events[0]["transfer_status"], "REJECTED")
        self.assertEqual(events[0]["target_host_ip"], "10.10.1.11")
        self.assertEqual(events[0]["security_stream"], "findings")

    def test_bank_does_not_emit_finding_for_successful_transfer(self):
        def unexpected_success(url, payload=None, headers=None):
            return 200, {"wire_transfer_id": "WTX-DEMO-123", "status": "SUCCESS"}
        with self.assertRaisesRegex(RuntimeError, "not rejected"):
            with patch.dict("runner.os.environ", {"SECURITY_DEMO_SIGNING_KEY": "local-test-key"}):
                bank_transfer("550e8400-e29b-41d4-a716-446655440000",
                              "http://wire-orchestrator.wire-transfer.local:8000", unexpected_success)

    def test_task_public_ip_comes_from_matching_eni(self):
        ec2 = MagicMock()
        ec2.describe_network_interfaces.return_value = {
            "NetworkInterfaces": [{"Association": {"PublicIp": "198.51.100.10"}}]
        }
        def metadata(url):
            self.assertEqual(url, "http://169.254.170.2/v4/example/task")
            return 200, {"Containers": [{"Networks": [{"IPv4Addresses": ["10.0.1.8"]}]}]}
        self.assertEqual(task_public_ip("http://169.254.170.2/v4/example", ec2, metadata), "198.51.100.10")
        ec2.describe_network_interfaces.assert_called_once_with(Filters=[
            {"Name": "addresses.private-ip-address", "Values": ["10.0.1.8"]}])

    def test_task_metadata_rejects_non_link_local_urls(self):
        self.assertIsNone(task_public_ip("http://example.com/v4/anything", transport=lambda *a: self.fail("SSRF")))

    def test_shop_non_success_is_not_a_detection(self):
        with self.assertRaisesRegex(RuntimeError, "HTTP 200"):
            shop_edge("run-1", "https://astronomyshop.observe-demo.com", lambda *a: (503, {}))

    def test_invalid_destination_rejected(self):
        with self.assertRaises(ValueError):
            observe_events([], "https://example.com/v1/http/security-sim", "token")
        with self.assertRaises(ValueError):
            observe_events([], "http://123.collect.observeinc.com/v1/http/security-sim", "token")
        with self.assertRaises(ValueError):
            observe_events([], "https://evil.collect.observeinc.com/v1/http/security-sim", "token")
        with self.assertRaises(ValueError):
            observe_events([], "https://123456789012.collect.observeinc.com:444/v1/http/security-sim", "token")
        with self.assertRaises(ValueError):
            shop_edge("run-1", "https://example.com/", lambda *a: self.fail("external request"))

    def test_dry_run_makes_no_requests(self):
        events = run_once("shop-edge", "run-1", {"dry_run": True},
                          transport=lambda *a, **k: self.fail("network request in dry run"))
        self.assertEqual(events, [])

    def test_missing_ingest_config_makes_no_app_request(self):
        events = run_once("shop-edge", "run-1", {"dry_run": False, "token": "", "collect_url": ""},
                          transport=lambda *a, **k: self.fail("network request without ingest"))
        self.assertEqual(events, [])

    def test_ssm_claim_prevents_repeated_run(self):
        class AlreadyExists(Exception):
            pass

        class Ssm:
            exceptions = type("Exceptions", (), {"ParameterAlreadyExists": AlreadyExists})

            def __init__(self):
                self.runs = set()

            def put_parameter(self, Name, Type, Value, Overwrite):
                if Name in self.runs:
                    raise AlreadyExists()
                self.runs.add(Name)

        ssm = Ssm()
        self.assertTrue(claim_run(ssm, "/security-sim/scenario", "auto-42"))
        self.assertFalse(claim_run(ssm, "/security-sim/scenario", "auto-42"))

    def test_unverified_or_unavailable_route_is_not_ready(self):
        ssm = MagicMock()
        ssm.get_parameter.return_value = {"Parameter": {"Value": "false"}}
        self.assertFalse(routing_ready(ssm, "/security-sim/routing-verified"))
        ssm.get_parameter.return_value = {"Parameter": {"Value": "true"}}
        self.assertTrue(routing_ready(ssm, "/security-sim/routing-verified"))
        ssm.get_parameter.side_effect = RuntimeError("missing")
        self.assertFalse(routing_ready(ssm, "/security-sim/routing-verified"))

    def test_ingest_retries_without_leaking_token(self):
        config = {"collect_url": "https://123456789012.collect.observeinc.com/v1/http/security-sim/findings", "token": "redacted"}
        calls = []

        def flaky(*args):
            calls.append(args)
            if len(calls) < 3:
                raise TimeoutError("timed out")
            return 200, {}

        sleeps = []
        with patch("runner.LOG.warning") as warning:
            send_with_retry([{"event_id": "test"}], config, flaky, sleeps.append)
        self.assertEqual(sleeps, [1, 2])
        self.assertEqual(len(calls), 3)
        self.assertNotIn("redacted", str(warning.call_args_list))

    def test_run_once_shop_requires_valid_ingest_before_request(self):
        config = {"dry_run": False, "token": "test", "collect_url": "https://example.com/v1/http/security-sim",
                  "shop_url": "https://astronomyshop.observe-demo.com"}
        with self.assertRaises(ValueError):
            run_once("shop-edge", "run-1", config,
                     transport=lambda *a, **k: self.fail("request before validation"))

    def test_rejected_ingest_does_not_report_success(self):
        with self.assertRaises(RuntimeError):
            observe_events([{"simulation": True}], "https://123456789012.collect.observeinc.com/v1/http/security-sim/findings",
                           "test", lambda *a: (200, {"ok": False}))

    def test_security_package_header_is_sent(self):
        def inspect(url, payload, headers):
            self.assertEqual(headers["X-Observe-Target-Package"], "Security")
            self.assertEqual(headers["Content-Type"], "application/json")
            return 200, {"ok": True}
        observe_events([{"simulation": True}], "https://123456789012.collect.observeinc.com/v1/http/security-sim/findings",
                       "example", inspect)


if __name__ == "__main__":
    unittest.main()
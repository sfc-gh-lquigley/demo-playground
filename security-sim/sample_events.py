"""Preview synthetic security observations and findings without sending data.

Default output is newline-delimited JSON. Use --format otlp to inspect an
OTLP/HTTP JSON Logs request for the observation side only.
"""

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from uuid import NAMESPACE_URL, uuid5


CASES = (
    {
        "scenario": "shop-edge-review", "application": "otel-demo",
        "target_service": "frontend-proxy", "target_cluster": "astronomy-shop-prod",
        "request_marker": "security-sim-example-shop-edge", "source_ip": "198.51.100.24",
        "source_ip_provenance": "example_only_unverified",
        "observations": (
            ("request_sent", "GET /?demo_request_id=security-sim-example-shop-edge", "sent"),
            ("http_response", "Frontend returned HTTP 200", "success"),
            ("ingress_lookup", "Ingress log match pending independent verification", "unverified"),
        ),
        "finding_title": "Controlled shop edge activity for investigation review",
        "classification": "edge_activity_review", "severity": "low",
    },
    {
        "scenario": "bank-transfer-review", "application": "wire-transfer",
        "target_service": "wire-orchestrator", "target_host_name": "wt-app-01",
        "target_host_ip": "10.10.1.11", "wire_transfer_id": "WTX-EXAMPLE-0001",
        "customer_id": "CUST-0001",
        "observations": (
            ("request_sent", "Demo wire request submitted", "sent"),
            ("http_response", "Wire service returned a transaction ID", "success"),
            ("app_log_lookup", "App log match pending independent verification", "unverified"),
        ),
        "finding_title": "Controlled bank transfer for investigation review",
        "classification": "transfer_review", "severity": "low",
    },
    {
        "scenario": "bank-host-inventory-review", "application": "wire-transfer",
        "target_service": "account-service", "target_host_name": "wt-app-03",
        "target_host_ip": "10.20.1.13",
        "observations": (
            ("cmdb_lookup", "Account service mapped to wt-app-03 in simulated CMDB", "observed"),
            ("version_check", "Runtime patch level has not been measured", "unverified"),
            ("reachability_check", "External reachability has not been measured", "unverified"),
        ),
        "finding_title": "Account service asset review needs version evidence",
        "classification": "asset_review", "severity": "informational",
    },
    {
        "scenario": "shop-ad-input-review", "application": "otel-demo",
        "target_service": "ad", "target_cluster": "astronomy-shop-prod",
        "request_marker": "security-sim-example-ad-input",
        "observations": (
            ("request_sent", "Controlled ad-page request planned", "planned"),
            ("http_response", "Ad service response has not been collected", "unverified"),
            ("trace_lookup", "Ad span match pending independent verification", "unverified"),
        ),
        "finding_title": "Ad service request context awaiting confirmation",
        "classification": "application_review", "severity": "informational",
    },
    {
        "scenario": "bank-fraud-review", "application": "wire-transfer",
        "target_service": "fraud-service", "target_host_name": "wt-app-02",
        "target_host_ip": "10.10.1.12", "wire_transfer_id": "WTX-EXAMPLE-0002",
        "observations": (
            ("transaction_context", "Controlled transfer reference prepared", "planned"),
            ("risk_lookup", "Fraud risk score has not been read from app logs", "unverified"),
            ("cmdb_lookup", "Fraud service maps to wt-app-02 in simulated CMDB", "observed"),
        ),
        "finding_title": "Fraud service context review; no suspicious activity confirmed",
        "classification": "fraud_context_review", "severity": "informational",
    },
    {
        "scenario": "bank-network-baseline", "application": "wire-transfer",
        "target_service": "account-service", "target_host_name": "wt-app-03",
        "target_host_ip": "10.20.1.13",
        "observations": (
            ("cmdb_lookup", "Account tier simulated host and circuit identified", "observed"),
            ("flow_lookup", "NetFlow for this time window not checked", "unverified"),
            ("baseline_lookup", "Network baseline not checked", "unverified"),
        ),
        "finding_title": "Account tier network baseline review",
        "classification": "network_context_review", "severity": "low",
    },
    {
        "scenario": "shop-payment-inventory", "application": "otel-demo",
        "target_service": "payment", "target_cluster": "astronomy-shop-prod",
        "observations": (
            ("inventory_lookup", "Payment service identity recorded", "observed"),
            ("version_check", "Runtime and image patch level not measured", "unverified"),
            ("reachability_check", "Inbound route to payment not checked", "unverified"),
        ),
        "finding_title": "Payment service inventory review; no CVE asserted",
        "classification": "asset_review", "severity": "informational",
    },
)


def make_samples(start):
    """Create examples with stable IDs; never assert unverified app evidence."""
    samples = []
    for case in CASES:
        scenario = case["scenario"]
        run_id = str(uuid5(NAMESPACE_URL, f"security-sim-sample:{start.isoformat()}:{scenario}"))
        identity = {key: value for key, value in case.items()
                    if key.startswith("target_") or key in (
                        "application", "request_marker", "source_ip", "source_ip_provenance",
                        "wire_transfer_id", "customer_id")}
        base = {
            "schema_version": "1.0", "simulation": True,
            "producer": "security-sim", "scenario_id": scenario, "run_id": run_id,
            **identity,
        }
        evidence_ids = []
        for index, (kind, message, outcome) in enumerate(case["observations"]):
            identifier = str(uuid5(NAMESPACE_URL, f"{run_id}:observation:{index}"))
            evidence_ids.append(identifier)
            samples.append({
                **base, "security_stream": "observations",
                "event_type": "simulated_observation", "event_id": identifier,
                "timestamp": (start + timedelta(seconds=index * 15)).isoformat(),
                "observation_kind": kind, "message": message, "outcome": outcome,
                "evidence_origin": "simulator_or_demo_reference",
                "app_telemetry_verified": False,
            })
        samples.append({
            **base, "security_stream": "findings",
            "event_type": "simulated_detection",
            "event_id": str(uuid5(NAMESPACE_URL, f"{run_id}:finding")),
            "timestamp": (start + timedelta(seconds=90)).isoformat(),
            "finding_id": str(uuid5(NAMESPACE_URL, f"{run_id}:finding-id")),
            "title": case["finding_title"], "classification": case["classification"],
            "severity": case["severity"], "status": "open",
            "evidence_event_ids": evidence_ids,
            "assessment": "Training-only finding; no exploitation or CVE exposure asserted",
        })
    return sorted(samples, key=lambda item: (item["timestamp"], item["event_id"]))


def otlp_logs(samples):
    """OTLP/HTTP JSON Logs payload for simulator observations, not app logs."""
    records = []
    for item in samples:
        if item["security_stream"] != "observations":
            continue
        timestamp = datetime.fromisoformat(item["timestamp"])
        attributes = [
            {"key": key, "value": {"boolValue": value} if isinstance(value, bool)
             else {"stringValue": str(value)}}
            for key, value in item.items() if key not in ("timestamp", "message")
        ]
        records.append({
            "timeUnixNano": str(int(timestamp.timestamp() * 1_000_000_000)),
            "severityNumber": 9, "severityText": "INFO",
            "body": {"stringValue": item["message"]}, "attributes": attributes,
        })
    return {"resourceLogs": [{
        "resource": {"attributes": [
            {"key": "service.name", "value": {"stringValue": "security-sim"}},
            {"key": "service.namespace", "value": {"stringValue": "demo-playground"}},
            {"key": "deployment.environment", "value": {"stringValue": "demo"}},
        ]},
        "scopeLogs": [{"scope": {"name": "security-sim.sample"}, "logRecords": records}],
    }]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("ndjson", "otlp"), default="ndjson")
    parser.add_argument("--start", default="2026-12-29T12:00:00Z",
                        help="ISO 8601 timestamp with explicit offset")
    args = parser.parse_args(argv)
    try:
        start = datetime.fromisoformat(args.start.replace("Z", "+00:00"))
    except ValueError:
        parser.error("--start must be ISO 8601")
    if start.tzinfo is None:
        parser.error("--start must include a UTC offset")
    samples = make_samples(start.astimezone(timezone.utc))
    if args.format == "otlp":
        sys.stdout.write(json.dumps(otlp_logs(samples), indent=2) + "\n")
    else:
        for item in samples:
            sys.stdout.write(json.dumps(item, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
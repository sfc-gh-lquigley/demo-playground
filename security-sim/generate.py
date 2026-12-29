"""Generate reproducible, explicitly synthetic security evidence and findings.

No network calls or application traffic are made by this module. Each finding
references evidence generated in the same run, so investigations have a real
join key rather than an invented detection with no supporting event.
"""

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from uuid import uuid5, NAMESPACE_URL


SCENARIOS = (
    {
        "id": "bank-auth-anomaly",
        "application": "wire-transfer",
        "environment": "banking-demo-prod",
        "service": "auth-service",
        "host_name": "wt-app-01",
        "host_ip": "10.10.1.11",
        "summary": "Repeated rejected sign-ins for a demo customer",
        "observation": "Sign-in rejected: invalid one-time code",
        "count": 4,
        "severity": "medium",
        "classification": "authentication_anomaly",
    },
    {
        "id": "bank-account-review",
        "application": "wire-transfer",
        "environment": "banking-demo-prod",
        "service": "account-service",
        "host_name": "wt-app-03",
        "host_ip": "10.20.1.13",
        "summary": "Unexpected account lookup pattern for a demo customer",
        "observation": "Account lookup rejected by validation",
        "count": 3,
        "severity": "medium",
        "classification": "application_anomaly",
    },
    {
        "id": "shop-edge-probe",
        "application": "otel-demo",
        "environment": "astronomy-shop-prod",
        "service": "frontend-proxy",
        "cluster_name": "astronomy-shop-prod",
        "summary": "Repeated rejected requests at the shop edge",
        "observation": "HTTP request rejected at ingress",
        "count": 4,
        "severity": "low",
        "classification": "edge_probe",
    },
    {
        "id": "shop-ad-review",
        "application": "otel-demo",
        "environment": "astronomy-shop-prod",
        "service": "ad",
        "cluster_name": "astronomy-shop-prod",
        "summary": "Unexpected input rejected by the ad service",
        "observation": "Ad request rejected by validation",
        "count": 3,
        "severity": "medium",
        "classification": "application_anomaly",
    },
)


def build_events(start, scenario):
    """Return evidence followed by a finding that points to that evidence."""
    scenario_id = scenario["id"]
    shared = {
        "simulation": True,
        "source": "security-sim",
        "scenario_id": scenario_id,
        "application": scenario["application"],
        "deployment_environment": scenario["environment"],
        "service_name": scenario["service"],
    }
    for key in ("host_name", "host_ip", "cluster_name"):
        if key in scenario:
            shared[key] = scenario[key]

    evidence = []
    for index in range(scenario["count"]):
        event_id = str(uuid5(NAMESPACE_URL, f"{start.isoformat()}:{scenario_id}:{index}"))
        evidence.append({
            **shared,
            "timestamp": (start + timedelta(seconds=15 * index)).isoformat(),
            "event_type": "simulated_evidence",
            "event_id": event_id,
            "message": scenario["observation"],
            "outcome": "rejected",
        })

    finding = {
        **shared,
        "timestamp": (start + timedelta(seconds=15 * scenario["count"] + 45)).isoformat(),
        "event_type": "simulated_detection",
        "event_id": str(uuid5(NAMESPACE_URL, f"{start.isoformat()}:{scenario_id}:finding")),
        "evidence_event_ids": [event["event_id"] for event in evidence],
        "message": scenario["summary"],
        "classification": scenario["classification"],
        "severity": scenario["severity"],
        "disposition": "investigate",
    }
    return evidence + [finding]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=[item["id"] for item in SCENARIOS] + ["all"], default="all")
    parser.add_argument("--start", help="ISO 8601 timestamp (defaults to current UTC time)")
    args = parser.parse_args(argv)
    if args.start:
        start = datetime.fromisoformat(args.start.replace("Z", "+00:00"))
        if start.tzinfo is None:
            parser.error("--start must include a UTC offset")
        start = start.astimezone(timezone.utc)
    else:
        start = datetime.now(timezone.utc).replace(microsecond=0)

    selected = (item for item in SCENARIOS if args.scenario in ("all", item["id"]))
    events = [event for scenario in selected for event in build_events(start, scenario)]
    for event in sorted(events, key=lambda item: (item["timestamp"], item["event_id"])):
        sys.stdout.write(json.dumps(event, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
# Security simulation (offline baseline)

This directory holds a reproducible **synthetic** security dataset for the
wire-transfer and otel-demo applications. It does not contact the applications,
AWS, CrowdStrike or Observe. It does not claim that any product found a real
vulnerability or that any incident occurred.

Generate newline-delimited JSON on stdout (nothing is sent anywhere):

```bash
python3 security-sim/generate.py --start 2026-12-29T00:00:00Z
python3 security-sim/generate.py --scenario bank-auth-anomaly
python3 -m unittest discover -s security-sim -p 'test_*.py'
```

Each scenario emits several `simulated_evidence` records followed by a
`simulated_detection`. The finding's `evidence_event_ids` array points to the
evidence; `scenario_id`, `application`, `service_name` and host/cluster identity
are the other join keys. The bank identities match
[`mainframe-simulator/network-sim/netsim/topology.yaml`](../mainframe-simulator/network-sim/netsim/topology.yaml).
The otel-demo cluster name should be checked against the live Observe resource
before ingesting. Fixed start times produce stable event IDs, so replaying the
same run is deduplicable by `event_id` in a downstream ingestion pipeline.

## Reconstructing the demo

1. Restore the banking services and existing network simulation from this
   repository. The deployed account may include changes not yet committed here;
   audit `git status` before treating a fresh clone as the whole environment.
2. Provision an Observe datastream for synthetic security events in the **same
   tenant** as the banking and otel-demo logs. Keep its token in a secret manager;
   never commit it. Document the datastream name, IDs and configuration in the
   repo once created. The token is not required for offline generation.
3. Ingest the generated JSONL through an approved ingestion pipeline. Route
   `event_type=simulated_evidence` and `event_type=simulated_detection` to
   separately queryable event datasets, preserving the fields and event IDs.
   Configure correlation by `scenario_id`, `service_name`, `host_name` / `host_ip`
   for banking and `cluster_name` for otel-demo. Keep `simulation=true` visible.
4. Check a finding against its referenced evidence events and the real banking
   app logs / spans or Kubernetes logs in the same tenant. **Generated evidence
   is not application telemetry**; do not claim the apps logged these events.
   To demonstrate application-level causation, instrument an explicit safe test
   path and confirm its emitted logs and traces first.
5. Only after those checks, add optional ingestion automation, asset inventory,
   Observe dataset definitions and a read-only investigation skill. Verify field
   mappings against actual datasets rather than copying example IDs blindly.

## Gaps relative to the proposed full demo

- This baseline is offline; no ECS service, Lambda, real attack-like traffic,
  proxy-protocol changes, ingestion token, Observe dataset, or MCP skill has been
  deployed by this directory.
- There is no Falcon integration: this is **not Falcon Event Streams output**.
  Introducing vendor-shaped events requires checking the vendor's current schema
  and labeling them as simulated, not authentic detections.
- The scenarios are behavioral anomalies, not verified CVE exposure findings.
  Before naming a CVE, verify the affected software version and platform against
  the vendor advisory and confirm the relevant image or host actually has it.
- The existing banking infrastructure, Observe transforms and CMDB live in
  other folders; their local uncommitted changes must also be reviewed and
  committed before a GitHub clone can be used as a disaster-recovery source.
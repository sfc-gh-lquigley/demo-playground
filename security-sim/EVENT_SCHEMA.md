# Routing and correlation contract (preview and live v1)

Use `python3 security-sim/sample_events.py` from the repository root for a
deterministic **offline** 28-event example: 21 observations and seven
findings across shop ingress, banking transactions, inventory, and network
context. `--format otlp` prints a standards-shaped OTLP/HTTP JSON Logs payload
for the observations. Neither command sends any network traffic. This is a
proposed schema for review, **not yet the live `runner.py` output contract**.

The **live v1 coordinator** sends only `security_stream=findings` records to
`/v1/http/security-sim/findings`. Real banking app logs and Kubernetes ingress
logs stay in their existing OTel pipelines. The 28-event sample still includes
offline observation fixtures for comparison; those fixture records are not
sent by `runner.py`. Once routing is verified, match the live finding's
`request_marker` (shop) or `wire_transfer_id` (bank) to a real source log in a
narrow time window. A simulator HTTP response alone is not app evidence.
The bank training request contains a signed, expiring marker; neither the
signature nor the signing key is included in findings or app logs. The bank
orchestrator will not call auth on an invalid marker.
The controlled bank finding is emitted only when the orchestrator reports
`status=REJECTED` with `details.reason=demo_training_rejection` and a
`wire_transfer_id`. If auth instead reports success or a different reason,
the orchestrator stops the transaction and the coordinator makes no finding.

## Identifiers

| Field | Meaning | Routing? |
| --- | --- | --- |
| `security_stream` | `observations` or `findings` | Yes: explicit type split. |
| `producer` | Always `security-sim`; the emitter of the record | Yes: constrain rules to this source. |
| `event_type` | `simulated_observation`, `simulated_detection` | Optional safety check. |
| `simulation` | Always `true` | Optional safety check; visible in UI. |
| `schema_version` | Version of the payload contract | No. |
| `run_id`, `scenario_id` | One run and its named scenario | Join and replay/dedup. |
| `event_id`, `evidence_event_ids` | Fixture evidence/alert IDs (live findings do not reference fixture IDs) | Join the offline examples only. |
| `finding_id` | Stable ID of this example finding | Dedup/status tracking. |
| `target_service`, `application` | Affected app, not the emitter | Correlate with real telemetry; **not** a source route. |
| `target_host_name`, `target_host_ip`, `target_cluster` | Affected asset and environment | Correlate to CMDB/Kubernetes, not source-IP routing. |
| `source_ip`, `source_ip_provenance` | External client source and how it was established | Join only if independently verified. |
| `request_marker`, `wire_transfer_id`, `customer_id` | Request/transaction context | Join to ingress/app logs with a narrow time range. |
| `app_telemetry_verified` | Whether an app/ingress record was independently checked | Defaults false in offline examples. |

`target_host_ip` is the bank's **simulated CMDB asset address**; it is not the
attacker/source IP. Keep those roles separate. `target_service` never becomes
OTel `resource.attributes["service.name"]` for simulator-generated events:
that resource identifies the emitter as `security-sim`. Real application and
Kubernetes logs continue through their existing OTel pipelines unmodified.

## Suggested ingest paths

For **live findings**, use an **unassociated standalone** token for Generic
HTTP data and an enabled Generic - Any Data route for
`/v1/http/security-sim/findings`, matching `EXTRA.path` and/or
`FIELDS.security_stream = "findings"` constrained by `FIELDS.producer`.
Offline fixture observations may optionally be routed to a separate training
dataset, but the live coordinator does not emit them. A token associated
with a legacy Datastream may override content routes. Verify the token's
association and destination first. Keep real app/ingress events in their
existing OTel datasets, not in the simulator source.

For **offline fixture observations only**, an alternate representation is a
valid OTLP Logs payload to `/v2/otel/v1/logs`, with resource
`service.name=security-sim`, `service.namespace=demo-playground`; put
`security_stream`, `scenario_id`, `run_id`, `target_service`, and request IDs
in LogRecord attributes. **Do not** send plain JSONL to this endpoint.
Create a dedicated OTel Logs source or a narrowly scoped rule on
`resource_attributes."service.name" = "security-sim"`; otherwise the package
header, token association or an earlier route can take precedence. The
`--format otlp` sample shows this representation; it is not a configured
exporter. The simulator's CloudWatch operational logs are a third type of data
and should not be confused with app logs or security findings.

No `X-Observe-Target-Package` header is sent today. It can route compatible
typed OTel Logs, **not** Generic - Any Data. Service name alone cannot separate
observations from findings: both can name the same `target_service`.

## What the sample proves and does not prove

Finding references resolve to earlier synthetic observation records in this
file. The example IP is a documentation-only address, and the example bank
transaction ID is not a real transaction. `app_telemetry_verified=false`
means the sample has **not** been matched to actual ingress/application logs.
Do not call its inventory review a CVE or Falcon Spotlight result. Before a
customer demo, match a live marked request and the resulting source IP or
transaction ID to independently collected logs, or say the evidence is only
from the simulator.
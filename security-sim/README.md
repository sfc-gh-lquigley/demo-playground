# Security simulation

This directory holds a reproducible **synthetic** security dataset for the
wire-transfer and otel-demo applications. The offline generator does not contact
the applications, AWS, CrowdStrike or Observe. The separate `runner.py` is an
opt-in continuous service: it starts dry-run and paused in its own ECS cluster.
Neither component claims a real vulnerability or actual Falcon detection.

Generate newline-delimited JSON on stdout (nothing is sent anywhere):

```bash
python3 security-sim/generate.py --start 2026-12-29T00:00:00Z
python3 security-sim/generate.py --scenario bank-auth-anomaly
python3 -m unittest discover -s security-sim -p 'test_*.py'
```

For a larger offline routing preview, run `python3 security-sim/sample_events.py`
(or `--format otlp` for example OTLP Logs JSON). Review the field meanings and
proposed destination split in [EVENT_SCHEMA.md](EVENT_SCHEMA.md) **before**
configuring ingest. The preview is not sent to the tenant.

## Persistent ECS deployment

Prerequisites: Docker, AWS CLI, `jq`, two public subnets with outbound connectivity.
The deploy script creates/reuses an egress-only security group, an ECR repo,
dedicated `security-sim` ECS cluster, service, log group, SSM parameter and
least-privilege task roles. It reuses *existing* VPC/subnets and does not alter
the banking ECS service. Each task definition pins the pushed image digest, not
a moving tag. Supply IDs from the target account (not from the repo):

```bash
SUBNETS=<subnet-a,subnet-b> VPC_ID=<vpc-id> \
  OBSERVE_CUSTOMER_ID=<customer-id> bash security-sim/deploy.sh
```

The deployment starts with `DRY_RUN=true` and SSM `/security-sim/scenario=paused`.
No app requests or Observe events are sent in this mode. Observe HTTP ingestion
requires a token scoped to a suitable source dataset/datastream and routing for
`/v1/http/security-sim/findings`. Store it in AWS Secrets Manager; never set it as a
plaintext task-definition environment value. Once configured, redeploy with
`SECRET_ARN=<secret ARN> SIGNING_SECRET_ARN=<bank signing key ARN> DRY_RUN=false`
and the same parameters. The deploy script refuses an update unless the SSM
mode is already `paused`. Review the
ingestion destination in the tenant *before* changing the scenario parameter.
The sender includes `X-Observe-Target-Package: Security` as shown in the
Security source setup instructions. For Generic HTTP data, verify the token
association or explicit route in the tenant rather than assuming the header
selects the source.
An earlier probe routed to `OPAL101` while the Security route was disabled.
After enabling it, a fresh `/findings` probe was independently found in
`Security/Crowdstrike Falcon` (source dataset `43449595`), not `OPAL101`.
The app-scenario gate `/security-sim/routing-verified` is now `true`; SSM
`/security-sim/scenario` is `paused` after the two single-run checks below.
For a fresh tenant, repeat the probe and check its actual destination before
setting the gate to `true`. A probe does not contact either application:

```bash
aws ssm put-parameter --region us-west-2 --name /security-sim/scenario \
  --type String --overwrite --value ingest-probe
# Check the simulator logs and confirm the probe appears in the routed source.
aws ssm put-parameter --region us-west-2 --name /security-sim/scenario \
  --type String --overwrite --value paused
# Only after the probe is independently queryable, confirm the banking or
# ingress evidence path, then set /security-sim/routing-verified to true.
aws ssm put-parameter --region us-west-2 --name /security-sim/routing-verified \
  --type String --overwrite --value true
# Run a single manual scenario, then pause again:
aws ssm put-parameter --region us-west-2 --name /security-sim/scenario \
  --type String --overwrite --value shop-edge
aws ssm put-parameter --region us-west-2 --name /security-sim/scenario \
  --type String --overwrite --value paused
```

`auto` emits at most one controlled request per six-hour slot, alternating
shop and bank. Manual mode runs once per SSM parameter version (repeat by
writing it again). Runs are claimed in SSM before any request; a crash after
claiming can lose that run, but it will not duplicate a bank transfer on restart.
SSM stores one run-claim parameter per slot/trigger; prune old claims when
retaining the service long-term. Failed ingestion is retried twice on network
or server errors, but not on a 4xx ingest rejection. A failed run is not replayed
automatically because it may repeat a bank transfer.
Diagnose ingest failures in CloudWatch and trigger a fresh manual run.
Each shop request is a normal GET carrying a marker in the
query string; each bank request is one explicitly gated training wire with its
returned `wire_transfer_id`. The orchestrator and auth-service must both have
`SECURITY_DEMO_ENABLED=true` and the same `SECURITY_DEMO_SIGNING_KEY` injected
from AWS Secrets Manager. The signing key is HMAC-SHA256 over the bounded marker,
demo customer ID, and issue timestamp; signatures expire after five minutes.
Invalid or missing signatures fail closed before any banking downstream call.
The reviewed deployment is required for the controlled rejection; absent that
flag, do not run the bank scenario. Findings cite only the simulator's HTTP response;
verify the marker or transaction ID independently in **real** ingress/app logs
before claiming application evidence. IP correlation needs a known, trusted
client IP and a narrow time window: see [INGRESS.md](INGRESS.md). The running
Fargate task looks up its public ENI IP and includes that in the shop event as
`source_ip_provenance=ecs_public_eni`. This is an expected source IP, not proof
that ingress saw it; verify the marked request in the ingress log. There are no
exploit attempts, credential attacks, forged source addresses or CVE claims.
The bank uses its existing private Cloud Map hostname; `target_host_ip` in findings
is a *simulated CMDB address*, not the task's real network IP. The egress-only
security group opens no inbound ports.

For rollback, set SSM to `paused`; to stop Fargate costs, set the ECS service
desired count to zero. Restore the previous task revision if necessary. Logs are
in `/ecs/security-sim`. Do not paste the token or secret contents into logs.

### Validated deployment checkpoint (2026-12-29)

- `auth-service:14` and `wire-orchestrator:18` run the signed, five-minute
  training-marker gate. Both services are healthy. The prior non-demo task
  revisions are `auth-service:9` and `wire-orchestrator:13`; switch both back
  together if the training path affects ordinary traffic.
- The coordinator uses `security-sim:11`, one running task in its own ECS
  cluster. `/security-sim/scenario=paused` and
  `/security-sim/routing-verified=true`. Pause it again after each manual run;
  setting `auto` would begin the low-rate alternating schedule.
- A [shop finding](https://146268791759.observeinc.com/workspace/41249703/worksheet/v32z0t68~?s=62915-r9h6f1zm)
  was found in the Security source. The exact request marker, public client IP,
  time and HTTP 200 matched independently collected
  [ingress-nginx and frontend-proxy logs](https://146268791759.observeinc.com/workspace/41249703/worksheet/dy3lw97c~?s=62915-0hnkek8k).
- A [bank training finding](https://146268791759.observeinc.com/workspace/41249703/worksheet/rgooiru5~?s=62915-9vxjo4qa)
  referenced a rejected wire. The exact `wire_transfer_id` and demo marker
  matched [Banking/App Logs](https://146268791759.observeinc.com/workspace/41249703/worksheet/6n39jwwg~?s=62915-crh966u0)
  on `wt-app-01`, with a shared trace ID. This proves an orchestrator log
  correlation; auth-service log delivery was not independently verified.
- A shared signing key is injected via Secrets Manager into all three tasks.
  Rotate the key in the manager and force fresh deployments to load a new
  version. Do not copy secret values into commands, logs or Git.
- Banking task definitions still contain older plaintext Observe ingest
  credentials inherited from the live setup; migrating and rotating those is
  separate work. Never print complete task definitions while investigating.

The offline fixture (`generate.py`) emits `simulated_evidence` records followed
by a `simulated_detection`; those fixture IDs do not occur in live application
logs. The live runner emits **only** `simulated_detection` findings (or an
ingest-only probe) and references real requests by `request_marker` and
`wire_transfer_id`. The bank identities match
[`mainframe-simulator/network-sim/netsim/topology.yaml`](../mainframe-simulator/network-sim/netsim/topology.yaml).
The otel-demo cluster name should be checked against the live Observe resource
before ingesting. Fixed start times produce stable event IDs, so replaying the
same run is deduplicable by `event_id` in a downstream ingestion pipeline.

## Reconstructing the demo

1. Restore the banking services and existing network simulation from this
   repository. Account-side changes and secrets are not in Git; compare the
   recovery checklist before treating a fresh clone as the whole environment.
2. Provision an Observe datastream for synthetic security events in the **same
   tenant** as the banking and otel-demo logs. Keep its token in a secret manager;
   never commit it. Document the datastream name, IDs and configuration in the
   repo once created. The token is not required for offline generation.
3. If using the offline fixture, route its synthetic records to **separate
   training datasets**, never the real app log sources. For the live runner,
   route only findings to a dedicated security dataset and preserve their
   `request_marker`/`wire_transfer_id` for comparison with independently
   collected ingress and banking logs. Keep `simulation=true` visible.
4. Check the live finding's marker or transaction ID against independent bank
   app logs/spans or shop ingress logs. Offline fixture evidence is not app
   telemetry and must not be represented as such.
5. Only after those checks, add optional ingestion automation, asset inventory,
   Observe dataset definitions and a read-only investigation skill. Verify field
   mappings against actual datasets rather than copying example IDs blindly.

The live ECS simulator emits `simulated_detection` only (or `simulated_ingest_probe`
for routing checks). It never claims the app logged an event based solely on its
own HTTP response. The shop marker is in the ingress URL; the bank request is
correlated by the returned `wire_transfer_id` and a gated demo marker.

## Gaps relative to the proposed full demo

- The ECS service is deployed independently and currently paused with the token
  supplied via ECS Secrets Manager. Findings routing and the two v1
  cross-source joins were verified. No MCP investigation skill has been
  created by this directory.
- There is no Falcon integration: this is **not Falcon Event Streams output**.
  Introducing vendor-shaped events requires checking the vendor's current schema
  and labeling them as simulated, not authentic detections.
- The scenarios are behavioral anomalies, not verified CVE exposure findings.
  Before naming a CVE, verify the affected software version and platform against
  the vendor advisory and confirm the relevant image or host actually has it.
- The deployed v1 is **not** the CVE-specific Falcon/Spotlight demo originally
  envisioned. Adding such findings requires verifying vulnerable versions and
  producing corroborating app evidence; ordinary GETs and transfers are not
  evidence of a CVE exploit.
- Image builds, ECS deployment, findings routing and one controlled request
  for each application were verified. This is not proof of any CVE exposure,
  successful attack, or production CrowdStrike integration.
- The existing banking task definitions still include legacy plaintext Observe
  credentials. The deployment helper preserves those settings; migrate and
  rotate them separately. Never print complete task definitions or check them
  into Git.

After pushing reviewed images to ECR, run:

```bash
python3 security-sim/deploy_banking_evidence.py \
  --image-tag <reviewed-tag> --signing-secret-arn <ARN>
```

It registers task definitions via the AWS SDK, injects only the signing-key ARN,
preserves other current settings, and requests rollback for both services if
the rollout fails. Store previous task ARNs before running it and verify both
services and their logs afterward.
- The banking sources and CMDB are committed under `mainframe-simulator/`, but
  the account-side Observe transforms and infrastructure are not fully captured
  by this repository; consult the root `RECOVERY.md`.
# investigate-banking

# **CRITICAL**: Use this when prompted to "investigate" "wire transfer" or "banking" or "mainframe" or "network" or "WAN" or "circuit" or "router" or "switch" or "CMDB" or "ServiceNow", or the user says "show me" data regarding "account number" or "transaction id" or "wire transfer id" or "customer id", especially if they also mention "latency" or "duration" or "errors" or "error rate" or "slow" or "saturation" or "root cause".

Default to 4 hours timeframe to start, unless prompted otherwise.
Environment for everything below: `banking-demo-prod` (tag `#deployment.environment.name`).

## Overview
The Banking wire-transfer app runs in AWS (more than one region) and calls an IBM z/OS mainframe in an on-premises data center over WAN circuits. Problems can be in the **application**, the **host**, the **mainframe**, or the **network** between them. Your job is to tell these apart using the datasets below, then use the **ServiceNow CMDB** to name the affected configuration items (CIs), owners and blast radius.

**CRITICAL**: Never conclude "mainframe problem" just because the call to mainframe-api is slow. Always check the mainframe's own `query_ms` AND the network path before blaming the mainframe.

**CRITICAL**: Do not assume the topology. Discover it from the CMDB every time: for each affected service, look up its host, switch, router, WAN circuit and region in CMDB CI (`u_runs_on_host`, `u_connected_switch`, `u_switch_port`, `u_upstream_router`, `u_wan_circuit`, `u_core_switch`, `u_region`, `location`), and use CMDB Relationships for the edges (including which port connects to what, `u_port`). Base every conclusion about "what is connected to what" on those lookups.

---

## APPLICATION datasets

### Dataset: Banking/Span Signal Metrics (ID: 43210170)
- **Metric**: `span_count`
- **Metric**: `error_count`
- **Metric**: `duration_ms`
- **CRITICAL**: Tag fields are **top-level columns**, NOT nested in `tags` or `labels`:
  - `trace_id` — unique transaction identifier
  - `customerid` — customer identifier
  - `wiretransfer_id` — wire transfer identifier
  - `accountnumber` — account number identifier
- Linked to CMDB CI via `service_name` → `correlation_key` (link label "CMDB Service").

### Column Alias Rule (CRITICAL)
Because tag fields are top-level columns, using them in `group_by()` requires a **unique alias** to avoid the "attempting to overwrite existing column" error:

```
WRONG:   group_by(accountnumber:string(accountnumber))
CORRECT: group_by(acct_num:string(accountnumber))

WRONG:   group_by(customerid:string(customerid))
CORRECT: group_by(cust_id:string(customerid))
```

### Dataset: Tracing/Span (ID: 42496697) — FOR ROOT CAUSE ANALYSIS
- Kind: Interval (otel_span interface)
- Key fields:
  - `service_name` (STRING) — service that emitted the span
  - `span_name` (STRING) — operation name. **The account-service → mainframe call is `service_name = "account-service" and span_name = "mainframe-api"`.**
  - `span_type` (STRING) — e.g. "Remote call", "Service entry point"
  - `duration` (DURATION, nanoseconds) — divide by 1000000 for ms
  - `error` (BOOL) — whether the span errored
  - `status_message` (STRING) — error message text
  - `environment` (STRING) — deployment environment
  - `trace_id`, `span_id` — identifiers
  - `attributes` (OBJECT), `resource_attributes` (OBJECT)

### Dataset: Tracing/Span Event (ID: 42496695) — FOR EXCEPTION DETAILS
- Kind: Event (log interface)
- **CRITICAL**: This is where exception stack traces and detailed error messages live. Span events are NOT part of the Span dataset.
- Key fields:
  - `event_name` (STRING) — e.g., "exception"
  - `resource_attributes` (OBJECT) — contains `"service.name"`
  - `attributes` (OBJECT) — contains `"exception.type"`, `"exception.message"`, `"exception.stacktrace"`
  - `trace_id`, `span_id` — link back to parent span

### Dataset: Banking/App Logs (ID: 43226639)
** CRITICAL ** use this when asked for DOLLAR AMOUNT or MONEY or REVENUE
- Kind: Event
- Key fields:
  - `body` -- the event body in the app log
  - `trace_id` — unique transaction identifier
  - `service_name` — service where the log came from
  - `host_name` — host the service runs on (linked to CMDB CI, "CMDB Server")
  - `amount` — dollar amount for the transaction
  - `currency` — the currency of the transaction
  - `customer_id` -- the customer ID
  - `destination_bank` -- the destination bank for the wire transfer
  - `wire_transfer_id` -- the unique wire transfer id
  - `deployment_environment` -- environment tag

---

## MAINFRAME datasets

### Dataset: Banking/Mainframe Metrics (IBM zOS) (ID: 43225690)
- **Metric**: `dasd_response_ms`
- **Metric**: `buffer_pool_hit_pct`
- **Metric**: `query_ms` — time DB2 spent on the query **inside** the mainframe. If this is flat while the app's call to mainframe-api is slow, the delay is in the network, NOT the mainframe.
- **CRITICAL**: Tag fields are **top-level columns**, NOT nested in `tags` or `labels`:
  - `trace_id` — unique transaction identifier
  - `cust` — customer identifier
  - `txid` — wire transfer identifier
  - `acct` — account number identifier
  - `wait_reason` -- if a delay 'reason' was logged (IOWAIT, DASDWAIT)
  - `deployment_environment` -- environment tag
  - `hostname` — mainframe LPAR name, linked to CMDB CI

### Dataset: Banking/Mainframe Logs (IBM zOS) (ID: 43225555) — FOR ROOT CAUSE ANALYSIS
** CRITICAL ** use this when presenting actual log events to the user
- Kind: Event
- Key fields:
  - `message` -- the event message in the mainframe log
  - `trace_id` — unique transaction identifier
  - `cust` — customer identifier
  - `txid` — wire transfer identifier
  - `acct` — account number identifier
  - `wait_reason` -- if a delay 'reason' was logged
  - `deployment_environment` -- environment tag
- Background noise: a small, steady rate of DB2 timeouts (SQLCODE -911) and deadlocks (-913) is NORMAL at all hours. Only treat mainframe errors as a cause if they rise above the usual baseline at the same time as the symptom.

---

## HOST dataset

### Dataset: Banking/Host Metrics (ID: 43411477)
- Kind: Metric (metric interface: `metric`, `value`)
- **Metrics**: `system.cpu.utilization` (0-1, by `cpu`, `state`), `system.memory.usage` (bytes), `system.memory.utilization` (0-1), `system.filesystem.usage` (bytes), `system.filesystem.utilization` (0-1, by `mountpoint`)
- Key fields: `host_name`, `host_ip`, `aws_region`, `os_type`, `environment`
- Tags: `#host.name`, `#host.ip`, `#deployment.environment.name`
- Linked to CMDB CI via `host_name` ("CMDB Server").
- Use this to RULE OUT host problems (CPU or memory saturation) before blaming the network or the app.

---

## NETWORK datasets

### Dataset: Banking/Device SNMP Metrics (ID: 43411507)
- Kind: Metric (metric interface: `metric`, `value`)
- Device roles (`device_role`): `tor-switch`, `wan-router`, `core-switch` (query distinct `device_name` for the inventory)
- **Metrics**:
  - `network.interface.io` (bytes counter, by `interface_name`, `direction` = receive/transmit) — use `rate()` then `*8` for bits/s. Links are 10 Gbps.
  - `network.interface.errors`, `network.interface.discards` (packets counter, by `interface_name`, `direction`)
  - `network.interface.oper_status` (1 = up, 2 = down), `network.interface.speed` (Mbit/s)
  - `network.bgp.peer.state` (6 = established; anything else = down/flapping), by `bgp_peer`
  - `network.ipsla.rtt`, `network.ipsla.jitter` (ms, by `ipsla_probe`) — WAN routers only; round trip from the router to the data center
  - `network.device.uptime` (centiseconds)
- Key fields: `device_name`, `device_ip`, `device_role`, `interface_name`, `direction`, `bgp_peer`, `ipsla_probe`, `environment`
- Tags: `#network.device.name`, `#deployment.environment.name`
- Linked to CMDB CI via `device_name` ("CMDB Device").

### Dataset: Banking/Device Netflow Logs (ID: 43411494) — FOR "WHO IS SENDING THE TRAFFIC"
** CRITICAL ** use this whenever a link is saturated or busy, to find the TOP TALKERS (source host, destination host, port). This IS flow-level data; always query it before saying the traffic source is unknown.
- Kind: Event (NetFlow v9 flow records)
- Key fields:
  - `device_name` — device that exported the flow (switches and WAN routers)
  - `src_ip`, `src_port`, `dst_ip`, `dst_port`, `protocol`
  - `src_ci`, `dst_ci` — CMDB CI name for the source and destination IP
  - `bytes`, `packets`, `flow_start`, `flow_end`, `flow_duration`, `tcp_flags`, `in_if`, `out_if`, `flow_type`
- Tags: `#host.ip` (src_ip and dst_ip), `#host.name` (src_ci and dst_ci), `#network.device.name`
- Linked to CMDB CI: "CMDB Device" (device_name), "Source CI" (src_ci), "Destination CI" (dst_ci).

### Dataset: Banking/Device SNMP Traps (ID: 43411484)
- Kind: Event
- Key fields: `device_name`, `device_ip`, `device_role`, `trap_name`, `severity`, `interface_name`, `if_oper_status`, `bgp_peer_state`, `config_user`, `varbinds`, `environment`
- `trap_name` values: `linkDown` / `linkUp`, `bgpBackwardTransition` / `bgpEstablished`, `ciscoConfigManEvent` (config change, see `config_user`), `authenticationFailure`
- Background noise (NORMAL, ignore unless they line up with the symptom): `authenticationFailure` all day, `ciscoConfigManEvent` by `svc-netbackup` (scheduled config backup), occasional `linkDown`/`linkUp` on spare/out-of-band ports. Establish what is routine by comparing with the hours before the incident.
- Worth flagging: config changes by anyone other than `svc-netbackup`, and `bgpBackwardTransition` on a WAN router.
- Linked to CMDB CI via `device_name` ("CMDB Device").

---

## CMDB (ServiceNow) reference tables

### Dataset: Reference Tables/Banking/CMDB CI (ID: 43413762) — cmdb_ci
- Kind: Table. **Primary key: `correlation_key`** = the name used in telemetry (service name, host name, device name or circuit name). `correlation_key_type` says which (`service.name`, `host.name`, `network.device.name`, `network.circuit.name`).
- Key fields: `name`, `sys_class_name`, `ci_category` (Server, Network, Application Service, ...), `ip_address`, `location`, `u_region`, `operational_status`, `business_criticality`, `business_service`, `support_group`, `managed_by`, `u_change_window`, `short_description`
- **Path fields (use these to walk the dependency chain):** `u_runs_on_host`, `u_runs_on_host_ip`, `u_connected_switch`, `u_switch_port`, `u_upstream_router`, `u_wan_circuit`, `u_core_switch`, `u_depends_on` (`;`-separated list of services)
- Check `operational_status` before expecting telemetry from a CI: Non-Operational CIs are not expected to report.

### Dataset: Reference Tables/Banking/CMDB Relationships (ID: 43411563) — cmdb_rel_ci
- Kind: Table. One row per relationship edge.
- Key fields: `parent_name`, `parent_class`, `type` ("Runs on::Runs", "Depends on::Used by", "Connects to::Connected by"), `child_name`, `child_class`, `u_port`
- Use to list everything upstream or downstream of a CI (blast radius), e.g. every service that runs on hosts behind a given circuit.

---

## Possible visualizations

### Viz 1: Error rate (percentage) - by Environment
Use `error_count` metric for query A, and `span_count` metric for query B.

```opal
@A <- @"Banking/Span Signal Metrics" {
    filter #deployment.environment.name = "banking-demo-prod"
    align A_error_count_sum:avg(m("error_count"))
    aggregate A_error_count_sum:sum(A_error_count_sum), group_by(#deployment.environment.name)
}
@B <- @"Banking/Span Signal Metrics" {
    filter #deployment.environment.name = "banking-demo-prod"
    align B_span_count_sum:avg(m("span_count"))
    aggregate B_span_count_sum:sum(B_span_count_sum), group_by(#deployment.environment.name)
}
@C <- @A {
    union @B
    aggregate A: any_not_null(A_error_count_sum), B: any_not_null(B_span_count_sum), group_by(#deployment.environment.name)
    make_col C_formula: A/B
    fill C_formula:0
}
<- @C {}
```
Dataset: Banking/Span Signal Metrics (43210170)
**CRITICAL** Visualize as a LINE CHART

### Viz 2: Error rate (percentage) - by Service
Same as Viz 1 but replace every `#deployment.environment.name` in `group_by()` with `#service.name`.
Dataset: Banking/Span Signal Metrics (43210170)
**CRITICAL** Visualize as a LINE CHART

### Viz 3: Root Cause — Service Graph
Use the ServiceMap tool with:
- `environment`: "banking-demo-prod"
- `kpiType`: "Errors" (and then "Latency")

Start at wire-orchestrator and follow its downstream dependencies (confirm them with CMDB `u_depends_on`). Identify the edge with high error rate or elevated P95 latency.

### Viz 4: Root Cause — Error Span Analysis (run in parallel with Viz 3)
```opal
filter environment = "banking-demo-prod" and error = true
statsby error_count:count(), group_by(svc:service_name, operation:span_name, error_msg:status_message)
sort desc(error_count)
```
Dataset: Tracing/Span (42496697)

### Viz 5: Root Cause — Exception Events (run in parallel with Viz 3 & 4)
```opal
filter string(resource_attributes."deployment.environment") = "banking-demo-prod"
statsby count:count(), group_by(svc:string(resource_attributes."service.name"), event_name)
sort desc(count)
```
Dataset: Tracing/Span Event (42496695)

### Viz 6: Money Transfer Trend Over Time (by grouping)
by customer ID:
```opal
filter not is_null(#customer.id)
timechart A_amount_sum:sum(amount), group_by(#customer.id)
fill A_amount_sum:0
```
by destination bank:
```opal
filter not is_null(#destination.bank)
timechart A_amount_sum:sum(amount), group_by(#destination.bank)
fill A_amount_sum:0
```
Dataset: Banking/App Logs (43226639)
Visualize as bar chart, x: valid_from, y: A_amount_sum

### Viz 7: Biggest money transfers
```opal
statsby A_amount_max:max(amount), group_by(#trace.id, #wire.transfer.id)
sort desc(A_amount_max)
```
Dataset: Banking/App Logs (43226639)
Visualize as table

### Viz 8: Mainframe internal query latency
Chart each of `query_ms`, `dasd_response_ms`, `buffer_pool_hit_pct` separately:
```opal
align A_query_ms:avg(m("query_ms"))
aggregate A_query_ms:avg(A_query_ms), group_by(#deployment.environment.name)
fill A_query_ms:0
```
Dataset: Banking/Mainframe Metrics (IBM zOS) (43225690)
Visualize as line chart

### Viz 9: App → Mainframe call latency (THE KEY SYMPTOM)
Median and P95 of the account-service → mainframe-api remote call. Compare with the same hours before the incident. A sustained jump in the MEDIAN (not just P95) means every request on that path is slow — think NETWORK first, then compare with Viz 8.
```opal
filter environment = "banking-demo-prod" and service_name = "account-service" and span_name = "mainframe-api"
make_col dur_ms:duration/1000000
timechart 15m, p50_ms:median(dur_ms), p95_ms:percentile(dur_ms, 0.95), calls:count(), group_by()
```
Dataset: Tracing/Span (42496697)
Visualize as line chart, y: p50_ms and p95_ms

### Viz 10: Host health (rule out infrastructure)
```opal
filter state != "idle"
align 5m, cpu_avg:avg(m("system.cpu.utilization"))
aggregate cpu_util:sum(cpu_avg), group_by(host_name)
```
`cpu_util` is summed across cores (e.g. 5.8 = about 5.8 cores busy) — look for a sudden change, not the absolute value. Repeat with `system.memory.utilization` (no `state` filter, alias e.g. `mem_avg`).
**CRITICAL**: alias names in `align` must not match existing columns (`cpu`, `state`, `device` are columns).
Dataset: Banking/Host Metrics (43411477)
Visualize as line chart grouped by host_name

### Viz 11: WAN / interface throughput (Gbps)
Compare with the link speed (`network.interface.speed`); sustained throughput near line rate = saturated.
```opal
filter device_role = "wan-router" or device_role = "core-switch"
align 5m, bps:rate(m("network.interface.io"))
aggregate gbps:sum(bps)*8/1000000000, group_by(device_name, interface_name, direction)
```
Dataset: Banking/Device SNMP Metrics (43411507)
Visualize as line chart grouped by device_name, interface_name, direction

### Viz 12: WAN latency (IP SLA RTT and jitter)
Compare each router with its own RTT before the incident; a multi-fold rise is significant.
```opal
align 5m, rtt:avg(m("network.ipsla.rtt"))
aggregate rtt_ms:avg(rtt), group_by(device_name, ipsla_probe)
```
Repeat with `network.ipsla.jitter`.
Dataset: Banking/Device SNMP Metrics (43411507)
Visualize as line chart grouped by device_name

### Viz 13: Interface errors, drops and BGP state
```opal
align 5m, discards:rate(m("network.interface.discards")), errors:rate(m("network.interface.errors"))
aggregate discards_pps:sum(discards), errors_pps:sum(errors), group_by(device_name, interface_name)
filter discards_pps > 1 or errors_pps > 1
```
**CRITICAL**: `m()` takes a constant metric name — use one `m("...")` per metric, never `m(metric)`.
Low, steady error rates that are present at all hours (check the hours before the incident) are background noise. Hundreds of discards/s on BOTH ends of one link at the same time as the symptom = congestion. Use CMDB Relationships (`u_port`) to find which ports are the two ends of a link.
For BGP, use `network.bgp.peer.state` with `avg()` grouped by `device_name, bgp_peer` (6 = established).
Dataset: Banking/Device SNMP Metrics (43411507)

### Viz 14: Top talkers (who is filling the link)
```opal
filter device_name = "<saturated device>"
statsby gbytes:sum(bytes)/1000000000, flows:count(), group_by(src_ci, src_ip, dst_ci, dst_ip, dst_port)
sort desc(gbytes)
limit 10
```
Set `device_name` to the saturated device you found in Viz 11. For the time pattern, use `timechart 15m, gbytes:sum(bytes)/1000000000, group_by(src_ci, dst_ci)` instead.
Dataset: Banking/Device Netflow Logs (43411494)
Visualize as table (and line chart for the time pattern)

### Viz 15: Network events (traps)
```opal
filter trap_name != "authenticationFailure"
filter not (trap_name = "ciscoConfigManEvent" and config_user = "svc-netbackup")
statsby n:count(), first_seen:min(timestamp), last_seen:max(timestamp), group_by(device_name, trap_name, severity, interface_name, config_user)
sort desc(n)
```
Dataset: Banking/Device SNMP Traps (43411484)
Visualize as table

### Viz 16: CMDB context for affected CIs
```opal
filter correlation_key = "<ci 1>" or correlation_key = "<ci 2>" or correlation_key = "<ci 3>"
pick_col correlation_key, sys_class_name, ip_address, location, u_runs_on_host, u_connected_switch, u_upstream_router, u_wan_circuit, u_depends_on, support_group, business_criticality, operational_status, u_change_window
```
Replace the names with the CIs you found (services from spans, hosts from host metrics or NetFlow `src_ci`/`dst_ci`, devices from SNMP).
Dataset: Reference Tables/Banking/CMDB CI (43413762)
Visualize as table

### Viz 17: Blast radius (everything that depends on a network path)
Find all services and hosts whose path crosses a given circuit or router:
```opal
filter u_wan_circuit = "<circuit>" or u_upstream_router = "<router>"
pick_col correlation_key, sys_class_name, u_runs_on_host, u_connected_switch, u_upstream_router, u_wan_circuit, business_criticality, support_group
```
Dataset: Reference Tables/Banking/CMDB CI (43413762)
For explicit edges, query Reference Tables/Banking/CMDB Relationships (43411563) filtered on `parent_name` or `child_name`.
Visualize as table

### Viz 18: Business impact — wire transfers delayed or failed, and dollars affected (over time)
Every wire transfer is one `POST /api/v1/wire-transfer` entry span on wire-orchestrator (end-to-end duration + error) and one "Wire transfer initiated" log in App Logs (`amount`, `wire_transfer_id`), sharing `trace_id`.
**CRITICAL**: Spans (Interval) and logs (Event) cannot be joined directly — aggregate each side by `trace_id` with `statsby` first, then `join`, exactly as below.
SLA: a transfer is "delayed" if end-to-end time exceeds 8 s. Compare the delayed share with the hours before the incident.
```opal
@tx <- @"Banking/App Logs" {
  filter service_name = "wire-orchestrator" and not is_null(amount)
  statsby amount:max(amount), wire_id:any(wire_transfer_id), group_by(trace_id)
}
@sp <- @"Tracing/Span" {
  filter environment = "banking-demo-prod" and service_name = "wire-orchestrator" and span_name = "POST /api/v1/wire-transfer"
  statsby started:min(start_time), dur_ms:max(duration)/1000000, failed:max(if(error, 1, 0)), group_by(trace_id)
}
<- @sp {
  join on(trace_id = @tx.trace_id), amount:@tx.amount, wire_id:@tx.wire_id
  make_col outcome:if(failed = 1, "failed", if(dur_ms > 8000, "delayed (>8s SLA)", "on time"))
  make_col hour:format_time(started, "YYYY-MM-DD HH24:00", "UTC")
  statsby transfers:count(), usd:round(sum(amount),0), group_by(hour, outcome)
  sort asc(hour)
}
```
Datasets: Tracing/Span (42496697) + Banking/App Logs (43226639)
Visualize as stacked bar chart, x: hour, y: transfers (and a second chart with y: usd), group: outcome
Also compare total transfers per hour inside vs. outside the incident: a DROP in hourly volume means transfers were queued/backlogged, not just slow.

### Viz 19: Business impact — totals for the incident window (KPI)
Same pipeline as Viz 18, but replace the last two lines with:
```opal
  statsby transfers:count(), usd:round(sum(amount),0), avg_sec:round(avg(dur_ms)/1000,1), group_by(outcome)
```
Set the time range to the incident window you identified. For the biggest delayed transfers, instead use:
```opal
  filter dur_ms > 8000 or failed = 1
  pick_col trace_id, wire_id, amount, dur_ms, started
  sort desc(amount)
  limit 20
```
Visualize as single stat / KPI cards (delayed count, delayed USD, failed count, failed USD), and table for the biggest transfers.
The affected business service is "Wire Transfer Platform" (CMDB CI `business_service`).

### Viz 20: What went silent (missing telemetry, e.g. region outage)
Last time each host and each network device reported. Healthy sources show silent_min around 1 (ingest delay); anything above ~3 while others are current is silent.
```opal
statsby last_seen:max(timestamp), group_by(host_name, aws_region)
make_col silent_min:round(float64(int64(now() - last_seen)) / 60000000000, 1)
sort desc(silent_min)
```
Dataset: Banking/Host Metrics (43411477). Repeat on Banking/Device SNMP Metrics (43411507) with `group_by(device_name, device_role)`, and on Tracing/Span (42496697) with `filter environment = "banking-demo-prod"`, `statsby last_seen:max(start_time), group_by(service_name)`.
Then look up the silent names in CMDB CI (Viz 16) and group by `u_region` and `location`. Also check `operational_status`: only Operational CIs are expected to report.
For the edge of the outage, chart wire-orchestrator client-span errors by `span_name` (Viz 4) and NetFlow SYN-only flows:
```opal
filter tcp_flags = 2
statsby attempts:count(), group_by(src_ci, dst_ci, dst_port)
sort desc(attempts)
```
Dataset: Banking/Device Netflow Logs (43411494)
Visualize as tables

---

## Execution Strategy

Assess the user prompt to understand which Viz to produce.
- Money / transfers / customers → Viz 6, 7.
- "How many transfers affected", "dollars delayed", "business impact", "SLA" → Viz 18, 19.
- "Outage", "region down", "no data", "stopped reporting", "missing" → Viz 20, then 16, 17, 18, 19.
- App errors → Viz 1, 2, 4, 5.
- "Root cause", "investigate", "slow", "latency", or any alert on a banking service → run the **triage flow** below.
- Network / WAN / circuit / router questions → Viz 11, 12, 13, 14, 15, then 16/17 for CMDB context.

### Triage flow (run steps in parallel where possible)
1. **Symptom**: Viz 9 (app → mainframe call latency), Viz 2 (error rate by service), Viz 3 (service graph), and Viz 20 (anything that stopped reporting). Note the exact start/end time of the symptom.
2. **Rule out the app and mainframe**: Viz 4, Viz 5, Viz 8. If mainframe `query_ms` is flat while Viz 9 is high, the mainframe is NOT the cause.
3. **Rule out hosts**: Viz 10 for the hosts that run the affected service (get them from the CMDB, `u_runs_on_host`).
4. **Check the network path**: use the CMDB (Viz 16) to get the affected service's `u_connected_switch`, `u_upstream_router` and `u_wan_circuit`, then run Viz 11, 12, 13, 15 for those devices. Compare the timing with the symptom.
5. **Find the cause of any saturation**: Viz 14 on the saturated device. Name the source and destination CIs.
6. **Context and impact**: Viz 16 for the source CI, destination CI and affected services (owner = `support_group`, criticality, change window), and Viz 17 for every other service on the same path.
7. **Business impact**: Viz 18 and Viz 19 for the incident window — how many wire transfers were delayed or failed, how many dollars they carried, and whether hourly volume dropped. Always include this in a root cause answer.

## **CRITICAL**: Interpreting Results (root cause)

- **Network problem** signature: app → mainframe call latency rises for EVERY request (median goes up, not just the tail) + mainframe `query_ms` flat + hosts healthy + a WAN interface near line rate and/or IP SLA RTT up sharply + matching discards on both ends of the same link (find the two ends via CMDB Relationships). Then the NetFlow top talker tells you WHY.
- **Mainframe problem** signature: mainframe `query_ms` / `dasd_response_ms` rise, `buffer_pool_hit_pct` drops, `wait_reason` appears (IOWAIT, DASDWAIT), timeouts or deadlocks in Mainframe Logs rise above baseline — while the network looks normal.
- **Host problem** signature: CPU or memory utilization high on the host running the slow service (CMDB `u_runs_on_host`), network and mainframe normal.
- **Application problem** signature: errors concentrated in one service's spans with a dominant `status_message` / `exception.type`, with infra and network normal.
- Only one region affected → use the CMDB to list each region's hosts, switch, router and circuit, and compare the two paths side by side.
- Very large flows that start and stop at the same times every day, from a data-center system to an AWS host, indicate a scheduled replication or batch job saturating the circuit — not an outage or an attack. Check the same window on previous days to confirm it recurs.
- **Region outage** signature: telemetry STOPS rather than getting worse. Many CIs go silent at the same moment — spans and logs from services, Host Metrics for hosts, SNMP metrics, traps and NetFlow from network devices — while other CIs keep reporting. Look at the edge of the hole for confirmation: callers' connection errors to the silent services (transfers fail fast instead of being delayed), connection attempts in NetFlow that get no reply (SYN-only, `tcp_flags = 2`), and `linkDown` traps from surviving devices on ports that face the silent side (identify what those ports connect to via CMDB Relationships `u_port`). Then group ALL the silent CIs — hosts, services and network devices — by CMDB `u_region` / `location`. If they all share one region and nothing in other regions went silent, call it a regional outage — do not report it as many separate failures, and do not blame a single circuit or device: a circuit or device failure would leave the hosts behind it still reporting their own telemetry.
- In the final answer, always: state the layer (network / host / mainframe / app), name the CIs from the CMDB (device, circuit, source and destination hosts), the owning `support_group`, the affected business services, the time window, and the business impact (transfers delayed/failed and USD affected, compared with normal).
- Network congestion usually DELAYS wire transfers rather than failing them: expect the "delayed" share to jump well above its usual level and hourly volume to drop, with failures near zero. Report delayed USD as "dollars whose settlement was delayed", not "dollars lost".

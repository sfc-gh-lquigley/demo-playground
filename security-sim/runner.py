"""Bounded, explicitly simulated security observations for owned demo apps."""

import json
import hashlib
import hmac
import logging
import os
import re
import signal
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from uuid import uuid5, NAMESPACE_URL


LOG = logging.getLogger("security-sim")
STOP = False
SCENARIOS = ("shop-edge", "bank-transfer")
MANUAL_SCENARIOS = SCENARIOS + ("ingest-probe",)


def utc_now():
    return datetime.now(timezone.utc)


def request_json(url, payload=None, headers=None):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        url, data=data, headers=headers or {}, method="POST" if data else "GET"
    )
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, request, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=20) as response:
            body = response.read(65536)
            content_type = response.headers.get("Content-Type", "")
            return response.status, json.loads(body) if body and "application/json" in content_type else {}
    except urllib.error.HTTPError as exc:
        # 4xx errors are deterministic configuration/data errors. Only 5xx
        # ingest errors are worth retrying; never log response bodies or tokens.
        if payload is not None and "Authorization" in (headers or {}):
            if 500 <= exc.code < 600:
                raise RuntimeError("Observe ingest returned HTTP " + str(exc.code)) from None
            raise ValueError("Observe ingest rejected HTTP " + str(exc.code)) from None
        raise RuntimeError("Demo application returned HTTP " + str(exc.code)) from None


def validate_observe_url(collect_url):
    parsed = urllib.parse.urlparse(collect_url)
    if (parsed.scheme != "https" or not parsed.hostname or
            not re.fullmatch(r"[0-9]{12}\.collect\.observeinc\.com", parsed.hostname) or
            parsed.path != "/v1/http/security-sim/findings" or parsed.username or parsed.password or
            parsed.query or parsed.fragment or parsed.port not in (None, 443)):
        raise ValueError("Expected an Observe HTTPS collect URL ending /v1/http/security-sim/findings")


def observe_events(events, collect_url, token, transport=request_json):
    """Ingest only into the configured Observe HTTP endpoint; no arbitrary URLs."""
    validate_observe_url(collect_url)
    if not token:
        raise ValueError("OBSERVE_TOKEN is required for ingestion")
    status, response = transport(collect_url, events, {
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
        "X-Observe-Target-Package": "Security",
    })
    if status < 200 or status >= 300:
        raise RuntimeError("Observe ingest returned HTTP " + str(status))
    if response.get("ok") is False:
        raise RuntimeError("Observe ingest rejected events")


def event(kind, scenario, run_id, timestamp, **fields):
    return {
        "timestamp": timestamp.isoformat(), "simulation": True,
        "source": "security-sim", "producer": "security-sim",
        "security_stream": "findings", "schema_version": "1.0",
        "event_type": kind,
        "scenario_id": scenario, "run_id": run_id,
        "event_id": str(uuid5(NAMESPACE_URL, f"{run_id}:{scenario}:{kind}")),
        "finding_id": str(uuid5(NAMESPACE_URL, f"{run_id}:{scenario}:finding")),
        **fields,
    }


def task_public_ip(metadata_url=None, ec2_client=None, transport=request_json):
    """Resolve the running task's egress IP through ECS metadata and its ENI."""
    metadata_url = metadata_url or os.getenv("ECS_CONTAINER_METADATA_URI_V4", "")
    if not re.fullmatch(r"http://169\.254\.170\.2/v4/[A-Za-z0-9_-]+", metadata_url):
        return None
    if ec2_client is None:
        import boto3
        ec2_client = boto3.client("ec2", region_name=os.getenv("AWS_REGION", "us-west-2"))
    _, task = transport(metadata_url + "/task")
    addresses = [ip for container in task.get("Containers", [])
                 for network in container.get("Networks", [])
                 for ip in network.get("IPv4Addresses", [])]
    if not addresses:
        return None
    interfaces = ec2_client.describe_network_interfaces(Filters=[
        {"Name": "addresses.private-ip-address", "Values": [addresses[0]]}
    ])["NetworkInterfaces"]
    return next((nic.get("Association", {}).get("PublicIp") for nic in interfaces
                 if nic.get("Association", {}).get("PublicIp")), None)


def shop_edge(run_id, shop_url, transport=request_json):
    """Only a normal GET of the owned shop root; marker is visible in access logs."""
    parsed = urllib.parse.urlparse(shop_url)
    if (parsed.scheme != "https" or parsed.hostname != "astronomyshop.observe-demo.com" or
            parsed.path not in ("", "/") or parsed.port not in (None, 443) or
            parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError("SHOP_URL must be the owned HTTPS shop origin")
    marker = "security-sim-" + run_id
    url = shop_url.rstrip("/") + "/?demo_request_id=" + urllib.parse.quote(marker)
    observed_at = utc_now()
    status, _ = transport(url)
    if status != 200:
        raise RuntimeError("Shop demo root did not return HTTP 200")
    # Resolve only in Fargate. Ingress may still see a proxy/NAT address; match
    # the real ingress access log before making an IP-based claim.
    source_ip = None
    try:
        source_ip = task_public_ip()
    except Exception:
        LOG.warning("Unable to resolve ECS task public IP; no IP match claimed")
    # Never invent an ingress record. This is a request observation from the
    # simulator; the ingress log must be checked independently before demoing.
    finding = event("simulated_detection", "shop-edge", run_id, utc_now(),
                    application="otel-demo", cluster_name="astronomy-shop-prod",
                    service_name="frontend-proxy", target_service="frontend-proxy",
                    request_marker=marker, request_time=observed_at.isoformat(), http_status=status,
                    source_ip=source_ip, source_ip_provenance="ecs_public_eni" if source_ip else None,
                    classification="edge_activity_review", severity="low",
                    message="Controlled shop edge request for investigation training",
                    claim="http_response_seen_by_simulator; check_ingress_log_independently")
    return [finding]


def bank_transfer(run_id, bank_url, transport=request_json):
    """One benign demo wire through the normal orchestrator; no attack behavior."""
    parsed = urllib.parse.urlparse(bank_url)
    if (parsed.scheme != "http" or parsed.hostname != "wire-orchestrator.wire-transfer.local" or
            parsed.port != 8000 or parsed.path or parsed.query or parsed.fragment or
            parsed.username or parsed.password):
        raise ValueError("BANK_URL must be the private demo orchestrator origin")
    customer = "CUST-0001"
    request = {
        "customer_id": customer, "source_account": "1234567890",
        "destination_account": "9876543210", "destination_bank_swift": "WFBIUS6S",
        "beneficiary_name": "Demo Training", "amount": 1200.00,
        "currency": "USD", "purpose": "Demo security correlation",
        "demo_request_id": "security-sim-" + run_id,
    }
    secret = os.getenv("SECURITY_DEMO_SIGNING_KEY", "")
    if not secret:
        raise RuntimeError("Bank training signing key is not configured")
    request["demo_issued_at"] = int(time.time())
    request["demo_signature"] = hmac.new(secret.encode(),
        f"{request['demo_request_id']}:{customer}:{request['demo_issued_at']}".encode(), hashlib.sha256).hexdigest()
    observed_at = utc_now()
    status, result = transport(bank_url + "/api/v1/wire-transfer", request,
                               {"Content-Type": "application/json"})
    transfer_id = result.get("wire_transfer_id")
    if status != 200 or not transfer_id:
        raise RuntimeError("Demo banking service did not return a wire transfer ID")
    if (result.get("status") != "REJECTED" or
            result.get("details", {}).get("reason") != "demo_training_rejection"):
        raise RuntimeError("Demo transfer was not rejected by authentication")
    finding = event("simulated_detection", "bank-transfer", run_id, utc_now(),
                    application="wire-transfer", service_name="wire-orchestrator",
                    target_service="wire-orchestrator", request_marker=request["demo_request_id"],
                    request_time=observed_at.isoformat(), http_status=status,
                    target_host_name="wt-app-01", target_host_ip="10.10.1.11",
                    wire_transfer_id=transfer_id, customer_id=customer,
                    classification="transfer_review", severity="low",
                    message="Controlled demo wire for security investigation training",
                    transfer_status=result.get("status"),
                    claim="http_response_seen_by_simulator; check_bank_app_logs_independently")
    return [finding]


def run_scenario(scenario, run_id, config, transport=request_json):
    if scenario == "ingest-probe":
        return [event("simulated_ingest_probe", scenario, run_id, utc_now(),
                      application="security-sim", message="Ingest routing check; no application request")]
    if scenario == "shop-edge":
        return shop_edge(run_id, config["shop_url"], transport)
    if scenario == "bank-transfer":
        return bank_transfer(run_id, config["bank_url"], transport)
    raise ValueError("Unknown scenario: " + scenario)


def send_with_retry(events, config, transport=request_json, sleep=time.sleep):
    for attempt in range(3):
        try:
            observe_events(events, config["collect_url"], config["token"], transport)
            LOG.info("Ingested %d simulated findings for run %s", len(events), events[0].get("run_id", "unknown"))
            return
        except (urllib.error.URLError, TimeoutError, RuntimeError) as exc:
            if attempt == 2:
                raise
            LOG.warning("Observe ingest failed (%s), retrying", type(exc).__name__)
            sleep(2 ** attempt)


def run_once(scenario, run_id, config, transport=request_json, sleep=time.sleep):
    if config["dry_run"]:
        LOG.info("Dry run: skipping application request and Observe ingestion: %s", scenario)
        return []
    if not config["token"] or not config["collect_url"]:
        LOG.warning("Ingestion not configured; skipping application request: %s", scenario)
        return []
    # Reject misconfigured destinations before issuing any application request.
    validate_observe_url(config["collect_url"])
    events = run_scenario(scenario, run_id, config, transport)
    send_with_retry(events, config, transport, sleep)
    return events


def claim_run(ssm, parameter, run_key):
    """Claim a slot before sending any requests (at most once across restarts)."""
    name = parameter + "/runs/" + run_key
    try:
        ssm.put_parameter(Name=name, Type="String", Value="claimed", Overwrite=False)
    except ssm.exceptions.ParameterAlreadyExists:
        return False
    return True


def routing_ready(ssm, parameter):
    try:
        return ssm.get_parameter(Name=parameter)["Parameter"]["Value"].strip() == "true"
    except Exception:
        LOG.warning("Routing-ready parameter unavailable; app scenarios remain paused")
        return False


def handle_stop(*_):
    global STOP
    STOP = True


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    signal.signal(signal.SIGTERM, handle_stop)
    signal.signal(signal.SIGINT, handle_stop)
    region = os.getenv("AWS_REGION", "us-west-2")
    parameter = os.getenv("SCENARIO_PARAM", "/security-sim/scenario")
    ready_parameter = os.getenv("ROUTING_READY_PARAM", "/security-sim/routing-verified")
    config = {
        "shop_url": os.getenv("SHOP_URL", "https://astronomyshop.observe-demo.com"),
        "bank_url": os.getenv("BANK_URL", "http://wire-orchestrator.wire-transfer.local:8000"),
        "collect_url": os.getenv("OBSERVE_COLLECT_URL", ""),
        "token": os.getenv("OBSERVE_TOKEN", ""),
        "dry_run": os.getenv("DRY_RUN", "true").lower() != "false",
    }
    interval = max(3600, int(os.getenv("INTERVAL_SECONDS", "21600")))
    import boto3
    ssm = boto3.client("ssm", region_name=region)
    LOG.info("Simulator started (dry_run=%s, interval=%ss)", config["dry_run"], interval)
    while not STOP:
        try:
            response = ssm.get_parameter(Name=parameter)["Parameter"]
            mode = response["Value"].strip()
            version = response["Version"]
            if mode == "auto":
                slot = int(time.time() // interval)
                scenario = SCENARIOS[slot % len(SCENARIOS)]
                run_key = f"auto-{slot}"
            elif mode in MANUAL_SCENARIOS:
                scenario = mode
                run_key = f"manual-{version}"
            elif mode != "paused" and mode not in MANUAL_SCENARIOS:
                LOG.warning("Unknown mode; paused: %s", mode)
            if mode == "auto" or mode in MANUAL_SCENARIOS:
                if config["dry_run"] or not (config["token"] and config["collect_url"]):
                    LOG.info("Not claiming run %s while dry-run or ingest is unconfigured", run_key)
                elif mode != "ingest-probe" and not routing_ready(ssm, ready_parameter):
                    LOG.info("Not claiming app scenario %s before findings route verification", run_key)
                elif claim_run(ssm, parameter, run_key):
                    run_once(scenario, str(uuid5(NAMESPACE_URL, run_key)), config)
        except Exception:
            LOG.exception("Simulator cycle failed; will retry next poll")
        for _ in range(30):
            if STOP:
                break
            time.sleep(1)


if __name__ == "__main__":
    main()
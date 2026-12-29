#!/usr/bin/env python3
"""
Mainframe API Simulator

Simulates a CICS/DB2 mainframe system with z/OS style logs.
NO OpenTelemetry TRACING - this represents a legacy system.
BUT sends logs to OTEL collector for observability.
"""
import os
import random
import time
from datetime import datetime, timezone
from flask import Flask, request, jsonify
import logging

# Custom HTTP logging to Observe (simulates FluentBit/Splunk forwarder)
import json
import requests
from threading import Thread, Lock
from queue import Queue

import netfault

class ObserveHTTPHandler(logging.Handler):
    """
    Custom handler that sends logs to Observe HTTP endpoint.
    Simulates a separate log collection path (FluentBit, Splunk forwarder, etc.)
    """
    def __init__(self, endpoint, token):
        super().__init__()
        self.endpoint = endpoint
        self.token = token
        self.queue = Queue(maxsize=100)
        self.lock = Lock()
        self.session = requests.Session()
        self.session.headers.update({
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json',
        })
        
        # Start background thread to batch and send logs
        self.thread = Thread(target=self._send_logs_worker, daemon=True)
        self.thread.start()
    
    def emit(self, record):
        """Queue log record for batched sending"""
        import sys
        print(f"[EMIT] ObserveHTTPHandler.emit() called! record={record.getMessage()[:50]}", file=sys.stderr, flush=True)
        try:
            # Build log entry with structured attributes
            log_entry = {
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'level': record.levelname,
                'message': record.getMessage(),
                'service': 'mainframe-api',
                'deployment_environment': os.getenv('DEPLOYMENT_ENVIRONMENT', 'banking-demo-prod'),
                'host.name': os.getenv('HOST_NAME', 'ZPRD01'),
                'host.ip': os.getenv('HOST_IP', '10.50.0.10'),
            }
            
            # Add structured fields from extra dict
            for field in ['txid', 'cust', 'acct', 'query_ms', 'dasd_response_ms',
                         'buffer_pool_hit_pct', 'db2_subsys', 'db2_corr', 'wait_reason',
                         'transaction_id', 'component', 'error_code']:
                if hasattr(record, field):
                    log_entry[field] = getattr(record, field)
            
            self.queue.put(log_entry)
            print(f"[QUEUE] Queued log, queue size: {self.queue.qsize()}", file=sys.stderr, flush=True)
        except Exception as e:
            print(f"[QUEUE] Error queueing log: {e}", file=sys.stderr, flush=True)
            self.handleError(record)
    
    def _send_logs_worker(self):
        """Background worker that batches and sends logs"""
        import sys
        import time
        print("[WORKER] Log sender thread started", file=sys.stderr, flush=True)
        batch = []
        while True:
            try:
                # Collect logs for batching (with timeout)
                print(f"[WORKER] Loop iteration, batch size: {len(batch)}, queue size: {self.queue.qsize()}", file=sys.stderr, flush=True)
                while len(batch) < 10:
                    try:
                        print(f"[WORKER] Waiting for log from queue (timeout=1.0s)...", file=sys.stderr, flush=True)
                        log_entry = self.queue.get(timeout=1.0)
                        batch.append(log_entry)
                        print(f"[WORKER] Collected log, batch size now: {len(batch)}", file=sys.stderr, flush=True)
                    except Exception as ex:
                        print(f"[WORKER] Queue get failed: {type(ex).__name__}: {ex}", file=sys.stderr, flush=True)
                        break
                
                if batch:
                    print(f"[WORKER] Sending batch of {len(batch)} logs", file=sys.stderr, flush=True)
                    self._send_batch(batch)
                    batch = []
                else:
                    print(f"[WORKER] No logs in batch, sleeping...", file=sys.stderr, flush=True)
                    time.sleep(0.5)
            except Exception as e:
                print(f"[WORKER] Error in log sender: {e}", file=sys.stderr, flush=True)
                batch = []
    
    def _send_batch(self, batch):
        """Send batch of logs to Observe HTTP endpoint with retry"""
        import sys
        import time
        print(f"[HTTP_SENDER] Attempting to send batch of {len(batch)} logs to {self.endpoint}", file=sys.stderr, flush=True)
        max_retries = 3
        for attempt in range(max_retries):
            try:
                # Send as JSON array with longer timeout
                print(f"[HTTP_SENDER] POST attempt {attempt+1}/{max_retries}...", file=sys.stderr, flush=True)
                response = self.session.post(self.endpoint, json=batch, timeout=30)
                print(f"[HTTP_SENDER] Response: {response.status_code}", file=sys.stderr, flush=True)
                if response.status_code in (200, 202, 204):
                    print(f"[HTTP_SENDER] Successfully sent {len(batch)} logs", file=sys.stderr, flush=True)
                    return  # Success
                elif response.status_code >= 500 and attempt < max_retries - 1:
                    # Server error, retry with backoff
                    print(f"[HTTP_SENDER] Server error {response.status_code}, retrying...", file=sys.stderr, flush=True)
                    time.sleep(2 ** attempt)
                    continue
                else:
                    print(f"[HTTP_SENDER] Log send failed: {response.status_code} - {response.text[:200]}", file=sys.stderr, flush=True)
                    return
            except requests.exceptions.Timeout:
                if attempt < max_retries - 1:
                    print(f"[HTTP_SENDER] Timeout, retry {attempt + 1}/{max_retries}", file=sys.stderr, flush=True)
                    time.sleep(2 ** attempt)
                else:
                    print(f"[HTTP_SENDER] Failed after {max_retries} attempts: timeout", file=sys.stderr, flush=True)
            except Exception as e:
                print(f"[HTTP_SENDER] Exception: {e}", file=sys.stderr, flush=True)
                return

# Configure separate HTTP endpoint for mainframe logs
observe_http_endpoint = "https://146268791759.collect.observeinc.com/v1/http"
observe_mainframe_token = os.getenv("OBSERVE_MAINFRAME_TOKEN", "")

print(f"[INIT] Creating ObserveHTTPHandler with endpoint: {observe_http_endpoint}")
observe_handler = ObserveHTTPHandler(observe_http_endpoint, observe_mainframe_token) if observe_mainframe_token else None
if observe_handler:
    observe_handler.setLevel(logging.INFO)
    print(f"[INIT] ObserveHTTPHandler created: {observe_handler} with level {observe_handler.level}")

app = Flask(__name__)


@app.after_request
def network_fault(response):
    # Simulated WAN degradation (network-sim): the mainframe has already done its
    # work and logged normal query times; only the reply is slow to reach callers.
    if request.path != '/health':
        delay = netfault.wan_delay_seconds()
        if delay:
            time.sleep(delay)
    return response

# Configuration - low background noise so the nightly WAN saturation stands out
MAINFRAME_TIMEOUT_RATE = float(os.getenv("MAINFRAME_TIMEOUT_RATE", "0.02"))  # 2%
MAINFRAME_DEADLOCK_RATE = float(os.getenv("MAINFRAME_DEADLOCK_RATE", "0.01"))  # 1%
MAINFRAME_CONTENTION_RATE = float(os.getenv("MAINFRAME_CONTENTION_RATE", "0.03"))  # 3%
MAINFRAME_LATENCY_MIN_MS = int(os.getenv("MAINFRAME_LATENCY_MIN_MS", "300"))
MAINFRAME_LATENCY_MAX_MS = int(os.getenv("MAINFRAME_LATENCY_MAX_MS", "800"))

# z/OS style logging (NO OTel, NO JSON)
# Format: TIMESTAMP\tLEVEL\tTRANSACTION_ID\tCOMPONENT\tMESSAGE\tKEY=VALUE pairs
class ZOSLogFormatter(logging.Formatter):
    """Custom formatter for z/OS style logs"""
    
    def format(self, record):
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        level = record.levelname
        
        # Extract business transaction ID from message
        tx_id = getattr(record, 'transaction_id', 'N/A')
        component = getattr(record, 'component', 'UNKNOWN')
        msg = record.getMessage()
        
        # Build key-value pairs (z/OS style technical metrics)
        kvpairs = []
        for key in ['TXID', 'CUST', 'ACCT', 'QUERY_MS', 'DASD_RESPONSE_MS', 
                    'BUFFER_POOL_HIT_PCT', 'DB2_SUBSYS', 'DB2_CORR', 'WAIT_REASON', 'ERROR_CODE']:
            if hasattr(record, key.lower()):
                kvpairs.append(f"{key}={getattr(record, key.lower())}")
        
        kvpairs_str = '\t'.join(kvpairs) if kvpairs else ''
        
        # Tab-separated format (z/OS style)
        parts = [timestamp, level, tx_id, component, msg]
        if kvpairs_str:
            parts.append(kvpairs_str)
        
        return '\t'.join(parts)


# Configure z/OS style logging
handler = logging.StreamHandler()
handler.setFormatter(ZOSLogFormatter())

log = logging.getLogger('mainframe')
log.setLevel(logging.INFO)
print(f"[INIT] Adding handlers to logger '{log.name}'")
log.addHandler(handler)  # stdout with z/OS format
print(f"[INIT] Added StreamHandler")
if observe_handler:
    log.addHandler(observe_handler)  # Direct HTTP to Observe (simulates FluentBit/Splunk forwarder)
print(f"[INIT] Added ObserveHTTPHandler, logger now has {len(log.handlers)} handlers")
log.propagate = False  # Don't propagate to Flask's default logger

# CICS transaction counter
cics_transaction_counter = 100000


def generate_cics_transaction_id():
    """Generate CICS transaction ID"""
    global cics_transaction_counter
    cics_transaction_counter += 1
    return f"CICS-TXN-{cics_transaction_counter:06d}"


def generate_db2_correlation_id():
    """Generate DB2 correlation ID"""
    now = datetime.now(timezone.utc)
    return f"SYSLH{now.strftime('%Y%m%d%H%M%S')}"


def simulate_latency(account_number: str = None):
    """
    Simulate mainframe processing time with realistic performance issues.
    Returns query time and realistic mainframe technical metrics.
    
    Background performance issues (kept low so network faults stand out):
    1. Random slowness: ~3% of requests experience high disk wait times (2-4 seconds)
    2. Account hot spots: accounts starting with 9 are on slower DASD volumes (2-3.5 seconds)
    """
    base_latency_ms = random.randint(MAINFRAME_LATENCY_MIN_MS, MAINFRAME_LATENCY_MAX_MS)
    additional_delay_ms = 0
    
    # Initialize mainframe metrics
    dasd_response_ms = random.randint(8, 25)  # Normal DASD response time
    buffer_pool_hit_pct = random.uniform(92, 98)  # Normal buffer pool hit ratio
    wait_reason = None
    db2_subsys = "DB2P"  # Primary DB2 subsystem
    
    # Issue 1: Random resource contention
    # Manifests as high disk wait times and buffer pool degradation
    if random.random() < MAINFRAME_CONTENTION_RATE:
        additional_delay_ms = random.randint(2000, 4000)  # 2-4 seconds
        dasd_response_ms = random.randint(400, 800)  # Extreme DASD response
        buffer_pool_hit_pct = random.uniform(50, 65)  # Severe buffer pool degradation
        wait_reason = "IOWAIT"  # I/O wait state
    
    # Issue 2: Account storage tier hot spots (based on account number)
    # Legacy accounts are on VERY old, slow DASD volumes - SEVERE delays
    if account_number and len(account_number) > 0:
        first_digit = account_number[0]
        if first_digit == '9':
            # Tier 3: 1990s accounts on ancient 3390 DASD - SLOW
            additional_delay_ms = max(additional_delay_ms, random.randint(2000, 3500))  # 2-3.5s
            dasd_response_ms = max(dasd_response_ms, random.randint(300, 500))
            buffer_pool_hit_pct = min(buffer_pool_hit_pct, random.uniform(55, 70))
            if wait_reason is None:
                wait_reason = "DASDWAIT"
    
    total_latency_ms = base_latency_ms + additional_delay_ms
    time.sleep(total_latency_ms / 1000.0)
    
    # Return query time and realistic mainframe metrics
    metrics = {
        'query_ms': total_latency_ms,
        'dasd_response_ms': round(dasd_response_ms, 1),
        'buffer_pool_hit_pct': round(buffer_pool_hit_pct, 1),
        'db2_subsys': db2_subsys,
    }
    
    if wait_reason:
        metrics['wait_reason'] = wait_reason
    
    return metrics


def get_account_balance(account_number: str) -> float:
    """Simulate DB2 account balance query"""
    # Generate deterministic balance based on account number
    seed = int(account_number) if account_number.isdigit() else hash(account_number)
    random.seed(seed)
    balance = random.uniform(10000, 1000000)
    random.seed()  # Reset seed
    return round(balance, 2)


@app.route('/health', methods=['GET'])
def health():
    """Health check (minimal, no fancy logging)"""
    return jsonify({"status": "healthy", "service": "mainframe-api"})


@app.route('/cics/query-account', methods=['POST'])
def query_account():
    """
    CICS transaction to query account balance.
    
    This simulates a mainframe CICS/DB2 system with realistic:
    - z/OS style tab-separated logs
    - Business transaction ID logging (for correlation)
    - CICS transaction IDs
    - DB2 correlation IDs
    - Mainframe-typical latencies and error patterns
    """
    data = request.get_json()
    
    # Extract business transaction ID (passed from upstream services)
    wire_transfer_id = data.get('transaction_id', 'UNKNOWN')
    customer_id = data.get('customer_id', 'UNKNOWN')
    account_number = data.get('account_number', 'UNKNOWN')
    
    # Generate CICS transaction ID
    cics_txn_id = generate_cics_transaction_id()
    db2_corr_id = generate_db2_correlation_id()
    
    # Log request received (z/OS style)
    import sys
    print(f"[DEBUG] About to log, logger has {len(log.handlers)} handlers", file=sys.stderr, flush=True)
    print(f"[DEBUG] Logger name: {log.name}, level: {log.level}, propagate: {log.propagate}", file=sys.stderr, flush=True)
    print(f"[DEBUG] Handlers: {[type(h).__name__ for h in log.handlers]}", file=sys.stderr, flush=True)
    log.info(
        "Query account balance",
        extra={
            'transaction_id': cics_txn_id,
            'component': 'DB2CONN',
            'txid': wire_transfer_id,
            'cust': customer_id,
            'acct': account_number,
            'db2_corr': db2_corr_id,
        }
    )
    print(f"[DEBUG] After log.info()", file=sys.stderr, flush=True)
    
    # Simulate timeout
    if random.random() < MAINFRAME_TIMEOUT_RATE:
        log.error(
            "DB2 query timeout",
            extra={
                'transaction_id': cics_txn_id,
                'component': 'DB2CONN',
                'txid': wire_transfer_id,
                'error_code': 'SQLCODE=-911',
                'db2_corr': db2_corr_id,
            }
        )
        time.sleep(5.5)  # Simulate long timeout
        return jsonify({
            "status": "error",
            "error_code": "TIMEOUT",
            "message": "DB2 query timeout (SQLCODE -911)",
            "cics_transaction_id": cics_txn_id,
        }), 504
    
    # Simulate deadlock
    if random.random() < MAINFRAME_DEADLOCK_RATE:
        log.error(
            "DB2 deadlock detected",
            extra={
                'transaction_id': cics_txn_id,
                'component': 'DB2CONN',
                'txid': wire_transfer_id,
                'error_code': 'SQLCODE=-913',
                'db2_corr': db2_corr_id,
            }
        )
        return jsonify({
            "status": "error",
            "error_code": "DEADLOCK",
            "message": "DB2 deadlock (SQLCODE -913)",
            "cics_transaction_id": cics_txn_id,
        }), 503
    
    # Simulate processing time (with realistic mainframe metrics)
    metrics = simulate_latency(account_number)
    
    # Get account balance
    balance = get_account_balance(account_number)
    
    # Log successful query (z/OS style) with realistic mainframe metrics
    log_extra = {
        'transaction_id': cics_txn_id,
        'component': 'DB2CONN',
        'txid': wire_transfer_id,
        'cust': customer_id,
        'acct': account_number,
        'query_ms': metrics['query_ms'],
        'dasd_response_ms': metrics['dasd_response_ms'],
        'buffer_pool_hit_pct': metrics['buffer_pool_hit_pct'],
        'db2_subsys': metrics['db2_subsys'],
        'db2_corr': db2_corr_id,
    }
    
    # Add wait reason if present (indicates performance issue)
    if 'wait_reason' in metrics:
        log_extra['wait_reason'] = metrics['wait_reason']
    
    log.info(
        "Account balance retrieved",
        extra=log_extra
    )
    
    return jsonify({
        "status": "success",
        "account_number": account_number,
        "balance": balance,
        "currency": "USD",
        "cics_transaction_id": cics_txn_id,
        "db2_correlation_id": db2_corr_id,
        "query_time_ms": metrics['query_ms'],
        "dasd_response_ms": metrics['dasd_response_ms'],
        "buffer_pool_hit_pct": metrics['buffer_pool_hit_pct'],
    }), 200


if __name__ == '__main__':
    log.info(
        "Mainframe API starting",
        extra={
            'transaction_id': 'SYSTEM',
            'component': 'STARTUP',
        }
    )
    app.run(host='0.0.0.0', port=8005, debug=False)

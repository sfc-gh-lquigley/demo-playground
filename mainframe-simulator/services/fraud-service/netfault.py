"""
netfault - applies simulated network impact from network-sim to this service.

A background thread polls NETSIM_URL/scenario every 10s. A service is
degraded when its host.ip (from OTEL_RESOURCE_ATTRIBUTES) sits behind a
degraded switch port, or, for the mainframe, when the WAN path its
callers use is degraded. No-op when NETSIM_URL is unset or unreachable.
"""

import json
import os
import random
import threading
import time
import urllib.request

NETSIM_URL = os.getenv("NETSIM_URL", "")
POLL_SECONDS = 10


def _host_ip():
    for kv in os.getenv("OTEL_RESOURCE_ATTRIBUTES", "").split(","):
        if kv.startswith("host.ip="):
            return kv.split("=", 1)[1]
    return os.getenv("HOST_IP", "")


HOST_IP = _host_ip()
_state = {"degraded_host_ips": [], "mainframe_wan_degraded": False}


def _poll():
    while True:
        try:
            with urllib.request.urlopen(f"{NETSIM_URL}/scenario", timeout=3) as r:
                _state.update(json.loads(r.read()))
        except Exception:
            _state.update({"degraded_host_ips": [], "mainframe_wan_degraded": False})
        time.sleep(POLL_SECONDS)


if NETSIM_URL:
    threading.Thread(target=_poll, daemon=True).start()


def host_degraded():
    return bool(HOST_IP) and HOST_IP in _state["degraded_host_ips"]


def host_delay_seconds():
    """Extra latency for a service behind a degraded switch port (packet loss -> TCP retransmits)."""
    return random.uniform(0.4, 1.6) if host_degraded() else 0.0


def host_should_fail():
    return host_degraded() and random.random() < 0.06


def wan_delay_seconds():
    """Extra response latency on the mainframe when the WAN path to its callers is degraded."""
    return random.uniform(1.5, 4.0) if _state["mainframe_wan_degraded"] else 0.0

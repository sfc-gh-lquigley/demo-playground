"""
hostsim - healthy host metrics for the simulated wire-transfer hosts.

Emits the same metric names the Collector hostmetrics receiver produces
(system.cpu.*, system.memory.*, system.filesystem.*) with one OTel resource
per host from topology.yaml, so host.name / host.ip line up with the app
telemetry. Exported over OTLP to the local collector.

Load follows a business-hours curve in Eastern time; log filesystems fill
slowly and rotate. Hosts in OFFLINE_HOSTS (set by the region-outage
scenario) stop reporting entirely.
"""

import logging
import math
import os
import random
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.metrics import CallbackOptions, Observation
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource

log = logging.getLogger("hostsim")

OTLP_ENDPOINT = os.getenv("HOSTSIM_OTLP_ENDPOINT", "http://127.0.0.1:4318/v1/metrics")
INTERVAL_MS = int(os.getenv("HOSTSIM_INTERVAL_MS", "30000"))
TZ = ZoneInfo(os.getenv("SCHEDULE_TZ", "America/New_York"))
GB = 1024 ** 3
OFFLINE_HOSTS = set()   # host names that currently report nothing

LINUX_FS = [  # mountpoint, device, type, size GB, base used fraction, grows (log rotation)
    ("/", "/dev/nvme0n1p1", "ext4", 50, 0.38, False),
    ("/var/log", "/dev/nvme1n1", "xfs", 20, 0.30, True),
    ("/data", "/dev/nvme2n1", "xfs", 200, 0.55, False),
]
ZOS_FS = [
    ("/", "OMVS.ZPRD01.ROOT", "zfs", 30, 0.62, False),
    ("/var", "OMVS.ZPRD01.VAR", "zfs", 20, 0.35, True),
    ("/u", "OMVS.ZPRD01.USERS", "zfs", 100, 0.48, False),
]


def business_load():
    """1.0 at midday ET on weekdays, ~0.45 overnight and weekends."""
    now = datetime.now(TZ)
    hour = now.hour + now.minute / 60
    day = max(0.0, math.sin(math.pi * (hour - 7) / 12)) if 7 <= hour <= 19 else 0.0
    if now.weekday() >= 5:
        day *= 0.3
    return 0.45 + 0.55 * day


class SimHost:
    def __init__(self, cfg):
        self.cfg = cfg
        self.cpus = cfg["cpus"]
        self.mem_bytes = cfg["mem_gb"] * GB
        self.fs = [dict(zip(("mount", "device", "type", "size_gb", "used", "grows"), f))
                   for f in (ZOS_FS if cfg["os"] == "z_os" else LINUX_FS)]
        self.load_avg = [cfg["cpu_base"] * self.cpus] * 3
        self.last = time.time()

    def busy(self):
        return min(0.95, self.cfg["cpu_base"] * business_load() * random.uniform(0.85, 1.15))

    def cpu_utilization(self, options: CallbackOptions):
        for n in range(self.cpus):
            busy = min(0.98, self.busy() * random.uniform(0.8, 1.2))
            user, system, wait = busy * 0.72, busy * 0.22, busy * 0.06
            for state, v in (("user", user), ("system", system), ("wait", wait), ("idle", 1 - busy)):
                yield Observation(round(v, 4), {"cpu": f"cpu{n}", "state": state})

    def load_average(self, window):
        idx = {"1m": 0, "5m": 1, "15m": 2}[window]
        alpha = {"1m": 0.4, "5m": 0.15, "15m": 0.05}[window]

        def cb(options: CallbackOptions):
            self.load_avg[idx] += alpha * (self.busy() * self.cpus - self.load_avg[idx])
            yield Observation(round(self.load_avg[idx], 2))
        return cb

    def memory_states(self):
        used = self.cfg["mem_used"] * (0.95 + 0.08 * business_load()) * random.uniform(0.99, 1.01)
        cached, buffered = 0.18 * (1 - used), 0.03 * (1 - used)
        free = 1 - used - cached - buffered
        return {"used": used, "cached": cached, "buffered": buffered, "free": free}

    def memory_usage(self, options: CallbackOptions):
        for state, frac in self.memory_states().items():
            yield Observation(int(frac * self.mem_bytes), {"state": state})

    def memory_utilization(self, options: CallbackOptions):
        for state, frac in self.memory_states().items():
            yield Observation(round(frac, 4), {"state": state})

    def _advance_fs(self):
        now = time.time()
        hours = (now - self.last) / 3600
        self.last = now
        for f in self.fs:
            if f["grows"]:
                f["used"] += 0.006 * hours * business_load()   # ~10%/day of log growth
                if f["used"] > 0.72:
                    f["used"] = 0.30                             # logrotate + compress
            else:
                f["used"] = min(0.9, f["used"] + 0.0002 * hours)

    def _fs_attrs(self, f):
        return {"device": f["device"], "mountpoint": f["mount"], "type": f["type"], "mode": "rw"}

    def fs_usage(self, options: CallbackOptions):
        self._advance_fs()
        for f in self.fs:
            size = f["size_gb"] * GB
            reserved = int(size * (0.05 if f["type"] == "ext4" else 0.0))
            used = int(size * f["used"])
            for state, v in (("used", used), ("reserved", reserved), ("free", size - used - reserved)):
                yield Observation(v, {**self._fs_attrs(f), "state": state})

    def fs_utilization(self, options: CallbackOptions):
        for f in self.fs:
            yield Observation(round(f["used"], 4), self._fs_attrs(f))


def resource_for(cfg):
    attrs = {
        "host.name": cfg["name"],
        "host.id": cfg["name"],
        "host.ip": cfg["ip"],
        "host.arch": cfg["arch"],
        "os.type": cfg["os"],
        "deployment.environment": os.getenv("DEPLOYMENT_ENVIRONMENT", "banking-demo-prod"),
    }
    if cfg["region"].startswith("us-"):
        attrs.update({"cloud.provider": "aws", "cloud.region": cfg["region"], "aws.region": cfg["region"]})
    return Resource.create(attrs)


def silent_when_offline(name, cb):
    def wrapped(options: CallbackOptions):
        if name in OFFLINE_HOSTS:
            return []
        return list(cb(options))
    return wrapped


def start(hosts):
    providers = []
    for cfg in hosts:
        h = SimHost(cfg)
        reader = PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=OTLP_ENDPOINT),
                                               export_interval_millis=INTERVAL_MS)
        provider = MeterProvider(resource=resource_for(cfg), metric_readers=[reader])
        m = provider.get_meter("hostsim", "1.0.0")
        cb = lambda fn, name=cfg["name"]: [silent_when_offline(name, fn)]
        m.create_observable_gauge("system.cpu.utilization", cb(h.cpu_utilization), unit="1",
                                  description="CPU utilization by logical CPU and state")
        for w in ("1m", "5m", "15m"):
            m.create_observable_gauge(f"system.cpu.load_average.{w}", cb(h.load_average(w)), unit="{thread}",
                                      description=f"Average CPU load over {w}")
        m.create_observable_up_down_counter("system.memory.usage", cb(h.memory_usage), unit="By",
                                            description="Bytes of memory in use by state")
        m.create_observable_gauge("system.memory.utilization", cb(h.memory_utilization), unit="1",
                                  description="Fraction of memory by state")
        m.create_observable_up_down_counter("system.filesystem.usage", cb(h.fs_usage), unit="By",
                                            description="Filesystem bytes by state")
        m.create_observable_gauge("system.filesystem.utilization", cb(h.fs_utilization), unit="1",
                                  description="Fraction of filesystem bytes used")
        providers.append(provider)
    log.info("hostsim exporting %d hosts to %s every %ds", len(providers), OTLP_ENDPOINT, INTERVAL_MS // 1000)
    return providers

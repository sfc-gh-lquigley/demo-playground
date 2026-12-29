"""
netsim - simulated network devices for the wire-transfer demo.

Each device in topology.yaml gets:
  * an SNMP v2c agent (GET / GETNEXT / GETBULK) on its own UDP port
    serving SNMPv2-MIB system, IF-MIB, ifXTable and (routers) BGP4-MIB
    plus Cisco IP SLA style RTT/jitter
  * SNMP v2c traps sent to its own trap port on the local collector
  * NetFlow v9 export (switches and WAN routers) to its own netflow port

Separate ports per device let the collector stamp device identity on
everything it receives, since all packets originate from localhost.

By default conditions follow a built-in schedule (always: chronic west
circuit; 02:00-04:00 Eastern: batch replication saturates Direct Connect B).
An SSM parameter (SCENARIO_PARAM) other than "auto" overrides the schedule;
"region_outage_east" takes every us-east-1 device and host offline.
The active state is published on GET /scenario so app services can apply
matching impact.
"""

import bisect
import json
import logging
import math
import os
import random
import socket
import struct
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

import yaml
from pyasn1.codec.ber import decoder, encoder
from pysnmp.proto import api, rfc1902, rfc1905

import hostsim

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("netsim")

TOPOLOGY_FILE = os.getenv("TOPOLOGY_FILE", "/app/topology.yaml")
COLLECTOR_HOST = os.getenv("COLLECTOR_HOST", "127.0.0.1")
COMMUNITY = os.getenv("SNMP_COMMUNITY", "public")
SCENARIO_PARAM = os.getenv("SCENARIO_PARAM", "")
HTTP_PORT = int(os.getenv("HTTP_PORT", "8080"))
AWS_REGION = os.getenv("AWS_REGION", "us-west-2")

# OIDs
SYS_DESCR = (1, 3, 6, 1, 2, 1, 1, 1, 0)
SYS_UPTIME = (1, 3, 6, 1, 2, 1, 1, 3, 0)
SYS_NAME = (1, 3, 6, 1, 2, 1, 1, 5, 0)
IF_ENTRY = (1, 3, 6, 1, 2, 1, 2, 2, 1)
IFX_ENTRY = (1, 3, 6, 1, 2, 1, 31, 1, 1, 1)
BGP_PEER_STATE = (1, 3, 6, 1, 2, 1, 15, 3, 1, 2)
RTT_LATEST = (1, 3, 6, 1, 4, 1, 9, 9, 42, 1, 2, 10, 1, 1)        # rttMonLatestRttOperCompletionTime
JITTER_LATEST = (1, 3, 6, 1, 4, 1, 9, 9, 42, 1, 5, 2, 1, 46)     # rttMonLatestJitterOperAvgJitter
SNMP_TRAP_OID = (1, 3, 6, 1, 6, 3, 1, 1, 4, 1, 0)
SNMP_TRAP_ADDRESS = (1, 3, 6, 1, 6, 3, 18, 1, 3, 0)
TRAP_LINK_DOWN = (1, 3, 6, 1, 6, 3, 1, 1, 5, 3)
TRAP_LINK_UP = (1, 3, 6, 1, 6, 3, 1, 1, 5, 4)
TRAP_BGP_BACKWARD = (1, 3, 6, 1, 2, 1, 15, 7, 2)
TRAP_CONFIG_CHANGE = (1, 3, 6, 1, 4, 1, 9, 9, 43, 2, 0, 1)     # ciscoConfigManEvent
CCM_CMD_SOURCE = (1, 3, 6, 1, 4, 1, 9, 9, 43, 1, 1, 6, 1, 3, 1)
CCM_TERMINAL_USER = (1, 3, 6, 1, 4, 1, 9, 9, 43, 1, 1, 6, 1, 8, 1)
CCM_CONFIG_SOURCE = (1, 3, 6, 1, 4, 1, 9, 9, 43, 1, 1, 6, 1, 4, 1)
CCM_CONFIG_DEST = (1, 3, 6, 1, 4, 1, 9, 9, 43, 1, 1, 6, 1, 5, 1)
TRAP_AUTH_FAILURE = (1, 3, 6, 1, 6, 3, 1, 1, 5, 5)

BGP_ESTABLISHED, BGP_IDLE = 6, 1
IF_UP, IF_DOWN = 1, 2

V2C = api.protoModules[api.protoVersion2c]


def ip_oid(ip):
    return tuple(int(p) for p in ip.split("."))


class Interface:
    def __init__(self, cfg):
        self.index = cfg["index"]
        self.name = cfg["name"]
        self.speed_mbps = cfg["speed_mbps"]
        self.connects_to = cfg.get("connects_to")
        self.base_mbps = cfg.get("base_mbps", 100)
        self.oob = cfg.get("oob", False)    # out-of-band mgmt port: harmless background flaps
        self.in_octets = random.randint(10**12, 10**13)
        self.out_octets = random.randint(10**12, 10**13)
        self.in_errors = random.randint(0, 50)
        self.in_discards = random.randint(0, 200)
        self.oper = IF_UP
        self.degraded = False      # heavy CRC errors / loss (bad port or cable)
        self.light_errors = False  # chronic low-rate errors (marginal optic)
        self.congested = False     # queue tail drops at line rate
        self.extra_mbps = 0        # added load (e.g. batch replication)


class Device:
    def __init__(self, cfg):
        self.cfg = cfg
        self.name = cfg["name"]
        self.role = cfg["role"]
        self.mgmt_ip = cfg["mgmt_ip"]
        self.snmp_port = cfg["snmp_port"]
        self.trap_port = cfg["trap_port"]
        self.netflow_port = cfg.get("netflow_port")
        self.boot = time.time() - random.randint(30, 200) * 86400
        self.interfaces = [Interface(i) for i in cfg["interfaces"]]
        self.bgp_peer = cfg.get("bgp_peer")
        self.bgp_state = BGP_ESTABLISHED
        self.sla_base = cfg.get("sla_base_rtt_ms", 0)
        self.rtt_ms = self.sla_base
        self.jitter_ms = 1
        self.wan_mode = None       # None | chronic | acute | saturated
        self.offline = False       # whole device unreachable (region outage): no SNMP, traps or NetFlow
        self.lock = threading.Lock()
        self.flow_seq = 0

    def uptime_ticks(self):
        return int((time.time() - self.boot) * 100) % (2**32)

    def iface(self, name=None, connects_to=None):
        for i in self.interfaces:
            if (name and i.name == name) or (connects_to and i.connects_to == connects_to):
                return i
        return None

    def tick(self, dt, now):
        with self.lock:
            for i in self.interfaces:
                wave = 1 + 0.2 * math.sin(now / 300.0 + i.index)
                mbps = i.base_mbps * wave * random.uniform(0.9, 1.1) + i.extra_mbps * random.uniform(0.96, 1.0)
                if i.oper == IF_DOWN:
                    mbps = 0
                elif i.degraded:
                    mbps *= 0.7
                    i.in_errors += int(random.uniform(40, 250) * dt)
                    i.in_discards += int(random.uniform(20, 120) * dt)
                elif i.light_errors:
                    if random.random() < 0.35:
                        i.in_errors += random.randint(1, 12)
                elif random.random() < 0.01:
                    i.in_discards += 1
                if i.congested:
                    mbps = min(mbps, i.speed_mbps * 0.97)
                    i.in_discards += int(random.uniform(300, 1500) * dt)
                i.in_octets = (i.in_octets + int(mbps * 125000 * dt)) % 2**64
                i.out_octets = (i.out_octets + int(mbps * 0.85 * 125000 * dt)) % 2**64
            if self.role == "wan-router":
                if self.wan_mode == "chronic":
                    self.rtt_ms = int(self.sla_base * random.uniform(2.5, 4.0))
                    self.jitter_ms = random.randint(6, 15)
                elif self.wan_mode == "acute":
                    self.rtt_ms = int(self.sla_base * random.uniform(9, 20))
                    self.jitter_ms = random.randint(25, 70)
                elif self.wan_mode == "saturated":
                    self.rtt_ms = int(self.sla_base * random.uniform(14, 28))
                    self.jitter_ms = random.randint(30, 90)
                else:
                    self.rtt_ms = int(self.sla_base * random.uniform(0.9, 1.25))
                    self.jitter_ms = random.randint(1, 4)

    def mib(self):
        """Sorted (oid, value) table for the current state."""
        with self.lock:
            rows = [
                (SYS_DESCR, rfc1902.OctetString(self.cfg.get("descr", self.name))),
                (SYS_UPTIME, rfc1902.TimeTicks(self.uptime_ticks())),
                (SYS_NAME, rfc1902.OctetString(self.name)),
            ]
            for i in self.interfaces:
                x = i.index
                rows += [
                    (IF_ENTRY + (1, x), rfc1902.Integer(x)),
                    (IF_ENTRY + (2, x), rfc1902.OctetString(i.name)),
                    (IF_ENTRY + (5, x), rfc1902.Gauge32(min(i.speed_mbps * 10**6, 2**32 - 1))),
                    (IF_ENTRY + (8, x), rfc1902.Integer(i.oper)),
                    (IF_ENTRY + (13, x), rfc1902.Counter32(i.in_discards % 2**32)),
                    (IF_ENTRY + (14, x), rfc1902.Counter32(i.in_errors % 2**32)),
                    (IFX_ENTRY + (1, x), rfc1902.OctetString(i.name)),
                    (IFX_ENTRY + (6, x), rfc1902.Counter64(i.in_octets)),
                    (IFX_ENTRY + (10, x), rfc1902.Counter64(i.out_octets)),
                    (IFX_ENTRY + (15, x), rfc1902.Gauge32(i.speed_mbps)),
                ]
            if self.bgp_peer:
                rows.append((BGP_PEER_STATE + ip_oid(self.bgp_peer), rfc1902.Integer(self.bgp_state)))
                rows.append((RTT_LATEST + (1,), rfc1902.Gauge32(self.rtt_ms)))
                rows.append((JITTER_LATEST + (1,), rfc1902.Gauge32(self.jitter_ms)))
        rows.sort(key=lambda r: r[0])
        return rows


# --------------------------------------------------------------------------- SNMP agent

def handle_snmp(device, data):
    try:
        if int(api.decodeMessageVersion(data)) != api.protoVersion2c:
            return None
        req, _ = decoder.decode(data, asn1Spec=V2C.Message())
    except Exception:
        return None
    if str(V2C.apiMessage.getCommunity(req)) != COMMUNITY:
        return None

    rsp = V2C.apiMessage.getResponse(req)
    req_pdu = V2C.apiMessage.getPDU(req)
    rsp_pdu = V2C.apiMessage.getPDU(rsp)

    table = device.mib()
    oids = [r[0] for r in table]
    values = dict(table)

    def next_of(oid):
        pos = bisect.bisect_right(oids, oid)
        if pos >= len(oids):
            return oid, rfc1905.endOfMibView
        return oids[pos], table[pos][1]

    out = []
    if req_pdu.isSameTypeWith(V2C.GetRequestPDU()):
        for oid, _ in V2C.apiPDU.getVarBinds(req_pdu):
            t = tuple(oid)
            out.append((t, values.get(t, rfc1905.noSuchObject)))
    elif req_pdu.isSameTypeWith(V2C.GetNextRequestPDU()):
        for oid, _ in V2C.apiPDU.getVarBinds(req_pdu):
            out.append(next_of(tuple(oid)))
    elif req_pdu.isSameTypeWith(V2C.GetBulkRequestPDU()):
        non_rep = int(V2C.apiBulkPDU.getNonRepeaters(req_pdu))
        max_rep = min(int(V2C.apiBulkPDU.getMaxRepetitions(req_pdu)), 50)
        vbs = [tuple(o) for o, _ in V2C.apiBulkPDU.getVarBinds(req_pdu)]
        for oid in vbs[:non_rep]:
            out.append(next_of(oid))
        cursors = vbs[non_rep:]
        for _ in range(max_rep):
            if not cursors:
                break
            done = True
            for n, oid in enumerate(cursors):
                nxt, val = next_of(oid)
                out.append((nxt, val))
                cursors[n] = nxt
                if val is not rfc1905.endOfMibView:
                    done = False
            if done:
                break
    else:
        return None

    V2C.apiPDU.setVarBinds(rsp_pdu, [(rfc1902.ObjectName(o), v) for o, v in out])
    return encoder.encode(rsp)


def snmp_server(device):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", device.snmp_port))
    log.info("SNMP agent %s on udp/%d", device.name, device.snmp_port)
    while True:
        data, addr = sock.recvfrom(65535)
        if device.offline:
            continue                  # unreachable: poller times out
        try:
            resp = handle_snmp(device, data)
            if resp:
                sock.sendto(resp, addr)
        except Exception:
            log.exception("SNMP request failed on %s", device.name)


# --------------------------------------------------------------------------- traps

_trap_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


def send_trap(device, trap_oid, extra):
    if device.offline:
        return
    pdu = V2C.TrapPDU()
    V2C.apiTrapPDU.setDefaults(pdu)
    vbs = [
        (rfc1902.ObjectName(SYS_UPTIME), rfc1902.TimeTicks(device.uptime_ticks())),
        (rfc1902.ObjectName(SNMP_TRAP_OID), rfc1902.ObjectName(trap_oid)),
        (rfc1902.ObjectName(SYS_NAME), rfc1902.OctetString(device.name)),
        (rfc1902.ObjectName(SNMP_TRAP_ADDRESS), rfc1902.IpAddress(device.mgmt_ip)),
    ] + [(rfc1902.ObjectName(o), v) for o, v in extra]
    V2C.apiTrapPDU.setVarBinds(pdu, vbs)
    msg = V2C.Message()
    V2C.apiMessage.setDefaults(msg)
    V2C.apiMessage.setCommunity(msg, COMMUNITY)
    V2C.apiMessage.setPDU(msg, pdu)
    _trap_sock.sendto(encoder.encode(msg), (COLLECTOR_HOST, device.trap_port))
    log.info("trap %s from %s", ".".join(map(str, trap_oid)), device.name)


def link_trap(device, iface, up):
    with device.lock:
        iface.oper = IF_UP if up else IF_DOWN
    send_trap(device, TRAP_LINK_UP if up else TRAP_LINK_DOWN, [
        (IF_ENTRY + (1, iface.index), rfc1902.Integer(iface.index)),
        (IF_ENTRY + (7, iface.index), rfc1902.Integer(1)),
        (IF_ENTRY + (8, iface.index), rfc1902.Integer(iface.oper)),
        (IFX_ENTRY + (1, iface.index), rfc1902.OctetString(iface.name)),
    ])


def bgp_trap(device, state):
    with device.lock:
        device.bgp_state = state
    send_trap(device, TRAP_BGP_BACKWARD if state != BGP_ESTABLISHED else (1, 3, 6, 1, 2, 1, 15, 7, 1), [
        (BGP_PEER_STATE + ip_oid(device.bgp_peer), rfc1902.Integer(state)),
    ])


def config_change_trap(device, user, destination=None):
    extra = [
        (CCM_CMD_SOURCE, rfc1902.Integer(1)),        # commandLine
        (CCM_CONFIG_SOURCE, rfc1902.Integer(3)),     # running
        (CCM_TERMINAL_USER, rfc1902.OctetString(user)),
    ]
    if destination:
        extra.append((CCM_CONFIG_DEST, rfc1902.Integer(destination)))
    send_trap(device, TRAP_CONFIG_CHANGE, extra)


def auth_failure_trap(device):
    send_trap(device, TRAP_AUTH_FAILURE, [])


# --------------------------------------------------------------------------- background noise
#
# Healthy networks still emit a trickle of low-severity traps. These run in
# every mode (including "normal") so the real incidents have noise to stand
# out from. Rates are per device, per hour.

AUTH_FAILURES_PER_HOUR = float(os.getenv("AUTH_FAILURES_PER_HOUR", "1"))
CONFIG_SAVES_PER_HOUR = float(os.getenv("CONFIG_SAVES_PER_HOUR", "0.125"))
OOB_FLAPS_PER_HOUR = float(os.getenv("OOB_FLAPS_PER_HOUR", "0.33"))


def background_loop():
    while True:
        time.sleep(60)
        for d in NET.devices.values():
            try:
                if random.random() < AUTH_FAILURES_PER_HOUR / 60:
                    auth_failure_trap(d)          # monitoring box polling with a stale community
                if random.random() < CONFIG_SAVES_PER_HOUR / 60:
                    config_change_trap(d, "svc-netbackup", destination=4)   # scheduled write memory
                for i in d.interfaces:
                    if i.oob and i.oper == IF_UP and random.random() < OOB_FLAPS_PER_HOUR / 60:
                        link_trap(d, i, up=False)
                        NET.schedule(random.randint(5, 60), lambda d=d, i=i: NET._link_up_if_down(d, i))
            except Exception:
                log.exception("background trap failed for %s", d.name)


# --------------------------------------------------------------------------- NetFlow v9

NF_FIELDS = [(8, 4), (12, 4), (7, 2), (11, 2), (4, 1), (6, 1), (1, 4), (2, 4), (22, 4), (21, 4), (10, 2), (14, 2)]
NF_TEMPLATE_ID = 256
_nf_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


def netflow_packet(device, records):
    uptime_ms = int((time.time() - device.boot) * 1000) % 2**32
    tmpl = struct.pack("!HH", NF_TEMPLATE_ID, len(NF_FIELDS)) + b"".join(struct.pack("!HH", t, l) for t, l in NF_FIELDS)
    tmpl_set = struct.pack("!HH", 0, 4 + len(tmpl)) + tmpl
    body = b""
    for r in records:
        start = (uptime_ms - r["dur_ms"]) % 2**32
        body += socket.inet_aton(r["src"]) + socket.inet_aton(r["dst"])
        body += struct.pack("!HHBBIIIIHH", r["sport"], r["dport"], 6, r["flags"], r["bytes"], r["pkts"],
                            start, uptime_ms, r["in_if"], r["out_if"])
    pad = (4 - (4 + len(body)) % 4) % 4
    data_set = struct.pack("!HH", NF_TEMPLATE_ID, 4 + len(body) + pad) + body + b"\x00" * pad
    device.flow_seq = (device.flow_seq + 1) % 2**32
    header = struct.pack("!HHIIII", 9, 1 + len(records), uptime_ms, int(time.time()), device.flow_seq,
                         ip_oid(device.mgmt_ip)[3])
    return header + tmpl_set + data_set


def iface_index(device, ip, default_role):
    i = device.iface(connects_to=ip)
    if i:
        return i.index
    # traffic not to a directly-attached host leaves via the uplink / WAN side
    uplinks = [x for x in device.interfaces
               if not x.oob and (not x.connects_to or not x.connects_to[0].isdigit())]
    if device.role == "wan-router":
        return device.interfaces[0].index if default_role == "in" else device.interfaces[-1].index
    return uplinks[-1].index if uplinks else device.interfaces[0].index


# --------------------------------------------------------------------------- scenario engine
#
# A scenario is a set of named conditions. Each condition has start/stop
# handlers, so conditions can overlap (e.g. the always-on west circuit
# degradation plus the nightly batch window) and only entering/leaving a
# condition emits traps.

SCHEDULE_TZ = ZoneInfo(os.getenv("SCHEDULE_TZ", "America/New_York"))
BATCH_START_HOUR = int(os.getenv("BATCH_START_HOUR", "2"))
BATCH_END_HOUR = int(os.getenv("BATCH_END_HOUR", "4"))

# Manual overrides (SSM value). "auto" follows the built-in schedule.
OVERRIDES = {
    "normal": set(),
    "west_chronic": {"west_chronic"},
    "batch_east": {"west_chronic", "batch_east"},
    "tor_degraded": {"tor"},
    "wan_degraded_east": {"wan_east"},
    "wan_degraded_west": {"wan_west"},
    "unapproved_change": {"change"},
    "region_outage_east": {"west_chronic", "region_east"},
}

# Region outage: everything in us-east-1 disappears at once.
EAST_DEVICES = ("sw-use1-b", "wan-rtr-use1")
EAST_HOSTS = ("wt-app-03", "wt-app-04")


def scheduled_conditions(now=None):
    """Always: chronic west circuit. 02:00-04:00 Eastern: batch saturates Direct Connect B."""
    now = now or datetime.now(SCHEDULE_TZ)
    conds = {"west_chronic"}
    if BATCH_START_HOUR <= now.hour < BATCH_END_HOUR:
        conds.add("batch_east")
    return conds


class Network:
    def __init__(self, topo):
        self.devices = {d["name"]: Device(d) for d in topo["devices"]}
        self.flows = topo.get("flows", [])
        self.hosts = topo.get("hosts", [])
        self.mode = "auto"
        self.active = set()
        self.since = time.time()
        self.events = []          # (due_time, callable)
        self.lock = threading.Lock()

    def dev(self, name):
        return self.devices[name]

    def schedule(self, delay, fn):
        with self.lock:
            self.events.append((time.time() + delay, fn))

    def run_events(self):
        now = time.time()
        with self.lock:
            due = [e for e in self.events if e[0] <= now]
            self.events = [e for e in self.events if e[0] > now]
        for _, fn in due:
            try:
                fn()
            except Exception:
                log.exception("scheduled event failed")

    def apply(self, mode):
        wanted = scheduled_conditions() if mode == "auto" else OVERRIDES[mode]
        if mode == self.mode and wanted == self.active:
            return
        log.info("mode %s %s -> %s %s", self.mode, sorted(self.active), mode, sorted(wanted))
        for c in sorted(self.active - wanted):
            getattr(self, f"_stop_{c}")()
        previous = self.active
        self.active = set(wanted)
        self.mode = mode
        for c in sorted(wanted - previous):
            getattr(self, f"_start_{c}")()
        self.since = time.time()

    # ---- shared helpers
    def _link_up_if_down(self, dev, iface):
        if iface.oper == IF_DOWN:
            link_trap(dev, iface, up=True)

    def _bgp_up_if_down(self, rtr):
        if rtr.bgp_state != BGP_ESTABLISHED:
            bgp_trap(rtr, BGP_ESTABLISHED)

    def _bgp_flap(self, rtr, cond, interval, hold=25):
        if cond not in self.active:
            return
        bgp_trap(rtr, BGP_IDLE)
        self.schedule(hold, lambda: self._bgp_up_if_down(rtr))
        if interval:
            self.schedule(interval, lambda: self._bgp_flap(rtr, cond, interval, hold))

    # ---- ToR port fault on sw-usw2-a (wt-app-01/02)
    def _degrade_tor(self, cond):
        if cond not in self.active:
            return
        sw = self.dev("sw-usw2-a")
        with sw.lock:
            for name in ("Gi1/0/11", "Gi1/0/12"):
                sw.iface(name).degraded = True
        self._port_flap(sw, sw.iface("Gi1/0/11"), cond)

    def _port_flap(self, sw, iface, cond):
        if cond not in self.active:
            return
        link_trap(sw, iface, up=False)
        self.schedule(15, lambda: self._link_up_if_down(sw, iface))
        self.schedule(180, lambda: self._port_flap(sw, iface, cond))

    def _clear_tor(self):
        sw = self.dev("sw-usw2-a")
        with sw.lock:
            for name in ("Gi1/0/11", "Gi1/0/12"):
                sw.iface(name).degraded = False
        self._link_up_if_down(sw, sw.iface("Gi1/0/11"))

    def _start_tor(self):
        self._degrade_tor("tor")

    def _stop_tor(self):
        self._clear_tor()

    def _start_change(self):
        config_change_trap(self.dev("sw-usw2-a"), "jdoe-contractor")
        self.schedule(20, lambda: self._degrade_tor("change"))

    def _stop_change(self):
        self._clear_tor()

    # ---- acute WAN circuit failure (manual demo scenarios)
    def _start_wan(self, router, core_port, cond):
        rtr, core = self.dev(router), self.dev("core-dc-sw-01")
        with rtr.lock:
            rtr.wan_mode = "acute"
            rtr.interfaces[-1].degraded = True
        with core.lock:
            core.iface(core_port).degraded = True
        self._bgp_flap(rtr, cond, 240)

    def _stop_wan(self, router, core_port):
        rtr, core = self.dev(router), self.dev("core-dc-sw-01")
        with rtr.lock:
            rtr.wan_mode = None
            rtr.interfaces[-1].degraded = False
        with core.lock:
            core.iface(core_port).degraded = False
        self._bgp_up_if_down(rtr)

    def _start_wan_east(self):
        self._start_wan("wan-rtr-use1", "Eth1/2", "wan_east")

    def _stop_wan_east(self):
        self._stop_wan("wan-rtr-use1", "Eth1/2")

    def _start_wan_west(self):
        self._start_wan("wan-rtr-usw2", "Eth1/1", "wan_west")

    def _stop_wan_west(self):
        self._stop_wan("wan-rtr-usw2", "Eth1/1")

    # ---- always on: Direct Connect A has a marginal optic (no wire-transfer impact)
    def _start_west_chronic(self):
        rtr, core = self.dev("wan-rtr-usw2"), self.dev("core-dc-sw-01")
        with rtr.lock:
            rtr.wan_mode = "chronic"
            rtr.iface("Te0/0/1").light_errors = True
        with core.lock:
            core.iface("Eth1/1").light_errors = True

    def _stop_west_chronic(self):
        rtr, core = self.dev("wan-rtr-usw2"), self.dev("core-dc-sw-01")
        with rtr.lock:
            rtr.wan_mode = None
            rtr.iface("Te0/0/1").light_errors = False
        with core.lock:
            core.iface("Eth1/1").light_errors = False

    # ---- nightly: ledger batch replication saturates Direct Connect B
    BATCH_LOAD = [  # (device, interface, extra Mbps, congested)
        ("core-dc-sw-01", "Eth1/2", 9300, True),
        ("wan-rtr-use1", "Te0/0/1", 9300, True),
        ("wan-rtr-use1", "Te0/0/0", 9100, False),
        ("sw-use1-b", "Te1/1/1", 9100, False),
        ("sw-use1-b", "Gi1/0/14", 9000, False),
    ]

    def _start_batch_east(self):
        for dev, name, mbps, congested in self.BATCH_LOAD:
            d = self.dev(dev)
            with d.lock:
                d.iface(name).extra_mbps = mbps
                d.iface(name).congested = congested
        rtr = self.dev("wan-rtr-use1")
        with rtr.lock:
            rtr.wan_mode = "saturated"
        # keepalives starve once the queue is full: BGP drops ~5 min in, again ~65 min in
        self.schedule(300, lambda: self._bgp_flap(rtr, "batch_east", 3600, hold=40))

    def _stop_batch_east(self):
        for dev, name, _, _ in self.BATCH_LOAD:
            d = self.dev(dev)
            with d.lock:
                d.iface(name).extra_mbps = 0
                d.iface(name).congested = False
        rtr = self.dev("wan-rtr-use1")
        with rtr.lock:
            rtr.wan_mode = None
        self._bgp_up_if_down(rtr)

    # ---- manual: us-east-1 region outage. East devices and hosts go silent without
    # sending anything (they lost power/connectivity); only the data-center end of
    # Direct Connect B notices, as loss of light on core-dc-sw-01 Eth1/2.
    def _start_region_east(self):
        core = self.dev("core-dc-sw-01")
        link_trap(core, core.iface("Eth1/2"), up=False)
        for name in EAST_DEVICES:
            d = self.dev(name)
            with d.lock:
                d.offline = True
        hostsim.OFFLINE_HOSTS.update(EAST_HOSTS)

    def _stop_region_east(self):
        hostsim.OFFLINE_HOSTS.difference_update(EAST_HOSTS)
        for name in EAST_DEVICES:
            d = self.dev(name)
            with d.lock:
                d.offline = False             # reachable again; uptime continues (devices never rebooted)
            if d.bgp_peer:
                self.schedule(30, lambda d=d: self._bgp_up_if_down(d))
        core = self.dev("core-dc-sw-01")
        self._link_up_if_down(core, core.iface("Eth1/2"))

    def offline_ips(self):
        if "region_east" not in self.active:
            return set()
        return {h["ip"] for h in self.hosts if h["name"] in EAST_HOSTS}
    def degraded_device_names(self):
        return {
            d.name for d in self.devices.values()
            if d.wan_mode in ("acute", "saturated") or any(i.degraded or i.congested for i in d.interfaces)
        }

    def effects(self):
        degraded_ips = {
            i.connects_to for d in self.devices.values() for i in d.interfaces
            if i.degraded and i.connects_to and i.connects_to[0].isdigit()
        }
        mainframe_slow = any(
            f["dst"] == "10.50.0.10"
            and any(self.dev(e).role == "wan-router" and self.dev(e).wan_mode in ("acute", "saturated")
                    for e in f["exporters"])
            for f in self.flows
        )
        return {
            "degraded_host_ips": sorted(degraded_ips - {"10.50.0.10"}),
            "mainframe_wan_degraded": mainframe_slow,
            "offline_host_ips": sorted(self.offline_ips()),
        }

    def flow_records(self, device):
        bad = self.degraded_device_names()
        gone = self.offline_ips()
        recs = []
        for f in self.flows:
            if device.name not in f["exporters"]:
                continue
            if f.get("condition") and f["condition"] not in self.active:
                continue
            unreachable = f["src"] in gone or f["dst"] in gone
            if unreachable and (f["src"] in gone or f.get("condition")):
                continue                  # an offline host sends nothing; batch jobs to it don't start
            path_bad = any(e in bad for e in f["exporters"])
            total = int(f["kbps"] * 125 * 10 * random.uniform(0.4, 0.8))
            n = max(random.randint(1, 3), -(-total // 1_500_000_000))   # keep each record < 2^32 bytes
            for _ in range(n):
                nbytes = total // n
                pkts = max(1, int(nbytes / random.uniform(600, 1200)))
                flags = 0x1B  # FIN PSH ACK SYN
                dur_ms = random.randint(200, 9000)
                if unreachable:
                    # SYN retries to a dead destination: a few packets, no data
                    pkts = random.randint(2, 4)
                    nbytes = pkts * 60
                    flags = 0x02          # SYN only
                    dur_ms = random.randint(1000, 3000)
                elif path_bad and not f.get("condition"):
                    pkts = int(pkts * random.uniform(1.4, 1.9))   # retransmits
                    nbytes = int(nbytes * 0.75)
                    if random.random() < 0.3:
                        flags |= 0x04                           # RST
                recs.append({
                    "src": f["src"], "dst": f["dst"], "sport": random.randint(32768, 60999),
                    "dport": f["dport"], "flags": flags, "bytes": nbytes, "pkts": pkts,
                    "dur_ms": dur_ms,
                    "in_if": iface_index(device, f["src"], "in"),
                    "out_if": iface_index(device, f["dst"], "out"),
                })
        return recs


NET = None
_local_mode = os.getenv("DEFAULT_MODE", "auto")


def tick_loop():
    last = time.time()
    while True:
        time.sleep(1)
        now = time.time()
        for d in NET.devices.values():
            d.tick(now - last, now)
        NET.run_events()
        last = now


def netflow_loop():
    while True:
        time.sleep(10)
        for d in NET.devices.values():
            if not d.netflow_port or d.offline:
                continue
            try:
                recs = NET.flow_records(d)
                for i in range(0, len(recs), 20):
                    _nf_sock.sendto(netflow_packet(d, recs[i:i + 20]), (COLLECTOR_HOST, d.netflow_port))
            except Exception:
                log.exception("netflow export failed for %s", d.name)


def scenario_loop():
    """Re-evaluates the schedule every 10s; an SSM value other than 'auto' overrides it."""
    ssm = None
    if SCENARIO_PARAM:
        import boto3
        ssm = boto3.client("ssm", region_name=AWS_REGION)
    while True:
        mode = _local_mode
        if ssm:
            try:
                mode = ssm.get_parameter(Name=SCENARIO_PARAM)["Parameter"]["Value"].strip() or "auto"
            except Exception as e:
                log.warning("scenario poll failed, keeping %s: %s", NET.mode, e)
                mode = NET.mode
        if mode != "auto" and mode not in OVERRIDES:
            log.warning("unknown scenario %r, using auto", mode)
            mode = "auto"
        try:
            NET.apply(mode)
        except Exception:
            log.exception("applying scenario %s failed", mode)
        time.sleep(10)


class Handler(BaseHTTPRequestHandler):
    def _json(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/scenario":
            self._json(200, {"mode": NET.mode, "conditions": sorted(NET.active), "since": NET.since,
                             **NET.effects()})
        elif self.path == "/health":
            self._json(200, {"ok": True})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        # Local testing only; in ECS the SSM parameter is the source of truth.
        global _local_mode
        if self.path != "/scenario":
            return self._json(404, {"error": "not found"})
        length = int(self.headers.get("Content-Length", 0))
        try:
            name = json.loads(self.rfile.read(length) or b"{}").get("scenario", "")
        except ValueError:
            name = ""
        if name != "auto" and name not in OVERRIDES:
            return self._json(400, {"error": f"scenario must be auto or one of {sorted(OVERRIDES)}"})
        _local_mode = name
        NET.apply(name)
        self._json(200, {"mode": NET.mode, "conditions": sorted(NET.active)})

    def log_message(self, *args):
        pass


def main():
    global NET
    with open(TOPOLOGY_FILE) as f:
        topo = yaml.safe_load(f)
    NET = Network(topo)
    hostsim.start(topo.get("hosts", []))
    for d in NET.devices.values():
        threading.Thread(target=snmp_server, args=(d,), daemon=True).start()
    for fn in (tick_loop, netflow_loop, scenario_loop, background_loop):
        threading.Thread(target=fn, daemon=True).start()
    log.info("netsim up: %d devices, http :%d, schedule tz %s", len(NET.devices), HTTP_PORT, SCHEDULE_TZ)
    ThreadingHTTPServer(("0.0.0.0", HTTP_PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()

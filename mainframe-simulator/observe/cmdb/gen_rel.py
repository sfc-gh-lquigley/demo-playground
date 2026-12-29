"""Build cmdb_rel_ci.csv (ServiceNow relationship table) from servicenow_cmdb_ci.csv."""
import csv, hashlib, os

here = os.path.dirname(os.path.abspath(__file__))
cis = {r["name"]: r for r in csv.DictReader(open(os.path.join(here, "servicenow_cmdb_ci.csv")))}

def sid(s):
    return hashlib.md5(("wt-cmdb-rel:" + s).encode()).hexdigest()

rels = []
def rel(parent, child, rtype, port=""):
    p, c = cis[parent], cis[child]
    rels.append({
        "sys_id": sid(f"{parent}|{child}|{rtype}"),
        "parent": p["sys_id"], "parent_name": parent, "parent_class": p["sys_class_name"],
        "parent_correlation_key_type": p["correlation_key_type"],
        "type": rtype,
        "child": c["sys_id"], "child_name": child, "child_class": c["sys_class_name"],
        "child_correlation_key_type": c["correlation_key_type"],
        "u_port": port,
        "sys_updated_on": p["sys_updated_on"],
    })

for name, r in cis.items():
    if r["ci_category"] == "Business Service":
        for d in filter(None, r["u_depends_on"].split(";")):
            rel(name, d, "Depends on::Used by")
    elif r["ci_category"] == "Application":
        rel(name, r["u_runs_on_host"], "Runs on::Runs")
        for d in filter(None, r["u_depends_on"].split(";")):
            rel(name, d, "Depends on::Used by")
    elif r["ci_category"] == "Server":
        rel(name, r["u_connected_switch"], "Connects to::Connected by", r["u_switch_port"])

# Network fabric: ToR -> WAN router -> circuit -> DC core
for sw, rtr in [("sw-usw2-a", "wan-rtr-usw2"), ("sw-use1-b", "wan-rtr-use1")]:
    rel(sw, rtr, "Connects to::Connected by", "Te1/1/1")
for rtr, ckt in [("wan-rtr-usw2", "dx-circuit-a"), ("wan-rtr-use1", "dx-circuit-b")]:
    rel(rtr, ckt, "Connects to::Connected by", "Te0/0/1")
for ckt, port in [("dx-circuit-a", "Eth1/1"), ("dx-circuit-b", "Eth1/2")]:
    rel(ckt, "core-dc-sw-01", "Connects to::Connected by", port)

out = os.path.join(here, "servicenow_cmdb_rel_ci.csv")
with open(out, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rels[0].keys()))
    w.writeheader()
    w.writerows(rels)
print(len(rels), "relationships ->", out)

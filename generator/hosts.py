"""Configuration files of the auxiliary (non-Cisco) nodes, network part only (S2-1).

S2-1 renders what the network needs from every endpoint, server and container:
hostname, the lab-only user and the addressing of each interface (static, DHCP,
SLAAC, 802.1Q subinterface, Linux bond for HV1, OOB NIC). S2-2 adds the
services (BIND9, TACACS+, FreeRADIUS, Syslog NG, Nginx, Dnsmasq, SFTP, Ansible,
lldpd, namespaces on HV1) to the same files through this module.

File names per node definition come from inventory/lab.yml `platforms.*.config_files`
(copied from official CML sample labs, D-132). Node types whose file names no
source gives (wireless-ap, wireless-client, wan_emulator) get no configuration
(CONFIRM-IN-CML, design/PENDING-REF-EXPORT.md). The base state uses the same
files: base differs from golden only on the Cisco devices (D-136).
"""
from __future__ import annotations

import base64
import ipaddress

import services

TEMPLATE = {
    "alpine": "hosts/alpine-node.cfg.j2",
    "desktop": "hosts/alpine-node.cfg.j2",
    "server": "hosts/server-iosxe_config.txt.j2",
    "ubuntu": None,  # two files: user-data + network-config
    "container": "hosts/container-boot.sh.j2",
}


def nic(lab, node, itf):
    """Addressing of one interface in a form the shell and netplan templates can use."""
    label = lab.label(node, itf["slot"])
    out = {"dev": label, "slot": itf["slot"], "desc": itf.get("desc", ""), "dhcp4": itf.get("ipv4") == "dhcp",
           "ipv4": None, "gw4": itf.get("gw4"), "ipv6": None, "gw6": itf.get("gw6"),
           "slaac": itf.get("ipv6") in ("slaac", "slaac-eui64"), "eui64": itf.get("ipv6") == "slaac-eui64",
           "oob": bool(itf.get("oob")), "bond": itf.get("bond"), "vlans": []}
    if isinstance(itf.get("ipv4"), str) and "/" in itf["ipv4"]:
        a = ipaddress.ip_interface(itf["ipv4"])
        out.update({"ipv4": str(a), "addr": str(a.ip), "mask": str(a.netmask)})
    if isinstance(itf.get("ipv6"), str) and "/" in itf["ipv6"]:
        out["ipv6"] = str(ipaddress.ip_interface(itf["ipv6"]))
    for sub in itf.get("subinterfaces", []):
        if sub.get("bridge_only"):
            continue
        v = {"vlan": sub["vlan"], "dev": f"{label}.{sub['vlan']}", "dhcp4": sub.get("ipv4") == "dhcp",
             "ipv4": str(ipaddress.ip_interface(sub["ipv4"])) if "/" in str(sub.get("ipv4", "")) else None,
             "gw4": sub.get("gw4")}
        out["vlans"].append(v)
    return out


def context(lab, node):
    creds = lab.data["credentials"]
    dns = lab.profiles["mgmt"]["company"]["name_servers"]
    if node["site"] == "INTERNET":
        dns = list(lab.data["dns"]["internal"]["forwarders"])
    dns = node.get("name_servers", dns)
    nics = [nic(lab, node, i) for i in node.get("interfaces", [])]
    bonds = []
    for b in node.get("bonds", []):
        bonds.append({"name": b["name"], "mode": b["mode"],
                      "members": [lab.label(node, s) for s in b["members"]],
                      "vlans": [{"vlan": v["vlan"], "ipv4": str(ipaddress.ip_interface(v["ipv4"])), "gw4": v.get("gw4"),
                                 "bridge": f"br{v['vlan']}" if any(vm["vlan"] == v["vlan"] for vm in node.get("vms", [])) else None}
                                for v in b.get("vlans", [])]})
    return {
        "name": node["name"],
        "hostname": node["name"].lower(),
        "function": node["function"],
        "inventory_version": lab.meta["inventory_version"],
        "notice": creds["notice"],
        "user": creds["linux_user"],
        "domain": lab.meta["domain"],
        "dns": dns,
        "nics": nics,
        "lab_nics": [n for n in nics if not n["oob"] and not n["bond"]],
        "oob_nics": [n for n in nics if n["oob"]],
        "bonds": bonds,
        "lab_routes": list(lab.data["oob"]["lab_routes_via_lab_nic"]),
        "preferred_platform": node.get("preferred_platform"),
        "services": node.get("services", []),
        "smtp": lab.data["services"]["smtp"] if "smtp" in node.get("services", []) else None,
        "heredocs": [],
    }


def ubuntu_services(lab, env, node, ctx):
    """Context for the S2-2 part of user-data: staged service files, bootstrap script, packages."""
    names = node.get("services", [])
    if not names:
        return None
    cfg = lab.data["services"]["ubuntu"]
    pk = cfg["packages"]
    packages = []
    for p in pk["common"] + [p for s in names for p in pk.get(s, [])]:
        if p not in packages:
            packages.append(p)
    staged = []
    for f in services.node_files(lab, env, node):
        rel = f"{f['dir']}/{f['name']}"
        if f.get("encoding") == "b64":
            raw = f["content"] if isinstance(f["content"], bytes) else f["content"].encode("utf-8")
            content = base64.encodebytes(raw).decode("ascii").rstrip("\n")
        else:
            content = f["content"].rstrip("\n")
        staged.append({"staged": rel, "path": f"{cfg['stage_dir']}/{rel}", "target": f["target"], "mode": f["mode"],
                       "owner": f["owner"] if not f["target"].startswith("~/") else f"{ctx['user']['username']}:{ctx['user']['username']}",
                       "content": content, "encoding": f.get("encoding")})
    oob = [n["dev"] for n in ctx["nics"] if n["oob"]]
    bctx = {"v": lab.meta["inventory_version"], "node": node["name"], "services": names, "stage": cfg["stage_dir"],
            "status": cfg["status"], "log": cfg["log"], "user": ctx["user"]["username"], "oob_dev": oob[0],
            "packages": packages, "apt_attempts": cfg["apt_attempts"], "apt_retry": cfg["apt_retry_seconds"],
            "files": staged, "sftp": lab.data["services"]["sftp"],
            "states": lab.data["lab_states"] if (lab.data.get("lab_states") or {}).get("file_server") == node["name"] else None, "ansible": lab.data["services"]["ansible_control"],
            "collections": [f"{c['name']} {c['version']}" for c in services.lab_collections()]}
    script = env.get_template("services/ubuntu/lab-bootstrap.sh.j2").render(c=bctx)
    write = [{"path": s["path"], "mode": "0644", "content": s["content"], "encoding": s["encoding"]} for s in staged]
    write.append({"path": cfg["bootstrap"], "mode": "0755", "content": script.rstrip("\n"), "encoding": None})
    return {"services": names, "stage": cfg["stage_dir"], "bootstrap": cfg["bootstrap"], "status": cfg["status"],
            "write": write, "script": script}


def container_services(lab, env, node, ctx):
    """CML files (mounted by the node definition) and boot.sh heredocs of a container's services."""
    mounted, heredocs = {}, []
    for f in services.node_files(lab, env, node):
        if f["cml_file"]:
            mounted[f["cml_file"]] = f["content"]
        else:
            heredocs.append({"target": f["target"], "mode": f["mode"], "content": f["content"].rstrip("\n")})
    return mounted, heredocs


def files(lab, env, node):
    """[(file name, content)] for the CML `configuration` list of an auxiliary node."""
    plat = lab.plat(node)
    kind = plat["kind"]
    names = plat.get("config_files")
    if not isinstance(names, list):
        return []  # CONFIRM-IN-CML: no documented file name for this node definition
    if kind == "plumbing":
        if node["platform"] == "ext-connector":
            return [(names[0], node["config"]["mode"].upper())]
        return []
    ctx = context(lab, node)
    if node["platform"] == "ubuntu":
        ctx["svc"] = ubuntu_services(lab, env, node, ctx)
        return [("user-data", env.get_template("hosts/ubuntu-user-data.j2").render(c=ctx)),
                ("network-config", env.get_template("hosts/ubuntu-network-config.j2").render(c=ctx))]
    if kind == "container":
        mounted, ctx["heredocs"] = container_services(lab, env, node, ctx)
        mounted["boot.sh"] = env.get_template(TEMPLATE["container"]).render(c=ctx)
        unknown = sorted(set(mounted) - set(names))
        if unknown:
            raise SystemExit(f"{node['name']}: files {unknown} are not configuration files of {node['platform']}")
        return [(name, mounted[name]) for name in names if name in mounted]
    tpl = TEMPLATE.get(node["platform"])
    return [(names[0], env.get_template(tpl).render(c=ctx))]

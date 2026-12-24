"""Render contexts for the Cisco network devices (S2-1).

build.py turns these contexts into IOS XE / Catalyst 9800 configurations with the
Jinja2 role templates in generator/templates/ios/. Everything here is derived from
inventory/lab.yml through model.Lab; nothing is hand-written per device. The
contexts are plain dicts and lists in a fixed order, so the output is deterministic.

States (spec §7, D-124):
- golden: every LLD feature configured.
- base:   hostname, local admin, console/VTY, SSH v2 and the management
          interface with its address (Loopback0 on routers, cores and DCSW1;
          VLAN 99 SVI and default gateway on access switches and WLC1).
"""
from __future__ import annotations

import ipaddress

ROLE_TEMPLATE = {
    "iol": "ios/router.j2",
    "iol-l2-l3": "ios/switch-l3.j2",
    "iol-l2-access": "ios/switch-access.j2",
    "cat9800cl": "ios/wlc.j2",
}
BASE_TEMPLATE = {
    "iol": "ios/base-router.j2",
    "iol-l2-l3": "ios/base-switch.j2",
    "iol-l2-access": "ios/base-switch.j2",
    "cat9800cl": "ios/base-wlc.j2",
}
SITE_NAMES = {"HQ": "HQ", "BR1": "Branch-1", "BR2": "Branch-2", "SOHO": "SOHO", "INTERNET": "Internet"}


# --------------------------------------------------------------------- helpers
def v4(text):
    """'10.0.0.1/30' -> '10.0.0.1 255.255.255.252'."""
    i = ipaddress.ip_interface(str(text))
    return f"{i.ip} {i.netmask}"


def net_mask(text):
    n = ipaddress.ip_network(str(text))
    return f"{n.network_address} {n.netmask}"


def vlan_list(vlans):
    return ",".join(str(v) for v in sorted(int(x) for x in vlans))


def role_key(lab, node):
    p = node["platform"]
    if p == "iol-l2":
        return "iol-l2-l3" if node.get("ip_routing") else "iol-l2-access"
    return p


def device_slots(lab, node):
    """Interface slots the CML node declares: every used slot, at least the REF-EXPORT default
    count, and for IOL/IOL-L2 whole groups of four (one IOL slot = Ethernet x/0-x/3)."""
    plat = lab.plat(node)
    used = [i["slot"] for i in node.get("interfaces", [])]
    used += [s.get("parent_slot") for s in node.get("subinterfaces", [])]
    used = [u for u in used if u is not None]
    count = max([int((plat.get("interface_label") or {}).get("ref_export_slots") or 0)] + [u + 1 for u in used])
    if node["platform"] in ("iol", "iol-l2"):
        count = -(-count // 4) * 4
    return min(count, int(plat.get("max_interfaces", count))) if node["platform"] in ("iol", "iol-l2") else count


def acl_by_ref(lab, ref):
    """ACL definition from an inventory key (GUEST-IN, ACL120-OUTSIDE-IN) or a numbered name ('10')."""
    if ref is None:
        return None
    if ref in lab.acls:
        return lab.acls[ref]
    for acl in lab.acls.values():
        if str(acl["name"]) == str(ref):
            return acl
    raise KeyError(f"ACL {ref} not in inventory")


def acl_ctx(acl):
    return {"name": str(acl["name"]), "type": acl["type"], "numbered": bool(acl["numbered"]),
            "entries": list(acl["entries"]), "purpose": acl["purpose"]}


def mgmt_source(node):
    return "Loopback0" if node.get("loopback0") else "Vlan99"


# --------------------------------------------------------------------- common blocks
def common(lab, node, state):
    prof = node.get("profiles", {})
    creds = lab.data["credentials"]
    mgmt = dict(lab.profiles["mgmt"][prof.get("mgmt", "company")])
    ctx = {
        "name": node["name"],
        "function": node["function"],
        "role": node["role"],
        "site": node["site"],
        "state": state,
        "inventory_version": lab.meta["inventory_version"],
        "notice": creds["notice"],
        "admin": creds["local_admin"],
        "enable_secret": creds["enable_secret"],
        "mgmt": mgmt,
        "mgmt_profile": prof.get("mgmt", "company"),
        "domain": mgmt["domain"],
        "dns_forwarder": bool(node.get("dns_forwarder")),
        "timezone": lab.meta.get("timezone", "UTC"),
    }
    vty = acl_by_ref(lab, mgmt.get("vty_acl")) if mgmt.get("vty_acl") else None
    ctx["vty_acl"] = acl_ctx(vty) if vty else None
    return ctx


def aaa_ctx(lab, node):
    name = node["profiles"]["aaa"]
    p = lab.profiles["aaa"][name]
    creds = lab.data["credentials"]
    out = {"profile": name, "method": p["method"], "group": p.get("group"), "server": p.get("server"),
           "accounting": [], "source": mgmt_source(node)}
    for acc in p.get("accounting") or []:
        words = acc.split()
        n = 2 if words[0] == "commands" else 1   # "commands 15 start-stop ..." keeps its level
        out["accounting"].append({"type": " ".join(words[:n]), "method": " ".join(words[n:])})
    if p["method"] == "tacacs+":
        out["key"] = creds["tacacs_key"]
    elif p["method"] in ("radius", "local+radius-wlan"):
        out["key"] = creds["radius_key"]
    return out


def syslog_ctx(lab, node):
    return dict(lab.profiles["syslog"][node["profiles"]["syslog"]])


def snmp_ctx(lab, node):
    name = node["profiles"].get("snmp", "none")
    p = lab.profiles["snmp"].get(name)
    if not p:
        return None
    creds = lab.data["credentials"]
    acl = acl_by_ref(lab, p["v2c_ro_acl"])
    v3 = creds["snmp_v3"]
    site = lab.sites[node["site"]]["name"]
    return {"community": creds["snmp_v2c_ro"], "acl": acl_ctx(acl), "group": p["v3_group"], "level": p["v3_level"],
            "user": v3["user"], "auth": v3["auth"], "auth_password": v3["auth_password"],
            "priv": v3["priv"], "priv_password": v3["priv_password"], "trap_host": p["trap_host"],
            "traps": list(p["traps"]), "location": f"{lab.meta['company']}, {site}",
            "contact": f"netops@{lab.meta['domain']}"}


def ntp_ctx(lab, node):
    name = node["profiles"].get("ntp", "none")
    return lab.profiles["ntp"].get(name)


# --------------------------------------------------------------------- interfaces
def l2_ctx(lab, cfg, member=False):
    """Switchport settings from an effective port profile (model.Lab.l2cfg)."""
    if cfg is None:
        return None
    mode = cfg.get("mode")
    out = {"mode": mode, "profile": cfg.get("profile")}
    if mode == "access":
        out["access_vlan"] = cfg.get("access_vlan")
        out["voice_vlan"] = cfg.get("voice_vlan")
    else:
        out["native_vlan"] = cfg.get("native_vlan")
        out["allowed"] = vlan_list(cfg["allowed_vlans"]) if cfg.get("allowed_vlans") else None
        out["nonegotiate"] = bool(cfg.get("nonegotiate"))
    out.update({
        "portfast": bool(cfg.get("portfast")),
        "portfast_trunk": bool(cfg.get("portfast_trunk")),
        "bpduguard": bool(cfg.get("bpduguard")),
        "rootguard": bool(cfg.get("rootguard")),
        "loopguard": bool(cfg.get("loopguard")),
        "port_security": cfg.get("port_security"),
        "storm": cfg.get("storm_control"),
        "snoop_trust": bool(cfg.get("dhcp_snooping_trust")),
        "snoop_rate": cfg.get("dhcp_snooping_rate"),
        "dai_trust": bool(cfg.get("dai_trust")),
        "raguard": cfg.get("ra_guard"),
    })
    if member:  # port-channel members carry the switchport settings only; STP and security sit on the Po
        for k in ("portfast", "portfast_trunk", "bpduguard", "rootguard", "loopguard", "snoop_trust", "dai_trust"):
            out[k] = False
        for k in ("port_security", "storm", "snoop_rate", "raguard"):
            out[k] = None
    return out


def l3_fields(lab, node, src, ospf_node):
    """IPv4/IPv6/OSPF/FHRP/ACL/NAT fields of one routed interface from its inventory entry."""
    out = {"ipv4": None, "ipv4_dhcp": False, "ipv6": [], "ipv6_ll": src.get("ipv6_ll"), "ipv6_eui64": None,
           "ospf": None, "ospf6": False, "helper": list(src.get("helper", [])),
           "relay_trusted": bool(src.get("relay_trusted")), "acl_in": None, "nat": src.get("nat"),
           "hsrp": [], "vrrp": []}
    a4 = src.get("ipv4")
    if a4 == "dhcp":
        out["ipv4_dhcp"] = True
    elif a4:
        out["ipv4"] = v4(a4)
    a6 = src.get("ipv6")
    if isinstance(a6, str) and "/" in a6:
        out["ipv6"].append(str(ipaddress.ip_interface(a6)))
    if src.get("ipv6_eui64"):
        out["ipv6_eui64"] = str(ipaddress.ip_network(src["ipv6_eui64"]))
    if src.get("acl_in"):
        out["acl_in"] = str(acl_by_ref(lab, src["acl_in"])["name"])
    o = src.get("ospf")
    if o and ospf_node:
        out["ospf"] = {"network": o.get("network"), "priority": o.get("priority"), "passive": bool(o.get("passive"))}
        out["ospf6"] = bool(out["ipv6"] or out["ipv6_eui64"])
    f = src.get("fhrp")
    if f:
        if f["protocol"] == "hsrp":
            out["hsrp"].append({"group": f["group"], "af": "ipv4", "vip": f["vip"], "priority": f["priority"],
                                "preempt": bool(f.get("preempt"))})
            if f.get("ipv6_vip"):
                out["hsrp"].append({"group": f.get("ipv6_group", f["group"]), "af": "ipv6", "vip": f["ipv6_vip"],
                                    "priority": f["priority"], "preempt": bool(f.get("preempt"))})
        else:
            out["vrrp"].append({"group": f["group"], "af": "ipv4", "vip": f["vip"], "priority": f["priority"]})
            if f.get("ipv6_vip"):
                out["vrrp"].append({"group": f.get("ipv6_group", f["group"]), "af": "ipv6", "vip": f["ipv6_vip"],
                                    "priority": f["priority"]})
    return out


def interfaces(lab, node):
    """Ordered interface list: Loopback0, tunnels, port-channels, physical (+ subinterfaces), SVIs."""
    ospf_node = bool(node.get("ospf"))
    is_switch = node["platform"] == "iol-l2"
    out = []
    lo = node.get("loopback0")
    if lo:
        e = {"name": "Loopback0", "kind": "loopback", "shutdown": False,
             "desc": "Management and OSPF router ID" if ospf_node else "Management"}
        e.update(l3_fields(lab, node, lo, ospf_node))
        if ospf_node:
            e["ospf"] = {"network": None, "priority": None, "passive": False}
            e["ospf6"] = bool(e["ipv6"])
        out.append(e)
    for tun in node.get("tunnels", []):
        e = {"name": f"Tunnel{tun['id']}", "kind": "tunnel", "desc": tun["desc"], "shutdown": False,
             "source": lab.label(node, tun["source_slot"]), "destination": tun["destination"],
             "mode": tun["mode"]}
        e.update(l3_fields(lab, node, tun, ospf_node))
        out.append(e)
    for pc in node.get("port_channels", []):
        e = {"name": f"Port-channel{pc['id']}", "kind": "po", "desc": pc["desc"], "shutdown": False,
             "routed": pc["type"] == "l3"}
        if pc["type"] == "l3":
            e.update(l3_fields(lab, node, pc, ospf_node))
            e["l2"] = None
        else:
            e["l2"] = l2_ctx(lab, lab.l2cfg(node, pc["members"][0]))
        out.append(e)
    subs = {}
    for sub in node.get("subinterfaces", []):
        subs.setdefault(sub["parent_slot"], []).append(sub)
    declared = {i["slot"]: i for i in node.get("interfaces", [])}
    for slot in range(device_slots(lab, node)):
        label = lab.label(node, slot)
        itf = declared.get(slot)
        if itf is None:
            out.append({"name": label, "kind": "unused", "desc": "UNUSED", "shutdown": True,
                        "parking": 998 if is_switch else None})
            continue
        peer, _ = lab.peer(node["name"], slot)
        e = {"name": label, "kind": "phys", "desc": itf.get("desc", ""), "shutdown": False,
             "cdp": itf.get("cdp", True), "lldp": itf.get("lldp", True), "peer": peer, "routed": False,
             "l2": None, "channel_group": None, "trunk_parent": False}
        if "channel_group" in itf:
            pc = lab.port_channel(node, itf["channel_group"])
            e["channel_group"] = {"id": pc["id"], "mode": pc["lacp"]}
            if pc["type"] == "l3":
                e["routed"] = True
            else:
                e["l2"] = l2_ctx(lab, lab.l2cfg(node, slot), member=True)
        elif itf.get("mode") == "trunk-subif":
            e["trunk_parent"] = True
        elif is_switch and lab.l2cfg(node, slot) is not None:
            e["l2"] = l2_ctx(lab, lab.l2cfg(node, slot))
        elif node["platform"] == "cat9800cl" and itf.get("mode") == "trunk":
            e["l2"] = {"mode": "trunk", "native_vlan": itf.get("native_vlan"),
                       "allowed": vlan_list(itf["allowed_vlans"]), "nonegotiate": False}
        else:
            e["routed"] = is_switch
            e.update(l3_fields(lab, node, itf, ospf_node))
        out.append(e)
        for sub in sorted(subs.get(slot, []), key=lambda s: s["vlan"]):
            s = {"name": f"{label}.{sub['vlan']}", "kind": "subif", "desc": sub.get("desc", f"VLAN {sub['vlan']} "
                 f"{lab.vlans[sub['vlan']]['name']}"), "shutdown": False, "vlan": sub["vlan"]}
            s.update(l3_fields(lab, node, sub, ospf_node))
            out.append(s)
    for svi in node.get("svis", []):
        e = {"name": f"Vlan{svi['vlan']}", "kind": "svi",
             "desc": svi.get("desc", f"{lab.vlans[svi['vlan']]['name']} gateway" if node.get("ip_routing")
                             else f"{lab.vlans[svi['vlan']]['name']} management"), "shutdown": False}
        e.update(l3_fields(lab, node, svi, ospf_node))
        out.append(e)
    blank = l3_fields(lab, node, {}, False)
    for e in out:
        for k, v in blank.items():
            e.setdefault(k, v)
        for k, v in (("l2", None), ("channel_group", None), ("trunk_parent", False), ("routed", False)):
            e.setdefault(k, v)
    return out


# --------------------------------------------------------------------- routing and services
def routing_ctx(lab, node, ifs):
    o = node.get("ospf")
    ctx = {"ospf": None, "static4": [], "static6": []}
    if o:
        passive = [i["name"] for i in ifs if i.get("ospf") and i["ospf"].get("passive")]
        passive6 = [i["name"] for i in ifs if i.get("ospf6") and i["ospf"].get("passive")]
        do = o.get("default_originate")
        ctx["ospf"] = {
            "rid": o["router_id"], "passive": passive, "passive6": passive6,
            "default": {"metric": do["metric"], "metric_type": do["metric_type"]} if do else None,
            "v6": any(i.get("ospf6") for i in ifs), "default6": bool(o.get("ospfv3_default_originate")),
        }
    for r in node.get("static_routes", []):
        net = ipaddress.ip_network(r["prefix"])
        ad = r.get("distance")
        if net.version == 4:
            ctx["static4"].append({"dest": f"{net.network_address} {net.netmask}", "nh": str(r["next_hop"]),
                                   "ad": ad, "purpose": r["purpose"], "kind": r["kind"]})
        else:
            ctx["static6"].append({"dest": str(net), "nh": str(r["next_hop"]), "ad": ad, "purpose": r["purpose"],
                                   "kind": r["kind"]})
    return ctx


def nat_ctx(lab, node):
    nat = node.get("nat")
    if not nat:
        return None
    out = {"pat": None, "static": []}
    if nat.get("pat"):
        acl = acl_by_ref(lab, nat["pat"]["acl"])
        out["pat"] = {"acl": str(acl["name"]), "outside": lab.label(node, nat["pat"]["outside_slot"])}
    for st in nat.get("static", []) or []:
        out["static"].append({"inside": st["inside"], "outside": st["outside"], "purpose": st["purpose"]})
    return out


def dhcp_ctx(lab, node):
    ds = node.get("dhcp_server")
    if not ds or node["platform"] not in ("iol", "iol-l2"):
        return None
    excluded, pools = [], []
    for p in ds["pools"]:
        for rng in p.get("exclude", []) or []:
            a, _, b = str(rng).partition("-")
            excluded.append(f"{a} {b}" if b and b != a else a)
        pools.append({"name": p["name"], "network": net_mask(p["network"]), "router": p.get("default_router"),
                      "dns": " ".join(p.get("dns", [])), "domain": p.get("domain"),
                      "lease": p.get("lease_days", 1), "option43": p.get("option43_hex"),
                      "purpose": p.get("purpose")})
    return {"excluded": excluded, "pools": pools}


def ipsec_ctx(lab, node):
    tuns = node.get("tunnels", [])
    if not tuns:
        return None
    t = tuns[0]
    peer = lab.owner_of(t["destination"])
    return {"peer_name": sorted(peer)[0] if peer else "PEER", "peer": t["destination"],
            "psk": lab.data["credentials"]["ipsec_psk"]}


def acls_on_node(lab, node, ctx):
    """Every ACL the device references (VTY, SNMP, interfaces, NAT), numbered first, in a fixed order.
    Interface and NAT references are inventory keys, VTY and SNMP references are ACL names."""
    refs = []
    mgmt = lab.profiles["mgmt"][node["profiles"].get("mgmt", "company")]
    if mgmt.get("vty_acl"):
        refs.append(mgmt["vty_acl"])
    snmp = lab.profiles["snmp"].get(node["profiles"].get("snmp", "none"))
    if snmp:
        refs.append(snmp["v2c_ro_acl"])
    srcs = list(node.get("interfaces", [])) + list(node.get("svis", [])) + list(node.get("subinterfaces", []))
    srcs += [pc for pc in node.get("port_channels", [])]
    refs += [s["acl_in"] for s in srcs if s.get("acl_in")]
    if (node.get("nat") or {}).get("pat"):
        refs.append(node["nat"]["pat"]["acl"])
    out, seen = [], set()
    for r in refs:
        acl = acl_ctx(acl_by_ref(lab, r))
        if acl["name"] in seen:
            continue
        seen.add(acl["name"])
        out.append(acl)
    return sorted(out, key=lambda a: (not a["numbered"], int(a["name"]) if a["numbered"] else 0, a["name"]))


def switching_ctx(lab, node, ifs):
    if node["platform"] != "iol-l2":
        return None
    groups = []
    for prio, vl in sorted((node.get("stp") or {}).get("priority", {}).items(), key=lambda kv: int(kv[0])):
        groups.append({"priority": int(prio), "vlans": vlan_list(vl)})
    sec = node.get("l2_security")
    l2sec = None
    if sec:
        l2sec = {"snoop_vlans": vlan_list(sec["dhcp_snooping_vlans"]), "option82": sec["option82"],
                 "dai_vlans": vlan_list(sec["dai_vlans"]), "recovery": list(sec["errdisable_recovery"]),
                 "interval": sec["errdisable_interval"]}
    ra = sorted({i["l2"]["raguard"] for i in ifs if i.get("l2") and i["l2"].get("raguard")})
    roles = {"HOST-PORTS": "host", "ROUTER-UPLINKS": "router"}
    return {
        "vlans": [{"id": v, "name": lab.vlans[v]["name"]} for v in node.get("vlans", [])],
        "stp_mode": (node.get("stp") or {}).get("mode", "rapid-pvst"),
        "stp_groups": groups,
        "l2sec": l2sec,
        "raguard": [{"name": r, "role": roles[r]} for r in ra],
        "ip_routing": bool(node.get("ip_routing")),
        "default_gateway": node.get("default_gateway"),
    }


def wlc_ctx(lab, node):
    w = lab.data["wireless"]
    creds = lab.data["credentials"]
    wlans = []
    for wl in w["wlans"]:
        wlans.append({"id": wl["id"], "ssid": wl["ssid"], "vlan": wl["vlan"],
                      "dot1x": "802.1X" in wl["security"],
                      "psk": creds["wlan_psk_guest"] if "PSK" in wl["security"] and "802.1X" not in wl["security"] else None,
                      "policy": f"PP-{wl['ssid'].split('-')[0]}", "security": wl["security"]})
    return {"wlans": wlans, "policy_tag": "PT-HQ", "ssc_password": creds["wlc_ssc_password"],
            "country": "US", "vlans": [{"id": v, "name": lab.vlans[v]["name"]} for v in (60, 70, 99, 999)],
            "default_gateway": node.get("default_gateway"), "dot1x_list": "WLAN-DOT1X"}


# --------------------------------------------------------------------- entry point
def context(lab, node, state):
    ctx = common(lab, node, state)
    ctx["role_key"] = role_key(lab, node)
    ctx["template"] = (ROLE_TEMPLATE if state == "golden" else BASE_TEMPLATE)[ctx["role_key"]]
    ifs = interfaces(lab, node)
    ctx["interfaces"] = ifs
    ctx["mgmt_source"] = mgmt_source(node)
    ctx["loopback"] = next((i for i in ifs if i["kind"] == "loopback"), None)
    ctx["mgmt_svi"] = next((i for i in ifs if i["kind"] == "svi" and i["name"] == "Vlan99"), None)
    ctx["aaa"] = aaa_ctx(lab, node)
    ctx["syslog"] = syslog_ctx(lab, node)
    ctx["snmp"] = snmp_ctx(lab, node)
    ctx["ntp"] = ntp_ctx(lab, node)
    ctx.update(routing_ctx(lab, node, ifs))
    ctx["nat"] = nat_ctx(lab, node)
    ctx["dhcp"] = dhcp_ctx(lab, node)
    ctx["ipsec"] = ipsec_ctx(lab, node)
    ctx["acls"] = acls_on_node(lab, node, ctx)
    ctx["sw"] = switching_ctx(lab, node, ifs)
    ctx["ipv6_routing"] = any(i.get("ipv6") or i.get("ipv6_eui64") for i in ifs) and node["platform"] != "cat9800cl"
    ctx["hsrp"] = any(i.get("hsrp") for i in ifs)
    ctx["vrrp"] = any(i.get("vrrp") for i in ifs)
    ctx["wlc"] = wlc_ctx(lab, node) if node["platform"] == "cat9800cl" else None
    ctx["default_gateway"] = node.get("default_gateway")
    # SCP server (4.2): every company router and every IOL-L2 switch; the providers keep SSH only.
    ctx["scp_server"] = node["platform"] == "iol-l2" or (node["platform"] == "iol" and ctx["mgmt_profile"] == "company")
    return ctx

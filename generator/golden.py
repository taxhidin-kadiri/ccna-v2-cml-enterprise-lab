"""Golden-state verification data (S2-3).

`expectations(lab)` derives, from inventory/lab.yml, every check that
`ansible/playbooks/verify_golden.yml` runs on the running golden lab and that
docs/IMPORT-AND-BOOT.md shows by hand:

- device checks (show commands over SSH from ANSIBLE1, one regex list per check):
  OSPF neighbours, DR/BDR, HSRP/VRRP states, port-channels, trunks, STP roots,
  DHCP leases through the relays (server pools and snooping bindings), NAT
  translations, TACACS+/RADIUS logins (`test aaa`), syslog configuration,
  layer-3 interface status and the WLC (best effort, wireless is beta);
- probes run on ANSIBLE1 itself: the bootstrap status and services of the Ubuntu
  servers, every container service (DNS, web /health, TACACS+, syslog, SMTP,
  SFTP), reachability of every statically addressed node, the Internet through PAT;
- syslog arrival: SYSLOG1 relays what it receives to a listener the playbook
  starts on ANSIBLE1 (UDP, `services.syslog.verify_relay`); every device must
  appear in it during the run.

The regexes follow the documented IOS XE output formats. None of them comes
from a captured device output yet: they are Expected until the owner's Stage 2
CML test (design/feature-support.md F100).
"""
from __future__ import annotations

import ipaddress
import re

import yaml

ABBR = (("GigabitEthernet", "Gi"), ("Ethernet", "Et"), ("Port-channel", "Po"), ("Vlan", "Vl"))
AREAS = {
    "ospf": "1 OSPF neighbours",
    "dr": "2 OSPF DR/BDR",
    "fhrp": "3 HSRP/VRRP",
    "lacp": "4 Port-channels",
    "trunk": "5 Trunks",
    "dhcp": "6 DHCP through relay",
    "dns": "7 DNS",
    "nat": "8 NAT",
    "aaa": "9 TACACS+/RADIUS",
    "syslog": "10 Syslog",
    "if": "Interfaces",
    "stp": "STP root",
    "svc": "Services",
    "reach": "Reachability",
    "inet": "Real Internet",
    "wlan": "Wireless (beta)",
}
AREA_LEAVES = {
    "ospf": "3.3.a 3.3.b 3.3.d", "dr": "3.3.c", "fhrp": "3.4", "lacp": "2.1.c", "trunk": "2.1.b", "dhcp": "1.7 4.7.a",
    "dns": "4.4", "nat": "4.3", "aaa": "4.1", "syslog": "5.6", "if": "2.1.a 2.1.d 2.4", "stp": "2.5.a",
    "svc": "1.2 4.2 4.4 5.5", "reach": "2.4", "inet": "4.3 4.4 3.2.a", "wlan": "1.5.c 2.2.b",
}
RUN = "@RUN@"          # replaced by the playbook with the run marker
MARK = "VERIFY-GOLDEN"


def esc(text):
    return re.escape(str(text))


def short(ifname):
    for long_name, abbr in ABBR:
        if ifname.startswith(long_name):
            return abbr + ifname[len(long_name):]
    return ifname


def ip_of(value):
    return str(ipaddress.ip_interface(value).ip)


def compact(check):
    """Drop default fields (absent: [], best_effort: false); the filter plugin supplies them."""
    return {k: v for k, v in check.items() if not (k == "absent" and not v) and not (k == "best_effort" and not v)}


def want(regex, what):
    return {"re": regex, "what": what}


class Book:
    """Collects device checks and keeps per-device command order stable."""

    def __init__(self):
        self.devices = {}
        self.count = {}
        self.samples = {}   # (device, command) -> [SAMPLE output fragments], see sample_text()
        self.frag = {}      # check id -> its own SAMPLE fragment (negative self-test of gate G43)

    def add(self, dev, area, cmd, text, wants, absent=(), best_effort=False, sample=""):
        d = self.devices.setdefault(dev, {"commands": [], "checks": []})
        if cmd not in d["commands"]:
            d["commands"].append(cmd)
        key = (dev, area)
        self.count[key] = self.count.get(key, 0) + 1
        lines = self.samples.setdefault((dev, cmd), [])
        if sample and sample not in lines:
            lines.append(sample)
        cid = f"{dev}-{area}-{self.count[key]:02d}"
        self.frag[cid] = sample
        d["checks"].append(compact({
            "id": cid,
            "area": AREAS[area],
            "text": text,
            "cmd": cmd,
            "want": list(wants),
            "absent": list(absent),
            "best_effort": bool(best_effort),
        }))


# --------------------------------------------------------------------------- helpers
def cisco_devices(lab):
    """Cisco devices reached by Ansible (no APs), in inventory order."""
    return [n for n in lab.nodes if lab.is_cisco(n) and n["platform"] != "wireless-ap"]


def is_wlc(node):
    return node["platform"] == "cat9800cl"


def mgmt_ip(node):
    if node.get("loopback0"):
        return ip_of(node["loopback0"]["ipv4"])
    svi = next(s for s in node.get("svis", []) if s["vlan"] == 99)
    return ip_of(svi["ipv4"])


def source_ip(lab, node, ifname):
    for i in lab.l3_interfaces(node):
        if i.name == ifname and i.ipv4 is not None:
            return str(i.ipv4.ip)
    return None


def ospf_segments(lab):
    """{subnet id: [L3If]} of OSPF interfaces that form adjacencies (not passive)."""
    seg = {}
    for i in lab.all_l3():
        node = lab.node[i.node]
        if not node.get("ospf") or not i.ospf or i.ospf.get("passive") or i.kind == "loopback":
            continue
        s = lab.subnet_of((i.ipv4 or i.ipv6).ip)
        seg.setdefault(s.id, []).append(i)
    return dict(sorted(seg.items()))


def dr_roles(members):
    """{node: DR|BDR|DROTHER} when priorities force the election, else None."""
    ranked = sorted(members, key=lambda m: -int(m.ospf.get("priority", 1)))
    prios = [int(m.ospf.get("priority", 1)) for m in ranked]
    if len(ranked) < 3 or prios[0] == prios[1] or prios[1] == prios[2] or prios[1] == 0:
        return None
    roles = {ranked[0].node: "DR", ranked[1].node: "BDR"}
    for m in ranked[2:]:
        roles[m.node] = "DROTHER"
    return roles


def vlan_text(vlans):
    """IOS-style VLAN list (ranges for consecutive IDs)."""
    vlans = sorted(set(vlans))
    out, start = [], None
    for k, v in enumerate(vlans):
        if start is None:
            start = v
        if k + 1 == len(vlans) or vlans[k + 1] != v + 1:
            out.append(str(start) if start == v else f"{start}-{v}")
            start = None
    return ",".join(out)


def dhcp_clients(lab):
    """[(client node, client ifname, switch or router node, port label, vlan, subnet)] for DHCP clients."""
    out = []
    for n in lab.nodes:
        if lab.is_cisco(n) and n["platform"] != "wireless-ap":
            continue
        for itf in n.get("interfaces", []):
            if itf.get("ipv4") != "dhcp" or itf.get("oob"):
                continue
            peer, pslot = lab.peer(n["name"], itf["slot"])
            if peer is None:
                continue
            pn = lab.node[peer]
            cfg = lab.l2cfg(pn, pslot)
            vlan = cfg.get("access_vlan") if cfg and cfg.get("mode") == "access" else None
            if vlan is not None:
                s = lab.site_vlan_subnet(pn["site"], vlan)
            else:
                s = None
                for i in lab.l3_interfaces(pn):
                    if i.slot == pslot and i.kind == "phys" and i.ipv4 is not None:
                        s = lab.subnet_of(i.ipv4.ip)
            out.append((n, lab.label(n, itf["slot"]), pn, lab.label(pn, pslot), vlan, s))
    return out


# --------------------------------------------------------------------------- device checks
def add_interfaces(lab, book, node):
    if is_wlc(node):
        l3 = [i for i in lab.l3_interfaces(node) if i.ipv4 is not None]
    else:
        l3 = [i for i in lab.l3_interfaces(node)
              if i.ipv4 is not None and i.kind in ("loopback", "phys", "svi", "po", "subif", "tunnel")]
    if not l3:
        return
    wants = [want(rf"(?m)^{esc(i.name)}\s+{esc(i.ipv4.ip)}\s+YES\s+\S+\s+up\s+up\s*$",
                  f"{i.name} {i.ipv4.ip} up/up") for i in l3]
    sample = "Interface              IP-Address      OK? Method Status                Protocol\n" + "\n".join(
        f"{i.name:<23}{str(i.ipv4.ip):<16}YES NVRAM  up                    up" for i in l3)
    book.add(node["name"], "if", "show ip interface brief",
             f"{len(l3)} layer-3 interfaces up/up with their planned IPv4 address", wants,
             best_effort=is_wlc(node), sample=sample)


def add_ospf(lab, book):
    for sid, members in ospf_segments(lab).items():
        s = lab.subnet[sid]
        roles = dr_roles(members) if s.ospf == "broadcast" else None
        for me in members:
            for nb in members:
                if nb is me:
                    continue
                nrid = lab.node[nb.node]["ospf"]["router_id"]
                if s.ospf == "point-to-point":
                    state, label = r"FULL/\s*-", "FULL/  -"
                elif roles:
                    if roles[nb.node] in ("DR", "BDR"):
                        state = label = f"FULL/{roles[nb.node]}"
                    elif roles[me.node] in ("DR", "BDR"):
                        state = label = "FULL/DROTHER"
                    else:
                        state = label = "2WAY/DROTHER"
                else:
                    state, label = r"FULL/(DR|BDR)", "FULL/DR or FULL/BDR"
                shown = "FULL/DR" if label.startswith("FULL/DR or") else label
                pri = int(nb.ospf.get("priority", 1)) if s.ospf == "broadcast" else 0
                if me.ipv4 is not None and nb.ipv4 is not None:
                    book.add(me.node, "ospf", "show ip ospf neighbor",
                             f"OSPFv2 neighbour {nb.node} ({nrid}) on {me.name} is {label}",
                             [want(rf"(?m)^{esc(nrid)}\s+\d+\s+{state}\s+\S+\s+{esc(nb.ipv4.ip)}\s",
                                   f"{nrid} {label} via {nb.ipv4.ip}")],
                             sample=f"{nrid:<15} {pri:>3}   {shown:<15} 00:00:35    {str(nb.ipv4.ip):<15} {me.name}")
                if me.ipv6 is not None and nb.ipv6 is not None:
                    book.add(me.node, "ospf", "show ipv6 ospf neighbor",
                             f"OSPFv3 neighbour {nb.node} ({nrid}) on {me.name} is {label}",
                             [want(rf"(?m)^{esc(nrid)}\s+\d+\s+{state}\s", f"{nrid} {label}")],
                             sample=f"{nrid:<15} {pri:>3}   {shown:<15} 00:00:35    {13:<15} {me.name}")
        if roles:
            by_node = {m.node: m for m in members}
            dr = next(n for n, r in roles.items() if r == "DR")
            bdr = next(n for n, r in roles.items() if r == "BDR")
            dr_rid, bdr_rid = (lab.node[x]["ospf"]["router_id"] for x in (dr, bdr))
            for node_name, role in roles.items():
                m = by_node[node_name]
                prio = int(m.ospf.get("priority", 1))
                book.add(node_name, "dr", f"show ip ospf interface {m.name}",
                         f"{m.name} ({sid}): {node_name} is {role}, DR {dr} ({dr_rid}), BDR {bdr} ({bdr_rid})",
                         [want(rf"State {role}, Priority {prio}", f"State {role}"),
                          want(rf"(?i)Designated Router \(ID\) {esc(dr_rid)},", f"DR {dr_rid}"),
                          want(rf"(?i)Backup Designated router \(ID\) {esc(bdr_rid)},", f"BDR {bdr_rid}")],
                         sample=(f"  Transmit Delay is 1 sec, State {role}, Priority {prio}\n"
                                 f"  Designated Router (ID) {dr_rid}, Interface address {by_node[dr].ipv4.ip}\n"
                                 f"  Backup Designated router (ID) {bdr_rid}, Interface address {by_node[bdr].ipv4.ip}"))


def add_fhrp(lab, book):
    groups = {}
    for i in lab.all_l3():
        if i.fhrp:
            s = lab.subnet_of(i.ipv4.ip)
            groups.setdefault((s.id, i.fhrp["protocol"]), []).append(i)
    for (sid, proto), members in sorted(groups.items()):
        top = max(members, key=lambda m: (int(m.fhrp["priority"]), int(m.ipv4.ip)))
        for m in members:
            f = m.fhrp
            active = m is top
            if proto == "hsrp":
                state = "Active" if active else "Standby"
                fams = [(f["group"], f["vip"])]
                if f.get("ipv6_group"):
                    fams.append((f["ipv6_group"], f["ipv6_vip"]))
                for grp, vip in fams:
                    book.add(m.node, "fhrp", "show standby",
                             f"HSRPv2 {m.name} group {grp} (VIP {vip}) is {state}",
                             [want(rf"(?m)^{esc(m.name)} - Group {grp} \(version 2\)\s*\n\s+State is {state}",
                                   f"{m.name} group {grp} {state}")],
                             sample=f"{m.name} - Group {grp} (version 2)\n  State is {state}\n    Virtual IP address is {vip}")
            else:
                state = "MASTER" if active else "BACKUP"
                fams = [("IPv4", f["vip"])]
                if f.get("ipv6_vip"):
                    fams.append(("IPv6", f["ipv6_vip"]))
                for af, vip in fams:
                    book.add(m.node, "fhrp", "show vrrp",
                             f"VRRPv3 {m.name} group {f['group']} {af} (VIP {vip}) is {state}",
                             [want(rf"(?m)^\s*{esc(m.name)} - Group {f['group']} - Address-Family {af}\s*\n\s+State is {state}",
                                   f"{m.name} group {f['group']} {af} {state}")],
                             sample=f"{m.name} - Group {f['group']} - Address-Family {af}\n  State is {state}\n  State duration 12 mins")


def add_l2(lab, book, node):
    name = node["name"]
    for pc in node.get("port_channels", []):
        flag = "SU" if pc["type"] == "l2" else "RU"
        members = [short(lab.label(node, s)) for s in pc["members"]]
        book.add(name, "lacp", "show etherchannel summary",
                 f"Port-channel{pc['id']} ({pc['type'].upper()}, LACP) is in use ({flag}) with members {', '.join(members)} bundled (P)",
                 [want(rf"Po{pc['id']}\({flag}\)\s+LACP", f"Po{pc['id']}({flag}) LACP")] +
                 [want(rf"\b{esc(m)}\(P\)", f"{m}(P)") for m in members],
                 sample=f"{pc['id']:<6} {'Po' + str(pc['id']) + '(' + flag + ')':<15} LACP        " + "    ".join(f"{m}(P)" for m in members))
    if node["platform"] != "iol-l2":
        return
    for itf in node.get("interfaces", []):
        if "channel_group" in itf and lab.port_channel(node, itf["channel_group"]).get("type") == "l2":
            continue
        cfg = lab.l2cfg(node, itf["slot"])
        if not cfg or cfg.get("mode") != "trunk":
            continue
        self_trunk(lab, book, node, short(lab.label(node, itf["slot"])), cfg)
    for pc in node.get("port_channels", []):
        if pc["type"] == "l2":
            cfg = lab.l2cfg(node, pc["members"][0])
            self_trunk(lab, book, node, f"Po{pc['id']}", cfg)
    stp = (node.get("stp") or {}).get("priority", {})
    for vlan in sorted(v for vl in stp.values() for v in vl):
        prio = {}
        for n in lab.nodes:
            if n["site"] == node["site"] and vlan in n.get("vlans", []) and n.get("stp"):
                p = 32768
                for pr, vl in n["stp"].get("priority", {}).items():
                    if vlan in vl:
                        p = int(pr)
                prio[n["name"]] = p
        ranked = sorted(prio.items(), key=lambda x: x[1])
        if ranked[0][0] == name and (len(ranked) == 1 or ranked[1][1] > ranked[0][1]):
            book.add(name, "stp", f"show spanning-tree vlan {vlan}",
                     f"VLAN {vlan}: {name} is the root bridge (priority {ranked[0][1]} + VLAN)",
                     [want(r"This bridge is the root", "This bridge is the root")],
                     sample=f"VLAN{vlan:04d}\n  Spanning tree enabled protocol rstp\n  Root ID    Priority    {ranked[0][1] + vlan}\n"
                            "             This bridge is the root")


def self_trunk(lab, book, node, port, cfg):
    native = cfg.get("native_vlan")
    allowed = sorted(cfg.get("allowed_vlans") or node.get("vlans", []))
    wants = [want(rf"(?m)^{esc(port)}\s+\S+\s+802\.1q\s+trunking\s+{native}\s*$", f"{port} trunking native {native}"),
             want(rf"(?m)^{esc(port)}\s+{esc(vlan_text(allowed))}\s*$", f"{port} allowed {vlan_text(allowed)}")]
    book.add(node["name"], "trunk", "show interfaces trunk",
             f"{port} is an 802.1Q trunk, native VLAN {native}, allowed VLANs {vlan_text(allowed)}", wants,
             sample=f"{port:<12}{'on':<17}{'802.1q':<15}{'trunking':<14}{native}\n{port:<12}{vlan_text(allowed)}")


def add_dhcp(lab, book):
    clients = dhcp_clients(lab)
    servers = []
    for n in lab.nodes:
        for p in (n.get("dhcp_server") or {}).get("pools", []):
            servers.append((n, p, ipaddress.ip_network(p["network"])))
    for n, p, net in servers:
        users = [c for c in clients if c[5] is not None and c[5].net4 == net]
        if not users or n["platform"] not in ("iol", "iol-l2"):
            continue
        firm = [c for c in users if c[0]["platform"] not in ("wireless-ap",) and c[0]["name"] != "ROGUE1"]
        via = sorted({c[2]["name"] for c in users})
        book.add(n["name"], "dhcp", f"show ip dhcp pool {p['name']}",
                 f"Pool {p['name']} ({net}) has leases (clients {', '.join(c[0]['name'] for c in users)} behind {', '.join(via)})",
                 [want(r"Leased addresses\s+:\s+[1-9]", "Leased addresses >= 1")], best_effort=not firm,
                 sample=f"Pool {p['name']} :\n Total addresses                : {net.num_addresses - 2}\n"
                        f" Leased addresses               : {len(users)}")
    for client, cif, sw, port, vlan, s in clients:
        sec = sw.get("l2_security") or {}
        if vlan is None or vlan not in sec.get("dhcp_snooping_vlans", []):
            continue
        be = client["platform"] == "wireless-ap" or client["name"] == "ROGUE1"
        book.add(sw["name"], "dhcp", "show ip dhcp snooping binding",
                 f"{client['name']} on {port} VLAN {vlan} holds a DHCP lease in {s.net4 if s else '?'} (snooping binding)",
                 [want(rf"(?m)\sdhcp-snooping\s+{vlan}\s+(?:Ethernet|Et){esc(port.replace('Ethernet', ''))}\s*$",
                       f"binding VLAN {vlan} {port}")], best_effort=be,
                 sample=f"52:54:00:00:00:{len(book.frag):02x}   {s.net4[100] if s else '0.0.0.0'}     86321       dhcp-snooping   {vlan:<5} {port}")


def add_nat(lab, book, probes):
    edges = [n for n in lab.nodes if (n.get("nat") or {}).get("static")]
    for n in edges:
        for st in n["nat"]["static"]:
            book.add(n["name"], "nat", "show ip nat translations",
                     f"Static NAT {st['inside']} <-> {st['outside']} ({st['purpose']})",
                     [want(rf"(?m)^---\s+{esc(st['outside'])}\s+{esc(st['inside'])}\s+---\s+---", f"--- {st['outside']} {st['inside']}")],
                     sample=f"--- {st['outside']:<18} {st['inside']:<18} ---                ---")
    primary = min((n for n in lab.nodes if (n.get("ospf") or {}).get("default_originate") and (n.get("nat") or {}).get("pat")),
                  key=lambda n: int(n["ospf"]["default_originate"]["metric"]), default=None)
    if primary is None:
        return
    outside = next(i for i in lab.l3_interfaces(primary) if i.slot == primary["nat"]["pat"]["outside_slot"] and i.ipv4)
    ans = probes["ansible_ip"]
    book.add(primary["name"], "nat", "show ip nat translations",
             f"PAT: ANSIBLE1 {ans} -> {outside.ipv4.ip} for the ICMP flow the playbook keeps open to {probes['pat_target']}",
             [want(rf"(?m)^icmp\s+{esc(outside.ipv4.ip)}:\d+\s+{esc(ans)}:\d+\s", f"icmp {outside.ipv4.ip}:n {ans}:n")],
             sample=f"icmp {outside.ipv4.ip}:7    {ans}:7     {probes['pat_target']}:7     {probes['pat_target']}:7")


def add_aaa(lab, book, node):
    aaa = node.get("profiles", {}).get("aaa")
    prof = lab.profiles["aaa"].get(aaa) or {}
    if aaa not in ("hq-tacacs", "branch-radius"):
        return
    user = next(u for u in lab.data["credentials"]["aaa_users"] if u["privilege"] == 1)
    srv = prof["server"]
    book.add(node["name"], "aaa", f"test aaa group {prof['group']} {user['username']} {user['password']} legacy",
             f"{prof['method'].upper()} login of {user['username']} through {prof['group']} ({srv['name']} {srv['ipv4']}) succeeds; "
             f"the playbook itself logs in as the privilege-15 AAA user",
             [want(r"(?i)successfully authenticated", "User successfully authenticated")],
             absent=[want(r"(?i)(rejected|not authenticated|failed|unknown|Invalid input)", "rejection or error")],
             sample="Sending password\nUser successfully authenticated")


def add_syslog(lab, book, node, relay):
    p = node.get("profiles", {}).get("syslog")
    prof = lab.profiles["syslog"].get(p) if p else None
    if not prof or not prof.get("host"):
        return None
    src = source_ip(lab, node, prof["source"])
    book.add(node["name"], "syslog", "show logging",
             f"Logs to SYSLOG1 {prof['host']} (facility {prof['facility']}, trap {prof['trap']}, source {prof['source']} {src})",
             [want(rf"Logging to {esc(prof['host'])}\s", f"Logging to {prof['host']}"),
              want(rf"(?i)Trap logging: level {prof['trap']}", f"trap level {prof['trap']}")],
             best_effort=is_wlc(node),
             sample=f"    Trap logging: level {prof['trap']}, 87 message lines logged\n"
                    f"        Logging to {prof['host']}  (udp port 514, audit disabled,\n              link up),")
    book.add(node["name"], "syslog", f"send log 5 {MARK} {RUN} {node['name']}",
             f"Sends the run marker as a severity-5 message (arrival is checked on ANSIBLE1)",
             [want(r"^(?![\s\S]*% ?Invalid input)", "command accepted")], best_effort=True, sample=" ")
    return compact({"id": f"{node['name']}-syslog-arrival", "area": AREAS["syslog"], "cmd": "syslog-relay",
            "text": f"A message from {node['name']} ({src}) reached SYSLOG1 during this run (relayed to ANSIBLE1 udp/{relay['port']})",
            "want": [want(rf"(?m)^\S+ {esc(src)} \S+ .*({MARK} {RUN} {esc(node['name'])}|LOGIN_SUCCESS)",
                          f"{src}: marker or LOGIN_SUCCESS")],
            "sample": (f"2026-12-15T09:00:00+00:00 {src} {prof['facility']}.notice %SYS-5-USERLOG_NOTICE: "
                       f"Message from tty2(user id: netadmin): {MARK} {RUN} {node['name']}"),
            "absent": [], "best_effort": is_wlc(node)})


def add_wlc(lab, book, node):
    if not is_wlc(node):
        return
    w = lab.data["wireless"]
    book.add(node["name"], "wlan", "show ap summary",
             f"At least one AP ({', '.join(sorted({a for wl in w['wlans'] for a in wl['aps']}))}) joined {node['name']}",
             [want(r"Number of APs:\s*[1-9]", "Number of APs >= 1")], best_effort=True, sample="Number of APs: 1")
    for wl in w["wlans"]:
        book.add(node["name"], "wlan", "show wlan summary",
                 f"WLAN {wl['id']} {wl['ssid']} (VLAN {wl['vlan']}) is UP",
                 [want(rf"(?m)^\s*{wl['id']}\s+\S+\s+{esc(wl['ssid'])}\s+UP", f"{wl['ssid']} UP")], best_effort=True,
                 sample=f"{wl['id']:<4} {wl['ssid']:<32} {wl['ssid']:<32} UP     [WPA2]")


REAL_NAME = "example.com"   # reserved (RFC 2606) and served on the real Internet; no lab zone holds it


def user_sources(lab):
    """[(router or core, gateway interface of a user network)]: pings from there follow the path of the hosts."""
    out = []
    for i in lab.all_l3():
        s = lab.subnet_of(i.ipv4.ip) if i.ipv4 is not None and i.kind != "oob" else None
        if s is not None and lab.is_ios(lab.node[i.node]) and (s.vlan == 10 or s.site == "SOHO") and i.nat != "outside" \
                and i.kind in ("svi", "subif", "phys"):
            out.append((i.node, i.name))
    return out


def add_internet(lab, book, devices):
    """Access to the real Internet through INET. Best effort (WARN): it depends on the CML server and its network.
    Runs last on every device, so a slow name lookup cannot disturb the other checks."""
    ok = [want(r"Success rate is (?:[1-9]\d?|100) percent", "at least one reply")]
    sample = (f'Translating "{REAL_NAME}"...domain server [OK]\nSending 5, 100-byte ICMP Echos to {REAL_NAME}, timeout is 2 seconds:\n'
              "!!!!!\nSuccess rate is 100 percent (5/5), round-trip min/avg/max = 8/10/14 ms")
    gw = lab.node[lab.data["oob"]["internet_gateway"]]
    up = lab.label(gw, gw["nat"]["pat"]["outside_slot"])
    book.add(gw["name"], "inet", "show ip interface brief", f"{gw['name']} {up} has a lease of the CML NAT network",
             [want(rf"(?m)^{esc(up)}\s+(?!unassigned)\S+\s+YES\s+DHCP\s+up\s+up\s*$", f"{up} DHCP up/up")], best_effort=True,
             sample=f"{up:<23}{'<leased>':<16}YES DHCP   up                    up")
    book.add(gw["name"], "inet", "show ip route 0.0.0.0", f"{gw['name']} default route comes from that lease (AD 254)",
             [want(r'Known via "static", distance 254', "distance 254")], best_effort=True,
             sample='Routing entry for 0.0.0.0/0, supernet\n  Known via "static", distance 254, metric 0, candidate default path')
    users = user_sources(lab)
    for n in devices:
        book.add(n["name"], "inet", f"ping {REAL_NAME}", f"{n['name']} resolves and reaches {REAL_NAME} on the real Internet", ok,
                 best_effort=True, sample=sample)
        for ifname in [i for d, i in users if d == n["name"]]:
            book.add(n["name"], "inet", f"ping {REAL_NAME} source {ifname}",
                     f"The user network behind {n['name']} {ifname} reaches {REAL_NAME} (PAT at its own edge)", ok,
                     best_effort=True, sample=sample)


# --------------------------------------------------------------------------- probes on ANSIBLE1
def probe(pid, area, text, argv, wants, absent=(), best_effort=False, sample=""):
    """A probe run on ANSIBLE1; `sample` is SAMPLE output in the tool's documented format (self-test, docs)."""
    return compact({"id": pid, "area": AREAS[area], "text": text, "argv": [str(a) for a in argv],
                    "want": list(wants), "absent": list(absent), "best_effort": bool(best_effort), "sample": sample})


PING_SAMPLE = "3 packets transmitted, 3 received, 0% packet loss, time 2003ms"


def ok_ping():
    return want(r"(?<![\d.])0% packet loss", "0% packet loss")


def ssh_argv(user, ip, remote):
    return ["sshpass", "-p", user["password"], "ssh", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
            "-o", "ConnectTimeout=8", "-o", "LogLevel=ERROR", f"{user['username']}@{ip}", remote]


def first_v4(node):
    for i in node.get("interfaces", []):
        if isinstance(i.get("ipv4"), str) and "/" in i["ipv4"] and not i.get("oob"):
            return ip_of(i["ipv4"])
    for b in node.get("bonds", []):
        for v in b.get("vlans", []):
            if isinstance(v.get("ipv4"), str) and "/" in v["ipv4"]:
                return ip_of(v["ipv4"])
    return None


UNIT = {"bind-primary": "named", "bind-secondary": "named", "sftp": "ssh", "hypervisor": "lab-vms", "lldpd": "lldpd"}


def build_probes(lab, ctrl):
    """Probes run on ANSIBLE1 (ctrl) with ansible.builtin.command."""
    import services
    out = []
    svc = lab.data["services"]
    user = lab.data["credentials"]["linux_user"]
    status = svc["ubuntu"]["status"]
    dns = lab.data["dns"]
    # Ubuntu servers: bootstrap status and systemd units
    for n in lab.nodes:
        if n["platform"] != "ubuntu" or not n.get("services"):
            continue
        units = [UNIT[s] for s in n["services"] if s in UNIT]
        remote = f"cat {status}; systemctl is-active {' '.join(units)}" if units else f"cat {status}"
        argv = ["bash", "-c", remote] if n is ctrl else ssh_argv(user, first_v4(n), remote)
        wants = [want(r"(?m)^PASS packages$", "PASS packages")]
        wants += [want(r"(?m)^active$", f"{u} active") for u in units]
        out.append(probe(f"{n['name']}-bootstrap", "svc",
                         f"{n['name']}: {status} has no FAIL line; units {', '.join(units) or '-'} active",
                         argv, wants, absent=[want(r"(?m)^FAIL", "FAIL line"),
                                              want(r"(?m)^(inactive|failed|activating|unknown)$", "inactive unit")],
                         sample="PASS packages\nPASS lldpd: running\n" + "active\n" * len(units)))
    # DNS: every internal record on both servers, SOA serial (zone transfer), forwarding, public view
    zones = services.zone_data(lab)
    fwd = zones[0]
    p_ip, s_ip = first_v4(lab.node[dns["internal"]["primary"]]), first_v4(lab.node[dns["internal"]["secondary"]])
    serial = lab.meta["dns_serial"]
    for server, ip in ((dns["internal"]["primary"], p_ip), (dns["internal"]["secondary"], s_ip)):
        out.append(probe(f"{server}-soa", "dns", f"{server} is authoritative for {fwd['name']} with serial {serial}"
                         + (" (zone transfer from the primary worked)" if ip == s_ip else ""),
                         ["dig", "+norec", "+time=3", "+tries=2", f"@{ip}", fwd["name"], "SOA"],
                         [want(r"flags:[^;]*\baa\b", "aa flag"), want(rf"\s{serial}\s", f"serial {serial}")],
                         sample=(";; flags: qr aa; QUERY: 1, ANSWER: 1, AUTHORITY: 2, ADDITIONAL: 3\n"
                                 f"{fwd['name']}.\t3600\tIN\tSOA\tns1.{fwd['name']}. hostmaster.{fwd['name']}. {serial} 3600 600 604800 300")))
        records = fwd["records"]
        if ip == s_ip:  # the serial proves the transfer; spot-check NS, MX and the first A record on the secondary
            records = [r for r in records if r[0] == "@"] + [next(r for r in records if r[1] == "A")]
        for owner, rtype, data in records:
            name = fwd["name"] if owner == "@" else f"{owner}.{fwd['name']}"
            value = data.rstrip(".") if rtype in ("NS", "CNAME", "MX") else data
            pid = f"{server}-{rtype}-{name}"
            if any(p["id"] == pid for p in out):
                pid = f"{pid}-{data.split('.')[0].split()[-1]}"
            out.append(probe(pid, "dns", f"{server}: {name} {rtype} {data}",
                             ["dig", "+short", "+time=3", "+tries=2", f"@{ip}", name, rtype],
                             [want(rf"(?m)^{esc(value)}\.?$", data)], sample=data))
        for rz in zones[1:]:
            ptrs = [r for r in rz["records"] if r[1] == "PTR"]
            if not ptrs:
                continue
            owner, _, target = ptrs[0]
            addr = services._ptr_ip(owner)
            out.append(probe(f"{server}-PTR-{addr}", "dns", f"{server}: reverse {addr} -> {target} (zone {rz['name']})",
                             ["dig", "+short", "+time=3", "+tries=2", f"@{ip}", "-x", addr],
                             [want(rf"(?m)^{esc(target)}$", target)], sample=target))
    pub = lab.node[dns["public"]["server"]]
    pub_ip = first_v4(pub)
    for r in dns["public"]["records"]:
        out.append(probe(f"{pub['name']}-A-{r['name']}", "dns", f"{pub['name']} (public view): {r['name']} A {r['a']}",
                         ["dig", "+short", "+time=3", "+tries=2", f"@{pub_ip}", r["name"], "A"],
                         [want(rf"(?m)^{esc(r['a'])}$", r["a"])], sample=r["a"]))
    ext = dns["public"]["records"][1]
    out.append(probe(f"{dns['internal']['primary']}-forward-{ext['name']}", "dns",
                     f"{dns['internal']['primary']} forwards {ext['name']} to {pub['name']} (lab Internet)",
                     ["dig", "+short", "+time=3", "+tries=2", f"@{p_ip}", ext["name"], "A"],
                     [want(rf"(?m)^{esc(ext['a'])}$", ext["a"])], sample=ext["a"]))
    for server, ip, path in ((pub["name"], pub_ip, f"through {dns['public']['upstream']}"),
                             (dns["internal"]["primary"], p_ip, f"through {pub['name']}")):
        out.append(probe(f"{server}-real-{REAL_NAME}", "inet", f"{server} resolves the real name {REAL_NAME} {path}",
                         ["dig", "+time=5", "+tries=2", f"@{ip}", REAL_NAME, "A"],
                         [want(r"status: NOERROR", "NOERROR"), want(r"ANSWER: [1-9]", "an address")], best_effort=True,
                         sample=";; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 4242\n;; flags: qr rd ra; QUERY: 1, ANSWER: 2"))
    # Web sites (/health), by address and by name
    for n in lab.nodes:
        if not n.get("web"):
            continue
        ip = first_v4(n)
        path = svc["web"]["health_path"]
        out.append(probe(f"{n['name']}-health", "svc", f"{n['name']}: http://{ip}{path} answers OK {n['name']}",
                         ["curl", "-s", "-m", "6", f"http://{ip}{path}"], [want(rf"^OK {esc(n['name'])}\b", f"OK {n['name']}")],
                         sample=f"OK {n['name']} {n['web']['server_name']}"))
    web1 = next(n for n in lab.nodes if (n.get("web") or {}).get("server_name", "").startswith("intranet"))
    out.append(probe("WEB1-by-name", "svc", f"http://{web1['web']['server_name']}{svc['web']['health_path']} works through the lab DNS",
                     ["curl", "-s", "-m", "6", f"http://{web1['web']['server_name']}{svc['web']['health_path']}"],
                     [want(rf"^OK {esc(web1['name'])}\b", f"OK {web1['name']}")],
                     sample=f"OK {web1['name']} {web1['web']['server_name']}"))
    # TCP services
    tcp = []
    for n in lab.nodes:
        names = n.get("services", [])
        ip = first_v4(n)
        if "tacacs" in names:
            tcp.append((n, ip, lab.profiles["aaa"]["hq-tacacs"]["server"]["port"], None))
        if "syslog" in names:
            tcp.append((n, ip, svc["syslog"]["port"], None))
        if "smtp" in names:
            tcp.append((n, ip, svc["smtp"]["port"], svc["smtp"]["banner"].split(" ESMTP")[0]))
        if "sftp" in names:
            tcp.append((n, ip, 22, "SSH-2.0-"))
    for n, ip, port, banner in tcp:
        if banner:
            script = f"exec 3<>/dev/tcp/{ip}/{port} && timeout 5 head -n 1 <&3"
            wants = [want(rf"^{esc(banner)}", banner)]
        else:
            script = f"exec 3<>/dev/tcp/{ip}/{port} && echo OPEN"
            wants = [want(r"^OPEN$", "TCP connect")]
        out.append(probe(f"{n['name']}-tcp{port}", "svc", f"{n['name']}: TCP {ip}:{port} accepts connections"
                         + (f" and greets with '{banner}'" if banner else ""),
                         ["timeout", "8", "bash", "-c", script], wants,
                         sample=(banner + " LAB" if banner else "OPEN")))
    # Reachability of every statically addressed node that is not a Cisco device
    for n in lab.nodes:
        if lab.is_cisco(n) or n is ctrl:
            continue
        ips = []
        ip = first_v4(n)
        if ip:
            ips.append((n["name"], ip))
        for vm in n.get("vms", []):
            ips.append((f"{n['name']} {vm['name']}", ip_of(vm["ipv4"])))
        for label, addr in ips:
            out.append(probe(f"{label.replace(' ', '-')}-ping", "reach", f"{label} ({addr}) answers ping from {ctrl['name']}",
                             ["ping", "-c", "3", "-W", "2", addr], [ok_ping()], sample=PING_SAMPLE))
    inet = next(n for n in lab.nodes if n["role"] == "internet-core")
    target = ip_of(inet["loopback0"]["ipv4"])
    out.append(probe("internet-ping", "reach", f"The lab Internet ({inet['name']} Loopback0 {target}) answers through the HQ edge PAT",
                     ["ping", "-c", "3", "-W", "2", target], [ok_ping()], sample=PING_SAMPLE))
    return out


HEADERS = {
    "show ip ospf neighbor": "Neighbor ID     Pri   State           Dead Time   Address         Interface",
    "show ipv6 ospf neighbor": "Neighbor ID     Pri   State           Dead Time   Interface ID    Interface",
    "show ip nat translations": "Pro Inside global      Inside local       Outside local      Outside global",
    "show ip dhcp snooping binding": ("MacAddress          IpAddress        Lease(sec)  Type           VLAN  Interface\n"
                                      "------------------  ---------------  ----------  -------------  ----  --------------------"),
    "show etherchannel summary": ("Group  Port-channel  Protocol    Ports\n"
                                  "------+-------------+-----------+-----------------------------------------------"),
}


def sample_text(cmd, parts):
    """SAMPLE output of one command from the per-check fragments, with the documented column headers."""
    if cmd == "show interfaces trunk":
        status = [p.split("\n")[0] for p in parts]
        allowed = [p.split("\n")[1] for p in parts]
        return ("Port        Mode             Encapsulation  Status        Native vlan\n" + "\n".join(status) +
                "\n\nPort        Vlans allowed on trunk\n" + "\n".join(allowed))
    head = HEADERS.get(cmd)
    return (head + "\n" if head else "") + "\n".join(parts)


# --------------------------------------------------------------------------- top level
def expectations(lab):
    """The data of ansible/playbooks/vars/golden_expected.yml."""
    return build(lab)[0]


def build(lab):
    """(expectations, samples): samples = {"devices": {(device, command): SAMPLE text},
    "probes": {probe id: SAMPLE text}, "syslog": SAMPLE relay capture} (self-test G42, boot guide)."""
    ctrl = next(n for n in lab.nodes if "ansible-control" in n.get("services", []))
    relay = lab.data["services"]["syslog"]["verify_relay"]
    pub_web = next(n for n in lab.nodes if n.get("web") and n["site"] == "INTERNET")
    ctx = {"ansible_ip": first_v4(ctrl), "pat_target": first_v4(pub_web)}
    book = Book()
    arrivals = []
    devices = cisco_devices(lab)
    for n in devices:
        add_interfaces(lab, book, n)
    add_ospf(lab, book)
    add_fhrp(lab, book)
    for n in devices:
        add_l2(lab, book, n)
    add_dhcp(lab, book)
    add_nat(lab, book, ctx)
    for n in devices:
        add_aaa(lab, book, n)
        a = add_syslog(lab, book, n, relay)
        if a:
            arrivals.append(a)
        add_wlc(lab, book, n)
    add_internet(lab, book, devices)
    order = [n["name"] for n in devices]
    dev = {k: book.devices[k] for k in order if k in book.devices}
    for d in dev.values():
        d["checks"].sort(key=lambda c: (list(AREAS.values()).index(c["area"]), c["id"]))
    probes = build_probes(lab, ctrl)
    samples = {"devices": {k: sample_text(k[1], v) for k, v in book.samples.items()},
               "fragments": {k: list(v) for k, v in book.samples.items()}, "by_check": dict(book.frag),
               "probes": {p["id"]: p.pop("sample", "") for p in probes},
               "syslog": "\n".join(a.pop("sample") for a in arrivals)}
    for p in probes:
        p.pop("sample", None)
    return {
        "golden_marker": MARK,
        "golden_syslog_relay": {"listen": ctx["ansible_ip"], "port": int(relay["port"]),
                                "seconds": int(relay["listen_seconds"]), "file": "/tmp/verify-golden-syslog.txt"},
        "golden_pat_flow": {"target": ctx["pat_target"], "seconds": int(relay["listen_seconds"])},
        "golden_probes": probes,
        "golden_syslog_checks": arrivals,
        "golden_devices": dev,
    }, samples


def summary(exp):
    """{area: (device checks, probes)} for the docs and the validation report."""
    out = {a: [0, 0] for a in AREAS.values()}
    for d in exp["golden_devices"].values():
        for c in d["checks"]:
            out[c["area"]][0] += 1
    for c in exp["golden_probes"] + exp["golden_syslog_checks"]:
        out[c["area"]][1] += 1
    return out


BOOT_DOC = "docs/IMPORT-AND-BOOT.md"


def boot_doc(lab, env):
    return env.get_template("docs/IMPORT-AND-BOOT.md.j2").render(c=doc_context(lab))


def vars_text(lab):
    exp = expectations(lab)
    head = (f"---\n# GENERATED by generator/build.py from inventory/lab.yml v{lab.meta['inventory_version']} - do not edit.\n"
            "# Expected golden state for ansible/playbooks/verify_golden.yml (S2-3), built by generator/golden.py.\n"
            "# Every check: the show command (devices) or argv (probes on ANSIBLE1), the regexes that must match\n"
            "# (want) and must not match (absent). best_effort checks (wireless beta, rogue host, AP) never fail the run.\n"
            "# The regexes follow documented IOS XE output formats; none is captured from a device yet (Expected, F100).\n"
            f"# {lab.data['credentials']['notice']}\n")
    body = yaml.safe_dump(exp, sort_keys=False, width=1000, allow_unicode=False, default_flow_style=False)
    return head + body


# --------------------------------------------------------------------------- boot guide (docs/IMPORT-AND-BOOT.md)
MANUAL = [
    # (title, leaf IDs, [(device, command)]) - the ten first checks of the brief, by hand
    ("OSPF neighbours", "3.3.a 3.3.b 3.3.d", [("CORE1", "show ip ospf neighbor"), ("CORE1", "show ipv6 ospf neighbor"),
                                ("BR1-R1", "show ip ospf neighbor")]),
    ("OSPF DR/BDR on the VLAN 900 transit", "3.3.c", [("CORE1", "show ip ospf interface Vlan900"),
                                                    ("EDGE1", "show ip ospf interface Ethernet0/1")]),
    ("HSRP and VRRP states", "3.4", [("CORE1", "show standby"), ("CORE1", "show vrrp"), ("BR1-R1", "show vrrp")]),
    ("Port-channels (LACP)", "2.1.c", [("CORE1", "show etherchannel summary"), ("DCSW1", "show etherchannel summary")]),
    ("Trunks and native VLAN", "2.1.b", [("CORE1", "show interfaces trunk"), ("ACC1", "show interfaces trunk")]),
    ("DHCP leases through the relays", "1.7 4.7.a", [("EDGE1", "show ip dhcp pool HQ-USERS"), ("ACC1", "show ip dhcp snooping binding"),
                                                   ("ACC2", "show ip dhcp snooping binding")]),
    ("NAT translations", "4.3", [("EDGE1", "show ip nat translations")]),
    ("TACACS+ and RADIUS logins", "4.1", [("CORE1", "test aaa group TACGRP"), ("BR1-R1", "test aaa group RADGRP")]),
    ("Syslog", "5.6", [("CORE1", "show logging"), ("CORE1", "send log 5")]),
]
DNS_MANUAL = ["DNS1-A-www.corp.example", "DNS2-soa", "DNS1-PTR-10.0.0.1", "PUB-DNS-A-www.corp.example",
              "DNS1-forward-web.example.net"]


def doc_context(lab):
    exp, samples = build(lab)
    creds = lab.data["credentials"]
    devs = exp["golden_devices"]

    def step(dev, prefix):
        d = devs[dev]
        cmd = next(c for c in d["commands"] if c.startswith(prefix))
        looks = [c["text"] for c in d["checks"] if c["cmd"] == cmd]
        shown = cmd.replace(RUN, "manual")
        text = samples["devices"].get((dev, cmd), "").replace(RUN, "manual").strip("\n")
        return {"where": dev, "prompt": f"{dev}#", "cmd": shown, "look": looks,
                "sample": text if text.strip() else "(no output at the prompt; the message goes to the log)"}

    manual = [{"title": t, "leaves": lv, "steps": [step(d, c) for d, c in steps]} for t, lv, steps in MANUAL]
    probes = {p["id"]: p for p in exp["golden_probes"]}
    dns_steps = []
    for pid in DNS_MANUAL:
        p = probes[pid]
        dns_steps.append({"where": "ANSIBLE1", "prompt": "labadmin@ansible1:~$", "cmd": " ".join(p["argv"]), "look": [p["text"]],
                          "sample": samples["probes"][pid]})
    manual.insert(6, {"title": "DNS lookups", "leaves": "4.4", "steps": dns_steps})
    ctrl = next(n for n in lab.nodes if "ansible-control" in n.get("services", []))
    edge = next(s for s in manual if s["title"] == "NAT translations")
    edge["steps"].insert(0, {"where": "ANSIBLE1", "prompt": "labadmin@ansible1:~$", "cmd": f"ping -c 3 {exp['golden_pat_flow']['target']}",
                             "look": ["0% packet loss: creates the PAT entry shown next"], "sample": PING_SAMPLE})
    aaa = next(s for s in manual if s["title"].startswith("TACACS+"))
    aaa["steps"].insert(0, {"where": "ANSIBLE1", "prompt": "labadmin@ansible1:~$", "cmd": f"ssh netadmin@{mgmt_ip(lab.node['CORE1'])}",
                            "look": ["the password of netadmin (TACACS1) logs you in at privilege 15 (prompt CORE1#)"],
                            "sample": "(netadmin@10.0.0.3) Password:\nCORE1#"})
    relay = exp["golden_syslog_relay"]
    waves = []
    for w, t in lab.wave_totals().items():
        nodes = [n["name"] for n in sorted(lab.nodes, key=lambda n: n["boot"]["order"]) if n["boot"]["wave"] == w]
        waves.append({"wave": w, "priority": 70 - 10 * w, "nodes": nodes, "count": t["nodes"], "vcpus": t["vcpus"],
                      "ram": t["ram_mib"]})
    ubuntu = [n["name"] for n in lab.nodes if n["platform"] == "ubuntu" and n.get("services")]
    wlc = next(n for n in lab.nodes if n["platform"] == "cat9800cl")
    wan = next(n for n in lab.nodes if n["platform"] == "wan-emulator")
    gw = lab.node[lab.data["oob"]["internet_gateway"]]
    platforms = {}
    for n in lab.nodes:
        p = lab.plat(n)
        e = platforms.setdefault(n["platform"], {"node_definition": p["node_definition"], "nodes": 0, "image": p.get("image_family", "")})
        e["nodes"] += 1
    return {
        "v": lab.meta["inventory_version"], "totals": lab.totals(), "limits": lab.limits, "waves": waves,
        "platforms": platforms, "links": len(lab.links), "creds": creds, "ubuntu": ubuntu,
        "status": lab.data["services"]["ubuntu"]["status"], "bootstrap": lab.data["services"]["ubuntu"]["bootstrap"],
        "wlc": wlc["name"], "wlc_ip": mgmt_ip(wlc), "wireless": lab.data["wireless"], "wan": wan,
        "ctrl": ctrl["name"], "ctrl_ip": first_v4(ctrl), "workdir": lab.data["services"]["ansible_control"]["workdir"],
        "python": lab.data["services"]["ansible_control"]["python"],
        "manual": manual, "summary": summary(exp), "area_leaves": {AREAS[k]: v for k, v in AREA_LEAVES.items()}, "relay": relay, "marker": MARK,
        "n_checks": sum(len(d["checks"]) for d in devs.values()) + len(exp["golden_probes"]) + len(exp["golden_syslog_checks"]),
        "n_devices": len(devs), "syslog_ip": first_v4(next(n for n in lab.nodes if "syslog" in n.get("services", []))),
        "log_dir": lab.data["services"]["syslog"]["log_dir"], "core1_src": mgmt_ip(lab.node["CORE1"]),
        "inet_uplink": lab.label(gw, gw["nat"]["pat"]["outside_slot"]),
        "pub_dns": first_v4(lab.node[lab.data["dns"]["public"]["server"]]),
    }

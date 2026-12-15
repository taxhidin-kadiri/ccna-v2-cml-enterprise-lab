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
    "wlan": "Wireless (beta)",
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

    def add(self, dev, area, cmd, text, wants, absent=(), best_effort=False):
        d = self.devices.setdefault(dev, {"commands": [], "checks": []})
        if cmd not in d["commands"]:
            d["commands"].append(cmd)
        key = (dev, area)
        self.count[key] = self.count.get(key, 0) + 1
        d["checks"].append(compact({
            "id": f"{dev}-{area}-{self.count[key]:02d}",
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
    book.add(node["name"], "if", "show ip interface brief",
             f"{len(l3)} layer-3 interfaces up/up with their planned IPv4 address", wants,
             best_effort=is_wlc(node))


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
                    state, label = r"FULL/\s*-", "FULL/-"
                elif roles:
                    if roles[nb.node] in ("DR", "BDR"):
                        state = label = f"FULL/{roles[nb.node]}"
                    elif roles[me.node] in ("DR", "BDR"):
                        state = label = "FULL/DROTHER"
                    else:
                        state = label = "2WAY/DROTHER"
                else:
                    state, label = r"FULL/(DR|BDR)", "FULL/DR or FULL/BDR"
                if me.ipv4 is not None and nb.ipv4 is not None:
                    book.add(me.node, "ospf", "show ip ospf neighbor",
                             f"OSPFv2 neighbour {nb.node} ({nrid}) on {me.name} is {label}",
                             [want(rf"(?m)^{esc(nrid)}\s+\d+\s+{state}\s+\S+\s+{esc(nb.ipv4.ip)}\s",
                                   f"{nrid} {label} via {nb.ipv4.ip}")])
                if me.ipv6 is not None and nb.ipv6 is not None:
                    book.add(me.node, "ospf", "show ipv6 ospf neighbor",
                             f"OSPFv3 neighbour {nb.node} ({nrid}) on {me.name} is {label}",
                             [want(rf"(?m)^{esc(nrid)}\s+\d+\s+{state}\s", f"{nrid} {label}")])
        if roles:
            by_node = {m.node: m for m in members}
            dr = next(n for n, r in roles.items() if r == "DR")
            bdr = next(n for n, r in roles.items() if r == "BDR")
            dr_rid, bdr_rid = (lab.node[x]["ospf"]["router_id"] for x in (dr, bdr))
            for node_name, role in roles.items():
                m = by_node[node_name]
                book.add(node_name, "dr", f"show ip ospf interface {m.name}",
                         f"{m.name} ({sid}): {node_name} is {role}, DR {dr} ({dr_rid}), BDR {bdr} ({bdr_rid})",
                         [want(rf"State {role}, Priority {int(m.ospf.get('priority', 1))}", f"State {role}"),
                          want(rf"(?i)Designated Router \(ID\) {esc(dr_rid)},", f"DR {dr_rid}"),
                          want(rf"(?i)Backup Designated router \(ID\) {esc(bdr_rid)},", f"BDR {bdr_rid}")])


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
                                   f"{m.name} group {grp} {state}")])
            else:
                state = "MASTER" if active else "BACKUP"
                fams = [("IPv4", f["vip"])]
                if f.get("ipv6_vip"):
                    fams.append(("IPv6", f["ipv6_vip"]))
                for af, vip in fams:
                    book.add(m.node, "fhrp", "show vrrp",
                             f"VRRPv3 {m.name} group {f['group']} {af} (VIP {vip}) is {state}",
                             [want(rf"(?m)^\s*{esc(m.name)} - Group {f['group']} - Address-Family {af}\s*\n\s+State is {state}",
                                   f"{m.name} group {f['group']} {af} {state}")])


def add_l2(lab, book, node):
    name = node["name"]
    for pc in node.get("port_channels", []):
        flag = "SU" if pc["type"] == "l2" else "RU"
        members = [short(lab.label(node, s)) for s in pc["members"]]
        book.add(name, "lacp", "show etherchannel summary",
                 f"Port-channel{pc['id']} ({pc['type'].upper()}, LACP) is in use ({flag}) with members {', '.join(members)} bundled (P)",
                 [want(rf"Po{pc['id']}\({flag}\)\s+LACP", f"Po{pc['id']}({flag}) LACP")] +
                 [want(rf"\b{esc(m)}\(P\)", f"{m}(P)") for m in members])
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
                     [want(r"This bridge is the root", "This bridge is the root")])


def self_trunk(lab, book, node, port, cfg):
    native = cfg.get("native_vlan")
    allowed = sorted(cfg.get("allowed_vlans") or node.get("vlans", []))
    wants = [want(rf"(?m)^{esc(port)}\s+\S+\s+802\.1q\s+trunking\s+{native}\s*$", f"{port} trunking native {native}"),
             want(rf"(?m)^{esc(port)}\s+{esc(vlan_text(allowed))}\s*$", f"{port} allowed {vlan_text(allowed)}")]
    book.add(node["name"], "trunk", "show interfaces trunk",
             f"{port} is an 802.1Q trunk, native VLAN {native}, allowed VLANs {vlan_text(allowed)}", wants)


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
                 f"Pool {p['name']} ({net}) has leases (clients: {', '.join(c[0]['name'] for c in users)}; via {', '.join(via)})",
                 [want(r"Leased addresses\s+:\s+[1-9]", "Leased addresses >= 1")], best_effort=not firm)
    for client, cif, sw, port, vlan, s in clients:
        sec = sw.get("l2_security") or {}
        if vlan is None or vlan not in sec.get("dhcp_snooping_vlans", []):
            continue
        be = client["platform"] == "wireless-ap" or client["name"] == "ROGUE1"
        book.add(sw["name"], "dhcp", "show ip dhcp snooping binding",
                 f"{client['name']} on {port} VLAN {vlan} holds a DHCP lease in {s.net4 if s else '?'} (snooping binding)",
                 [want(rf"(?m)\sdhcp-snooping\s+{vlan}\s+(?:Ethernet|Et){esc(port.replace('Ethernet', ''))}\s*$",
                       f"binding VLAN {vlan} {port}")], best_effort=be)


def add_nat(lab, book, probes):
    edges = [n for n in lab.nodes if (n.get("nat") or {}).get("static")]
    for n in edges:
        for st in n["nat"]["static"]:
            book.add(n["name"], "nat", "show ip nat translations",
                     f"Static NAT {st['inside']} <-> {st['outside']} ({st['purpose']})",
                     [want(rf"(?m)^---\s+{esc(st['outside'])}\s+{esc(st['inside'])}\s+---\s+---", f"--- {st['outside']} {st['inside']}")])
    primary = min((n for n in lab.nodes if (n.get("ospf") or {}).get("default_originate") and (n.get("nat") or {}).get("pat")),
                  key=lambda n: int(n["ospf"]["default_originate"]["metric"]), default=None)
    if primary is None:
        return
    outside = next(i for i in lab.l3_interfaces(primary) if i.slot == primary["nat"]["pat"]["outside_slot"] and i.ipv4)
    ans = probes["ansible_ip"]
    book.add(primary["name"], "nat", "show ip nat translations",
             f"PAT: ANSIBLE1 {ans} -> {outside.ipv4.ip} for the ICMP flow the playbook keeps open to {probes['pat_target']}",
             [want(rf"(?m)^icmp\s+{esc(outside.ipv4.ip)}:\d+\s+{esc(ans)}:\d+\s", f"icmp {outside.ipv4.ip}:n {ans}:n")])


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
             absent=[want(r"(?i)(rejected|not authenticated|failed|unknown|Invalid input)", "rejection or error")])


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
             best_effort=is_wlc(node))
    book.add(node["name"], "syslog", f"send log 5 {MARK} {RUN} {node['name']}",
             f"Sends the run marker as a severity-5 message (arrival is checked on ANSIBLE1)",
             [want(r"^(?![\s\S]*% ?Invalid input)", "command accepted")], best_effort=True)
    return compact({"id": f"{node['name']}-syslog-arrival", "area": AREAS["syslog"],
            "text": f"A message from {node['name']} ({src}) reached SYSLOG1 during this run (relayed to ANSIBLE1 udp/{relay['port']})",
            "want": [want(rf"(?m)^\S+ {esc(src)} \S+ .*({MARK} {RUN} {esc(node['name'])}|LOGIN_SUCCESS)",
                          f"{src}: marker or LOGIN_SUCCESS")],
            "absent": [], "best_effort": is_wlc(node)})


def add_wlc(lab, book, node):
    if not is_wlc(node):
        return
    w = lab.data["wireless"]
    book.add(node["name"], "wlan", "show ap summary",
             f"At least one AP ({', '.join(sorted({a for wl in w['wlans'] for a in wl['aps']}))}) joined {node['name']}",
             [want(r"Number of APs:\s*[1-9]", "Number of APs >= 1")], best_effort=True)
    for wl in w["wlans"]:
        book.add(node["name"], "wlan", "show wlan summary",
                 f"WLAN {wl['id']} {wl['ssid']} (VLAN {wl['vlan']}) is UP",
                 [want(rf"(?m)^\s*{wl['id']}\s+\S+\s+{esc(wl['ssid'])}\s+UP", f"{wl['ssid']} UP")], best_effort=True)


# --------------------------------------------------------------------------- probes on ANSIBLE1
def probe(pid, area, text, argv, wants, absent=(), best_effort=False):
    return compact({"id": pid, "area": AREAS[area], "text": text, "argv": [str(a) for a in argv],
                    "want": list(wants), "absent": list(absent), "best_effort": bool(best_effort)})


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
                                              want(r"(?m)^(inactive|failed|activating|unknown)$", "inactive unit")]))
    # DNS: every internal record on both servers, SOA serial (zone transfer), forwarding, public view
    zones = services.zone_data(lab)
    fwd = zones[0]
    p_ip, s_ip = first_v4(lab.node[dns["internal"]["primary"]]), first_v4(lab.node[dns["internal"]["secondary"]])
    serial = lab.meta["dns_serial"]
    for server, ip in ((dns["internal"]["primary"], p_ip), (dns["internal"]["secondary"], s_ip)):
        out.append(probe(f"{server}-soa", "dns", f"{server} is authoritative for {fwd['name']} with serial {serial}"
                         + (" (zone transfer from the primary worked)" if ip == s_ip else ""),
                         ["dig", "+norec", "+time=3", "+tries=2", f"@{ip}", fwd["name"], "SOA"],
                         [want(r"flags:[^;]*\baa\b", "aa flag"), want(rf"\s{serial}\s", f"serial {serial}")]))
        records = fwd["records"]
        if ip == s_ip:  # the serial proves the transfer; spot-check NS, MX and the first A record on the secondary
            records = [r for r in records if r[0] == "@"] + [next(r for r in records if r[1] == "A")]
        for owner, rtype, data in records:
            name = fwd["name"] if owner == "@" else f"{owner}.{fwd['name']}"
            value = data.rstrip(".") if rtype in ("NS", "CNAME", "MX") else data
            out.append(probe(f"{server}-{rtype}-{name}", "dns", f"{server}: {name} {rtype} {data}",
                             ["dig", "+short", "+time=3", "+tries=2", f"@{ip}", name, rtype],
                             [want(rf"(?m)^{esc(value)}\.?$", data)]))
        for rz in zones[1:]:
            ptrs = [r for r in rz["records"] if r[1] == "PTR"]
            if not ptrs:
                continue
            owner, _, target = ptrs[0]
            addr = services._ptr_ip(owner)
            out.append(probe(f"{server}-PTR-{addr}", "dns", f"{server}: reverse {addr} -> {target} (zone {rz['name']})",
                             ["dig", "+short", "+time=3", "+tries=2", f"@{ip}", "-x", addr],
                             [want(rf"(?m)^{esc(target)}$", target)]))
    pub = lab.node[dns["public"]["server"]]
    pub_ip = first_v4(pub)
    for r in dns["public"]["records"]:
        out.append(probe(f"{pub['name']}-A-{r['name']}", "dns", f"{pub['name']} (public view): {r['name']} A {r['a']}",
                         ["dig", "+short", "+time=3", "+tries=2", f"@{pub_ip}", r["name"], "A"],
                         [want(rf"(?m)^{esc(r['a'])}$", r["a"])]))
    ext = dns["public"]["records"][1]
    out.append(probe(f"{dns['internal']['primary']}-forward-{ext['name']}", "dns",
                     f"{dns['internal']['primary']} forwards {ext['name']} to {pub['name']} (lab Internet)",
                     ["dig", "+short", "+time=3", "+tries=2", f"@{p_ip}", ext["name"], "A"],
                     [want(rf"(?m)^{esc(ext['a'])}$", ext["a"])]))
    # Web sites (/health), by address and by name
    for n in lab.nodes:
        if not n.get("web"):
            continue
        ip = first_v4(n)
        path = svc["web"]["health_path"]
        out.append(probe(f"{n['name']}-health", "svc", f"{n['name']}: http://{ip}{path} answers OK {n['name']}",
                         ["curl", "-s", "-m", "6", f"http://{ip}{path}"], [want(rf"^OK {esc(n['name'])}\b", f"OK {n['name']}")]))
    web1 = next(n for n in lab.nodes if (n.get("web") or {}).get("server_name", "").startswith("intranet"))
    out.append(probe("WEB1-by-name", "svc", f"http://{web1['web']['server_name']}{svc['web']['health_path']} works through the lab DNS",
                     ["curl", "-s", "-m", "6", f"http://{web1['web']['server_name']}{svc['web']['health_path']}"],
                     [want(rf"^OK {esc(web1['name'])}\b", f"OK {web1['name']}")]))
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
                         ["timeout", "8", "bash", "-c", script], wants))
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
                             ["ping", "-c", "3", "-W", "2", addr], [ok_ping()]))
    inet = next(n for n in lab.nodes if n["role"] == "internet-core")
    target = ip_of(inet["loopback0"]["ipv4"])
    out.append(probe("internet-ping", "reach", f"The lab Internet ({inet['name']} Loopback0 {target}) answers through the HQ edge PAT",
                     ["ping", "-c", "3", "-W", "2", target], [ok_ping()]))
    return out


# --------------------------------------------------------------------------- top level
def expectations(lab):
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
    order = [n["name"] for n in devices]
    dev = {k: book.devices[k] for k in order if k in book.devices}
    for d in dev.values():
        d["checks"].sort(key=lambda c: (list(AREAS.values()).index(c["area"]), c["id"]))
    return {
        "golden_marker": MARK,
        "golden_syslog_relay": {"listen": ctx["ansible_ip"], "port": int(relay["port"]),
                                "seconds": int(relay["listen_seconds"]), "file": "/tmp/verify-golden-syslog.txt"},
        "golden_pat_flow": {"target": ctx["pat_target"], "seconds": int(relay["listen_seconds"])},
        "golden_probes": build_probes(lab, ctrl),
        "golden_syslog_checks": arrivals,
        "golden_devices": dev,
    }


def summary(exp):
    """{area: (device checks, probes)} for the docs and the validation report."""
    out = {a: [0, 0] for a in AREAS.values()}
    for d in exp["golden_devices"].values():
        for c in d["checks"]:
            out[c["area"]][0] += 1
    for c in exp["golden_probes"] + exp["golden_syslog_checks"]:
        out[c["area"]][1] += 1
    return out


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

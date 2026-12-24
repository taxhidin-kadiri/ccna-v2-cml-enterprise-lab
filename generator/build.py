#!/usr/bin/env python3
"""Render generated files from inventory/lab.yml (spec §8: never hand-edit them).

Usage:
    python generator/build.py design [--out DIR]   # design/ (Stage 1)
    python generator/build.py lab [--out ROOT]     # configs/ and cml/ (Stage 2, S2-1)
    python generator/build.py all                  # both

`design`: design/node-budget.csv, ip-plan.csv, cabling.csv, topology.svg, LLD.md
and PENDING-REF-EXPORT.md (REF-EXPORT lock status).
`lab`: configs/golden/, configs/base/, services/ (S2-2), ansible/ansible.cfg, ansible/inventory/ (one <NODE>.cfg per Cisco device, one
<NODE>/<file> per configuration file of the other nodes) and the two CML topology
files cml/ccna-v2-ent60-golden.yaml and cml/ccna-v2-ent60-base.yaml, whose
embedded configurations are byte-identical to the files under configs/.
Output is deterministic: sorted, no timestamps, LF line endings.
"""
from __future__ import annotations

import argparse
import csv
import io
import ipaddress
import sys
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cml  # noqa: E402
import devices  # noqa: E402
import golden  # noqa: E402
import hosts  # noqa: E402
import model  # noqa: E402
import services  # noqa: E402
import startstates  # noqa: E402
import modules  # noqa: E402
import capstone  # noqa: E402
import tickets  # noqa: E402
import aiops  # noqa: E402
import automation  # noqa: E402
import captures  # noqa: E402
import guides  # noqa: E402

TEMPLATES = Path(__file__).resolve().parent / "templates"
DESIGN_FILES = [
    "node-budget.csv",
    "ip-plan.csv",
    "cabling.csv",
    "topology.svg",
    "LLD.md",
    "PENDING-REF-EXPORT.md",
]


# --------------------------------------------------------------------- helpers
def csv_text(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for r in rows:
        w.writerow(["" if v is None else v for v in r])
    return buf.getvalue()


def ipkey(text):
    try:
        ip = ipaddress.ip_address(str(text).split("/")[0])
        return (ip.version, int(ip))
    except ValueError:
        return (9, 0)


def licence_note(lab, node):
    p = node["platform"]
    if p == "wireless-ap":
        return "counted (spec §2); cml-faq §3 lists Wireless AP as not counted (D-105)"
    if p == "kali":
        return "not counted (cml-faq §3 third-party VM list); undocumented in spec §2, no constraint with the limit (D-106)"
    if lab.plat(node).get("licence_unconfirmed"):
        return "assumed not counted; undocumented in spec §2, no constraint with the limit (D-104, D-129)"
    if lab.counted(node):
        return "counted (spec §2)"
    if lab.kind(node) == "plumbing":
        return "not counted (spec §2 plumbing)"
    return "not counted (spec §2)"


def joined(items, sep=" "):
    return sep.join(str(i) for i in items)


# --------------------------------------------------------------------- CSV files
def node_budget(lab):
    header = [
        "name", "role", "site", "zone", "platform", "image_family", "node_definition",
        "counted", "licence_note", "ram_mib", "vcpus", "boot_wave", "boot_order", "cml_priority",
        "links", "leaf_ids", "notes",
    ]
    rows = []
    for n in lab.nodes:
        notes = []
        if n.get("ram_reason"):
            notes.append(f"resource override: {n['ram_reason']}")
        if lab.plat(n).get("resource_source") == "assumption":
            notes.append("RAM/vCPU placeholder until node_definitions.json")
        if n.get("preferred_platform"):
            notes.append(f"spec §6 fallback for {n['preferred_platform']} (not in REF-EXPORT.yaml, D-131)")
        if "fallback_ram_mib" in lab.plat(n):
            notes.append(f"fallback {lab.plat(n)['fallback_platform']} at {lab.plat(n)['fallback_ram_mib']} MiB "
                         "if the container image is missing or unstable (spec §5)")
        links = sum(1 for link in lab.links if n["name"] in (link["a"][0], link["b"][0]))
        rows.append([
            n["name"], n["role"], n["site"], n["zone"], n["platform"],
            lab.plat(n)["image_family"], lab.plat(n).get("node_definition", model.PENDING),
            "yes" if lab.counted(n) else "no", licence_note(lab, n),
            lab.ram(n), lab.vcpus(n), n["boot"]["wave"], n["boot"]["order"], lab.cml_priority(n), links,
            joined(n.get("leaf_ids", [])), "; ".join(notes),
        ])
    t = lab.totals()
    rows.append([
        "TOTAL", "summary", "", "", "", "", "", t["counted"],
        f"{t['nodes']} nodes; counted limit {lab.limits['counted_limit']}",
        t["ram_mib"], t["vcpus"], "", "", "", len(lab.links), "",
        f"RAM budget {lab.limits['ram_budget_mib']} MiB; host vCPU {lab.limits['host_vcpu']} (boot in waves)",
    ])
    for w, wt in lab.wave_totals().items():
        rows.append([
            f"WAVE-{w}", "summary", "", "", "", "", "", "", f"{wt['nodes']} nodes",
            wt["ram_mib"], wt["vcpus"], w, "", 70 - 10 * w, "", "", "",
        ])
    return csv_text(header, rows)


def ip_plan_rows(lab):
    """Every subnet, interface address, VIP, gateway, DHCP pool and NAT global."""
    rows = []
    l3 = lab.all_l3()
    pools = []
    for n in lab.nodes:
        for pool in (n.get("dhcp_server") or {}).get("pools", []):
            pools.append((n["name"], pool))
    nat = lab.nat_globals()
    role_order = {"subnet": 0, "gateway": 1, "fhrp-vip": 2, "interface": 3, "loopback": 3,
                  "eui64": 4, "nat-global": 5, "dhcp-client": 6, "slaac": 6, "dhcp-pool": 7}
    for s in lab.subnets:
        per = []
        for fam, net, gw in ((4, s.net4, s.gw4), (6, s.net6, s.gw6)):
            if net is None:
                continue
            per.append([s.site, s.id, s.vlan, fam, str(net), "", "", str(net), "subnet", s.ospf, s.purpose])
            if gw:
                per.append([s.site, s.id, s.vlan, fam, str(net), "", "", gw, "gateway", "", "default gateway for hosts"])
        for i in l3:
            if i.kind == "oob":
                continue
            for fam, ipi in ((4, i.ipv4), (6, i.ipv6)):
                if ipi is None:
                    continue
                if lab.subnet_of(ipi.ip) is not s:
                    continue
                role = "loopback" if i.kind == "loopback" else "interface"
                per.append([s.site, s.id, s.vlan, fam, str(ipi.network), i.node, i.name, str(ipi), role, "", i.desc])
            if i.ipv6_prefix is not None and s.net6 is not None and i.ipv6_prefix == s.net6:
                per.append([s.site, s.id, s.vlan, 6, str(s.net6), i.node, i.name, f"{s.net6} eui-64",
                            "eui64", "", "address derived from the interface MAC (modified EUI-64)"])
            if i.fhrp:
                if s.net4 is not None and ipaddress.ip_address(str(i.fhrp["vip"])) in s.net4 and i.ipv4 and i.ipv4.ip in s.net4:
                    per.append([s.site, s.id, s.vlan, 4, str(s.net4), i.node, i.name, str(i.fhrp["vip"]), "fhrp-vip", "",
                                f"{i.fhrp['protocol'].upper()} group {i.fhrp['group']} priority {i.fhrp['priority']}"])
                if i.fhrp.get("ipv6_vip") and s.net6 is not None and i.ipv6 is not None and i.ipv6.ip in s.net6:
                    grp = i.fhrp.get("ipv6_group", i.fhrp["group"])
                    per.append([s.site, s.id, s.vlan, 6, str(s.net6), i.node, i.name, str(i.fhrp["ipv6_vip"]), "fhrp-vip", "",
                                f"{i.fhrp['protocol'].upper()} IPv6 group {grp} priority {i.fhrp['priority']}"])
        for gip, (router, inside) in sorted(nat.items()):
            if s.net4 is not None and ipaddress.ip_address(gip) in s.net4 and s.net4.prefixlen < 32:
                per.append([s.site, s.id, s.vlan, 4, str(s.net4), router, "static NAT", gip, "nat-global", "",
                            f"inside local {inside}"])
        for router, pool in pools:
            if s.net4 is not None and str(s.net4) == str(pool["network"]):
                if pool.get("range"):
                    rng = pool["range"]
                else:
                    rng = "network minus excluded: " + ", ".join(pool.get("exclude", []))
                per.append([s.site, s.id, s.vlan, 4, str(s.net4), router, f"pool {pool['name']}", rng, "dhcp-pool", "",
                            f"router {pool['default_router']}; dns {' '.join(pool['dns'])}"])
        per.sort(key=lambda r: (r[3], role_order.get(r[8], 9), ipkey(r[7]), r[5], r[6]))
        rows.extend(per)
    # Dynamic clients (no fixed address): listed with the subnet they land in.
    for i in l3:
        if i.kind == "oob":
            rows.append(["OOB", "oob", "", 4, "CML NAT network", i.node, i.name, "dhcp", "dhcp-client", "none",
                         "address from the CML External Connector (NAT); outside the lab plan"])
            continue
        if i.ipv4_mode == "dhcp":
            rows.append(["", "", "", 4, "", i.node, i.name, "dhcp", "dhcp-client", "", i.desc])
        if i.ipv6_mode in ("slaac", "slaac-eui64"):
            rows.append(["", "", "", 6, "", i.node, i.name, i.ipv6_mode, "slaac", "", i.desc])
    return rows


def ip_plan(lab):
    header = ["site", "subnet_id", "vlan", "family", "prefix", "node", "interface", "address", "role", "ospf", "notes"]
    return csv_text(header, ip_plan_rows(lab))


def cabling_rows(lab):
    rows = []
    for idx, link in enumerate(lab.links, start=1):
        (an, aslot), (bn, bslot) = link["a"], link["b"]
        a, b = lab.node[an], lab.node[bn]
        rows.append({
            "id": f"L{idx:02d}",
            "a_node": an, "a_slot": aslot, "a_if": lab.label(a, aslot),
            "a_status": lab.label_source(a, aslot),
            "b_node": bn, "b_slot": bslot, "b_if": lab.label(b, bslot),
            "b_status": lab.label_source(b, bslot),
            "purpose": link["purpose"],
            "a_platform": a["platform"], "b_platform": b["platform"],
            "iol_to_iol": "yes" if lab.is_ios(a) and lab.is_ios(b) else "no",
        })
    return rows


def cabling(lab):
    header = ["link", "a_node", "a_slot", "a_interface", "a_label_status", "b_node", "b_slot", "b_interface",
              "b_label_status", "purpose", "a_platform", "b_platform", "iol_to_iol"]
    rows = [[r["id"], r["a_node"], r["a_slot"], r["a_if"], r["a_status"], r["b_node"], r["b_slot"], r["b_if"],
             r["b_status"], r["purpose"], r["a_platform"], r["b_platform"], r["iol_to_iol"]] for r in cabling_rows(lab)]
    return csv_text(header, rows)


# --------------------------------------------------------------------- topology.svg
SITE_COLOURS = {
    "INTERNET": "#e8eef7", "SOHO": "#f3e8f7", "HQ": "#e6f4ea", "BR1": "#fff4e0",
    "BR2": "#fde8e8", "INFRA": "#eeeeee", "OOB": "#ffffff",
}


def esc(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def route_bend(p, q, normal, boxes, steps=120):
    """Smallest perpendicular bend (0 = straight) whose curve misses every box."""
    (ax, ay), (bx, by), (nx, ny) = p, q, normal
    for bend in (0, 60, -60, 120, -120, 180, -180, 240, -240, 320, -320):
        cx, cy = (ax + bx) / 2 + nx * bend, (ay + by) / 2 + ny * bend
        hit = False
        for s in range(1, steps):
            u = s / steps
            x = (1 - u) ** 2 * ax + 2 * (1 - u) * u * cx + u * u * bx
            y = (1 - u) ** 2 * ay + 2 * (1 - u) * u * cy + u * u * by
            if any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in boxes):
                hit = True
                break
        if not hit:
            return bend
    return 0


def topology_svg(lab):
    xs = [n["layout"]["x"] for n in lab.nodes]
    ys = [n["layout"]["y"] for n in lab.nodes]
    pad = 110
    x0, y0 = min(xs) - pad, min(ys) - pad - 60
    width, height = max(xs) - min(xs) + 2 * pad, max(ys) - min(ys) + 2 * pad + 160
    pos = {n["name"]: (n["layout"]["x"], n["layout"]["y"]) for n in lab.nodes}
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0} {y0} {width} {height}" '
        f'width="{width}" height="{height}" font-family="Helvetica, Arial, sans-serif">',
        f'<title>{esc(lab.meta["title"])}</title>',
        f'<rect x="{x0}" y="{y0}" width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{x0 + 20}" y="{y0 + 34}" font-size="26" font-weight="bold">{esc(lab.meta["title"])}</text>',
        f'<text x="{x0 + 20}" y="{y0 + 60}" font-size="15">Generated from inventory/lab.yml v{esc(lab.meta["inventory_version"])} '
        'by generator/build.py. Do not edit. Interface labels: design/cabling.csv.</text>',
        '<g id="links" stroke-linecap="round">',
    ]
    boxes = {name: (x - 60, y - 32, x + 60, y + 32) for name, (x, y) in pos.items()}
    seen = {}
    for link in lab.links:
        a, b = link["a"][0], link["b"][0]
        key = tuple(sorted((a, b)))
        k = seen.get(key, 0)
        seen[key] = k + 1
        parallel = sum(1 for x in lab.links if tuple(sorted((x["a"][0], x["b"][0]))) == key)
        (ax, ay), (bx, by) = pos[a], pos[b]
        dx, dy = bx - ax, by - ay
        length = max((dx * dx + dy * dy) ** 0.5, 1)
        nx, ny = -dy / length, dx / length
        off = (k * 6 - 3) if parallel > 1 else 0
        ax, ay, bx, by = ax + nx * off, ay + ny * off, bx + nx * off, by + ny * off
        others = [bx_ for name, bx_ in boxes.items() if name not in (a, b)]
        bend = route_bend((ax, ay), (bx, by), (nx, ny), others)
        oob = lab.node[a]["zone"] == "oob" or lab.node[b]["zone"] == "oob"
        style = 'stroke="#9e9e9e" stroke-dasharray="6 5" stroke-width="1.5"' if oob else 'stroke="#455a64" stroke-width="2"'
        if bend == 0:
            out.append(f'<line x1="{ax:.1f}" y1="{ay:.1f}" x2="{bx:.1f}" y2="{by:.1f}" {style}/>')
        else:
            cx, cy = (ax + bx) / 2 + nx * bend, (ay + by) / 2 + ny * bend
            out.append(f'<path d="M {ax:.1f} {ay:.1f} Q {cx:.1f} {cy:.1f} {bx:.1f} {by:.1f}" fill="none" {style}/>')
    for n in lab.nodes:
        w = n.get("wireless")
        if w and w.get("ap") in pos:
            (ax, ay), (bx, by) = pos[n["name"]], pos[w["ap"]]
            out.append(f'<line x1="{ax}" y1="{ay}" x2="{bx}" y2="{by}" stroke="#1565c0" stroke-dasharray="2 4" '
                       f'stroke-width="2"><title>{esc(w["ssid"])} (wireless association, not a CML link)</title></line>')
    out.append("</g>")
    out.append('<g id="nodes">')
    for n in lab.nodes:
        x, y = pos[n["name"]]
        fill = SITE_COLOURS.get(n["site"], "#ffffff")
        if lab.counted(n):
            stroke = 'stroke="#1a4f8b" stroke-width="3"'
        elif lab.kind(n) == "plumbing":
            stroke = 'stroke="#757575" stroke-width="1.5" stroke-dasharray="4 3"'
        else:
            stroke = 'stroke="#616161" stroke-width="1.5"'
        out.append(f'<rect x="{x - 52}" y="{y - 24}" width="104" height="48" rx="7" fill="{fill}" {stroke}/>')
        out.append(f'<text x="{x}" y="{y - 3}" font-size="14" font-weight="bold" text-anchor="middle">{esc(n["name"])}</text>')
        out.append(f'<text x="{x}" y="{y + 14}" font-size="11" text-anchor="middle" fill="#424242">{esc(n["platform"])}</text>')
    out.append("</g>")
    ly = max(ys) + pad + 10
    out.append(f'<g id="legend" font-size="14"><text x="{x0 + 20}" y="{ly}" font-weight="bold">Legend</text>')
    lx = x0 + 100
    for site, colour in SITE_COLOURS.items():
        out.append(f'<rect x="{lx}" y="{ly - 14}" width="22" height="18" fill="{colour}" stroke="#616161"/>')
        out.append(f'<text x="{lx + 28}" y="{ly}">{esc(site)}</text>')
        lx += 130
    ly2 = ly + 32
    out.append(f'<rect x="{x0 + 100}" y="{ly2 - 14}" width="22" height="18" fill="#ffffff" stroke="#1a4f8b" stroke-width="3"/>')
    out.append(f'<text x="{x0 + 128}" y="{ly2}">counted device (licence)</text>')
    out.append(f'<rect x="{x0 + 360}" y="{ly2 - 14}" width="22" height="18" fill="#ffffff" stroke="#616161"/>')
    out.append(f'<text x="{x0 + 388}" y="{ly2}">auxiliary node</text>')
    out.append(f'<line x1="{x0 + 560}" y1="{ly2 - 5}" x2="{x0 + 600}" y2="{ly2 - 5}" stroke="#9e9e9e" stroke-dasharray="6 5" stroke-width="1.5"/>')
    out.append(f'<text x="{x0 + 608}" y="{ly2}">CML NAT: real Internet for INET, packages for the Ubuntu servers</text>')
    out.append(f'<line x1="{x0 + 560}" y1="{ly2 + 23}" x2="{x0 + 600}" y2="{ly2 + 23}" stroke="#1565c0" stroke-dasharray="2 4" stroke-width="2"/>')
    out.append(f'<text x="{x0 + 608}" y="{ly2 + 28}">wireless association (SSID, not a CML link)</text>')
    t = lab.totals()
    out.append(f'<text x="{x0 + 1000}" y="{ly2}">{t["nodes"]} nodes, {t["counted"]} counted, '
               f'{t["ram_mib"]} MiB RAM, {t["vcpus"]} vCPU, {len(lab.links)} links</text>')
    out.append("</g>")
    out.append("</svg>")
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------- LLD context
def md(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def lld_context(lab):
    ctx = {"lab": lab, "meta": lab.meta, "limits": lab.limits, "totals": lab.totals(), "waves": lab.wave_totals(),
           "env": lab.data["environment"]}
    ctx["nodes"] = lab.nodes
    env = jinja_env()
    svc_rows = []
    for n in lab.nodes:
        if n.get("services"):
            files = [f["target"] or f"CML file {f['cml_file']}" for f in services.node_files(lab, env, n)]
            svc_rows.append({"node": n["name"], "platform": n["platform"], "services": ", ".join(n["services"]),
                             "files": "; ".join(f"`{x}`" for x in files) or "node.cfg lines"})
    ctx["service_rows"] = svc_rows
    ctx["svc_cfg"] = lab.data["services"]
    ctx["sites"] = list(lab.sites.values())
    ctx["subnets"] = lab.subnets
    # VLAN usage per switch
    vlan_rows = []
    for vid, v in lab.vlans.items():
        on = [n["name"] for n in lab.nodes if vid in n.get("vlans", [])]
        vlan_rows.append({"id": vid, "name": v["name"], "purpose": v["purpose"], "switches": ", ".join(on)})
    ctx["vlan_rows"] = vlan_rows
    # Per-device interface tables
    devices = []
    for n in lab.nodes:
        rows = []
        l3_by_slot = {}
        for i in lab.l3_interfaces(n):
            if i.slot is not None and i.kind in ("phys", "oob"):
                l3_by_slot[i.slot] = i
        for itf in n.get("interfaces", []):
            slot = itf["slot"]
            peer, pslot = lab.peer(n["name"], slot)
            cfg = lab.l2cfg(n, slot)
            detail = []
            if "channel_group" in itf:
                detail.append(f"member of Port-channel{itf['channel_group']}")
            if cfg:
                if cfg.get("mode") == "access":
                    detail.append(f"access VLAN {cfg.get('access_vlan')}")
                    if cfg.get("voice_vlan"):
                        detail.append(f"voice VLAN {cfg['voice_vlan']}")
                elif cfg.get("mode") == "trunk" and "channel_group" not in itf:
                    allowed = cfg.get("allowed_vlans")
                    detail.append(f"trunk native {cfg.get('native_vlan', '1')} allowed {','.join(str(v) for v in allowed) if allowed else 'all'}")
                if cfg.get("profile") and "channel_group" not in itf:
                    detail.append(f"profile {cfg['profile']}")
            i = l3_by_slot.get(slot)
            if i is not None:
                if i.ipv4 is not None:
                    detail.append(str(i.ipv4))
                elif i.ipv4_mode == "dhcp":
                    detail.append("IPv4 DHCP client")
                if i.ipv6 is not None:
                    detail.append(str(i.ipv6))
                elif i.ipv6_mode:
                    detail.append(f"IPv6 {i.ipv6_mode}")
                if i.ipv6_ll:
                    detail.append(f"link-local {i.ipv6_ll}")
                if i.ospf:
                    detail.append("OSPF " + ("passive" if i.ospf.get("passive") else i.ospf.get("network", "")))
                if i.nat:
                    detail.append(f"NAT {i.nat}")
                if i.acl_in:
                    detail.append(f"ACL {lab.acls[i.acl_in]['name']} in")
                if i.kind == "oob":
                    detail.append("OOB only")
            if itf.get("mode") == "trunk-subif":
                detail.append("802.1Q subinterfaces")
            if itf.get("bond"):
                detail.append(f"member of {itf['bond']} (802.3ad)")
            if itf.get("bridge"):
                detail.append("transparent bridge")
            for sub in itf.get("subinterfaces", []):
                if sub.get("bridge_only"):
                    detail.append(f"VLAN {sub['vlan']} tagged (bridged to the radio)")
                else:
                    addr = sub.get("ipv4", "")
                    detail.append(f"VLAN {sub['vlan']} tagged {addr}")
            rows.append({
                "ifname": lab.label(n, slot), "slot": slot,
                "peer": f"{peer} {lab.label(lab.node[peer], pslot)}" if peer else "-",
                "detail": md("; ".join(str(d) for d in detail)), "desc": md(itf.get("desc", "")),
            })
        logical = []
        for i in lab.l3_interfaces(n):
            if i.kind in ("phys", "oob"):
                continue
            parts = []
            if i.ipv4 is not None:
                parts.append(str(i.ipv4))
            elif i.ipv4_mode == "dhcp":
                parts.append("IPv4 DHCP client")
            if i.ipv6 is not None:
                parts.append(str(i.ipv6))
            if i.ipv6_prefix is not None:
                parts.append(f"{i.ipv6_prefix} eui-64")
            if i.ipv6_ll:
                parts.append(f"link-local {i.ipv6_ll}")
            if i.fhrp:
                f = i.fhrp
                parts.append(f"{f['protocol'].upper()} {f['group']} VIP {f['vip']} prio {f['priority']}"
                             + (" preempt" if f.get("preempt") or f["protocol"] == "vrrp" else ""))
                if f.get("ipv6_vip"):
                    parts.append(f"IPv6 group {f.get('ipv6_group', f['group'])} VIP {f['ipv6_vip']}")
            if i.helper:
                parts.append("helper " + " ".join(i.helper))
            if i.relay_trusted:
                parts.append("relay information trusted")
            if i.ospf:
                o = i.ospf
                parts.append("OSPF " + ("passive" if o.get("passive") else o.get("network", ""))
                             + (f" priority {o['priority']}" if "priority" in o else ""))
            if i.nat:
                parts.append(f"NAT {i.nat}")
            if i.acl_in:
                parts.append(f"ACL {lab.acls[i.acl_in]['name']} in")
            if i.gw4:
                parts.append(f"gateway {i.gw4}")
            logical.append({"ifname": i.name, "kind": i.kind, "detail": md("; ".join(parts)), "desc": md(i.desc)})
        devices.append({"node": n, "rows": rows, "logical": logical, "plat": lab.plat(n)})
    ctx["devices"] = devices
    ctx["cabling"] = cabling_rows(lab)
    # OSPF
    ospf = []
    for n in lab.nodes:
        if not n.get("ospf"):
            continue
        ifs = []
        for i in lab.l3_interfaces(n):
            if i.kind == "loopback":
                ifs.append(f"{i.name} (loopback)")
            elif i.ospf:
                o = i.ospf
                fam = "v2" + ("+v3" if i.ipv6 is not None else "")
                desc = "passive" if o.get("passive") else o.get("network", "")
                if "priority" in o:
                    desc += f" prio {o['priority']}"
                ifs.append(f"{i.name} {desc} ({fam})")
        o = n["ospf"]
        dflt = []
        if o.get("default_originate"):
            d = o["default_originate"]
            dflt.append(f"IPv4 default-information originate metric {d['metric']} metric-type {d['metric_type']}")
        if o.get("ospfv3_default_originate"):
            dflt.append("OSPFv3 default-information originate")
        ospf.append({"node": n["name"], "rid": o["router_id"], "ifs": md(", ".join(ifs)), "default": md("; ".join(dflt) or "-")})
    ctx["ospf"] = ospf
    segs = []
    for s in lab.subnets:
        if s.ospf != "broadcast":
            continue
        members = []
        for i in lab.all_l3():
            if i.ipv4 is not None and i.ipv4.ip in s.net4 and i.ospf:
                rid = lab.node[i.node]["ospf"]["router_id"]
                members.append((int(i.ospf.get("priority", 1)), ipaddress.ip_address(rid), i.node, i.name))
        members.sort(key=lambda m: (-m[0], -int(m[1])))
        eligible = [m for m in members if m[0] > 0]
        dr = eligible[0][2] if eligible else "-"
        bdr = eligible[1][2] if len(eligible) > 1 else "-"
        forced = all(m[0] != eligible[0][0] for m in eligible[1:]) if eligible else False
        segs.append({
            "subnet": s, "dr": dr, "bdr": bdr,
            "members": ", ".join(f"{m[2]} {m[3]} prio {m[0]} RID {m[1]}" for m in members),
            "how": "forced by interface priority" if forced else "equal priority: highest RID wins if both start together (DR election does not preempt)",
        })
    ctx["ospf_segments"] = segs
    statics = []
    for n in lab.nodes:
        for r in n.get("static_routes", []):
            ad = r.get("distance", 1)
            statics.append({"node": n["name"], "prefix": r["prefix"], "nh": r["next_hop"], "ad": ad,
                            "kind": r["kind"], "purpose": md(r["purpose"])})
    ctx["statics"] = statics
    # FHRP / STP alignment
    fh = {}
    for i in lab.all_l3():
        if not i.fhrp:
            continue
        s = lab.subnet_of(i.ipv4.ip)
        fh.setdefault(s.id, []).append(i)
    fhrp_rows = []
    for sid, members in fh.items():
        s = lab.subnet[sid]
        members.sort(key=lambda i: (-int(i.fhrp["priority"]), -int(i.ipv4.ip)))
        active, standby = members[0], members[1:] if len(members) > 1 else []
        root = "-"
        root_prio = ""
        switches = [lab.node[m.node] for m in members if lab.node[m.node].get("stp")]
        if switches:
            best = None
            for sw in switches:
                prio = 32768
                for p, vl in sw["stp"].get("priority", {}).items():
                    if s.vlan in vl:
                        prio = int(p)
                if best is None or prio < best[0]:
                    best = (prio, sw["name"])
            root, root_prio = best[1], best[0]
        fhrp_rows.append({
            "site": s.site, "vlan": s.vlan, "proto": active.fhrp["protocol"].upper(), "group": active.fhrp["group"],
            "vip": active.fhrp["vip"], "vip6": active.fhrp.get("ipv6_vip", ""),
            "active": f"{active.node} ({active.fhrp['priority']})",
            "standby": ", ".join(f"{m.node} ({m.fhrp['priority']})" for m in standby),
            "root": f"{root} ({root_prio})" if root != "-" else "- (routers; BR1-SW1 is the L2 root)",
            "aligned": "yes" if root in ("-", active.node) else "NO",
        })
    fhrp_rows.sort(key=lambda r: (r["site"], r["vlan"]))
    ctx["fhrp_rows"] = fhrp_rows
    stp_rows = []
    for n in lab.nodes:
        if n.get("stp"):
            pr = n["stp"].get("priority", {})
            stp_rows.append({"node": n["name"], "mode": n["stp"]["mode"],
                             "prio": "; ".join(f"{p}: VLAN {','.join(str(v) for v in vl)}" for p, vl in pr.items()) or "32768 (default)"})
    ctx["stp_rows"] = stp_rows
    # EtherChannels
    ec = []
    for n in lab.nodes:
        for pc in n.get("port_channels", []):
            members = [lab.label(n, s) for s in pc["members"]]
            peer = {lab.peer(n["name"], s)[0] for s in pc["members"]}
            ec.append({"node": n["name"], "pc": f"Port-channel{pc['id']}", "type": pc["type"].upper(), "lacp": pc["lacp"],
                       "members": ", ".join(members), "peer": ", ".join(sorted(p for p in peer if p)),
                       "detail": md(pc.get("ipv4", "") + (" " + pc["ipv6"] if pc.get("ipv6") else "") if pc["type"] == "l3"
                                    else f"profile {pc.get('profile', '')}"), "desc": md(pc["desc"])})
        for b in n.get("bonds", []):
            ec.append({"node": n["name"], "pc": b["name"], "type": "Linux bond", "lacp": b["mode"],
                       "members": ", ".join(lab.label(n, s) for s in b["members"]),
                       "peer": ", ".join(sorted({lab.peer(n['name'], s)[0] for s in b["members"]})),
                       "detail": "VLAN " + ", ".join(str(v["vlan"]) for v in b["vlans"]), "desc": "LACP bond with 802.1Q"})
    ctx["etherchannels"] = ec
    # DHCP
    pools = []
    for n in lab.nodes:
        for p in (n.get("dhcp_server") or {}).get("pools", []):
            net = ipaddress.ip_network(p["network"])
            if p.get("range"):
                a, b = model.parse_range(p["range"])
                avail = f"{a}-{b}"
            else:
                excl = [model.parse_range(e) for e in p.get("exclude", [])]
                hosts = [h for h in net.hosts() if not any(x <= h <= y for x, y in excl)]
                avail = f"{hosts[0]}-{hosts[-1]} ({len(hosts)})" if hosts else "none"
            lease = f"{p['lease_days']} d" if "lease_days" in p else f"{p.get('lease_hours')} h"
            opts = f"option 43 {p['option43_hex']}" if p.get("option43_hex") else ""
            pools.append({"server": n["name"], "name": p["name"], "network": p["network"], "avail": avail,
                          "exclude": ", ".join(p.get("exclude", [])) or "-", "router": p["default_router"],
                          "dns": " ".join(p["dns"]), "domain": p.get("domain") or "-", "lease": lease, "opts": opts})
    ctx["pools"] = pools
    relays = []
    for i in lab.all_l3():
        if i.helper:
            relays.append({"node": i.node, "ifname": i.name, "helper": ", ".join(i.helper),
                           "trusted": "yes" if i.relay_trusted else "no"})
    ctx["relays"] = relays
    clients = []
    for i in lab.all_l3():
        if i.ipv4_mode == "dhcp" and lab.is_cisco(lab.node[i.node]):
            clients.append({"node": i.node, "ifname": i.name, "desc": md(i.desc)})
    ctx["dhcp_clients"] = clients
    # DNS
    dns = lab.data["dns"]
    ptr = []
    for z in dns["internal"]["zones"]:
        for r in z["records"]:
            if r.get("ptr", True) is False:
                continue
            for fam in ("a", "aaaa"):
                if r.get(fam):
                    ip = ipaddress.ip_address(r[fam])
                    zone = "-"
                    for rz in dns["internal"]["reverse_zones"]:
                        if ip in ipaddress.ip_network(rz["network"]):
                            zone = rz["name"]
                    ptr.append({"name": ip.reverse_pointer, "target": f"{r['name']}.{z['name']}.", "zone": zone})
    ctx["dns"] = dns
    ctx["ptr"] = ptr
    # NAT
    nat = []
    for n in lab.nodes:
        if not n.get("nat"):
            continue
        inside = [i.name for i in lab.l3_interfaces(n) if i.nat == "inside"]
        outside = [i.name for i in lab.l3_interfaces(n) if i.nat == "outside"]
        pat = n["nat"].get("pat")
        nat.append({"node": n["name"], "inside": ", ".join(inside), "outside": ", ".join(outside),
                    "pat": f"ACL {lab.acls[pat['acl']]['name']} overload on {lab.label(n, pat['outside_slot'])}" if pat else "-",
                    "static": "; ".join(f"{s['inside']} <-> {s['outside']}" for s in n["nat"].get("static", []) or []) or "-"})
    ctx["nat"] = nat
    # ACLs and where they are applied
    acl_rows = []
    for key, acl in lab.acls.items():
        uses = []
        for i in lab.all_l3():
            for direction, name in (("in", i.acl_in), ("out", i.acl_out)):
                if name == key:
                    uses.append(f"{i.node} {i.name} {direction}")
        for n in lab.nodes:
            prof = n.get("profiles") or {}
            mg = lab.profiles["mgmt"].get(prof.get("mgmt")) if prof.get("mgmt") else None
            if mg and mg.get("vty_acl") == acl["name"] and acl.get("numbered") and acl["type"] == "standard" and key == "ACL10-VTY":
                uses.append(f"{n['name']} line vty in")
            sn = lab.profiles["snmp"].get(prof.get("snmp")) if prof.get("snmp") else None
            if sn and sn.get("v2c_ro_acl") == acl["name"] and key == "ACL20-SNMP":
                uses.append(f"{n['name']} snmp-server community")
            pat = (n.get("nat") or {}).get("pat")
            if pat and pat["acl"] == key:
                uses.append(f"{n['name']} ip nat inside source list")
        acl_rows.append({"key": key, "acl": acl, "uses": uses})
    ctx["acl_rows"] = acl_rows
    # AAA, syslog, SNMP, NTP, mgmt per device
    mgmt_rows = []
    for n in lab.nodes:
        prof = n.get("profiles")
        if not prof:
            continue
        aaa = lab.profiles["aaa"][prof["aaa"]]
        sl = lab.profiles["syslog"][prof["syslog"]]
        mgmt_rows.append({
            "node": n["name"], "aaa": prof["aaa"], "login": md(aaa["login"]),
            "server": f"{aaa['server']['name']} {aaa['server']['ipv4']}" if aaa.get("server") else "-",
            "syslog": f"{sl['facility']} / trap {sl['trap']} / src {sl['source']}" if sl.get("host") else "buffered only",
            "snmp": prof["snmp"], "ntp": prof["ntp"], "mgmt": prof["mgmt"],
        })
    ctx["mgmt_rows"] = mgmt_rows
    l2sec = []
    for n in lab.nodes:
        sec = n.get("l2_security")
        if sec:
            l2sec.append({"node": n["name"], "snoop": ",".join(str(v) for v in sec["dhcp_snooping_vlans"]),
                          "dai": ",".join(str(v) for v in sec["dai_vlans"]), "opt82": sec["option82"],
                          "errdis": f"{', '.join(sec['errdisable_recovery'])} every {sec['errdisable_interval']} s"})
    ctx["l2sec"] = l2sec
    pp = []
    for name, p in lab.port_profiles.items():
        feats = []
        for k in ("portfast", "portfast_trunk", "bpduguard", "rootguard", "loopguard", "nonegotiate",
                  "dhcp_snooping_trust", "dai_trust"):
            if p.get(k):
                feats.append(k.replace("_", " "))
        if p.get("port_security"):
            ps = p["port_security"]
            feats.append(f"port-security max {ps['max']} {ps['violation']}" + (" sticky" if ps.get("sticky") else ""))
        if p.get("storm_control"):
            sc = p["storm_control"]
            feats.append(f"storm-control broadcast {sc['broadcast_level']}% action {sc['action']}")
        if p.get("dhcp_snooping_rate"):
            feats.append(f"DHCP snooping rate {p['dhcp_snooping_rate']} pps")
        if p.get("ra_guard"):
            feats.append(f"RA guard policy {p['ra_guard']}")
        vl = (f"access {p.get('access_vlan')}" + (f" voice {p['voice_vlan']}" if p.get("voice_vlan") else "")
              if p["mode"] == "access" else
              f"trunk native {p.get('native_vlan')} allowed {','.join(str(v) for v in p['allowed_vlans']) if p.get('allowed_vlans') else 'per port'}")
        users = sorted({f"{n['name']}" for n in lab.nodes for itf in n.get("interfaces", []) if itf.get("profile") == name}
                       | {f"{n['name']}" for n in lab.nodes for pc in n.get("port_channels", []) if pc.get("profile") == name})
        pp.append({"name": name, "vlans": vl, "feats": md("; ".join(feats)), "leaf": " ".join(p.get("leaf_ids", [])),
                   "users": ", ".join(users)})
    ctx["port_profiles"] = pp
    ctx["wireless"] = lab.data["wireless"]
    ctx["oob"] = lab.data["oob"]
    ctx["cred"] = lab.data["credentials"]
    ctx["profiles"] = lab.profiles
    ctx["md"] = md
    return ctx


def pending_context(lab):
    """Context for design/PENDING-REF-EXPORT.md: the REF-EXPORT lock status of every platform."""
    pending = list(model.pending_items(lab.data))
    confirm = list(model.pending_items(lab.data, marker=model.CONFIRM))
    groups = {}
    for path, _ in confirm:
        if path.startswith("platforms."):
            key = path.split(".")[-1]
            key = {"image_version": "image version", "config_files": "configuration file names"}.get(key, key)
            groups.setdefault(key, []).append(path.split(".")[1])
        else:
            groups.setdefault(path, []).append(path.split(".")[0])
    plats = []
    for name, p in lab.platforms.items():
        used = [n for n in lab.nodes if n["platform"] == name]
        il = p.get("interface_label") or {}
        slots = sorted({i["slot"] for n in used for i in n.get("interfaces", [])})
        ref_n = int(il.get("ref_export_slots") or 0)
        files = p.get("config_files")
        plats.append({
            "name": name, "family": p["image_family"], "count": len(used),
            "node_definition": p.get("node_definition") or ("not in REF-EXPORT" if p.get("available") is False else "-"),
            "pattern": il.get("pattern") or "-",
            "ref_labels": (f"{model.label_for(p, 0)}..{model.label_for(p, ref_n - 1)}" if ref_n > 1
                           else model.label_for(p, 0) if ref_n == 1 else "-"),
            "used": (f"{model.label_for(p, slots[0])}..{model.label_for(p, slots[-1])}" if len(slots) > 1
                     else model.label_for(p, slots[0]) if slots else "-"),
            "extension": ", ".join(il.get("extension_sources") or []) if any(s >= ref_n for s in slots) else "-",
            "files": (", ".join(files) if isinstance(files, list) and files else
                      "none" if isinstance(files, list) else files or "-"),
            "files_status": p.get("config_files_status", "-"),
            "files_source": p.get("config_files_source", "-"),
            "available": p.get("available", True),
            "substitutes": ", ".join(n["name"] for n in lab.nodes if n.get("preferred_platform") == name),
        })
    how = {
        "image version": "`show version` on the Cisco nodes and `cat /etc/os-release` on the Linux nodes at the "
                         "first boot in Stage 2, or the image definitions in node_definitions.json",
        "configuration file names": "node_definitions.json, or a reference lab whose nodes were started once before "
                                    "the export (CML then writes each node's default day-0 files into the YAML)",
        "environment.wireless_link_representation": "export of a small lab with WLC1, one Wireless AP and one "
                                                    "Wireless Client associated (S2-1 CML test)",
    }
    rows = [{"item": k, "where": ", ".join(v), "how": how.get(k, "Stage 2 CML test")} for k, v in groups.items()]
    return {"lab": lab, "pending": pending, "confirm": confirm, "rows": rows, "plats": plats,
            "meta": lab.meta, "env": lab.data["environment"], "sources": lab.data["sources"],
            "digest": refexport_digest()}


def refexport_digest():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import refexport  # noqa: E402
    dg = refexport.load()
    if dg is None:
        return {"sha": "missing", "schema": "missing", "nodes": 0, "defs": 0, "links": 0}
    src = dg["source"]
    return {"sha": src["sha256"][:12], "schema": dg["schema_version"], "nodes": src["nodes"],
            "defs": src["node_definitions"], "links": src["links"]}


# --------------------------------------------------------------------- configs and CML files (S2-1)
STATES = ("golden", "base")
LAB_DIRS = ("configs/golden", "configs/base", "cml", "services", "ansible/inventory", "ansible/playbooks/vars", "tickets",
            "labs/captures", "labs/ansible")
CML_FILES = {state: f"cml/{'ccna-v2-ent60'}-{state}.yaml" for state in STATES}


def jinja_env():
    return Environment(loader=FileSystemLoader(str(TEMPLATES)), undefined=StrictUndefined,
                       trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)


def tidy_ios(text):
    """Drop empty lines and repeated '!' separators left by optional template blocks; strip line ends."""
    out = []
    for line in text.splitlines():
        line = line.rstrip()
        if not line or (line == "!" and out and out[-1] == "!"):
            continue
        out.append(line)
    return "\n".join(out) + "\n"


def tidy(text):
    return "\n".join(line.rstrip() for line in text.strip("\n").splitlines()) + "\n"


def node_configs(lab, state, env):
    """{node name: [(configuration file name, content)]} for one lab state."""
    out = {}
    for n in lab.nodes:
        if lab.is_cisco(n):
            ctx = devices.context(lab, n, state)
            text = tidy_ios(env.get_template(ctx["template"]).render(c=ctx))
            out[n["name"]] = [(lab.plat(n)["config_files"][0], text)]
        else:
            out[n["name"]] = [(f, c if f == "default" else tidy(c)) for f, c in hosts.files(lab, env, n)]
    return out


def render_lab_files(lab):
    """{repo-relative path: text} for configs/ and cml/."""
    import refexport  # noqa: E402
    digest = refexport.load()
    if digest is None:
        raise SystemExit("design/ref-export-digest.yml missing: run make ref-digest REF_EXPORT=<path>")
    env = jinja_env()
    files = {}
    for state in STATES:
        cfgs = node_configs(lab, state, env)
        for n in lab.nodes:
            entries = cfgs[n["name"]]
            if lab.is_cisco(n):
                files[f"configs/{state}/{n['name']}.cfg"] = entries[0][1]
            else:
                for fname, content in entries:
                    files[f"configs/{state}/{n['name']}/{fname}"] = content
        files[CML_FILES[state]] = cml.dump(cml.topology(lab, digest, state, cfgs))
    files.update({rel: tidy(text) for rel, text in services.tree(lab, env).items()})
    files[golden.BOOT_DOC] = tidy(golden.boot_doc(lab, env))
    st_files, st_meta = startstates.lab_files(lab, env, model.ROOT)
    files.update(st_files)
    files[startstates.VARS] = startstates.vars_text(lab, st_meta)
    files[startstates.DOC] = tidy(env.get_template("labs/LAB-STATES.md.j2").render(c=startstates.doc_context(lab, st_meta)))
    files.update(modules.module_docs(lab, env, model.ROOT, files, st_meta))
    for mm in st_meta["modules"].values():     # S3-6: console pastes of the devices outside the capstone
        if mm["module"].get("capstone"):
            files.update(capstone.given_files(lab, files, model.ROOT, mm["module"]))
    if lab.data.get("tickets"):                 # S4-1: troubleshooting tickets (tickets/)
        files.update(tickets.ticket_docs(lab, env, model.ROOT, files))
    if lab.data.get("captures"):                # S4-3: packet capture exercises (labs/captures/)
        files.update(captures.capture_docs(lab, env, model.ROOT, files))
    if lab.data.get("automation"):              # S4-4: evidence sets, ad-hoc cookbook and Ansible exercises (labs/ansible/)
        files.update(automation.automation_docs(lab, env, model.ROOT, files))
    if lab.data.get("aiops"):                   # S4-5: AI-Ops drills and exercise (ai-ops/*.md; sanitize.py is hand-written)
        files.update(aiops.aiops_docs(lab, env, model.ROOT, files))
    # S5-1: Markdown sources of the Word guides (docs/src/); make docs renders them to docs/dist/
    files.update(guides.guide_docs(lab, env, model.ROOT, files, st_meta, lld_context(lab)))
    for n in lab.nodes:
        if n["platform"] == "ubuntu" and n.get("services"):
            ctx = hosts.context(lab, n)
            files[f"services/cloud-init/{n['name']}/lab-bootstrap.sh"] = tidy(hosts.ubuntu_services(lab, env, n, ctx)["script"])
    return dict(sorted(files.items()))


def write_lab_files(lab, root):
    """Write configs/ and cml/ under root and remove stale generated files there."""
    root = Path(root)
    files = render_lab_files(lab)
    dirs = list(LAB_DIRS) + list(guides.SRC_DIRS) + list(startstates.STATE_DIRS) + [f"labs/{m['dir']}/start-state" for m in lab.data.get("modules", [])]
    for d in dirs:
        base = root / d
        if base.is_dir():
            for f in sorted(base.rglob("*"), reverse=True):
                rel = str(f.relative_to(root))
                if f.is_file() and rel not in files and not (rel.startswith("docs/src/") and f.suffix == ".png"):
                    f.unlink()          # the figures drawn by make docs stay
                elif f.is_dir() and not any(f.iterdir()):
                    f.rmdir()
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    return sorted(files)


# --------------------------------------------------------------------- main
def render_design(lab, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    env = Environment(loader=FileSystemLoader(str(TEMPLATES)), undefined=StrictUndefined,
                      trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)
    files = {
        "node-budget.csv": node_budget(lab),
        "ip-plan.csv": ip_plan(lab),
        "cabling.csv": cabling(lab),
        "topology.svg": topology_svg(lab),
        "LLD.md": env.get_template("design/LLD.md.j2").render(**lld_context(lab)),
        "PENDING-REF-EXPORT.md": env.get_template("design/PENDING-REF-EXPORT.md.j2").render(**pending_context(lab)),
    }
    for name, text in files.items():
        (out_dir / name).write_text(text, encoding="utf-8", newline="\n")
    return sorted(files)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("target", choices=["design", "lab", "all"], help="what to render")
    ap.add_argument("--out", help="output directory: design/ for design, the repository root for lab")
    args = ap.parse_args(argv)
    lab = model.load()
    if args.target in ("design", "all"):
        out = args.out if args.target == "design" and args.out else str(model.ROOT / "design")
        written = render_design(lab, out)
        print(f"rendered {len(written)} files into {out}: {', '.join(written)}")
    if args.target in ("lab", "all"):
        out = args.out if args.target == "lab" and args.out else str(model.ROOT)
        written = write_lab_files(lab, out)
        n_cfg = sum(1 for w in written if w.startswith("configs/"))
        n_cml = sum(1 for w in written if w.startswith("cml/"))
        print(f"rendered {n_cfg} configuration files, {n_cml} CML topology files and {len(written) - n_cfg - n_cml} service and Ansible files under {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Spec §9 quality gates.

Usage:
    python generator/validate.py [--report reports/validation-stage1.md] [--stage 1]

Stage 1 (S1-1) implements every design gate: YAML/topology structure,
resources, addressing, L2/L3 consistency, coverage, determinism, hygiene and
docs. Gates G01, G02 and G09 check the environment lock against the committed
digest design/ref-export-digest.yml (and against REF-EXPORT.yaml when present);
S2-1 adds the config checks of G29 (leftovers, `end`, configs = text embedded in
the CML files), G40 (generated CML files against REF-EXPORT and the inventory) and
extends G34/G35 to configs/ and cml/. S2-2 adds G41 (service files, generator/servicecheck.py)
and extends G35 to services/ and ansible/. S2-3 completes spec §9: G29 runs ansible-playbook
--syntax-check and ansible-lint on ansible/playbooks/, G42 checks docs/IMPORT-AND-BOOT.md
(devices, interfaces, addresses and commands against the generated configs, SAMPLE labels,
leaf IDs) and G43 checks the verify_golden expectations (coverage, regexes against their
SAMPLE output, commands against the device configs). The report maps every spec §9 bullet
to its gates (SPEC9 below).
Exit code: 0 when no gate FAILs, 1 otherwise.
"""
from __future__ import annotations

import argparse
import csv
import datetime
import importlib.metadata
import importlib.util
import ipaddress
import json
import math
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402
import cmdref  # noqa: E402
import docs  # noqa: E402
import examplan  # noqa: E402
import golden  # noqa: E402
import guides  # noqa: E402
import hosts as hosts_module  # noqa: E402
import iossim  # noqa: E402
import mddoc  # noqa: E402
import model  # noqa: E402
import refexport  # noqa: E402
import servicecheck  # noqa: E402
import services  # noqa: E402
import solutions  # noqa: E402
import startstates  # noqa: E402
import tickets  # noqa: E402
import workbook  # noqa: E402

ROOT = model.ROOT
DOC_V4 = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24")]
DOC_V6 = ipaddress.ip_network("2001:db8::/32")
LL_V6 = ipaddress.ip_network("fe80::/10")
TEN = ipaddress.ip_network("10.0.0.0/8")
SECRET_KEYS = re.compile(r"(password|secret|psk|_key$|^key$|snmp_v2c_ro)", re.I)
IPV4_RE = re.compile(r"(?<![\w.:/-])(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d{1,2}))?(?![\w.])")
IPV6_RE = re.compile(r"(?<![\w:.])((?:[0-9A-Fa-f]{1,4}:){1,7}:?(?:[0-9A-Fa-f]{1,4})?(?::[0-9A-Fa-f]{1,4})*|::)(?:/(\d{1,3}))?(?![\w:])")
VERSION_CTX = re.compile(r"(LibreOffice|[Vv]ersion|\bv)\s*$")
WAVE_ROLES = {
    1: {"internet-core", "provider-a", "provider-b", "hq-edge", "soho-router", "wan-emulator",
        "external-connector", "oob-switch"},
    2: {"hq-core", "dc-switch"},
    3: {"hq-access", "branch1-router", "branch1-access", "branch2-router", "branch2-access"},
    4: {"dns-primary", "dns-secondary", "aaa-tacacs", "aaa-radius", "syslog", "dhcp-external", "intranet-web",
        "file-server", "automation", "mail", "hypervisor", "nms", "admin-workstation", "dmz-web",
        "public-dns", "public-web"},
    5: {"desktop", "ip-phone", "printer", "iot", "guest", "ipv6-host", "validation", "teleworker-pc"},
    6: {"wlc", "ap-controller-based", "ap-standalone", "wireless-client"},
}
PRACTICE_MODES = {"CML hands-on", "CML + SAMPLE output", "Packet Tracer", "concept"}

GATES = []


def gate(gid, area, title):
    def wrap(fn):
        GATES.append((gid, area, title, fn))
        return fn
    return wrap


def result(problems, pending=False, na=False, info=None):
    info = info or []
    if na:
        return "N/A", info
    if problems:
        return "FAIL", problems + info
    if pending:
        return "PENDING", info
    return "PASS", info


def ref_digest():
    """(digest, problems, note): the committed REF-EXPORT digest, stale-digest problems and a provenance note."""
    probs, note = refexport.check()
    return refexport.load(), probs, note


# =========================================================================== YAML
@gate("G01", "YAML", "Schema version equals REF-EXPORT")
def g_schema(lab):
    dg, probs, note = ref_digest()
    env = lab.data["environment"]
    have = str(env["topology_schema_version"])
    if dg is None:
        return result(probs, pending=True, info=["design/ref-export-digest.yml missing"])
    want = str(dg["schema_version"])
    if have != want:
        probs.append(f"inventory {have} != REF-EXPORT {want}")
    info = [f"REF-EXPORT schema {want} (digest sha256 {dg['source']['sha256'][:12]}); {note}"]
    rn = env.get("topology_schema_version_release_notes")
    if rn and str(rn) != want:
        info.append(f"release notes say {rn}: conflict recorded in D-130, REF-EXPORT wins")
    for key, want_key in (("boot_priority_field", "node_keys"), ("mac_address_field", "interface_keys")):
        if env.get(key) not in dg.get(want_key, []):
            probs.append(f"environment.{key} {env.get(key)} is not a {want_key[:-1].replace('_', ' ')} in REF-EXPORT")
    if "node_staging" in env and "node_staging" not in dg.get("lab_keys", []):
        probs.append("environment.node_staging set but REF-EXPORT has no lab.node_staging")
    if dg.get("configuration_types") != ["list"]:
        probs.append(f"REF-EXPORT configuration types {dg.get('configuration_types')}, the design expects a list of files")
    return result(probs, info=info)


@gate("G02", "YAML", "Every node_definition exists in REF-EXPORT (or is documented)")
def g_nodedefs(lab):
    dg, probs, note = ref_digest()
    used = sorted({n["platform"] for n in lab.nodes})
    if dg is None:
        return result(probs, pending=True, info=["design/ref-export-digest.yml missing"])
    defs = dg["node_definitions"]
    info = []
    for p in used:
        plat = lab.platforms[p]
        nd = plat.get("node_definition")
        count = sum(1 for n in lab.nodes if n["platform"] == p)
        if plat.get("available") is False:
            probs.append(f"platform {p} is marked unavailable but {count} node(s) use it")
        elif nd in (None, model.PENDING) or nd not in defs:
            probs.append(f"platform {p}: node_definition {nd} not in REF-EXPORT")
        else:
            info.append(f"{p} -> {nd} ({count} node{'s' if count != 1 else ''})")
        if plat.get("image_definition", None) is not None and plat["image_definition"] not in dg["image_definition_values"]:
            probs.append(f"platform {p}: image_definition {plat['image_definition']} not seen in REF-EXPORT")
    for p, plat in sorted(lab.platforms.items()):
        if plat.get("available") is False:
            subs = [f"{n['name']} on {n['platform']}" for n in lab.nodes if n.get("preferred_platform") == p]
            info.append(f"{p}: not in REF-EXPORT; spec fallback in use: {', '.join(subs) or 'no node'}")
    info.append(note)
    return result(probs, info=info)


@gate("G03", "YAML", "Inventory and design YAML parse")
def g_parse(lab):
    probs, n = [], 0
    for path in sorted(ROOT.glob("inventory/*.yml")) + sorted(ROOT.glob("design/*.yml")):
        n += 1
        try:
            yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            probs.append(f"{path.relative_to(ROOT)}: {exc}")
    return result(probs, info=[f"{n} YAML files parsed"])


@gate("G04", "YAML", "Exactly 60 nodes")
def g_count(lab):
    n = len(lab.nodes)
    want = lab.limits["nodes_total"]
    return result([] if n == want else [f"{n} nodes, expected {want}"], info=[f"{n} nodes"])


@gate("G05", "YAML", "Counted devices <= COUNTED_LIMIT")
def g_counted(lab):
    c = [n["name"] for n in lab.nodes if lab.counted(n)]
    lim = lab.limits["counted_limit"]
    worst = lab.totals()["counted_worst"]
    probs = [] if len(c) <= lim else [f"{len(c)} counted > {lim}"]
    if worst > lim:
        probs.append(f"worst case {worst} counted (every node of undocumented licence status also counted) > {lim}")
    return result(probs, info=[f"{len(c)} counted (limit {lim}): {', '.join(c)}",
                               f"worst case if every node of undocumented licence status (Kali, containers; spec §2) "
                               f"also counts: {worst}"])


@gate("G06", "YAML", "Unique node IDs and labels")
def g_unique(lab):
    probs = []
    names = [n["name"] for n in lab.nodes]
    dup = sorted({x for x in names if names.count(x) > 1})
    if dup:
        probs.append(f"duplicate names: {dup}")
    for x in names:
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,62}", x):
            probs.append(f"{x}: not a valid hostname label (A-Z, 0-9, '-')")
    return result(probs, info=[f"{len(names)} unique labels; CML node IDs n0-n{len(names) - 1} follow inventory order"])


@gate("G07", "YAML", "Every link points to existing interfaces")
def g_links(lab):
    probs = []
    for idx, link in enumerate(lab.links, start=1):
        for end in (link["a"], link["b"]):
            name, slot = end
            node = lab.node.get(name)
            if node is None:
                probs.append(f"L{idx:02d}: unknown node {name}")
                continue
            maxif = lab.plat(node)["max_interfaces"]
            if not isinstance(slot, int) or not 0 <= slot < maxif:
                probs.append(f"L{idx:02d}: {name} slot {slot} outside 0..{maxif - 1}")
            if lab.iface(node, slot) is None:
                probs.append(f"L{idx:02d}: {name} slot {slot} not declared under interfaces")
        if link["a"][0] == link["b"][0]:
            probs.append(f"L{idx:02d}: loop on {link['a'][0]}")
    return result(probs, info=[f"{len(lab.links)} links checked"])


@gate("G08", "YAML", "No interface used twice; every declared interface is cabled")
def g_once(lab):
    probs = []
    seen = {}
    for idx, link in enumerate(lab.links, start=1):
        for end in (tuple(link["a"]), tuple(link["b"])):
            if end in seen:
                probs.append(f"{end[0]} slot {end[1]} used by L{seen[end]:02d} and L{idx:02d}")
            seen[end] = idx
    for n in lab.nodes:
        slots = [i["slot"] for i in n.get("interfaces", [])]
        if len(slots) != len(set(slots)):
            probs.append(f"{n['name']}: slot declared twice")
        for s in slots:
            if (n["name"], s) not in seen:
                probs.append(f"{n['name']} slot {s} declared but not cabled")
    return result(probs, info=[f"{len(seen)} interface endpoints, each used once"])


@gate("G09", "YAML", "Interface labels follow each platform's naming")
def g_labels(lab):
    dg, probs, note = ref_digest()
    if dg is None:
        return result(probs, pending=True, info=["design/ref-export-digest.yml missing"])
    defs = dg["node_definitions"]
    info = []
    for p in sorted({n["platform"] for n in lab.nodes}):
        plat = lab.platforms[p]
        il = plat.get("interface_label") or {}
        ref = defs.get(plat.get("node_definition"))
        if ref is None:
            probs.append(f"{p}: no REF-EXPORT interfaces for node_definition {plat.get('node_definition')} (see G02)")
            continue
        if il.get("status") != "ref-export" or not il.get("pattern"):
            probs.append(f"{p}: interface_label status {il.get('status')} / pattern {il.get('pattern')} not locked to REF-EXPORT")
            continue
        exported = {i["slot"]: i["label"] for i in ref["interfaces"]}
        for slot, want in sorted(exported.items()):
            got = model.label_for(plat, slot)
            if got != want:
                probs.append(f"{p}: slot {slot} pattern gives {got}, REF-EXPORT has {want}")
        if int(il.get("ref_export_slots", -1)) != len(exported):
            probs.append(f"{p}: ref_export_slots {il.get('ref_export_slots')} != {len(exported)} default interfaces in REF-EXPORT")
        used = sorted({i["slot"] for n in lab.nodes if n["platform"] == p for i in n.get("interfaces", [])})
        beyond = [s for s in used if s not in exported]
        ext = il.get("extension_sources") or []
        unknown = [s for s in ext if s not in lab.data.get("sources", {})]
        if unknown:
            probs.append(f"{p}: extension sources {unknown} not defined under sources")
        if beyond and not ext:
            probs.append(f"{p}: slots {beyond} are beyond the REF-EXPORT defaults and no extension source documents their labels")
        loop = il.get("loopback")
        if any(n.get("loopback0") for n in lab.nodes if n["platform"] == p) and loop not in ref.get("loopbacks", []):
            probs.append(f"{p}: nodes use Loopback0 but REF-EXPORT shows loopbacks {ref.get('loopbacks')}")
        first, last = (model.label_for(plat, used[0]), model.label_for(plat, used[-1])) if used else ("", "")
        span = "no cabled slot" if not used else first if first == last else f"{first}..{last}"
        extra = ""
        if beyond:
            where = f"slot {beyond[0]}" if len(beyond) == 1 else f"slots {beyond[0]}-{beyond[-1]}"
            extra = f"; {where} from {', '.join(ext)}"
        info.append(f"{p} ({plat['node_definition']}): {len(exported)} default label{'s' if len(exported) != 1 else ''} "
                    f"{'match' if len(exported) != 1 else 'matches'} REF-EXPORT; used {span}{extra}")
    for n in lab.nodes:
        labels = [lab.label(n, i["slot"]) for i in n.get("interfaces", [])]
        if len(labels) != len(set(labels)):
            probs.append(f"{n['name']}: generated labels collide")
    info.append(note)
    return result(probs, info=info)


# =========================================================================== resources
@gate("G10", "Resources", "Total RAM within RAM_BUDGET")
def g_ram(lab):
    tt = lab.totals()
    t, worst = tt["ram_mib"], tt["ram_worst_mib"]
    lim, strict = lab.limits["ram_budget_mib"], lab.limits["ram_budget_strict_mib"]
    probs = [] if t <= strict else [f"{t} MiB > {strict} MiB"]
    if worst > strict:
        probs.append(f"worst case with every container on its Ubuntu fallback: {worst} MiB > {strict} MiB")
    return result(probs, info=[
        f"{t} MiB ({t / 1024:.1f} GiB) <= {lim} MiB budget (strict reading {strict} MiB)",
        f"worst case (spec §5 fallback, {tt['fallback_nodes']} containers on Ubuntu): {worst} MiB",
    ])


@gate("G11", "Resources", "Total vCPU recorded in design/node-budget.csv")
def g_vcpu(lab):
    path = ROOT / "design" / "node-budget.csv"
    if not path.is_file():
        return result(["design/node-budget.csv missing"])
    rows = {r["name"]: r for r in csv.DictReader(path.open(encoding="utf-8"))}
    t = lab.totals()
    tot = rows.get("TOTAL")
    probs = []
    if tot is None:
        probs.append("TOTAL row missing")
    elif int(tot["vcpus"]) != t["vcpus"] or int(tot["ram_mib"]) != t["ram_mib"]:
        probs.append(f"TOTAL row {tot['vcpus']} vCPU / {tot['ram_mib']} MiB != computed {t['vcpus']} / {t['ram_mib']}")
    return result(probs, info=[f"{t['vcpus']} vCPU total > {lab.limits['host_vcpu']} host vCPU, so boot waves are used"])


@gate("G12", "Resources", "Boot waves follow spec §7 order; each wave fits the host vCPU")
def g_waves(lab):
    probs = []
    for n in lab.nodes:
        w = n["boot"]["wave"]
        if n["role"] not in WAVE_ROLES.get(w, set()):
            probs.append(f"{n['name']} role {n['role']} in wave {w}")
    orders = {}
    for n in lab.nodes:
        key = (n["boot"]["wave"], n["boot"]["order"])
        if key in orders:
            probs.append(f"{n['name']} and {orders[key]} share wave/order {key}")
        orders[key] = n["name"]
    info = []
    for w, t in lab.wave_totals().items():
        info.append(f"wave {w}: {t['nodes']} nodes, {t['vcpus']} vCPU, {t['ram_mib']} MiB")
        if t["vcpus"] > lab.limits["host_vcpu"]:
            probs.append(f"wave {w} needs {t['vcpus']} vCPU > host {lab.limits['host_vcpu']}")
    return result(probs, info=info)


# =========================================================================== addressing
@gate("G13", "Addressing", "Subnets do not overlap and sit inside their site blocks")
def g_overlap(lab):
    probs = []
    nets = []
    for s in lab.subnets:
        for net in (s.net4, s.net6):
            if net is not None:
                nets.append((s.id, net))
    for i, (ida, a) in enumerate(nets):
        for idb, b in nets[i + 1:]:
            if a.version == b.version and a.overlaps(b):
                probs.append(f"{ida} {a} overlaps {idb} {b}")
    for s in lab.subnets:
        site = lab.sites.get(s.site)
        if site is None:
            probs.append(f"{s.id}: unknown site {s.site}")
            continue
        for net, blocks in ((s.net4, site["ipv4"]), (s.net6, site["ipv6"])):
            if net is not None and not any(net.subnet_of(ipaddress.ip_network(b)) for b in blocks):
                probs.append(f"{s.id} {net} outside site {s.site} blocks {blocks}")
        p2p = s.vlan is None and s.net4 is not None and s.net4.prefixlen in (30, 31)
        if s.id.startswith("t") and not p2p:
            probs.append(f"{s.id}: internal point-to-point IPv4 must be /30 or /31")
        if p2p and s.net6 is not None and s.net6.prefixlen != 127:
            probs.append(f"{s.id}: point-to-point IPv6 must be /127")
        if not p2p and s.net6 is not None and s.id != "lo" and s.net6.prefixlen != 64:
            probs.append(f"{s.id}: IPv6 LAN must be /64")
    n31 = sum(1 for s in lab.subnets if s.net4 is not None and s.id.startswith("t") and s.net4.prefixlen == 31)
    if n31 != 1:
        probs.append(f"{n31} /31 links; spec §6 plans exactly one")
    slaac = [s.id for s in lab.subnets if s.slaac]
    if not slaac:
        probs.append("no SLAAC segment (spec §6 needs at least one)")
    return result(probs, info=[f"{len(nets)} prefixes, no overlap; SLAAC segments: {', '.join(slaac)}"])


@gate("G14", "Addressing", "Every address sits in its plan subnet; no duplicates")
def g_addr(lab):
    probs = []
    seen = {}
    count = 0
    for i in lab.all_l3():
        if i.kind == "oob":
            continue
        for ipi in (i.ipv4, i.ipv6):
            if ipi is None:
                continue
            count += 1
            s = lab.subnet_of(ipi.ip)
            where = f"{i.node} {i.name} {ipi}"
            if s is None:
                probs.append(f"{where}: not in any plan subnet")
                continue
            net = s.net4 if ipi.version == 4 else s.net6
            if i.kind == "loopback":
                if ipi.network.prefixlen != ipi.max_prefixlen:
                    probs.append(f"{where}: loopback must be a host prefix")
            elif ipi.network != net:
                probs.append(f"{where}: prefix differs from plan subnet {s.id} {net}")
            if ipi.version == 4 and net.prefixlen <= 30 and ipi.ip in (net.network_address, net.broadcast_address):
                probs.append(f"{where}: network or broadcast address")
            key = str(ipi.ip)
            if key in seen:
                probs.append(f"{where}: duplicate of {seen[key]}")
            seen[key] = where
    vipset = {v[3] for v in lab.vips() if v[2] == 4}
    for v in sorted(vipset):
        if v in seen:
            probs.append(f"VIP {v} also assigned to {seen[v]}")
    return result(probs, info=[f"{count} static addresses checked"])


@gate("G15", "Addressing", "Gateways, SVIs and FHRP VIPs are consistent")
def g_gw(lab):
    probs = []
    l3 = lab.all_l3()
    for s in lab.subnets:
        if s.gw4:
            gw = ipaddress.ip_address(s.gw4)
            if s.net4 is None or gw not in s.net4:
                probs.append(f"{s.id}: gw4 {gw} outside the subnet")
            providers = [f"{i.node} {i.name}" for i in l3 if i.ipv4 is not None and i.ipv4.ip == gw]
            providers += [f"{n} {ifn} FHRP" for n, ifn, fam, vip, f in lab.vips() if fam == 4 and vip == s.gw4]
            if not providers:
                probs.append(f"{s.id}: nothing answers on gw4 {gw}")
        if s.gw6:
            prov = []
            for i in l3:
                in_net = (i.ipv6 is not None and s.net6 is not None and i.ipv6.ip in s.net6) or \
                         (i.ipv6_prefix is not None and i.ipv6_prefix == s.net6)
                if not in_net:
                    continue
                if i.ipv6_ll and i.ipv6_ll.lower() == s.gw6.lower():
                    prov.append(f"{i.node} {i.name}")
                if i.fhrp and str(i.fhrp.get("ipv6_vip", "")).lower() == s.gw6.lower():
                    prov.append(f"{i.node} {i.name} FHRP")
            if not prov:
                probs.append(f"{s.id}: nothing answers on gw6 {s.gw6}")
    for i in l3:
        if i.kind == "oob":
            continue
        for fam, gw in ((4, i.gw4), (6, i.gw6)):
            if not gw:
                continue
            ipi = i.ipv4 if fam == 4 else i.ipv6
            if ipi is None:
                probs.append(f"{i.node} {i.name}: gw{fam} without address")
                continue
            s = lab.subnet_of(ipi.ip)
            want = s.gw4 if fam == 4 else s.gw6
            if str(gw).lower() != str(want).lower():
                probs.append(f"{i.node} {i.name}: gw{fam} {gw} != subnet {s.id} gateway {want}")
        if i.kind in ("svi", "subif", "host-subif", "bond-vlan") and i.ipv4 is not None:
            s = lab.subnet_of(i.ipv4.ip)
            if s.vlan is not None and i.vlan != s.vlan:
                probs.append(f"{i.node} {i.name}: VLAN {i.vlan} but subnet {s.id} is VLAN {s.vlan}")
    groups = {}
    for i in l3:
        if i.fhrp:
            s = lab.subnet_of(i.ipv4.ip)
            groups.setdefault((s.id, i.fhrp["protocol"], i.fhrp["group"]), []).append(i)
    for (sid, proto, grp), members in sorted(groups.items()):
        s = lab.subnet[sid]
        vips = {str(m.fhrp["vip"]) for m in members}
        prios = [int(m.fhrp["priority"]) for m in members]
        if len(members) < 2:
            probs.append(f"{sid} {proto} {grp}: only one member")
        if len(vips) != 1:
            probs.append(f"{sid} {proto} {grp}: VIPs differ {sorted(vips)}")
        vip = ipaddress.ip_address(next(iter(vips)))
        if vip not in s.net4:
            probs.append(f"{sid} {proto} {grp}: VIP {vip} outside {s.net4}")
        if len(set(prios)) != len(prios):
            probs.append(f"{sid} {proto} {grp}: equal priorities {prios}")
        top = max(members, key=lambda m: int(m.fhrp["priority"]))
        if proto == "hsrp" and not top.fhrp.get("preempt"):
            probs.append(f"{sid} HSRP {grp}: {top.node} has the highest priority but no preempt")
        v6 = {str(m.fhrp.get("ipv6_vip")) for m in members}
        if len(v6) != 1:
            probs.append(f"{sid} {proto} {grp}: IPv6 VIPs differ {sorted(v6)}")
    for n in lab.nodes:
        dg = n.get("default_gateway")
        if dg:
            svis = [i for i in lab.l3_interfaces(n) if i.kind == "svi" and i.ipv4 is not None]
            if not svis or lab.subnet_of(svis[0].ipv4.ip).gw4 != dg:
                probs.append(f"{n['name']}: default-gateway {dg} does not match its management SVI subnet")
    return result(probs, info=[f"{len(groups)} FHRP groups; every subnet gateway answers"])


def dhcp_pools(lab):
    pools = []
    for n in lab.nodes:
        for p in (n.get("dhcp_server") or {}).get("pools", []):
            net = ipaddress.ip_network(p["network"])
            if p.get("range"):
                a, b = model.parse_range(p["range"])
                avail = {h for h in net.hosts() if a <= h <= b}
            else:
                excl = [model.parse_range(e) for e in p.get("exclude", [])]
                avail = {h for h in net.hosts() if not any(x <= h <= y for x, y in excl)}
            pools.append((n["name"], p, net, avail))
    return pools


def attachment_vlans(lab, node, itf_slot, tagged_vlan=None):
    """Subnet a host interface lands in: (subnet, how) or (None, reason)."""
    peer, pslot = lab.peer(node["name"], itf_slot)
    if peer is None:
        return None, "not cabled"
    pn = lab.node[peer]
    cfg = lab.l2cfg(pn, pslot)
    if cfg is not None:
        if tagged_vlan is None:
            vlan = cfg.get("access_vlan") if cfg.get("mode") == "access" else cfg.get("native_vlan")
        else:
            vlan = tagged_vlan
            ok = (cfg.get("mode") == "access" and cfg.get("voice_vlan") == vlan) or \
                 (cfg.get("mode") == "trunk" and vlan in (cfg.get("allowed_vlans") or pn.get("vlans", [])))
            if not ok:
                return None, f"VLAN {vlan} not carried by {peer} {lab.label(pn, pslot)}"
        s = lab.site_vlan_subnet(pn["site"], vlan)
        return s, f"{peer} {lab.label(pn, pslot)} VLAN {vlan}"
    for i in lab.l3_interfaces(pn):
        if i.slot == pslot and i.kind == "phys" and i.ipv4 is not None:
            return lab.subnet_of(i.ipv4.ip), f"{peer} {i.name}"
    return None, f"{peer} slot {pslot} is neither a switchport nor a routed port"


def client_subnets(lab):
    """[(node, ifname, subnet, how)] for every host-side IPv4 interface (static or DHCP)."""
    out = []
    for n in lab.nodes:
        if lab.is_cisco(n) and n["platform"] != "cat9800cl":
            continue
        for itf in n.get("interfaces", []):
            if itf.get("oob") or itf.get("bridge") or itf.get("bond") is not None:
                continue
            if "ipv4" in itf or "ipv6" in itf:
                s, how = attachment_vlans(lab, n, itf["slot"])
                out.append((n, lab.label(n, itf["slot"]), itf, s, how))
            for sub in itf.get("subinterfaces", []):
                if sub.get("bridge_only"):
                    continue
                s, how = attachment_vlans(lab, n, itf["slot"], tagged_vlan=sub["vlan"])
                out.append((n, f"{lab.label(n, itf['slot'])}.{sub['vlan']}", sub, s, how))
        for bond in n.get("bonds", []):
            for bv in bond["vlans"]:
                s, how = attachment_vlans(lab, n, bond["members"][0], tagged_vlan=bv["vlan"])
                out.append((n, f"{bond['name']}.{bv['vlan']}", bv, s, how))
        for vm in n.get("vms", []):
            s = lab.subnet_of(vm["ipv4"])
            out.append((n, vm["name"], vm, s, "HV1 bridge"))
        if n.get("wireless"):
            w = n["wireless"]
            vlan = None
            for wl in lab.data["wireless"]["wlans"]:
                if wl["ssid"] == w["ssid"]:
                    vlan = wl["vlan"]
            for sa in lab.data["wireless"]["standalone"]:
                if sa["ssid"] == w["ssid"]:
                    vlan = sa["vlan"]
            s = lab.site_vlan_subnet(n["site"], vlan) if vlan else None
            out.append((n, "wireless", w, s, f"SSID {w['ssid']} VLAN {vlan}"))
    return out


@gate("G16", "Addressing", "DHCP pools and exclusions match their subnets; every client is served")
def g_dhcp(lab):
    probs = []
    pools = dhcp_pools(lab)
    statics = {}
    for i in lab.all_l3():
        if i.ipv4 is not None:
            statics.setdefault(str(i.ipv4.network), set()).add(i.ipv4.ip)
    for _, _, _, vip, _ in lab.vips():
        try:
            ip = ipaddress.ip_address(vip)
        except ValueError:
            continue
        if ip.version == 4:
            s = lab.subnet_of(ip)
            statics.setdefault(str(s.net4), set()).add(ip)
    by_net = {}
    for server, p, net, avail in pools:
        tag = f"{server} pool {p['name']}"
        s = next((x for x in lab.subnets if x.net4 == net), None)
        if s is None:
            probs.append(f"{tag}: {net} is not a plan subnet")
            continue
        if str(p["default_router"]) != str(s.gw4):
            probs.append(f"{tag}: default-router {p['default_router']} != subnet gateway {s.gw4}")
        for e in p.get("exclude", []):
            a, b = model.parse_range(e)
            if a not in net or b not in net or a > b:
                probs.append(f"{tag}: exclusion {e} outside {net}")
        if not avail:
            probs.append(f"{tag}: no leasable address")
        clash = sorted(str(x) for x in statics.get(str(net), set()) & avail)
        if clash:
            probs.append(f"{tag}: static addresses inside the leased range: {clash}")
        for d in p["dns"]:
            if not lab.owner_of(d):
                probs.append(f"{tag}: DNS server {d} not owned by any node")
        if p.get("option43_hex"):
            raw = bytes.fromhex(p["option43_hex"].replace(".", ""))
            if raw[0] != 0xF1 or raw[1] != 4 * ((len(raw) - 2) // 4):
                probs.append(f"{tag}: option 43 is not a type f1 TLV")
            else:
                ips = [str(ipaddress.ip_address(raw[k:k + 4])) for k in range(2, len(raw), 4)]
                wlc = lab.data["wireless"]["controller"]
                if not all(wlc in lab.owner_of(x) for x in ips):
                    probs.append(f"{tag}: option 43 points to {ips}, not {wlc}")
        for other_server, other, avail2 in by_net.get(str(net), []):
            if avail & avail2:
                probs.append(f"{tag}: leased range overlaps {other_server} pool {other}")
        by_net.setdefault(str(net), []).append((server, p["name"], avail))
    served = {}
    for server, p, net, _ in pools:
        srv_node = lab.node[server]
        connected = any(i.ipv4 is not None and i.ipv4.network == net for i in lab.l3_interfaces(srv_node))
        if connected:
            served.setdefault(str(net), []).append(f"{server} (local)")
    for i in lab.all_l3():
        if i.helper and i.ipv4 is not None:
            for h in i.helper:
                owners = lab.owner_of(h)
                ok = [srv for srv, p, net, _ in pools if srv in owners and net == i.ipv4.network]
                if ok:
                    served.setdefault(str(i.ipv4.network), []).append(f"{ok[0]} via {i.node} {i.name}")
                else:
                    probs.append(f"{i.node} {i.name}: helper {h} has no pool for {i.ipv4.network}")
    for server, p, net, _ in pools:
        if str(net) not in served:
            probs.append(f"{server} pool {p['name']}: no connected interface or relay reaches it")
    # Option 82 (T25 is the fault): a VLAN whose access switch inserts option 82 needs a trusted relay or server interface.
    insert = {}
    for n in lab.nodes:
        l2s = n.get("l2_security") or {}
        if l2s.get("option82") == "insert":
            for v in l2s.get("dhcp_snooping_vlans", []):
                insert.setdefault((n["site"], v), []).append(n["name"])
    nopt82 = 0
    for i in lab.all_l3():
        sw = insert.get((lab.node[i.node]["site"], i.vlan)) if i.vlan is not None else None
        if not sw or i.ipv4 is None:
            continue
        if i.helper or any(srv == i.node and net == i.ipv4.network for srv, _, net, _ in pools):
            nopt82 += 1
            if not i.relay_trusted:
                probs.append(f"{i.node} {i.name}: VLAN {i.vlan} carries option 82 from {', '.join(sw)} but relay information is not trusted")
    nclients = 0
    for n, ifname, src, s, how in client_subnets(lab):
        if src.get("ipv4") != "dhcp":
            continue
        nclients += 1
        if s is None:
            probs.append(f"{n['name']} {ifname}: DHCP client attachment unresolved ({how})")
        elif str(s.net4) not in served:
            probs.append(f"{n['name']} {ifname}: no DHCP server for {s.id} ({how})")
    for i in lab.all_l3():
        if i.ipv4_mode == "dhcp" and lab.is_cisco(lab.node[i.node]) and i.kind != "oob":   # OOB: the CML NAT serves it
            nclients += 1
            peer, pslot = lab.peer(i.node, i.slot)
            pi = [x for x in lab.l3_interfaces(lab.node[peer]) if x.slot == pslot and x.ipv4 is not None]
            if not pi or str(pi[0].ipv4.network) not in served:
                probs.append(f"{i.node} {i.name}: IOS DHCP client has no server on its link")
    return result(probs, info=[f"{len(pools)} pools, {nclients} DHCP clients, all served",
                               f"{nopt82} relay interfaces receive option 82 and trust it"])


def reverse_name(net):
    if net.version == 4:
        octets = str(net.network_address).split(".")[: net.prefixlen // 8]
        return ".".join(reversed(octets)) + ".in-addr.arpa"
    nibbles = net.network_address.exploded.replace(":", "")[: net.prefixlen // 4]
    return ".".join(reversed(nibbles)) + ".ip6.arpa"


@gate("G17", "Addressing", "DNS forward and reverse records match the IP plan")
def g_dns(lab):
    probs = []
    dns = lab.data["dns"]
    internal = dns["internal"]
    nrec = 0
    for z in internal["zones"]:
        names = {}
        for r in z["records"]:
            nrec += 1
            if r["name"] in names:
                probs.append(f"{z['name']}: duplicate record {r['name']}")
            names[r["name"]] = r
            if r.get("node") not in lab.node:
                probs.append(f"{r['name']}: unknown node {r.get('node')}")
                continue
            for fam in ("a", "aaaa"):
                if r.get(fam):
                    if lab.subnet_of(r[fam]) is None:
                        probs.append(f"{r['name']} {fam.upper()} {r[fam]} outside the plan")
                    if r["node"] not in lab.owner_of(r[fam]):
                        probs.append(f"{r['name']} {fam.upper()} {r[fam]} is not an address of {r['node']}")
            if not r.get("a") and not r.get("aaaa"):
                probs.append(f"{r['name']}: no address")
        for ns in z["ns"]:
            if ns not in names or not names[ns].get("a"):
                probs.append(f"{z['name']}: NS {ns} has no A record")
        for mx in z["mx"]:
            if mx["host"] not in names:
                probs.append(f"{z['name']}: MX {mx['host']} has no A record")
        for c in z["cnames"]:
            if c["target"] not in names:
                probs.append(f"CNAME {c['name']} -> {c['target']}: target missing")
            if c["name"] in names:
                probs.append(f"CNAME {c['name']} collides with a record")
        if names.get("ns1", {}).get("node") != internal["primary"] or names.get("ns2", {}).get("node") != internal["secondary"]:
            probs.append("ns1/ns2 do not point to the primary/secondary servers")
    zones = []
    for rz in internal["reverse_zones"]:
        net = ipaddress.ip_network(rz["network"])
        if reverse_name(net) != rz["name"]:
            probs.append(f"reverse zone {rz['name']} should be {reverse_name(net)} for {net}")
        zones.append(net)
    nptr = 0
    for z in internal["zones"]:
        for r in z["records"]:
            if r.get("ptr", True) is False:
                continue
            for fam in ("a", "aaaa"):
                if r.get(fam):
                    nptr += 1
                    ip = ipaddress.ip_address(r[fam])
                    if not any(ip in net for net in zones):
                        probs.append(f"{r['name']} {r[fam]}: no reverse zone for the PTR")
    sec = lab.node[internal["secondary"]]
    for x in internal["allow_transfer_to"]:
        if internal["secondary"] not in lab.owner_of(x):
            probs.append(f"zone transfer target {x} is not {sec['name']}")
    for f in internal["forwarders"]:
        if dns["public"]["server"] not in lab.owner_of(f):
            probs.append(f"forwarder {f} is not {dns['public']['server']}")
    pub_names = set()
    for r in dns["public"]["records"]:
        pub_names.add(r["name"])
        for fam in ("a", "aaaa"):
            if r.get(fam) and r["node"] not in lab.owner_of(r[fam]):
                probs.append(f"public {r['name']} {fam.upper()} {r[fam]} is not an address of {r['node']}")
    for c in dns["public"]["cnames"]:
        if c["target"] not in pub_names:
            probs.append(f"public CNAME {c['name']}: target {c['target']} missing")
    return result(probs, info=[f"{nrec} internal records, {nptr} PTRs in {len(zones)} reverse zones, "
                               f"{len(dns['public']['records'])} public records"])


def walk_strings(data):
    if isinstance(data, dict):
        for v in data.values():
            yield from walk_strings(v)
    elif isinstance(data, list):
        for v in data:
            yield from walk_strings(v)
    elif isinstance(data, str):
        yield data


def classify_v4(ip, plan_blocks):
    if ip == ipaddress.ip_address("0.0.0.0") or str(ip).startswith(("0.", "255.")):
        return True
    if any(ip in n for n in DOC_V4):
        return True
    if ip in TEN:
        return any(ip in b for b in plan_blocks) or str(ip) == "10.0.0.0"
    return False


@gate("G18", "Addressing", "Only plan private space, documentation ranges and 2001:db8::/32 are used")
def g_ranges(lab):
    probs = []
    blocks = [ipaddress.ip_network(b) for s in lab.sites.values() for b in s["ipv4"] if ipaddress.ip_network(b).subnet_of(TEN)]
    n4 = n6 = 0
    data = {k: v for k, v in lab.data.items() if k != "sources"}
    for text in walk_strings(data):
        for m in IPV4_RE.finditer(text):
            try:
                ip = ipaddress.ip_address(m.group(1))
            except ValueError:
                continue
            n4 += 1
            if not classify_v4(ip, blocks):
                probs.append(f"IPv4 {ip} outside the plan and the documentation ranges ({text[:60]})")
        for m in IPV6_RE.finditer(text):
            try:
                ip = ipaddress.ip_address(m.group(1))
            except ValueError:
                continue
            if m.group(1) in ("::",) and not m.group(2):
                continue
            n6 += 1
            if not (ip in DOC_V6 or ip in LL_V6 or ip == ipaddress.ip_address("::")):
                probs.append(f"IPv6 {ip} outside 2001:db8::/32 and fe80::/10 ({text[:60]})")
    return result(probs, info=[f"{n4} IPv4 and {n6} IPv6 literals in inventory/lab.yml"])


# =========================================================================== L2/L3
def trunk_set(lab, node, cfg):
    allowed = cfg.get("allowed_vlans")
    return set(allowed) if allowed else set(node.get("vlans", []))


@gate("G19", "L2/L3", "VLANs exist and are allowed on the right trunks; hosts land in the right subnet")
def g_vlans(lab):
    probs = []
    gv = set(lab.vlans)
    for n in lab.nodes:
        nv = set(n.get("vlans", []))
        if nv - gv:
            probs.append(f"{n['name']}: unknown VLANs {sorted(nv - gv)}")
        if not nv:
            continue
        used = set()
        for itf in n.get("interfaces", []):
            cfg = lab.l2cfg(n, itf["slot"])
            if not cfg:
                continue
            if cfg.get("mode") == "access":
                used |= {cfg.get("access_vlan")} | ({cfg["voice_vlan"]} if cfg.get("voice_vlan") else set())
                if cfg.get("access_vlan") in (1, 999):
                    probs.append(f"{n['name']} slot {itf['slot']}: access VLAN {cfg['access_vlan']}")
            else:
                used |= trunk_set(lab, n, cfg) | {cfg.get("native_vlan")}
        used |= {s["vlan"] for s in n.get("svis", [])}
        sec = n.get("l2_security") or {}
        used |= set(sec.get("dhcp_snooping_vlans", [])) | set(sec.get("dai_vlans", []))
        for vl in (n.get("stp") or {}).get("priority", {}).values():
            used |= set(vl)
        used.discard(None)
        if used - nv:
            probs.append(f"{n['name']}: VLANs used but not defined on the switch: {sorted(used - nv)}")
    ntrunk = 0
    for idx, link in enumerate(lab.links, start=1):
        (an, asl), (bn, bsl) = link["a"], link["b"]
        a, b = lab.node[an], lab.node[bn]
        ca, cb = lab.l2cfg(a, asl), lab.l2cfg(b, bsl)
        if ca and cb and ca.get("mode") == "trunk" and cb.get("mode") == "trunk":
            ntrunk += 1
            sa, sb = trunk_set(lab, a, ca), trunk_set(lab, b, cb)
            if sa != sb:
                probs.append(f"L{idx:02d} {an}-{bn}: allowed VLANs differ {sorted(sa)} vs {sorted(sb)}")
        elif ca and cb and ca.get("mode") != cb.get("mode"):
            probs.append(f"L{idx:02d} {an}-{bn}: {ca.get('mode')} vs {cb.get('mode')}")
        for sw, scfg, other, oslot in ((a, ca, b, bsl), (b, cb, a, asl)):
            if not scfg or scfg.get("mode") != "trunk":
                continue
            oitf = lab.iface(other, oslot)
            tagged = set()
            if other.get("subinterfaces"):
                tagged |= {s["vlan"] for s in other["subinterfaces"] if s["parent_slot"] == oslot}
            tagged |= {s["vlan"] for s in (oitf or {}).get("subinterfaces", [])}
            for bond in other.get("bonds", []):
                if oslot in bond["members"]:
                    tagged |= {v["vlan"] for v in bond["vlans"]}
            if tagged:
                allowed = trunk_set(lab, sw, scfg) - {scfg.get("native_vlan")}
                if tagged - allowed:
                    probs.append(f"L{idx:02d}: {other['name']} tags VLANs {sorted(tagged - allowed)} not allowed on {sw['name']}")
                if other.get("subinterfaces") and allowed - tagged:
                    probs.append(f"L{idx:02d}: {sw['name']} allows {sorted(allowed - tagged)} with no router subinterface")
    for n in lab.nodes:
        if not n.get("l2_security"):
            continue
        used = set()
        uplinks = []
        for itf in n.get("interfaces", []):
            cfg = lab.l2cfg(n, itf["slot"])
            if not cfg:
                continue
            if cfg.get("mode") == "access":
                used |= {cfg["access_vlan"]} | ({cfg["voice_vlan"]} if cfg.get("voice_vlan") else set())
            elif cfg.get("profile") in ("pp-uplink", "pp-router-trunk"):
                uplinks.append((itf["slot"], trunk_set(lab, n, cfg)))
        used |= {s["vlan"] for s in n.get("svis", [])}
        for slot, allowed in uplinks:
            if used - allowed:
                probs.append(f"{n['name']} {lab.label(n, slot)}: uplink misses VLANs {sorted(used - allowed)}")
    nhost = 0
    for n, ifname, src, s, how in client_subnets(lab):
        nhost += 1
        if s is None:
            probs.append(f"{n['name']} {ifname}: attachment unresolved ({how})")
            continue
        for fam, key in ((4, "ipv4"), (6, "ipv6")):
            v = src.get(key)
            ipi = model.ip_if(v)
            if ipi is None:
                continue
            got = lab.subnet_of(ipi.ip)
            if got is not s:
                probs.append(f"{n['name']} {ifname} {v}: lands in {s.id} via {how}, address is in {got.id if got else 'no subnet'}")
        if src.get("ipv6") in ("slaac", "slaac-eui64") and not s.slaac:
            probs.append(f"{n['name']} {ifname}: SLAAC client in {s.id}, which is not a SLAAC segment")
    return result(probs, info=[f"{ntrunk} switch-to-switch trunks, {nhost} host attachments checked"])


@gate("G20", "L2/L3", "Native VLAN matches on both ends of every trunk")
def g_native(lab):
    probs = []
    n = 0
    for idx, link in enumerate(lab.links, start=1):
        (an, asl), (bn, bsl) = link["a"], link["b"]
        a, b = lab.node[an], lab.node[bn]
        ca, cb = lab.l2cfg(a, asl), lab.l2cfg(b, bsl)
        if ca and cb and ca.get("mode") == "trunk" and cb.get("mode") == "trunk":
            n += 1
            if ca.get("native_vlan") != cb.get("native_vlan"):
                probs.append(f"L{idx:02d} {an}-{bn}: native {ca.get('native_vlan')} vs {cb.get('native_vlan')}")
        for c in (ca, cb):
            if c and c.get("mode") == "trunk":
                if c.get("native_vlan") is None:
                    probs.append(f"L{idx:02d}: trunk without an explicit native VLAN")
                elif c.get("allowed_vlans") and c["native_vlan"] not in c["allowed_vlans"]:
                    probs.append(f"L{idx:02d}: native VLAN {c['native_vlan']} not in the allowed list")
    return result(probs, info=[f"{n} trunks with a matching native VLAN 999 (unused, spec §6)"])


@gate("G21", "L2/L3", "STP root = FHRP active/master per VLAN")
def g_stp(lab):
    probs, info = [], []
    groups = {}
    for i in lab.all_l3():
        if i.fhrp and i.kind == "svi":
            groups.setdefault(i.vlan, []).append(i)
    for vlan, members in sorted(groups.items()):
        active = max(members, key=lambda m: (int(m.fhrp["priority"]), int(m.ipv4.ip))).node
        prios = []
        for n in lab.nodes:
            if vlan in n.get("vlans", []) and n.get("stp") and n["site"] == lab.node[active]["site"]:
                p = 32768
                for pr, vl in n["stp"].get("priority", {}).items():
                    if vlan in vl:
                        p = int(pr)
                prios.append((p, n["name"]))
        prios.sort()
        if len(prios) > 1 and prios[0][0] == prios[1][0]:
            probs.append(f"VLAN {vlan}: root tie between {prios[0][1]} and {prios[1][1]}")
        root = prios[0][1]
        if root != active:
            probs.append(f"VLAN {vlan}: STP root {root} but FHRP active {active}")
        info.append(f"VLAN {vlan}: root {root} ({prios[0][0]}) = active {active}")
    return result(probs, info=info)


@gate("G22", "L2/L3", "OSPFv2/OSPFv3 run on every intended interface and nowhere else")
def g_ospf(lab):
    probs = []
    rids = {}
    for n in lab.nodes:
        o = n.get("ospf")
        if not o:
            for i in lab.l3_interfaces(n):
                if i.ospf:
                    probs.append(f"{n['name']} {i.name}: OSPF set on a node without an OSPF process")
            continue
        lo = (n.get("loopback0") or {}).get("ipv4", "")
        if str(o["router_id"]) != lo.split("/")[0]:
            probs.append(f"{n['name']}: router ID {o['router_id']} != Loopback0 {lo}")
        if o["router_id"] in rids:
            probs.append(f"{n['name']}: router ID {o['router_id']} duplicates {rids[o['router_id']]}")
        rids[o["router_id"]] = n["name"]
        statics = {r["prefix"] for r in n.get("static_routes", [])}
        if o.get("default_originate") and "0.0.0.0/0" not in statics:
            probs.append(f"{n['name']}: originates a default without a static default")
        if o.get("ospfv3_default_originate") and "::/0" not in statics:
            probs.append(f"{n['name']}: originates an IPv6 default without ::/0")
    per_subnet = {}
    hosts_on_bcast = []
    for i in lab.all_l3():
        if i.kind in ("loopback", "oob") or (i.ipv4 is None and i.ipv6 is None):
            continue
        s = lab.subnet_of((i.ipv4 or i.ipv6).ip)
        if s is None:
            continue
        node = lab.node[i.node]
        is_ospf = bool(node.get("ospf"))
        cfg = i.ospf
        where = f"{i.node} {i.name} ({s.id}, intent {s.ospf})"
        if s.ospf in ("point-to-point", "broadcast"):
            if not is_ospf:
                if s.ospf == "point-to-point":
                    probs.append(f"{where}: non-OSPF node on a point-to-point OSPF link")
                else:
                    hosts_on_bcast.append(f"{i.node} {i.name} ({s.id})")
                continue
            per_subnet.setdefault(s.id, []).append(i)
        if not is_ospf:
            continue
        if s.ospf in ("none", "loopback"):
            if cfg:
                probs.append(f"{where}: OSPF configured, intent says none")
        elif s.ospf == "passive":
            if not cfg or not cfg.get("passive"):
                probs.append(f"{where}: must be passive")
        else:
            if not cfg or cfg.get("passive") or cfg.get("network") != s.ospf:
                probs.append(f"{where}: must run OSPF network {s.ospf}, found {cfg}")
        if cfg and s.net6 is not None and i.ipv6 is None:
            probs.append(f"{where}: segment has IPv6 but the interface does not (OSPFv3 missing)")
    for sid, members in sorted(per_subnet.items()):
        s = lab.subnet[sid]
        if s.ospf == "point-to-point" and len(members) != 2:
            probs.append(f"{sid}: point-to-point segment with {len(members)} OSPF interfaces")
        if s.ospf == "broadcast" and len(members) < 2:
            probs.append(f"{sid}: broadcast segment with {len(members)} OSPF interfaces")
    v900 = [i for i in per_subnet.get("hq-v900", [])]
    if v900:
        ranked = sorted(v900, key=lambda i: -int(i.ospf.get("priority", 1)))
        if ranked[0].node != "CORE1" or ranked[1].node != "CORE2" or \
                int(ranked[0].ospf.get("priority", 1)) == int(ranked[1].ospf.get("priority", 1)):
            probs.append("VLAN 900: planned DR CORE1 / BDR CORE2 not forced by priority")
        for i in ranked[2:]:
            if int(i.ospf.get("priority", 1)) != 0:
                probs.append(f"VLAN 900: {i.node} should have priority 0")
    return result(probs, info=[f"{len(rids)} OSPF routers, unique router IDs = Loopback0; "
                               f"{len(per_subnet)} OSPF segments match their intent; non-OSPF hosts on broadcast "
                               f"segments: {', '.join(hosts_on_bcast) or 'none'}"])


@gate("G23", "L2/L3", "Static routes: next hops resolve, kinds and distances are consistent")
def g_static(lab):
    probs = []
    n = 0
    for node in lab.nodes:
        l3 = lab.l3_interfaces(node)
        own = lab.node_addresses(node["name"])
        routes = node.get("static_routes", [])
        for r in routes:
            n += 1
            where = f"{node['name']} {r['prefix']} via {r['next_hop']}"
            try:
                net = ipaddress.ip_network(r["prefix"])
            except ValueError:
                probs.append(f"{where}: prefix has host bits set")
                continue
            kind = r["kind"]
            ad = int(r.get("distance", 1))
            if kind == "default" and net.prefixlen != 0:
                probs.append(f"{where}: kind default but not a default prefix")
            if kind == "host" and net.prefixlen != net.max_prefixlen:
                probs.append(f"{where}: kind host but not /32 or /128")
            if kind == "network" and net.prefixlen in (0, net.max_prefixlen):
                probs.append(f"{where}: kind network but default or host prefix")
            if kind == "floating":
                floor = 110 if node.get("ospf") else 1
                others = [int(x.get("distance", 1)) for x in routes if x["prefix"] == r["prefix"] and x is not r]
                floor = max([floor] + others)
                if ad <= floor:
                    probs.append(f"{where}: floating AD {ad} does not exceed {floor}")
            nh = str(r["next_hop"])
            if nh == "Null0":   # discard route: needs no next hop
                if kind == "default":
                    probs.append(f"{where}: a default route to Null0 drops everything")
                continue
            if nh.startswith("Tunnel"):
                if not any(i.name == nh for i in l3):
                    probs.append(f"{where}: {nh} does not exist")
                continue
            ip = ipaddress.ip_address(nh)
            if ip.version != net.version:
                probs.append(f"{where}: next-hop family differs")
            if nh in own:
                probs.append(f"{where}: next hop is the router itself")
            connected = any((i.ipv4 is not None and ip in i.ipv4.network) or (i.ipv6 is not None and ip in i.ipv6.network)
                            for i in l3)
            dhcp_link = any(i.ipv4_mode == "dhcp" and lab.subnet_of(ip) is not None for i in l3 if i.kind == "phys")
            if not connected and not dhcp_link:
                probs.append(f"{where}: next hop not on a connected subnet")
            if not lab.owner_of(nh):
                probs.append(f"{where}: no node owns the next hop")
    return result(probs, info=[f"{n} static routes checked"])


def acl_users(lab):
    """[(acl key, node, where, direction)] for every ACL application."""
    out = []
    for i in lab.all_l3():
        for direction, key in (("in", i.acl_in), ("out", i.acl_out)):
            if key:
                out.append((key, i.node, i.name, direction))
    return out


@gate("G24", "L2/L3", "ACL references resolve")
def g_acl(lab):
    probs = []
    names = {a["name"]: k for k, a in lab.acls.items()}
    for key, node, where, direction in acl_users(lab):
        if key not in lab.acls:
            probs.append(f"{node} {where}: unknown ACL {key}")
        elif not lab.is_cisco(lab.node[node]):
            probs.append(f"{node} {where}: ACL on a non-Cisco node")
    for pname, p in lab.profiles["mgmt"].items():
        if p and p.get("vty_acl") and (p["vty_acl"] not in names or lab.acls[names[p["vty_acl"]]]["type"] != "standard"):
            probs.append(f"mgmt profile {pname}: VTY ACL {p['vty_acl']} missing or not standard")
    for pname, p in lab.profiles["snmp"].items():
        if p and (p["v2c_ro_acl"] not in names or lab.acls[names[p["v2c_ro_acl"]]]["type"] != "standard"):
            probs.append(f"snmp profile {pname}: ACL {p['v2c_ro_acl']} missing or not standard")
    nent = 0
    for key, a in lab.acls.items():
        if a["numbered"]:
            num = int(a["name"])
            ok = (1 <= num <= 99 or 1300 <= num <= 1999) if a["type"] == "standard" else (100 <= num <= 199 or 2000 <= num <= 2699)
            if not ok:
                probs.append(f"{key}: number {num} outside the {a['type']} range")
        for e in a["entries"]:
            nent += 1
            tok = e.split()
            if tok[0] not in ("permit", "deny", "remark"):
                probs.append(f"{key}: bad entry '{e}'")
                continue
            if tok[0] == "remark":
                continue
            if a["type"] == "extended" and tok[1] not in ("ip", "tcp", "udp", "icmp", "esp", "ahp", "gre", "ospf"):
                probs.append(f"{key}: extended entry without protocol '{e}'")
            for k, t in enumerate(tok):
                if t == "host" and k + 1 < len(tok):
                    if not lab.owner_of(tok[k + 1]):
                        probs.append(f"{key}: host {tok[k + 1]} is not an address in the lab")
                if IPV4_RE.fullmatch(t) and k + 1 < len(tok) and IPV4_RE.fullmatch(tok[k + 1]) and tok[k - 1] != "host":
                    addr, wild = ipaddress.ip_address(t), ipaddress.ip_address(tok[k + 1])
                    if int(addr) & int(wild):
                        probs.append(f"{key}: {t} {tok[k + 1]} has host bits under the wildcard")
    per_node = {}
    for key, node, _, _ in acl_users(lab):
        per_node.setdefault(node, set()).add(key)
    for n in lab.nodes:
        pat = (n.get("nat") or {}).get("pat")
        if pat:
            per_node.setdefault(n["name"], set()).add(pat["acl"])
    for node, keys in per_node.items():
        dev = [lab.acls[k]["name"] for k in keys if k in lab.acls]
        if len(dev) != len(set(dev)):
            probs.append(f"{node}: two different ACLs share one device name")
    return result(probs, info=[f"{len(lab.acls)} ACLs, {nent} entries, {len(acl_users(lab))} interface applications"])


@gate("G25", "L2/L3", "NAT references resolve")
def g_nat(lab):
    probs = []
    for n in lab.nodes:
        nat = n.get("nat")
        if not nat:
            if any(i.nat for i in lab.l3_interfaces(n)):
                probs.append(f"{n['name']}: NAT interface roles without NAT rules")
            continue
        l3 = lab.l3_interfaces(n)
        inside = [i for i in l3 if i.nat == "inside"]
        outside = [i for i in l3 if i.nat == "outside"]
        if not inside or not outside:
            probs.append(f"{n['name']}: needs both inside and outside interfaces")
        pat = nat.get("pat")
        if pat:
            if pat["acl"] not in lab.acls or lab.acls[pat["acl"]]["type"] != "standard":
                probs.append(f"{n['name']}: PAT ACL {pat['acl']} missing or not standard")
            out_if = [i for i in outside if i.slot == pat["outside_slot"] and i.kind in ("phys", "oob")]
            if not out_if:
                probs.append(f"{n['name']}: PAT outside slot {pat['outside_slot']} is not a NAT outside interface")
        for st in nat.get("static", []) or []:
            ins = ipaddress.ip_address(st["inside"])
            if not any(i.ipv4 is not None and ins in i.ipv4.network for i in inside):
                probs.append(f"{n['name']}: static NAT inside {ins} not behind an inside interface")
            if not lab.owner_of(st["inside"]):
                probs.append(f"{n['name']}: static NAT inside {ins} owned by no node")
            glob = ipaddress.ip_address(st["outside"])
            routed = False
            for other in lab.nodes:
                for r in other.get("static_routes", []):
                    net = ipaddress.ip_network(r["prefix"])
                    if net.prefixlen > 0 and glob in net and n["name"] in lab.owner_of(r["next_hop"]):
                        routed = True
            if not routed:
                probs.append(f"{n['name']}: no provider route sends {glob} to this router")
    return result(probs, info=[f"{sum(1 for n in lab.nodes if n.get('nat'))} NAT routers"])


@gate("G26", "L2/L3", "AAA, syslog, SNMP, NTP and name-server references resolve")
def g_aaa(lab):
    probs = []
    pr = lab.profiles
    for name, p in pr["aaa"].items():
        srv = p.get("server")
        if srv:
            if srv["node"] not in lab.node or srv["node"] not in lab.owner_of(srv["ipv4"]):
                probs.append(f"aaa {name}: server {srv['ipv4']} is not {srv['node']}")
        if p["method"] in ("tacacs+", "radius", "local+radius-wlan") and "local" not in p["login"]:
            probs.append(f"aaa {name}: login list has no local fallback")
    ncisco = 0
    for n in lab.nodes:
        if not lab.is_cisco(n):
            continue
        ncisco += 1
        prof = n.get("profiles")
        if not prof:
            probs.append(f"{n['name']}: no profiles")
            continue
        for cat in ("aaa", "syslog", "snmp", "ntp", "mgmt"):
            if prof.get(cat) not in pr[cat]:
                probs.append(f"{n['name']}: {cat} profile {prof.get(cat)} unknown")
        sl = pr["syslog"].get(prof["syslog"]) or {}
        if sl.get("host") and "SYSLOG1" not in lab.owner_of(sl["host"]):
            probs.append(f"{n['name']}: syslog host {sl['host']} is not SYSLOG1")
        src = sl.get("source")
        if src and src not in {i.name for i in lab.l3_interfaces(n)}:
            probs.append(f"{n['name']}: syslog source {src} does not exist")
        sn = pr["snmp"].get(prof["snmp"])
        if sn and not lab.owner_of(sn["trap_host"]):
            probs.append(f"{n['name']}: SNMP trap host {sn['trap_host']} owned by no node")
        nt = pr["ntp"].get(prof["ntp"])
        if nt and nt.get("server"):
            owners = lab.owner_of(nt["server"])
            if not any((lab.node[o].get("profiles") or {}).get("ntp") == "master" for o in owners):
                probs.append(f"{n['name']}: NTP server {nt['server']} is not the NTP master")
        mg = pr["mgmt"][prof["mgmt"]]
        for ns in mg.get("name_servers", []):
            if not lab.owner_of(ns):
                probs.append(f"{n['name']}: name server {ns} owned by no node")
    return result(probs, info=[f"{ncisco} Cisco devices with complete profiles; every login list ends in local"])


@gate("G27", "L2/L3", "No outbound ACL on an IOL-to-IOL interface")
def g_iolacl(lab):
    probs, info = [], []
    for key, node, where, direction in acl_users(lab):
        i = next(x for x in lab.l3_interfaces(lab.node[node]) if x.name == where)
        peers = set()
        if i.slot is not None:
            peers.add(lab.peer(node, i.slot)[0])
        elif i.kind == "svi":
            n = lab.node[node]
            for itf in n.get("interfaces", []):
                cfg = lab.l2cfg(n, itf["slot"])
                if cfg and (cfg.get("access_vlan") == i.vlan or (cfg.get("mode") == "trunk" and i.vlan in trunk_set(lab, n, cfg))):
                    peers.add(lab.peer(node, itf["slot"])[0])
        iol_peer = any(p and lab.is_ios(lab.node[p]) for p in peers)
        if direction == "out" and lab.is_ios(lab.node[node]) and iol_peer:
            probs.append(f"{node} {where}: outbound ACL {key} toward IOL peer(s) {sorted(p for p in peers if p)}")
        info.append(f"{node} {where} {direction} {lab.acls[key]['name']}")
    return result(probs, info=[f"{len(info)} applications, all inbound: " + "; ".join(info)])


@gate("G28", "L2/L3", "EtherChannel members, LACP modes and types match on both ends")
def g_lacp(lab):
    probs = []
    n = 0
    for node in lab.nodes:
        for pc in node.get("port_channels", []):
            n += 1
            where = f"{node['name']} Port-channel{pc['id']}"
            for s in pc["members"]:
                itf = lab.iface(node, s)
                if itf is None or itf.get("channel_group") != pc["id"]:
                    probs.append(f"{where}: slot {s} lacks channel_group {pc['id']}")
            peers = {lab.peer(node["name"], s) for s in pc["members"]}
            pnodes = {p[0] for p in peers}
            if len(pnodes) != 1:
                probs.append(f"{where}: members go to {sorted(pnodes)}")
                continue
            pn = lab.node[pnodes.pop()]
            pslots = sorted(p[1] for p in peers)
            if pn.get("port_channels"):
                groups = {lab.iface(pn, s).get("channel_group") for s in pslots}
                if len(groups) != 1 or None in groups:
                    probs.append(f"{where}: peer {pn['name']} members not in one port-channel")
                    continue
                ppc = lab.port_channel(pn, groups.pop())
                if sorted(ppc["members"]) != pslots:
                    probs.append(f"{where}: peer {pn['name']} Port-channel{ppc['id']} has other members")
                if ppc["type"] != pc["type"]:
                    probs.append(f"{where}: type {pc['type']} vs peer {ppc['type']}")
                if pc["lacp"] == "passive" and ppc["lacp"] == "passive":
                    probs.append(f"{where}: passive on both ends")
                if pc["type"] == "l3":
                    a, b = model.ip_if(pc["ipv4"]), model.ip_if(ppc["ipv4"])
                    if a.network != b.network:
                        probs.append(f"{where}: L3 addresses in different subnets")
            elif pn.get("bonds"):
                bond = next((b for b in pn["bonds"] if sorted(b["members"]) == pslots), None)
                if bond is None or bond["mode"] != "802.3ad":
                    probs.append(f"{where}: peer {pn['name']} bond is not 802.3ad on the same members")
            else:
                probs.append(f"{where}: peer {pn['name']} has no port-channel or bond")
    return result(probs, info=[f"{n} port-channels consistent (CORE1/CORE2 Po1 L2, two L3 LACP pairs, DCSW1 Po10 to HV1 bond0)"])


# =========================================================================== configs
LEFTOVER = re.compile(r"\{\{|\}\}|\{%|%\}|\{#|#\}|\bNone\b|\bTrue\b|\bFalse\b|PENDING-REF-EXPORT|CONFIRM-IN-CML|Undefined")
LOGICAL_IF = re.compile(r"^(Loopback\d+|Vlan\d+|Port-channel\d+|Tunnel\d+)$")


def cml_docs():
    """{state: parsed CML topology} for the committed files (None when missing)."""
    out = {}
    for state, rel in build.CML_FILES.items():
        path = ROOT / rel
        out[state] = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None
    return out


@gate("G29", "Configs", "No template leftovers; `end` present; Ansible syntax-check and ansible-lint clean")
def g_configs(lab):
    files = sorted(p for p in (ROOT / "configs").rglob("*") if p.is_file() and p.name != ".gitkeep")
    if not files:
        return result([], na=True, info=["no device configs yet: run make build"])
    probs = []
    for f in files:
        text = f.read_text(encoding="utf-8")
        for k, line in enumerate(text.splitlines(), start=1):
            if LEFTOVER.search(line):
                probs.append(f"{f.relative_to(ROOT)}:{k}: template leftover: {line.strip()[:80]}")
            if line != line.rstrip():
                probs.append(f"{f.relative_to(ROOT)}:{k}: trailing whitespace")
    docs = cml_docs()
    cisco = [n for n in lab.nodes if lab.is_cisco(n)]
    n_cfg = 0
    for state in build.STATES:
        doc = docs[state]
        if doc is None:
            probs.append(f"{build.CML_FILES[state]} missing: run make build")
            continue
        by_label = {n["label"]: n for n in doc["nodes"]}
        for n in lab.nodes:
            embedded = {c["name"]: c["content"] for c in (by_label.get(n["name"]) or {}).get("configuration", [])}
            if lab.is_cisco(n):
                f = ROOT / "configs" / state / f"{n['name']}.cfg"
                if not f.is_file():
                    probs.append(f"configs/{state}/{n['name']}.cfg missing")
                    continue
                n_cfg += 1
                text = f.read_text(encoding="utf-8")
                lines = text.splitlines()
                if not lines or lines[-1] != "end":
                    probs.append(f"configs/{state}/{n['name']}.cfg: last line is not `end`")
                if f"hostname {n['name']}" not in lines:
                    probs.append(f"configs/{state}/{n['name']}.cfg: hostname {n['name']} missing")
                cfg_name = lab.plat(n)["config_files"][0]
                if embedded.get(cfg_name) != text:
                    probs.append(f"{build.CML_FILES[state]} {n['name']} {cfg_name} differs from configs/{state}/{n['name']}.cfg")
                names = {i["label"] for i in by_label[n["name"]]["interfaces"]}
                for line in lines:
                    if line.startswith("interface "):
                        ifname = line.split(" ", 1)[1]
                        parent = ifname.split(".")[0]
                        if not LOGICAL_IF.match(ifname) and parent not in names:
                            probs.append(f"configs/{state}/{n['name']}.cfg: {ifname} is not an interface of the CML node")
            else:
                d = ROOT / "configs" / state / n["name"]
                on_disk = {p.name: p.read_text(encoding="utf-8") for p in d.iterdir()} if d.is_dir() else {}
                if on_disk != embedded:
                    probs.append(f"{build.CML_FILES[state]} {n['name']}: embedded files differ from configs/{state}/{n['name']}/")
    a_probs, a_info = ansible_checks()
    probs += a_probs
    info = [f"{len(files)} generated configuration files scanned; {n_cfg} Cisco configs end with `end` and match "
            "the text embedded in both CML files"] + a_info
    return result(probs, info=info)


def ansible_checks():
    """ansible-playbook --syntax-check and ansible-lint (production profile) on every playbook."""
    pdir = ROOT / "ansible" / "playbooks"
    pbs = sorted(pdir.glob("*.yml")) if pdir.is_dir() else []
    if not pbs:
        return ["no playbook in ansible/playbooks (verify_golden.yml expected)"], []
    probs, info = [], []
    env = dict(os.environ, ANSIBLE_CONFIG=str(ROOT / "ansible" / "ansible.cfg"), ANSIBLE_NOCOLOR="1",
               ANSIBLE_DEPRECATION_WARNINGS="false", PYTHONWARNINGS="ignore")
    bindir = Path(sys.executable).parent
    tool = {t: str(bindir / t) if (bindir / t).exists() else t for t in ("ansible-playbook", "ansible-lint")}
    for pb in pbs:
        rel = pb.relative_to(ROOT)
        r = subprocess.run([tool["ansible-playbook"], "--syntax-check", str(rel)], cwd=ROOT,
                           capture_output=True, text=True, env=env, check=False)
        if r.returncode != 0:
            probs.append(f"{rel}: ansible-playbook --syntax-check failed: {(r.stderr or r.stdout).strip().splitlines()[-1:]}")
    r = subprocess.run([tool["ansible-lint"], "--profile", "production", "--offline", "--nocolor",
                        *[str(p.relative_to(ROOT / "ansible")) for p in pbs]],
                       cwd=ROOT / "ansible", capture_output=True, text=True, env=env, check=False)
    last = [x for x in (r.stdout + r.stderr).splitlines() if x.startswith(("Passed", "Failed"))]
    if r.returncode != 0:
        probs.append(f"ansible-lint --profile production: {last[-1] if last else 'exit ' + str(r.returncode)}")
        probs += [x for x in r.stdout.splitlines() if ":" in x and "playbooks/" in x][:10]
    info.append(f"Ansible: {len(pbs)} playbook(s) ({', '.join(p.name for p in pbs)}): ansible-playbook --syntax-check exit 0; "
                f"ansible-lint --profile production: {last[-1] if last else 'no summary'}")
    return probs, info


@gate("G40", "YAML", "Generated CML files: schema, keys, node definitions, labels and links follow REF-EXPORT and the inventory")
def g_cmlfiles(lab):
    digest = ref_digest()[0]
    docs = cml_docs()
    if all(d is None for d in docs.values()):
        return result([], na=True, info=["no CML files yet: run make build"])
    probs = []
    for state, doc in docs.items():
        rel = build.CML_FILES[state]
        if doc is None:
            probs.append(f"{rel} missing")
            continue
        if sorted(doc) != sorted(digest["top_keys"]):
            probs.append(f"{rel}: top-level keys {sorted(doc)} != REF-EXPORT {digest['top_keys']}")
        if sorted(doc["lab"]) != sorted(digest["lab_keys"]):
            probs.append(f"{rel}: lab keys differ from REF-EXPORT")
        if str(doc["lab"]["version"]) != str(digest["schema_version"]):
            probs.append(f"{rel}: schema {doc['lab']['version']} != REF-EXPORT {digest['schema_version']}")
        nodes = doc["nodes"]
        if len(nodes) != lab.limits["nodes_total"]:
            probs.append(f"{rel}: {len(nodes)} nodes")
        ids = [n["id"] for n in nodes]
        labels = [n["label"] for n in nodes]
        if len(set(ids)) != len(ids) or len(set(labels)) != len(labels):
            probs.append(f"{rel}: duplicate node id or label")
        ifmap = {}
        for n in nodes:
            if sorted(n) != sorted(digest["node_keys"]):
                probs.append(f"{rel} {n['label']}: node keys differ from REF-EXPORT")
            nd = digest["node_definitions"].get(n["node_definition"])
            if nd is None:
                probs.append(f"{rel} {n['label']}: node_definition {n['node_definition']} not in REF-EXPORT")
                continue
            if not isinstance(n["configuration"], list):
                probs.append(f"{rel} {n['label']}: configuration is not a list of files")
            ref_labels = {i["slot"]: i["label"] for i in nd["interfaces"]}
            loops = [i["label"] for i in n["interfaces"] if i["type"] == "loopback"]
            if loops != list(nd.get("loopbacks", [])):
                probs.append(f"{rel} {n['label']}: loopbacks {loops} != REF-EXPORT {nd.get('loopbacks')}")
            inv = lab.node.get(n["label"])
            for i in n["interfaces"]:
                if sorted(i) != sorted(digest["interface_keys"]) and i["type"] == "physical":
                    probs.append(f"{rel} {n['label']} {i['id']}: interface keys differ from REF-EXPORT")
                if i["type"] == "physical":
                    if i["slot"] in ref_labels and ref_labels[i["slot"]] != i["label"]:
                        probs.append(f"{rel} {n['label']} slot {i['slot']}: {i['label']} != REF-EXPORT {ref_labels[i['slot']]}")
                    if inv is not None and lab.label(inv, i["slot"]) != i["label"]:
                        probs.append(f"{rel} {n['label']} slot {i['slot']}: label does not follow the platform pattern")
                ifmap[(n["id"], i["id"])] = (n["label"], i)
        used = set()
        for ln in doc["links"]:
            for nk, ik in (("n1", "i1"), ("n2", "i2")):
                key = (ln[nk], ln[ik])
                if key not in ifmap:
                    probs.append(f"{rel} {ln['id']}: endpoint {key} does not exist")
                    continue
                if ifmap[key][1]["type"] != "physical":
                    probs.append(f"{rel} {ln['id']}: endpoint {key} is not a physical interface")
                if key in used:
                    probs.append(f"{rel} {ln['id']}: interface {key} used twice")
                used.add(key)
        if len(doc["links"]) != len(lab.links):
            probs.append(f"{rel}: {len(doc['links'])} links, inventory has {len(lab.links)}")
    return result(probs, info=[f"{len(docs)} CML files: schema {digest['schema_version']}, REF-EXPORT keys, "
                               f"{lab.limits['nodes_total']} nodes, {len(lab.links)} links, labels per REF-EXPORT and pattern"])


@gate("G41", "Configs", "Service files: carried unchanged by the CML files, consistent with the device configs, accepted by the real tools")
def g_services(lab):
    if not (ROOT / "services").is_dir() or not any((ROOT / "services").rglob("*.conf")):
        return result([], na=True, info=["no service files yet: run make build"])
    probs, info = servicecheck.check(lab, ROOT)
    return result(probs, info=info)


@gate("G30", "Configs", "yamllint clean (make lint)")
def g_yamllint(lab):
    dirs = [d for d in (".github", "ansible", "inventory", "cml", "configs", "services", "design") if (ROOT / d).exists()]
    cmd = [sys.executable, "-m", "yamllint", "--strict", "-c", ".yamllint", *dirs]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    out = (proc.stdout + proc.stderr).strip().splitlines()
    return result(out[:20] if proc.returncode else [], info=[f"yamllint --strict on {' '.join(dirs)}: exit {proc.returncode}"])


# =========================================================================== coverage
def read_csv(name):
    path = ROOT / "design" / name
    if not path.is_file():
        return None
    return list(csv.DictReader(path.open(encoding="utf-8")))


def split_ids(text):
    return [t for t in re.split(r"[\s;,]+", text or "") if t]


@gate("G31", "Coverage", "coverage-matrix.csv has all 52 leaf IDs, each with a hands-on task")
def g_matrix(lab):
    rows = read_csv("coverage-matrix.csv")
    mods = read_csv("modules.csv")
    if rows is None or mods is None:
        return result(["design/coverage-matrix.csv or design/modules.csv missing"])
    probs = []
    ids = [r["leaf_id"] for r in rows]
    if ids != lab.leaves:
        missing = sorted(set(lab.leaves) - set(ids))
        extra = sorted(set(ids) - set(lab.leaves))
        probs.append(f"leaf IDs differ from the blueprint order; missing {missing}, extra {extra}")
    mod_ids = {m["module_id"]: m for m in mods}
    for r in rows:
        if not r.get("hands_on_task", "").strip():
            probs.append(f"{r['leaf_id']}: no hands-on task")
        if r.get("practice_mode") not in PRACTICE_MODES:
            probs.append(f"{r['leaf_id']}: practice mode '{r.get('practice_mode')}' not in {sorted(PRACTICE_MODES)}")
        mlist = split_ids(r.get("modules"))
        if not mlist:
            probs.append(f"{r['leaf_id']}: no module")
        for m in mlist:
            if m not in mod_ids:
                probs.append(f"{r['leaf_id']}: unknown module {m}")
            elif r["leaf_id"] not in split_ids(mod_ids[m]["leaf_ids"]):
                probs.append(f"{r['leaf_id']}: module {m} does not list this leaf")
        for d in split_ids(r.get("devices")):
            if d not in lab.node:
                probs.append(f"{r['leaf_id']}: unknown device {d}")
    rows_by = {r["leaf_id"]: r for r in rows}
    for m in mods:
        for leaf in split_ids(m["leaf_ids"]):
            if leaf not in lab.leaf:
                probs.append(f"module {m['module_id']}: unknown leaf {leaf}")
            elif leaf in rows_by and m["module_id"] not in split_ids(rows_by[leaf].get("modules")):
                probs.append(f"{leaf}: module {m['module_id']} lists this leaf, the coverage row does not name it")
        for d in split_ids(m.get("devices")):
            if d not in lab.node:
                probs.append(f"module {m['module_id']}: unknown device {d}")
    return result(probs, info=[f"{len(rows)} leaf rows, {len(mods)} modules"])


@gate("G32", "Coverage", "At least two tickets for each objective in the spec §9 ticket list")
def g_tickets(lab):
    rows = read_csv("ticket-themes.csv")
    matrix = read_csv("coverage-matrix.csv") or []
    if rows is None:
        return result(["design/ticket-themes.csv missing"])
    probs, info = [], []
    ids = [r["ticket_id"] for r in rows]
    if ids != [f"T{k:02d}" for k in range(1, 41)]:
        probs.append("ticket IDs are not T01-T40 in order")
    for r in rows:
        k = int(r["ticket_id"][1:])
        want = "L1" if k <= 20 else ("L2" if k <= 34 else "L3")
        if r["level"] != want:
            probs.append(f"{r['ticket_id']}: level {r['level']}, brief S4 plans {want}")
        faults = int(r["faults"])
        if (want == "L1" and faults != 1) or (want == "L2" and faults != 2) or (want == "L3" and faults < 3):
            probs.append(f"{r['ticket_id']}: {faults} faults does not fit {want}")
        for leaf in split_ids(r["leaf_ids"]):
            if leaf not in lab.leaf:
                probs.append(f"{r['ticket_id']}: unknown leaf {leaf}")
        for d in split_ids(r["devices"]):
            if d not in lab.node:
                probs.append(f"{r['ticket_id']}: unknown device {d}")
    for obj in lab.bp["ticket_min2"]:
        hits = [r["ticket_id"] for r in rows if any(l == obj or l.startswith(obj + ".") for l in split_ids(r["leaf_ids"]))]
        info.append(f"{obj}: {len(hits)} ({' '.join(hits)})")
        if len(hits) < 2:
            probs.append(f"objective {obj}: only {len(hits)} ticket(s)")
    for m in matrix:
        for t in split_ids(m.get("ticket_themes")):
            if t not in ids:
                probs.append(f"matrix {m['leaf_id']}: unknown ticket {t}")
            else:
                tl = split_ids(next(r for r in rows if r["ticket_id"] == t)["leaf_ids"])
                if m["leaf_id"] not in tl:
                    probs.append(f"matrix {m['leaf_id']}: ticket {t} does not list this leaf")
    text = " ".join(r["title"] + " " + r["fault"] for r in rows).lower()
    if "option 82" not in text and "option-82" not in text:
        probs.append("no ticket covers the option-82 + DHCP snooping case (brief S4)")
    return result(probs, info=info)


@gate("G33", "Coverage", "Every leaf ID named by the inventory exists; every node names its leaf IDs")
def g_leafrefs(lab):
    probs = []
    used = set()
    for n in lab.nodes:
        for leaf in n.get("leaf_ids", []):
            used.add(leaf)
            if leaf not in lab.leaf:
                probs.append(f"{n['name']}: unknown leaf {leaf}")
        if not n.get("leaf_ids") and lab.kind(n) != "plumbing":
            probs.append(f"{n['name']}: no leaf IDs")
    for name, p in lab.port_profiles.items():
        for leaf in p.get("leaf_ids", []):
            used.add(leaf)
            if leaf not in lab.leaf:
                probs.append(f"port profile {name}: unknown leaf {leaf}")
    unused = [x for x in lab.leaves if x not in used]
    return result(probs, info=[f"{len(used)} of 52 leaves served by lab nodes; not tied to a node (AI-Ops and concept): "
                               f"{', '.join(unused) or 'none'}"])


# =========================================================================== determinism
def render_tmp(lab):
    d = Path(tempfile.mkdtemp(prefix="design-"))
    build.render_design(lab, d)
    return d


@gate("G34", "Determinism", "Two builds from inventory/lab.yml are byte-identical")
def g_det(lab):
    a, b = render_tmp(model.load()), render_tmp(model.load())
    probs = [f"design/{f} differs between builds" for f in build.DESIGN_FILES
             if (a / f).read_bytes() != (b / f).read_bytes()]
    la, lb = build.render_lab_files(model.load()), build.render_lab_files(model.load())
    probs += [f"{f} differs between builds" for f in la if la[f] != lb.get(f)]
    return result(probs, info=[f"{len(build.DESIGN_FILES)} design files and {len(la)} generated files (configs/, cml/, services/, ansible/, labs/) compared"])


@gate("G35", "Determinism", "A fresh build leaves no diff on generated paths")
def g_fresh(lab):
    a = render_tmp(model.load())
    probs = []
    for f in build.DESIGN_FILES:
        committed = ROOT / "design" / f
        if not committed.is_file():
            probs.append(f"design/{f} missing: run make design")
        elif committed.read_bytes() != (a / f).read_bytes():
            probs.append(f"design/{f} is stale or hand-edited: run make design")
    fresh = build.render_lab_files(model.load())
    for rel, text in fresh.items():
        path = ROOT / rel
        if not path.is_file():
            probs.append(f"{rel} missing: run make build")
        elif path.read_text(encoding="utf-8") != text:
            probs.append(f"{rel} is stale or hand-edited: run make build")
    for d in list(build.LAB_DIRS) + list(guides.SRC_DIRS) + list(startstates.STATE_DIRS) + [f"labs/{m['dir']}/start-state" for m in lab.data.get("modules", [])]:
        for p in sorted((ROOT / d).rglob("*")) if (ROOT / d).is_dir() else []:
            rel = str(p.relative_to(ROOT))
            if p.is_file() and rel not in fresh and not (d in guides.SRC_DIRS and p.suffix == ".png"):    # drawn by make docs, G53
                probs.append(f"{rel} is not generated by the current build: run make build")
    return result(probs, info=[f"design/ and the generated lab files ({len(fresh)} files: configs/, cml/, services/, ansible/, labs/) match a fresh build"])


# =========================================================================== lab states (S3-0)
ACL_REF = [re.compile(r"^ ip access-group (\S+) in$"), re.compile(r"^ access-class (\S+) in$"),
           re.compile(r"^ip nat inside source list (\S+) "), re.compile(r"^snmp-server community \S+ RO (\S+)$"),
           re.compile(r"^snmp-server group \S+ v3 \S+ access (\S+)$")]


def ios_refs(text):
    """Dangling references in one IOS configuration: passive interfaces, ACLs, port-channels."""
    lines = text.splitlines()
    ifaces = {ln.split(" ", 1)[1] for ln in lines if ln.startswith("interface ")}
    acls = {ln.split()[1] for ln in lines if ln.startswith("access-list ")}
    acls |= {ln.split()[3] for ln in lines if ln.startswith("ip access-list ")}
    probs = []
    for ln in lines:
        m = re.match(r"^ passive-interface (\S+)$", ln)
        if m and m.group(1) not in ifaces:
            probs.append(f"passive-interface {m.group(1)}: interface not configured")
        for rx in ACL_REF:
            m = rx.match(ln)
            if m and m.group(1) not in acls:
                probs.append(f"`{ln.strip()}`: ACL {m.group(1)} not defined")
        m = re.match(r"^ channel-group (\d+) mode ", ln)
        if m and f"Port-channel{m.group(1)}" not in ifaces:
            probs.append(f"channel-group {m.group(1)} without interface Port-channel{m.group(1)}")
        m = re.match(r"^ tunnel protection ipsec profile (\S+)$", ln)
        if m and f"crypto ipsec profile {m.group(1)}" not in lines:
            probs.append(f"ipsec profile {m.group(1)} not defined")
    return probs


@gate("G44", "Configs", "Lab states: module registry valid, start states and paste files consistent with golden, SFTP1 bundle and Ansible vars match labs/")
def g_lab_states(lab):
    if not lab.data.get("modules"):
        return result([], na=True, info=["no module registry in inventory/lab.yml yet (S3-0)"])
    probs, info = [], []
    try:
        reg = startstates.registry(lab, ROOT)
    except startstates.StateError as exc:
        return result([f"inventory modules: {exc}"])
    rows = startstates.module_rows(ROOT)
    s3_rows = {k for k, r in rows.items() if r["stage_wp"].startswith("S3")}
    ids = {m["id"] for m in reg}
    if s3_rows - ids:
        probs.append(f"{startstates.MODULES_CSV} Stage 3 modules missing from the inventory registry: {sorted(s3_rows - ids)}")
    dirs = [m["dir"] for m in reg]
    if len(set(dirs)) != len(dirs):
        probs.append("two modules share one labs/ directory")
    for m in reg:
        if not re.match(rf"^{re.escape(m['id'])}-[a-z0-9-]+$|^capstone$", m["dir"]):
            probs.append(f"{m['id']}: labs/{m['dir']} does not follow labs/<id>-<name>")
    env = build.jinja_env()
    try:
        files, meta = startstates.lab_files(lab, env, ROOT)
    except startstates.StateError as exc:
        return result([f"start states: {exc}"])
    pats = [re.compile(p) for p in lab.data["lab_states"]["replace_unsafe"]]
    n_start = n_paste = 0
    # every check below reads the committed files (G35 separately proves they equal a fresh build)
    ondisk = {}
    for rel in sorted(files):
        disk = ROOT / rel
        ondisk[rel] = disk.read_text(encoding="utf-8") if disk.is_file() else ""
        if not disk.is_file():
            probs.append(f"{rel} missing: run make build")
    files = ondisk
    for rel, text in sorted(files.items()):
        if not text:
            continue
        lines = text.splitlines()
        for k, line in enumerate(lines, start=1):
            if LEFTOVER.search(line):
                probs.append(f"{rel}:{k}: template leftover: {line.strip()[:80]}")
        if not rel.endswith(".cfg"):
            continue
        name = rel.rsplit("/", 1)[1][:-4]
        if lines[-1] != "end" or f"hostname {name}" not in lines:
            probs.append(f"{rel}: must end with `end` and carry hostname {name}")
        bad = [ln for ln in lines if any(p.search(ln) for p in pats)]
        if bad:
            probs.append(f"{rel}: replace-unsafe line {bad[0]!r}")
        probs += [f"{rel}: {p}" for p in ios_refs(text)]
    for name in startstates.managed(lab):
        gold = (ROOT / "configs" / "golden" / f"{name}.cfg").read_text(encoding="utf-8")
        mine = files.get(f"labs/golden/{name}.cfg", "")
        keep = [ln for ln in gold.splitlines() if not any(p.search(ln) for p in pats) and not ln.startswith("! ")]
        if keep != [ln for ln in mine.splitlines() if not ln.startswith("! ")]:
            probs.append(f"labs/golden/{name}.cfg is not configs/golden/{name}.cfg minus the replace-unsafe lines")
    for mid, mm in meta["modules"].items():
        m = mm["module"]
        for dev, e in mm["devices"].items():
            if not e["features"]:
                continue
            n_start += 1
            g = files[f"labs/golden/{dev}.cfg"]
            st = files[f"labs/{m['dir']}/start-state/{dev}.cfg"]
            paste = files[f"labs/{m['dir']}/start-state/{dev}.paste.txt"].splitlines()
            if "configure terminal" not in paste or paste[-1:] != ["end"]:
                probs.append(f"labs/{m['dir']}/start-state/{dev}.paste.txt: no `configure terminal` ... `end` block")
                continue
            body = paste[paste.index("configure terminal") + 1:-1]
            n_paste += 1
            if startstates.canon(startstates.simulate(g, body)) != startstates.canon(startstates.tree(st)):
                probs.append(f"labs/{m['dir']}/start-state/{dev}.paste.txt does not turn golden into the start state")
            node_ifs = {lab.label(lab.node[dev], i["slot"]) for i in lab.node[dev].get("interfaces", [])}
            node_ifs |= {lab.label(lab.node[dev], s) for s in range(devices_slots(lab, lab.node[dev]))}
            for ln in st.splitlines():
                if ln.startswith("interface "):
                    ifn = ln.split(" ", 1)[1]
                    if not LOGICAL_IF.match(ifn) and ifn.split(".")[0] not in node_ifs:
                        probs.append(f"labs/{m['dir']}/start-state/{dev}.cfg: {ifn} is not an interface of the node")
        if m["status"] == "ready":
            for f in ("README.md", "verify.md", "solution.md"):
                if not (ROOT / "labs" / m["dir"] / f).is_file():
                    probs.append(f"{mid} is ready but labs/{m['dir']}/{f} is missing")
            if not (m["verify"]["areas"] or m["verify"]["probes"] or m["checks"]):
                probs.append(f"{mid} is ready but module_verify has no check for it")
    known = {f"labs/{d}/start-state" for d in dirs}
    for p in sorted((ROOT / "labs").glob("*/start-state")):
        rel = str(p.relative_to(ROOT))
        if rel not in known:
            probs.append(f"{rel}: not a start-state directory of a registered module (renamed module? run make build)")
    # SFTP1 bundle == labs/ files; Ansible vars == meta
    ls = lab.data["lab_states"]
    want = {f"golden/{n}.cfg": files[f"labs/golden/{n}.cfg"] for n in startstates.managed(lab)}
    for mid, mm in meta["modules"].items():
        for dev, e in mm["devices"].items():
            if e["features"]:
                want[e["path"]] = files[f"labs/{mm['module']['dir']}/start-state/{dev}.cfg"]
    for state in build.STATES:
        ud = yaml.safe_load((ROOT / "configs" / state / ls["file_server"] / "user-data").read_text(encoding="utf-8"))
        blob = [w for w in ud.get("write_files", []) if w["path"].endswith("/" + ls["bundle"])]
        if len(blob) != 1:
            probs.append(f"configs/{state}/{ls['file_server']}/user-data does not carry {ls['bundle']}")
            continue
        import base64
        got = startstates.bundle_members(base64.b64decode(blob[0]["content"]))
        if got != want:
            diff = sorted(set(got) ^ set(want)) or sorted(k for k in want if got.get(k) != want[k])
            probs.append(f"{ls['file_server']} bundle ({state}) differs from labs/: {diff[:5]}")
    vars_doc = yaml.safe_load((ROOT / startstates.VARS).read_text(encoding="utf-8")) or {}
    for name, g in (vars_doc.get("lab_states_golden") or {}).items():
        if g["bytes"] != len(want.get(g["path"], "").encode("utf-8")):
            probs.append(f"{startstates.VARS}: size of {g['path']} differs from the bundle")
    for mid, mv in (vars_doc.get("lab_modules") or {}).items():
        for dev, e in mv["devices"].items():
            if e["bytes"] != len(want.get(e["path"], "").encode("utf-8")):
                probs.append(f"{startstates.VARS}: {mid} {dev} size differs from the bundle")
    inv_hosts = {h["name"] for h in services.ansible_hosts(lab)[0]}
    for name in startstates.managed(lab):
        if name not in inv_hosts:
            probs.append(f"{name} is managed by module_start but not an Ansible inventory host")
    draft = sum(1 for m in reg if m["status"] != "ready")
    info.append(f"{len(reg)} modules registered ({draft} draft); {len(startstates.managed(lab))} managed devices; "
                f"{n_start} start-state files and {n_paste} paste files checked against golden; "
                f"bundle {len(want)} files in both {ls['file_server']} configurations")
    return result(probs, info=info)


def devices_slots(lab, node):
    import devices
    return devices.device_slots(lab, node)


# =========================================================================== hygiene
def repo_files():
    try:
        out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True,
                             text=True, check=True).stdout.split("\n")
        files = [ROOT / f for f in out if f]
    except (OSError, subprocess.CalledProcessError):
        files = [p for p in ROOT.rglob("*") if p.is_file() and ".git" not in p.parts]
    return sorted(f for f in files if f.is_file())


def text_of(path):
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:4096]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


TOKEN_PATTERNS = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"\b(ghp|gho|ghs|ghu)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}")),
    ("AWS key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("API key", re.compile(r"\bsk-[A-Za-z0-9]{24,}")),
]


@gate("G36", "Hygiene", "No real secrets: only the documented LabOnly- credential set")
def g_secrets(lab):
    probs = []
    n = 0

    def walk(d, path):
        nonlocal n
        if isinstance(d, dict):
            for k, v in d.items():
                if isinstance(v, str) and SECRET_KEYS.search(str(k)):
                    n += 1
                    if not v.startswith("LabOnly-"):
                        probs.append(f"inventory {path}.{k}: secret does not use the LabOnly- prefix")
                walk(v, f"{path}.{k}")
        elif isinstance(d, list):
            for idx, v in enumerate(d):
                walk(v, f"{path}[{idx}]")
    walk(lab.data["credentials"], "credentials")
    others = {k: v for k, v in lab.data.items() if k != "credentials"}
    walk(others, "lab")
    for f in repo_files():
        t = text_of(f)
        if t is None:
            continue
        for label, rx in TOKEN_PATTERNS:
            if rx.search(t):
                probs.append(f"{f.relative_to(ROOT)}: looks like a {label}")
    return result(probs, info=[f"{n} credential values, all LabOnly-; {len(repo_files())} files scanned for keys and tokens"])


def special_block(m):
    """True for a whole block in CIDR form that is not global address space (IANA special-purpose registry). Only sanitize.py
    may name such blocks (S4-5): it must recognise them in output that is not from this lab."""
    try:
        net = ipaddress.ip_network(f"{m.group(1)}/{m.group(2)}") if m.group(2) else None
    except ValueError:
        return False
    return net is not None and net.prefixlen <= 16 and not net.is_global


@gate("G37", "Hygiene", "No public addresses outside the documentation ranges (whole repository)")
def g_public(lab):
    probs = []
    blocks = [ipaddress.ip_network(b) for s in lab.sites.values() for b in s["ipv4"] if ipaddress.ip_network(b).subnet_of(TEN)]
    n = 0
    for f in repo_files():
        if f.suffix in (".svg",):
            continue
        if f.parent.name == "reports" and f.name.startswith("validation-stage"):
            continue  # gate reports written by this script quote the findings of the previous run
        t = text_of(f)
        if t is None:
            continue
        for m in IPV4_RE.finditer(t):
            try:
                ip = ipaddress.ip_address(m.group(1))
            except ValueError:
                continue
            if VERSION_CTX.search(t[max(0, m.start() - 24):m.start()]):
                continue
            if f == ROOT / "ai-ops" / "sanitize.py" and special_block(m):
                continue
            n += 1
            if ip.is_private and ip in TEN:
                if not classify_v4(ip, blocks):
                    probs.append(f"{f.relative_to(ROOT)}: {ip} is private but outside the lab plan")
            elif not classify_v4(ip, blocks) and not ip.is_loopback and not ip.is_multicast:
                probs.append(f"{f.relative_to(ROOT)}: {ip} outside the documentation ranges")
    return result(probs, info=[f"{n} IPv4 literals in tracked files (version strings such as 'LibreOffice 24.2.7.2' skipped)"])


@gate("G38", "Hygiene", "No third-party or Cisco files in the repository")
def g_thirdparty(lab):
    bad_ext = {".pkt", ".pka", ".pcap", ".pcapng", ".qcow2", ".iso", ".bin", ".img", ".ova", ".vmdk", ".image"}
    probs = []
    for f in repo_files():
        rel = str(f.relative_to(ROOT))
        if f.suffix.lower() in bad_ext or re.match(r".*200-301.*\.pdf$", rel, re.I) or f.name in ("REF-EXPORT.yaml", "node_definitions.json"):
            probs.append(f"{rel}: must not be committed")
    return result(probs, info=["no images, captures, Packet Tracer files, exam PDF or owner exports"])


# =========================================================================== docs
def node_regex(lab):
    stems = sorted({re.sub(r"\d+$", "", n) for n in lab.node}, key=len, reverse=True)
    return re.compile(r"(?<![\w-])((?:%s)\d+)(?![\w])" % "|".join(re.escape(s) for s in stems if s))


def plan_refs(lab):
    """(known addresses, known prefixes) of the plan: interface addresses, VIPs, NAT globals, gateways, pools, ACLs."""
    known = set()
    for i in lab.all_l3():
        for ipi in (i.ipv4, i.ipv6):
            if ipi is not None:
                known.add(str(ipi.ip))
    known |= {v[3] for v in lab.vips()}
    known |= set(lab.nat_globals())
    prefixes = set()
    for s in lab.subnets:
        for net in (s.net4, s.net6):
            if net is not None:
                prefixes.add(net)
        for gw in (s.gw4, s.gw6):
            if gw:
                known.add(str(ipaddress.ip_address(gw)))
    for site in lab.sites.values():
        prefixes |= {ipaddress.ip_network(b) for b in site["ipv4"] + site["ipv6"]}
    for n in lab.nodes:
        for r in n.get("static_routes", []):
            prefixes.add(ipaddress.ip_network(r["prefix"]))
    prefixes |= {ipaddress.ip_network(x) for x in lab.data["oob"]["lab_routes_via_lab_nic"]}
    prefixes |= {ipaddress.ip_network(z["network"]) for z in lab.data["dns"]["internal"]["reverse_zones"]}
    for _, p, net, avail in dhcp_pools(lab):
        known |= {str(x) for x in (min(avail), max(avail))} if avail else set()
        for e in p.get("exclude", []):
            a, b = model.parse_range(e)
            known |= {str(a), str(b)}
    for key, a in lab.acls.items():
        for e in a["entries"]:
            for t in e.split():
                if IPV4_RE.fullmatch(t):
                    known.add(t)
    return known, prefixes


def address_problems(rel, text, known, prefixes):
    """(problems, references) for every IPv4 literal of a document that is not in the plan."""
    probs, nref = [], 0
    for m in IPV4_RE.finditer(text):
        ip = m.group(1)
        if ip.startswith(("0.", "255.")):
            continue
        nref += 1
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            probs.append(f"{rel}: {ip} is not a valid IPv4 address")
            continue
        if m.group(2):
            try:
                net = ipaddress.ip_network(f"{ip}/{m.group(2)}", strict=False)
            except ValueError:
                continue
            if net not in prefixes and ip not in known:
                probs.append(f"{rel}: prefix {ip}/{m.group(2)} not in the plan")
        elif ip not in known and not any(p.network_address == ipaddress.ip_address(ip) for p in prefixes if p.version == 4):
            probs.append(f"{rel}: address {ip} not in the inventory")
    return probs, nref


@gate("G39", "Docs", "Every device and address shown in the design docs exists in the inventory")
def g_docs(lab):
    probs = []
    known, prefixes = plan_refs(lab)
    known = set(known) | CAPTURE_MULTICAST     # protocol groups the capture rows of feature-support.md name (D-247)
    rx = node_regex(lab)
    docs = [p for p in sorted((ROOT / "design").glob("*.md"))] + [ROOT / "HANDOFF.md"]
    nref = 0
    for path in docs:
        t = text_of(path) or ""
        for m in rx.finditer(t):
            nref += 1
            if m.group(1) not in lab.node:
                probs.append(f"{path.relative_to(ROOT)}: unknown device {m.group(1)}")
        p2, n2 = address_problems(path.relative_to(ROOT), t, known, prefixes)
        probs += p2
        nref += n2
    return result(sorted(set(probs)), info=[f"{nref} device and address references in {len(docs)} documents; "
                                            "commands, interfaces and the boot guide: G42"])


# =========================================================================== docs and verification (S2-3)
# A command shown in docs/IMPORT-AND-BOOT.md or run by verify_golden.yml needs this line in the device's golden config.
COMMAND_FEATURES = [
    (r"^show ip interface brief$", None),
    (r"^show ip route 0\.0\.0\.0$", None),
    (r"^ping [a-z.]+( source \S+)?$", None),
    (r"^show ipv6 ospf neighbor$", r"^ipv6 router ospf "),
    (r"^show ip ospf (neighbor|interface \S+)$", r"^router ospf "),
    (r"^show standby$", r"^ standby \d+ (ip|ipv6) "),
    (r"^show vrrp$", r"^ vrrp \d+ address-family "),
    (r"^show etherchannel summary$", r"^ channel-group \d+ mode "),
    (r"^show interfaces trunk$", r"^ switchport mode trunk$"),
    (r"^show spanning-tree vlan (?P<vlan>\d+)$", r"^spanning-tree vlan .*priority "),
    (r"^show ip dhcp pool (?P<pool>\S+)$", r"^ip dhcp pool {pool}$"),
    (r"^show ip dhcp snooping binding$", r"^ip dhcp snooping$"),
    (r"^show ip nat translations$", r"^ip nat inside source "),
    (r"^test aaa group (?P<group>\S+) \S+ \S+ legacy$", r"^aaa group server (tacacs\+|radius) {group}$"),
    (r"^show logging$", r"^logging host "),
    (r"^send log 5 .+$", r"^logging host "),
    (r"^show ap (summary|tag summary)$", r"^wireless "),
    # S7-1 (D-311): the 9800-CL certificate is made in privileged EXEC mode after the first boot (boot guide 5.3)
    (r"^show wireless management trustpoint$", r"^wireless management interface "),
    (r"^wireless config vwlc-ssc key-size \d+ signature-algo sha256 password 0 \S+$", r"^wireless management interface "),
    (r"^show wlan summary$", r"^wlan "),
    (r"^configure terminal$", None),
    (r"^end$", None),
    (r"^ap <.*>$", r"^wireless tag policy "),
    (r"^policy-tag (?P<tag>\S+)$", r"^wireless tag policy {tag}$"),
]
IFNAME_RE = re.compile(r"(?<![\w/-])((?:GigabitEthernet|Ethernet|Port-channel|Vlan|Loopback|Tunnel)\d+(?:/\d+)?(?:\.\d+)?)(?![\w/])")
SHORT_RE = re.compile(r"(?<![\w/-])((?:Et|Gi|Po)\d+(?:/\d+)?)(?=\(|\s|,|$)")
PROMPT_RE = re.compile(r"^(?P<dev>[A-Z][A-Z0-9-]*)(?:\((?:config[^)]*)\))?# (?P<cmd>.+)$")
SHELL_RE = re.compile(r"^\S+@\S+:\S*\$ (?P<cmd>.+)$")


def golden_cfg(name):
    p = ROOT / "configs" / "golden" / f"{name}.cfg"
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def cfg_ifnames(text):
    return {line.split(" ", 1)[1] for line in text.splitlines() if line.startswith("interface ")}


def expand_if(name):
    for short, full in (("Et", "Ethernet"), ("Gi", "GigabitEthernet"), ("Po", "Port-channel")):
        if name.startswith(short) and not name.startswith(full):
            return full + name[len(short):]
    return name


def command_problem(dev, cmd, cfg):
    """None when the command fits the device's golden config, else the problem text."""
    for rx, need in COMMAND_FEATURES:
        m = re.match(rx, cmd)
        if not m:
            continue
        if need is None:
            return None
        need = need.format(**{k: re.escape(v) for k, v in m.groupdict().items()})
        if not re.search(need, cfg, re.M):
            return f"{dev}: `{cmd}` but the golden config has no line matching {need}"
        if m.groupdict().get("vlan") and not re.search(rf"^spanning-tree vlan \S*\b{m['vlan']}\b", cfg, re.M):
            return f"{dev}: `{cmd}` but VLAN {m['vlan']} has no spanning-tree priority"
        return None
    return f"{dev}: `{cmd}` is not a known verification command (COMMAND_FEATURES)"


@gate("G42", "Docs", "IMPORT-AND-BOOT.md: every device, interface, address and command shown exists in the generated configs; output is SAMPLE")
def g_bootdoc(lab):
    path = ROOT / golden.BOOT_DOC
    if not path.is_file():
        return result([f"{golden.BOOT_DOC} missing: run make build"])
    text = path.read_text(encoding="utf-8")
    rel = golden.BOOT_DOC
    probs = []
    known, prefixes = plan_refs(lab)
    p2, n_addr = address_problems(rel, text, known, prefixes)
    probs += p2
    n_dev = 0
    for m in node_regex(lab).finditer(text):
        n_dev += 1
        if m.group(1) not in lab.node:
            probs.append(f"{rel}: unknown device {m.group(1)}")
    for m in re.finditer(r"\(blueprint ([^)]+)\)", text):
        for leaf in m.group(1).split():
            if leaf not in lab.leaf:
                probs.append(f"{rel}: unknown blueprint leaf {leaf}")
    all_ifs = set()
    for n in lab.nodes:
        if lab.is_cisco(n):
            all_ifs |= cfg_ifnames(golden_cfg(n["name"]))
    # sections "On **DEV**:" give the device context of the code blocks that follow
    blocks = re.findall(r"(?ms)^(.*?)```text\n(.*?)```", text)
    n_cmd = n_if = n_sample = 0
    current = None
    prev_text = ""
    for before, body in blocks:
        on = re.findall(r"On \*\*([A-Z0-9-]+)\*\*", before)
        if on:
            current = on[-1]
        lines = [x for x in body.splitlines() if x.strip()]
        is_cmd = bool(lines) and all(PROMPT_RE.match(x) or SHELL_RE.match(x) for x in lines)
        if not is_cmd:
            n_sample += 1
            lead = [x for x in (prev_text + before).splitlines() if x.strip()]
            if not lead or "SAMPLE" not in lead[-1]:
                probs.append(f"{rel}: output block without a SAMPLE label: {lines[0][:60] if lines else '(empty)'}")
        prev_text = before
        for line in lines:
            m = PROMPT_RE.match(line)
            if not m:
                continue
            dev, cmd = m["dev"], m["cmd"]
            n_cmd += 1
            if dev not in lab.node or not lab.is_cisco(lab.node[dev]):
                probs.append(f"{rel}: prompt of unknown Cisco device {dev}")
                continue
            cfg = golden_cfg(dev)
            prob = command_problem(dev, cmd, cfg)
            if prob:
                probs.append(f"{rel}: {prob}")
            for im in IFNAME_RE.finditer(cmd):
                n_if += 1
                if im.group(1) not in cfg_ifnames(cfg):
                    probs.append(f"{rel}: {dev} has no interface {im.group(1)}")
        if current and current in lab.node and lab.is_cisco(lab.node[current]) and not is_cmd:
            ifs = cfg_ifnames(golden_cfg(current))
            for rx in (IFNAME_RE, SHORT_RE):
                for im in rx.finditer(body):
                    n_if += 1
                    name = expand_if(im.group(1))
                    if name not in ifs:
                        probs.append(f"{rel}: SAMPLE output of {current} names {im.group(1)}, not an interface of {current}")
    for im in IFNAME_RE.finditer(re.sub(r"(?ms)```text.*?```", "", text)):
        n_if += 1
        if im.group(1) not in all_ifs:
            probs.append(f"{rel}: interface {im.group(1)} is in no generated config")
    return result(sorted(set(probs)), info=[
        f"{n_dev} device and {n_addr} address references, {n_cmd} device commands (each matches a feature in the device's "
        f"golden config), {n_if} interface references, {n_sample} output blocks all labelled SAMPLE"])


def load_plugin():
    spec = importlib.util.spec_from_file_location("golden_filters", ROOT / "ansible" / "playbooks" / "filter_plugins" / "golden.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@gate("G43", "Configs", "verify_golden: checks cover every device feature and service, regexes match their SAMPLE output, commands fit the configs")
def g_verify(lab):
    probs = []
    exp, samples = golden.build(lab)
    plugin = load_plugin()
    devs = exp["golden_devices"]
    # 1. regexes compile and every id is unique
    checks = [c for d in devs.values() for c in d["checks"]] + exp["golden_probes"] + exp["golden_syslog_checks"]
    ids = [c["id"] for c in checks]
    if len(ids) != len(set(ids)):
        probs.append("duplicate check ids")
    for c in checks:
        for w in c.get("want", []) + c.get("absent", []):
            try:
                re.compile(w["re"].replace(golden.RUN, "X"))
            except re.error as exc:
                probs.append(f"{c['id']}: regex does not compile: {exc}")
    # 2. positive self-test: every check PASSes on its SAMPLE output (the plugin of the playbook evaluates it)
    run = "SAMPLE"
    for dev, d in devs.items():
        outs = {cmd.replace(golden.RUN, run): samples["devices"].get((dev, cmd), "") for cmd in d["commands"]}
        for r in plugin.golden_eval(d["checks"], outs, run, dev):
            if r["result"] != "PASS":
                probs.append(f"{r['id']}: does not PASS on its SAMPLE output ({r['detail']})")
        # 3. negative self-test: without its own fragment every check that has one FAILs (or WARNs)
        for c in d["checks"]:
            frag = samples["by_check"].get(c["id"], "")
            if not frag.strip():
                continue
            parts = [f for f in samples["fragments"][(dev, c["cmd"])] if f != frag]
            outs2 = dict(outs, **{c["cmd"].replace(golden.RUN, run): golden.sample_text(c["cmd"], parts) if parts else ""})
            if plugin.golden_eval([c], outs2, run, dev)[0]["result"] == "PASS":
                probs.append(f"{c['id']}: still PASSes without its SAMPLE line (regex too loose)")
    for r in plugin.golden_eval(exp["golden_probes"], samples["probes"], run):
        if r["result"] != "PASS":
            probs.append(f"{r['id']}: does not PASS on its SAMPLE output ({r['detail']})")
    for r in plugin.golden_eval(exp["golden_probes"], {p["id"]: "" for p in exp["golden_probes"]}, run):
        if r["result"] == "PASS":
            probs.append(f"{r['id']}: PASSes on empty output")
    relay = samples["syslog"].replace(golden.RUN, run)
    for r in plugin.golden_eval(exp["golden_syslog_checks"], {"syslog-relay": relay}, run):
        if r["result"] != "PASS":
            probs.append(f"{r['id']}: does not PASS on its SAMPLE output ({r['detail']})")
    # 4. commands fit the device configs; interfaces named in commands exist
    n_cmd = 0
    for dev, d in devs.items():
        cfg = golden_cfg(dev)
        for cmd in d["commands"]:
            n_cmd += 1
            prob = command_problem(dev, cmd.replace(golden.RUN, run), cfg)
            if prob:
                probs.append(prob)
            for im in IFNAME_RE.finditer(cmd):
                if im.group(1) not in cfg_ifnames(cfg):
                    probs.append(f"{dev}: `{cmd}` names {im.group(1)}, not in its golden config")
    # 5. coverage against the inventory
    area = {k: [c for c in checks if c["area"] == v] for k, v in golden.AREAS.items()}
    def covered(key, needle):
        return any(needle in c["text"] or needle in c["id"] for c in area[key])
    for n in lab.nodes:
        name = n["name"]
        if n.get("ospf") and not any(c["id"].startswith(f"{name}-ospf-") for c in area["ospf"]):
            probs.append(f"{name}: OSPF router without a neighbour check")
        for pc in n.get("port_channels", []):
            if not covered("lacp", f"Port-channel{pc['id']} ") or not any(c["id"].startswith(f"{name}-lacp") for c in area["lacp"]):
                probs.append(f"{name}: Port-channel{pc['id']} without a check")
        for st in (n.get("nat") or {}).get("static", []):
            if not covered("nat", st["outside"]):
                probs.append(f"{name}: static NAT {st['outside']} without a check")
        aaa = n.get("profiles", {}).get("aaa")
        if aaa in ("hq-tacacs", "branch-radius") and not any(c["id"].startswith(f"{name}-aaa") for c in area["aaa"]):
            probs.append(f"{name}: AAA client without a login check")
        sp = n.get("profiles", {}).get("syslog")
        if sp and lab.profiles["syslog"].get(sp, {}).get("host") and not covered("syslog", f"from {name} "):
            probs.append(f"{name}: syslog sender without an arrival check")
        if name in devs and not any(c["id"].startswith(f"{name}-inet-") for c in area["inet"]):
            probs.append(f"{name}: no check of its real Internet access")
        if n.get("services") and n["name"] not in " ".join(c["id"] + " " + c["text"] for c in area["svc"] + area["dns"] + area["reach"] + area["aaa"]):
            probs.append(f"{name}: service node ({', '.join(n['services'])}) without a health check")
        if not lab.is_cisco(n) and golden.first_v4(n) and name != "ANSIBLE1" and not covered("reach", f"{name} ("):
            probs.append(f"{name}: statically addressed node without a reachability check")
    for i in lab.all_l3():
        if i.fhrp and not covered("fhrp", f"{i.name} group {i.fhrp['group']}"):
            probs.append(f"{i.node} {i.name}: FHRP group without a check")
    for z in services.zone_data(lab)[:1]:
        for owner, rtype, data in z["records"]:
            name = z["name"] if owner == "@" else f"{owner}.{z['name']}"
            if not covered("dns", f"{name} {rtype} {data}"):
                probs.append(f"DNS {name} {rtype}: no lookup check")
    counts = golden.summary(exp)
    return result(sorted(set(probs)), info=[
        f"{len(checks)} checks ({sum(len(d['checks']) for d in devs.values())} on {len(devs)} devices, {len(exp['golden_probes'])} "
        f"probes, {len(exp['golden_syslog_checks'])} syslog arrivals); every check PASSes on its SAMPLE output and FAILs without it",
        f"{n_cmd} device commands match a feature of the device's golden config",
        "; ".join(f"{a}: {d + p}" for a, (d, p) in counts.items())])


# =========================================================================== practice modules (S3-1)
# Commands the module documents may show, with the golden-config line each one needs (None: no feature needed;
# interfaces named in a command must exist on the device). Extends COMMAND_FEATURES.
MODULE_COMMANDS = [
    # S3-2: any Rapid PVST+ switch (COMMAND_FEATURES asks for a priority line: verify_golden reads root bridges only)
    (r"^show spanning-tree vlan \d+$", r"^spanning-tree mode rapid-pvst$"),
] + COMMAND_FEATURES + [
    (r"^show interfaces \S+$", None),
    (r"^show interfaces status$", r"^ switchport mode "),
    (r"^clear counters \S+$", None),
    (r"^show cdp neighbors$", None),
    (r"^ping \S+( repeat \d+)?( size \d+)?$", None),
    (r"^traceroute \S+$", None),
    (r"^show ip interface \S+$", None),
    (r"^show ipv6 interface \S+$", r"^ipv6 unicast-routing$"),
    (r"^show ip route \d+\.\d+\.\d+\.\d+$", None),
    (r"^show ip route static$", r"^ip route "),
    (r"^show running-config \| include default-gateway$", r"^ip default-gateway "),
    (r"^show logging \| include \S+$", r"^logging buffered "),
    (r"^clear logging$", None),
    (r"^show standby brief$", r"^ standby \d+ (ip|ipv6) "),
    (r"^show ipv6 ospf interface brief$", r"^ipv6 router ospf "),
    (r"^show ip dhcp binding$", r"^ip dhcp pool "),
    (r"^show mac address-table interface \S+$", r"^ switchport "),
    (r"^show wireless tag policy detailed (?P<tag>\S+)$", r"^wireless tag policy {tag}$"),
    # S3-2 Domain 2 modules (D-189)
    (r"^show interfaces \S+ switchport$", r"^ switchport mode "),
    (r"^show interfaces description$", None),
    (r"^show interfaces \S+ etherchannel$", r"^ channel-group \d+ mode "),
    (r"^show lacp neighbor$", r"^ channel-group \d+ mode "),
    (r"^show spanning-tree interface \S+ detail$", r"^spanning-tree mode rapid-pvst$"),
    (r"^show spanning-tree summary$", r"^spanning-tree mode rapid-pvst$"),
    (r"^show cdp neighbors( \S+)? detail$", None),
    (r"^show lldp neighbors( detail)?$", r"^lldp run$"),
    (r"^show vlan brief$", r"^vlan \d+$"),
    (r"^show ip arp$", None),
    (r"^show mac address-table dynamic vlan \d+$", r"^ switchport "),
    (r"^ping \S+ source \S+( repeat \d+)?( size \d+)?( df-bit)?$", None),
    (r"^traceroute \S+ source \S+$", None),
    (r"^show errdisable recovery$", r"^errdisable recovery cause "),
    # S3-3 Domain 3 modules (D-193)
    (r"^show ip route$", None),
    (r"^show ip route ospf$", r"^router ospf "),
    (r"^show ipv6 route$", r"^ipv6 unicast-routing$"),
    (r"^show ipv6 route static$", r"^ipv6 route "),
    (r"^show ipv6 route ospf$", r"^ipv6 router ospf "),
    (r"^show ipv6 route [0-9A-Fa-f:]+(/\d+)?$", r"^ipv6 unicast-routing$"),
    (r"^show running-config \| include route$", r"^(ip|ipv6) route "),
    (r"^show ip protocols$", r"^router ospf "),
    (r"^show ip ospf$", r"^router ospf "),
    (r"^show ip ospf interface brief$", r"^router ospf "),
    (r"^show ip ospf database$", r"^router ospf "),
    (r"^show ipv6 ospf$", r"^ipv6 router ospf "),
    (r"^show ipv6 ospf interface \S+$", r"^ipv6 router ospf "),
    (r"^show vrrp brief$", r"^ vrrp \d+ address-family "),
    (r"^show standby (?P<itf>(Vlan|Ethernet)\S+)$", r"^ standby \d+ (ip|ipv6) "),
    # S3-4 Domain 4 modules (D-200)
    (r"^show running-config \| include \S+( \S+)?$", None),
    (r"^show aaa servers$", r"^aaa new-model$"),
    (r"^show tacacs$", r"^tacacs server "),
    (r"^show users$", None),
    (r"^show ip ssh$", r"^ip ssh version 2$"),
    (r"^dir (unix|flash|bootflash):$", None),
    (r"^show file systems$", None),   # S5-2: the playbooks read it (labstate.py)
    (r"^copy (running-config|startup-config|scp:|sftp:|unix:\S+) (scp:|sftp:|unix:\S+)$", None),
    (r"^show ip nat statistics$", r"^ip nat inside source "),
    (r"^clear ip nat translation \*$", r"^ip nat inside source "),
    (r"^show crypto ikev2 sa( detailed)?$", r"^crypto ikev2 profile "),
    (r"^show crypto ipsec sa$", r"^crypto ipsec profile "),
    (r"^show (ip )?access-lists( \S+)?$", r"^(access-list |ip access-list )"),
    (r"^show ip dhcp snooping$", r"^ip dhcp snooping$"),
    (r"^show ip arp inspection (vlan \d+|statistics)$", r"^ip arp inspection vlan "),
    (r"^show port-security( interface \S+| address)?$", r"^ switchport port-security$"),
    (r"^show storm-control( \S+)?$", r"^ storm-control broadcast "),
    (r"^show ipv6 nd raguard policy (?P<pol>\S+)$", r"^ipv6 nd raguard policy {pol}$"),
    (r"^show interfaces status err-disabled$", r"^ switchport mode "),
    # S3-5 Domain 5 modules (D-205)
    (r"^show snmp( user| group| community)?$", r"^snmp-server "),
    (r"^send log [0-7] .+$", r"^logging host "),
    # S4-1 tickets (D-222): evidence commands and the EXEC trigger steps of the fault injections
    (r"^show running-config interface \S+$", None),
    (r"^show ipv6 interface \S+ prefix$", r"^ipv6 unicast-routing$"),
    (r"^show ip route connected$", None),
    (r"^show ip arp \S+$", None),
    (r"^clear ip arp \S+$", None),
    (r"^clear ip ospf process$", r"^router ospf "),
    (r"^clear ip dhcp binding \*$", r"^ip dhcp pool "),
    (r"^show ip dhcp conflict$", r"^ip dhcp pool "),
    (r"^show dhcp lease$", r"^ ip address dhcp$"),
    (r"^show lldp$", r"^lldp run$"),
    (r"^show mac address-table address \S+$", r"^ switchport "),
    # S4-2 tickets (D-229): evidence commands and the steps before and after the T21-T40 faults
    (r"^clear port-security sticky interface \S+$", r"^ switchport port-security mac-address sticky$"),
    (r"^show ip arp inspection interfaces( \S+)?$", r"^ip arp inspection vlan "),
    (r"^clear ipv6 ospf process$", r"^ipv6 router ospf "),
    (r"^show ipv6 ospf neighbor detail$", r"^ipv6 router ospf "),
    (r"^show ip dhcp snooping statistics$", r"^ip dhcp snooping$"),
    # S4-4 Ansible exercises (D-251): evidence sets, copies with a URL and the rollback from a backup
    (r"^show (version|clock)$", None),
    (r"^copy scp://[a-z]+@[0-9.]+/\S+ unix:\S+$", None),
    (r"^show archive config differences unix:\S+ system:running-config$", None),
    (r"^configure replace unix:\S+ force$", None),
    (r"^(dir|delete /force) unix:\S+$", None),
]
LINUX_PROMPT = re.compile(r"^(?:(?P<user>[a-z][\w-]*)@)?(?P<host>[A-Z][A-Z0-9-]*):(?P<path>~\S*|/\S*)[#$] (?P<cmd>.+)$")
LINUX_COMMANDS = {"ip", "ping", "traceroute", "cat", "nslookup", "dig", "wget", "udhcpc", "uname", "ps", "bridge",
                  "wpa_cli", "ansible-playbook", "ssh", "lldpcli",
                  "scp", "sftp", "ls", "arping", "named-checkzone", "rndc",   # S3-4 (D-200)
                  "ansible", "ansible-inventory", "ansible-doc", "tail", "grep", "snmpget", "snmpwalk",
                  "tshark",   # S3-5 (D-205)
                  "route", "sed", "tcpdump",   # S4-1 (D-222)
                  "chown",   # S4-2 (D-229): T35 gives the SFTP1 backup directory back to the lab user
                  "diff", "sha256sum", "echo"}   # S4-4 (D-251): compare evidence and backups, check copies, exit status
# S4-1 (D-224): host steps of the ticket injections and restores may also run these (never shown as console lines)
HOST_STEP_COMMANDS = LINUX_COMMANDS | {"sh", "echo", "install"}
TICKET_SECTIONS = ("## Blueprint", "## Symptom", "## Scope", "## Start point", "## Hints", "## Evidence to collect",
                   "## Done when", "## Restore")
SOLUTION_SECTIONS = ("## Root cause", "## Evidence", "## Fix", "## Verification", "## Exam lesson")
# S3-5 (D-206): ad-hoc `ansible` commands in the module documents. The module must be one of these and every key of
# `-a` one of its options (ansible-doc of cisco.ios 11.7.1, the collection ansible==15.1.0 bundles and
# ansible/requirements.yml pins); host patterns and `-e collect_target=` must resolve in ansible/inventory/hosts.yml.
ADHOC_MODULES = {
    "cisco.ios.ios_command": {"commands", "wait_for", "match", "retries", "interval"},
    "cisco.ios.ios_config": {"lines", "parents", "src", "before", "after", "match", "replace", "multiline_delimiter",
                             "backup", "backup_options", "running_config", "defaults", "save_when", "diff_against",
                             "diff_ignore_lines", "intended_config", "content"},
    "cisco.ios.ios_facts": {"gather_subset", "gather_network_resources", "available_network_resources"},
}
# -o/--one-line and -t/--tree are left out on purpose: deprecated in ansible-core 2.22, removed in 2.23 (D-206).
ADHOC_FLAGS = {"--check", "-C", "--list-hosts", "--graph", "--list"}
ADHOC_VALUE_OPTS = {"-m", "-a", "-l", "--limit", "-f", "-e"}
FENCES = {"text", "console", "ios"}
README_SECTIONS = ("## Blueprint", "## Devices", "## Topology excerpt", "## Start state", "## Tasks", "## Success criteria")
IOS_FRAME = {"configure terminal", "end"}


def ansible_inventory_names():
    """(hosts, groups) of the generated lab inventory ansible/inventory/hosts.yml (S3-5, D-206)."""
    p = ROOT / "ansible" / "inventory" / "hosts.yml"
    data = yaml.safe_load(p.read_text(encoding="utf-8")) if p.is_file() else None
    hosts, groups = set(), {"all", "ungrouped"}

    def walk(name, node):
        groups.add(name)
        node = node or {}
        hosts.update((node.get("hosts") or {}).keys())
        for g, sub in (node.get("children") or {}).items():
            walk(g, sub)

    for top, node in (data or {}).items():
        walk(top, node)
    return hosts, groups


def pattern_problem(pattern, hosts, groups):
    """None when every part of an Ansible host pattern (`a,b`, `a:b`, `a:&b`, `a:!b`) is an inventory host or group."""
    if pattern == "localhost":
        return None
    for part in re.split(r"[,:]", pattern):
        name = part.lstrip("&!")
        if name not in hosts | groups:
            return f"host pattern {pattern!r}: {name or '(empty)'} is not a host or group of ansible/inventory/hosts.yml"
    return None


def adhoc_problems(words, hosts, groups):
    """Problems of one `ansible`, `ansible-inventory` or `ansible-doc` command line of a module document (S3-5, D-206):
    known options only, host patterns that resolve in the lab inventory, a module of ADHOC_MODULES and `-a` keys that
    are options of that module."""
    tool, args, probs = words[0], words[1:], []
    if tool == "ansible-doc":
        for mod in (a for a in args if not a.startswith("-")):
            if mod not in ADHOC_MODULES:
                probs.append(f"ansible-doc {mod}: not a module the documents use (ADHOC_MODULES)")
        return probs
    pattern = module = margs = None
    i = 0
    while i < len(args):
        a = args[i]
        if a in ADHOC_VALUE_OPTS:
            if i + 1 >= len(args):
                probs.append(f"{tool}: {a} without a value")
                break
            v = args[i + 1]
            if a == "-m":
                module = v
            elif a == "-a":
                margs = v
            elif a in ("-l", "--limit"):
                probs.append(pattern_problem(v, hosts, groups))
            i += 2
            continue
        if a.startswith("-"):
            if a not in ADHOC_FLAGS:
                probs.append(f"{tool}: option {a} is not one the module documents use (ADHOC_FLAGS)")
        elif pattern is None:
            pattern = a
        else:
            probs.append(f"{tool}: unexpected argument {a!r}")
        i += 1
    if tool == "ansible-inventory":
        if pattern:
            probs.append(pattern_problem(pattern, hosts, groups))
        return [p for p in probs if p]
    if pattern is None:
        probs.append("ansible: no host pattern")
    else:
        probs.append(pattern_problem(pattern, hosts, groups))
    if module is None:
        if "--list-hosts" not in args:
            probs.append("ansible: no -m module (the lab documents always name the module)")
    elif module not in ADHOC_MODULES:
        probs.append(f"ansible -m {module}: not a module the documents use (ADHOC_MODULES)")
    elif margs is not None:
        for tok in shlex.split(margs):
            key = tok.split("=", 1)[0]
            if "=" not in tok or key not in ADHOC_MODULES[module]:
                probs.append(f"ansible -m {module}: {key!r} is not an option of the module (ansible-doc)")
    return [p for p in probs if p]


def module_command_problem(dev, cmd, cfg):
    for rx, need in MODULE_COMMANDS:
        m = re.match(rx, cmd)
        if not m:
            continue
        if need is None:
            return None
        need = need.format(**{k: re.escape(v) for k, v in m.groupdict().items()})
        if not re.search(need, cfg, re.M):
            return f"{dev}: `{cmd}` but the golden config has no line matching {need}"
        return None
    return f"{dev}: `{cmd}` is not a known module command (MODULE_COMMANDS)"


def module_address_problems(rel, text, known, prefixes, subnets):
    """Like address_problems, but an address or prefix inside a plan subnet (inventory `subnets`, not the wider
    site blocks) is accepted: subnetting answers, DHCP leases, wrong masks shown on purpose. 127.0.0.0/8 is the
    loopback of the hosts."""
    probs, nref = [], 0
    nets = subnets
    for m in IPV4_RE.finditer(text):
        ip = m.group(1)
        if ip.startswith(("0.", "255.")):
            continue
        nref += 1
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            probs.append(f"{rel}: {ip} is not a valid IPv4 address")
            continue
        if ip in known or addr in ipaddress.ip_network("127.0.0.0/8"):
            continue
        if m.group(2):
            try:
                net = ipaddress.ip_network(f"{ip}/{m.group(2)}", strict=False)
            except ValueError:
                probs.append(f"{rel}: {ip}/{m.group(2)} is not a valid prefix")
                continue
            if net in prefixes or any(net.subnet_of(p) for p in nets):
                continue
            probs.append(f"{rel}: prefix {ip}/{m.group(2)} is outside every plan subnet")
        elif not any(addr in p for p in nets):
            probs.append(f"{rel}: address {ip} is outside every plan subnet")
    return probs, nref


def md_blocks(text):
    """[(fence language, lines, text before the block since the previous block)] of a Markdown document."""
    out, before, lang, body = [], [], None, []
    for line in text.splitlines():
        if lang is None:
            m = re.match(r"^```(\S*)\s*$", line)
            if m:
                lang, body = m.group(1), []
            else:
                before.append(line)
        elif line.startswith("```"):
            out.append((lang, body, "\n".join(before)))
            lang, before = None, []
        else:
            body.append(line)
    if lang is not None:
        out.append((lang, body, "\n".join(before) + "\n(unclosed fence)"))
    return out


def ticket_ids(lab):
    return {t["id"] for t in lab.data.get("tickets") or []}


def doc_env(lab, module_ids, tickets=(), linux=None):
    """Shared facts for doc_problems (G45 module documents, G47 ticket documents)."""
    known, prefixes = plan_refs(lab)
    all_ifs = set()
    for n in lab.nodes:
        if lab.is_cisco(n):
            all_ifs |= cfg_ifnames(golden_cfg(n["name"]))
    inv_hosts, inv_groups = ansible_inventory_names()
    return {"known": known, "prefixes": prefixes, "subnets4": [s.net4 for s in lab.subnets if s.net4 is not None],
            "rx_node": node_regex(lab), "all_ifs": all_ifs,
            "playbooks": {p.name for p in (ROOT / "ansible" / "playbooks").glob("*.yml")},
            "inv_hosts": inv_hosts, "inv_groups": inv_groups, "modules": set(module_ids) | {"golden"},
            "tickets": set(tickets), "linux": set(linux or LINUX_COMMANDS)}


def doc_problems(lab, rel, text, env, replay=None):
    """Problems of one generated Markdown document under the G45 conventions: devices, interfaces, addresses, code
    fences (text = SAMPLE output, console = commands checked against MODULE_COMMANDS / the host command list, ios =
    configuration with a reason per line). ios bodies go into replay {device: lines} when replay is given.
    Returns (problems, counts)."""
    probs = []
    cnt = {"addr": 0, "sample": 0, "cmd": 0, "lin": 0, "adhoc": 0, "ws": 0}
    p2, cnt["addr"] = module_address_problems(rel, text, env["known"], env["prefixes"], env["subnets4"])
    probs += p2
    for mm in env["rx_node"].finditer(text):
        if mm.group(1) not in lab.node:
            probs.append(f"{rel}: unknown device {mm.group(1)}")
    for im in IFNAME_RE.finditer(re.sub(r"(?ms)^```.*?^```", "", text)):
        if im.group(1) not in env["all_ifs"]:
            probs.append(f"{rel}: interface {im.group(1)} is in no generated config")
    current = None
    for lang, body, before in md_blocks(text):
        on = re.findall(r"On \*\*([A-Z0-9-]+)\*\*", before)
        if on:
            current = on[-1]
        lines = [x for x in body if x.strip()]
        if lang not in FENCES:
            probs.append(f"{rel}: code fence `{lang or '(none)'}`: use text (SAMPLE output), console (commands) or ios (configuration)")
            continue
        if not lines:
            probs.append(f"{rel}: empty {lang} block")
            continue
        if lang == "text":
            cnt["sample"] += 1
            lead = [x for x in before.splitlines() if x.strip() and not x.startswith("<!-- mark ")]
            if not lead or "SAMPLE" not in lead[-1]:
                probs.append(f"{rel}: output block without a SAMPLE label: {lines[0][:60]}")
            if current and current in lab.node and lab.is_cisco(lab.node[current]):
                ifs = cfg_ifnames(golden_cfg(current))
                for rx in (IFNAME_RE, SHORT_RE):
                    for im in rx.finditer("\n".join(lines)):
                        if expand_if(im.group(1)) not in ifs:
                            probs.append(f"{rel}: SAMPLE output of {current} names {im.group(1)}, not an interface of {current}")
        elif lang == "console":
            for line in lines:
                ws = env.get("workstation")     # S4-3 (D-242): the learner's own computer that reads the capture files
                if ws and line.startswith(ws + " "):
                    cnt["ws"] += 1
                    word = line[len(ws) + 1:].split()[0]
                    if word not in WORKSTATION_COMMANDS:
                        probs.append(f"{rel}: `{line[len(ws) + 1:][:60]}` on the workstation: only {', '.join(sorted(WORKSTATION_COMMANDS))}")
                    continue
                pm, lm = PROMPT_RE.match(line), LINUX_PROMPT.match(line)
                if pm and pm["dev"] in lab.node and lab.is_cisco(lab.node[pm["dev"]]):
                    cnt["cmd"] += 1
                    dev, cmd = pm["dev"], pm["cmd"]
                    cfg = golden_cfg(dev)
                    prob = module_command_problem(dev, cmd, cfg)
                    if prob:
                        probs.append(f"{rel}: {prob}")
                    for im in IFNAME_RE.finditer(cmd):
                        if im.group(1) not in cfg_ifnames(cfg):
                            probs.append(f"{rel}: {dev} has no interface {im.group(1)}")
                elif lm and lm["host"] in lab.node and not lab.is_cisco(lab.node[lm["host"]]):
                    cnt["lin"] += 1
                    words = lm["cmd"].split()
                    word = words[1] if words[0] == "sudo" and len(words) > 1 else words[0]
                    if word not in env["linux"]:
                        probs.append(f"{rel}: `{lm['cmd']}` on {lm['host']}: {word} is not a known host command (LINUX_COMMANDS)")
                    if word == "ansible-playbook":
                        pb = next((w for w in words if w.startswith("playbooks/")), "")
                        if pb.split("/", 1)[-1] not in env["playbooks"]:
                            probs.append(f"{rel}: playbook {pb or '(none)'} does not exist")
                        mod = re.search(r"-e module=(\S+)", lm["cmd"])
                        if mod and mod.group(1) not in env["modules"]:
                            probs.append(f"{rel}: unknown module {mod.group(1)}")
                        tkt = re.search(r"-e ticket=(\S+)", lm["cmd"])
                        if tkt and tkt.group(1) not in env["tickets"]:
                            probs.append(f"{rel}: unknown ticket {tkt.group(1)}")
                        # S3-5 (D-206): targets of collect_show.yml and --limit must resolve in the inventory
                        for tm in re.finditer(r"(?:-e collect_target=|--limit |-l )(\S+)", lm["cmd"]):
                            p3 = pattern_problem(tm.group(1).strip("'\""), env["inv_hosts"], env["inv_groups"])
                            if p3:
                                probs.append(f"{rel}: {p3}")
                    if word in ("ansible", "ansible-inventory", "ansible-doc"):
                        cnt["adhoc"] += 1
                        try:
                            probs += [f"{rel}: {x}" for x in adhoc_problems(shlex.split(lm["cmd"]), env["inv_hosts"], env["inv_groups"])]
                        except ValueError as exc:
                            probs.append(f"{rel}: `{lm['cmd']}`: {exc}")
                else:
                    probs.append(f"{rel}: console line without a known device prompt: {line[:70]}")
        else:   # ios
            if not current or current not in lab.node or not lab.is_cisco(lab.node[current]):
                probs.append(f"{rel}: ios block without a preceding `On **<Cisco device>**`")
                continue
            if lines[0].strip() != "configure terminal" or lines[-1].strip() != "end":
                probs.append(f"{rel}: ios block for {current} must start with `configure terminal` and end with `end`")
            prev = ""
            for line in lines if env.get("reasons", True) else []:      # the guides explain commands in tables (G52)
                s = line.strip()
                if not s.startswith("!") and s not in IOS_FRAME and not prev.startswith("!"):
                    probs.append(f"{rel}: {current}: `{s}` has no one-line reason (`! ...`) before it")
                prev = s
            body2 = [x for x in lines if x.strip() not in IOS_FRAME]
            for x in body2:
                for im in IFNAME_RE.finditer(x):
                    if im.group(1) not in cfg_ifnames(golden_cfg(current)):
                        probs.append(f"{rel}: {current} has no interface {im.group(1)}")
            if replay is not None:
                replay.setdefault(current, []).extend(body2)
    return probs, cnt


@gate("G45", "Docs", "Practice modules: README/verify/solution complete; devices, interfaces, addresses and commands exist; "
                     "output SAMPLE; module checks PASS on their SAMPLE; every solution turns the start state into golden")
def g_modules(lab):
    try:
        reg = startstates.registry(lab, ROOT)
    except startstates.StateError as exc:
        return result([f"inventory modules: {exc}"])
    ready = [m for m in reg if m["status"] == "ready"]
    if not ready:
        return result([], na=True, info=["no module is ready yet"])
    import modules as mdocs
    probs = []
    plugin = load_plugin()
    denv = doc_env(lab, [x["id"] for x in reg], ticket_ids(lab))
    n_cmd = n_lin = n_sample = n_replay = n_checks = n_addr = n_adhoc = 0
    for m in ready:
        base = f"labs/{m['dir']}"
        tdir = ROOT / "generator" / "templates" / mdocs.TEMPLATE_DIR / m["id"]
        if not (tdir / "README.md.j2").is_file():
            probs.append(f"{m['id']} is ready but has no templates in generator/templates/{mdocs.TEMPLATE_DIR}/{m['id']}/")
        docs = {}
        for d in mdocs.DOCS:
            p = ROOT / base / d
            docs[d] = p.read_text(encoding="utf-8") if p.is_file() else ""
            if not docs[d]:
                probs.append(f"{base}/{d} missing: run make build")
        if not all(docs.values()):
            continue
        readme = docs["README.md"]
        pos = [readme.find(h + "\n") for h in README_SECTIONS]
        if -1 in pos or pos != sorted(pos):
            probs.append(f"{base}/README.md: sections must be, in order: {', '.join(README_SECTIONS)}")
        bp = readme.split("## Blueprint", 1)[-1].split("\n## ", 1)[0]
        for leaf in m["leaf_ids"]:
            if not re.search(rf"^\| {re.escape(leaf)} \|", bp, re.M):
                probs.append(f"{base}/README.md: leaf {leaf} missing from the Blueprint section")
        tasks = readme.split("## Tasks", 1)[-1].split("\n## ", 1)[0]
        if not re.search(r"(?m)^1\. \*\*", tasks):
            probs.append(f"{base}/README.md: Tasks must be a numbered list of work orders (`1. **Goal.** ...`)")
        if "## Automated check (module_verify)" not in docs["verify.md"]:
            probs.append(f"{base}/verify.md: no 'Automated check (module_verify)' section")
        # --- module checks: device, command, regexes against their SAMPLE output
        stripped = {d for d, feats in m["strip"].items() if feats}
        if m["start"] == "import-base":     # S3-6: every device starts from base, so every one needs its solution
            stripped = set(m["devices"])
        for dev, checks in m["checks"].items():
            if dev not in m["devices"]:
                probs.append(f"{m['id']}: checks for {dev}, which is not a module device")
                continue
            ids = set()
            for k in checks:
                n_checks += 1
                for key in ("id", "area", "text", "cmd", "want", "sample"):
                    if key not in k:
                        probs.append(f"{m['id']} {dev}: check without {key}")
                if not str(k.get("id", "")).startswith(m["id"] + "-") or k.get("id") in ids:
                    probs.append(f"{m['id']} {dev}: check id {k.get('id')} must be unique and start with {m['id']}-")
                ids.add(k.get("id"))
                prob = module_command_problem(dev, str(k.get("cmd", "")), golden_cfg(dev))
                if prob:
                    probs.append(f"{m['id']} check {k.get('id')}: {prob}")
                for im in IFNAME_RE.finditer(str(k.get("cmd", ""))):
                    if im.group(1) not in cfg_ifnames(golden_cfg(dev)):
                        probs.append(f"{m['id']} check {k.get('id')}: {dev} has no interface {im.group(1)}")
                try:
                    res = plugin.golden_eval([{x: v for x, v in k.items() if x != "sample"}],
                                             {k["cmd"]: k.get("sample", "")}, "SAMPLE", dev)[0]
                    if res["result"] != "PASS":
                        probs.append(f"{m['id']} check {k['id']}: does not PASS on its SAMPLE output ({res['detail']})")
                    res0 = plugin.golden_eval([{x: v for x, v in k.items() if x != "sample"}], {k["cmd"]: ""}, "SAMPLE", dev)[0]
                    if res0["result"] == "PASS":
                        probs.append(f"{m['id']} check {k['id']}: PASSes on empty output")
                except (KeyError, re.error) as exc:
                    probs.append(f"{m['id']} check {k.get('id')}: {exc}")
                if k.get("id") and k["id"] not in docs["verify.md"]:
                    probs.append(f"{base}/verify.md: module check {k['id']} not shown")
        # --- every document
        replay = {}
        for d, text in docs.items():
            p2, cnt = doc_problems(lab, f"{base}/{d}", text, denv, replay if d == "solution.md" else None)
            probs += p2
            n_addr += cnt["addr"]
            n_sample += cnt["sample"]
            n_cmd += cnt["cmd"]
            n_lin += cnt["lin"]
            n_adhoc += cnt["adhoc"]
        # --- the solution turns the start state into golden (replace-safe files, single-value semantics)
        for dev in sorted(stripped - set(replay)):
            probs.append(f"{base}/solution.md: no ios block for {dev}, which the start state changes")
        for dev, body in replay.items():
            n_replay += 1
            gold = ROOT / "labs" / "golden" / f"{dev}.cfg"
            start = ROOT / base / "start-state" / f"{dev}.cfg"
            if not gold.is_file():
                probs.append(f"{base}/solution.md: {dev} is not a device module_start manages")
                continue
            gtext = gold.read_text(encoding="utf-8")
            if m["start"] == "import-base":   # S3-6: base without the replace-unsafe lines (the device keeps its key)
                import capstone
                stext = capstone.base_safe(lab, (ROOT / "configs" / "base" / f"{dev}.cfg").read_text(encoding="utf-8"))
            else:
                stext = start.read_text(encoding="utf-8") if dev in stripped and start.is_file() else gtext
            got = startstates.canon(startstates.simulate(stext, body, replace=True))
            if got != startstates.canon(startstates.tree(gtext)):
                want = startstates.canon(startstates.tree(gtext))
                missing = [ln for ln, _ in want if ln not in {x for x, _ in got}][:3]
                extra = [ln for ln, _ in got if ln not in {x for x, _ in want}][:3]
                probs.append(f"{base}/solution.md: the {dev} commands do not turn the start state into golden "
                             f"(missing {missing or 'child lines'}, extra {extra})")
    return result(sorted(set(probs)), info=[
        f"{len(ready)} ready modules ({', '.join(m['id'] for m in ready)}); {n_checks} module checks PASS on their SAMPLE "
        f"and FAIL on empty output; {n_cmd} device and {n_lin} host commands ({n_adhoc} ad-hoc Ansible commands checked "
        f"against the inventory and the module options), {n_addr} address references, "
        f"{n_sample} output blocks labelled SAMPLE; {n_replay} solution replays turn the start state into golden"])


def load_labstate():
    spec = importlib.util.spec_from_file_location("labstate_filters",
                                                  ROOT / "ansible" / "playbooks" / "filter_plugins" / "labstate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def same_node_files(name):
    """True when a node's configuration is the same in base and golden (Cisco: the configuration tree; other nodes:
    every file of configs/<state>/<node>/)."""
    b, g = ROOT / "configs" / "base", ROOT / "configs" / "golden"
    if (b / f"{name}.cfg").is_file() or (g / f"{name}.cfg").is_file():
        if not ((b / f"{name}.cfg").is_file() and (g / f"{name}.cfg").is_file()):
            return False
        bt, gt = (b / f"{name}.cfg").read_text(encoding="utf-8"), (g / f"{name}.cfg").read_text(encoding="utf-8")
        return startstates.canon(startstates.tree(bt)) == startstates.canon(startstates.tree(gt))
    bf = sorted(p.relative_to(b / name) for p in (b / name).rglob("*") if p.is_file()) if (b / name).is_dir() else []
    gf = sorted(p.relative_to(g / name) for p in (g / name).rglob("*") if p.is_file()) if (g / name).is_dir() else []
    return bf == gf and all((b / name / f).read_bytes() == (g / name / f).read_bytes() for f in bf)


@gate("G46", "Docs", "Capstone: only the rebuilt and given devices differ between base and golden; given pastes turn base "
                     "into golden; 100-point scorecard covers every planned check once; lab_score; targets within the time boxes")
def g_capstone(lab):
    try:
        reg = startstates.registry(lab, ROOT)
    except startstates.StateError as exc:
        return result([f"inventory modules: {exc}"])
    caps = [m for m in reg if m.get("capstone")]
    if not caps:
        return result([], na=True, info=["no capstone in the module registry yet"])
    import capstone
    probs, info = [], []
    plugin = load_labstate()
    vars_all = yaml.safe_load((ROOT / "ansible" / "playbooks" / "vars" / "lab_states.yml").read_text(encoding="utf-8"))
    gexp = yaml.safe_load((ROOT / "ansible" / "playbooks" / "vars" / "golden_expected.yml").read_text(encoding="utf-8"))
    for m in caps:
        mid, cap, rel = m["id"], m["capstone"], f"labs/{m['dir']}"
        given, rebuilt = list(cap["given"]), list(m["devices"])
        # 1. the base lab differs from golden exactly on the rebuilt and the given devices
        cisco = {n["name"] for n in lab.nodes if lab.is_cisco(n)}
        for name in given:
            if name not in cisco or name in rebuilt:
                probs.append(f"{mid}: given device {name} must be a Cisco node outside the rebuilt devices")
        differ = {n["name"] for n in lab.nodes if not same_node_files(n["name"])}
        for name in sorted(differ - set(rebuilt) - set(given)):
            probs.append(f"{mid}: {name} differs between configs/base and configs/golden but is neither rebuilt nor given")
        for name in sorted((set(rebuilt) | set(given)) - differ):
            probs.append(f"{mid}: {name} is rebuilt or given but has the same configuration in base and golden")
        # 2. every given paste on disk turns base into golden (configlet semantics)
        want_files = {f"{n}.paste.txt" for n in given}
        gdir = ROOT / capstone.GIVEN_DIR
        for p in sorted(gdir.glob("*")) if gdir.is_dir() else []:
            if p.name not in want_files:
                probs.append(f"{capstone.GIVEN_DIR}/{p.name}: not a given device of {mid} (stale file? run make build)")
        for name in given:
            p = gdir / f"{name}.paste.txt"
            if not p.is_file():
                probs.append(f"{capstone.GIVEN_DIR}/{name}.paste.txt missing: run make build")
                continue
            lines = p.read_text(encoding="utf-8").splitlines()
            if "configure terminal" not in lines or lines[-1:] != ["end"]:
                probs.append(f"{capstone.GIVEN_DIR}/{name}.paste.txt: no `configure terminal` ... `end` block")
                continue
            body = lines[lines.index("configure terminal") + 1:-1]
            base = (ROOT / "configs" / "base" / f"{name}.cfg").read_text(encoding="utf-8")
            gold = (ROOT / "configs" / "golden" / f"{name}.cfg").read_text(encoding="utf-8")
            if startstates.canon(startstates.simulate(base, body)) != startstates.canon(startstates.tree(gold)):
                probs.append(f"{capstone.GIVEN_DIR}/{name}.paste.txt does not turn configs/base/{name}.cfg into golden")
        # 3. the scorecard module_verify runs (committed vars): 100 points, every planned check in exactly one item
        entry = (vars_all.get("lab_modules") or {}).get(mid) or {}
        if not entry.get("score"):
            probs.append(f"ansible/playbooks/vars/lab_states.yml: {mid} has no score (run make build)")
            continue
        planned = [p for p in gexp["golden_probes"] if p["area"] in entry["probe_areas"]]
        for dev in entry["devices"]:
            planned += plugin.lab_module_checks(gexp["golden_devices"], entry, dev)
        plan = [c["id"] for c in planned]
        best_effort = {c["id"] for c in planned if c.get("best_effort")}
        if len(plan) != len(set(plan)):
            probs.append(f"{mid}: a check ID occurs twice in the module_verify plan")
        items = capstone.expand_score(cap["score"], [(cid,) for cid in plan])   # the inventory's select regexes
        if [(it["id"], it["phase"], it["points"], it["checks"]) for it in items] != \
                [(it["id"], it["phase"], it["points"], it["checks"]) for it in entry["score"]]:
            probs.append(f"ansible/playbooks/vars/lab_states.yml: the {mid} score items differ from inventory/lab.yml (run make build)")
        top = sum(it["points"] for it in items)
        if top != 100:
            probs.append(f"{mid}: the score items add up to {top} points, not 100")
        if not 0 < cap["pass_mark"] <= top:
            probs.append(f"{mid}: pass mark {cap['pass_mark']} outside 1..{top}")
        phase_ids = {p["id"] for p in cap["phases"]}
        seen = {}
        for it in items:
            if it["phase"] not in phase_ids:
                probs.append(f"{mid} {it['id']}: phase {it['phase']} is not a capstone phase")
            if not it["checks"]:
                probs.append(f"{mid} {it['id']}: selects no check of the plan")
            elif all(cid in best_effort for cid in it["checks"]):
                probs.append(f"{mid} {it['id']}: every check is best effort, so lab_score may count none of them")
            for cid in it["checks"]:
                seen.setdefault(cid, []).append(it["id"])
                if cid not in plan:
                    probs.append(f"{mid} {it['id']}: {cid} is not a check module_verify runs")
        for cid in plan:
            if len(seen.get(cid, [])) != 1:
                probs.append(f"{mid}: check {cid} is scored by {len(seen.get(cid, []))} items ({', '.join(seen.get(cid, []))}), not 1")
        leaves = {leaf for it in cap["score"] for leaf in it.get("leaves", [])}
        if leaves != set(m["leaf_ids"]):
            probs.append(f"{mid}: score item leaves {sorted(leaves ^ set(m['leaf_ids']))} differ from the module leaves")
        # 4. lab_score: full marks, zero, one item failed, half of one item failed (points rounded down); a
        #    best-effort WARN of a device that answered is not counted, a WARN without output and a missing result fail
        if not probs and items:
            first = entry["score"][0]
            fc, n = first["checks"], len(first["checks"])
            k = (n + 1) // 2
            half = set(fc[:k])
            ok_, bad = {"result": "PASS", "detail": ""}, {"result": "FAIL", "detail": "missing: x"}
            warn = {"result": "WARN", "detail": "missing: x"}
            unreached = {"result": "WARN", "detail": "no output: command not run (host unreachable or play stopped)"}

            def run(pick):
                return [{"id": cid, **pick(cid)} for cid in plan if pick(cid) is not None]
            cases = [
                ("every check PASS", run(lambda cid: ok_), top),
                ("every check FAIL", run(lambda cid: bad), 0),
                ("the first item FAIL", run(lambda cid: bad if cid in fc else ok_), top - first["points"]),
                ("half of the first item FAIL", run(lambda cid: bad if cid in half else ok_),
                 top - first["points"] + first["points"] * (n - k) // n),
                ("one best-effort WARN in the first item", run(lambda cid: warn if cid == fc[0] else ok_), top),
                ("half of the first item FAIL, the rest WARN", run(lambda cid: bad if cid in half else warn if cid in fc
                                                                    else ok_), top - first["points"]),
                ("half of the first item WARN without output", run(lambda cid: unreached if cid in half else ok_),
                 top - first["points"] + first["points"] * (n - k) // n),
                ("no result for the first item", run(lambda cid: None if cid in fc else ok_), top - first["points"]),
            ]
            for what, results, want in cases:
                last = plugin.lab_score(results, entry)[-1]
                verdict = "PASS" if want >= entry["pass_mark"] else "FAIL"
                if last != f"CAPSTONE-SCORE {want}/{top} (pass mark {entry['pass_mark']}): {verdict}":
                    probs.append(f"filter lab_score ({what}): `{last}`, expected {want}/{top} {verdict}")
        # 5. targets within the time boxes, shown in the README with the scorecard; verify.md names every check
        try:
            sol = capstone.solution(lab, {}, ROOT, m)
            rows = capstone.targets(m, sol)
        except capstone.CapstoneError as exc:
            probs.append(f"{mid}: {exc}")
            rows = []
        readme = (ROOT / rel / "README.md").read_text(encoding="utf-8") if (ROOT / rel / "README.md").is_file() else ""
        verify = (ROOT / rel / "verify.md").read_text(encoding="utf-8") if (ROOT / rel / "verify.md").is_file() else ""
        for r in rows:
            if r["target"] > r["time_box"]:
                probs.append(f"{mid} phase {r['id']}: target {r['target']} min exceeds the time box of {r['time_box']} min")
            if f"| {r['id']} | {r['name']} | {r['time_box']} min | {r['target']} min |" not in readme:
                probs.append(f"{rel}/README.md: phase {r['id']} row (time box, target) missing or stale")
        for it in items:
            if f"| {it['id']} | {it['phase']} | {it['points']} | {len(it['checks'])} |" not in readme:
                probs.append(f"{rel}/README.md: score item {it['id']} row missing or stale")
        missing = [cid for cid in plan if f"`{cid}`" not in verify]
        if missing:
            probs.append(f"{rel}/verify.md: {len(missing)} planned checks not listed, e.g. {missing[:3]}")
        for run in cap.get("runs") or []:
            mins = run.get("minutes")
            if not (re.match(r"^\d{4}-\d{2}-\d{2}$", str(run.get("date", ""))) and isinstance(mins, list)
                    and len(mins) == len(rows) and all(isinstance(x, int) and x > 0 for x in mins)
                    and isinstance(run.get("score"), int) and 0 <= run["score"] <= top):
                probs.append(f"{mid}: run {run}: needs date YYYY-MM-DD, minutes per phase (positive integers) and a score 0..{top}")
        info.append(f"{mid}: {len(rebuilt)} rebuilt and {len(given)} given devices are the only base/golden differences; "
                    f"{len(given)} given pastes replay base -> golden; {len(items)} score items, {top} points, "
                    f"pass mark {cap['pass_mark']}, {len(plan)} planned checks each in one item; targets "
                    + ", ".join(f"{r['target']}/{r['time_box']} min" for r in rows))
    return result(sorted(set(probs)), info=info)



def host_word(cmd):
    words = cmd.split()
    return words[1] if words and words[0] == "sudo" and len(words) > 1 else (words[0] if words else "")


def leaf_lines(lines):
    """Configuration lines without the mode lines that only enter a block (interface, router ...), stripped."""
    out = []
    for i, ln in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        if nxt is not None and len(nxt) - len(nxt.lstrip()) > len(ln) - len(ln.lstrip()):
            continue
        out.append(ln.strip())
    return out


def sections_in_order(text, heads):
    pos = [text.find(h + "\n") for h in heads]
    return -1 not in pos and pos == sorted(pos)


def section(text, head):
    return text.split(head + "\n", 1)[-1].split("\n## ", 1)[0] if head + "\n" in text else ""


EVIDENCE_HEAD = "| Command | With the fault in place | What it tells you |"


def evidence_commands(text):
    """The commands, with their prompts, of the console blocks of a text."""
    return list(dict.fromkeys(ln.strip() for lang, lines, _ in md_blocks(text) if lang == "console" for ln in lines if ln.strip()))


def unanswered(ask, answer):
    """Commands of the evidence list that the answer neither runs in a console block nor explains in its table."""
    told = set(evidence_commands(answer))
    told |= {r[0].strip("`") for r in table_rows(answer, EVIDENCE_HEAD) if len(r) == 3 and r[1] and r[2]}
    return [x for x in evidence_commands(ask) if x not in told]


@gate("G47", "Docs", "Tickets: registry valid; ticket.md (3 graded hints, no spoiler) and solution complete; the fault changes "
                     "golden and the fix returns to it; ticket checks PASS on SAMPLE and FAIL on the fault; commands exist")
def g_tickets(lab):
    import tickets as tmod
    try:
        reg = tmod.registry(lab, ROOT)
    except (tmod.TicketError, KeyError) as exc:
        return result([f"inventory tickets: {exc}"])
    if not reg:
        return result([], na=True, info=["no ticket in inventory/lab.yml yet"])
    probs = []
    plugin = load_plugin()
    try:
        mods = [m["id"] for m in startstates.registry(lab, ROOT)]
    except startstates.StateError:
        mods = []
    denv = doc_env(lab, mods, [t["id"] for t in reg])
    n_checks = n_replay = n_docs = n_host = n_evid = 0
    cnt = {"addr": 0, "sample": 0, "cmd": 0, "lin": 0, "adhoc": 0}

    def eval1(k, text, dev):
        return plugin.golden_eval([{x: v for x, v in k.items() if x not in ("sample", "fault_sample")}],
                                  {str(k.get("cmd", k["id"])): text}, "SAMPLE", dev)[0]

    matrix = {m["leaf_id"]: m for m in read_csv("coverage-matrix.csv") or []}
    for t in reg:
        tid = t["id"]
        # --- coverage matrix: every leaf of a ready ticket names it, with its task
        for leaf in t["leaf_ids"]:
            row = matrix.get(leaf)
            if row is None or tid not in split_ids(row.get("ticket_themes")) or f"{tid} " not in row.get("hands_on_task", ""):
                probs.append(f"{tid}: coverage-matrix.csv row {leaf} must list {tid} under ticket_themes and name it in "
                             "hands_on_task")
        # --- checks and probes: PASS on the healthy SAMPLE, FAIL on the fault SAMPLE and on empty output
        ids = set()
        for dev, checks in t["checks"].items():
            for k in checks:
                n_checks += 1
                for key in ("id", "area", "text", "cmd", "want", "sample", "fault_sample"):
                    if key not in k:
                        probs.append(f"{tid} {dev}: check without {key}")
                if not str(k.get("id", "")).startswith(tid + "-") or k.get("id") in ids or k.get("area") != f"Ticket {tid}":
                    probs.append(f"{tid} {dev}: check {k.get('id')} needs a unique id {tid}-..., area 'Ticket {tid}'")
                ids.add(k.get("id"))
                prob = module_command_problem(dev, str(k.get("cmd", "")), golden_cfg(dev))
                if prob:
                    probs.append(f"{tid} check {k.get('id')}: {prob}")
                for im in IFNAME_RE.finditer(str(k.get("cmd", ""))):
                    if im.group(1) not in cfg_ifnames(golden_cfg(dev)):
                        probs.append(f"{tid} check {k.get('id')}: {dev} has no interface {im.group(1)}")
                try:
                    if eval1(k, k.get("sample", ""), dev)["result"] != "PASS":
                        probs.append(f"{tid} check {k['id']}: does not PASS on its SAMPLE ({eval1(k, k.get('sample', ''), dev)['detail']})")
                    if eval1(k, k.get("fault_sample", ""), dev)["result"] == "PASS":
                        probs.append(f"{tid} check {k['id']}: PASSes on its fault SAMPLE (cannot see the fault)")
                    if eval1(k, "", dev)["result"] == "PASS":
                        probs.append(f"{tid} check {k['id']}: PASSes on empty output")
                except (KeyError, re.error) as exc:
                    probs.append(f"{tid} check {k.get('id')}: {exc}")
        for pr in t["probes"]:
            n_checks += 1
            if not pr["golden_probe"]:
                if not str(pr.get("id", "")).startswith(tid + "-") or pr.get("id") in ids:
                    probs.append(f"{tid} probe {pr.get('id')}: needs a unique id {tid}-...")
                if pr.get("area") != f"Ticket {tid}":
                    probs.append(f"{tid} probe {pr.get('id')}: area must be 'Ticket {tid}'")
                if eval1(pr, pr.get("sample", ""), "ANSIBLE1")["result"] != "PASS":
                    probs.append(f"{tid} probe {pr['id']}: does not PASS on its SAMPLE")
            ids.add(pr.get("id"))
            if not pr.get("fault_sample") or eval1(pr, pr["fault_sample"], "ANSIBLE1")["result"] == "PASS":
                probs.append(f"{tid} probe {pr.get('id')}: needs a fault SAMPLE on which it FAILs")
            if eval1(pr, "", "ANSIBLE1")["result"] == "PASS":
                probs.append(f"{tid} probe {pr.get('id')}: PASSes on empty output")
        console_only = not t["inject"] and t["hosts"] and all(h["via"] == "console" for h in t["hosts"].values())
        if t["mode"] == "hands-on" and not ids and not console_only:
            probs.append(f"{tid}: a hands-on ticket needs at least one check or probe that sees the fault")
        # --- the fault changes golden; the fix lines turn the faulted configuration back into golden
        for dev in t["inject"]:
            gtext = tmod.golden_text(lab, {}, ROOT, dev)
            gold = startstates.canon(startstates.tree(gtext))
            faulted = tmod.faulted_text(lab, {}, ROOT, t, dev)
            if startstates.canon(startstates.tree(faulted)) == gold:
                probs.append(f"{tid}: the inject lines change nothing on {dev}")
            n_replay += 1
            got = startstates.canon(tmod.fixed_tree(lab, {}, ROOT, t, dev, tmod.lines_of(t["fix"][dev])))
            if got != gold:
                probs.append(f"{tid}: the fix lines do not turn the faulted {dev} back into golden")
            for line in tmod.lines_of(t["inject"][dev]) + tmod.lines_of(t["fix"][dev]):
                for im in IFNAME_RE.finditer(line):
                    if im.group(1) not in cfg_ifnames(gtext):
                        probs.append(f"{tid}: {dev} has no interface {im.group(1)}")
        # --- S4-2: an L3 ticket is time-boxed (brief S4), the others are not
        if (t["level"] == "L3") != (t["timebox"] is not None):
            probs.append(f"{tid}: timebox (minutes) is required for L3 tickets and only for them (level {t['level']})")
        elif t["timebox"] is not None and not (isinstance(t["timebox"], int) and 10 <= t["timebox"] <= 60):
            probs.append(f"{tid}: timebox must be 10-60 minutes, got {t['timebox']!r}")
        for kind, steps in (("pre-trigger", t["pre_triggers"]), ("trigger", t["triggers"]),
                            ("restore trigger", t["restore_triggers"])):
            for dev, sts in steps.items():
                for st in sts:
                    if st["kind"] == "exec":
                        prob = module_command_problem(dev, st["exec"], golden_cfg(dev))
                        if prob:
                            probs.append(f"{tid} {kind}: {prob}")
                    for line in st.get("config", []):
                        for im in IFNAME_RE.finditer(line):
                            if im.group(1) not in cfg_ifnames(golden_cfg(dev)):
                                probs.append(f"{tid} {kind}: {dev} has no interface {im.group(1)}")
        # --- host steps: known commands; the golden lines the restore relies on exist in the generated files
        for name, h in t["hosts"].items():
            for cmd in h["inject"] + h["restore"]:
                n_host += 1
                if host_word(cmd) not in HOST_STEP_COMMANDS:
                    probs.append(f"{tid} {name}: `{cmd}`: {host_word(cmd)} is not a known host command")
            for rel, lines in h["expect"].items():
                path = ROOT / rel
                text = path.read_text(encoding="utf-8") if path.is_file() else None
                if text is None:
                    probs.append(f"{tid} {name}: expected file {rel} does not exist")
                    continue
                have = {x.strip() for x in text.splitlines()}
                for ln in lines:
                    if ln.strip() not in have:
                        probs.append(f"{tid} {name}: {rel} has no line {ln!r}")
        for name, cmds in t["reproduce"].items():
            for cmd in cmds:
                if host_word(cmd) not in LINUX_COMMANDS:
                    probs.append(f"{tid} reproduce on {name}: {host_word(cmd)} is not a known host command")
        # --- documents
        if t["status"] != "ready":
            continue
        tdir = ROOT / "generator" / "templates" / tmod.TEMPLATE_DIR / tid
        if not (tdir / "ticket.md.j2").is_file() or not (tdir / "solution.md.j2").is_file():
            probs.append(f"{tid} is ready but has no ticket.md.j2 and solution.md.j2 in generator/templates/{tmod.TEMPLATE_DIR}/{tid}/")
            continue
        rels = {"ticket": f"{tmod.OUT_DIR}/{t['dir']}/ticket.md", "solution": f"{tmod.SOLUTIONS}/{tid}.md",
                "inject": f"{tmod.OUT_DIR}/{t['dir']}/inject.cfg", "restore": f"{tmod.OUT_DIR}/{t['dir']}/restore.cfg"}
        docs = {}
        for k, rel in rels.items():
            p = ROOT / rel
            docs[k] = p.read_text(encoding="utf-8") if p.is_file() else ""
            if not docs[k]:
                probs.append(f"{rel} missing: run make build")
        if not all(docs.values()):
            continue
        n_docs += 2
        tk, sol = docs["ticket"], docs["solution"]
        if not sections_in_order(tk, TICKET_SECTIONS):
            probs.append(f"{rels['ticket']}: sections must be, in order: {', '.join(TICKET_SECTIONS)}")
        bp = section(tk, "## Blueprint")
        for leaf in t["leaf_ids"]:
            if not re.search(rf"^\| {re.escape(leaf)} \|", bp, re.M):
                probs.append(f"{rels['ticket']}: leaf {leaf} missing from the Blueprint section")
        hints = re.findall(r"<summary>Hint (\d)\b", section(tk, "## Hints"))
        if hints != ["1", "2", "3"]:
            probs.append(f"{rels['ticket']}: Hints must hold exactly three graded hints (<summary>Hint 1..3), got {hints}")
        if "```console" not in section(tk, "## Evidence to collect"):
            probs.append(f"{rels['ticket']}: Evidence to collect needs the commands in a console block")
        if not section(tk, "## Symptom").strip() or not section(tk, "## Scope").strip():
            probs.append(f"{rels['ticket']}: empty Symptom or Scope")
        if t["mode"] == "sample" and "SAMPLE" not in section(tk, "## Symptom"):
            probs.append(f"{rels['ticket']}: a reading exercise must say in its Symptom that the output is SAMPLE")
        if "```ios" in tk:
            probs.append(f"{rels['ticket']}: configuration blocks belong in the solution, not in the ticket")
        if t["timebox"] and f"Time box: {t['timebox']} minutes" not in tk:
            probs.append(f"{rels['ticket']}: an L3 ticket states its time box (Time box: {t['timebox']} minutes)")
        # no spoiler: no inject line of the fault and no host inject command in the ticket
        spoilers = [x for d in t["inject"] for x in leaf_lines(tmod.lines_of(t["inject"][d]))]
        spoilers += [c.split(" ", 1)[1] if c.startswith("sudo ") else c for h in t["hosts"].values() for c in h["inject"]]
        for sp in dict.fromkeys(spoilers):
            if sp and sp in tk:
                probs.append(f"{rels['ticket']}: shows the fault (`{sp}`): keep it for the solution")
        if not sections_in_order(sol, SOLUTION_SECTIONS):
            probs.append(f"{rels['solution']}: sections must be, in order: {', '.join(SOLUTION_SECTIONS)}")
        for cid in sorted(i for i in ids if i):
            if cid not in sol:
                probs.append(f"{rels['solution']}: check {cid} not shown in the Verification")
        # S5-4: every command of the evidence list has its answer in the Evidence section, as output or in the table
        n_evid += len(evidence_commands(section(tk, "## Evidence to collect")))
        probs += [f"{rels['solution']}: Evidence does not say what `{x}` shows" for x in unanswered(section(tk, "## Evidence to collect"),
                                                                                                section(sol, "## Evidence"))]
        for kdoc, rel in (("ticket", rels["ticket"]), ("solution", rels["solution"])):
            replay = {} if kdoc == "solution" else None
            p2, c2 = doc_problems(lab, rel, docs[kdoc], denv, replay)
            probs += p2
            for x in cnt:
                cnt[x] += c2[x]
            if replay is None:
                continue
            if t["mode"] == "sample" and replay:
                probs.append(f"{rel}: a reading exercise has no configuration to replay")
            for dev in t["inject"]:
                if dev not in replay:
                    probs.append(f"{rel}: no ios block for {dev}, which the fault changes")
            for dev, body in replay.items():
                n_replay += 1
                try:
                    gtext = tmod.golden_text(lab, {}, ROOT, dev)
                except tmod.TicketError as exc:
                    probs.append(f"{rel}: {exc}")
                    continue
                got = startstates.canon(tmod.fixed_tree(lab, {}, ROOT, t, dev, body))
                want = startstates.canon(startstates.tree(gtext))
                if got != want:
                    missing = [ln for ln, _ in want if ln not in {x for x, _ in got}][:3]
                    extra = [ln for ln, _ in got if ln not in {x for x, _ in want}][:3]
                    probs.append(f"{rel}: the {dev} commands do not turn the faulted configuration into golden "
                                 f"(missing {missing or 'child lines'}, extra {extra})")
        for k in ("inject", "restore"):
            if f"ticket={tid}" not in docs[k]:
                probs.append(f"{rels[k]}: does not name the playbook run for {tid}")
    # --- the Ansible vars on disk match the registry
    vpath = ROOT / tmod.VARS
    if not vpath.is_file():
        probs.append(f"{tmod.VARS} missing: run make build")
    else:
        import yaml
        data = yaml.safe_load(vpath.read_text(encoding="utf-8")) or {}
        if data != tmod.vars_data(lab, reg):
            probs.append(f"{tmod.VARS} differs from the registry: run make build")
    for pb in ("ticket_inject.yml", "ticket_verify.yml", "ticket_restore.yml"):
        if pb not in denv["playbooks"]:
            probs.append(f"ansible/playbooks/{pb} missing")
    ready = [t for t in reg if t["status"] == "ready"]
    return result(sorted(set(probs)), info=[
        f"{len(reg)} tickets ({len(ready)} ready: {', '.join(t['id'] for t in ready)}); {n_checks} ticket checks and probes "
        f"PASS on their SAMPLE and FAIL on the fault SAMPLE and on empty output; {n_replay} fix replays (registry and "
        f"solution ios blocks) turn the faulted configuration into golden; {n_host} host steps; the solutions answer all "
        f"{n_evid} commands of the evidence lists; {n_docs} documents: "
        f"{cnt['cmd']} device and {cnt['lin']} host commands, {cnt['addr']} address references, {cnt['sample']} output "
        f"blocks labelled SAMPLE; no inject line in any ticket.md"])


# =========================================================================== report
# =========================================================================== S4-3 packet capture exercises
CAPTURE_README_SECTIONS = ("## Blueprint", "## Capture points", "## Before you start", "## Steps", "## Questions",
                           "## Restore", "## Success criteria")
CAPTURE_ANSWER_SECTIONS = ("## Answers", "## Device evidence", "## Exam lesson")
# Well-known groups the capture documents name (all routers = HSRP version 1, OSPF AllSPFRouters and AllDRouters, VRRP,
# HSRP version 2); every other IPv4 address follows the plan rules of G45.
CAPTURE_MULTICAST = {"224.0.0.2", "224.0.0.5", "224.0.0.6", "224.0.0.18", "224.0.0.102"}
TSHARK_DOC_VERSION = "4.2.2"        # the version the SAMPLE decodes name (Ubuntu 24.04 package, CI runner)
TSHARK_PREFS = {"tacplus.key"}      # the only preference an answer may set (C06 decodes TACACS+ with the lab key)
WORKSTATION_COMMANDS = {"tshark"}


def tool_env(home):
    env = dict(os.environ)
    env.update({"HOME": str(home), "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8"})
    return env


def tshark_version():
    path = shutil.which("tshark")
    if not path:
        return None
    out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=60).stdout
    m = re.search(r"TShark \(Wireshark\) (\d+\.\d+\.\d+)", out)
    return m.group(1) if m else "?"


def md_section(text, head):
    """Body of a `## ` section of a Markdown document ('' when the heading is missing)."""
    if head + "\n" not in text:
        return ""
    return text.split(head + "\n", 1)[1].split("\n## ", 1)[0]


def tshark_args_problem(args, files):
    """None, or why a documented tshark command breaks the answer-key rules of G48."""
    if not args or args[0] != "tshark":
        return "not a tshark command"
    reads, i = [], 1
    while i < len(args):
        opt = args[i]
        if opt not in ("-r", "-Y", "-T", "-E", "-e", "-o") or i + 1 >= len(args):
            return f"option {opt!r} is not allowed (only -r, -Y, -T fields, -E header=y, -e, -o)"
        val = args[i + 1]
        if opt == "-r":
            reads.append(val)
        elif opt == "-T" and val != "fields":
            return "-T must be fields"
        elif opt == "-E" and val != "header=y":
            return "-E must be header=y"
        elif opt == "-o" and val.split(":", 1)[0] not in TSHARK_PREFS:
            return f"preference {val.split(':', 1)[0]} is not allowed (only {', '.join(sorted(TSHARK_PREFS))})"
        i += 2
    if len(reads) != 1 or reads[0] not in files:
        return f"must read exactly one capture file of the exercise ({', '.join(sorted(files))})"
    if "-T" not in args or "-e" not in args:
        return "must print fields (-T fields -e ...)"
    return None


def run_tshark(tshark, args, cwd, home):
    """(output lines without trailing blanks, error) of a documented tshark command run on the synthetic frames."""
    try:
        cp = subprocess.run([tshark] + args[1:], cwd=str(cwd), capture_output=True, text=True, timeout=120,
                            env=tool_env(home))
    except subprocess.TimeoutExpired:
        return [], "timeout"
    if cp.returncode != 0:
        # Drop the root-user warning (CI and the sandbox run as root) so the message shows the real error.
        err = [x for x in cp.stderr.splitlines() if x.strip() and not x.startswith("Running as user")]
        return [], " ".join(" ".join(err).split())[:240] or f"exit {cp.returncode}"
    lines = [x.rstrip() for x in cp.stdout.splitlines()]
    while lines and not lines[-1]:
        lines.pop()
    return lines, None


def bpf_count(tcpdump, path, bpf, home):
    """(frames a BPF capture filter keeps, error), with the filter compiled and applied offline by tcpdump."""
    try:
        cp = subprocess.run([tcpdump, "--count", "-r", str(path), bpf], capture_output=True, text=True, timeout=60,
                            env=tool_env(home))
    except subprocess.TimeoutExpired:
        return 0, "timeout"
    m = re.search(r"^(\d+) packets?$", cp.stdout, re.M)
    if cp.returncode != 0 or not m:
        return 0, (cp.stderr.strip().splitlines() or [f"exit {cp.returncode}"])[-1]
    return int(m.group(1)), None


def pcap_frames(path):
    from scapy.utils import PcapReader
    with PcapReader(str(path)) as rd:
        return sum(1 for _ in rd)


def link_problems(rel, text):
    """Relative Markdown links of a generated document that point to no file."""
    probs, base = [], (ROOT / rel).parent
    for m in re.finditer(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", text):
        target = m.group(1)
        if re.match(r"^[a-z]+:", target):
            continue
        if not (base / target).exists():
            probs.append(f"{rel}: link {target} points to no file")
    return probs


def shut_interfaces(text, word):
    """{(device, interface)} of the ios blocks of a text that contain `word` (shutdown / no shutdown) under it."""
    out, dev = set(), None
    for lang, body, before in md_blocks(text):
        on = re.findall(r"On \*\*([A-Z0-9-]+)\*\*", before)
        if on:
            dev = on[-1]
        if lang != "ios":
            continue
        itf = None
        for line in body:
            m = re.match(r"^interface (\S+)$", line.strip())
            if m:
                itf = m.group(1)
            elif line.strip() == word and itf:
                out.add((dev, itf))
    return out


@gate("G48", "Docs", "Capture exercises: registry valid; README and answers complete; every tshark command runs on frames "
                     "built from the design and prints its SAMPLE; every BPF compiles and keeps those frames")
def g_captures(lab):
    import captures
    try:
        reg = captures.registry(lab)
    except captures.CaptureError as exc:
        return result([f"inventory captures: {exc}"])
    if not reg:
        return result([], na=True, info=["no capture exercise in the inventory yet"])
    probs = []
    ready = [x for x in reg if x["status"] == "ready"]
    if not captures.MIN_EXERCISES <= len(ready) <= captures.MAX_EXERCISES:
        probs.append(f"{len(ready)} ready capture exercises: the S4-3 brief asks for "
                     f"{captures.MIN_EXERCISES}-{captures.MAX_EXERCISES}")
    have = {x["topic"] for x in ready}
    for topic, title in captures.BRIEF_TOPICS.items():
        if topic not in have:
            probs.append(f"no ready capture exercise for the S4-3 brief topic {title!r}")
    tools = {t: shutil.which(t) for t in ("tshark", "tcpdump")}
    missing = [t for t, p in tools.items() if not p]
    try:
        import scapy  # noqa: F401
    except ImportError:
        missing.append("scapy")
    if missing:
        return result(probs + [f"{', '.join(missing)} missing: run make deps and make service-tools"])
    version = tshark_version()
    denv = doc_env(lab, [m["id"] for m in startstates.registry(lab, ROOT)], ticket_ids(lab))
    denv["known"] = set(denv["known"]) | CAPTURE_MULTICAST
    denv["workstation"] = captures.WORKSTATION
    matrix = {m["leaf_id"]: m for m in read_csv("coverage-matrix.csv") or []}
    idx = ROOT / captures.INDEX
    index = idx.read_text(encoding="utf-8") if idx.is_file() else ""
    if not index:
        probs.append(f"{captures.INDEX} missing: run make build")
    else:
        probs += doc_problems(lab, captures.INDEX, index, denv)[0] + link_problems(captures.INDEX, index)
    n_cmd = n_rows = n_bpf = n_frames = n_q = 0
    with tempfile.TemporaryDirectory(prefix="g48-") as tmpdir:
        tmp = Path(tmpdir)
        for cap in ready:
            cid = cap["id"]
            base = f"{captures.OUT_DIR}/{cap['dir']}"
            if index and f"]({cap['dir']}/README.md)" not in index:
                probs.append(f"{captures.INDEX}: no link to {base}/README.md")
            tdir = ROOT / "generator" / "templates" / captures.TEMPLATE_DIR / cid
            if not (tdir / "README.md.j2").is_file():
                probs.append(f"{cid} is ready but has no templates in generator/templates/{captures.TEMPLATE_DIR}/{cid}/")
                continue
            docs = {}
            for d in captures.DOCS:
                p = ROOT / base / d
                docs[d] = p.read_text(encoding="utf-8") if p.is_file() else ""
                if not docs[d]:
                    probs.append(f"{base}/{d} missing: run make build")
            if not all(docs.values()):
                continue
            readme, answers = docs["README.md"], docs["answers.md"]
            for d, secs in (("README.md", CAPTURE_README_SECTIONS), ("answers.md", CAPTURE_ANSWER_SECTIONS)):
                pos = [docs[d].find(h + "\n") for h in secs]
                if -1 in pos or pos != sorted(pos):
                    probs.append(f"{base}/{d}: sections must be, in order: {', '.join(secs)}")
            bp = md_section(readme, "## Blueprint")
            for leaf in cap["leaves"]:
                if not re.search(rf"^\| {re.escape(leaf)} \|", bp, re.M):
                    probs.append(f"{base}/README.md: leaf {leaf} missing from the Blueprint section")
            table = md_section(readme, "## Capture points")
            for p in cap["points"]:
                if (f"| {p['n']} | {p['id']} | {p['node']} {p['ifname']} |" not in table or f"`{p['bpf']}`" not in table
                        or f"`{p['file']}`" not in table):
                    probs.append(f"{base}/README.md: capture point {p['n']} ({p['node']} {p['ifname']}) is not in the "
                                 "Capture points table")
            questions = re.findall(r"(?m)^(\d+)\. ", md_section(readme, "## Questions"))
            answered = re.findall(r"(?m)^### (\d+)\. ", md_section(answers, "## Answers"))
            n_q += len(questions)
            if not questions or questions != [str(i) for i in range(1, len(questions) + 1)] or answered != questions:
                probs.append(f"{base}: questions {', '.join(questions) or 'none'} but answers {', '.join(answered) or 'none'} "
                             "(one `### N.` answer per question, in order)")
            for d, text in docs.items():
                probs += doc_problems(lab, f"{base}/{d}", text, denv)[0] + link_problems(f"{base}/{d}", text)
            for dev, itf in sorted(shut_interfaces(md_section(readme, "## Steps"), "shutdown")
                                   - shut_interfaces(md_section(readme, "## Restore"), "no shutdown")):
                probs.append(f"{base}/README.md: the Steps shut {dev} {itf} but the Restore section does not re-enable it")
            for leaf in cap["leaves"]:
                row = matrix.get(leaf)
                if row is None or f"{cid} " not in row.get("hands_on_task", ""):
                    probs.append(f"{cid}: coverage-matrix.csv row {leaf} must name {cid} in hands_on_task")
            # --- synthetic frames: every capture filter keeps them, every answer command prints its SAMPLE
            out = tmp / cid
            out.mkdir()
            try:
                paths = {p.name: p for p in captures.write_pcaps(lab, {}, ROOT, cid, out)}
            except Exception as exc:  # a builder that crashes is a failing exercise
                probs.append(f"{cid}: synthetic frames: {type(exc).__name__}: {exc}")
                continue
            files = {p["file"] for p in cap["points"]}
            if set(paths) != files:
                probs.append(f"{cid}: frames built for {', '.join(sorted(paths))} but the capture points save "
                             f"{', '.join(sorted(files))}")
            for p in cap["points"]:
                if p["file"] not in paths:
                    continue
                total = pcap_frames(paths[p["file"]])
                kept, err = bpf_count(tools["tcpdump"], paths[p["file"]], p["bpf"], tmp)
                n_bpf += 1
                n_frames += total
                if err:
                    probs.append(f"{cid} point {p['n']}: BPF `{p['bpf']}` does not compile: {err}")
                elif kept != total:
                    probs.append(f"{cid} point {p['n']}: BPF `{p['bpf']}` keeps {kept} of the {total} frames the answers read")
            blocks = md_blocks(answers)
            mine = 0
            for i, (lang, body, _) in enumerate(blocks):
                lines = [x for x in body if x.strip()]
                if lang != "console" or not any(x.startswith(captures.WORKSTATION + " ") for x in lines):
                    continue
                if len(lines) != 1:
                    probs.append(f"{base}/answers.md: a workstation block holds one tshark command, followed by its SAMPLE")
                    continue
                cmd = lines[0][len(captures.WORKSTATION) + 1:]
                short = cmd if len(cmd) <= 70 else cmd[:67] + "..."
                mine += 1
                try:
                    args = shlex.split(cmd)
                except ValueError as exc:
                    probs.append(f"{base}/answers.md: `{short}`: {exc}")
                    continue
                prob = tshark_args_problem(args, files)
                if prob:
                    probs.append(f"{base}/answers.md: `{short}`: {prob}")
                    continue
                nxt = blocks[i + 1] if i + 1 < len(blocks) else None
                if nxt is None or nxt[0] != "text":
                    probs.append(f"{base}/answers.md: `{short}` is not followed by its SAMPLE output block")
                    continue
                want = [x.rstrip() for x in nxt[1]]
                got, err = run_tshark(tools["tshark"], args, out, tmp)
                if err:
                    probs.append(f"{base}/answers.md: `{short}`: tshark failed: {err}")
                    continue
                n_cmd += 1
                n_rows += len(want)
                if got != want:
                    k = next(j for j in range(max(len(got), len(want))) if j >= len(got) or j >= len(want) or got[j] != want[j])
                    probs.append(f"{base}/answers.md: `{short}`: tshark prints {len(got)} lines, the SAMPLE has {len(want)}; "
                                 f"line {k + 1}: tshark {got[k] if k < len(got) else '(none)'!r}, SAMPLE "
                                 f"{want[k] if k < len(want) else '(none)'!r}"
                                 + (f" (tshark {version}; the answers show {TSHARK_DOC_VERSION})" if version != TSHARK_DOC_VERSION else ""))
            if not mine:
                probs.append(f"{base}/answers.md: no tshark command")
    return result(probs, info=[f"{len(ready)} exercises, {n_q} questions; {n_cmd} tshark commands print their SAMPLE "
                               f"({n_rows} lines, tshark {version}); {n_bpf} capture filters keep all {n_frames} synthetic frames"])


# S4-4: sections of the Ansible exercises, in order
ANSIBLE_README_SECTIONS = ("## Blueprint", "## Files and targets", "## Before you start", "## Steps", "## Questions",
                           "## Restore", "## Success criteria")
ANSIBLE_ANSWER_SECTIONS = ("## Walkthrough", "## Answers", "## Exam lesson")
ANSIBLE_CLI_OPTIONS = {"--syntax-check", "--check", "--diff", "--limit", "-l", "-v"}
# Addresses the exercises use on purpose because no node has them (documentation range 192.0.2.0/24)
ANSIBLE_UNUSED = {"192.0.2.51", "192.0.2.99"}


def inventory_groups():
    """{group or host: set of hosts} of ansible/inventory/hosts.yml."""
    data = yaml.safe_load((ROOT / "ansible" / "inventory" / "hosts.yml").read_text(encoding="utf-8"))
    out = {}

    def walk(name, node):
        node = node or {}
        hosts = set(node.get("hosts") or {})
        for g, sub in (node.get("children") or {}).items():
            hosts |= walk(g, sub)
        out[name] = hosts
        out.update({h: {h} for h in hosts})
        return hosts

    for top, node in data.items():
        walk(top, node)
    return out


def pattern_hosts(pattern, groups):
    """Hosts of an Ansible pattern: `a,b` and `a:b` are a union, `&b` an intersection, `!b` a difference."""
    parts = re.split(r"[,:]", pattern)
    hosts = set().union(*(groups[p] for p in parts if p[0] not in "&!"))
    for p in parts:
        if p[0] == "&":
            hosts &= groups[p[1:]]
        elif p[0] == "!":
            hosts -= groups[p[1:]]
    return hosts


def playbook_option_problems(rel, text):
    """Every `-e name=` of a documented ansible-playbook command must be a variable of that playbook."""
    probs = []
    for m in re.finditer(r"(?m)^\S+@ANSIBLE1:\S*\$ ansible-playbook playbooks/(\S+\.yml)(.*)$", text):
        path = ROOT / "ansible" / "playbooks" / m[1]
        if not path.is_file():
            continue                # doc_problems reports it
        body = path.read_text(encoding="utf-8")
        for sub in re.findall(r"import_playbook: (\S+)", body):
            body += (path.parent / sub).read_text(encoding="utf-8")
        try:
            words = shlex.split(m[2])
        except ValueError as exc:
            probs.append(f"{rel}: `{m[0][:90]}`: {exc}")
            continue
        for i, w in enumerate(words):
            if w == "-e" and i + 1 < len(words):
                names = json.loads(words[i + 1]) if words[i + 1].startswith("{") else [words[i + 1].split("=", 1)[0]]
                probs += [f"{rel}: {m[1]} has no option {n}" for n in names if not re.search(rf"\b{re.escape(n)}\b", body)]
            elif w.startswith("-") and w != "-e" and w not in ANSIBLE_CLI_OPTIONS:
                probs.append(f"{rel}: ansible-playbook option {w} is not one the documents use")
    return probs


@gate("G49", "Docs", "Ansible exercises: brief topics; every evidence set and ad-hoc command fits the golden configuration of "
                     "its devices; documents complete; options, devices and addresses exist; output SAMPLE; coverage rows")
def g_automation(lab):
    import automation
    try:
        reg = automation.registry(lab)
    except automation.AutomationError as exc:
        return result([f"inventory automation: {exc}"])
    if not reg:
        return result([], na=True, info=["no Ansible exercise in the inventory yet"])
    probs = []
    ready = [x for x in reg["exercises"] if x["status"] == "ready"]
    have = {x["topic"] for x in ready}
    probs += [f"no ready Ansible exercise for the S4-4 brief topic {title!r}"
              for topic, title in automation.BRIEF_TOPICS.items() if topic not in have]
    # --- evidence sets: the generated vars file, every command on every device of its set
    vars_path = ROOT / automation.VARS
    sets = (yaml.safe_load(vars_path.read_text(encoding="utf-8")) or {}).get("netops_sets", {}) if vars_path.is_file() else {}
    n_set = 0
    for s in reg["sets"]:
        devs = (sets.get(s["id"]) or {}).get("devices") or {}
        if not devs:
            probs.append(f"evidence set {s['id']}: no device in {automation.VARS} (run make build)")
        used = {c for cmds in devs.values() for c in cmds}
        probs += [f"evidence set {s['id']}: `{c['cmd']}` fits no device" for c in s["commands"] if c["cmd"] not in used]
        for dev, cmds in devs.items():
            n_set += len(cmds)
            probs += [f"evidence set {s['id']}: {p}" for p in
                      (module_command_problem(dev, c, golden_cfg(dev)) for c in cmds) if p]
    # --- ad-hoc cookbook: options, hosts, the IOS command on every host, all five domains
    hosts, groups = ansible_inventory_names()
    members = inventory_groups()
    for h in reg["adhoc"]:
        bad = adhoc_problems(shlex.split(h["line"]), hosts, groups)
        probs += [f"{h['id']}: {p}" for p in bad]
        if not bad:
            targets = pattern_hosts(h["target"], members)
            if not targets:
                probs.append(f"{h['id']}: {h['target']} matches no device")
            for dev in sorted(targets):
                probs += [f"{h['id']}: {p}" for p in
                          (module_command_problem(dev, c, golden_cfg(dev)) for c in h.get("commands") or []) if p]
    domains = {leaf.split(".")[0] for h in reg["adhoc"] for leaf in h["leaves"]}
    probs += [f"the ad-hoc cookbook has no command for domain {d}" for d in "12345" if d not in domains]
    # --- documents
    denv = doc_env(lab, [m["id"] for m in startstates.registry(lab, ROOT)], ticket_ids(lab))
    denv["known"] = set(denv["known"]) | ANSIBLE_UNUSED
    denv["inv_hosts"] = set(denv["inv_hosts"]) | {"SITE_HQ"}      # A02: a pattern without a host, on purpose
    matrix = {m["leaf_id"]: m for m in read_csv("coverage-matrix.csv") or []}

    def read(rel):
        p = ROOT / rel
        if not p.is_file():
            probs.append(f"{rel} missing: run make build")
            return ""
        text = p.read_text(encoding="utf-8")
        probs.extend(doc_problems(lab, rel, text, denv)[0] + link_problems(rel, text) + playbook_option_problems(rel, text))
        return text

    index, cookbook = read(automation.INDEX), read(automation.COOKBOOK)
    for h in reg["adhoc"]:
        if cookbook and f"### {h['id']} {h['ask']}\n" not in cookbook:
            probs.append(f"{automation.COOKBOOK}: {h['id']} missing")
    probs += [f"{automation.INDEX}: evidence set {s['id']} missing" for s in reg["sets"] if index and f"| `{s['id']}` |" not in index]
    n_q = 0
    for x in ready:
        base = f"{automation.OUT_DIR}/{x['dir']}"
        if index and f"]({x['dir']}/README.md)" not in index:
            probs.append(f"{automation.INDEX}: no link to {base}/README.md")
        if not (ROOT / "generator" / "templates" / automation.TEMPLATE_DIR / x["id"] / "README.md.j2").is_file():
            probs.append(f"{x['id']} is ready but has no templates in generator/templates/{automation.TEMPLATE_DIR}/{x['id']}/")
            continue
        readme, answers = read(f"{base}/README.md"), read(f"{base}/answers.md")
        if not readme or not answers:
            continue
        for d, text, secs in (("README.md", readme, ANSIBLE_README_SECTIONS), ("answers.md", answers, ANSIBLE_ANSWER_SECTIONS)):
            pos = [text.find(h + "\n") for h in secs]
            if -1 in pos or pos != sorted(pos):
                probs.append(f"{base}/{d}: sections must be, in order: {', '.join(secs)}")
        for leaf in x["leaves"]:
            if not re.search(rf"^\| {re.escape(leaf)} \|", md_section(readme, "## Blueprint"), re.M):
                probs.append(f"{base}/README.md: leaf {leaf} missing from the Blueprint section")
            if f"{x['id']} " not in matrix.get(leaf, {}).get("hands_on_task", ""):
                probs.append(f"{x['id']}: coverage-matrix.csv row {leaf} must name {x['id']} in hands_on_task")
        questions = re.findall(r"(?m)^(\d+)\. ", md_section(readme, "## Questions"))
        answered = re.findall(r"(?m)^### (\d+)\. ", md_section(answers, "## Answers"))
        n_q += len(questions)
        if not questions or questions != [str(i) for i in range(1, len(questions) + 1)] or answered != questions:
            probs.append(f"{base}: questions {', '.join(questions) or 'none'} but answers {', '.join(answered) or 'none'} "
                         "(one `### N.` answer per question, in order)")
        for dev, itf in sorted(adhoc_shut(answers, "shutdown") - adhoc_shut(answers, "no shutdown")):
            probs.append(f"{base}/answers.md: shuts {dev} {itf} and does not enable it again")
    return result(probs, info=[f"{len(ready)} exercises, {n_q} questions; {len(reg['sets'])} evidence sets ({n_set} device commands); "
                               f"{len(reg['adhoc'])} ad-hoc commands on golden configurations of all 5 domains"])


def adhoc_shut(text, word):
    """{(device, interface)} an ad-hoc ios_config command sets to `word` (shutdown or no shutdown)."""
    return set(re.findall(rf"ansible (\S+) -m cisco\.ios\.ios_config -a \"parents='interface (\S+)' lines='{word}'\"", text))


def netops_verdict_problems():
    """backup_verify of the filter plugin must reject a changed, a missing and an empty file on SFTP1."""
    spec = importlib.util.spec_from_file_location("netops", ROOT / "ansible" / "playbooks" / "filter_plugins" / "netops.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rows = [{"host": "CORE1", "sender": "device", "ok": True, "note": ""}]
    good = "Building configuration...\n\nCurrent configuration : 99 bytes\n!\nhostname CORE1\n!\nend\n"
    cases = [("the same configuration", {"CORE1": "!\nhostname CORE1\nend\n"}, True),
             ("a changed line", {"CORE1": "hostname CORE2\n"}, False), ("no file", {}, False), ("an empty file", {"CORE1": ""}, False)]
    return [f"filter backup_verify: {what} must be {'accepted' if want else 'rejected'}"
            for what, remote, want in cases if mod.backup_verify(rows, {"CORE1": good}, remote)[0]["ok"] is not want]


def automation_faults(sim):
    """The FAIL verdicts of the playbooks: they must report what is wrong and end with an error."""
    probs = netops_verdict_problems()
    sim.sftp1.up = False                    # the devices cannot open a session to SFTP1; ANSIBLE1 still can
    play = "ansible-playbook playbooks/"
    cases = [
        ("a device without SSH", play + "collect_show.yml -e collect_set=l2 -e collect_target=ACC1,ACC2", 2,
         ["- PASS ACC1 3/3 yes", "- FAIL ACC2 0 no no SSH login from ANSIBLE1", "COLLECT-SHOW FAIL: 1 of 2 device(s) complete"]),
        ("the beta device without SSH", play + "collect_show.yml -e collect_set=logs -e collect_target=ACC1,WLC1", 0,
         ["- WARN WLC1 0 no no SSH login from ANSIBLE1", "COLLECT-SHOW PASS: 1 of 2 device(s) complete"]),
        ("a command that is not a show command", play + "collect_show.yml -e '{\"collect_commands\": [\"reload\"]}'", 2,
         ["Not a show or dir command: reload"]),
        ("a device that cannot reach SFTP1", play + "backup_config.yml -e backup_target=CORE1", 2,
         ["FAIL CORE1 device 0 copy to SFTP1 failed", "BACKUP-CONFIG FAIL: 0 of 1 configuration(s)"]),
    ]
    for what, cmd, want_rc, want in cases:
        rc, out, _ = sim.run(cmd)
        text = " ".join(out.split())
        if rc != want_rc:
            probs.append(f"{what}: exit status {rc}, expected {want_rc}")
        probs += [f"{what}: the report has no {w!r}" for w in want if w not in text]
    for dev in sim.devices.values():
        if "reload" in dev.commands:
            probs.append(f"{dev.name} received the refused command")
        if not dev.is_golden():
            probs.append(f"{dev.name}: a read-only playbook changed the configuration")
    return probs, len(cases), 0


def cookbook_runs(sim, entries):
    """Every ad-hoc command of the cookbook: exit status 0 and one result per matched device."""
    probs = []
    members = inventory_groups()
    for h in entries:
        rc, out, err = sim.run(h["line"])
        got = set(re.findall(r"(?m)^(\S+) \| (?:SUCCESS|CHANGED)", out))
        want = pattern_hosts(h["target"], members)
        if rc or got != want:
            probs.append(f"{h['id']} `{h['line'][:100]}`: exit status {rc}; "
                         + (f"no result from {', '.join(sorted(want - got))}: " if want - got else "")
                         + iossim.last_message(out + err))
        if h.get("check") and re.search(r"(?m)^\S+ \| CHANGED", out):
            probs.append(f"{h['id']}: the golden configuration of a device lacks the line this check asks for")
    return probs, len(entries), 0


@gate("G50", "Docs", "Ansible runs: every command of the answer keys and of the ad-hoc cookbook works on simulated devices and "
                     "prints its SAMPLE; ticket inject, repair, verify and restore; playbooks report failures as FAIL")
def g_automation_runs(lab):
    import concurrent.futures

    import automation
    reg = automation.registry(lab)
    if not reg:
        return result([], na=True, info=["no Ansible exercise in the inventory yet"])
    missing = [t for t in ("sshpass", "ssh", "scp", "sftp", "ansible-playbook")
               if not (shutil.which(t) or (Path(sys.executable).parent / t).is_file())]
    for mod in ("paramiko", "pylibsshext"):
        if importlib.util.find_spec(mod) is None:
            missing.append(mod)
    if missing:
        return result([f"{', '.join(missing)} missing: run make deps and make service-tools"])
    outputs = iossim.sample_outputs(lab)
    samples = golden.build(lab)[1]["devices"]
    jobs = {}
    for x in reg["exercises"]:
        path = ROOT / automation.OUT_DIR / x["dir"] / "answers.md"
        if x["status"] == "ready" and path.is_file():
            blocks = list(md_blocks(path.read_text(encoding="utf-8")))
            jobs[x["id"]] = (lambda sim, b=blocks: sim.play(b),
                             {"ticket": x.get("ticket"), "changed": automation.changed_sample(lab, samples, x)})
    import aiops
    ai = aiops.registry(lab)
    path = ROOT / aiops.OUT_DIR / "assisted-troubleshooting-answers.md"
    if ai and path.is_file():               # S4-5: the AI-assisted troubleshooting exercise, from inject to restore
        changed = {(c["device"], c["cmd"]): outputs[c["device"]][c["cmd"]].replace(c["old"], c["new"]) for c in ai["changed"]}
        jobs[ai["exercise"]["id"]] = (lambda sim, b=list(md_blocks(path.read_text(encoding="utf-8"))): sim.play(b),
                                      {"ticket": ai["exercise"]["ticket"], "changed": changed})
    m23 = next((m for m in lab.data["modules"] if m["id"] == "M23"), None)
    path = ROOT / "labs" / m23["dir"] / "verify.md" if m23 else None
    if path and path.is_file():             # module M23 documents collect_show.yml too
        section = md_section(path.read_text(encoding="utf-8"), "## 6. Playbook (task 6)")
        jobs["M23"] = (lambda sim, b=list(md_blocks(section)): sim.play(b), {})
    half = (len(reg["adhoc"]) + 1) // 2
    jobs["cookbook 1"] = (lambda sim: cookbook_runs(sim, reg["adhoc"][:half]), {})
    jobs["cookbook 2"] = (lambda sim: cookbook_runs(sim, reg["adhoc"][half:]), {})
    jobs["faults"] = (automation_faults, {"down": ("ACC2", "WLC1")})
    only = os.environ.get("AUTOMATION_RUNS")            # self-test and debugging: some of the runs
    if only:
        jobs = {k: v for k, v in jobs.items() if k in only.split(",")}

    def known(dev, cmd):
        return module_command_problem(dev, cmd, golden_cfg(dev)) is None

    def play(name):
        fn, kwargs = jobs[name]
        with iossim.SimLab(lab, ROOT, tmp / name.replace(" ", "-"), outputs, known, **kwargs) as sim:
            return fn(sim)

    probs, n_cmd, n_lines = [], 0, 0
    with tempfile.TemporaryDirectory(prefix="g50-") as tmpdir:
        tmp = Path(tmpdir)
        for name in jobs:
            (tmp / name.replace(" ", "-")).mkdir()
        # the longest runs (the tickets, X01 and A06) start first
        order = sorted(jobs, key=lambda k: (k[0] not in "AX" or not k[1:].isdigit(), k[0] != "X", -int(k[1:]) if k[1:].isdigit() else 0))
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(max(os.cpu_count() or 2, 2), 6)) as pool:
            for name, out in zip(order, pool.map(play, order)):
                p2, a, b = out
                probs += [f"{name}: {p}" for p in p2]
                n_cmd, n_lines = n_cmd + a, n_lines + b
    return result(probs, info=[f"{'only ' + only + ': ' if only else ''}{len(jobs)} runs on simulated devices: {n_cmd} commands, "
                               f"{n_lines} SAMPLE lines found in their output; ansible-core {versions()[4][1]}"])


# ------------------------------------------------------------------ S4-5: AI-Ops
NEUTRAL_SECRET = "LabOnly-"


def _strings(value):
    """Every string in nested lists and dictionaries."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return [value] if isinstance(value, str) else []


# Host commands of the ai-ops documents besides LINUX_COMMANDS.
AIOPS_LINUX = {"python3", "echo", "rm", "diff"}
AIOPS_SECTIONS = {
    "README.md": ["## Contents", "## The data policy", "## Using sanitize.py"],
    "agentic-ai.md": ["## 2. The loop: observe, reason, act", "## 4. One case, played by hand", "## 5. Guardrails",
                      "## 6. Human approval", "## 7. The audit log", "## 8. Risks and what helps", "## Check yourself", "## Sources"],
    "prompt-drills.md": ["## Data classification", "## Output format", "## Persona", "## Instructions"],
    "output-reviews.md": ["## A short form for every AI answer"],
    "assisted-troubleshooting.md": ["## Files and targets", "## Before you start", "## Steps", "## Questions", "## Success criteria"],
    "assisted-troubleshooting-answers.md": ["## Walkthrough", "## Answers", "## Exam lesson"],
}
AIOPS_STEPS = ("### 2. Observe", "### 3. Clean the evidence and write the prompt", "### 5. Check every statement on the devices",
               "### 6. Decide, approve, apply")


def html_problems(rel, text):
    """`<NAME>` outside code: GitHub reads it as an HTML element and shows nothing."""
    text = re.sub(r"(?ms)^```.*?^```|<!--.*?-->", "", text)
    text = re.sub(r"`[^`\n]*`", "", text)
    return [f"{rel}: {m[0]} outside a code span disappears on GitHub" for m in re.finditer(r"<(?!/?(?:details|summary)>)/?[A-Za-z][^>\n]*>", text)]


def drill_problems(drills, reg, tool):
    """Problems of the prompt drills: number, components, options, reasons, letters, length, data in the options."""
    import aiops
    probs, per = [], len(aiops.LETTERS)
    if [d["id"] for d in drills] != [f"P{i:02d}" for i in range(1, reg["prompts"] + 1)]:
        probs.append(f"prompt drills must be P01-P{reg['prompts']:02d} in order")
    ids = [c["id"] for c in reg["components"]]
    count = {i: sum(d["component"] == i for d in drills) for i in ids}
    if set(count.values()) != {reg["prompts"] // len(ids)} or any(d["component"] not in ids for d in drills):
        probs.append(f"prompt drills per component: {count}")
    for d in drills:
        if set(d["options"]) != set(aiops.LETTERS) or set(d["why"]) != set(aiops.LETTERS) or d["answer"] not in aiops.LETTERS:
            probs.append(f"{d['id']}: options A-D, one reason for each and one answer")
            continue
        if len({" ".join(o.split()) for o in d["options"].values()}) != per:
            probs.append(f"{d['id']}: two options are the same")
        probs += [f"{d['id']}: no real reason for option {k}" for k, v in d["why"].items() if len(v) < 40]
        probs += [f"{d['id']}: {k} is empty" for k in ("title", "tool", "situation", "habit") if not d.get(k)]
        cited = {int(n) for o in d["options"].values() for n in re.findall(r"\[excerpt (\d)", o)}
        have = set(range(1, len(d.get("excerpts", [])) + 1))
        if d["component"] != "classification" and cited != have or not cited <= have:
            probs.append(f"{d['id']}: the options cite excerpts {sorted(cited)}, the drill shows {sorted(have)}")
        # the best prompt must be one the data policy allows: neither its text nor its excerpts lose anything in sanitize.py
        best = d["options"][d["answer"]]
        sent = [best] + [d["excerpts"][int(n) - 1]["text"] for n in re.findall(r"\[excerpt (\d)", best)]
        strict = d["tool"].startswith("a public")
        if tool.Sanitizer(strict).clean(*sent) != sent:
            probs.append(f"{d['id']}: the best prompt sends data that sanitize.py{' --strict' if strict else ''} would replace")
    letters = {k: sum(d["answer"] == k for d in drills) for k in aiops.LETTERS}
    if min(letters.values()) < len(drills) // per - 1 or max(letters.values()) > len(drills) // per + 1:
        probs.append(f"the best answers are not spread over the letters: {letters}")
    longest = sum(max(d["options"], key=lambda k, d=d: len(d["options"][k])) == d["answer"] for d in drills if d["answer"] in d["options"])
    if longest > len(drills) * 2 // 5:
        probs.append(f"in {longest} of {len(drills)} drills the best prompt is the longest one: length must not give the answer away")
    # the class drills must show what the policy forbids: at least three offer a raw excerpt the tool changes
    raw = [d["id"] for d in drills if d["component"] == "classification"
           and any(tool.Sanitizer().clean(e["text"])[0] != e["text"] for e in d.get("excerpts", []))]
    if len(raw) < 3:
        probs.append(f"only {len(raw)} classification drills show data that sanitize.py must replace")
    return probs


def review_problems(lab, reviews, reg):
    """Problems of the output reviews: number, verdicts, the proving lines, the repair against the ticket."""
    import aiops
    probs = []
    if [r["id"] for r in reviews] != [f"R{i:02d}" for i in range(1, reg["reviews"] + 1)]:
        probs.append(f"output reviews must be R01-R{reg['reviews']:02d} in order")
    tickets_ = {t["id"]: t for t in lab.data["tickets"]}
    for r in reviews:
        text = "\n".join(e["text"] for e in r["evidence"])
        kinds = {k: [c["verdict"] for c in r["claims"] if c["kind"] == k] for k in ("fact", "action")}
        if set(kinds["fact"]) - set(aiops.FACT_VERDICTS) or set(kinds["action"]) - set(aiops.ACTION_VERDICTS):
            probs.append(f"{r['id']}: unknown verdict in {kinds}")
        if "supported" not in kinds["fact"] or not {"contradicted", "not shown"} & set(kinds["fact"]) or not kinds["action"]:
            probs.append(f"{r['id']}: needs a supported fact, a wrong or unproven one and a recommendation")
        for i, c in enumerate(r["claims"], 1):
            if c["verdict"] in ("supported", "contradicted") and not c.get("proof"):
                probs.append(f"{r['id']} statement {i}: {c['verdict']} without a proving line")
            if c.get("proof") and c["proof"] not in text:
                probs.append(f"{r['id']} statement {i}: the proof {c['proof']!r} is not in the evidence")
            if c["verdict"] == "not shown" and c.get("proof"):
                probs.append(f"{r['id']} statement {i}: 'not shown' cannot have a proof")
        t = tickets_.get(r["ticket"])
        if not t:
            probs.append(f"{r['id']}: unknown ticket {r['ticket']}")
            continue
        if r["leaf"] not in lab.leaf:
            probs.append(f"{r['id']}: unknown leaf {r['leaf']}")
        # the repair must reach golden: every line of it is in the golden configuration of the device or removes one that is not
        body = [ln for ln in r["fix"]["lines"] if not ln.strip().startswith("!")]
        good = {" ".join(x.split()) for x in golden_cfg(r["fix"]["device"]).splitlines()}
        for ln in body:
            s = " ".join(ln.split())
            if s not in good and not s.startswith("no ") and s != "shutdown":
                probs.append(f"{r['id']}: the repair line `{s}` is not in the golden configuration of {r['fix']['device']}")
            elif s.startswith("no ") and s != "no shutdown" and s[3:] in good:
                probs.append(f"{r['id']}: the repair removes the golden line `{s[3:]}` of {r['fix']['device']}")
    seen = {c["verdict"] for r in reviews for c in r["claims"]}
    probs += [f"no review uses the verdict {v!r}" for v in aiops.FACT_VERDICTS + aiops.ACTION_VERDICTS if v not in seen]
    return probs


@gate("G51", "Docs", "AI-Ops: sanitize.py leaves no secret or public address in any lab configuration; 20 prompt drills and 5 output "
                     "reviews complete and balanced, proofs in the evidence; documents, commands and coverage rows")
def g_aiops(lab):
    import aiops
    import build
    try:
        reg = aiops.registry(lab)
    except aiops.AiopsError as exc:
        return result([f"inventory aiops: {exc}"])
    if not reg:
        return result([], na=True, info=["no AI-Ops section in the inventory yet"])
    tool = aiops.load_tool(ROOT)
    probs = aiops.tool_problems(tool)
    # --- sanitize.py on every text of the lab that an engineer could paste
    creds = lab.data["credentials"]
    secrets = sorted({v.removeprefix("LabOnly-") for v in _strings(creds) if v.startswith("LabOnly-")})
    texts = [p for d in ("configs", "labs/golden", "services/tacacs", "services/radius", "services/bind", "ansible/inventory")
             for p in sorted((ROOT / d).rglob("*")) if p.is_file() and p.name not in ("user-data", "lab-bootstrap.sh")]
    texts += sorted((ROOT / "labs").glob("*/start-state/*.paste.txt"))
    for path in texts:
        probs += aiops.corpus_problems(tool, str(path.relative_to(ROOT)), path.read_text(encoding="utf-8"), secrets)
    if not any(NEUTRAL_SECRET in path.read_text(encoding="utf-8") for path in texts):
        probs.append("the configurations hold no lab-only secret: the check of sanitize.py proves nothing")
    # --- type 7 string of drill P01
    if aiops.type7_decode(aiops.type7(creds["tacacs_key"])) != creds["tacacs_key"]:
        probs.append("aiops.type7(): the string does not decode to the lab key")
    # --- drills and reviews
    files = {f"configs/golden/{p.name}": p.read_text(encoding="utf-8") for p in (ROOT / "configs" / "golden").glob("*.cfg")}
    env = build.jinja_env()
    ctx = aiops.AiopsContext(lab, env, files, ROOT, reg)
    drills, reviews = aiops.drills(env, ROOT, "prompt-drills", ctx), aiops.drills(env, ROOT, "output-reviews", ctx)
    probs += drill_problems(drills, reg, tool) + review_problems(lab, reviews, reg)
    # --- documents
    denv = doc_env(lab, [m["id"] for m in startstates.registry(lab, ROOT)], ticket_ids(lab), LINUX_COMMANDS | AIOPS_LINUX)
    text = {}
    for doc, heads in AIOPS_SECTIONS.items():
        rel = f"{aiops.OUT_DIR}/{doc}"
        if not (ROOT / rel).is_file():
            probs.append(f"{rel} missing: run make build")
            continue
        text[doc] = body = (ROOT / rel).read_text(encoding="utf-8")
        probs += doc_problems(lab, rel, body, denv)[0] + link_problems(rel, body) + playbook_option_problems(rel, body) + html_problems(rel, body)
        pos = [body.find(h + "\n") for h in heads]
        if -1 in pos or pos != sorted(pos):
            probs.append(f"{rel}: sections must be, in order: {', '.join(heads)}")
    index = text.get("README.md", "")
    probs += [f"ai-ops/README.md: no link to {n}" for n in [*list(AIOPS_SECTIONS)[1:], "sanitize.py"] if index and f"]({n})" not in index]
    for word in ("observe", "reason", "act", "guardrail", "approval", "audit log"):         # the S4-5 brief
        if word not in text.get("agentic-ai.md", word).lower():
            probs.append(f"ai-ops/agentic-ai.md: nothing on {word!r} (S4-5 brief)")
    # --- exercise X01
    x, page, answers = reg["exercise"], text.get("assisted-troubleshooting.md", ""), text.get("assisted-troubleshooting-answers.md", "")
    probs += [f"ai-ops/assisted-troubleshooting.md: step {s!r} missing" for s in AIOPS_STEPS if page and s + "\n" not in page]
    questions = re.findall(r"(?m)^(\d+)\. ", md_section(page, "## Questions"))
    answered = re.findall(r"(?m)^### (\d+)\. ", md_section(answers, "## Answers"))
    if not questions or questions != answered:
        probs.append(f"{x['id']}: questions {', '.join(questions) or 'none'} but answers {', '.join(answered) or 'none'}")
    said = re.findall(r"(?m)^(\d+)\. ", ctx.x_answer)
    judged = re.findall(r"(?m)^\| (\d+) [^|]*\| \*\*([a-z ]+)\*\* \| [^|]{20,}\|$", answers)
    if [n for n, _ in judged] != said or {v for _, v in judged} - set(aiops.FACT_VERDICTS + aiops.ACTION_VERDICTS):
        probs.append(f"{x['id']}: the AI answer has statements {', '.join(said)}, the answers judge {', '.join(n for n, _ in judged) or 'none'}")
    if tool.Sanitizer().clean(ctx.x_answer)[0] != ctx.x_answer or page and ctx.name("192.0.2.1") not in page:
        probs.append(f"{x['id']}: the AI answer must use the placeholders of the cleaned evidence")
    for need in ("sanitize.py --map", "sanitize.py --check", "sanitize.py --restore", "ticket_verify.yml", "ticket_restore.yml",
                 "-m cisco.ios.ios_command", "--check\n"):
        if answers and need not in answers:
            probs.append(f"{x['id']}: the walkthrough does not use `{need.strip()}`")
    # --- coverage matrix
    matrix = {m["leaf_id"]: m for m in read_csv("coverage-matrix.csv") or []}
    for leaf in x["leaves"]:
        if f"{x['id']} " not in matrix.get(leaf, {}).get("hands_on_task", ""):
            probs.append(f"coverage-matrix.csv row {leaf} must name {x['id']} in hands_on_task")
    n_claims = sum(len(r["claims"]) for r in reviews)
    return result(probs, info=[f"sanitize.py: {len(texts)} lab files, {len(aiops.CASES)} replaced and {len(aiops.KEPT)} kept formats; "
                               f"{len(drills)} prompt drills, {len(reviews)} output reviews ({n_claims} statements), exercise {x['id']} on {x['ticket']}"])


# =========================================================================== guides (Stage 5)
EXPLAIN_HEAD = "| Command | What it does here |"
MISTAKE_HEAD = "| Mistake | What you see | How to find it and fix it |"
MODE_LINES = re.compile(r"^(interface|router ospf|ipv6 router ospf|line) ")      # they only select what the next lines change
SPAN_RE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
REPO_PATH = re.compile(r"^(?:ai-ops|ansible|cml|configs|design|docs|generator|inventory|labs|services|tickets)/[\w./-]*$")
# Configuration text in the common mistakes that no generated file holds, with its source (checked 2026-12-23).
MISTAKE_SPANS = {
    "switchport trunk allowed vlan add": "Cisco IOS XE 17 Layer 2 command reference, switchport trunk allowed vlan",
    "administratively down": "status word of show interfaces",
    "down": "status word of show interfaces",
    "on": "EtherChannel mode without a protocol",
    "0.0.0.255": "wildcard mask of a /24",
    "&": "Ansible host pattern: intersection",
    "!": "Ansible host pattern: exclusion",
}


def table_rows(text, head):
    """[[cell, ...]] of every table with this header line."""
    out = []
    for m in re.finditer(re.escape(head) + r"\n\|[^\n]*\n((?:\|.*(?:\n|$))+)", text):
        out += [[c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", r.strip())[1:-1]] for r in m[1].splitlines()]
    return out


def outside_fences(text):
    return re.sub(r"(?ms)^ *```.*?^ *```", "", text)


def span_problems(lab, rel, text, denv):
    """Inline code: `DEV# command` and `HOST:~$ command` follow the rules of the console blocks, repository paths exist."""
    probs, n = [], 0
    for span in SPAN_RE.findall(outside_fences(text)):
        span = span.replace("\\|", "|")
        if "<" not in span and (PROMPT_RE.match(span) or LINUX_PROMPT.match(span)):       # <...> = a placeholder
            n += 1
            probs += doc_problems(lab, rel, f"```console\n{span}\n```\n", denv)[0]
        elif REPO_PATH.match(span) and not (ROOT / span).exists() and not (ROOT / "ansible" / span).exists():    # ~/lab = ansible/
            probs.append(f"{rel}: `{span}` is not in the repository")
    return probs, n


def replay_problems(lab, m, rel, replay):
    """The commands of a module chapter, typed on the start state, give golden (as in G45)."""
    probs = []
    stripped = {d for d, feats in m["strip"].items() if feats}
    probs += [f"{rel}: no ios block for {dev}, which the start state changes" for dev in sorted(stripped - set(replay))]
    for dev, body in replay.items():
        gold, start = ROOT / "labs" / "golden" / f"{dev}.cfg", ROOT / "labs" / m["dir"] / "start-state" / f"{dev}.cfg"
        if not gold.is_file():
            probs.append(f"{rel}: {dev} is not a device module_start manages")
            continue
        gtext = gold.read_text(encoding="utf-8")
        stext = start.read_text(encoding="utf-8") if dev in stripped and start.is_file() else gtext
        if startstates.canon(startstates.simulate(stext, body, replace=True)) != startstates.canon(startstates.tree(gtext)):
            probs.append(f"{rel}: the {dev} commands do not turn the start state into golden")
    return probs


@gate("G52", "Docs", "Lab Guide sources: every module with its eight sections, tasks and success criteria; every command explained and every "
                     "walkthrough gives golden; common mistakes name real commands; capstone score and 52 leaves complete")
def g_labguide(lab):
    base = ROOT / guides.SRC_DIRS[0]
    try:
        reg = startstates.registry(lab, ROOT)
    except startstates.StateError as exc:
        return result([f"inventory modules: {exc}"])
    mods = [m for m in reg if m["status"] == "ready" and not m.get("capstone")]
    texts = {p.name: p.read_text(encoding="utf-8") for p in sorted(base.glob("*.md"))}
    if not texts:
        return result([f"{guides.SRC_DIRS[0]}: no sources: run make build"])
    probs, denv = [], {**doc_env(lab, [x["id"] for x in reg], ticket_ids(lab), LINUX_COMMANDS | {"cd"}), "reasons": False}
    n = {"cmd": 0, "lin": 0, "sample": 0, "adhoc": 0, "addr": 0, "ws": 0}
    n_span = n_expl = n_replay = n_mist = 0
    configs = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "configs" / "golden").glob("*.cfg")))
    # --- the whole guide: outline, links and tables parse; every file follows the G45 conventions
    try:
        docs.load(ROOT, guides.LAB_GUIDE)
    except (docs.DocsError, mddoc.GuideError, ValueError) as exc:
        probs.append(str(exc))
    module_files = {}
    for name, text in texts.items():
        rel = f"{guides.SRC_DIRS[0]}/{name}"
        body = re.sub(r"(?m)^(labadmin@)([a-z][a-z0-9]*)(?=:)", lambda m: m[1] + m[2].upper(), text)    # Ubuntu prompts of chapter 4
        replay = {}
        # list items may hold a fence: the G45 parser reads fences at the start of a line
        body = re.sub(r"(?m)^ {2,}(?=```|labadmin@)", "", body)
        p2, cnt = doc_problems(lab, rel, body, denv, replay)
        probs += p2
        for k in n:
            n[k] += cnt[k]
        p2, k = span_problems(lab, rel, text, denv)
        probs += p2 + playbook_option_problems(rel, body)
        n_span += k
        for m in re.finditer(r"(?<![\w/-])(?:README|verify|solution)\.md|\{\{|\{%|Placeholder|TODO|spec §\d+|\bG\d\d\b|\bStage \d", outside_fences(text)):
            probs.append(f"{rel}: leftover {m[0]!r}")
        mm = re.match(r"^\d\d-(M\d\d)-", name)
        if mm:
            module_files[mm[1]] = (rel, text, replay)
    # --- one chapter section per ready module, built from the same facts as the module documents
    want = {m["id"] for m in mods}
    probs += [f"{guides.SRC_DIRS[0]}: no file for module {x}" for x in sorted(want - set(module_files))]
    probs += [f"{module_files[x][0]}: {x} is not a ready module" for x in sorted(set(module_files) - want)]
    for m in mods:
        if m["id"] not in module_files:
            continue
        rel, text, replay = module_files[m["id"]]
        heads = tuple(re.findall(r"(?m)^### (.+)$", outside_fences(text)))
        if heads != guides.MODULE_SECTIONS:
            probs.append(f"{rel}: sections must be, in order: {', '.join(guides.MODULE_SECTIONS)}")
            continue
        part = dict(zip(heads, re.split(r"(?m)^### .+$", text)[1:]))
        probs += [f"{rel}: leaf {x} missing from the Goal" for x in m["leaf_ids"] if not re.search(rf"^\| {re.escape(x)} \|", part["Goal"], re.M)]
        readme = (ROOT / "labs" / m["dir"] / "README.md").read_text(encoding="utf-8")
        for sec, rx in (("Tasks", r"(?m)^\d+\. "), ("Success criteria", r"(?m)^- ")):
            a, b = len(re.findall(rx, part[sec])), len(re.findall(rx, md_section(readme, f"## {sec}")))
            if not a or a != b:
                probs.append(f"{rel}: {a} entries under {sec}, the module has {b}")
        # every command of the walkthrough is explained once in the module
        known = {r[0].strip("`") for r in table_rows(part["Configuration walkthrough"], EXPLAIN_HEAD)}
        for lang, lines, _ in md_blocks(part["Configuration walkthrough"]):
            for ln in lines if lang == "ios" else []:
                cmd = ln.strip()
                if cmd in IOS_FRAME or MODE_LINES.match(cmd):
                    continue
                n_expl += 1
                if cmd not in known:
                    probs.append(f"{rel}: `{cmd}` is in no '{EXPLAIN_HEAD}' table")
        probs += replay_problems(lab, m, rel, replay)
        n_replay += len(replay)
        # common mistakes: complete rows; the configuration text they quote exists
        rows = table_rows(part["Common mistakes"], MISTAKE_HEAD)
        n_mist += len(rows)
        if len(rows) < 5 or any(len(r) != 3 or min(len(c) for c in r) < 12 for r in rows):
            probs.append(f"{rel}: Common mistakes needs at least 5 complete rows")
        source = configs + "".join((ROOT / "labs" / m["dir"] / d).read_text(encoding="utf-8") for d in ("README.md", "solution.md", "verify.md"))
        for span in SPAN_RE.findall(part["Common mistakes"]):
            span = span.replace("\\|", "|")
            if not (PROMPT_RE.match(span) or LINUX_PROMPT.match(span) or REPO_PATH.match(span) or span in source or span in MISTAKE_SPANS):
                probs.append(f"{rel}: `{span}` is in no configuration or document of the module (MISTAKE_SPANS)")
    # --- capstone and coverage chapters
    cap = next((t for k, t in texts.items() if k.endswith("-capstone.md")), "")
    score = table_rows(cap, "| Item | Phase | Points | Checks | What is scored | Modules to repeat |")
    if sum(int(r[2]) for r in score) != 100 or not all("(#m" in r[5] for r in score):
        probs.append("the capstone scorecard must add up to 100 points and name a module for every item")
    cover = next((t for k, t in texts.items() if k.endswith("-coverage.md")), "")
    rows = {r[0].replace("\\*", "").rstrip("*"): r for r in table_rows(cover, "| Leaf | Exam topic | Module | More practice |")}
    matrix = read_csv("coverage-matrix.csv") or []
    if list(rows) != [r["leaf_id"] for r in matrix]:
        probs.append(f"the coverage chapter lists {len(rows)} leaves, the coverage matrix {len(matrix)}")
    for r in matrix:
        for x in r["modules"].split():
            if x in want and f"[{x}]" not in rows.get(r["leaf_id"], [""] * 4)[2]:
                probs.append(f"the coverage chapter does not name {x} for leaf {r['leaf_id']}")
    return result(sorted(set(probs)), info=[
        f"{len(texts)} source files, {len(module_files)} modules with {len(guides.MODULE_SECTIONS)} sections; {n_expl} walkthrough commands explained, "
        f"{n_replay} replays give golden; {n_mist} common mistakes; {n['cmd']} device and {n['lin']} host commands, {n_span} commands in the text, "
        f"{n['addr']} address references, {n['sample']} output blocks labelled SAMPLE; {len(rows)} blueprint leaves"])


W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@gate("G53", "Docs", "Word and PDF guides: made from the current sources and renderer; numbered headings, table of contents with page numbers, "
                     "header rows, page fields, figures")
def g_word(lab):
    import xml.etree.ElementTree as ET
    probs, info = [], []
    todo = docs.guides()
    if not todo:
        return result([f"{docs.SRC}: no guide"])
    manifest = docs.read_manifest(ROOT)
    probs += [f"{docs.MANIFEST}: {g} has no source in {docs.SRC}/" for g in sorted(set(manifest) - set(todo))]
    for gid in todo:
        try:
            p2 = docs.check(ROOT, gid)
        except (docs.DocsError, mddoc.GuideError) as exc:
            p2 = [f"{gid}: {exc}"]
        if p2:
            probs += p2
            continue
        parts = docs.members((ROOT / docs.DIST / f"{gid}.docx").read_bytes())
        body = ET.fromstring(parts["word/document.xml"]).find(f"{W_NS}body")
        model_ = docs.load(ROOT, gid)
        blocks = [b for c in model_["chapters"] for b in c["blocks"]]

        def text_of_p(p):
            return "".join(t.text or "" for t in p.iter(f"{W_NS}t"))

        def style(p):
            s = p.find(f"{W_NS}pPr/{W_NS}pStyle")
            return s.get(f"{W_NS}val") if s is not None else ""

        paras = list(body.iter(f"{W_NS}p"))
        heads = [(int(style(p)[-1]), text_of_p(p)) for p in paras if re.fullmatch(r"Heading[1-4]", style(p))]
        if heads != [(b["level"], b["title"]) for b in blocks if b["t"] == "h"]:
            probs.append(f"{gid}.docx: the headings are not the headings of the source")
        pages = manifest[gid]["toc"]
        toc = [text_of_p(p) for p in paras if re.fullmatch(r"TOC[1-3]", style(p))]
        want = [f"{e['num']}{e['title']}{pages.get(e['id'])}" for e in model_["toc"]]
        if [re.sub(r"\s", "", t) for t in toc] != [re.sub(r"\s", "", t) for t in want]:
            probs.append(f"{gid}.docx: the table of contents does not list the {len(want)} headings with their pages")
        order = [pages.get(e["id"], 0) for e in model_["toc"]]
        if order != sorted(order) or not order or order[0] < 3 or order[-1] > manifest[gid]["pages"]:
            probs.append(f"{gid}: page numbers in {docs.MANIFEST} are not in order")
        if not any("TOC " in (t.text or "") for t in body.iter(f"{W_NS}instrText")):
            probs.append(f"{gid}.docx: no TOC field: Word could not update the page numbers")
        tables = list(body.iter(f"{W_NS}tbl"))
        n_tab = sum(1 for b in blocks if b["t"] == "table")
        if len(tables) != n_tab or any(t.find(f"{W_NS}tr/{W_NS}trPr/{W_NS}tblHeader") is None for t in tables):
            probs.append(f"{gid}.docx: {len(tables)} tables for {n_tab} in the source, each needs a header row that repeats")
        foot = " ".join(v.decode("utf-8") for k, v in parts.items() if re.match(r"word/footer\d+\.xml", k))
        head = " ".join(v.decode("utf-8") for k, v in parts.items() if re.match(r"word/header\d+\.xml", k))
        if not re.search(r">\s*PAGE\s*<", foot) or not re.search(r">\s*NUMPAGES\s*<", foot):
            probs.append(f"{gid}.docx: the footers need the page number and the number of pages")
        if any(c["title"].replace("&", "&amp;") not in head for c in model_["chapters"]):
            probs.append(f"{gid}.docx: the headers do not name every chapter")
        n_img = sum(1 for b in blocks if b["t"] == "img")
        if len([k for k in parts if k.startswith("word/media/")]) != n_img:
            probs.append(f"{gid}.docx: not {n_img} figures")
        info.append(f"{gid}: {manifest[gid]['pages']} pages, {len(heads)} headings ({len(want)} in the table of contents), {n_tab} tables with "
                    f"header rows, {n_img} figures; .docx identical to a fresh render, .pdf from the same source")
    return result(probs, info=info)


# =========================================================================== Command Reference (S5-2)
CMDREF_PARTS = ("Commands", "Configure", "Verify", "Troubleshoot")
CMDREF_LINUX = LINUX_COMMANDS | AIOPS_LINUX | {"cd"}


def cmdref_corpus():
    """[(mode, command, device, interface, file, golden)] read from the files on disk, apart from cmdref.corpus(): the
    configuration trees, every command at a prompt in the documents, and the check commands of the playbooks."""
    out = []

    def walk(nodes, mode, dev, ctx, rel):
        for line, kids in nodes:
            out.append((mode, line, dev, ctx, rel, rel.startswith("configs/golden/")))
            if kids:
                walk(kids, cmdref.header_mode(line), dev, line if line.startswith("interface ") else ctx, rel)

    cfgs = [p for d in ("golden", "base") for p in sorted((ROOT / "configs" / d).glob("*.cfg"))]
    for p in cfgs + sorted((ROOT / "labs").glob("*/start-state/*.cfg")):
        walk(startstates.tree(p.read_text(encoding="utf-8")), "config", p.stem, "", p.relative_to(ROOT).as_posix())
    prompts = {v[1]: k for k, v in cmdref.MODES.items()}
    mds = [p for d in ("labs", "tickets", "ai-ops") for p in sorted((ROOT / d).rglob("*.md"))] + [ROOT / golden.BOOT_DOC]
    for p in mds:
        text, rel = p.read_text(encoding="utf-8"), p.relative_to(ROOT).as_posix()
        for ln in text.splitlines():
            for s in [ln.strip()] + [x.replace("\\|", "|") for x in SPAN_RE.findall(ln)]:
                m = re.match(r"^([A-Z][A-Z0-9-]*)(\([\w+-]+\))?# (\S.*)$", s)
                if m and not m[3].startswith("<") and m[3] not in cmdref.FRAME and m[3] not in cmdref.DELIBERATE:
                    out.append((prompts.get(f"{m[2] or ''}#"), m[3], m[1], "", rel, False))
                m = re.match(r"^(?:[a-z]\w*@)?([A-Za-z][A-Za-z0-9-]*):(?:~|/)\S*[#$] (?:sudo )?([^<\s].*)$", s)
                if m:
                    out.append(("host", m[2], m[1].upper(), "", rel, False))
    for name in ("golden_devices", "lab_states", "tickets", "netops"):
        p = ROOT / "ansible" / "playbooks" / "vars" / f"{name}.yml"
        if p.is_file():
            out += [("exec", c.strip("'\""), "", "", p.relative_to(ROOT).as_posix(), False)
                    for c in re.findall(r"(?m)^\s*(?:- )?(?:cmd: )?['\"]?((?:show|clear|dir|copy) [^'\"\n{}]+?)['\"]?$", p.read_text(encoding="utf-8"))]
    return out


def argv_lists(o):
    """Every `argv: [...]` in the variables of the playbooks."""
    if isinstance(o, dict):
        return ([o["argv"]] if isinstance(o.get("argv"), list) else []) + [a for v in o.values() for a in argv_lists(v)]
    return [a for v in o for a in argv_lists(v)] if isinstance(o, list) else []


def cmdref_entries(texts):
    """[{file, num, title, id, lead, parts: {part: text}}] of the numbered chapters, in the order of the book."""
    out = []
    for name, text in texts.items():
        for m in re.finditer(r"(?ms)^### (.+?)\n(.*?)(?=^#{1,3} |\Z)", text):
            body = re.split(r"(?m)^#### (.+)$", m[2])
            out.append({"file": name, "title": m[1], "lead": body[0].strip(), "order": body[1::2], "parts": dict(zip(body[1::2], body[2::2]))})
    return out


@gate("G54", "Docs", "Command Reference: every command of the configurations, labs, tickets and playbooks has a syntax row in its mode; "
                     "examples, device counts and blocks are golden; 52 leaves; verify and troubleshoot rows; links and index complete")
def g_cmdref(lab):
    from types import SimpleNamespace
    base = ROOT / cmdref.BASE
    texts = {p.name: p.read_text(encoding="utf-8") for p in sorted(base.glob("*.md"))}
    if not texts:
        return result([f"{cmdref.BASE}: no sources: run make build"])
    probs = []
    span = lambda c: c[1:-1].replace("\\|", "|") if len(c) > 2 and c[0] == c[-1] == "`" else None      # noqa: E731
    # --- outline, links, and the rules every generated document follows
    try:
        blocks = [b for c in docs.load(ROOT, cmdref.GUIDE)["chapters"] for b in c["blocks"]]
    except (docs.DocsError, mddoc.GuideError, ValueError) as exc:
        return result([str(exc)])
    heads = {b["id"]: b for b in blocks if b["t"] == "h"}
    n_link = 0
    for r in mddoc.all_runs(blocks):
        if r.get("href", "").startswith("#") and re.match(r"\d", r["s"]):
            n_link += 1
            if heads[r["href"][1:]]["num"] != r["s"].split(",")[0]:
                probs.append(f"the link {r['s']} goes to {heads[r['href'][1:]]['num']} {heads[r['href'][1:]]['title']}")
    denv = {**doc_env(lab, [m["id"] for m in lab.data["modules"]], ticket_ids(lab), CMDREF_LINUX), "reasons": False}
    n = {"cmd": 0, "lin": 0, "sample": 0, "adhoc": 0, "addr": 0, "ws": 0}
    n_span = 0
    for name, text in texts.items():
        rel = f"{cmdref.BASE}/{name}"
        p2, cnt = doc_problems(lab, rel, text, denv)
        probs += p2 + playbook_option_problems(rel, text)
        for k in n:
            n[k] += cnt[k]
        p2, k = span_problems(lab, rel, text, denv)
        probs += p2
        n_span += k
        probs += [f"{rel}: leftover {m[0]!r}" for m in re.finditer(r"\{\{|\{%|\[\[|\]\]|Placeholder:|TODO|spec §\d+|\bG\d\d\b|\bStage \d", outside_fences(text))]
    # --- the entries: complete, and every leaf where it belongs
    entries = cmdref_entries({k: v for k, v in texts.items() if re.match(r"\d-\d", k)})
    nums = {b["title"]: b["num"] for b in blocks if b["t"] == "h" and b["level"] == 3}
    cfg_rows, run_rows, by_leaf = [], [], {}
    trees = {p.stem: startstates.tree(p.read_text(encoding="utf-8")) for p in (ROOT / "configs" / "golden").glob("*.cfg")}
    for e in entries:
        e["num"] = nums.get(e["title"], "?")
        at = f"{e['num']} {e['title']}"
        m = re.match(r"\*\*(?:Blueprint lea(?:f|ves) ([\d., a-z]+)\.|Outside the blueprint leaves\.)\*\* \S", e["lead"])
        if not m:
            probs.append(f"{at}: the first paragraph must name the blueprint leaves")
            continue
        for leaf in (m[1] or "").split(", ") if m[1] else []:
            by_leaf.setdefault(leaf, []).append(e["num"])
            if leaf not in lab.leaf:
                probs.append(f"{at}: unknown leaf {leaf}")
        if [p for p in CMDREF_PARTS if p in e["parts"]] != e["order"] or not {"Verify", "Troubleshoot"} <= set(e["order"]):
            probs.append(f"{at}: parts must be, in order: {', '.join(CMDREF_PARTS)}; Verify and Troubleshoot are required")
            continue
        for r in table_rows(e["parts"].get("Commands", ""), "| " + " | ".join(cmdref.CONFIG_HEAD) + " |"):
            cfg_rows.append((e, r))
        ver = table_rows(e["parts"]["Verify"], "| " + " | ".join(cmdref.VERIFY_HEAD) + " |")
        tro = table_rows(e["parts"]["Troubleshoot"], "| " + " | ".join(cmdref.TROUBLE_HEAD) + " |")
        if not ver or not tro or any(len(r) != 3 or min(map(len, r)) < 4 for r in ver + tro):
            probs.append(f"{at}: Verify and Troubleshoot need complete rows")
            continue
        run_rows += [(e, r) for r in ver] + [(e, [None, "", x]) for r in tro for x in re.findall(r"`[^`]+`", r[1])]
        # configuration blocks: every line stands in golden, in the same section
        for lang, lines, before in md_blocks(e["parts"].get("Configure", "")):
            dev = (re.findall(r"On \*\*([A-Z0-9-]+)\*\*", before) or [""])[-1]
            level = [trees.get(dev, [])]
            for ln in lines[1:-1] if lang == "ios" else []:
                depth = len(ln) - len(ln.lstrip())
                kids = next((k for x, k in level[min(depth, len(level) - 1)] if x == ln.strip()), None)
                if kids is None:
                    probs.append(f"{at}: {dev}: `{ln.strip()}` is not in this place of the golden configuration")
                    break
                level = level[:depth + 1] + [kids]
    missing = [x for x in lab.leaf if x not in by_leaf]
    probs += [f"leaf {x} has no entry" for x in missing]
    for r, (leaf, info_) in zip(table_rows(texts.get("00-about.md", ""), "| Leaf | Topic of the exam blueprint | Entries |"), lab.leaf.items()):
        if r[0] != leaf or r[1] != info_["title"] or re.findall(r"\[([\d.]+)\]", r[2]) != by_leaf.get(leaf):
            probs.append(f"the leaf table is wrong for {leaf}")
    if len(table_rows(texts.get("00-about.md", ""), "| Leaf | Topic of the exam blueprint | Entries |")) != len(lab.leaf):
        probs.append(f"the leaf table must have {len(lab.leaf)} rows")
    for obj in sorted({re.match(r"\d\.\d", x)[0] for x in lab.leaf}):
        if not any(v.startswith(obj + ".") for x in lab.leaf if x.startswith(obj) for v in by_leaf.get(x, [])):
            probs.append(f"section {obj} has no entry for its objective")
    # --- printed syntax: the rows as a reader sees them, against the files on disk
    rows, bad = [], set()
    for e, r in cfg_rows + run_rows:
        text, mode = (span(r[0]), cmdref.MODE_KEY.get(r[1])) if len(r) == 4 else (span(r[0]) if r[0] else None, None)
        if len(r) == 3:
            m = re.match(r"^`((?:[^`]|\\`)+)`", r[2])
            cmd = m[1].replace("\\|", "|") if m else ""
            pm = re.match(r"^(\S+?)(?:# |:\S*[#$] (?:sudo )?)(.+)$", cmd)
            if not pm:
                probs.append(f"{e['num']}: {r[2][:60]!r} is not a command at a prompt")
                continue
            mode = "exec" if re.match(r"^\S+?# ", cmd) and ":" not in cmd.split("#")[0] else "host"
            if text is None:
                rows.append((None, SimpleNamespace(mode=mode, toks=cmdref.tokens(pm[2], mode == "host"), cmd=cmd), e))
                continue
        if not text or not mode:
            probs.append(f"{e['num']}: {r[:2]}: a row needs a command and a mode of the mode table")
            continue
        syn = SimpleNamespace(mode=mode, syntax=cmdref.Syntax(text, mode == "host"))
        rows.append((syn, None, e))
        if len(r) == 3 and not syn.syntax.fits(cmdref.tokens(pm[2], mode == "host")):
            probs.append(f"{e['num']}: `{cmd}` does not follow the syntax `{text}`")
    syntax = [s for s, _, _ in rows if s]
    for _, u, e in rows:
        if u and not cmdref.fits(syntax, u):
            probs.append(f"{e['num']}: `{u.cmd}` has no syntax row in this book")
    corpus, seen, hits = cmdref_corpus(), {}, {}
    for mode, cmd, dev, ctx, rel, gold in corpus:
        key = (mode, cmd)
        if key not in seen:
            use = SimpleNamespace(mode=mode, toks=cmdref.tokens(cmd, mode == "host")) if mode else None
            seen[key] = cmdref.fits(syntax, use) if use else []
            if not seen[key] and key not in bad:
                bad.add(key)
                probs.append(f"`{cmd}` ({cmdref.MODES[mode][0] if mode else 'unknown mode'}, {rel}) has no syntax row")
        for s in seen[key] if gold else []:
            hits.setdefault((s.mode, s.syntax.text), {}).setdefault(dev, set()).add((ctx, cmd))
    # --- the example and the devices of every command row
    listing = "\n".join(p.read_text(encoding="utf-8").replace("\\|", "|") for d in ("labs", "tickets", "ai-ops", "ansible/playbooks", "docs/IMPORT-AND-BOOT.md")
                        for p in ([ROOT / d] if (ROOT / d).is_file() else sorted((ROOT / d).rglob("*"))) if p.suffix in (".md", ".yml", ".cfg", ".txt"))
    for p in sorted((ROOT / "ansible" / "playbooks" / "vars").glob("*.yml")):      # probes are argument lists there
        listing += "\n".join([""] + [shlex.join(map(str, a)) for a in argv_lists(yaml.safe_load(p.read_text(encoding="utf-8")))])
    n_ex = 0
    for e, r in cfg_rows:
        text, mode, at = span(r[0]), cmdref.MODE_KEY.get(r[1]), f"{e['num']} {r[0]}"
        m = re.match(r"^`((?:[^`])+)`: ", r[2])
        shown = m[1].replace("\\|", "|") if m else text
        if not mode or ("<" in shown and shown == text):
            continue
        n_ex += 1
        if not cmdref.Syntax(text, mode == "host").fits(cmdref.tokens(shown, mode == "host")):
            probs.append(f"{at}: the example `{shown}` does not follow the syntax")
        m = re.match(r"^([A-Z][A-Z0-9-]*)(?: (\S+?))?(?:; (\d+) (?:devices|hosts) in all)?$", r[3])
        if m and m[1] in lab.node and mode not in ("exec", "host"):
            found = hits.get((mode, text), {})
            here = found.get(m[1], set())
            if (f"interface {m[2]}" if m[2] else None, shown) not in {(c[0] if m[2] else None, c[1]) for c in here}:
                probs.append(f"{at}: {m[1]} {m[2] or ''} has no line `{shown}`")
            if int(m[3] or 1) != len(found):
                probs.append(f"{at}: {m[3] or 1} devices printed, {len(found)} have it")
        elif m and m[1] in lab.node:
            files_ = sorted((ROOT / "configs" / "golden" / m[1]).glob("*"))
            if not any(shown in p.read_text(encoding="utf-8") for p in files_):
                probs.append(f"{at}: the files of {m[1]} have no line `{shown}`")
        elif shown not in listing:
            probs.append(f"{at}: `{shown}` is in no lab, ticket or playbook")
    # --- index, modes, placeholders, numbers of the title page
    index = texts.get(max(texts), "")
    want = {}
    for e, r in cfg_rows:
        want.setdefault((r[0], r[1]), []).append(e["num"])
    for e, r in run_rows:
        if r[0]:
            pre = re.match(r"^`(\S+?)(#|:)", r[2])
            want.setdefault((r[0], "Linux shell" if pre and pre[2] == ":" else "privileged EXEC"), []).append(e["num"])
    have = {(r[0], r[1]): r[2] for r in table_rows(index, "| Command | Mode | Section | Practised in |")}
    for part, mode in (("## Show and EXEC commands", "privileged EXEC"), ("## Commands on Linux hosts and in Ansible", "Linux shell")):
        have.update({(r[0], mode): r[1] for r in table_rows(md_section(index, part), "| Command | Section | Practised in |")})
    for k in sorted(set(want) ^ set(have)):
        probs.append(f"the index {'lacks' if k in want else 'has a row nobody explains:'} {k[0]} ({k[1]})")
    for k in set(want) & set(have):
        if re.findall(r"\[([\d.]+)\]", have[k]) != list(dict.fromkeys(want[k])):
            probs.append(f"the index names the wrong sections for {k[0]}")
    about = texts.get("00-about.md", "")
    if [r[0] for r in table_rows(about, "| Mode | Prompt | How to enter it |")] != [v[0] for v in cmdref.MODES.values()]:
        probs.append("the mode table does not list every mode")
    holders = {h for s in syntax for h in re.findall(r"<[a-z0-9-]+>", s.syntax.text)}
    listed = {span(r[0]) for r in table_rows(about, "| Placeholder | What you type |")}
    probs += [f"placeholder {h} is not explained" for h in sorted(holders - listed)] + [f"placeholder {h} is not used" for h in sorted(listed - holders)]
    n_cfg = sum(1 for k in want if k[1] not in ("privileged EXEC", "Linux shell"))
    n_exec, n_host = (sum(1 for k in want if k[1] == x) for x in ("privileged EXEC", "Linux shell"))
    title = (base / "guide.yml").read_text(encoding="utf-8")
    if f"{n_cfg} configuration, {n_exec} show and EXEC, {n_host} Linux and Ansible commands" not in title:
        probs.append(f"the title page must say {n_cfg} configuration, {n_exec} show and EXEC, {n_host} Linux and Ansible commands")
    return result(sorted(set(probs)), info=[
        f"{len(entries)} entries for {len(by_leaf)} leaves; {n_cfg} configuration, {n_exec} show and EXEC, {n_host} host commands, all in the index; "
        f"{len(seen)} different commands in {len({c[4] for c in corpus})} files on disk, each with a syntax row in its mode; {n_ex} examples found in the "
        f"generated files; {n['cmd']} device and {n['lin']} host commands, {n_span} commands in the text, {n['sample']} output blocks labelled SAMPLE, "
        f"{n_link} numbered links"])


# ---------------------------------------------------------------------------
# Troubleshooting Workbook (S5-3)
WORKBOOK_PARTS = ["Scope", "Start", "Evidence to collect", "Done when", "Your notes", "Check and restore", "Topics and reading"]
WORKBOOK_HINTS = ("where to look", "narrow it down", "almost the answer")
IOS_SEVERITIES = ("emergencies", "alerts", "critical", "errors", "warnings", "notifications", "informational", "debugging")
# What a ticket says and the book replaces: a file of the repository or the solution; and what the book says instead.
FEATURE_NOTE = re.compile(r" \(`design/feature-support\.md` F\d+(?:, F\d+)*\)")
REPO_POINTER = re.compile(r"`(?:design|docs|tickets)/|\bsolutions?\b|\bhttp://")
BOOK_POINTER = re.compile(r"^(?:|.*\b(?:Lab Guide (?:chapter|section) [\d.]+|document 04)\b.*|\(?`http://[^`]+`\)?.?)$")
LG_SECTIONS = {"`design/ip-plan.csv`": "Addressing", "`design/cabling.csv`": "Cabling", "`docs/IMPORT-AND-BOOT.md`": "Console logins"}
MNEMONIC = re.compile(r"%[A-Z][A-Za-z0-9_]*-\d-[A-Z][A-Z0-9_]*")
# Messages that no lab or ticket shows: the page on cisco.com that shows the name.
CISCO_MESSAGES = {
    "%OSPF-4-DUP_RTRID1": "https://www.cisco.com/c/en/us/support/docs/ip/open-shortest-path-first-ospf/23862-duplicate-router-id-ospf.html",
    "%OSPFv3-4-NORTRID": "https://community.cisco.com/t5/ipv6/packet-tracer-ipv6-ospf-routing-incorrect-amount-of-networks/td-p/5233039",
}


def reworded(want, have):
    """Differences between a text of ticket.md and the same text in the book, apart from the replaced file references."""
    import difflib
    a, b, out = FEATURE_NOTE.sub("", want).split(), have.split(), []
    for op, i, j, k, m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        old, new = " ".join(a[i:j]), " ".join(b[k:m])
        # a pointer can lose or gain the words beside it ("in", "of"): look at the text around the change
        if op != "equal" and not (REPO_POINTER.search(" ".join(a[max(0, i - 2):j + 2])) and (BOOK_POINTER.match(" ".join(b[max(0, k - 3):m + 3])) or BOOK_POINTER.match(new))):
            out.append(f"{old!r} became {new!r}")
    return out


def dotted(text):
    return re.findall(r"\d+(?:\.\d+)*", text)


def ticket_links(blocks):
    """Links inside a ticket book: `4.8` goes to section 4.8 and `T08` to the page of T08. Returns the problems and the number of links."""
    heads, probs, n = {b["id"]: b for b in blocks if b["t"] == "h"}, [], 0
    for r in mddoc.all_runs(blocks):
        if not r.get("href", "").startswith("#"):
            continue
        to = heads[r["href"][1:]]
        n += 1
        if re.match(r"\d", r["s"]) and to["num"] != r["s"] or re.match(r"T\d\d$", r["s"]) and not to["title"].startswith(r["s"] + " "):
            probs.append(f"the link {r['s']} goes to {to['num']} {to['title']}")
    return probs, n


def book_rules(lab, base, texts, lg, linux=()):
    """The rules of every generated document for one ticket book: commands, addresses, SAMPLE labels, inline commands, leftovers, and the
    section numbers of the Lab Guide. `linux`: host commands of this book alone. Returns the problems and the counters."""
    denv = {**doc_env(lab, [m["id"] for m in lab.data["modules"]], ticket_ids(lab), CMDREF_LINUX | set(linux)), "reasons": False}
    probs, n = [], {"cmd": 0, "lin": 0, "sample": 0, "adhoc": 0, "addr": 0, "ws": 0, "span": 0}
    for name, text in texts.items():
        rel = f"{base}/{name}"
        p2, cnt = doc_problems(lab, rel, text, denv)
        probs += p2 + playbook_option_problems(rel, text)
        for k in cnt:
            n[k] = n.get(k, 0) + cnt[k]
        p2, k = span_problems(lab, rel, text, denv)
        probs += p2
        n["span"] += k
        flat = outside_fences(text)
        probs += [f"{rel}: leftover {m[0]!r}" for m in re.finditer(r"\{\{|\{%|\[\[|\]\]|Placeholder:|TODO|spec §\d+|\bG\d\d\b|\bStage \d|\bdesign/|\bF\d\d\d?\b|\bD-\d+", flat)]
        for m in re.finditer(r"(?:Lab Guide\)? ?(?:\(document 01\), )?(?:chapter|section)|\bin section|, section) (\d+(?:\.\d+)*)", flat):
            if m[1] not in lg:
                probs.append(f"{rel}: the Lab Guide has no section {m[1]}")
    return probs, n


def guide_index(other):
    """Which section of the Lab Guide and of the Command Reference treats which leaf, and the syntax rows of each entry."""
    lg = {b["num"]: b["title"] for b in other["01-Lab-Guide"] if b.get("num")}
    entries = cmdref_entries({p.name: p.read_text(encoding="utf-8") for p in sorted((ROOT / cmdref.BASE).glob("[0-9]-[0-9]*.md"))})
    nums = {b["title"]: b["num"] for b in other[cmdref.GUIDE] if b["level"] == 3}
    head = lambda cols: "| " + " | ".join(cols) + " |"      # noqa: E731
    ref_leaf, ref_syntax = {}, {}
    for e in entries:
        m = re.match(r"\*\*Blueprint lea(?:f|ves) ([\d., a-z]+)\.\*\*", e["lead"])
        for leaf in m[1].split(", ") if m else []:
            ref_leaf.setdefault(leaf, []).append(nums[e["title"]])
        shown = [r[0] for r in table_rows(e["parts"].get("Verify", ""), head(cmdref.VERIFY_HEAD)) if r[0]]
        shown += [r[0] for r in table_rows(e["parts"].get("Commands", ""), head(cmdref.CONFIG_HEAD)) if r[1] in ("privileged EXEC", "Linux shell")]
        ref_syntax[nums[e["title"]]] = [cmdref.Syntax(x[1:-1].replace("\\|", "|"), host) for x in shown for host in (False, True)]
    mods, mod_leaf = {f"{m['module_id']} {m['title']}": m for m in read_csv("modules.csv")}, {}
    for num, title in lg.items():
        if title in mods and mods[title]["module_id"] != "CAP":
            for leaf in split_ids(mods[title]["leaf_ids"]):
                mod_leaf.setdefault(leaf, []).append(f"{num} ({mods[title]['module_id']})")
    return lg, mod_leaf, ref_leaf, ref_syntax


@gate("G55", "Docs", "Troubleshooting Workbook: 40 tickets with the texts, facts and leaves of the registry; no cause, fault line or solution text; "
                     "hints apart; severity, sender and path tables match the golden configurations; section numbers of the other guides are right")
def g_workbook(lab):
    base = ROOT / workbook.BASE
    texts = {p.name: p.read_text(encoding="utf-8") for p in sorted(base.glob("*.md"))}
    if not texts:
        return result([f"{workbook.BASE}: no sources: run make build"])
    probs, head = [], lambda cols: "| " + " | ".join(cols) + " |"
    try:
        blocks = [b for c in docs.load(ROOT, workbook.GUIDE)["chapters"] for b in c["blocks"]]
        other = {g: [b for c in docs.load(ROOT, g)["chapters"] for b in c["blocks"] if b["t"] == "h"] for g in ("01-Lab-Guide", cmdref.GUIDE)}
    except (docs.DocsError, mddoc.GuideError, ValueError) as exc:
        return result([str(exc)])
    lg, mod_leaf, ref_leaf, ref_syntax = guide_index(other)
    explains = lambda num, cmd: any(x.fits(cmdref.tokens(cmd, x.host)) for x in ref_syntax.get(num, []))      # noqa: E731
    probs, n_link = ticket_links(blocks)
    p2, n = book_rules(lab, workbook.BASE, texts, lg)
    probs += p2
    # --- the tickets
    reg = [t for t in tickets.registry(lab, ROOT) if t["status"] == "ready"]
    pages = {m[0]: k for k in texts for m in [re.search(r"T\d\d", k)] if m}
    order = [b["title"].split(" ")[0] for b in blocks if b["t"] == "h" and re.match(r"T\d\d ", b["title"])]
    if order != [t["id"] for t in reg] or len(pages) != len(reg):
        probs.append(f"the book must hold the {len(reg)} tickets in the order of the registry, found {len(order)}")
    matrix = {r["leaf_id"]: split_ids(r["ticket_themes"]) for r in read_csv("coverage-matrix.csv")}
    hints_md = texts.get("07-hints.md", "")
    hint_tabs = [{r[0][1:4]: r[1] for r in table_rows(s, "| Ticket | Hint |")} for s in re.split(r"(?m)^## ", hints_md)[1:]]
    if len(hint_tabs) != len(WORKBOOK_HINTS) or any(w not in h for w, h in zip(WORKBOOK_HINTS, re.findall(r"(?m)^## (.+)$", hints_md))):
        probs.append(f"07-hints.md must have one section for each hint: {', '.join(WORKBOOK_HINTS)}")
    words = lambda s: " ".join(re.sub(r"[`*>|\\]", " ", s).split())      # noqa: E731
    everything = words("\n".join(texts.values()))
    pages_text = words("\n".join(v for k, v in texts.items() if k != "07-hints.md"))
    n_words, n_secret, minutes = 0, 0, {}
    for t in reg:
        tid, name = t["id"], pages.get(t["id"])
        if not name:
            probs.append(f"{tid} has no page")
            continue
        page, at = texts[name], f"{workbook.BASE}/{name}"
        src = (ROOT / "tickets" / t["dir"] / "ticket.md").read_text(encoding="utf-8")
        lead = page.split("\n#### ", 1)[0]
        parts = dict(s.split("\n", 1) for s in page.replace("<!-- pagebreak -->\n", "").split("\n#### ")[1:])
        if f"\n## {tid} {t['title']}\n" not in page or not name.startswith(f"0{int(t['level'][1]) + 3}-"):
            probs.append(f"{at}: wrong title or chapter")
        if list(parts) != WORKBOOK_PARTS:
            probs.append(f"{at}: parts must be, in order: {', '.join(WORKBOOK_PARTS)}")
            continue
        sample, console = t["mode"] == "sample", any(h["via"] == "console" for h in t["hosts"].values())
        practice = "Reading, no lab needed" if sample else "Hands-on in CML" + (", part SAMPLE" if "SAMPLE" in t["practice"] else "")
        fact = (table_rows(lead, "| Level | Faults | Time | Practice | Manual step |") or [[""] * 5])[0]
        minutes[tid] = fact[2].split(" ")[0]
        if fact[:2] + fact[3:] != [t["level"], str(t["faults"]), practice, "yes" if console else "no"] or t["timebox"] and minutes[tid] != str(t["timebox"]):
            probs.append(f"{at}: the facts {fact} do not match the registry")
        # the same words as in ticket.md
        symptom = re.split(r"\n\| Level \|(?:.*\n)+?\n", lead, maxsplit=1)[-1]
        done = re.split(r"(?m)^(?:When the users' symptom is gone, run on ANSIBLE1:|This ticket has no automated check:)", md_section(src, "## Done when"))[0]
        for part, want, have in (("Symptom", md_section(src, "## Symptom"), symptom), ("Scope", md_section(src, "## Scope"), parts["Scope"]),
                                 ("Evidence to collect", md_section(src, "## Evidence to collect"), parts["Evidence to collect"]),
                                 ("Done when", done, parts["Done when"])):
            n_words += len(have.split())
            probs += [f"{at}: {part}: {x}" for x in reworded(want, have)]
        for file, title in LG_SECTIONS.items():
            if file in "".join(md_section(src, f"## {x}") for x in ("Symptom", "Scope", "Start point", "Evidence to collect", "Hints")):
                num = next((k for k, v in lg.items() if v == title), "?")
                if not re.search(rf"Lab Guide (?:chapter|section) {re.escape(num)}\b", page + "".join(h.get(tid, "") for h in hint_tabs)):
                    probs.append(f"{at}: {file} must become Lab Guide {num} {title}")
        want = [ln for lang, lines, _ in md_blocks(md_section(src, "## Start point")) if lang == "console" for ln in lines]
        have = [ln for lang, lines, _ in md_blocks(parts["Start"]) if lang == "console" for ln in lines]
        if want != have:
            probs.append(f"{at}: Start shows other commands than ticket.md: {sorted(set(want) ^ set(have))}")
        plays = re.findall(r"playbooks/(\w+)\.yml(?: -e ticket=(T\d\d))?", parts["Start"] + parts["Check and restore"])
        checked = bool(t["probes"] or any(t["checks"].values()))
        need = [] if sample else [("ticket_inject", tid)] + ([("ticket_verify", tid)] if checked else []) + [("ticket_restore", tid), ("verify_golden", "")]
        if plays != need:
            probs.append(f"{at}: playbooks {plays}, expected {need}")
        n_cause = sum(1 for r in table_rows(parts["Your notes"], "| Step | Your notes |") if r[0].startswith("Cause"))
        if n_cause != t["faults"]:
            probs.append(f"{at}: {n_cause} rows for the cause, {t['faults']} faults")
        want = [[leaf, lab.leaf[leaf]["title"], ", ".join(mod_leaf.get(leaf, [])), ", ".join(ref_leaf.get(leaf, []))] for leaf in t["leaf_ids"]]
        if table_rows(parts["Topics and reading"], "| Leaf | Topic of the exam blueprint | Lab Guide | Command Reference |") != want:
            probs.append(f"{at}: Topics and reading does not match the leaves {', '.join(t['leaf_ids'])} and the sections of the other guides")
        # hints: complete, in their chapter only
        want = [" ".join(h.split()) for h in re.findall(r"(?s)<details><summary>Hint \d[^<]*</summary>(.*?)</details>", src)]
        for k, (w, tab) in enumerate(zip(want, hint_tabs)):
            if tid not in tab:
                probs.append(f"{tid}: hint {k + 1} is missing")
                continue
            probs += [f"07-hints.md: {tid} hint {k + 1}: {x}" for x in reworded(w, tab[tid])]
            if words(tab[tid])[:60] in pages_text:
                probs.append(f"{tid}: hint {k + 1} stands outside the hints chapter")
        # no answer: no line of the fault or of the host steps, no configuration block, no sentence of the solution
        mine = page + "\n".join(h.get(tid, "") for h in hint_tabs)
        secret = [x for d in t["inject"] for x in leaf_lines(tickets.lines_of(t["inject"][d]))]
        secret += [re.sub(r"^sudo ", "", c) for h in t["hosts"].values() for c in h["inject"]]
        n_secret += len(set(secret))
        probs += [f"{at}: shows the fault (`{x}`)" for x in dict.fromkeys(secret) if x and x in mine]
        if "```ios" in page:
            probs.append(f"{at}: a configuration block belongs in the solution")
        sol = (ROOT / "tickets" / "solutions" / f"{tid}.md").read_text(encoding="utf-8")
        for part in ("Root cause", "Fix", "Exam lesson"):
            for s in re.split(r"(?<=[.:]) ", words(outside_fences(md_section(sol, f"## {part}")))):
                if len(s.split()) >= 8 and s in everything:
                    probs.append(f"the book quotes the solution of {tid}: {s[:80]!r}")
    # --- level tables, progress log, leaves
    rows = [r for k in texts for r in table_rows(texts[k], "| Ticket | Title | Minutes | Blueprint leaves |")]
    if [[r[0][1:4]] + r[1:] for r in rows] != [[t["id"], t["title"], minutes.get(t["id"]), ", ".join(t["leaf_ids"])] for t in reg]:
        probs.append("the ticket lists of chapters 4 to 6 do not match the ticket pages")
    prog = texts.get("08-progress.md", "")
    rows = table_rows(prog, head(workbook.LOG_HEAD))
    if [[r[0][1:4], r[0].split(") ", 1)[1]] + r[1:3] for r in rows] != [[t["id"], t["title"], t["level"], minutes.get(t["id"])] for t in reg]:
        probs.append("the progress log needs one row for each ticket, with its title, level and time")
    rows = table_rows(prog, "| Leaf | Topic of the exam blueprint | Tickets |")
    if [r[0] for r in rows] != list(lab.leaf):
        probs.append(f"the leaf table must have the {len(lab.leaf)} leaves in order")
    for leaf, title, got in rows:
        want = sorted(matrix.get(leaf, []))
        if title != lab.leaf[leaf]["title"] or re.findall(r"\[(T\d\d)\]", got) != want or not want and mod_leaf.get(leaf) and f"Lab Guide {', '.join(mod_leaf[leaf])}" not in got:
            probs.append(f"the leaf table is wrong for {leaf}: {got[:60]}")
    n_cov = sum(1 for v in matrix.values() if v)
    title, how = (base / "guide.yml").read_text(encoding="utf-8"), texts.get("01-how-to.md", "")
    per = [sum(1 for t in reg if t["level"] == x) for x in ("L1", "L2", "L3")]
    if f'"{len(reg)}: {per[0]} with one fault, {per[1]} with two, {per[2]} with three' not in title or f'"{n_cov} of the {len(matrix)} leaf items' not in title:
        probs.append(f"the title page must say {len(reg)} tickets, {per[0]}/{per[1]}/{per[2]} with one, two, three faults, and {n_cov} of {len(matrix)} leaves")
    manual = [t["id"] for t in reg if any(h["via"] == "console" for h in t["hosts"].values())]
    if f"The tickets {', '.join(manual[:-1])} and {manual[-1]} change" not in how:
        probs.append(f"section 1.4 must name the tickets with a manual step: {', '.join(manual)}")
    # --- syslog tables against the golden configurations
    sysl, sent = texts.get("03-syslog.md", ""), {}
    for node in lab.nodes:
        cfg = golden_cfg(node["name"])
        if re.search(r"(?m)^logging host ", cfg):
            get = lambda key, default, c=cfg: (re.findall(rf"(?m)^logging {key} (\S+)", c) or [default])[0]     # noqa: E731
            sent[node["name"]] = [get("facility", "local7"), get("trap", "informational"), get("source-interface", "-")]
    shown = {d: [r[1], r[2].split(" ")[0], r[3]] for r in table_rows(sysl, head(workbook.SENDER_HEAD)) for d in r[0].split(", ")}
    for d in sorted(set(sent) | set(shown)):
        if sent.get(d) != shown.get(d):
            probs.append(f"the sender table says {shown.get(d)} for {d}, its golden configuration {sent.get(d)}")
    for r in table_rows(sysl, head(workbook.SENDER_HEAD)):
        if f"(0 to {IOS_SEVERITIES.index(r[2].split(' ')[0])})" not in r[2]:
            probs.append(f"the sender table gives a wrong range: {r[2]}")
    rows = table_rows(sysl, head(workbook.SEVERITY_HEAD))
    if [r[:3] for r in rows] != [[str(k), w, s] for k, (w, s) in enumerate(zip(IOS_SEVERITIES, ("emerg", "alert", "crit", "err", "warning", "notice", "info", "debug")))]:
        probs.append("the severity table must have the levels 0 to 7 with their IOS and syslog names")
    for r in rows:
        k = sum(1 for v in sent.values() if IOS_SEVERITIES.index(v[1]) >= int(r[0]))
        want = f"all {len(sent)} devices" if k == len(sent) else f"{k} of {len(sent)} devices" if k else "no device"
        if not r[5].startswith(want):
            probs.append(f"severity {r[0]}: {want} send it to SYSLOG1, the table says {r[5]}")
        probs += [f"severity {r[0]}: the example {x} has another severity" for x in MNEMONIC.findall(r[4]) if x.split("-")[-2] != r[0]]
    corpus = "\n".join(p.read_text(encoding="utf-8") for d in ("labs", "tickets", "ai-ops", "ansible/playbooks") for p in sorted((ROOT / d).rglob("*"))
                       if p.suffix in (".md", ".yml", ".txt"))
    books = list(texts.values()) + [p.read_text(encoding="utf-8") for p in sorted((ROOT / cmdref.BASE).glob("*.md"))]
    known = set(MNEMONIC.findall(corpus)) | set(CISCO_MESSAGES)
    probs += [f"the message {x} is in no lab or ticket, and has no source in CISCO_MESSAGES" for x in sorted({x for v in books for x in MNEMONIC.findall(v)} - known)]
    msgs = table_rows(sysl, head(workbook.MESSAGE_HEAD))
    if [r[0].split("-")[-2] for r in msgs] != sorted(r[0].split("-")[-2] for r in msgs) or len({r[0] for r in msgs}) != len(msgs):
        probs.append("the message table must be sorted by severity, without repetition")
    # first commands: the named section of the Command Reference explains at least one of them, and no section is wrong
    n_first = 0
    for cells, refs in [(r[2], r[3]) for r in msgs] + [(r[2], r[3]) for r in table_rows(texts.get("02-method.md", ""), "| Layer | Question | Commands | Command Reference |")]:
        cmds = [c.replace("\\|", "|") for c in re.findall(r"`([^`]+)`", cells)]
        n_first += len(cmds)
        for c in cmds:
            if not any(explains(x, c) for x in ref_syntax):
                probs.append(f"`{c}` has no row in the Command Reference")
        for x in dotted(refs):
            if x not in ref_syntax:
                probs.append(f"the Command Reference has no section {x}")
        if not any(explains(x, c) for x in dotted(refs) for c in cmds):
            probs.append(f"sections {refs} of the Command Reference explain none of {cmds}")
    # --- the worked case and the path of the method chapter
    method = texts.get("02-method.md", "")
    ios = [(re.findall(r"On \*\*([A-Z0-9-]+)\*\*", before)[-1], [x for x in lines if x not in ("configure terminal", "end")])
           for lang, lines, before in md_blocks(method) if lang == "ios"]
    if len(ios) != 2 or ios[0][0] != ios[1][0]:
        probs.append("the worked case needs one block that builds the fault and one that repairs it")
    else:
        dev, (ifline, bad), (_, good) = ios[0][0], ios[0][1], ios[1][1]
        gold = [x for x, _ in next((k for x, k in startstates.tree(golden_cfg(dev)) if x == ifline), [])]
        if good.strip() not in gold or bad.strip() in gold:
            probs.append(f"the worked case: `{good.strip()}` must be golden on {dev} {ifline}, `{bad.strip()}` must not")
        for t in reg:
            if bad.strip() in [x.strip() for x in tickets.lines_of(t["inject"].get(dev, []))]:
                probs.append(f"the worked case is the fault of {t['id']}")
    cables = {frozenset(((r["a_node"], r["a_interface"]), (r["b_node"], r["b_interface"]))) for r in read_csv("cabling.csv")}
    members = {}
    for node in lab.nodes:
        for m in re.finditer(r"(?m)^interface (\S+)\n((?: .*\n)+)", golden_cfg(node["name"])):
            for g in re.findall(r"(?m)^ channel-group (\d+) ", m[2]):
                members.setdefault((node["name"], f"Port-channel{g}"), set()).add(m[1])
    full = lambda s: re.sub(r"^Et(?=\d)", "Ethernet", s)      # noqa: E731
    path = table_rows(method, "| Device | In | Out | Command | What the design says |")
    for x, y in zip(path, path[1:]):
        ends = [members.get((r[0], p), {p}) for r, p in ((x, full(x[2].split(", ")[-1])), (y, full(y[1].split(", ")[0])))]
        if not any(frozenset(((x[0], p), (y[0], q))) in cables for p in ends[0] for q in ends[1]):
            probs.append(f"follow the path: no cable from {x[0]} {x[2]} to {y[0]} {y[1]}")
    if len(path) < 4:
        probs.append("follow the path: the table is missing")
    return result(sorted(set(probs)), info=[
        f"{len(reg)} tickets ({'/'.join(map(str, per))} with one, two, three faults), {n_cov} of {len(matrix)} leaves; {n_words} words of symptom, scope, evidence and "
        f"done-when equal to ticket.md, {sum(map(len, hint_tabs))} hints in their own chapter; {n_secret} fault lines and the solution texts are not in the book; "
        f"{len(sent)} syslog senders, {len(msgs)} messages and {n_first} first commands checked; {n['cmd']} device and {n['lin']} host commands, "
        f"{n['span']} commands in the text, {n['sample']} output blocks labelled SAMPLE, {n_link} links"])


SOLUTION_PARTS = ["Answer", "Why it happens", "Evidence", "Repair", "Proof that it is gone", "Exam lesson"]
# What the book may leave out or replace: notes for the project (feature notes, decisions, "Expected"), paths of the repository.
PROJECT_NOTE = re.compile(r"\bF\d{2,3}\b|\bD-\d+\b|\bExpected\b|`configs/")
GONE_TOKENS = ((re.compile(r"`([^`]+)`"), lambda m: re.escape(m[1])),
               (re.compile(r"\bLoopback(\d+)\b"), lambda m: rf"\bLo(?:opback)?{m[1]}\b"),
               (re.compile(r"\bEthernet([\d/]+)\b"), lambda m: rf"\bEt(?:hernet)?{m[1]}\b"),
               (re.compile(r"\bVLAN (\d+)\b"), lambda m: rf"^{m[1]} "),
               (re.compile(r"\b[Ee]ntry (\d+)\b"), lambda m: rf"^{m[1]} "),
               (re.compile(r"\b(\d+\.\d+\.\d+\.\d+)\b"), lambda m: rf"\b{re.escape(m[1])}\b"))


def without_notes(want, have):
    """Differences between a text of a solution and the same text in the book, apart from the notes for the project."""
    import difflib
    clean = lambda x: re.sub(r"<!--.*?-->", "", x).split()      # noqa: E731
    a, b, out = clean(want), clean(have), []
    for op, i, j, k, m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        old, new = " ".join(a[i:j]), " ".join(b[k:m])
        if op != "equal" and not PROJECT_NOTE.search(" ".join(a[max(0, i - 1):j + 2])) and not re.fullmatch(r"`http://\S+`", new):
            out.append(f"{old!r} became {new!r}")
    return out


def squeezed(lines):
    return [" ".join(x.split()) for x in lines]


def outputs_of(text):
    """{command: output lines} of a Markdown text: an output block belongs to all commands of the console block before it."""
    out, cmds = {}, []
    for lang, lines, _ in md_blocks(text):
        if lang == "console":
            cmds = [x.strip() for x in lines if x.strip()]
        elif lang == "text":
            for c in cmds:
                out.setdefault(c, []).extend(squeezed(lines))
            cmds = []
    return out


def flat_config(tree, path=()):
    return {(path, ln) for ln, _ in tree} | {x for ln, kids in tree for x in flat_config(kids, path + (ln,))}


def config_changes(gold, bad):
    """What a reader must find in the table golden/fault: {(section, line)} on both sides. Defaults (`no ...`) do not count, but a missing
    `no shutdown` is a shutdown; the children of a line that is gone are gone with it."""
    g, b = flat_config(gold), flat_config(bad)
    out = []
    for one, two in ((g, b), (b, g)):
        only = one - two
        out.append({(path, ln) for path, ln in only if not (path and (path[:-1], path[-1]) in only) and (ln == "no shutdown" or not ln.startswith("no "))})
    out[1] |= {(path, "shutdown") for path, ln in out[0] if ln == "no shutdown"}
    return out


@gate("G56", "Docs", "Troubleshooting Solutions: 40 answers with the words of tickets/solutions; one cause for each fault, on the device that has it, with a "
                     "command of the evidence list and the output line that proves it; every evidence command answered; the golden/fault tables match the "
                     "configurations; chapters 1 to 3 give nothing away")
def g_solutions(lab):
    base = ROOT / solutions.BASE
    texts = {p.name: p.read_text(encoding="utf-8") for p in sorted(base.glob("*.md"))}
    if not texts:
        return result([f"{solutions.BASE}: no sources: run make build"])
    head = lambda cols: "| " + " | ".join(cols) + " |"      # noqa: E731
    try:
        mine, book = ([b for c in docs.load(ROOT, g)["chapters"] for b in c["blocks"]] for g in (solutions.GUIDE, workbook.GUIDE))
        other = {g: [b for c in docs.load(ROOT, g)["chapters"] for b in c["blocks"] if b["t"] == "h"] for g in ("01-Lab-Guide", cmdref.GUIDE)}
    except (docs.DocsError, mddoc.GuideError, ValueError) as exc:
        return result([str(exc)])
    lg, mod_leaf, ref_leaf, ref_syntax = guide_index(other)
    probs, n_link = ticket_links(mine)
    p2, n = book_rules(lab, solutions.BASE, texts, lg, {"curl"})         # curl: the web probe of T34
    probs += p2
    numbers = [{b["title"]: b["num"] for b in blocks if b["t"] == "h" and re.match(r"T\d\d ", b["title"])} for blocks in (mine, book)]
    reg = [t for t in tickets.registry(lab, ROOT) if t["status"] == "ready"]
    if numbers[0] != numbers[1] or [x.split(" ")[0] for x in numbers[0]] != [t["id"] for t in reg]:
        probs.append("each ticket must have the same section number here and in the workbook")
    pages = {m[0]: k for k in texts for m in [re.search(r"T\d\d", k)] if m}
    work = {m[0]: p.read_text(encoding="utf-8") for p in (ROOT / workbook.BASE).glob("*.md") for m in [re.search(r"T\d\d", p.name)] if m}
    n_words = n_proof = n_mark = n_change = n_line = n_told = 0
    causes, secret = [], []
    for t in reg:
        tid = t["id"]
        if tid not in pages:
            probs.append(f"{tid} has no answer")
            continue
        page, at = texts[pages[tid]], f"{solutions.BASE}/{pages[tid]}"
        lead, *rest = page.split("\n#### ")
        parts = dict(x.split("\n", 1) for x in rest)
        if list(parts) != SOLUTION_PARTS:
            probs.append(f"{at}: parts must be, in order: {', '.join(SOLUTION_PARTS)}")
            continue
        if "<!-- pagebreak -->\n## " not in lead:
            probs.append(f"{at}: an answer starts on a new page")
        src = (ROOT / "tickets" / "solutions" / f"{tid}.md").read_text(encoding="utf-8")
        ask = md_section((ROOT / "tickets" / t["dir"] / "ticket.md").read_text(encoding="utf-8"), "## Evidence to collect")
        sample = t["mode"] == "sample"
        # --- the words of the solution
        shown = ask.split("\nWrite down:")[0] + "\n" if sample else ""             # a reading exercise: the outputs of the ticket come first
        repair, study = parts["Repair"], parts["Exam lesson"].split("\n**Study again.** ")
        if "\n| " in repair and not sample:
            repair = re.split(r"(?m)^\|.*\n(?!\|)", repair, maxsplit=1)[-1]
        for part, want, have in (("Why it happens", md_section(src, "## Root cause"), parts["Why it happens"]), ("Evidence", shown + md_section(src, "## Evidence"), parts["Evidence"]),
                                 ("Repair", md_section(src, "## Fix"), repair), ("Exam lesson", md_section(src, "## Exam lesson"), study[0])):
            n_words += len(have.split())
            probs += [f"{at}: {part}: {x}" for x in without_notes(want, have)]
        probs += [f"{at}: no answer to `{x}`" for x in unanswered(ask, parts["Evidence"])]
        n_told += len(evidence_commands(ask))
        # --- facts
        where = set(t["inject"]) | set(t["hosts"])
        rows = table_rows(parts["Answer"], head(solutions.ANSWER_HEAD))
        named = list(dict.fromkeys(x for r in rows for x in re.findall(r"\*\*([A-Z0-9-]+)\*\*", r[1])))
        minutes = (table_rows(work.get(tid, ""), head(workbook.FACT_HEAD)) or [[""] * 5])[0][2]
        if table_rows(lead, head(solutions.FACT_HEAD)) != [[t["level"], str(t["faults"]), minutes, ", ".join(t["leaf_ids"]), ", ".join(named)]]:
            probs.append(f"{at}: the facts do not match the registry, the workbook or the answer")
        if [r[0] for r in rows] != [str(k + 1) for k in range(t["faults"])]:
            probs.append(f"{at}: {len(rows)} causes for {t['faults']} faults")
        if not sample and (not set(named) <= where or not set(t["inject"]) <= set(named)):
            probs.append(f"{at}: the causes name {sorted(named)}, the fault is on {sorted(where)}")
        # --- the proof of each cause: a command of the evidence list, and a line that the healthy network does not print
        outs, marked = outputs_of(parts["Evidence"]), set()
        healthy = {f"{dev}# {k['cmd']}": squeezed(k["sample"].splitlines()) for dev, ks in t["checks"].items() for k in ks}
        told = {r[0].strip("`"): r[1] for r in table_rows(parts["Evidence"], EVIDENCE_HEAD)}
        for m in re.finditer(r"(?:<!-- mark ([\d ]+) -->\n)?```text\n(.*?)```", parts["Evidence"], re.S):
            lines = squeezed(m[2].splitlines())
            if not m[1] and len(lines) < 4:                  # the whole output belongs to the proof
                marked |= set(lines)
            marked |= {lines[int(k) - 1] for k in (m[1] or "").split() if 0 < int(k) <= len(lines)}
            n_mark += len((m[1] or "").split())
        for r in rows:
            causes.append((tid, r[1], (re.findall(r"`([^`]+)`", r[2]) or [""])[0]))
            cmd, _, proof = r[2].partition("<br>")
            cmd = cmd.strip("`")
            n_proof += 1
            if cmd not in evidence_commands(ask):
                probs.append(f"{at}: `{cmd}` is not in the evidence list of the ticket")
                continue
            good, output = healthy.get(cmd), outs.get(cmd, [])
            if re.fullmatch(r"`[^`]+`", proof) and proof.strip("`") in output:
                if proof.strip("`") not in marked:
                    probs.append(f"{at}: the proof line {proof} is not marked in the evidence")
                if good and proof.strip("`") in good:
                    probs.append(f"{at}: {proof} is also in the output of the healthy network, it proves nothing")
            elif told.get(cmd) != proof:                     # otherwise the proof is a line that is not there
                tokens = [make(m) for rx, make in GONE_TOKENS for m in rx.finditer(proof)]
                missing = [x for x in tokens if good and any(re.search(x, ln) for ln in good) and output and not any(re.search(x, ln) for ln in output)]
                if not missing:
                    probs.append(f"{at}: `{cmd}` does not prove: {proof}")
        # --- golden against fault, computed again from the configurations
        want, have = [], []
        for dev in t["inject"]:
            sides = config_changes(*(startstates.tree(x) for x in (tickets.golden_text(lab, {}, ROOT, dev), tickets.faulted_text(lab, {}, ROOT, t, dev))))
            want += [(dev, k, path, ln) for k, side in enumerate(sides) for path, ln in side]
        diff = table_rows(parts["Repair"], head(solutions.DIFF_HEAD))
        for r in diff:
            if r[0] in t["inject"]:
                path = tuple(re.findall(r"`([^`]+)`", r[1]))
                have += [(r[0], k, path, ln) for k, c in enumerate(r[2:4]) for ln in re.findall(r"`([^`]+)`", c)]
        n_change += len(want)
        probs += [f"{at}: the table golden/fault: {x[0]} {' '.join(x[2])} `{x[3]}` is {'missing' if x in want else 'wrong'}" for x in sorted(set(want) ^ set(have))]
        for name in t["hosts"]:
            mine_ = [r for r in diff if r[0] == name]
            steps = " ".join(t["hosts"][name]["inject"] + [x for v in t["hosts"][name]["expect"].values() for x in v])
            if name == "DNS2":                               # copies the zone of DNS1, nothing changes on it by hand
                continue
            if not mine_ or not all(any(w.strip(".,()") in steps for w in f"{r[2]} {r[3]}".split() if len(w) > 2) for r in mine_):
                probs.append(f"{at}: the table golden/fault does not say what changed on {name}")
        # --- lines to see after the repair: from the SAMPLE of the check, and not in the output with the fault
        checks = [(f"{dev}# {k['cmd']}", k) for dev, ks in t["checks"].items() for k in ks] + [(None, p) for p in t["probes"]]
        rows = table_rows(parts["Proof that it is gone"], head(solutions.CHECK_HEAD))
        if len(rows) != len(checks):
            probs.append(f"{at}: {len(rows)} rows for {len(checks)} checks")
        for (cmd, k), r in zip(checks, rows):
            seen = [x for x in re.findall(r"`([^`]+)`", r[1])]
            n_line += len(seen)
            words = r[0].strip("`").split(" ")
            if cmd and r[0].strip("`") != cmd or not cmd and not {x for x in k.get("argv", str(k.get("remote", "")).split()) if x[0] not in "+-" and not x.isdigit()} <= set(words):
                probs.append(f"{at}: {k['id']}: {r[0]} is not the command of the check")
            if k.get("sample") and not set(seen) <= set(squeezed(k["sample"].splitlines())) or not seen:
                probs.append(f"{at}: {k['id']}: the line to see is not in its SAMPLE")
            if set(seen) <= set(squeezed(k["fault_sample"].splitlines())) and "Must be gone" not in r[2]:
                probs.append(f"{at}: {k['id']}: the lines to see are there with the fault too")
            if len(re.findall("Must be gone", r[2])) != len(k.get("absent") or []):
                probs.append(f"{at}: {k['id']}: the lines that must be gone do not match the check")
        # --- where to study
        links = re.findall(r"leaf (\S+): (.*?)(?:;|\.$)", study[-1].strip().replace("Leaf", "leaf", 1))
        want = [(leaf, ", ".join(x for x in (f"Lab Guide {', '.join(mod_leaf[leaf])}" if leaf in mod_leaf else "", f"Command Reference {', '.join(ref_leaf[leaf])}" if leaf in ref_leaf else "") if x))
                for leaf in t["leaf_ids"]]
        if len(study) != 2 or links != want:
            probs.append(f"{at}: Study again does not match the leaves {', '.join(t['leaf_ids'])} and the sections of the other guides")
        secret += [(tid, x) for d in t["inject"] for x in leaf_lines(tickets.lines_of(t["inject"][d])) if " " in x]
        secret += [(tid, r[1]) for r in table_rows(parts["Answer"], head(solutions.ANSWER_HEAD))]
    # --- nothing is given away before the answers: chapters 1 to 3 and the first pages of chapters 4 to 6
    front = [k for k in texts if re.match(r"0[1-3]-|0[4-6]-0-", k)]
    for name in front:
        for tid, x in secret:
            if x in texts[name]:
                probs.append(f"{solutions.BASE}/{name}: gives {tid} away: {x[:70]}")
        if name[1] in "123":
            probs += [f"{solutions.BASE}/{name}: names {x}, chapters 1 to 3 speak of no ticket but the example T08" for x in sorted(set(re.findall(r"\bT\d\d\b", re.sub(r"\| T\d\d to T\d\d \|", "", texts[name]))) - {"T08"})]
    # --- chapter 7 and 8: the same causes, counted again
    faults = sum(t["faults"] for t in reg)
    last, rows = "", []
    for r in table_rows(texts.get("07-all-answers.md", ""), head(solutions.ALL_HEAD)):
        last = r[0][1:4] or last
        rows.append((last, r[1], r[2].strip("`")))
    if rows != causes:
        probs.append(f"chapter 7 must repeat the {len(causes)} causes and commands of the answers in their order: {sorted(set(rows) ^ set(causes))[:2]}")
    pat = texts.get("08-patterns.md", "")
    kinds = table_rows(pat, head(solutions.FAMILY_HEAD))
    per = {}
    for r in kinds:
        for x in re.findall(r"\[(T\d\d)\]", r[2]):
            per[x] = per.get(x, 0) + 1
    if sum(int(r[1]) for r in kinds) != faults or set(per) != {t["id"] for t in reg} or any(per[t["id"]] > t["faults"] for t in reg if t["id"] in per):
        probs.append(f"the table of the kinds must hold {faults} faults and all {len(reg)} tickets")
    for r in table_rows(pat, head(solutions.PROOF_HEAD)):
        rule = [cmdref.Syntax(r[0].strip("`"), host) for host in (False, True)]
        bare = [(tid, re.sub(r"^\S+[#$] (?:sudo )?", "", cmd)) for tid, _, cmd in causes]
        hit = [tid for tid, cmd in bare if any(x.fits(cmdref.tokens(cmd, x.host)) for x in rule)]
        if str(len(hit)) != r[1] or list(dict.fromkeys(hit)) != re.findall(r"\[(T\d\d)\]", r[2]):
            probs.append(f"{r[0]} proved {len(hit)} faults ({', '.join(dict.fromkeys(hit))}), the table says {r[1]}")
        if not any(x.fits(cmdref.tokens(cmd, x.host)) for tid, cmd in bare if tid in hit for x in ref_syntax.get(r[3], [])):
            probs.append(f"section {r[3]} of the Command Reference does not explain {r[0]}")
    # --- numbers in the text, and the references to the workbook
    title = (base / "guide.yml").read_text(encoding="utf-8")
    levels = [sum(1 for t in reg if t["level"] == x) for x in ("L1", "L2", "L3")]
    if f"{len(reg)}: {levels[0]} with one fault, {levels[1]} with two, {levels[2]} with three. Together {faults} faults" not in title:
        probs.append(f"the title page must say {len(reg)} tickets ({'/'.join(map(str, levels))}) and {faults} faults")
    probs += [f"{solutions.BASE}/{name}: says {m[1]} faults, there are {faults}" for name, text in texts.items() for m in re.finditer(r"\b(\d\d) faults\b", text) if int(m[1]) != faults]
    wb = {b["num"]: b["title"] for b in book if b["t"] == "h" and b.get("num")}
    for name, near, want in (("01-how-to.md", r"progress log of the workbook \(chapter (\d+)\)", "Progress log"), ("02-judge.md", r"case of the workbook \(section ([\d.]+)\)", "One case from start to end"),
                             ("03-proof.md", r"Section ([\d.]+) of the workbook lists the twins", "Compare configurations")):
        m = re.search(near, texts.get(name, ""))
        if not m or wb.get(m[1]) != want:
            probs.append(f"{solutions.BASE}/{name}: the reference to the workbook section {want!r} is wrong")
    # --- chapter 3: both ends of one link, as in the golden configurations
    ends = re.search(r"\| Setting \| (\S+) (\S+) \| (\S+) (\S+) \| Rule \|\n.*\n((?:\|.*\n)+)", texts.get("03-proof.md", ""))
    if not ends:
        probs.append("chapter 3 needs the table with both ends of one link")
    else:
        for col, dev, ifname in ((1, ends[1], ends[2]), (2, ends[3], ends[4])):
            tree = dict(startstates.tree(golden_cfg(dev)))
            have = [x for x, _ in tree.get(f"interface {ifname}", [])]
            group = f"channel-group {ifname.removeprefix('Port-channel')} mode "
            modes = {x.removeprefix(group) for kids in tree.values() for x, _ in kids if x.startswith(group)}
            cells = [[c.strip() for c in ln.split("|")[1:-1]] for ln in ends[5].strip().splitlines()]
            val = {c[0]: c[col] for c in cells}
            lines = [f"ip address {val.get('IPv4 address')} {val.get('Mask')}", f"ip ospf network {val.get('OSPF network type')}"]
            if not set(lines) <= set(have) or not any(re.fullmatch(rf"ip ospf \d+ area {val.get('OSPF area')}", x) for x in have) or modes != {val.get("LACP mode of the members")}:
                probs.append(f"chapter 3: the values of {dev} {ifname} are not those of its golden configuration")
    return result(sorted(set(probs)), info=[
        f"{len(reg)} tickets, {faults} faults: {n_proof} causes with a command of the evidence list and its proof, {n_mark} marked output lines; {n_words} words equal to "
        f"tickets/solutions; {n_told} evidence commands answered; {n_change} changed configuration lines computed again; {n_line} lines to see after the repair are in the "
        f"SAMPLE of their check; {len(secret)} fault lines and causes are not in the front chapters; {n['cmd']} device and {n['lin']} host commands, {n['span']} commands in the "
        f"text, {n['sample']} output blocks labelled SAMPLE, {n_link} links"])


# =========================================================================== document 05 (S5-5)
MAP_HEAD = "| Leaf | Topic | Learn: Lab Guide | Look up: Command Reference | Practise |"
STEP_HEAD = "| No | Work | Leaves | Minutes | Done |"
OWN_CHAPTER = {"1.5": "6", "1.6": "5", "4.5": "7", "5.1": "8", "5.2": "8"}      # leaf or objective -> chapter of document 05


def plan_book():
    """(texts, blocks) of document 05, or (None, problem)."""
    texts = {p.name: p.read_text(encoding="utf-8") for p in sorted((ROOT / examplan.BASE).glob("*.md"))}
    if not texts:
        return None, f"{examplan.BASE}: no sources: run make build"
    try:
        return texts, [b for c in docs.load(ROOT, examplan.GUIDE)["chapters"] for b in c["blocks"]]
    except (docs.DocsError, mddoc.GuideError, ValueError) as exc:
        return None, str(exc)


def one_line(text):
    return " ".join(re.sub(r"[`*>|\\]", " ", text.replace("<br>", " ")).split())


def exercise_leaves(lab):
    """{exercise: leaves} read from the documents of the exercises: tickets, captures, Ansible, X01."""
    out = {}
    for path in [*sorted((ROOT / "tickets").glob("T*/ticket.md")), *sorted((ROOT / "labs").glob("captures/C*/README.md")), *sorted((ROOT / "labs").glob("ansible/A*/README.md")),
                 ROOT / "ai-ops" / "assisted-troubleshooting.md"]:
        text = path.read_text(encoding="utf-8")
        eid = re.search(r"(?m)^# ([TCAX]\d\d)\b", text)
        rows = table_rows(text, "| Blueprint leaf | Topic |")
        if not eid or not rows:
            raise ValueError(f"{path.relative_to(ROOT)}: no exercise ID or no table of the blueprint leaves")
        out[eid[1]] = [r[0] for r in rows]
    return out


@gate("G57", "Docs", "Exam Map and Study Plan: 52 leaves with their sections and exercises, weights of the exam topics, readiness checklist, values of the lab, "
                     "calculated numbers, the drills of ai-ops with answers only in chapter 9")
def g_exammap(lab):
    texts, blocks = plan_book()
    if texts is None:
        return result([blocks])
    try:
        other = {g: [b for c in docs.load(ROOT, g)["chapters"] for b in c["blocks"] if b["t"] == "h"] for g in ("01-Lab-Guide", cmdref.GUIDE)}
        leaves_of = exercise_leaves(lab)
    except (docs.DocsError, mddoc.GuideError, ValueError) as exc:
        return result([str(exc)])
    lg, mod_leaf, ref_leaf, ref_syntax = guide_index(other)
    probs, n_link = ticket_links(blocks)
    p2, n = book_rules(lab, examplan.BASE, texts, lg)
    probs += p2
    chapter = lambda k: "\n".join(t for name, t in texts.items() if int(name[:2]) in (k if isinstance(k, tuple) else (k,)))      # noqa: E731
    heads = {b["num"]: b["title"] for b in blocks if b["t"] == "h" and b.get("num")}
    for num, want in (("3.5", "Calendar"), ("8.1", "Agentic AI in short"), ("8.2", "Prompts"), ("8.3", "Prompt drills"), ("8.4", "Reviews of AI answers")):
        if heads.get(num) != want:                          # numbers that the steps and the title page print without a link
            probs.append(f"section {num} is {heads.get(num)!r}, the study plan means {want!r}")
    # --- the exam map
    cap = {x for s in next(m for m in lab.data["modules"] if m.get("capstone"))["capstone"]["score"] for x in s["leaves"]}
    rows, want = table_rows(chapter(2), MAP_HEAD), []
    for leaf in lab.leaf:
        own = OWN_CHAPTER.get(leaf) or OWN_CHAPTER.get(leaf.rsplit(".", 1)[0])
        learn = "<br>".join([", ".join(mod_leaf.get(leaf, []))] * (leaf in mod_leaf) + [f"chapter {own} here"] * bool(own))
        do = [x for x, ls in leaves_of.items() if leaf in ls]
        do += [f"P01 to P{lab.data['aiops']['prompts']:02d}"] * (leaf == "5.2") + [f"R01 to R{lab.data['aiops']['reviews']:02d}"] * (leaf in ("5.1", "5.2")) + ["CAP"] * (leaf in cap)
        want.append([leaf, lab.leaf[leaf]["title"], learn, ", ".join(ref_leaf.get(leaf, [])), ", ".join(do) or "in the module"])
    have = [r[:2] + [re.sub(r"\[(\d+)\]\(#[^)]+\)", r"\1", r[2])] + r[3:] for r in rows]
    probs += [f"exam map: {h} instead of {w}" for w, h in zip(want, have) if w != h][:8]
    if [r[0] for r in rows] != list(lab.leaf):
        probs.append(f"exam map: {len(rows)} rows, {len(lab.leaf)} leaf items in the order of the blueprint expected")
    doms = {int(float(d["id"])): d for d in lab.bp["domains"]}
    split = {k: [x for x in lab.leaf if x[0] == str(k)] for k in doms}
    mods = {r["module_id"]: split_ids(r["leaf_ids"]) for r in read_csv("modules.csv") if r["module_id"][0] == "M"}
    want = [[f"{k}. {d['title']}", f"{d['weight']} %", str(len(split[k])), str(sum(1 for ls in mods.values() if set(ls) & set(split[k]))),
             str(sum(1 for x, ls in leaves_of.items() if x[0] == "T" and set(ls) & set(split[k])))] for k, d in doms.items()]
    rows = table_rows(chapter(2), "| Domain | Weight | Leaf items | Modules | Tickets | Share of the plan |")
    if [r[:5] for r in rows] != want or not 98 <= sum(int(r[5].split()[0]) for r in rows) <= 102:
        probs.append(f"weight table: {rows} instead of {want}")
    verbs = {r[0].strip("*").lower(): split_ids(r[4]) for r in table_rows(chapter(2), "| Verb | Leaf items | What it asks for | How to train it | Topics |")}
    if verbs != {v: [k for k, x in lab.leaf.items() if x["verb"] == v] for v in {x["verb"] for x in lab.leaf.values()}}:
        probs.append("verb table: the topics do not match the verbs of the blueprint")
    # --- readiness checklist: every leaf once, no exercise that the plan needs unsolved
    rows = table_rows(chapter(4), "| Leaf | I can ... | Proof, without notes | 1st | 2nd |")
    if [r[0] for r in rows] != list(lab.leaf) or any(len(r[1]) < 20 or len(r[2]) < 20 for r in rows):
        probs.append(f"readiness checklist: {len(rows)} complete rows, one for each of the {len(lab.leaf)} leaf items expected")
    probs += [f"readiness checklist {r[0]}: {m[0]} gives an exercise of the plan away" for r in rows for m in re.finditer(r"\b[TAX]\d\d\b", r[2])]
    points = {k: 2 * len(v) for k, v in split.items()}
    res = [r[2] for r in table_rows(chapter(4), "| Domain | Weight | Points possible | 80 % | 1st | 2nd |")]
    if res != [str(x) for x in [*points.values(), sum(points.values())]]:
        probs.append(f"readiness result: points {res}, expected {points}")
    # --- commands without a prompt
    rules = [x for xs in ref_syntax.values() for x in xs]
    shows = [(k, span.replace("\\|", "|")) for k in range(1, 8) for span in re.findall(r"`(show [^`]+)`", outside_fences(chapter(k)))]
    probs += [f"chapter {k}: `{span}` has no syntax row in the Command Reference" for k, span in shows if not any(x.fits(cmdref.tokens(span, x.host)) for x in rules)]
    # --- values of the lab: WLANs, the tunnel
    wl = lab.data["wireless"]
    rows = {r[0].strip("`"): r for r in table_rows(chapter(6), "| SSID | Security | Authentication | VLAN | Access point | Radio |")}
    for x in wl["wlans"] + wl["standalone"]:
        r = rows.pop(x["ssid"], [""] * 6)
        auth = "802.1X with EAP" if "Enterprise" in x["security"] else "SAE" if "WPA3" in x["security"] else "PSK"
        radio = f"{x['band']}, channel {x['channel']}" if x.get("band") else "set by WLC1"
        if r[1:] != [x["security"], auth, str(x["vlan"]), ", ".join(x.get("aps") or [x["ap"]]), radio]:
            probs.append(f"chapter 6: {x['ssid']} is {r}, the inventory says otherwise")
    probs += [f"chapter 6: SSID {x} is not in the inventory" for x in rows]
    tun = {r[0]: r[1:] for r in table_rows(chapter(7), "| Value | SOHO1 | EDGE2 |")}
    for col, dev in enumerate(("SOHO1", "EDGE2")):
        tree = {h: [x for x, _ in kids] for h, kids in startstates.tree(golden_cfg(dev))}
        val = lambda name: re.sub("`", "", (tun.get(name) or ["", ""])[col])      # noqa: B023, E731
        t0 = tree["interface Tunnel0"]
        src = next(x.split()[-1] for x in t0 if x.startswith("tunnel source "))
        inner = ipaddress.ip_interface(val("Address of Tunnel0") or "0.0.0.0/32")
        nets = [f"ip route {i.network_address} {i.netmask} Tunnel0" for i in map(ipaddress.ip_network, val("Networks behind the tunnel").split("<br>")) if val("Networks behind the tunnel")]
        good = (f"ip address {inner.ip} {inner.netmask}" in t0 and f"tunnel destination {val('Outer address of the peer')}" in t0
                and any(x.startswith(f"ip address {val('Outer address of this router')} ") for x in tree[f"interface {src}"])
                and nets and set(nets) == {h for h in tree if h.startswith("ip route ") and h.endswith(" Tunnel0")})
        alg = re.findall(r"`([^`]+)`", " ".join((tun.get("IKEv2 proposal") or [""])[0:1] + (tun.get("Transform set") or [""])[0:1]))
        ike = next(v for h, v in tree.items() if h.startswith("crypto ikev2 proposal "))
        ts = next(h for h in tree if h.startswith("crypto ipsec transform-set "))
        if not good or len(alg) != 6 or not set(alg[:3]) <= set(ike) or not ts.endswith(f" {alg[3]} {alg[4]}") or alg[5] not in tree[ts]:
            probs.append(f"chapter 7: the tunnel values of {dev} are not those of its golden configuration")
    # --- calculated numbers
    calc, sums = chapter((5, 6, 9)), 0
    for a, b, c, d in re.findall(r"(\d+) dBm \+ (\d+) dBi - (\d+) dB = (\d+) dBm", calc) + [(a, c, b, d) for a, b, c, d in re.findall(r"(\d+) dBm - (\d+) dB \+ (\d+) dBi = (\d+) dBm", calc)]:
        sums += 1
        if int(a) + int(b) - int(c) != int(d):
            probs.append(f"EIRP: {a} + {b} - {c} is not {d} dBm")
    for a, b, d in re.findall(r"(-\d+)(?: dBm)? - \((-\d+)(?: dBm)?\) = (\d+) dB", calc):
        sums += 1
        if int(a) - int(b) != int(d):
            probs.append(f"SNR: {a} - ({b}) is not {d} dB")
    for a, b in re.findall(r"(\d+) dBm[|, a-z]+([\d.]+) mW", calc):
        sums += 1
        if abs(float(b) - 10 ** (int(a) / 10)) > 0.006 * float(b):
            probs.append(f"{a} dBm is {10 ** (int(a) / 10):.3g} mW, not {b} mW")
    for r in table_rows(chapter(6), "| Distance | Channel 6 (2.4 GHz) | Channel 36 (5 GHz) | Channel 37 (6 GHz) |"):
        for cell, mhz in zip(r[1:], (2437, 5180, 6135)):
            sums += 1
            loss = 20 * math.log10(4 * math.pi * int(r[0].split()[0]) * mhz * 1e6 / 299792458)
            if abs(int(cell.split()[0]) - loss) > 0.6:
                probs.append(f"free-space loss at {r[0]} and {mhz} MHz is {loss:.1f} dB, not {cell}")
    if sums < 24:
        probs.append(f"only {sums} calculations found in chapters 6 and 9: a table or an example is missing")
    # --- questions and cases have an answer; the drills and reviews are those of ai-ops; no answer before chapter 9
    ans = chapter(9)
    for k, title, name in ((6, "Wireless questions", "wireless questions"), (7, "IPsec questions", "IPsec questions")):
        asked = len(re.findall(r"(?m)^\d+\. ", md_section(chapter(k), f"## {title}")))
        got = [r[0] for r in table_rows(md_section(ans, f"## Answers: {name}"), "| No | Answer |")]
        if not asked or got != [str(x) for x in range(1, asked + 1)]:
            probs.append(f"chapter 9: {len(got)} answers to {asked} {name}")
    cases = [re.findall(rf"(?m)^### {w} (\d: .+)$", t) for w, t in (("Case", chapter(5)), ("Answer", md_section(ans, "## Answers: client cases")))]
    if not cases[0] or cases[0] != cases[1]:
        probs.append(f"chapter 9: the client cases {cases[1]} do not match {cases[0]}")
    ai, front = one_line(chapter(8)), one_line(chapter((1, 2, 3, 4, 5, 6, 7, 8)))
    drills_md, reviews_md = ((ROOT / "ai-ops" / f"{x}.md").read_text(encoding="utf-8") for x in ("prompt-drills", "output-reviews"))
    seen = [0, 0]
    for m in re.finditer(r"(?s)\n### (P\d\d) ([^\n]+)\n(.*?)<details><summary>Answer P\d\d</summary>\n\n\*\*([A-D])\*\* is the best prompt\.\n(.*?)</details>", drills_md):
        pid, title, body, letter, why = m.groups()
        seen[0] += 1
        opts = re.findall(r"(?s)\n\*\*([A-D])\*\*\n\n(.*?)(?=\n\*\*[A-D]\*\*\n|\Z)", body)
        page = re.search(rf"(?s)\n### {pid} {re.escape(title)}\n(.*?)(?=\n### |\n## |\Z)", chapter(8))
        table = {r[0]: one_line(r[1]) for r in table_rows(page[1], "|  | Prompt |")} if page else {}
        if table != {k: one_line(v) for k, v in opts} or len(opts) != 4:
            probs.append(f"chapter 8: {pid} is not the drill of ai-ops/prompt-drills.md")
        reply = re.search(rf"(?s)\n### Answer {pid}: ([A-D])\n(.*?)(?=\n### |\n## |\Z)", ans)
        reasons = {k: one_line(v) for k, v in re.findall(r"- \*\*([A-D])\*\*(?: \(best\))?: (.*)", why)}
        got = {r[0].strip("*"): one_line(r[1]).removeprefix("Best. ") for r in table_rows(reply[2], "|  | Why |")} if reply else {}
        if not reply or reply[1] != letter or got != reasons:
            probs.append(f"chapter 9: the answer to {pid} is not {letter} with the reasons of ai-ops/prompt-drills.md")
        probs += [f"{pid}: the reason for {k} stands before chapter 9" for k, v in reasons.items() if v in front]
    for m in re.finditer(r"(?s)\n## (R\d\d) ([^\n]+)\n(.*?)<details><summary>Review R\d\d</summary>\n(.*?)</details>", reviews_md):
        rid, title, body, reply = m.groups()
        seen[1] += 1
        page = re.search(rf"(?s)\n### {rid} {re.escape(title)}\n(.*?)(?=\n### |\n## |\Z)", chapter(8))
        claims = [one_line(x) for x in re.findall(r"(?m)^> \d+\. (.*)$", body.split("### The answer of the assistant", 1)[-1])]
        got = [one_line(r[1]) for r in table_rows(page[1], "| No | Statement | Verdict | Proof |")] if page else []
        if not claims or got != claims:
            probs.append(f"chapter 8: {rid} is not the review of ai-ops/output-reviews.md")
        verdicts = [r[:3] for r in table_rows(reply, "| Statement | Verdict | Why |")]
        mine = re.search(rf"(?s)\n### Review {rid} [^\n]+\n(.*?)(?=\n### |\n## |\Z)", ans)
        if not mine or table_rows(mine[1], "| No | Verdict | Why |") != verdicts:
            probs.append(f"chapter 9: the verdicts of {rid} are not those of ai-ops/output-reviews.md")
        probs += [f"{rid}: the verdict on statement {v[0]} stands before chapter 9" for v in verdicts if one_line(v[2]) in ai]
    if seen != [lab.data["aiops"]["prompts"], lab.data["aiops"]["reviews"]]:
        probs.append(f"ai-ops has {seen[0]} drills and {seen[1]} reviews that this gate can read")
    return result(sorted(set(probs)), info=[
        f"{len(lab.leaf)} leaf items with sections of both guides and their exercises; {len(shows)} show commands without a prompt have a syntax row; {sums} calculations repeated; "
        f"{seen[0]} drills and {seen[1]} reviews equal to ai-ops, answers in chapter 9 only; {n['cmd']} device and {n['lin']} host commands, {n['sample']} output blocks labelled SAMPLE, "
        f"{n['addr']} addresses in the plan, {n_link} links"])


def plan_minutes(lab):
    """{exercise of the plan: minutes} from the documents of the exercises and the values of plan.yml."""
    m = yaml.safe_load((ROOT / "generator" / "templates" / examplan.TEMPLATE / "plan.yml").read_text(encoding="utf-8"))
    mins, out = m["minutes"], {}
    for path in sorted((ROOT / "labs").glob("M[0-9][0-9]-*/README.md")):
        mid = path.parent.name[:3]
        n = len(re.findall(r"(?m)^\d+\. \*\*", md_section(path.read_text(encoding="utf-8"), "## Tasks")))
        out[mid] = mins["module"]["read"] + n * mins["module"]["task"] + mins["module"]["check"] + (mins["chapter"] if mid in m["chapters"] else 0)
    for r in re.findall(r"(?m)^\| \[(T\d\d)\]\([^)]*\) .* \| L\d \| (\d+) \|", (ROOT / workbook.BASE / "08-progress.md").read_text(encoding="utf-8")):
        out[r[0]] = int(r[1]) + mins["ticket"]
    for path in [*sorted((ROOT / "labs").glob("ansible/A*/README.md")), ROOT / "ai-ops" / "assisted-troubleshooting.md"]:
        text = path.read_text(encoding="utf-8")
        out[re.search(r"(?m)^# ([AX]\d\d)", text)[1]] = int(re.search(r"Plan about (\d+) minutes", text)[1])
    for path in (ROOT / "labs").glob("captures/C*/README.md"):
        out[path.parent.name[:3]] = mins["capture"]
    times = dict(re.findall(r"(?m)^\| \[([a-z-]+)\.md\]\([^)]*\) \| .* \| (\d+) min \|", (ROOT / "ai-ops" / "README.md").read_text(encoding="utf-8")))
    out["P01"], out["R01"], out["agentic"] = int(times["prompt-drills"]), int(times["output-reviews"]), int(times["agentic-ai"])
    for r in re.findall(r"(?m)^\| (\d) \| [^|]+ \| (\d+) min \|", (ROOT / "labs" / "capstone" / "README.md").read_text(encoding="utf-8")):
        out[f"CAP{r[0]}"] = int(r[1]) + (mins["capstone_start"] if r[0] == "1" else 0)
    return m, out


@gate("G58", "Docs", "Study plan: every module, ticket, capture, Ansible and AI exercise and capstone phase once, after the modules that teach it; minutes and sums right; "
                     "with an exam date the calendar holds every step on a study day before the exam (PENDING without the date)")
def g_studyplan(lab):
    texts, blocks = plan_book()
    if texts is None:
        return result([blocks])
    text, probs = texts["03-study-plan.md"], []
    title = yaml.safe_load((ROOT / examplan.BASE / "guide.yml").read_text(encoding="utf-8"))
    plan, minutes = plan_minutes(lab)
    leaves_of = exercise_leaves(lab)
    lg = {b["title"]: b["num"] for c in docs.load(ROOT, "01-Lab-Guide")["chapters"] for b in c["blocks"] if b["t"] == "h" and b.get("num")}
    mods = [r for r in read_csv("modules.csv") if r["module_id"][0] == "M"]
    names = {r["module_id"]: r["title"] for r in mods}
    teach = {leaf: r["module_id"] for r in mods for leaf in split_ids(r["leaf_ids"])}
    # --- the steps
    rows = table_rows(text, STEP_HEAD)
    if [r[0] for r in rows] != [str(k) for k in range(1, len(rows) + 1)]:
        probs.append("the steps are not numbered 1, 2, 3 ...")
    at, total = {}, 0
    for r in rows:
        no, work, mins = int(r[0]), r[1], int(r[3])
        total += mins
        m = re.match(r"(?:Module|Capture|Ansible|Exercise|Tickets?|Reviews|Prompt drills|Capstone phase) (\w\d\d|\d)(?: and (T\d\d)| to ([PR]\d\d))?", work)
        ids = [x for x in m.groups() if x and not re.match(r"[PR]", x)] if m else []
        if m and re.match(r"[PR]", m[1]):
            ids = [f"{m[1][0]}{k:02d}" for k in range(1, int(m[3][1:]) + 1)] if m[3] else []
            want = minutes[m[1]]
        elif work.startswith("Capstone phase"):
            ids = [f"CAP{m[1]}"]
            want = minutes[ids[0]]
        else:
            want = sum(minutes.get(x, 0) for x in ids)
        if ids and mins != want:
            probs.append(f"step {no}: {mins} minutes, the exercises need {want}")
        for x in ids:
            if x in at:
                probs.append(f"{x} is in the steps {at[x]} and {no}")
            at[x] = no
        if ids and ids[0][0] == "M" and f"Module {ids[0]} {names[ids[0]]} (Lab Guide {lg.get(ids[0] + ' ' + names[ids[0]])})" not in work:
            probs.append(f"step {no}: title or Lab Guide section of {ids[0]} is wrong")
        if ids and ids[0] == "X01":
            at[lab.data["aiops"]["exercise"]["ticket"]] = no
    need = set(names) | set(leaves_of) | {f"CAP{k}" for k in (1, 2, 3)}
    need |= {f"P{k:02d}" for k in range(1, lab.data["aiops"]["prompts"] + 1)} | {f"R{k:02d}" for k in range(1, lab.data["aiops"]["reviews"] + 1)}
    probs += [f"{x} is in no step" for x in sorted(need - set(at))] + [f"{x} is in a step, but not in the lab" for x in sorted(set(at) - need)]
    probs += [f"step {at[x]}: {x} comes before module {teach[leaf]}, which teaches {leaf}" for x, ls in leaves_of.items() if x in at for leaf in ls
              if leaf in teach and at.get(teach[leaf], 0) > at[x]]
    for rid, tid in re.findall(r"(?m)^## (R\d\d) .*\n\nTicket (T\d\d)", (ROOT / "ai-ops" / "output-reviews.md").read_text(encoding="utf-8")):
        if at.get(rid, 0) <= at.get(tid, 999):
            probs.append(f"review {rid} comes before its ticket {tid}")
    # --- sums, week plan, pace, shorter plan
    hours = round(total / 60)
    for where, have in (("chapter 3", text), ("title page", title["facts"]["Study plan"])):
        m = re.search(r"(\d+) steps(?: and needs|,) about (\d+) hours", have)
        if not m or (int(m[1]), int(m[2])) != (len(rows), hours):
            probs.append(f"{where}: must say {len(rows)} steps and {hours} hours")
    for part in re.split(r"(?m)^### Part ", text)[1:]:
        mine = [int(r[3]) for r in table_rows(part, STEP_HEAD)]
        if f"\n{len(mine)} steps, {round(sum(mine) / 60)} hours.\n" not in part:
            probs.append(f"part {part[0]}: {len(mine)} steps, {round(sum(mine) / 60)} hours")
    pace = table_rows(text, "| Weeks until the exam | 3 days a week | 4 days a week | 5 days a week | 6 days a week |")
    for r in pace:
        for days, cell in zip((3, 4, 5, 6), r[1:]):
            per = 10 * math.ceil(total / (int(r[0]) * days) / 10)
            if cell != f"{per} minutes" + (" (too much)" if per > plan["day_limit"] else ""):
                probs.append(f"pace table: {r[0]} weeks with {days} days are {per} minutes, not {cell}")
    short = table_rows(text, "| Order | What | How to shorten it | You save |")
    again = {"REPEAT1": plan["minutes"]["repeat"], "REPEAT2": plan["minutes"]["repeat"]}
    want = [sum({**minutes, **again}.get(x, 0) for x in c["drop"]) for c in plan["cut"]]
    if [r[3] for r in short] != [f"{x} minutes" for x in want] or f"saves {round(sum(want) / 60)} hours" not in text:
        probs.append(f"shorter plan: the rows save {want} minutes")
    if not pace:
        probs.append("the pace table is missing")
    weeks = table_rows(text, "| Week | " + " | ".join(f"{k} weeks" for k in plan["week_plans"]) + " |")
    exam, facts = plan["exam_date"], title["facts"]["Exam date"]
    if exam is None:
        for col, k in enumerate(plan["week_plans"], start=1):
            spans = [tuple(map(int, re.match(r"(\d+) to (\d+)<br>", r[col]).groups())) for r in weeks if r[col]]
            if len(spans) != k or [x for a, b in spans for x in range(a, b + 1)] != list(range(1, len(rows) + 1)):
                probs.append(f"the plan for {k} weeks does not hold every step once")
        if "The exam date is not set yet" not in text or not facts.startswith("Not set yet") or table_rows(text, "| Week | Date | Steps | Work | Minutes | Done |"):
            probs.append("without an exam date the book must say so and must not print a calendar")
        return result(probs, pending=True, info=[f"exam_date in generator/templates/{examplan.TEMPLATE}/plan.yml is not set: the calendar is missing. Everything else is checked: {len(rows)} steps, {total} minutes, "
                                                f"{len(at)} exercises once and after their modules"])
    # --- the calendar
    days = table_rows(text, "| Week | Date | Steps | Work | Minutes | Done |")
    long = f"{exam.day} {exam:%B} {exam.year}"
    if exam < plan["first_exam_day"] or facts != long or f"**{exam:%A}, {long}**" not in text:
        probs.append(f"the exam date {exam} is before the first day of version 2.0, or the book prints another one")
    last, seen, per_week = plan["edition"], [], {}
    for r in days[:-2]:
        m = re.match(r"(\w{3}) (\d+) (\w{3})$", r[1])
        day = next((d for d in (last + datetime.timedelta(days=k) for k in range(1, 370)) if f"{d.day} {d:%b}" == f"{m[2]} {m[3]}"), None) if m else None
        if day is None or f"{day:%a}" != m[1] or day > exam - datetime.timedelta(days=2):
            probs.append(f"calendar: {r[1]} is no study day between {last} and the exam")
            break
        last = day
        per_week.setdefault(day.isocalendar()[:2], []).append(day)
        a, _, b = r[2].partition(" to ")
        mine = list(range(int(a), int(b or a) + 1))
        seen += mine
        if r[4] != str(sum(int(rows[x - 1][3]) for x in mine)):
            probs.append(f"calendar: {r[1]} says {r[4]} minutes")
        ids = set(re.findall(r"\b[MTCAX]\d\d\b", " ".join(rows[x - 1][1] for x in mine if not rows[x - 1][1].startswith("Second pass"))))
        if not ids - {"T14"} <= set(re.findall(r"\b[MTCAX]\d\d\b", r[3])):
            probs.append(f"calendar: {r[1]} does not name all of {sorted(ids)}")
    if seen != list(range(1, len(rows) + 1)):
        probs.append("the calendar does not hold every step once and in order")
    if max(map(len, per_week.values()), default=0) > 6:
        probs.append("the calendar has a week without a free day")
    if len(days) < 3 or f"{exam:%a} {exam.day} {exam:%b}" not in days[-1][1] or "**Exam**" not in days[-1][3]:
        probs.append("the last row of the calendar must be the exam")
    return result(probs, info=[f"exam on {exam}: {len(rows)} steps, {total} minutes on {len(days) - 2} study days from {days[0][1] if days else '-'} to {last}; {len(at)} exercises once and after their modules"])

# =========================================================================== real Internet access (fix loop)
PLUMBING = {"wan-emulator", "external-connector", "oob-switch"}     # nodes without an address of their own
ACL_PORTS = {"www": 80, "domain": 53, "bootps": 67, "bootpc": 68}


def acl_permits(acl, src, dst=None, proto="ip", sport=0, dport=0, flag=""):
    """First match of a standard or extended ACL (inventory entries) for one packet; the implicit end denies."""
    def side(tok):
        if tok[0] == "any":
            return (lambda ip: True), tok[1:]
        if tok[0] == "host":
            return (lambda ip, a=tok[1]: str(ip) == a), tok[2:]
        base, wild = int(ipaddress.ip_address(tok[0])), int(ipaddress.ip_address(tok[1]))
        return (lambda ip: int(ip) | wild == base | wild), tok[2:]

    def port(tok, number):
        if tok[:1] != ["eq"]:
            return True, tok
        return number == (int(tok[1]) if tok[1].isdigit() else ACL_PORTS[tok[1]]), tok[2:]

    for e in acl["entries"]:
        action, *tok = e.split()
        if action == "remark":
            continue
        if acl["type"] == "standard":
            hit = side(tok)[0](src)
        else:
            s_ok, rest = side(tok[1:])
            sp_ok, rest = port(rest, sport)
            d_ok, rest = side(rest)
            dp_ok, rest = port(rest, dport)
            rest = [w for w in rest if w != "log"]
            hit = tok[0] in ("ip", proto) and s_ok(src) and sp_ok and d_ok(dst) and dp_ok and (not rest or rest == [flag])
        if hit:
            return action == "permit"
    return False


@gate("G59", "L2/L3", "Real Internet: every node with an IPv4 address has a gateway, a resolver, permits in the ACLs on its way and a PAT entry at its site edge and at the Internet gateway")
def g_internet(lab):
    probs = []
    gw = lab.node[lab.data["oob"]["internet_gateway"]]
    far = ipaddress.ip_address(".".join(("8", "8", "8", "8")))      # any real address; built here because of G37
    new = [("udp", 40000, 53, ""), ("tcp", 40000, 80, ""), ("tcp", 40000, 443, ""), ("icmp", 0, 0, "echo")]
    back = [("udp", 53, 40000, ""), ("tcp", 80, 40000, "established"), ("tcp", 443, 40000, "established"), ("icmp", 0, 0, "echo-reply")]
    l3 = lab.all_l3()
    # 1. the Internet gateway: uplink, PAT, DNS forwarder, resolver chain
    pat = (gw.get("nat") or {}).get("pat") or {}
    up = next((i for i in lab.l3_interfaces(gw) if i.slot == pat.get("outside_slot") and i.kind == "oob"), None)
    if up is None or up.ipv4_mode != "dhcp" or up.nat != "outside":
        probs.append(f"{gw['name']}: the PAT outside interface is not a DHCP client on the OOB segment")
    elif lab.peer(gw["name"], up.slot)[0] != lab.data["oob"]["switch"]:
        probs.append(f"{gw['name']} {up.name}: not cabled to {lab.data['oob']['switch']}")
    cfg = golden_cfg(gw["name"]).splitlines()
    if "ip dns server" not in cfg or "no ip domain lookup" in cfg or any(x.startswith("ip name-server") for x in cfg):
        probs.append(f"{gw['name']}: must forward DNS with the resolver of its lease (`ip dns server`, no fixed name server, lookups on)")
    pub = lab.node[lab.data["dns"]["public"]["server"]]
    conf = (ROOT / "services" / "dnsmasq" / pub["name"] / "dnsmasq.conf").read_text(encoding="utf-8")
    upstream = re.findall(r"(?m)^server=(\S+)$", conf)
    if len(upstream) != 1 or gw["name"] not in lab.owner_of(upstream[0]):
        probs.append(f"{pub['name']}: upstream {upstream} is not {gw['name']}")
    gw_acl = lab.acls.get(pat.get("acl"))
    private = [r for r in gw.get("static_routes", []) if r["next_hop"] == "Null0" and ipaddress.ip_network(r["prefix"]) == TEN]
    if not private:
        probs.append(f"{gw['name']}: 10.0.0.0/8 must end in Null0, else private packets follow the default route out of the lab")

    def exits(name, seen=()):
        """Routers with PAT (or provider routers) a packet for the Internet leaves through, over every default route."""
        n = lab.node[name]
        if name in seen:
            return set()
        if name == gw["name"] or (n.get("nat") or {}).get("pat"):
            return {name}
        hops = [r for r in n.get("static_routes", []) if r["prefix"] == "0.0.0.0/0" and (not n.get("ospf") or int(r.get("distance", 1)) < 110)]
        if hops:
            return {e for r in hops for o in lab.owner_of(r["next_hop"]) for e in exits(o, (*seen, name))}
        if n.get("ospf"):
            return {o["name"] for o in lab.nodes if (o.get("ospf") or {}).get("default_originate")}
        return {e for o in lab.owner_of(n["default_gateway"]) or gateways(n["default_gateway"]) for e in exits(o, (*seen, name))} \
            if n.get("default_gateway") else set()

    def gateways(addr):
        return {i.node for i in l3 if (i.ipv4 is not None and str(i.ipv4.ip) == str(addr)) or (i.fhrp and str(i.fhrp.get("vip")) == str(addr))}

    def translated(where, edge, src):
        n = lab.node[edge]
        if edge == gw["name"] or not (n.get("nat") or {}).get("pat"):
            return
        if not acl_permits(lab.acls[n["nat"]["pat"]["acl"]], src):
            probs.append(f"{where}: {src} is not in the PAT ACL of {edge}, so it leaves with a private source")

    # 2. every site edge: replies pass its outside ACL, the gateway translates its public address and has a route back
    edges = [n for n in lab.nodes if (n.get("nat") or {}).get("pat") and n is not gw]
    for n in edges:
        out = next(i for i in lab.l3_interfaces(n) if i.slot == n["nat"]["pat"]["outside_slot"])
        s = lab.subnet_of(out.ipv4.ip) if out.ipv4 is not None else next(
            (x for x in lab.subnets for i in lab.l3_interfaces(lab.node[lab.peer(n["name"], out.slot)[0]])
             if i.slot == lab.peer(n["name"], out.slot)[1] and i.ipv4 is not None and i.ipv4.ip in (x.net4 or ())), None)
        addr = out.ipv4.ip if out.ipv4 is not None else s.net4[2]
        if gw_acl is None or not acl_permits(gw_acl, addr):
            probs.append(f"{n['name']}: its public address {addr} is not in the PAT ACL of {gw['name']}")
        nets = [(i.ipv4.network, "connected") for i in lab.l3_interfaces(gw) if i.ipv4 is not None]
        nets += [(ipaddress.ip_network(r["prefix"]), r["next_hop"]) for r in gw.get("static_routes", []) if ":" not in r["prefix"]]
        best = max((x for x in nets if addr in x[0]), key=lambda x: x[0].prefixlen, default=(None, "Null0"))
        if best[1] == "Null0":
            probs.append(f"{gw['name']}: no route back to {n['name']} {addr}")
        if out.acl_in:
            probs += [f"{n['name']} {out.name}: ACL {out.acl_in} drops the {p} replies of the Internet" for p, sp, dp, fl in back
                      if not acl_permits(lab.acls[out.acl_in], far, addr, p, sp, dp, fl)]
        if exits(lab.peer(n["name"], out.slot)[0]) != {gw["name"]}:
            probs.append(f"{n['name']}: the default route of its provider does not end at {gw['name']}")
    # 3. hosts, WLC1 and APs: gateway, inbound ACL of the gateway, resolver, PAT
    done, nhost = set(), 0
    pools = {str(net): p for _, p, net, _ in dhcp_pools(lab)}
    hosts = [(n, name, src, s) for n, name, src, s, _ in client_subnets(lab) if src.get("ipv4")]
    for i in l3:
        if lab.node[i.node]["platform"] == "wireless-ap" and (i.ipv4 is not None or i.ipv4_mode == "dhcp"):
            s = lab.subnet_of(i.ipv4.ip) if i.ipv4 is not None else lab.site_vlan_subnet(lab.node[i.node]["site"], 99)
            hosts.append((lab.node[i.node], i.name, {"ipv4": "dhcp" if i.ipv4 is None else str(i.ipv4)}, s))
    for n, name, src, s in hosts:
        where = f"{n['name']} {name}"
        if s is None or not s.gw4:
            probs.append(f"{where}: no subnet with a gateway")
            continue
        nhost += 1
        done.add(n["name"])
        static = str(src["ipv4"]) != "dhcp"
        ip = ipaddress.ip_interface(src["ipv4"]).ip if static else s.net4[100 if s.net4.num_addresses > 100 else 2]
        if lab.is_cisco(n):
            dns = lab.profiles["mgmt"][(n.get("profiles") or {}).get("mgmt", "company")]["name_servers"]
        elif static:
            dns = hosts_module.context(lab, n)["dns"]
        else:
            dns = (pools.get(str(s.net4)) or {}).get("dns", [])
        if not dns:
            probs.append(f"{where}: no resolver")
        routers = [i for i in l3 if i.ipv4 is not None and i.ipv4.ip in s.net4 and lab.is_ios(lab.node[i.node])
                   and (str(i.ipv4.ip) == str(s.gw4) or (i.fhrp and str(i.fhrp.get("vip")) == str(s.gw4)))]
        if not routers:
            probs.append(f"{where}: no router owns the gateway {s.gw4}")
        for r in routers:
            if r.acl_in:
                acl = lab.acls[r.acl_in]
                probs += [f"{where}: {r.node} {r.name} ACL {r.acl_in} drops new {p}{f' port {dp}' if dp else ''} to the Internet"
                          for p, sp, dp, fl in new if not acl_permits(acl, ip, far, p, sp, dp, fl)]
                probs += [f"{where}: {r.node} {r.name} ACL {r.acl_in} blocks its resolver {d}" for d in dns
                          if not acl_permits(acl, ip, ipaddress.ip_address(d), "udp", 40000, 53)]
            found = exits(r.node)
            if not found:
                probs.append(f"{where}: {r.node} has no way to the Internet")
            for e in sorted(found):
                translated(where, e, ip)
    # 4. routers and switches: default route, resolver, PAT for every address they may send from
    for n in lab.nodes:
        if not lab.is_cisco(n) or n["name"] in done:
            continue
        done.add(n["name"])
        mg = lab.profiles["mgmt"][n["profiles"]["mgmt"]]
        if not mg["name_servers"] and not n.get("dns_forwarder"):
            probs.append(f"{n['name']}: no resolver")
        found = exits(n["name"])
        if not found:
            probs.append(f"{n['name']}: no default route")
        for e in sorted(found - {n["name"]}):
            for i in lab.l3_interfaces(n):
                if i.ipv4 is not None and i.kind != "tunnel" and i.ipv4.ip in TEN:
                    translated(f"{n['name']} {i.name}", e, i.ipv4.ip)
    left = sorted(n["name"] for n in lab.nodes if n["name"] not in done)
    wrong = [x for x in left if lab.node[x]["role"] not in PLUMBING]
    if wrong:
        probs.append(f"no IPv4 address, so no Internet: {', '.join(wrong)}")
    return result(sorted(set(probs)), info=[
        f"{len(done)} nodes reach {gw['name']} {up.name if up else '-'} ({nhost} host interfaces, {len(edges)} site edges); names through "
        f"{pub['name']} and {gw['name']}; no address of their own: {', '.join(left)}"])


SPEC9 = [
    ("YAML: parses; schema version; node definitions; 60 nodes; counted <= limit; unique IDs/labels; links; interfaces once; labels",
     "G01 G02 G03 G04 G05 G06 G07 G08 G09 G40"),
    ("Resources: RAM within RAM_BUDGET; total vCPU recorded", "G10 G11 G12"),
    ("Addressing: no overlaps; gateways, SVIs, VIPs; DHCP pools and exclusions; DNS forward and reverse", "G13 G14 G15 G16 G17 G18"),
    ("L2/L3: VLANs on trunks; native VLAN; STP root = FHRP active; OSPF; ACL/NAT/AAA references; no outbound ACL IOL-IOL",
     "G19 G20 G21 G22 G23 G24 G25 G26 G27 G28 G59"),
    ("Configs: no template leftovers; `end`; Ansible syntax-check, ansible-lint, yamllint", "G29 G30 G41 G43 G44"),
    ("Coverage: 52 leaf IDs with a hands-on task; >= 2 tickets per listed objective", "G31 G32 G33"),
    ("Determinism: two builds byte-identical; no diff after a fresh build", "G34 G35"),
    ("Hygiene: no real secrets; no public addresses outside documentation ranges; no third-party files", "G36 G37 G38"),
    ("Docs: every device, interface, address and command shown exists in the generated configs", "G39 G42 G45 G46 G47 G48 G49 G50 G51 G52 G53 G54 G55 G56 G57 G58"),
    ("Report with PASS/FAIL per check and tool versions", "this file"),
]



def versions():
    def pkg(name):
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            return "not installed"
    return [
        ("Python", platform.python_version()),
        ("PyYAML", pkg("PyYAML")),
        ("Jinja2", pkg("Jinja2")),
        ("yamllint", pkg("yamllint")),
        ("ansible-core", pkg("ansible-core")),
        ("ansible-lint", pkg("ansible-lint")),
        ("ansible (bundles cisco.ios)", pkg("ansible")),
        ("scapy (G48 synthetic frames)", pkg("scapy")),
        ("ansible-pylibssh (G50 SSH client of the playbooks)", pkg("ansible-pylibssh")),
        ("paramiko (G50 simulated SSH servers)", pkg("paramiko")),
        ("renderer of docs/dist/ (G53)", ", ".join(docs.recorded_tools(ROOT)) or "-"),
    ] + servicecheck.tool_versions()


# Gates that mostly wait for their own processes: they run beside the others (S4-4, D-249).
BACKGROUND = {"G50"}


def run_gate(gid):
    """(status, details) of one gate; a crashing gate is a failing gate."""
    fn = next(g[3] for g in GATES if g[0] == gid)
    try:
        return fn(model.load() if gid in BACKGROUND else run.lab)
    except Exception as exc:
        return "FAIL", [f"gate crashed: {type(exc).__name__}: {exc}"]


def run(stage):
    import concurrent.futures
    run.lab = lab = model.load()
    order = sorted(GATES, key=lambda g: g[0])
    out = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=len(BACKGROUND)) as pool:
        later = {g[0]: pool.submit(run_gate, g[0]) for g in order if g[0] in BACKGROUND and len(order) > 1}
        for gid, area, title, _ in order:
            status, details = later[gid].result() if gid in later else run_gate(gid)
            out.append((gid, area, title, status, details))
    return lab, out


def write_report(path, stage, lab, results):
    counts = {s: sum(1 for r in results if r[3] == s) for s in ("PASS", "FAIL", "PENDING", "N/A")}
    t = lab.totals()
    lines = [
        f"# Validation report, Stage {stage}",
        "",
        f"Generated by `generator/validate.py --stage {stage}` on {datetime.date.today().isoformat()} "
        f"from inventory/lab.yml v{lab.meta['inventory_version']}.",
        "",
        f"**Result: {counts['PASS']} PASS / {counts['FAIL']} FAIL / {counts['PENDING']} PENDING (a missing input, see the gate) / "
        f"{counts['N/A']} N/A.**",
        "",
        f"Totals: {t['nodes']} nodes, {t['counted']} counted (limit {lab.limits['counted_limit']}), "
        f"{t['ram_mib']} MiB RAM (budget {lab.limits['ram_budget_mib']} MiB), {t['vcpus']} vCPU "
        f"(host {lab.limits['host_vcpu']}, boot in 6 waves), {len(lab.links)} links.",
        "",
        "| ID | Area | Check | Result | Evidence |",
        "| --- | --- | --- | --- | --- |",
    ]
    for gid, area, title, status, details in results:
        ev = "; ".join(details[:3]).replace("|", "\\|")
        if len(details) > 3:
            ev += f"; ... ({len(details)} lines, see below)"
        lines.append(f"| {gid} | {area} | {title} | {status} | {ev} |")
    lines += ["", "## Spec §9 traceability", "", "| Spec §9 check | Gates |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in SPEC9]
    lines += ["", "## Details", ""]
    for gid, area, title, status, details in results:
        if len(details) > 3 or status in ("FAIL", "PENDING"):
            lines.append(f"### {gid} {title}: {status}")
            lines.append("")
            lines += [f"- {d}" for d in details]
            lines.append("")
    lines += ["## Tool versions", "", "| Tool | Version |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in versions()]
    lines += ["", "## Commands", "", "```text", "make deps", "make docs-tools      # Node packages of the Word renderer, pikepdf", "make service-tools   # Ubuntu packages for gates G41 (named, syslog-ng, dnsmasq, nginx, freeradius, sshd, cloud-init, netplan), G48 (tshark, tcpdump) and G50 (sshpass)", "make build", "make docs            # Word and PDF guides (needs LibreOffice and poppler)", "make lint", "make determinism",
              "make selftest   # injects known faults into a scratch copy; each must make its gate FAIL",
              f"make validate   # python generator/validate.py --stage {stage} --report {path}", "```", ""]
    Path(path).write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Spec §9 quality gates")
    ap.add_argument("--stage", default="1")
    ap.add_argument("--report", help="write the markdown report to this path")
    ap.add_argument("--only", help="comma-separated gate IDs to run (for example G34,G35)")
    args = ap.parse_args(argv)
    if args.only:
        keep = set(args.only.split(","))
        GATES[:] = [g for g in GATES if g[0] in keep]
    lab, results = run(args.stage)
    width = max(len(r[2]) for r in results)
    for gid, area, title, status, details in results:
        print(f"{gid} {status:8} {title:{width}}")
        if status == "FAIL":
            for d in details[:15]:
                print(f"      - {d}")
    counts = {s: sum(1 for r in results if r[3] == s) for s in ("PASS", "FAIL", "PENDING", "N/A")}
    print(f"\n{counts['PASS']} PASS / {counts['FAIL']} FAIL / {counts['PENDING']} PENDING / {counts['N/A']} N/A")
    if args.report:
        write_report(args.report, args.stage, lab, results)
        print(f"report written to {args.report}")
    return 1 if counts["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())

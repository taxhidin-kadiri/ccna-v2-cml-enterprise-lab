"""Lab states for the practice modules (S3-0, spec §7).

golden is the fully configured lab (configs/golden/). A module start state is golden
minus the module's features: `inventory/lab.yml` `modules[].strip` names, per device,
features from FEATURES below. This module removes them from the golden render context
of devices.py and renders the same golden role templates, so a start state can never
drift from golden in anything but the stripped features.

Outputs (written by build.py):
- labs/golden/<NODE>.cfg: golden made safe for `configure replace` (no line that
  regenerates keys, `lab_states.replace_unsafe`); the restore target of every module.
- labs/<module dir>/start-state/<NODE>.cfg: the start state, same replace-safe rule.
- labs/<module dir>/start-state/<NODE>.paste.txt: console-paste fallback, the commands
  that turn the running golden configuration into the start state (configlet()).
- ansible/playbooks/vars/lab_states.yml: the registry module_start.yml and
  module_verify.yml read (devices, files, sizes, logins, check areas).
- labs/LAB-STATES.md (template generator/templates/labs/LAB-STATES.md.j2).
- the bundle SFTP1 serves to the devices (bundle_bytes(), staged in its user-data).

The configure replace behaviour on IOL/IOL-L2/9800 is Expected until the Stage 3 CML
test (design/feature-support.md F23, F105-F108).
"""
from __future__ import annotations

import copy
import csv
import hashlib
import io
import ipaddress
import lzma
import re
import tarfile

import devices
import golden

# ----------------------------------------------------------------------------- feature catalogue
# areas: golden check areas (golden.AREAS keys) module_verify runs for the feature;
# probes: probe areas run on ANSIBLE1; risk: the change can cut the SSH path from ANSIBLE1 to the
# device (module_start then reports "restore at the console"); login: the VTY login after the change.
FEATURES = {
    "ospf":           {"areas": ["ospf", "dr"], "probes": ["reach"], "risk": True,
                       "what": "OSPFv2/OSPFv3 processes and interface commands"},
    "static_routes":  {"areas": [], "probes": ["reach"], "risk": True,
                       "what": "IPv4/IPv6 static routes (kinds: default, network, host, floating)"},
    "fhrp":           {"areas": ["fhrp"], "probes": ["reach"], "risk": False, "what": "HSRP and VRRP groups"},
    "dhcp_server":    {"areas": ["dhcp"], "probes": [], "risk": False, "what": "IOS DHCP pools and exclusions"},
    "dhcp_relay":     {"areas": ["dhcp"], "probes": [], "risk": False,
                       "what": "ip helper-address and relay trust on the SVIs"},
    "dhcp_client":    {"areas": ["if"], "probes": [], "risk": True, "what": "ip address dhcp on the ISP link"},
    "nat":            {"areas": ["nat"], "probes": ["reach"], "risk": False,
                       "what": "PAT, static NAT and ip nat inside/outside"},
    "aaa":            {"areas": ["aaa"], "probes": [], "risk": False, "login": "local",
                       "what": "AAA new-model, TACACS+/RADIUS servers and method lists (local login only)"},
    "scp":            {"areas": [], "probes": [], "risk": False, "what": "ip scp server enable"},
    "ipsec":          {"areas": [], "probes": ["reach"], "risk": True,
                       "what": "IKEv2/IPsec profiles and the tunnel interface"},
    "trunks":         {"areas": ["trunk"], "probes": [], "risk": True,
                       "what": "802.1Q trunk settings on inter-switch and router links"},
    "svis":           {"areas": ["if", "fhrp"], "probes": [], "risk": True, "what": "SVIs (interface VlanN)"},
    "port_channels":  {"areas": ["lacp"], "probes": [], "risk": True,
                       "what": "port-channel interfaces and channel-group on their members"},
    "edge_ports":     {"areas": [], "probes": [], "risk": False,
                       "what": "edge-port profiles (VLAN, voice VLAN, PortFast, security) on endpoint ports"},
    "stp":            {"areas": ["stp"], "probes": [], "risk": False,
                       "what": "Rapid PVST+ priorities, PortFast and root/loop/BPDU guard"},
    "l2_security":    {"areas": ["dhcp"], "probes": [], "risk": False,
                       "what": "DHCP snooping, DAI, storm control, RA guard and port security"},
    "acls":           {"areas": [], "probes": [], "risk": False,
                       "what": "interface ACLs, the VTY access-class and the ACLs only they use"},
    "snmp":           {"areas": [], "probes": [], "risk": False, "what": "SNMPv2c/v3 configuration"},
    "syslog":         {"areas": ["syslog"], "probes": [], "risk": False,
                       "what": "logging host, trap level, facility and source"},
    "ipv6":           {"areas": ["if"], "probes": ["reach"], "risk": False, "needs_interfaces": True,
                       "what": "IPv6 addresses, OSPFv3 and IPv6 FHRP groups on the named interfaces"},
    "wlans":          {"areas": ["wlan"], "probes": [], "risk": False, "best_effort": True,
                       "what": "WLANs, policy profiles and their policy-tag entries (wireless beta)"},
    "descriptions":   {"areas": [], "probes": [], "risk": False,
                       "what": "interface descriptions replaced by the given (drifted) text"},
    "ipv4_addresses": {"areas": ["if"], "probes": ["reach"], "risk": False, "needs_set": True,
                       "what": "IPv4 address or mask of the named interfaces replaced by the given (faulty) value"},
}
PROBE_AREAS = {"reach": golden.AREAS["reach"], "dns": golden.AREAS["dns"], "svc": golden.AREAS["svc"]}
STARTS = ("golden", "strip", "import-base")
STATE_DIRS = ("labs/golden", "labs/capstone/given")   # plus labs/<module dir>/start-state of every module
MODULES_CSV = "design/modules.csv"
DOC = "labs/LAB-STATES.md"
VARS = "ansible/playbooks/vars/lab_states.yml"


class StateError(ValueError):
    """An invalid module registry entry (reported by gate G44 and by the build)."""


# ----------------------------------------------------------------------------- registry
def module_rows(root):
    """{module id: row} from design/modules.csv (title, leaf IDs, work package)."""
    path = root / MODULES_CSV
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as fh:
        return {r["module_id"]: r for r in csv.DictReader(fh)}


def managed(lab):
    """Cisco devices module_start can change: Ansible hosts with the company management profile."""
    prof = lab.data["lab_states"]["managed_mgmt_profile"]
    return [n["name"] for n in lab.nodes if lab.is_cisco(n) and n["platform"] != "wireless-ap"
            and n["profiles"].get("mgmt", "company") == prof]


def norm_feature(item):
    """'ospf' or {feature: ospf, interfaces: [...], ...} -> (name, params)."""
    if isinstance(item, str):
        return item, {}
    item = dict(item)
    return item.pop("feature"), item


def registry(lab, root):
    """Validated module list: [{id, dir, title, leaf_ids, wp, status, start, devices, strip, verify, checks}]."""
    rows = module_rows(root)
    ok_devices = set(managed(lab))
    out = []
    for m in lab.data.get("modules", []):
        mid = m["id"]
        if mid not in rows:
            raise StateError(f"{mid}: not a row of {MODULES_CSV}")
        if m.get("start") not in STARTS:
            raise StateError(f"{mid}: start {m.get('start')!r} not one of {STARTS}")
        strip = {}
        for node, feats in (m.get("strip") or {}).items():
            if node not in ok_devices:
                raise StateError(f"{mid}: {node} is not a device module_start can change "
                                 f"(company Cisco devices only: {', '.join(sorted(ok_devices))})")
            strip[node] = [norm_feature(f) for f in feats]
            for name, params in strip[node]:
                if name not in FEATURES:
                    raise StateError(f"{mid} {node}: unknown feature {name!r} (known: {', '.join(FEATURES)})")
                if FEATURES[name].get("needs_interfaces") and not params.get("interfaces"):
                    raise StateError(f"{mid} {node}: feature {name} needs interfaces")
                if FEATURES[name].get("needs_set") and not params.get("set"):
                    raise StateError(f"{mid} {node}: feature {name} needs set: {{interface: value}}")
        if m["start"] == "strip" and not strip:
            raise StateError(f"{mid}: start strip without a strip section")
        if m["start"] != "strip" and strip:
            raise StateError(f"{mid}: strip section with start {m['start']}")
        devs = list(m.get("devices", []))
        for d in devs:
            if d not in ok_devices:
                raise StateError(f"{mid}: device {d} is not a device module_start can change")
        devs = sorted(set(devs) | set(strip), key=lambda d: [n["name"] for n in lab.nodes].index(d))
        verify = dict(m.get("verify") or {})
        if "areas" not in verify:
            verify["areas"] = list(dict.fromkeys(a for fs in strip.values() for f, _ in fs for a in FEATURES[f]["areas"]))
        if "probes" not in verify:
            verify["probes"] = list(dict.fromkeys(p for fs in strip.values() for f, _ in fs for p in FEATURES[f]["probes"]))
        for a in verify["areas"]:
            if a not in golden.AREAS or a in PROBE_AREAS:
                raise StateError(f"{mid}: verify area {a!r} is not a device check area of generator/golden.py")
        for p in verify["probes"]:
            if p not in PROBE_AREAS:
                raise StateError(f"{mid}: probe area {p!r} not one of {', '.join(PROBE_AREAS)}")
        row = rows[mid]
        if m.get("capstone") and m["start"] != "import-base":
            raise StateError(f"{mid}: a capstone section needs start import-base")
        out.append({"id": mid, "dir": m["dir"], "title": row["title"], "leaf_ids": row["leaf_ids"].split(),
                    "wp": row["stage_wp"], "status": m.get("status", "draft"), "start": m["start"],
                    "devices": devs, "strip": strip, "verify": verify, "checks": dict(m.get("checks") or {}),
                    "reuse_checks": m.get("reuse_checks"), "capstone": m.get("capstone")})
    for m in out:
        if m["reuse_checks"] is not None:
            reuse(m, out)
    return out


def reuse(m, mods):
    """S3-6 (D-214): add the module checks of every other ready module on this module's devices, renamed
    <id>-<check id> (the capstone scores the same facts the practice modules check)."""
    skip = set(m["reuse_checks"].get("exclude", []))
    known = {k["id"] for other in mods for ks in other["checks"].values() for k in ks}
    bad = sorted(skip - known)
    if bad:
        raise StateError(f"{m['id']}: reuse_checks excludes unknown checks {bad}")
    checks = {d: list(ks) for d, ks in m["checks"].items()}
    for other in mods:
        if other is m or other["status"] != "ready":
            continue
        for dev, ks in other["checks"].items():
            if dev not in m["devices"]:
                continue
            for k in ks:
                if k["id"] not in skip:
                    checks.setdefault(dev, []).append(dict(k, id=f"{m['id']}-{k['id']}"))
    m["checks"] = {d: checks[d] for d in m["devices"] if d in checks}


# ----------------------------------------------------------------------------- feature removal
def _sel(ctx, params, kinds=None):
    names = params.get("interfaces")
    out = [i for i in ctx["interfaces"] if (names is None or i["name"] in names) and (kinds is None or i["kind"] in kinds)]
    if names:
        missing = sorted(set(names) - {i["name"] for i in ctx["interfaces"]})
        if missing:
            raise StateError(f"{ctx['name']}: interfaces {missing} do not exist")
    return out


def _l2(ctx, params, kinds=("phys", "po")):
    return [i for i in _sel(ctx, params, kinds) if i.get("l2")]


def f_ospf(ctx, p, lab):
    for i in _sel(ctx, p):
        i["ospf"], i["ospf6"] = None, False
    if not p.get("interfaces"):
        ctx["ospf"] = None


def f_static_routes(ctx, p, lab):
    kinds = p.get("kinds")
    for key in ("static4", "static6"):
        ctx[key] = [r for r in ctx[key] if kinds and r["kind"] not in kinds]


def f_fhrp(ctx, p, lab):
    for i in _sel(ctx, p):
        i["hsrp"], i["vrrp"] = [], []


def f_dhcp_server(ctx, p, lab):
    ctx["dhcp"] = None


def f_dhcp_relay(ctx, p, lab):
    for i in _sel(ctx, p):
        i["helper"], i["relay_trusted"] = [], False


def f_dhcp_client(ctx, p, lab):
    for i in _sel(ctx, p):
        i["ipv4_dhcp"] = False


def f_nat(ctx, p, lab):
    ctx["nat"] = None
    for i in ctx["interfaces"]:
        i["nat"] = None


def f_aaa(ctx, p, lab):
    ctx["aaa"] = dict(ctx["aaa"], method="none")


def f_scp(ctx, p, lab):
    ctx["scp_server"] = False


def f_ipsec(ctx, p, lab):
    """S3-4 (D-198): the static routes out of the removed tunnel go too: a route whose exit interface does not exist
    cannot be added by configure replace, and IOS drops such routes with the interface (Expected, F124)."""
    ctx["ipsec"] = None
    gone = {i["name"] for i in ctx["interfaces"] if i["kind"] == "tunnel"}
    ctx["interfaces"] = [i for i in ctx["interfaces"] if i["kind"] != "tunnel"]
    for key in ("static4", "static6"):
        ctx[key] = [r for r in ctx[key] if r["nh"] not in gone]


def f_trunks(ctx, p, lab):
    edge = set(lab.data["lab_states"]["edge_profiles"])
    for i in _l2(ctx, p, kinds=("phys",)):
        if i["l2"]["mode"] == "trunk" and i["l2"].get("profile") not in edge and not i["channel_group"]:
            i["l2"] = None


def f_svis(ctx, p, lab):
    sel = {i["name"] for i in _sel(ctx, p, kinds=("svi",))}
    if not p.get("interfaces") and ctx["mgmt_source"] == "Vlan99":
        sel.discard("Vlan99")            # the management SVI of an access switch stays (base state, D-124)
    ctx["interfaces"] = [i for i in ctx["interfaces"] if i["name"] not in sel]


def f_port_channels(ctx, p, lab):
    pos = {i["name"] for i in _sel(ctx, p, kinds=("po",))}
    ids = {int(n.replace("Port-channel", "")) for n in pos}
    ctx["interfaces"] = [i for i in ctx["interfaces"] if i["name"] not in pos]
    for i in ctx["interfaces"]:
        if i.get("channel_group") and i["channel_group"]["id"] in ids:
            i["channel_group"] = None


def f_edge_ports(ctx, p, lab):
    profiles = set(p.get("profiles") or lab.data["lab_states"]["edge_profiles"])
    for i in _l2(ctx, p, kinds=("phys",)):
        if i["l2"].get("profile") in profiles and not i["channel_group"]:
            i["l2"] = None


def f_stp(ctx, p, lab):
    ctx["sw"]["stp_groups"] = []
    for i in _l2(ctx, p):
        for k in ("portfast", "portfast_trunk", "bpduguard", "rootguard", "loopguard"):
            i["l2"][k] = False


def f_l2_security(ctx, p, lab):
    ctx["sw"]["l2sec"] = None
    ctx["sw"]["raguard"] = []
    for i in _l2(ctx, p):
        i["l2"].update({"port_security": None, "storm": None, "snoop_trust": False, "snoop_rate": None,
                        "dai_trust": False, "raguard": None})


def f_acls(ctx, p, lab):
    for i in _sel(ctx, p):
        i["acl_in"] = None
    if not p.get("interfaces"):
        ctx["vty_acl"] = None


def f_snmp(ctx, p, lab):
    ctx["snmp"] = None


def f_syslog(ctx, p, lab):
    ctx["syslog"] = dict(ctx["syslog"], host=None)


def f_ipv6(ctx, p, lab):
    for i in _sel(ctx, p):
        i["ipv6"], i["ipv6_eui64"], i["ipv6_ll"], i["ospf6"] = [], None, None, False
        i["hsrp"] = [g for g in i["hsrp"] if g["af"] != "ipv6"]
        i["vrrp"] = [g for g in i["vrrp"] if g["af"] != "ipv6"]


def f_wlans(ctx, p, lab):
    if ctx.get("wlc"):
        ctx["wlc"]["wlans"] = []


def f_descriptions(ctx, p, lab):
    sets = p.get("set") or {}
    _sel(ctx, {"interfaces": list(sets)})
    for i in ctx["interfaces"]:
        if i["name"] in sets:
            i["desc"] = sets[i["name"]]


def f_ipv4_addresses(ctx, p, lab):
    """set: {interface: 'A.B.C.D/len'}; only interfaces that carry a static IPv4 address in golden (S3-1, M03)."""
    sets = p["set"]
    _sel(ctx, {"interfaces": list(sets)})
    for i in ctx["interfaces"]:
        if i["name"] in sets:
            if not i.get("ipv4"):
                raise StateError(f"{ctx['name']}: {i['name']} has no static IPv4 address to change")
            try:
                ipi = ipaddress.ip_interface(str(sets[i["name"]]))
            except ValueError as exc:
                raise StateError(f"{ctx['name']}: {i['name']}: {exc}") from exc
            if ipi.version != 4:
                raise StateError(f"{ctx['name']}: {i['name']}: {sets[i['name']]} is not IPv4")
            i["ipv4"] = f"{ipi.ip} {ipi.netmask}"


APPLY = {name: globals()[f"f_{name}"] for name in FEATURES}


def finalize(ctx):
    """Recompute what golden derives from the interfaces: OSPF passive lists, FHRP flags, ACLs in use."""
    ifs = ctx["interfaces"]
    if ctx.get("ospf"):
        ctx["ospf"]["passive"] = [i["name"] for i in ifs if i.get("ospf") and i["ospf"].get("passive")]
        ctx["ospf"]["passive6"] = [i["name"] for i in ifs if i.get("ospf6") and i["ospf"].get("passive")]
        ctx["ospf"]["v6"] = any(i.get("ospf6") for i in ifs)
    ctx["hsrp"] = any(i.get("hsrp") for i in ifs)
    ctx["vrrp"] = any(i.get("vrrp") for i in ifs)
    used = set()
    if ctx.get("vty_acl"):
        used.add(ctx["vty_acl"]["name"])
    if ctx.get("snmp"):
        used.add(ctx["snmp"]["acl"]["name"])
    used |= {i["acl_in"] for i in ifs if i.get("acl_in")}
    if ctx.get("nat") and ctx["nat"].get("pat"):
        used.add(ctx["nat"]["pat"]["acl"])
    ctx["acls"] = [a for a in ctx["acls"] if a["name"] in used]
    return ctx


def strip_context(lab, node, feats, label):
    """Golden context of node minus feats [(name, params)]."""
    ctx = copy.deepcopy(devices.context(lab, node, "golden"))
    ctx["state"] = f"{label} start"
    for name, params in feats:
        APPLY[name](ctx, params, lab)
    return finalize(ctx)


# ----------------------------------------------------------------------------- rendering
def replace_safe(lab, text, note):
    """Drop the golden lines configure replace must not re-run; leave a comment in their place."""
    pats = [re.compile(p) for p in lab.data["lab_states"]["replace_unsafe"]]
    out = []
    for line in text.splitlines():
        if any(p.search(line) for p in pats):
            out.append(f"! {note}: '{line.split(' ', 3)[0]} {line.split(' ', 3)[1]} ...' left out "
                       "(configure replace must not regenerate keys; they stay on the device)")
            continue
        out.append(line)
    return "\n".join(out) + "\n"


def render(lab, env, ctx):
    import build
    return build.tidy_ios(env.get_template(ctx["template"]).render(c=ctx))


def golden_text(lab, env, node):
    ctx = devices.context(lab, node, "golden")
    return replace_safe(lab, render(lab, env, ctx), "replace-safe golden")


def start_text(lab, env, node, feats, label):
    return replace_safe(lab, render(lab, env, strip_context(lab, node, feats, label)), f"{label} start state")


# ----------------------------------------------------------------------------- console-paste configlet
def tree(text):
    """IOS configuration text -> nested [(line, children)] (one space per level; '!' and 'end' dropped)."""
    root = []
    stack = [(-1, root)]
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("!") or raw == "end":
            continue
        depth = len(raw) - len(raw.lstrip(" "))
        line = raw.strip()
        while stack[-1][0] >= depth:
            stack.pop()
        node = (line, [])
        stack[-1][1].append(node)
        stack.append((depth, node[1]))
    return root


# "no" forms that drop the value (IOS rejects or misreads the full line); anything else is "no <line>".
NEG = [
    (re.compile(r"^(access-list \d+) .*"), r"\1"),
    (re.compile(r"^(snmp-server user \S+ \S+ v3)\b.*"), r"\1"),
    (re.compile(r"^(snmp-server community \S+)\b.*"), r"\1"),
    (re.compile(r"^(snmp-server group \S+ v3 \S+)\b.*"), r"\1"),
    (re.compile(r"^(spanning-tree vlan \S+ priority)\b.*"), r"\1"),
    (re.compile(r"^(errdisable recovery interval)\b.*"), r"\1"),
    (re.compile(r"^(crypto ipsec transform-set \S+)\b.*"), r"\1"),
    (re.compile(r"^(switchport (?:trunk allowed|trunk native|access|voice) vlan)\b.*"), r"\1"),
    (re.compile(r"^(switchport port-security (?:maximum|violation))\b.*"), r"\1"),
    (re.compile(r"^(storm-control broadcast level)\b.*"), r"\1"),
    (re.compile(r"^(ip dhcp snooping limit rate)\b.*"), r"\1"),
    (re.compile(r"^(channel-group)\b.*"), r"\1"),
    (re.compile(r"^(ip address) \d.*"), r"\1"),
    (re.compile(r"^((?:ip|ipv6) ospf priority)\b.*"), r"\1"),
    (re.compile(r"^(standby \d+ priority)\b.*"), r"\1"),
    (re.compile(r"^(login authentication)\b.*"), r"\1"),
]


def negate(line):
    if line.startswith("no "):          # a removed "no X" (e.g. no cdp enable) returns to the default X
        return line[3:]
    for rx, rep in NEG:
        if rx.match(line):
            return "no " + rx.sub(rep, line)
    return "no " + line


def _diff(gold, start, indent):
    """(changes, removals) at one level: changes = lines for kept-but-modified and added blocks
    (forward order), removals = negations of removed lines/blocks (reverse order)."""
    s_lines = {ln: ch for ln, ch in start}
    g_lines = {ln for ln, _ in gold}
    changes, removals = [], []
    pad = " " * indent
    for ln, ch in gold:
        if ln in s_lines:
            sub_c, sub_r = _diff(ch, s_lines[ln], indent + 1)
            if sub_c or sub_r:
                changes.append(pad + ln)
                changes += sub_r + sub_c
        else:
            removals.insert(0, pad + negate(ln))
    for ln, ch in start:
        if ln not in g_lines:
            changes.append(pad + ln)
            changes += _flat(ch, indent + 1)
    out_r, seen = [], set()
    for r in removals:
        if r not in seen:
            seen.add(r)
            out_r.append(r)
    return changes, out_r


def _flat(children, indent):
    out = []
    for ln, ch in children:
        out.append(" " * indent + ln)
        out += _flat(ch, indent + 1)
    return out


def configlet(golden_cfg, start_cfg):
    """Commands that turn the running golden configuration into the start state (console paste)."""
    changes, removals = _diff(tree(golden_cfg), tree(start_cfg), 0)
    return changes + removals


# Single-value commands: entering one replaces the line with the same key at that level, as IOS does.
# Used by simulate(replace=True) to replay a module solution typed the way a person types it (S3-1).
SINGLE_VALUE = [
    re.compile(r"^(ip address) (?!dhcp)\S+ \S+$"),
    re.compile(r"^(description) "),
    re.compile(r"^(hostname) "),
    re.compile(r"^(switchport access vlan) "),
    re.compile(r"^(switchport mode) "),
    re.compile(r"^(network) "),
    re.compile(r"^(default-router) "),
    re.compile(r"^(dns-server) "),
    re.compile(r"^(domain-name) "),
    re.compile(r"^(lease) "),
    re.compile(r"^(switchport trunk allowed vlan) (?!add |remove |except )"),   # S4-1: a retyped list replaces the old one
    # S4-2 (D-226): the single-value lines the faults and fixes of T21-T40 retype
    re.compile(r"^(channel-group \d+ mode) "),
    re.compile(r"^(device-role) "),
    re.compile(r"^(ipv6 nd raguard attach-policy) "),
    re.compile(r"^(router-id) "),
    re.compile(r"^(key) "),
    re.compile(r"^(address ipv4) "),
    re.compile(r"^(snmp-server user \S+) "),
    re.compile(r"^(option 43) "),
    re.compile(r"^(ip ospf priority) "),
    re.compile(r"^(ip ospf network) "),
    re.compile(r"^(storm-control broadcast level) "),
    re.compile(r"^(switchport port-security maximum) (?=\d+$)"),
    re.compile(r"^(logging trap) "),
    re.compile(r"^(logging facility) "),
]


def _single_key(line):
    for rx in SINGLE_VALUE:
        m = rx.match(line)
        if m:
            return m.group(1) + " "
    return None


def _aaa_new_model(root):
    """`aaa new-model` removes `login local` from the lines: login then follows the AAA method lists
    (Cisco TAC document 200173, "Verify AAA behaviour when login local")."""
    for ln, ch in root:
        if ln.startswith("line "):
            ch[:] = [n for n in ch if n[0] != "login local"]


IMPLIED = {"aaa new-model": _aaa_new_model}

# S4-1: `switchport trunk allowed vlan add|remove <list>` edits the allowed list IOS keeps on one line.
ALLOWED_EDIT = re.compile(r"^switchport trunk allowed vlan (add|remove) (\S+)$")
ALLOWED_LINE = "switchport trunk allowed vlan "


def vlan_set(text):
    out = set()
    for part in text.split(","):
        lo, _, hi = part.partition("-")
        out.update(range(int(lo), int(hi or lo) + 1))
    return out


def vlan_text(vlans):
    """IOS list form: ascending, runs of three or more VLANs as a range (10-12), shorter runs as single IDs."""
    vs, out, k = sorted(vlans), [], 0
    while k < len(vs):
        j = k
        while j + 1 < len(vs) and vs[j + 1] == vs[j] + 1:
            j += 1
        out += [f"{vs[k]}-{vs[j]}"] if j - k >= 2 else [str(v) for v in vs[k:j + 1]]
        k = j + 1
    return ",".join(out)


def _allowed_edit(level, line):
    """Apply an add/remove to the allowed-list line of this level; False when the level has no list line
    (all VLANs allowed: the edit is then kept as typed)."""
    m = ALLOWED_EDIT.match(line)
    for k, (ln, ch) in enumerate(level):
        if ln.startswith(ALLOWED_LINE) and not ALLOWED_EDIT.match(ln):
            vl = vlan_set(ln[len(ALLOWED_LINE):])
            vl = vl | vlan_set(m.group(2)) if m.group(1) == "add" else vl - vlan_set(m.group(2))
            level[k] = (ALLOWED_LINE + vlan_text(vl), ch)
            return True
    return False


# S4-2 (D-227): access-list configuration mode with sequence numbers. IOS numbers the entries of a list 10, 20, ...
# (remarks have no number; a numbered list shows its entries as `access-list <n> ...` lines in the configuration);
# in `ip access-list standard|extended <name or number>` mode `<seq> <entry>` inserts, `no <seq>` and `no <entry>`
# delete one entry and `<entry>` appends it (Cisco IOS XE Security Configuration Guide, "IP Access List Entry
# Sequence Numbering").
ACL_MODE = re.compile(r"^ip access-list (standard|extended) (\S+)$")
ACL_SEQ = re.compile(r"^(\d+) (.+)$")


def _acl_edit(root, kind, name, body, seqs):
    """Apply the lines typed in `ip access-list <kind> <name>` mode; seqs keeps the sequence numbers of each list
    for one simulate() call (a fresh call numbers the entries of the text 10, 20, ... again)."""
    if name.isdigit():
        container, prefix = root, f"access-list {name} "
    else:
        head = f"ip access-list {kind} {name}"
        blk = next((n for n in root if n[0] == head), None)
        if blk is None:
            blk = (head, [])
            root.append(blk)
        container, prefix = blk[1], ""

    def entries():
        return [n for n in container if n[0].startswith(prefix) and not n[0][len(prefix):].startswith("remark ")]

    if name not in seqs:
        seqs[name] = {n[0][len(prefix):]: 10 * (k + 1) for k, n in enumerate(entries())}
    smap = seqs[name]
    for line in body:
        if line.startswith("no "):
            arg = line[3:]
            text = next((t for t, s in smap.items() if s == int(arg)), None) if arg.isdigit() else arg
            if text is not None:
                container[:] = [n for n in container if n[0] != prefix + text]
                smap.pop(text, None)
            continue
        m = ACL_SEQ.match(line)
        seq, text = (int(m.group(1)), m.group(2)) if m else (None, line)
        if any(n[0] == prefix + text for n in container):
            continue                                   # the entry exists: IOS changes nothing
        remark = text.startswith("remark ")
        if seq is None and not remark:
            seq = max(smap.values(), default=0) + 10
        pos = None
        if seq is not None:
            later = [n for n in entries() if smap.get(n[0][len(prefix):], 0) > seq]
            if later:
                pos = next(k for k, n in enumerate(container) if n is later[0])
                back = pos
                while back > 0 and container[back - 1][0].startswith(prefix + "remark "):
                    back -= 1                          # the remarks of the next entry stay with it ...
                if any(n[0].startswith(prefix) for n in container[:back]):
                    pos = back                         # ... unless they head the whole list
        if pos is None:
            own = [k for k, n in enumerate(container) if n[0].startswith(prefix)]
            pos = own[-1] + 1 if own else len(container)
        container.insert(pos, (prefix + text, []))
        if not remark:
            smap[text] = seq


def simulate(golden_cfg, lines, replace=False):
    """Apply configlet lines to the golden tree with the semantics configlet() assumes:
    `no X` removes the line X or every line that starts with 'X ' at that level (with its children);
    any other line is added (or entered, when it exists). Returns the resulting tree.
    replace=True also applies SINGLE_VALUE: a single-value command replaces the line with its key
    (a solution typed by hand never negates the old address before entering the new one).
    `ip access-list ...` blocks follow the access-list mode semantics of _acl_edit (S4-2).
    Lines that start with '!' are comments and are skipped."""
    root = tree(golden_cfg)
    lines = [ln for ln in lines if not ln.lstrip().startswith("!") and ln.strip()]
    ctx_stack = [(-1, root)]
    acl_seqs = {}
    k = 0
    while k < len(lines):
        raw = lines[k]
        k += 1
        depth = len(raw) - len(raw.lstrip(" "))
        line = raw.strip()
        am = ACL_MODE.match(line) if depth == 0 else None
        if am:
            body = []
            while k < len(lines) and lines[k].startswith(" "):
                body.append(lines[k].strip())
                k += 1
            _acl_edit(root, am.group(1), am.group(2), body, acl_seqs)
            ctx_stack = [(-1, root)]
            continue
        if depth == 0 and line.startswith(("no access-list ", "no ip access-list ")):
            acl_seqs.pop(line.split()[-1] if line.startswith("no ip ") else line.split()[2], None)
        while ctx_stack[-1][0] >= depth:
            ctx_stack.pop()
        level = ctx_stack[-1][1]
        if line.startswith("no "):
            key = line[3:]
            level[:] = [(ln, ch) for ln, ch in level if not (ln == key or ln.startswith(key + " "))]
            ctx_stack.append((depth, []))
            continue
        if any(n[0] == "no " + line for n in level):   # X after "no X": back to the IOS default (not shown)
            level[:] = [n for n in level if n[0] != "no " + line]
            ctx_stack.append((depth, []))
            continue
        if depth == 0 and line in IMPLIED:           # side effects IOS applies to other lines (S3-4, D-199)
            IMPLIED[line](level)
        if ALLOWED_EDIT.match(line) and _allowed_edit(level, line):
            ctx_stack.append((depth, []))
            continue
        hit = next((n for n in level if n[0] == line), None)
        if hit is None and replace and _single_key(line):
            key = _single_key(line)
            level[:] = [n for n in level if not (n[0].startswith(key) and not n[0].endswith(" secondary"))]
        if hit is None:
            hit = (line, [])
            level.append(hit)
        ctx_stack.append((depth, hit[1]))
    return root


def untree(t, depth=0):
    """Tree -> configuration lines (one space per level), the inverse of tree() without comments (S4-1)."""
    out = []
    for ln, ch in t:
        out.append(" " * depth + ln)
        out += untree(ch, depth + 1)
    return out


ACL_NAMED = re.compile(r"^ip access-list (standard|extended) \S+$")
ACL_NUMBERED = re.compile(r"^access-list (\d+) (.+)$")


def _acl_key(lines):
    """Comparable form of one access list (S4-2, D-227): the entries keep their order, because the first match
    decides; remarks count as a set, because their place has no effect on the result."""
    return [("entries", [x for x in lines if not x.startswith("remark ")]),
            ("remarks", sorted(x for x in lines if x.startswith("remark ")))]


def canon(t):
    """Order-free form of a tree, except the entries of each access list (named block or `access-list <n>` lines),
    which keep their order; lines that start with "no " are IOS default markers and are left out."""
    out, numbered = [], {}
    for ln, ch in t:
        if ln.startswith("no "):
            continue
        m = ACL_NUMBERED.match(ln)
        if m:
            numbered.setdefault(m.group(1), []).append(m.group(2))
        elif ACL_NAMED.match(ln):
            out.append((ln, _acl_key([c for c, _ in ch if not c.startswith("no ")])))
        else:
            out.append((ln, canon(ch)))
    out += [(f"access-list {n}", _acl_key(v)) for n, v in numbered.items()]
    return sorted(out)


# ----------------------------------------------------------------------------- files
def lab_files(lab, env, root):
    """{repo path: text} of labs/golden/, labs/<dir>/start-state/ and the module files, plus the meta
    data build.py and validate.py need: (files, meta). Cached on the Lab object (one render per build)."""
    cache = getattr(lab, "_lab_states_cache", None)
    if cache is None:
        cache = _lab_files(lab, env, root)
        lab._lab_states_cache = cache
    return cache


def bundle(lab, env, root):
    """(xz bytes, member count) of the SFTP1 bundle, cached like lab_files()."""
    cache = getattr(lab, "_lab_states_bundle", None)
    if cache is None:
        cache = bundle_bytes(lab, lab_files(lab, env, root)[0])
        lab._lab_states_bundle = cache
    return cache


def _lab_files(lab, env, root):
    mods = registry(lab, root)
    files, meta = {}, {"golden": {}, "modules": {}}
    goldens = {}
    for name in managed(lab):
        node = lab.node[name]
        text = golden_text(lab, env, node)
        goldens[name] = text
        files[f"labs/golden/{name}.cfg"] = text
        meta["golden"][name] = {"path": f"golden/{name}.cfg", "bytes": len(text.encode("utf-8"))}
    for m in mods:
        entry = {}
        for name in m["devices"]:
            if name in m["strip"]:
                node = lab.node[name]
                text = start_text(lab, env, node, m["strip"][name], m["id"])
                if tree(text) == tree(goldens[name]):   # comments aside, identical to golden
                    raise StateError(f"{m['id']} {name}: stripping {[f for f, _ in m['strip'][name]]} changes nothing")
                base = f"labs/{m['dir']}/start-state/{name}"
                files[base + ".cfg"] = text
                paste = configlet(goldens[name], text)
                files[base + ".paste.txt"] = paste_text(lab, m, name, paste)
                feats = [f for f, _ in m["strip"][name]]
                entry[name] = {"path": f"{m['id']}/{name}.cfg", "bytes": len(text.encode("utf-8")),
                               "features": feats,
                               "login": "local" if any(FEATURES[f].get("login") == "local" for f in feats) else "aaa",
                               "risk": any(FEATURES[f]["risk"] for f in feats),
                               "best_effort": any(FEATURES[f].get("best_effort") for f in feats),
                               "paste_lines": len(paste)}
            else:
                entry[name] = dict(meta["golden"][name], features=[], login="aaa", risk=False, best_effort=False,
                                   paste_lines=0)
        meta["modules"][m["id"]] = {"module": m, "devices": entry}
        if m.get("capstone"):
            meta["modules"][m["id"]].update(capstone_meta(lab, m))
    return files, meta


def golden_exp(lab):
    """golden_expected.yml data (generator/golden.py), cached on the Lab object."""
    cache = getattr(lab, "_golden_exp_cache", None)
    if cache is None:
        cache = golden.expectations(lab)
        lab._golden_exp_cache = cache
    return cache


def capstone_meta(lab, m):
    """S3-6: the checks module_verify runs for the capstone (plan), the score items expanded to them, and the
    golden device checks per device (verify.md checkpoints)."""
    import capstone
    exp = golden_exp(lab)
    entry = {"devices": m["devices"], "areas": [golden.AREAS[a] for a in m["verify"]["areas"]],
             "probe_areas": [PROBE_AREAS[p] for p in m["verify"]["probes"]], "checks": m["checks"]}
    plan = capstone.plan_checks(entry, exp["golden_devices"], exp["golden_probes"])
    return {"plan": plan, "score": capstone.expand_score(m["capstone"]["score"], plan),
            "golden_checks": {d: [c for c in exp["golden_devices"][d]["checks"] if c["area"] in entry["areas"]]
                              for d in m["devices"]}}


def paste_text(lab, m, name, lines):
    head = [f"! {name}: console-paste fallback for {m['id']} {m['title']} (generated by generator/startstates.py "
            f"from inventory/lab.yml v{lab.meta['inventory_version']} - do not edit).",
            "! Use only when module_start.yml cannot reach the device and the device cannot copy its start-state file",
            "! from SFTP1. Paste in privileged EXEC mode on the console; it turns the GOLDEN running configuration",
            "! into the start state. Restore: configure replace <fs>lab-golden.cfg force, or reload without saving.",
            "configure terminal"]
    return "\n".join(head + lines + ["end"]) + "\n"


def bundle_bytes(lab, files):
    """Deterministic tar.xz of the files SFTP1 serves: <state>/<NODE>.cfg (golden and every module)."""
    members = []
    for rel, text in sorted(files.items()):
        if rel.startswith("labs/golden/") and rel.endswith(".cfg"):
            members.append((f"golden/{rel.rsplit('/', 1)[1]}", text))
    mods = {m["dir"]: m["id"] for m in lab.data.get("modules", [])}
    for rel, text in sorted(files.items()):
        parts = rel.split("/")
        if len(parts) == 4 and parts[2] == "start-state" and parts[3].endswith(".cfg") and parts[1] in mods:
            members.append((f"{mods[parts[1]]}/{parts[3]}", text))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        dirs = sorted({name.split("/")[0] for name, _ in members})
        for d in dirs:
            info = tarfile.TarInfo(d)
            info.type, info.mode, info.mtime = tarfile.DIRTYPE, 0o755, 0
            tar.addfile(info)
        for name, text in sorted(members):
            data = text.encode("utf-8")
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), 0o644, 0
            tar.addfile(info, io.BytesIO(data))
    return lzma.compress(buf.getvalue(), format=lzma.FORMAT_XZ, preset=9), len(members)


def bundle_members(blob):
    """{name: text} inside a bundle (validate.py)."""
    with tarfile.open(fileobj=io.BytesIO(lzma.decompress(blob)), mode="r") as tar:
        return {m.name: tar.extractfile(m).read().decode("utf-8") for m in tar.getmembers() if m.isfile()}


# ----------------------------------------------------------------------------- Ansible vars and doc
def sftp_access(lab):
    ls = lab.data["lab_states"]
    node = lab.node[ls["file_server"]]
    import services
    user = lab.data["credentials"]["linux_user"]
    return {"host": services.first_v4(node), "user": user["username"], "password": user["password"],
            "dir": ls["scp_dir"]}


def vars_data(lab, meta):
    import yaml  # noqa: F401  (kept for symmetry with golden.vars_text)
    ls = lab.data["lab_states"]
    admin = lab.data["credentials"]["local_admin"]
    mods = {}
    for mid, m in meta["modules"].items():
        reg = m["module"]
        mods[mid] = {
            "title": reg["title"], "dir": reg["dir"], "leaf_ids": reg["leaf_ids"], "start": reg["start"],
            "status": reg["status"],
            "devices": {d: {k: v for k, v in e.items() if k != "paste_lines"} for d, e in m["devices"].items()},
            "areas": [golden.AREAS[a] for a in reg["verify"]["areas"]],
            "probe_areas": [PROBE_AREAS[p] for p in reg["verify"]["probes"]],
            "config_diff": reg["start"] == "strip",
            "checks": {d: [{k: v for k, v in c.items() if k != "sample"} for c in cs]
                       for d, cs in reg["checks"].items()},
        }
        if reg.get("capstone"):            # S3-6 (D-214): scorecard for module_verify (filter lab_score)
            mods[mid]["score"] = [{k: v for k, v in it.items() if k != "leaves"} for it in m["score"]]
            mods[mid]["pass_mark"] = reg["capstone"]["pass_mark"]
            mods[mid]["phases"] = [{"id": p["id"], "name": p["name"], "time_box": p["time_box"]}
                                   for p in reg["capstone"]["phases"]]
    return {
        "lab_states_sftp": sftp_access(lab),
        "lab_states_files": dict(ls["device_files"]),
        "lab_states_fs_preference": list(ls["fs_preference"]),
        "lab_states_local_login": {"user": admin["username"], "password": admin["password"]},
        "lab_states_settle_seconds": ls["settle_seconds"],
        "lab_states_command_timeout": ls["command_timeout"],
        "lab_states_managed": managed(lab),
        "lab_states_golden": meta["golden"],
        "lab_modules": mods,
    }


def vars_text(lab, meta):
    import yaml
    head = (f"---\n# GENERATED by generator/build.py from inventory/lab.yml v{lab.meta['inventory_version']} - do not edit.\n"
            "# Lab states for module_start.yml and module_verify.yml (S3-0), built by generator/startstates.py.\n"
            "# Files: <state>/<NODE>.cfg under the SFTP1 directory below (golden = replace-safe golden).\n"
            f"# {lab.data['credentials']['notice']}\n")
    return head + yaml.safe_dump(vars_data(lab, meta), sort_keys=False, default_flow_style=False, width=1000,
                                 allow_unicode=True)


def doc_context(lab, meta):
    ls = lab.data["lab_states"]
    sftp = sftp_access(lab)
    rows = []
    for mid, m in meta["modules"].items():
        reg = m["module"]
        devs = []
        for d, e in m["devices"].items():
            feats = []
            for f, params in reg["strip"].get(d, []):
                extra = ", ".join(f"{k} {' '.join(v) if isinstance(v, list) else v}" for k, v in params.items()
                                  if k != "set")
                feats.append(f + (f" ({extra})" if extra else ""))
            devs.append({"name": d, "features": feats, "risk": e["risk"], "login": e["login"],
                         "best_effort": e["best_effort"], "paste_lines": e["paste_lines"]})
        rows.append({"id": mid, "title": reg["title"], "dir": reg["dir"], "leaf_ids": reg["leaf_ids"], "wp": reg["wp"],
                     "start": reg["start"], "status": reg["status"], "devices": devs,
                     "areas": [golden.AREAS[a] for a in reg["verify"]["areas"]],
                     "probes": [PROBE_AREAS[p] for p in reg["verify"]["probes"]]})
    return {"v": lab.meta["inventory_version"], "rows": rows, "features": FEATURES, "ls": ls, "sftp": sftp,
            "managed": managed(lab), "providers": [n["name"] for n in lab.nodes if lab.is_cisco(n)
                                                   and n["platform"] != "wireless-ap" and n["name"] not in managed(lab)],
            "notice": lab.data["credentials"]["notice"], "sftp_root": lab.data["services"]["sftp"]["root"]}


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def is_ip(text):
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        return False

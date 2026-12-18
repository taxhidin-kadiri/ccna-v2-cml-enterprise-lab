"""Capstone (S3-6, spec §7 and 01_STAGE_BRIEFS S3-6): rebuild the company network from the base lab.

The learner imports cml/ccna-v2-ent60-base.yaml, restores the devices outside the capstone (the providers, SOHO1
and WLC1) with generated console pastes, then rebuilds every company device of the CAP registry entry
(`inventory/lab.yml` modules[CAP]) to its golden configuration in time-boxed phases. This module computes, from
the inventory and the generated configurations:

- the phase of every golden line a company device lacks in base (TOP and CHILD rules below), the solution blocks of
  each phase and device in typing order (ORDER), and the base lines the solution must negate (D-212);
- labs/capstone/given/<NODE>.paste.txt: console pastes that turn the base configuration of each given device into
  golden (D-213);
- the scorecard: the score items of the inventory expanded to the module_verify check IDs they score (D-214);
- the target time of each phase from the size of its solution and the pace of the inventory, an estimate until the
  owner records a run (D-215).

Gate G46 (generator/validate.py) checks the given pastes, the scorecard and the targets; gate G45 replays the
solution on the base configurations (it must give golden).
"""
from __future__ import annotations

import math
import re

import modules
import startstates

GIVEN_DIR = "labs/capstone/given"

# Phase of a top-level line or block (first match wins). Interface blocks other than tunnels are split by CHILD.
TOP = [
    (r"^interface Tunnel\d+$", 3),
    (r"^lldp run$", 0),                               # 0: switches in phase 1, routers in phase 2
    (r"^(vtp |vlan \d+$|spanning-tree )", 1),
    (r"^errdisable recovery cause psecure-violation$", 3),
    (r"^errdisable recovery ", 1),
    (r"^((no )?ip routing$|ip default-gateway |ipv6 unicast-routing$|fhrp version |router ospf |ipv6 router ospf )", 2),
    (r"^(ip|ipv6) route .* Tunnel\d+$", 3),          # routes through the IPsec tunnel come with the tunnel (D-198)
    (r"^(ip|ipv6) route ", 2),
    (r"^(ip domain lookup$|ip name-server |access-list |ip access-list |aaa |tacacs server |radius server |ip scp |"
     r"ip dhcp |no ip dhcp |ip arp inspection |ipv6 nd raguard |crypto |ip nat |logging |login on-|snmp-server |ntp |"
     r"line )", 3),
]
# Phase of an interface child line (first match wins); FOLLOW lines take the earliest phase of their siblings.
CHILD = [
    (r"^switchport port-security", 3),
    (r"^(switchport |channel-group |spanning-tree |no switchport$)", 1),
    (r"^(encapsulation |ip address|ipv6 address |ipv6 enable$|ip ospf |ipv6 ospf |standby |vrrp |no ip address$)", 2),
    (r"^(ip nat |ip access-group |ip helper-address |ip dhcp |ip arp inspection |ipv6 nd raguard |storm-control |"
     r"no cdp |no lldp )", 3),
]
FOLLOW = re.compile(r"^(description |shutdown$|no shutdown$)")

# Typing order of the top-level lines of each phase (golden order inside a pattern): objects before the commands
# that use them, member ports before their L2 port-channel (D-187), interfaces before the OSPF processes (the
# router ID then comes from Loopback0, the address the plan gives it), trusted ports before DHCP snooping and DAI
# (D-201), NAT statements after the inside and outside interfaces.
ORDER = {
    1: [r"^vtp ", r"^vlan ", r"^spanning-tree ", r"^errdisable ", r"^lldp ", r"^interface Ethernet",
        r"^interface Port-channel", r"^interface "],
    2: [r"^(no )?ip routing$", r"^ip default-gateway ", r"^ipv6 unicast-routing$", r"^fhrp version ", r"^lldp ",
        r"^interface Loopback", r"^interface Port-channel", r"^interface Ethernet", r"^interface Vlan", r"^interface ",
        r"^router ospf ", r"^ipv6 router ospf ", r"^ip route ", r"^ipv6 route "],
    3: [r"^ip domain lookup$", r"^ip name-server ", r"^access-list ", r"^ip access-list ", r"^aaa new-model$",
        r"^(tacacs|radius) server ", r"^aaa group server ", r"^aaa ", r"^ip scp ", r"^ip dhcp excluded-address ",
        r"^ip dhcp pool ", r"^ipv6 nd raguard policy ", r"^crypto ", r"^interface (?!Tunnel)", r"^interface Tunnel",
        r"^errdisable ", r"^(no )?ip dhcp snooping", r"^ip arp inspection ", r"^ip nat ", r"^(ip|ipv6) route ",
        r"^logging ", r"^login on-", r"^snmp-server ", r"^ntp ", r"^line "],
}


class CapstoneError(ValueError):
    """A golden line without a phase or a typing position, or a solution that does not give golden."""


def _first(rules, line, what):
    for rx, phase in rules:
        if re.match(rx, line):
            return phase
    raise CapstoneError(f"no capstone phase for the {what} {line!r} (generator/capstone.py {what.upper()} rules)")


def top_phase(line):
    return _first(TOP, line, "top")


def child_phases(children, default):
    """[(line, children, phase)] of an interface block; FOLLOW lines take the earliest phase of the other lines."""
    fixed = [(ln, ch, None if FOLLOW.match(ln) else _first(CHILD, ln, "child")) for ln, ch in children]
    known = [p for _, _, p in fixed if p is not None]
    lead = min(known) if known else default
    return [(ln, ch, p if p is not None else lead) for ln, ch, p in fixed]


def _flat(line, children, depth):
    out = [" " * depth + line]
    for ln, ch in children:
        out += _flat(ln, ch, depth + 1)
    return out


def _missing(children, have, depth):
    """Lines of children (with their sub-blocks) that the same block in base lacks."""
    sub = dict(have)
    out = []
    for ln, ch in children:
        if ln not in sub:
            out += _flat(ln, ch, depth)
            continue
        inner = _missing(ch, sub[ln], depth + 1)
        if inner:
            out += [" " * depth + ln] + inner
    return out


def base_safe(lab, text):
    """Base configuration without the lines configure replace must not re-run (lab_states.replace_unsafe)."""
    pats = [re.compile(p) for p in lab.data["lab_states"]["replace_unsafe"]]
    return "\n".join(ln for ln in text.splitlines() if not any(p.search(ln) for p in pats)) + "\n"


def phase_blocks(lab, name, gold_text, base_text):
    """{phase: [[header or line, child lines ...], ...]} in typing order: the golden lines base lacks, plus the
    negation of every top-level base line golden does not have (`no ip domain lookup` -> `ip domain lookup`)."""
    gold, base = startstates.tree(gold_text), startstates.tree(base_text)
    have = dict(base)
    default = 1 if lab.node[name]["platform"] == "iol-l2" else 2
    found = {1: [], 2: [], 3: []}
    for line, children in gold:
        if line.startswith("interface ") and not line.startswith("interface Tunnel"):
            per = {}
            for ln, ch, ph in child_phases(children, default):
                per.setdefault(ph, []).append((ln, ch))
            for ph, kids in per.items():
                miss = _missing(kids, have.get(line, []), 1)
                if miss:
                    found[ph].append([line] + miss)
            continue
        if line not in have:
            found[top_phase(line) or default].append(_flat(line, children, 0))
        else:
            miss = _missing(children, have[line], 1)
            if miss:
                found[top_phase(line) or default].append([line] + miss)
    gold_top = {ln for ln, _ in gold}
    for line, _ in base:
        if line not in gold_top:
            neg = startstates.negate(line)
            found[top_phase(neg) or default].append([neg])
    out = {}
    for ph, blocks in found.items():
        rest, ordered = list(blocks), []
        for rx in ORDER[ph]:
            take = [b for b in rest if re.match(rx, b[0])]
            ordered += take
            rest = [b for b in rest if b not in take]
        if rest:
            raise CapstoneError(f"{name} phase {ph}: no typing position (ORDER) for {[b[0] for b in rest]}")
        if ordered:
            out[ph] = ordered
    return out


def solution(lab, files, root, cap):
    """{device: {phase: blocks}} for every CAP device, proven by a replay: base + every phase = golden."""
    out = {}
    for name in cap["devices"]:
        gold = read(files, root, f"labs/golden/{name}.cfg")
        base = base_safe(lab, read(files, root, f"configs/base/{name}.cfg"))
        blocks = phase_blocks(lab, name, gold, base)
        lines = [ln for ph in sorted(blocks) for blk in blocks[ph] for ln in blk]
        got = startstates.canon(startstates.simulate(base, lines, replace=True))
        if got != startstates.canon(startstates.tree(gold)):
            raise CapstoneError(f"{name}: the capstone phases do not turn base into golden")
        out[name] = blocks
    return out


def read(files, root, rel):
    if rel in files:
        return files[rel]
    return (root / rel).read_text(encoding="utf-8")


# ----------------------------------------------------------------------------- given devices
def given_paste(lab, name, base_text, gold_text):
    """Console paste that turns the base configuration of a given device into golden (configlet base -> golden)."""
    body = startstates.configlet(base_text, gold_text)
    head = [f"! {name}: capstone console paste (generated by generator/capstone.py from inventory/lab.yml "
            f"v{lab.meta['inventory_version']} - do not edit).",
            f"! {name} is outside the capstone: paste this in privileged EXEC mode on its console after the base lab "
            "has booted,",
            "! before the clock starts (labs/capstone/README.md). It turns the BASE configuration into golden.",
            "configure terminal"]
    return "\n".join(head + body + ["end"]) + "\n", body


def given_files(lab, files, root, cap):
    out = {}
    for name in cap["capstone"]["given"]:
        text, _ = given_paste(lab, name, read(files, root, f"configs/base/{name}.cfg"),
                              read(files, root, f"configs/golden/{name}.cfg"))
        out[f"{GIVEN_DIR}/{name}.paste.txt"] = text
    return out


# ----------------------------------------------------------------------------- scorecard
def plan_checks(module_entry, golden_devices, golden_probes):
    """The checks module_verify evaluates for a module (lab_module_checks + probes): [(id, host, area, text)]."""
    out = []
    for p in golden_probes:
        if p["area"] in module_entry["probe_areas"]:
            out.append((p["id"], "ANSIBLE1", p["area"], p["text"]))
    for dev in module_entry["devices"]:
        for c in (golden_devices.get(dev) or {}).get("checks", []):
            if c["area"] in module_entry["areas"]:
                out.append((c["id"], dev, c["area"], c["text"]))
        for c in (module_entry.get("checks") or {}).get(dev, []):
            out.append((c["id"], dev, c["area"], c["text"]))
    return out


def expand_score(items, plan):
    """Score items with `checks`: the plan check IDs any of their regexes selects (re.search on the ID)."""
    out = []
    for it in items:
        rxs = [re.compile(r) for r in it["select"]]
        ids = [cid for cid, *_ in plan if any(rx.search(cid) for rx in rxs)]
        out.append({"id": it["id"], "phase": it["phase"], "points": it["points"], "text": it["text"],
                    "leaves": list(it.get("leaves", [])), "checks": ids})
    return out


# ----------------------------------------------------------------------------- target times
def targets(cap, sol):
    """Per phase (D-215): devices, commands of the solution, distinct commands (a line typed once in a text editor
    and pasted to every device that needs it counts once), and the target in minutes = verify allowance + distinct
    commands / lines per minute + devices x minutes per device, rounded up to 5; the time box of the inventory."""
    pace = cap["capstone"]["pace"]
    rows = []
    for ph in cap["capstone"]["phases"]:
        pid = ph["id"]
        devs = [d for d in cap["devices"] if pid in sol[d]]
        cmds = sum(len(blk) for d in devs for blk in sol[d][pid])
        distinct = len({ln.strip() for d in devs for blk in sol[d][pid] for ln in blk})
        minutes = (pace["verify_minutes"] + distinct / pace["lines_per_minute"]
                   + len(devs) * pace["minutes_per_device"])
        rows.append({"id": pid, "name": ph["name"], "devices": devs, "commands": cmds, "distinct": distinct,
                     "target": int(5 * math.ceil(minutes / 5)), "time_box": ph["time_box"], "leaves": ph["leaves"]})
    return rows


# ----------------------------------------------------------------------------- template context
class CapstoneContext(modules.ModuleContext):
    """ModuleContext of the capstone: phases, solution blocks, given pastes, scorecard, targets."""

    def __init__(self, lab, module, meta, files, root):
        super().__init__(lab, module, meta, files, root)
        self.cap = module["capstone"]
        self.sol = solution(lab, files, root, module)
        self.score = self.meta["score"]

    def start(self, name):
        return base_safe(self.lab, read(self._files, self.root, f"configs/base/{name}.cfg"))

    def phases(self):
        return targets(self.m, self.sol)

    def blocks(self, name, phase):
        return self.sol[name].get(phase, [])

    def given(self):
        return [{"name": n, "platform": self.lab.node[n]["platform"], "role": self.lab.node[n]["role"],
                 "file": f"{GIVEN_DIR}/{n}.paste.txt",
                 "lines": len(given_paste(self.lab, n, read(self._files, self.root, f"configs/base/{n}.cfg"),
                                          read(self._files, self.root, f"configs/golden/{n}.cfg"))[1])}
                for n in self.cap["given"]]

    def device_rows(self):
        return [{"name": d, "platform": self.lab.node[d]["platform"], "role": self.lab.node[d]["role"],
                 "lines": {ph: sum(len(b) for b in self.sol[d].get(ph, [])) for ph in (1, 2, 3)}}
                for d in self.m["devices"]]

    def phase_checks(self, phase):
        """{device: [(check id, command, text)]} of the score items of a phase (verify.md checkpoints)."""
        ids = {cid for it in self.score if it["phase"] == phase for cid in it["checks"]}
        out = {}
        for dev in self.m["devices"]:
            for c in self.meta["golden_checks"].get(dev, []) + self.checks.get(dev, []):
                if c["id"] in ids:
                    out.setdefault(dev, []).append(c)
        return out

    def reused(self):
        """Rows of the module checks the capstone reuses: id, device, source module, text."""
        return [{"id": c["id"], "dev": dev, "src": c["id"].split("-")[1], "text": c["text"]}
                for dev, cs in self.checks.items() for c in cs]

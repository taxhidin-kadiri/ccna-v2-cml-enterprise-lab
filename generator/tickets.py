"""Troubleshooting tickets (S4-1 onwards, spec §7 and 01_STAGE_BRIEFS Stage 4).

A ticket is a fault injected into the running golden lab. `inventory/lab.yml` `tickets:` holds what the
playbooks and the gate need (the configuration lines of the fault, the steps that make the symptom show,
host steps, the solution's configuration lines and the checks); design/ticket-themes.csv holds the title,
level, leaf IDs, devices and practice mode (gate G32), one source per fact.

Outputs (written by build.py) for every ticket with templates in generator/templates/tickets/<ID>/:
- tickets/<dir>/ticket.md: user-style symptom, scope, start point, three graded hints, evidence to collect;
- tickets/<dir>/inject.cfg and restore.cfg: the fault and its removal as console steps (spoilers);
- tickets/solutions/<ID>.md: root cause, the evidence lines that prove it, fix, verification, exam lesson;
- tickets/README.md: the index;
- ansible/playbooks/vars/tickets.yml: what ticket_inject.yml, ticket_verify.yml and ticket_restore.yml read.

The faulted configuration of a Cisco device is the golden configuration with the inject lines replayed by
startstates.simulate(); gate G47 requires that it differs from golden and that the fix lines (and every `ios`
block of the solution) turn it back into golden. Ticket checks must PASS on their SAMPLE output and FAIL on
their fault SAMPLE, so ticket_inject.yml can tell that the fault is in place and ticket_verify.yml that it is
gone. Restore: configure replace to the replace-safe golden file on the managed devices (module_start.yml
-e module=golden, F23), the fix lines on the provider devices, the host steps on the servers.

S4-2 (D-228): `pre_triggers` are steps that run before the fault lines (a port shut down so that IOS accepts a lower
port-security maximum, a sticky address cleared); `timebox` (minutes) is the exam-style time limit of an L3 ticket.
"""
from __future__ import annotations

import csv
import shlex

import golden
import modules
import startstates

THEMES = "design/ticket-themes.csv"
VARS = "ansible/playbooks/vars/tickets.yml"
TEMPLATE_DIR = "tickets"
OUT_DIR = "tickets"
INDEX = "tickets/README.md"
SOLUTIONS = "tickets/solutions"
STATUSES = ("draft", "ready")
STEP_KINDS = ("exec", "config", "wait")
DEFAULT_SETTLE = 10


class TicketError(Exception):
    pass


def theme_rows(root):
    path = root / THEMES
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as fh:
        return {r["ticket_id"]: r for r in csv.DictReader(fh)}


def ansible_names(lab):
    import services
    return [h["name"] for h in services.ansible_hosts(lab)[0]]


def _pairs(tid, dev, items, what):
    out = []
    for it in items or []:
        if not (isinstance(it, list) and len(it) == 2 and all(isinstance(x, str) for x in it)):
            raise TicketError(f"{tid} {dev}: every {what} item must be [line, reason], got {it!r}")
        if not it[0].strip() or not it[1].strip():
            raise TicketError(f"{tid} {dev}: empty {what} line or reason")
        out.append({"line": it[0], "why": it[1]})
    return out


def _steps(tid, dev, items, what):
    out = []
    for st in items or []:
        kinds = [k for k in STEP_KINDS if k in st]
        if len(kinds) != 1 or not st.get("why"):
            raise TicketError(f"{tid} {dev}: each {what} step needs one of {', '.join(STEP_KINDS)} and a why")
        out.append(dict(st, kind=kinds[0]))
    return out


def registry(lab, root):
    """Validated ticket list (inventory `tickets:` joined with the theme rows)."""
    rows = theme_rows(root)
    managed = set(startstates.managed(lab))
    hosts = set(ansible_names(lab))
    exp = startstates.golden_exp(lab)
    probe_ids = {p["id"] for p in exp["golden_probes"]}
    out = []
    for t in lab.data.get("tickets", []):
        tid = t["id"]
        if tid not in rows:
            raise TicketError(f"{tid}: not a row of {THEMES}")
        row = rows[tid]
        if not str(t.get("dir", "")).startswith(tid + "-"):
            raise TicketError(f"{tid}: dir must start with {tid}-")
        if t.get("status", "draft") not in STATUSES:
            raise TicketError(f"{tid}: status {t.get('status')!r} not one of {STATUSES}")
        inject = {d: _pairs(tid, d, ls, "inject") for d, ls in (t.get("inject") or {}).items()}
        fix = {d: _pairs(tid, d, ls, "fix") for d, ls in (t.get("fix") or {}).items()}
        triggers = {d: _steps(tid, d, st, "trigger") for d, st in (t.get("triggers") or {}).items()}
        rtriggers = {d: _steps(tid, d, st, "restore trigger") for d, st in (t.get("restore_triggers") or {}).items()}
        ptriggers = {d: _steps(tid, d, st, "pre-trigger") for d, st in (t.get("pre_triggers") or {}).items()}
        for d in list(inject) + list(triggers) + list(rtriggers) + list(ptriggers):
            if d not in hosts:
                raise TicketError(f"{tid}: {d} is not a Cisco device of the Ansible inventory")
        if set(fix) != set(inject):
            raise TicketError(f"{tid}: fix lines needed for exactly the inject devices {sorted(inject)} (got {sorted(fix)})")
        host_steps = {}
        for name, h in (t.get("hosts") or {}).items():
            node = lab.node.get(name)
            if node is None or lab.is_cisco(node):
                raise TicketError(f"{tid}: host {name} is not a Linux node of the lab")
            if h.get("via") not in ("ssh", "console"):
                raise TicketError(f"{tid} {name}: via must be ssh or console")
            if h["via"] == "ssh" and node["platform"] != "ubuntu":
                raise TicketError(f"{tid} {name}: only the Ubuntu servers answer SSH with a password")
            if not h.get("inject") or not h.get("restore"):
                raise TicketError(f"{tid} {name}: host steps need inject and restore commands")
            host_steps[name] = {"via": h["via"], "inject": list(h["inject"]), "restore": list(h["restore"]),
                                "expect": dict(h.get("expect") or {})}
        for name in t.get("reproduce") or {}:
            if name not in lab.node or lab.is_cisco(lab.node[name]):
                raise TicketError(f"{tid}: reproduce host {name} is not a Linux node of the lab")
        ver = dict(t.get("verify") or {})
        ver.setdefault("devices", [])
        ver.setdefault("areas", [])
        ver.setdefault("probes", [])
        for d in ver["devices"]:
            if d not in hosts:
                raise TicketError(f"{tid}: verify device {d} is not a Cisco device of the Ansible inventory")
        for a in ver["areas"]:
            if a not in golden.AREAS or a in startstates.PROBE_AREAS:
                raise TicketError(f"{tid}: verify area {a!r} is not a device check area of generator/golden.py")
        checks = dict(t.get("checks") or {})
        for d in checks:
            if d not in ver["devices"]:
                raise TicketError(f"{tid}: checks for {d}, which is not a verify device")
        probes = []
        for p in t.get("probes") or []:
            if "golden" in p:
                if p["golden"] not in probe_ids:
                    raise TicketError(f"{tid}: golden probe {p['golden']} does not exist")
                gp = next(x for x in exp["golden_probes"] if x["id"] == p["golden"])
                probes.append(dict(gp, fault_sample=p.get("fault_sample", ""), golden_probe=True))
                continue
            if "host" in p:
                node = lab.node.get(p["host"])
                if node is None or node["platform"] != "ubuntu":
                    raise TicketError(f"{tid} probe {p.get('id')}: host {p['host']} is not an Ubuntu server")
            elif "argv" not in p:
                raise TicketError(f"{tid} probe {p.get('id')}: needs host and remote, or argv")
            probes.append(dict(p, golden_probe=False))
        mode = "sample" if "SAMPLE" in row["practice_mode"] and not inject and not host_steps else "hands-on"
        out.append({"id": tid, "dir": t["dir"], "status": t.get("status", "draft"), "title": row["title"],
                    "level": row["level"], "faults": int(row["faults"]), "leaf_ids": row["leaf_ids"].split(), "devices": row["devices"].split(),
                    "practice": row["practice_mode"], "fault_summary": row["fault"], "symptom_summary": row["symptom"],
                    "mode": mode, "inject": inject, "fix": fix, "triggers": triggers, "restore_triggers": rtriggers,
                    "pre_triggers": ptriggers, "timebox": t.get("timebox"),
                    "hosts": host_steps, "reproduce": dict(t.get("reproduce") or {}),
                    "settle": int(t.get("settle", DEFAULT_SETTLE)), "verify": ver, "checks": checks, "probes": probes,
                    "managed": [d for d in inject if d in managed], "providers": [d for d in inject if d not in managed]})
    return out


# ----------------------------------------------------------------------------- configurations
def golden_text(lab, files, root, dev):
    """Golden text a ticket starts from: the replace-safe file of a managed device, else configs/golden."""
    for rel in (f"labs/golden/{dev}.cfg", f"configs/golden/{dev}.cfg"):
        if rel in files:
            return files[rel]
        if (root / rel).is_file():
            return (root / rel).read_text(encoding="utf-8")
    raise TicketError(f"{dev}: no golden configuration")


def lines_of(pairs):
    return [p["line"] for p in pairs]


def faulted_text(lab, files, root, t, dev):
    """The device configuration with the fault in place (golden + inject lines, IOS single-value semantics)."""
    tree = startstates.simulate(golden_text(lab, files, root, dev), lines_of(t["inject"][dev]), replace=True)
    return "\n".join(startstates.untree(tree)) + "\nend\n"


def fixed_tree(lab, files, root, t, dev, fix_lines):
    """The device after the fault and then the given fix lines, in one simulator run (S4-2, D-227): as on the
    running device, the access-list sequence numbers the inject left behind stay valid for the fix (only a reload
    numbers the entries 10, 20, ... again)."""
    lines = (lines_of(t["inject"][dev]) if dev in t["inject"] else []) + list(fix_lines)
    return startstates.simulate(golden_text(lab, files, root, dev), lines, replace=True)


def blocks(lines):
    """Configuration lines -> ios_config calls [{parents, lines}] in typing order (one call per level run)."""
    out = []

    def walk(nodes, parents):
        cur = None
        for line, children in nodes:
            if children:
                if cur:
                    out.append(cur)
                    cur = None
                walk(children, parents + [line])
            else:
                if cur is None:
                    cur = {"parents": list(parents), "lines": []}
                cur["lines"].append(line)
        if cur:
            out.append(cur)

    walk(startstates.tree("\n".join(lines)), [])
    return out


def step_vars(st):
    if st["kind"] == "exec":
        cmd = {"command": st["exec"]}
        if st.get("prompt"):
            cmd.update(prompt=[st["prompt"]], answer=[st.get("answer", "")])
        return {"kind": "exec", "ios": cmd, "text": st["exec"]}
    if st["kind"] == "config":
        b = blocks(st["config"])
        if len(b) != 1:
            raise TicketError(f"config step {st['config']} must be one block")
        return {"kind": "config", "parents": b[0]["parents"], "lines": b[0]["lines"],
                "text": " / ".join(x.strip() for x in st["config"])}
    return {"kind": "wait", "seconds": int(st["wait"]), "text": f"wait {int(st['wait'])} s"}


def sudo_remote(user, cmd):
    """Remote shell command run with sudo; the password on stdin covers servers whose sudo asks for it."""
    return f"printf '%s\\n' {shlex.quote(user['password'])} | sudo -S -p '' sh -c {shlex.quote(cmd)}"


def host_argv(lab, name, cmd, sudo=True):
    user = lab.data["credentials"]["linux_user"]
    remote = sudo_remote(user, cmd) if sudo else cmd
    return golden.ssh_argv(user, golden.first_v4(lab.node[name]), remote)


def probe_vars(lab, t, p):
    keys = ("id", "area", "text", "want", "absent", "best_effort")
    if p["golden_probe"]:
        return {k: p[k] for k in keys + ("argv",) if k in p}
    argv = p.get("argv") or host_argv(lab, p["host"], p["remote"], p.get("sudo", False))
    out = {k: p[k] for k in keys if k in p}
    out["argv"] = [str(a) for a in argv]
    return out


def vars_data(lab, reg):
    tickets = {}
    for t in reg:
        ssh = {"inject": [], "restore": []}
        console = {"inject": {}, "restore": {}}
        for name, h in t["hosts"].items():
            for phase in ("inject", "restore"):
                if h["via"] == "ssh":
                    ssh[phase] += [{"host": name, "text": c, "argv": host_argv(lab, name, c)} for c in h[phase]]
                else:
                    console[phase][name] = list(h[phase])
        tickets[t["id"]] = {
            "title": t["title"], "dir": t["dir"], "leaf_ids": t["leaf_ids"], "status": t["status"], "mode": t["mode"],
            "settle": t["settle"], "timebox": t["timebox"],
            "devices": {d: {} for d in t["verify"]["devices"]},
            "areas": [golden.AREAS[a] for a in t["verify"]["areas"]],
            "config_diff": False,
            "checks": {d: [{k: v for k, v in c.items() if k not in ("sample", "fault_sample")} for c in cs]
                       for d, cs in t["checks"].items()},
            "probes": [probe_vars(lab, t, p) for p in t["probes"]],
            "inject": {d: blocks(lines_of(ls)) for d, ls in t["inject"].items()},
            "managed": t["managed"],
            "restore_lines": {d: blocks(lines_of(t["fix"][d])) for d in t["providers"]},
            "pre_triggers": {d: [step_vars(s) for s in st] for d, st in t["pre_triggers"].items()},
            "triggers": {d: [step_vars(s) for s in st] for d, st in t["triggers"].items()},
            "restore_triggers": {d: [step_vars(s) for s in st] for d, st in t["restore_triggers"].items()},
            "ssh": ssh,
            "console": console,
            "reproduce": [f"{h}: {'; '.join(cs)}" for h, cs in t["reproduce"].items()],
            "nodes": sorted(set(t["inject"]) | set(t["hosts"])),
        }
    return {"lab_tickets": tickets}


def vars_text(lab, reg):
    import yaml
    head = (f"---\n# GENERATED by generator/build.py from inventory/lab.yml v{lab.meta['inventory_version']} - do not edit.\n"
            "# Troubleshooting tickets for ticket_inject.yml, ticket_verify.yml and ticket_restore.yml (S4-1),\n"
            "# built by generator/tickets.py. SPOILER: the inject and restore steps below are the faults.\n"
            f"# {lab.data['credentials']['notice']}\n")
    return head + yaml.safe_dump(vars_data(lab, reg), sort_keys=False, default_flow_style=False, width=1000,
                                 allow_unicode=True)


# ----------------------------------------------------------------------------- documents
class TicketContext(modules.ModuleContext):
    """Facts for one ticket's templates: the ModuleContext helpers plus the ticket, its faulted configs and checks."""

    def __init__(self, lab, t, files, root, reg):
        self.lab = lab
        self.t = t
        self.reg = reg
        self._files = files
        self.root = root
        self.v = lab.meta["inventory_version"]
        self.notice = lab.data["credentials"]["notice"]
        self.ls = lab.data["lab_states"]
        self.m = {"id": t["id"], "title": t["title"], "dir": t["dir"], "start": "golden"}
        self.leaves = [{"id": leaf, "title": lab.leaf[leaf]["title"]} for leaf in t["leaf_ids"]]
        self.areas = [golden.AREAS[a] for a in t["verify"]["areas"]]
        self.checks = t["checks"]
        self.probes = t["probes"]

    def faulted(self, dev):
        return faulted_text(self.lab, self._files, self.root, self.t, dev)

    def start(self, name):
        """The configuration with the fault in place (block(..., state='start') shows the faulted block)."""
        return self.faulted(name) if name in self.t["inject"] else self.golden(name)

    def fix_lines(self, dev):
        return self.t["fix"][dev]

    def ids(self):
        return [c["id"] for _, c in self.all_checks()]

    def area_text(self):
        """'the area "1 OSPF neighbours"' style text for the golden check areas of the ticket."""
        names = [f'"{a}"' for a in self.areas]
        return ("the area " if len(names) == 1 else "the areas ") + ", ".join(names)

    def owner(self, cid):
        """Device that runs a check (ANSIBLE1 for a probe)."""
        return next(d for d, c in self.all_checks() if c["id"] == cid)

    def check(self, cid):
        for cs in self.t["checks"].values():
            for c in cs:
                if c["id"] == cid:
                    return c
        for p in self.t["probes"]:
            if p["id"] == cid:
                return p
        raise KeyError(f"{self.t['id']}: no check {cid}")

    def all_checks(self):
        """[(device or ANSIBLE1, check)] in verify order: device checks, then the ANSIBLE1 probes."""
        out = [(d, c) for d in self.t["verify"]["devices"] for c in self.t["checks"].get(d, [])]
        return out + [("ANSIBLE1", p) for p in self.t["probes"]]

    def prompt(self, name):
        """Console prompt of a Linux node in the documents (G45 conventions)."""
        node = self.lab.node[name]
        if node["platform"] == "ubuntu":
            return f"{self.lab.data['credentials']['linux_user']['username']}@{name}:~$"
        return f"{name}:~#" if name == "ROGUE1" else f"{name}:~$"

    def ticket_path(self, other=None):
        t = self.t if other is None else next(x for x in self.reg if x["id"] == other)
        return f"tickets/{t['dir']}/ticket.md"


def inject_cfg(lab, t):
    head = [f"! {t['id']} {t['title']}: fault injection (generated by generator/tickets.py from inventory/lab.yml "
            f"v{lab.meta['inventory_version']} - do not edit).",
            "! SPOILER: this file is the fault. Read it only to inject the ticket by hand or after solving it.",
            f"! Normal way, on ANSIBLE1: ansible-playbook playbooks/ticket_inject.yml -e ticket={t['id']}",
            "! By hand: start from the running golden lab (module_start.yml -e module=golden), then type each",
            "! section on its device: Cisco sections in privileged EXEC mode, host sections at the host console."]
    return "\n".join(head + _sections(t, "inject")) + "\n"


def restore_cfg(lab, t):
    head = [f"! {t['id']} {t['title']}: restore (generated by generator/tickets.py from inventory/lab.yml "
            f"v{lab.meta['inventory_version']} - do not edit).",
            f"! Normal way, on ANSIBLE1: ansible-playbook playbooks/ticket_restore.yml -e ticket={t['id']}",
            "! By hand: managed devices go back to golden with `configure replace <fs>lab-golden.cfg force` (the file",
            "! module_start.yml staged; labs/LAB-STATES.md), the other devices with the lines below. Then run",
            "! verify_golden.yml: every golden check must pass again."]
    return "\n".join(head + _sections(t, "restore")) + "\n"


def _steps_text(d, st, when):
    out = ["!", f"! ===== {d}: {when} ====="]
    for s in st:
        out.append(f"! {s['why']}")
        if s["kind"] == "exec":
            out.append(s["exec"])
            if s.get("prompt"):
                out.append(f"! answer the prompt with: {s.get('answer', '')}")
        elif s["kind"] == "config":
            out += ["configure terminal"] + list(s["config"]) + ["end"]
        else:
            out.append(f"! wait {s['wait']} seconds")
    return out


def _sections(t, phase):
    out = []
    if phase == "inject":   # S4-2: steps that must run before the fault lines (a port shut so IOS accepts them)
        for d, st in t["pre_triggers"].items():
            out += _steps_text(d, st, "first")
    for d in t["inject"]:
        out += ["!", f"! ===== {d} ====="]
        if phase == "inject":
            out += ["configure terminal"] + [p["line"] for p in t["inject"][d]] + ["end"]
            continue
        if d in t["managed"]:
            out += ["! Either `configure replace <fs>lab-golden.cfg force` (<fs>: the file system module_start.yml",
                    "! staged the golden file on, bootflash:, flash: or unix:), or type the fix lines:"]
        out += ["configure terminal"] + [p["line"] for p in t["fix"][d]] + ["end"]
    hosts = []
    for name, h in t["hosts"].items():
        how = ("SSH from ANSIBLE1 (the playbook does it), or the console" if h["via"] == "ssh" else "console only")
        hosts += ["!", f"! ===== {name} (Linux shell, {how}; commands run as root: sudo or a root shell) ====="]
        hosts += [f"! {c}" for c in h[phase]]
    steps = t["triggers"] if phase == "inject" else t["restore_triggers"]
    trig = []
    for d, st in steps.items():
        trig += _steps_text(d, st, "then" if phase == "inject" else "after the restore")
    # restore: the hosts first (a host may still send what the trigger clears, T15), as ticket_restore.yml does
    return out + (trig + hosts if phase == "inject" else hosts + trig)


def ticket_docs(lab, env, root, files):
    """{repo path: text} of the ticket documents whose templates exist and the index (the Ansible vars come with
    the ANSIBLE1 files, services.verify_files)."""
    reg = registry(lab, root)
    out = {}
    rows = []
    for t in reg:
        tdir = root / "generator" / "templates" / TEMPLATE_DIR / t["id"]
        has_docs = (tdir / "ticket.md.j2").is_file()
        rows.append({"t": t, "docs": has_docs})
        if not has_docs:
            continue
        ctx = TicketContext(lab, t, files, root, reg)
        out[f"{OUT_DIR}/{t['dir']}/ticket.md"] = modules.tidy_md(
            env.get_template(f"{TEMPLATE_DIR}/{t['id']}/ticket.md.j2").render(c=ctx))
        out[f"{SOLUTIONS}/{t['id']}.md"] = modules.tidy_md(
            env.get_template(f"{TEMPLATE_DIR}/{t['id']}/solution.md.j2").render(c=ctx))
        out[f"{OUT_DIR}/{t['dir']}/inject.cfg"] = inject_cfg(lab, t)
        out[f"{OUT_DIR}/{t['dir']}/restore.cfg"] = restore_cfg(lab, t)
    out[f"{SOLUTIONS}/.gitkeep"] = ""        # the placeholder of Stage 0 stays (generated, so G35 accepts it)
    if rows:
        out[INDEX] = modules.tidy_md(env.get_template(f"{TEMPLATE_DIR}/README.md.j2").render(
            c={"v": lab.meta["inventory_version"], "rows": rows, "notice": lab.data["credentials"]["notice"],
               "leaf": lab.leaf}))
    return out

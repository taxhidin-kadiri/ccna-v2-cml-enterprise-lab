"""Ansible exercises (S4-4): evidence sets, the ad-hoc cookbook and the exercises A01-A06.

Inventory `automation:` is the only source:

- sets: named lists of read-only commands. Each command names, in `need`, the configuration line a device must have for
  it, so one set gives every device exactly the commands that fit its golden configuration. Rendered to
  ansible/playbooks/vars/netops.yml, which collect_show.yml and backup_config.yml read.
- adhoc: the entries of the ad-hoc cookbook (labs/ansible/AD-HOC.md): a question, a host pattern, one `ansible` command
  and what to read in the answer. Gate G50 runs every one of them.
- exercises: labs/ansible/<dir>/README.md and answers.md, from generator/templates/labs/ansible/<id>/.
- changed: SAMPLE output while an exercise has changed the lab, written as the golden SAMPLE without the lines that match
  `drop`; the simulated devices of gate G50 return it, and the answer keys show it.

The output blocks of the answer keys are SAMPLE. The device lines in them come from the SAMPLE outputs of the golden
checks (generator/golden.py); gate G50 runs every command of the answer keys on simulated devices (generator/iossim.py)
and compares.
"""
from __future__ import annotations

import re

import golden
import modules

TEMPLATE_DIR = "labs/ansible"
OUT_DIR = "labs/ansible"
INDEX = f"{OUT_DIR}/README.md"
COOKBOOK = f"{OUT_DIR}/AD-HOC.md"
DOCS = ("README.md", "answers.md")
VARS = "ansible/playbooks/vars/netops.yml"
STATUSES = ("ready", "draft")
ID_RE = re.compile(r"^A\d{2}$")
ADHOC_ID_RE = re.compile(r"^H\d{2}$")
READ_ONLY = re.compile(r"^(show|dir|ping|traceroute)\s")
# Topics of the exercises; the first four are the ones the S4-4 brief names.
BRIEF_TOPICS = {"adhoc": "ad-hoc commands", "evidence": "evidence collection to files",
                "backup": "configuration backup to SFTP1 over SCP and SFTP", "ticket": "ticket_inject.yml and ticket_restore.yml"}
TOPICS = {**BRIEF_TOPICS, "failures": "reading failed runs", "rollback": "drift and rollback from a backup"}
IOS_COMMAND = "cisco.ios.ios_command"


class AutomationError(Exception):
    pass


def _leaves(lab, what, leaves):
    if not leaves:
        raise AutomationError(f"{what}: no leaf IDs")
    for leaf in leaves:
        if leaf not in lab.leaf:
            raise AutomationError(f"{what}: unknown leaf ID {leaf!r}")


def registry(lab):
    """The `automation:` section checked and with its commands built; raises AutomationError on an invalid entry."""
    data = lab.data.get("automation")
    if not data:
        return None
    sets, seen = [], set()
    for s in data["sets"]:
        if not re.match(r"^[a-z][a-z0-9-]*$", s["id"]) or s["id"] in seen:
            raise AutomationError(f"evidence set {s['id']!r}: lower-case name, unique")
        seen.add(s["id"])
        _leaves(lab, f"evidence set {s['id']}", s.get("leaves"))
        for c in s["commands"]:
            if not c["cmd"].startswith("show "):
                raise AutomationError(f"evidence set {s['id']}: {c['cmd']!r} is not a show command")
        sets.append(s)
    adhoc, seen = [], set()
    for h in data["adhoc"]:
        if not ADHOC_ID_RE.match(h["id"]) or h["id"] in seen:
            raise AutomationError(f"ad-hoc entry {h['id']!r}: H<nn>, unique")
        seen.add(h["id"])
        _leaves(lab, h["id"], h.get("leaves"))
        for cmd in h.get("commands") or []:
            if not READ_ONLY.match(cmd):
                raise AutomationError(f"{h['id']}: {cmd!r} changes the device")
        if bool(h.get("commands")) == bool(h.get("args")):
            raise AutomationError(f"{h['id']}: give `commands` (ios_command) or `module` with `args`")
        adhoc.append({**h, "line": command_line(h)})
    exercises, seen = [], set()
    for x in data["exercises"]:
        xid = x.get("id", "")
        if not ID_RE.match(xid) or xid in seen:
            raise AutomationError(f"exercise id {xid!r}: not A<nn> or not unique")
        seen.add(xid)
        if not re.match(rf"^{xid}-[a-z0-9-]+$", x.get("dir", "")):
            raise AutomationError(f"{xid}: dir {x.get('dir')!r} must be {xid}-<slug>")
        if x.get("status") not in STATUSES:
            raise AutomationError(f"{xid}: status must be one of {STATUSES}")
        if x.get("topic") not in TOPICS:
            raise AutomationError(f"{xid}: topic {x.get('topic')!r} is not one of {sorted(TOPICS)}")
        _leaves(lab, xid, x.get("leaves"))
        for name in (x.get("devices") or []) + (x.get("hosts") or []):
            if name not in lab.node:
                raise AutomationError(f"{xid}: unknown node {name}")
        exercises.append(x)
    for name in data.get("best_effort") or []:
        if name not in lab.node:
            raise AutomationError(f"best_effort: unknown node {name}")
    return {"sets": sets, "adhoc": adhoc, "exercises": exercises, "best_effort": data.get("best_effort") or []}


def command_line(h):
    """The `ansible` command of one cookbook entry, as typed in ~/lab on ANSIBLE1."""
    pattern = f"'{h['target']}'" if re.search(r"[&!*]", h["target"]) else h["target"]
    if h.get("commands"):
        args = f"commands='{','.join(h['commands'])}'"
        if h.get("wait_for"):
            args += f" wait_for='{h['wait_for']}'"
        if h.get("retries"):
            args += f" retries={h['retries']}"
        module = IOS_COMMAND
    else:
        module, args = h["module"], h["args"]
    return f'ansible {pattern} -m {module} -a "{args}"' + (" --check" if h.get("check") else "")


def device_configs(lab, env):
    """{device: golden configuration text} of every Cisco device, rendered once per Lab object."""
    cache = getattr(lab, "_automation_configs", None)
    if cache is None:
        import devices
        import startstates
        cache = {n["name"]: startstates.render(lab, env, devices.context(lab, n, "golden")) for n in lab.nodes if lab.is_cisco(n)}
        lab._automation_configs = cache
    return cache


def set_commands(entry, configs):
    """{device: [commands]} of one evidence set: the commands whose `need` line is in the golden configuration."""
    out = {}
    for dev, cfg in configs.items():
        cmds = [c["cmd"] for c in entry["commands"] if not c.get("need") or re.search(c["need"], cfg, re.M)]
        # a set describes one feature: a device that has none of the lines with `need` does not belong to it
        if cmds and (any(c.get("need") for c in entry["commands"] if c["cmd"] in cmds)
                     or not any(c.get("need") for c in entry["commands"])):
            out[dev] = cmds
    return out


def vars_text(lab, env):
    """ansible/playbooks/vars/netops.yml."""
    import yaml
    reg = registry(lab)
    configs = device_configs(lab, env)
    data = {"netops_best_effort": reg["best_effort"],
            "netops_sets": {s["id"]: {"what": s["what"], "leaf_ids": s["leaves"], "devices": set_commands(s, configs)}
                            for s in reg["sets"]}}
    head = (f"---\n# GENERATED by generator/build.py from inventory/lab.yml v{lab.meta['inventory_version']} - do not edit.\n"
            "# Evidence sets of collect_show.yml (-e collect_set=<name>): per device, the show commands that fit its golden\n"
            "# configuration. netops_best_effort: devices whose failure is a WARN (wireless beta). Source: automation:.\n")
    return head + yaml.safe_dump(data, sort_keys=False, width=150, default_flow_style=False)


def changed_sample(lab, samples, x):
    """{(device, command): SAMPLE text while exercise x has changed the lab}."""
    out = {}
    for ch in x.get("changed") or []:
        key = (ch["device"], ch["cmd"])
        if key not in samples:
            raise AutomationError(f"{x['id']}: no SAMPLE of `{ch['cmd']}` on {ch['device']}")
        text = samples[key]
        keep = [ln for ln in text.splitlines() if not re.search(ch["drop"], ln)]
        if len(keep) == len(text.splitlines()):
            raise AutomationError(f"{x['id']}: {ch['drop']!r} matches no line of `{ch['cmd']}` on {ch['device']}")
        out[key] = "\n".join(keep)
    return out


class AutomationContext(modules.ModuleContext):
    """Facts for the templates of labs/ansible/ (read-only). Reuses the module helpers."""

    def __init__(self, lab, env, files, root, reg, samples, x=None):
        self.lab = lab
        self.m = {"id": x["id"] if x else "", "dir": f"ansible/{x['dir']}" if x else "ansible", "start": "golden"}
        self._files = files
        self.root = root
        self.v = lab.meta["inventory_version"]
        self.notice = lab.data["credentials"]["notice"]
        self.cred = lab.data["credentials"]
        self.reg = reg
        self.x = x
        self.samples = samples
        self.after = changed_sample(lab, samples, x) if x else {}
        self.leaves = [{"id": leaf, "title": lab.leaf[leaf]["title"]} for leaf in x["leaves"]] if x else []
        self.prompt = "labadmin@ANSIBLE1:~/lab$"
        self.sets = {s["id"]: {**s, "devices": set_commands(s, device_configs(lab, env))} for s in reg["sets"]}

    def leaf_title(self, leaf):
        return self.lab.leaf[leaf]["title"]

    def sample(self, dev, cmd, changed=False):
        """SAMPLE lines of a show command (golden, or while the exercise has changed the lab)."""
        return (self.after if changed else self.samples)[(dev, cmd)].rstrip("\n")

    def line(self, dev, cmd, word):
        """The first line of a SAMPLE output whose first word is `word`."""
        return next(ln for ln in self.sample(dev, cmd).splitlines() if ln.split()[:1] == [word])

    def result(self, dev, *cmds):
        """What `ansible <dev> -m cisco.ios.ios_command` prints for these commands (callback_result_format = yaml)."""
        out = [f"{dev} | SUCCESS =>", "    changed: false", "    stdout:"]
        for cmd in cmds:
            lines = self.sample(dev, cmd).splitlines()
            if len(lines) == 1:
                out.append(f"    - {lines[0]}")
            else:
                out += ["    - |-"] + [("        " + ln).rstrip() for ln in lines]
        return "\n".join(out + ["    stdout_lines: <omitted>"])


def automation_docs(lab, env, root, files):
    """{repo-relative path: text}: the vars file, the index, the cookbook and every ready exercise."""
    reg = registry(lab)
    out = {VARS: vars_text(lab, env)}
    samples = golden.build(lab)[1]["devices"]
    c = AutomationContext(lab, env, files, root, reg, samples)
    out[INDEX] = modules.tidy_md(env.get_template(f"{TEMPLATE_DIR}/README.md.j2").render(c=c, reg=reg, topics=TOPICS))
    out[COOKBOOK] = modules.tidy_md(env.get_template(f"{TEMPLATE_DIR}/AD-HOC.md.j2").render(c=c, reg=reg))
    for x in reg["exercises"]:
        tdir = f"{TEMPLATE_DIR}/{x['id']}"
        if x["status"] != "ready" or not (root / "generator" / "templates" / tdir / "README.md.j2").is_file():
            continue            # gate G49 reports a ready exercise without templates
        cx = AutomationContext(lab, env, files, root, reg, samples, x)
        for doc in DOCS:
            text = env.get_template(f"{tdir}/{doc}.j2").render(c=cx)
            out[f"{OUT_DIR}/{x['dir']}/{doc}"] = modules.tidy_md(text)
    return out

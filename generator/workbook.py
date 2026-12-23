"""Troubleshooting Workbook (docs/src/03-Troubleshooting-Workbook/, S5-3): method, syslog and the 40 tickets without answers.

The tickets come from tickets/<dir>/ticket.md, which gate G47 checks, cut into the parts a printed page needs: the
instructions that every ticket repeats stand once in chapter 1, the hints in a chapter of their own, so that nobody
reads them by accident (D-281). Chapters 2 and 3 come from the templates and from workbook.yml; paths, addresses,
logging levels and section numbers of the other guides are looked up. The solutions belong to document 04 (S5-4).
"""
import re
from collections import OrderedDict

import yaml

import cmdref
import mddoc
import modules
import tickets
from cmdref import cell, code, table

GUIDE = "03-Troubleshooting-Workbook"
BASE = f"docs/src/{GUIDE}"
LAB_GUIDE_BASE = "docs/src/01-Lab-Guide"
LEVEL_CHAPTER = OrderedDict([("L1", 4), ("L2", 5), ("L3", 6)])
HINT_NAMES = ("where to look", "narrow it down", "almost the answer")
PARTS = ("Scope", "Start", "Evidence to collect", "Done when", "Your notes", "Check and restore", "Topics and reading")    # the notes start page 2
FACT_HEAD = ["Level", "Faults", "Time", "Practice", "Manual step"]
NOTES_HEAD = ["Step", "Your notes"]
READ_HEAD = ["Leaf", "Topic of the exam blueprint", "Lab Guide", "Command Reference"]
LOG_HEAD = ["Ticket", "Level", "Time", "Date", "Minutes", "Hints", "Solved", "Repeat on"]
LEAF_HEAD = ["Leaf", "Topic of the exam blueprint", "Tickets"]
SEVERITY_HEAD = ["Level", "IOS keyword", "On SYSLOG1", "Meaning", "Example in this lab", "Reaches SYSLOG1 from"]
SENDER_HEAD = ["Devices", "Facility", "Level (`logging trap`)", "Source address"]
MESSAGE_HEAD = ["Message", "What it tells you", "First command", "Command Reference"]
HEADS = {"log": LOG_HEAD, "leaf": LEAF_HEAD, "severity": SEVERITY_HEAD, "sender": SENDER_HEAD, "message": MESSAGE_HEAD}
SYSLOG_NAMES = ("emerg", "alert", "crit", "err", "warning", "notice", "info", "debug")         # RFC 5424, as rsyslog prints them

# The tickets point to files of the repository; a reader of the book has the other guides instead.
REWRITE = [
    (r" \(`design/feature-support\.md` F\d+(?:, F\d+)*\)", ""),
    (r"`design/ip-plan\.csv`", "Lab Guide chapter {Addressing}"),
    (r"`design/cabling\.csv`", "Lab Guide section {Cabling}"),
    (r"of `docs/IMPORT-AND-BOOT\.md`", "from Lab Guide section {Console logins}"),
    (r"\s+Then read `tickets/solutions/T\d\d\.md`\.", ""),
    (r"in the solution\b", "in document 04"),
    (r"with the solution\b", "with document 04"),
    (r"\((http://[^)\s]+)\)", r"(`\1`)"),               # an address of the lab, not a link
]


class WorkbookError(ValueError):
    pass


class Ticket:
    """One ticket of the registry with the texts of its ticket.md."""

    def __init__(self, book, t, text):
        self.book, self.t, self.id = book, t, t["id"]
        secs = mddoc.sections(text)
        self.symptom, self.scope = (book.rewrite(secs[k]) for k in ("Symptom", "Scope"))
        self.evidence = book.rewrite(secs["Evidence to collect"])
        self.hints = [book.rewrite(" ".join(h.split())) for h in
                      re.findall(r"(?s)<details><summary>Hint \d \([^)]+\)</summary>(.*?)</details>", secs["Hints"])]
        if len(self.hints) != len(HINT_NAMES):
            raise WorkbookError(f"{self.id}: {len(self.hints)} hints, {len(HINT_NAMES)} expected")
        self.sample = t["mode"] == "sample"
        self.automated = bool(t["probes"] or any(t["checks"].values()))
        self.console = any(h["via"] == "console" for h in t["hosts"].values())
        self.work = book.rewrite(self.own_start(secs["Start point"]))
        self.done = book.rewrite(self.own_done(secs["Done when"]))

    def own_start(self, text):
        """What the start of this ticket says beyond the instructions that all tickets share."""
        if self.sample:
            return text
        _, found, rest = text.partition("before you have a fix.")
        if not found:
            raise WorkbookError(f"{self.id}: the start point has no shared instructions")
        paras = [p for p in rest.strip("\n").split("\n\n") if not p.startswith("This ticket changes a host that has only a console:")]
        return "\n\n".join(paras)

    def own_done(self, text):
        if self.sample:
            return text
        head = re.split(r"(?m)^(?:When the users' symptom is gone, run on ANSIBLE1:|This ticket has no automated check:)", text)
        if len(head) != 2:
            raise WorkbookError(f"{self.id}: the acceptance criteria have no shared instructions")
        return head[0].strip("\n")

    # -------------------------------------------------------------- facts
    @property
    def chapter(self):
        return LEVEL_CHAPTER[self.t["level"]]

    @property
    def title(self):
        return f"{self.id} {self.t['title']}"

    @property
    def link(self):
        return f"[{self.id}](#{mddoc.slug(self.title)[:32].strip('-')})"

    @property
    def minutes(self):
        return self.t["timebox"] or self.book.d["minutes"][self.t["level"]]

    @property
    def practice(self):
        """Hands-on, or a reading exercise; the ticket text names the parts of a hands-on ticket that stay SAMPLE."""
        return "Reading, no lab needed" if self.sample else "Hands-on in CML" + (", part SAMPLE" if "SAMPLE" in self.t["practice"] else "")

    # -------------------------------------------------------------- the page
    def start(self):
        if self.sample:
            return self.work
        out = [f"```console\n{self.run('ticket_inject')}\n```"]
        wait = f"Wait for the line `TICKET-INJECT {self.id} DONE` (the play waits {self.t['settle']} seconds for the protocols)."
        if self.console:
            wait += " The play pauses once for a manual step: see section [1.3](#tickets-with-a-manual-step)."
        return "\n\n".join(out + [wait, self.work])

    def run(self, play):
        return f"labadmin@ANSIBLE1:~/lab$ ansible-playbook playbooks/{play}.yml" + ("" if play == "verify_golden" else f" -e ticket={self.id}")

    def check(self):
        if self.sample:
            return "This ticket changes nothing in the lab, so there is nothing to check and nothing to restore."
        back = "\n".join(["```console", self.run("ticket_restore"), self.run("verify_golden"), "```"])
        if not self.automated:
            return ("This ticket has no automated check: the test above, on the host itself, is the proof. Then bring the lab back to golden, "
                    f"solved or not. The second play must end with `VERIFY-GOLDEN PASS`.\n\n{back}")
        return (f"When the problem is gone, run the check. It must end with `TICKET-VERIFY {self.id} PASS`.\n\n```console\n{self.run('ticket_verify')}\n```\n\n"
                f"Then bring the lab back to golden, solved or not. The second play must end with `VERIFY-GOLDEN PASS`.\n\n{back}")

    def notes(self):
        rows = []
        for text, blank in self.book.d["worksheet"]:
            n = self.t["faults"]
            names = [text] if text != "{cause}" else [f"Cause{f' {k}' if n > 1 else ''}: device, wrong value, and the line that proves it"
                                                      for k in range(1, n + 1)]
            rows += [[name, "<br>" * blank] for name in names if not (self.sample and text.startswith("Result"))]
        return "<!-- widths 26 74 -->\n" + table(NOTES_HEAD, rows)

    def reading(self):
        rows = []
        for leaf in self.t["leaf_ids"]:
            rows.append([leaf, cell(self.book.lab.leaf[leaf]["title"]), self.book.modules_of(leaf), self.book.entries_of(leaf)])
        return table(READ_HEAD, rows)

    def md(self):
        t = self.t
        facts = table(FACT_HEAD, [[t["level"], str(t["faults"]), f"{self.minutes} minutes", self.practice, "yes" if self.console else "no"]])
        parts = [self.scope, self.start(), self.evidence, self.done, self.notes(), self.check(), self.reading()]
        return "\n\n".join([f"<!-- pagebreak -->\n## {self.title}", facts, self.symptom]
                           + [("<!-- pagebreak -->\n" if name == "Your notes" else "") + f"#### {name}\n\n{body}" for name, body in zip(PARTS, parts)])


class Workbook:
    def __init__(self, ref, guide_files):
        self.ref, self.lab, self.c = ref, ref.lab, ref.ctx
        self.d = yaml.safe_load((ref.root / "generator" / "templates" / "guides" / GUIDE / "workbook.yml").read_text(encoding="utf-8"))
        blocks = []
        for path in sorted(p for p in guide_files if p.startswith(LAB_GUIDE_BASE) and p.endswith(".md")):
            blocks += mddoc.parse(guide_files[path], path)
        self.guide = {}
        for b in mddoc.number(blocks):
            if b["t"] == "h" and b["num"]:
                self.guide.setdefault(b["title"], b["num"])
        self.modules = [mm["module"] for mm in ref.meta["modules"].values() if not mm["module"].get("capstone")]
        self.tickets = [Ticket(self, t, ref.files[f"tickets/{t['dir']}/ticket.md"])
                        for t in tickets.registry(self.lab, ref.root) if t["status"] == "ready"]
        self.by_id = {t.id: t for t in self.tickets}

    # -------------------------------------------------------------- references to the other guides
    def lg(self, title):
        """Section number of a heading of the Lab Guide."""
        if title not in self.guide:
            raise WorkbookError(f"the Lab Guide has no section {title!r}")
        return self.guide[title]

    def rewrite(self, text):
        for rx, new in REWRITE:
            text = re.sub(rx, re.sub(r"\{([^}]+)\}", lambda m: self.lg(m[1]), new), text)
        return text

    def modules_of(self, leaf):
        return ", ".join(f"{self.lg(m['id'] + ' ' + m['title'])} ({m['id']})" for m in self.modules if leaf in m["leaf_ids"])

    def entries_of(self, leaf):
        return ", ".join(e.num for e in self.ref.entries if leaf in e.leaves)

    def num(self, key):
        if key not in self.ref.bykey:
            raise WorkbookError(f"the Command Reference has no entry {key!r}")
        return self.ref.bykey[key].num

    def text(self, value):
        """Jinja facts and [[key]] = the section number of an entry of the Command Reference."""
        out = self.ref.env.from_string(str(value)).render(w=self, c=self.c)
        return re.sub(r"\[\[([\w-]+)\]\]", lambda m: self.num(m[1]), out).strip()

    # -------------------------------------------------------------- facts of chapters 1 to 3
    def level(self, lv):
        return [t for t in self.tickets if t.t["level"] == lv]

    def level_rows(self):
        rows = []
        for lv, ch in LEVEL_CHAPTER.items():
            ts = self.level(lv)
            mins = sorted({t.minutes for t in ts})
            faults, = {t.t["faults"] for t in ts}
            rows.append([lv, f"{ts[0].id} to {ts[-1].id}", str(len(ts)), str(faults),
                         f"{mins[0]} minutes" if len(mins) == 1 else f"{mins[0]} to {mins[-1]} minutes, given in the ticket", f"[{ch}](#{self.level_anchor(lv)})"])
        return rows

    def level_anchor(self, lv):
        return mddoc.slug(self.d["levels"][lv]["title"])[:32].strip("-")

    def console_ids(self):
        ids = [t.id for t in self.tickets if t.console]
        return ", ".join(ids[:-1]) + " and " + ids[-1]

    def port(self, a, b):
        """Interface of node a on its cable to node b, in full."""
        for link in self.lab.links:
            for x, y in ((link["a"], link["b"]), (link["b"], link["a"])):
                if x[0] == a and y[0] == b:
                    return self.lab.label(self.lab.node[a], x[1])
        raise WorkbookError(f"no cable between {a} and {b}")

    def bundle(self, a, b):
        """Port-channel of node a towards node b."""
        names = {i["channel_group"] for link in self.lab.links for x, y in ((link["a"], link["b"]), (link["b"], link["a"])) if x[0] == a and y[0] == b
                 for i in self.lab.node[a]["interfaces"] if i["slot"] == x[1]}
        if len(names) != 1:
            raise WorkbookError(f"{a} has no single port-channel to {b}: {names}")
        return f"Port-channel{names.pop()}"

    def access(self, a, b):
        """Access VLAN of the port of switch a that connects b."""
        return int(self.c.sub(a, f"interface {self.port(a, b)}", r"switchport access vlan ").split()[-1])

    def net(self, site, vlan):
        """Subnet of a VLAN at a site (net4, gw4)."""
        return self.lab.site_vlan_subnet(site, vlan)

    def fhrp(self, node, ifname):
        return next(r for r in self.c.fhrp([node]) if r["ifname"] == ifname and r["af"] == "IPv4")

    def short(self, ifname):
        """Et0/3 for Ethernet0/3, as `show vlan brief` prints it."""
        return re.sub(r"^Ethernet", "Et", ifname)

    # -------------------------------------------------------------- syslog
    def senders(self):
        """{(facility, trap, source): [devices]} of the finished network, and the devices without a syslog server."""
        groups, silent = OrderedDict(), []
        for n in self.lab.nodes:
            if not self.lab.is_cisco(n) or "syslog" not in n.get("profiles", {}):
                continue
            s = self.c.syslog(n["name"])
            if s.get("host"):
                groups.setdefault((s["facility"], s["trap"], s["source"]), []).append(n["name"])
            else:
                silent.append(n["name"])
        return groups, silent

    def sender_rows(self):
        rows = []
        for (fac, trap, src), devs in sorted(self.senders()[0].items(), key=lambda x: (-int(x[0][0][-1]), x[1])):
            rows.append([", ".join(devs), fac, f"{trap} (0 to {modules.SEVERITIES.index(trap)})", src])
        return rows

    def severity_rows(self):
        groups, _ = self.senders()
        total = sum(map(len, groups.values()))
        rows = []
        for k, (meaning, example) in enumerate(self.d["severity"]):
            devs = [d for (_, trap, _), ds in groups.items() if modules.SEVERITIES.index(trap) >= k for d in ds]
            who = f"all {total} devices" if len(devs) == total else f"{len(devs)} of {total} devices (section [3.3](#what-each-device-sends))" if devs else "no device"
            rows.append([str(k), modules.SEVERITIES[k], SYSLOG_NAMES[k], meaning, example, who])
        return rows

    def message_rows(self):
        rows = []
        for msg, what, cmds, keys in sorted(self.d["messages"], key=lambda r: int(re.search(r"-(\d)-", r[0])[1])):
            rows.append([f"`%{msg}`", self.text(what), self.commands(cmds), ", ".join(self.num(k) for k in keys)])
        return rows

    def layer_rows(self):
        return [[layer, ask, self.commands(cmds), ", ".join(self.num(k) for k in keys)] for layer, ask, cmds, keys in self.d["layers"]]

    def commands(self, cmds):
        """Commands without a prompt, each on its own line; every one needs a syntax row in the Command Reference."""
        for cmd in cmds:
            mode = "exec" if cmd.startswith("show ") else "host"
            if not cmdref.fits(self.ref.rows, cmdref.Use(mode, cmd, None, "", GUIDE)) and \
                    not cmdref.fits(self.ref.rows, cmdref.Use("exec", cmd, None, "", GUIDE)):
                raise WorkbookError(f"`{cmd}` has no syntax row in the Command Reference")
        return "<br>".join(code(c) for c in cmds)

    def rows(self, key):
        return [[self.text(x) for x in r] for r in self.d[key]]

    # -------------------------------------------------------------- hints, log, leaves
    def hint_rows(self, k):
        """Hints of all tickets, sorted by the last digit: the next row is never the next ticket."""
        return [[t.link, cell(t.hints[k])] for t in sorted(self.tickets, key=lambda t: (t.id[2], t.id[1]))]

    def log_rows(self):
        return [[f"{t.link} {t.t['title']}", t.t["level"], str(t.minutes)] + [""] * 5 for t in self.tickets]

    def leaf_rows(self):
        rows = []
        for leaf, x in self.lab.leaf.items():
            links, mods = ", ".join(t.link for t in self.tickets if leaf in t.t["leaf_ids"]), self.modules_of(leaf)
            rows.append([leaf, cell(x["title"]), links or f"none; practise with {'Lab Guide ' + mods if mods else 'the exercise in `ai-ops/`'}"])
        return rows

    def covered(self):
        return sum(1 for leaf in self.lab.leaf if any(leaf in t.t["leaf_ids"] for t in self.tickets))


def sources(ref, guide_files):
    """{repository path: text} of docs/src/03-Troubleshooting-Workbook/; guide_files holds the Lab Guide sources."""
    env, tdir = ref.env, f"guides/{GUIDE}"
    if not (ref.root / "generator" / "templates" / tdir / "guide.yml.j2").is_file():
        return {}
    w = Workbook(ref, guide_files)
    mark = f"<!-- GENERATED by generator/build.py from inventory/lab.yml v{ref.v} (generator/workbook.py) - do not edit. -->\n\n"
    out = {f"{BASE}/guide.yml": modules.tidy_md(env.get_template(f"{tdir}/guide.yml.j2").render(w=w, lab=ref.lab))}

    def add(name, text):
        out[f"{BASE}/{name}.md"] = modules.tidy_md(mark + text)

    def template(name):
        return env.get_template(f"{tdir}/{name}.md.j2").render(w=w, c=w.c, lab=ref.lab, table=table, heads=HEADS)

    for name in ("01-how-to", "02-method", "03-syslog", "07-hints", "08-progress"):
        add(name, template(name))
    for lv, ch in LEVEL_CHAPTER.items():
        info = w.d["levels"][lv]
        rows = [[t.link, cell(t.t["title"]), f"{t.minutes}", ", ".join(t.t["leaf_ids"])] for t in w.level(lv)]
        add(f"{ch:02d}-0-level", f"# {info['title']}\n\n{w.text(info['intro'])}\n\n" + table(["Ticket", "Title", "Minutes", "Blueprint leaves"], rows))
        for t in w.level(lv):
            add(f"{ch:02d}-{t.id}", t.md())
    known = [(u.cmd, name) for name, text in out.items() for u in cmdref.md_uses(text, name, None) if u.cmd not in cmdref.DELIBERATE
             and not cmdref.fits(ref.rows, u)]
    if known:
        raise WorkbookError("commands without a syntax row in the Command Reference: " + "; ".join(f"{c} ({n})" for c, n in known[:10]))
    return out

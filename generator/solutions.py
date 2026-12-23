"""Troubleshooting Solutions (docs/src/04-Troubleshooting-Solutions/, S5-4): the answers of the 40 tickets with their evidence.

The long texts (why it happens, evidence, repair, exam lesson) come from tickets/solutions/Txx.md, which gate G47 checks.
answers.yml adds what a reader needs first: one short cause for each fault, the command that proves it and the line that
shows it. The build stops when such a line is not in the evidence, so every answer has its proof (D-290). The table
"compared with golden" and the lines to see after the repair are computed from the configurations and the ticket checks.
Chapters 4 to 6 have the order of the workbook: ticket T08 is section 4.8 in both books.
"""
import re
import shlex
from collections import OrderedDict

import yaml

import cmdref
import mddoc
import modules
import startstates
import tickets
import workbook
from cmdref import cell, code, table
from workbook import LEVEL_CHAPTER

GUIDE = "04-Troubleshooting-Solutions"
BASE = f"docs/src/{GUIDE}"
PARTS = ("Answer", "Why it happens", "Evidence", "Repair", "Proof that it is gone", "Exam lesson")
FACT_HEAD = ["Level", "Faults", "Time", "Blueprint leaves", "Fault on"]
ANSWER_HEAD = ["Fault", "Cause", "Proof"]
DIFF_HEAD = ["Device", "Place", "Golden", "With the fault"]
CHECK_HEAD = ["Command", "Line to see after the repair", "What it shows"]
LEVEL_HEAD = ["Ticket", "Title", "Faults", "Blueprint leaves"]
ALL_HEAD = ["Ticket", "Cause", "Command that proves it"]
FAMILY_HEAD = ["Kind of fault", "Faults", "Tickets", "The habit that finds it"]
SYMPTOM_HEAD = ["Symptom", "Tickets", "How to tell the causes apart"]
PROOF_HEAD = ["Command", "Faults", "Tickets", "Command Reference"]
HEADS = {"all": ALL_HEAD, "family": FAMILY_HEAD, "symptom": SYMPTOM_HEAD, "proof": PROOF_HEAD}

# The solutions point to files, decisions and notes of the repository; a reader of the book does not have them.
REWRITE = [
    (r" \(`configs/golden/[^`)]+`\)", ""),
    (r" \((?:F\d+|D-\d+)(?:(?:, | and )(?:F\d+|D-\d+))*\)", ""),
    (r", F\d+(?: and F\d+)*\)", ")"),
    (r"\(Expected format(?:, as in M\d\d)?\)", "(documented format)"),
    (r"in the Expected format\b", "in the documented format"),
    (r", Expected format\)", ")"),
    (r"\(Expected\)", "(documented behaviour)"),
    (r"(?<=: )(http://\S+)(?= answers)", r"`\1`"),       # an address of the lab, not a link
]
TOLD_LINE = "| Command | With the fault in place | What it tells you |"        # the evidence table of a solution
CONSOLE_PROMPT = {"ANSIBLE1": "labadmin@ANSIBLE1:~/lab$ "}


class SolutionError(ValueError):
    pass


def squeeze(line):
    """One output line for a table cell: the columns of the device need no width there."""
    return " ".join(line.split())


def common(gold, bad):
    """Children of the golden and of the faulted tree without the lines that both have."""
    left = [x for x in gold if x not in bad]
    right = [x for x in bad if x not in gold]
    return left, right


def differences(gold, bad, path=()):
    """[(path, golden lines, faulted lines)] of two configuration trees. Defaults (`no ...`) are left out, but a port
    without its `no shutdown` is a port that is shut down."""
    left, right = common(gold, bad)
    out, here = [], ([], [])
    for ln, kids in left:
        twin = next((k for x, k in right if x == ln), None)
        if twin is not None:
            out += differences(kids, twin, path + (ln,))
        elif ln == "no shutdown":
            here[0].append(ln)
            here[1].append("shutdown")
        elif not ln.startswith("no "):
            here[0].append(ln)
    names = [x for x, _ in left]
    here[1].extend(ln for ln, _ in right if ln not in names and not ln.startswith("no "))
    return ([(path, *here)] if any(here) else []) + out


class Page:
    """The answer of one ticket."""

    def __init__(self, book, ticket):
        self.book, self.ticket, self.t, self.id = book, ticket, ticket.t, ticket.id
        self.ctx = tickets.TicketContext(book.lab, self.t, book.ref.files, book.ref.root, book.reg)
        secs = {k: book.rewrite(v) for k, v in mddoc.sections(book.ref.files[f"{tickets.SOLUTIONS}/{self.id}.md"]).items()}
        self.why, self.fix, self.lesson = secs["Root cause"], secs["Fix"], secs["Exam lesson"]
        self.a = book.d["answers"].get(self.id)
        if not self.a:
            raise SolutionError(f"{self.id} has no short answer in answers.yml")
        if len(self.a["causes"]) != self.t["faults"]:
            raise SolutionError(f"{self.id}: {len(self.a['causes'])} causes for {self.t['faults']} faults")
        evidence = secs["Evidence"]
        if ticket.sample:                          # a reading exercise: its output stands in the ticket, not in the solution
            evidence = "\n\n".join(p for p in ticket.evidence.split("\n\n") if not p.startswith("Write down:")) + "\n\n" + evidence
        self.used = set()
        self.evidence = self.marked(evidence)
        unused = [x for x in self.a.get("mark", []) if x not in self.used]
        if unused:
            raise SolutionError(f"{self.id}: no evidence line has {unused}")
        self.proofs = [self.proof(x) for x in self.a["causes"]]

    # -------------------------------------------------------------- evidence
    def marked(self, text):
        """The evidence with a mark comment before each output block: the lines that belong to the proof."""
        needles = [x["line"] for x in self.a["causes"] if "line" in x] + self.a.get("mark", [])
        silent = set(self.a.get("plain", [])) | {x["cmd"] for x in self.a["causes"] if "gone" in x}
        self.outputs, self.told, lines, out, cmds, i = [], {}, text.split("\n"), [], [], 0
        while i < len(lines):
            if not lines[i].startswith("```"):
                m = re.match(r"\| `(.+?)` \| (.+?) \| .+ \|$", lines[i].replace("\\|", "\0"))
                if lines[i] == TOLD_LINE:
                    out.append("<!-- widths 35 36 29 -->")
                if m:
                    self.told[m[1].replace("\0", "|")] = m[2].replace("\0", "\\|")
                out.append(lines[i])
                i += 1
                continue
            end = lines.index("```", i + 1)
            kind, body = lines[i][3:], lines[i + 1:end]
            if kind == "console":
                cmds = [x for x in body if x.strip()]
            elif kind == "text":
                hit = [k for k, ln in enumerate(body, 1) if any(x in ln for x in needles)]
                self.used |= {x for x in needles for ln in body if x in ln}
                if not hit and not silent & set(cmds):
                    raise SolutionError(f"{self.id}: no line of the output of {cmds} is marked as proof")
                if hit and len(hit) < len(body):
                    out.append(f"<!-- mark {' '.join(map(str, hit))} -->")
                self.outputs.append((cmds, body))
                cmds = []
            out += lines[i:end + 1]
            i = end + 1
        return "\n".join(out)

    def output(self, cmd):
        return [ln for cmds, body in self.outputs if cmd in cmds for ln in body]

    def proof(self, cause):
        """What the command of a cause shows: the output line, the words of the evidence table, or what is missing."""
        cmd, shown = cause["cmd"], self.output(cause["cmd"])
        if cmd not in self.book.w_commands(self.ticket):
            raise SolutionError(f"{self.id}: `{cmd}` is not in the evidence list of the ticket")
        if "gone" in cause:
            what, words = cause["gone"]
            if not shown or any(what in ln for ln in shown):
                raise SolutionError(f"{self.id}: the output of `{cmd}` must exist and must not have {what!r}")
            return words
        line = next((ln for ln in shown if cause["line"] in ln), None)
        if line:
            return code(squeeze(line))
        if cause["line"] not in self.told.get(cmd, "").replace("`", ""):
            raise SolutionError(f"{self.id}: `{cmd}` does not show {cause['line']!r}")
        return self.told[cmd]

    # -------------------------------------------------------------- tables
    @property
    def devices(self):
        return list(dict.fromkeys(x for c in self.a["causes"] for x in re.findall(r"\*\*([A-Z0-9-]+)\*\*", c["cause"])))

    def answer(self):
        rows = [[str(k), cell(c["cause"]), f"{code(c['cmd'])}<br>{p}"] for k, (c, p) in enumerate(zip(self.a["causes"], self.proofs), 1)]
        return "<!-- widths 8 50 42 -->\n" + table(ANSWER_HEAD, rows)

    def diff_rows(self):
        lab, root = self.book.lab, self.book.ref.root
        rows = []
        for dev in self.t["inject"]:
            gold, bad = (startstates.tree(x) for x in (tickets.golden_text(lab, self.book.ref.files, root, dev),
                                                       tickets.faulted_text(lab, self.book.ref.files, root, self.t, dev)))
            for path, left, right in differences(gold, bad):
                rows.append([dev, "<br>".join(code(x) for x in path) or "global configuration", "<br>".join(map(code, left)) or "no line", "<br>".join(map(code, right)) or "no line"])
        for host, what, gold, bad in self.a.get("hosts", []):
            if host not in self.t["hosts"]:
                raise SolutionError(f"{self.id}: the fault does not change {host}")
            rows.append([host, what, gold, bad])
        missing = set(self.t["hosts"]) - {x[0] for x in self.a.get("hosts", [])} - {"DNS2"}         # DNS2 only copies the zone
        if missing:
            raise SolutionError(f"{self.id}: answers.yml does not say what changes on {sorted(missing)}")
        return rows

    def repair(self):
        rows = self.diff_rows()
        if not rows:
            return self.fix
        return f"The difference between the golden configuration and the faulty one:\n\n{table(DIFF_HEAD, rows)}\n\n{self.fix}"

    def run(self, probe):
        """The probe of the verify play as a command that a reader can type."""
        if "argv" in probe:
            return CONSOLE_PROMPT["ANSIBLE1"] + re.sub(r" -W \d+| \+(?:time|tries)=\d+", "", " ".join(map(shlex.quote, probe["argv"])))
        return f"labadmin@{probe['host']}:~$ {'sudo ' if probe.get('sudo') else ''}{probe['remote']}"

    def check_rows(self):
        rows = []
        for dev, k in self.ctx.all_checks():
            cmd = f"{dev}# {k['cmd']}" if "cmd" in k else self.run(k)
            sample, see = k.get("sample") or "", []
            for w in k.get("want") or []:
                m = re.search(w["re"], sample)
                if m:
                    lo, hi = sample.rfind("\n", 0, m.start() + (len(m[0]) - len(m[0].lstrip()))) + 1, sample.find("\n", max(m.end() - 1, m.start()))
                    see += [code(squeeze(x)) for x in sample[lo:hi if hi >= 0 else None].splitlines() if x.strip()]
                elif sample:
                    raise SolutionError(f"{self.id}: {k['id']}: the sample does not match {w['re']}")
                else:
                    see.append(code(w["what"]))
            what = [w["what"] for w in k.get("want") or []] if sample else [re.sub(r": http://\S+", "", k["text"])]        # the command shows the address
            shows = "; ".join(cell(x) for x in dict.fromkeys(what))
            gone = "".join(f"<br>Must be gone: {cell(w['what'])}" for w in k.get("absent") or [])
            rows.append([code(cmd), "<br>".join(dict.fromkeys(see)), shows + gone])
        return rows

    def gone(self):
        done = self.ticket.done
        if self.ticket.sample:
            return f"This ticket changes nothing in the lab. {done}"
        rows = self.check_rows()
        if not rows:
            return f"No playbook can check this host. The test at its console is the proof:\n\n{done}"
        play = f"`ticket_verify.yml -e ticket={self.id}`"
        if self.ctx.areas:
            areas = ", ".join(re.sub(r"^\d+ ", "", a) for a in self.ctx.areas)
            play += f" repeats the golden checks on {', '.join(self.t['verify']['devices'])} ({areas}). It also"
        return f"First repeat the test of the user. Then run the check: {play} looks for these lines.\n\n<!-- widths 36 38 26 -->\n{table(CHECK_HEAD, rows)}"

    def study(self):
        w = self.book.w
        out = []
        for leaf in self.t["leaf_ids"]:
            mods, refs = w.modules_of(leaf), w.entries_of(leaf)
            where = [f"Lab Guide {mods}" if mods else "", f"Command Reference {refs}" if refs else ""]
            out.append(f"leaf {leaf}: {', '.join(x for x in where if x) or 'exercises in the folder ai-ops'}")
        return f"**Study again.** {'; '.join(out)}.".replace("**Study again.** l", "**Study again.** L")

    def md(self):
        t = self.t
        facts = table(FACT_HEAD, [[t["level"], str(t["faults"]), f"{self.ticket.minutes} minutes", ", ".join(t["leaf_ids"]), ", ".join(self.devices)]])
        body = (self.answer(), self.why, self.evidence, self.repair(), self.gone(), self.lesson + "\n\n" + self.study())
        return "\n\n".join([f"<!-- pagebreak -->\n## {self.ticket.title}", facts] + [f"#### {name}\n\n{text}" for name, text in zip(PARTS, body)])


class Book:
    def __init__(self, ref, guide_files):
        self.ref, self.lab = ref, ref.lab
        self.w = workbook.Workbook(ref, guide_files)
        self.d = yaml.safe_load((ref.root / "generator" / "templates" / "guides" / GUIDE / "answers.yml").read_text(encoding="utf-8"))
        self.reg = tickets.registry(self.lab, ref.root)
        blocks = [b for p in sorted(guide_files) if p.startswith(workbook.BASE) and p.endswith(".md") for b in mddoc.parse(guide_files[p], p)]
        self.numbers = {b["title"]: b["num"] for b in mddoc.number(blocks) if b["t"] == "h" and b["num"]}
        self.pages = [Page(self, t) for t in self.w.tickets]
        self.by_id = {p.id: p for p in self.pages}
        extra = set(self.d["answers"]) - set(self.by_id)
        if extra:
            raise SolutionError(f"answers.yml: no ticket {sorted(extra)}")
        kinds = {c["family"] for p in self.pages for c in p.a["causes"]}
        if kinds != set(self.d["families"]):
            raise SolutionError(f"answers.yml: families {sorted(kinds ^ set(self.d['families']))} are used or described, not both")

    def rewrite(self, text):
        for rx, new in REWRITE:
            text = re.sub(rx, new, text)
        return self.w.rewrite(text)

    def w_commands(self, ticket):
        """The evidence list of a ticket, as the workbook prints it."""
        return [ln.strip() for m in re.finditer(r"(?s)```console\n(.*?)```", ticket.evidence) for ln in m[1].splitlines() if ln.strip()]

    def text(self, value):
        return self.w.text(value)

    # -------------------------------------------------------------- facts of the chapters
    @property
    def faults(self):
        return sum(p.t["faults"] for p in self.pages)

    def level(self, lv):
        return [p for p in self.pages if p.t["level"] == lv]

    def links(self, ids):
        return ", ".join(self.by_id[x].ticket.link for x in ids)

    def level_rows(self):
        return [[lv, f"{ps[0].id} to {ps[-1].id}", str(len(ps)), str(ps[0].t["faults"]), f"[{ch}](#{self.level_anchor(lv)})"]
                for lv, ch in LEVEL_CHAPTER.items() for ps in [self.level(lv)]]

    def level_anchor(self, lv):
        return mddoc.slug(self.d["levels"][lv]["title"])[:32].strip("-")

    def all_rows(self):
        return [[p.ticket.link if not k else "", cell(c["cause"]), code(c["cmd"])] for p in self.pages for k, c in enumerate(p.a["causes"])]

    def family_rows(self):
        rows = []
        for key, info in self.d["families"].items():
            hits = [p.id for p in self.pages for c in p.a["causes"] if c["family"] == key]
            rows.append((len(hits), [f"**{info['title']}**", str(len(hits)), self.links(dict.fromkeys(hits)), cell(info["habit"])]))
        return [r for _, r in sorted(rows, key=lambda x: -x[0])]

    def symptom_rows(self):
        return [[f"**{s}**", self.links(ids), cell(how)] for s, ids, how in self.d["symptoms"]]

    def proof_rows(self):
        """The commands that prove a cause in more than one ticket. A command can stand in several entries of the Command
        Reference: the entry whose leaves fit most of these tickets is named."""
        hits = OrderedDict()
        for p in self.pages:
            for c in p.a["causes"]:
                use = cmdref.md_uses(f"```console\n{c['cmd']}\n```\n", GUIDE, None)[0]
                rows = cmdref.fits(self.ref.rows, use)
                wide = min(rows, key=lambda r: sum(1 for w in r.syntax.text.split() if w[0] != "<")).syntax.text       # `| include <text>`, not `| include option 43`
                hits.setdefault(wide, ([r for r in rows if r.syntax.text == wide], []))[1].append(p)
        out = []
        for name, (rows, pages) in hits.items():
            uniq = list(OrderedDict((p.id, p) for p in pages).values())
            best = max(rows, key=lambda r: sum(1 for p in uniq if set(r.entry.leaves) & set(p.t["leaf_ids"])))       # the first of equal ones
            if len(uniq) > 1:
                out.append((len(pages), name, self.links(p.id for p in uniq), best.entry.num))
        return [[code(name), str(n), links, num] for n, name, links, num in sorted(out, key=lambda x: (-x[0], x[1]))]

    def proof_kinds(self):
        return [[f"**{kind}**", ask, self.w.commands(cmds), ", ".join(self.w.num(k) for k in keys)] for kind, ask, cmds, keys in self.d["proofs"]]

    def ends_rows(self):
        """Both ends of one routed bundle, read from the golden configurations."""
        def facts(dev, bundle, member):
            line = lambda ifname, rx: self.w.c.sub(dev, f"interface {ifname}", rx)      # noqa: E731
            addr, mask = line(bundle, r"ip address \d").split()[-2:]
            return [addr, mask, line(bundle, r"ip ospf \d+ area ").split()[-1], line(bundle, r"ip ospf network ").split()[-1], line(member, r"channel-group ").split()[-1]]
        rules = (("IPv4 address", "Different, but in the same network"), ("Mask", "The same"), ("OSPF area", "The same"), ("OSPF network type", "The same"),
                 ("LACP mode of the members", "At least one end is active"))
        return [[name, a, b, rule] for (name, rule), a, b in zip(rules, facts(*self.d["ends"]["a"]), facts(*self.d["ends"]["b"]))]

    def wb(self, title):
        """Section number of a heading of the workbook."""
        if title not in self.numbers:
            raise SolutionError(f"the workbook has no section {title!r}")
        return self.numbers[title]


def sources(ref, guide_files):
    """{repository path: text} of docs/src/04-Troubleshooting-Solutions/; guide_files holds the Lab Guide sources."""
    env, tdir = ref.env, f"guides/{GUIDE}"
    if not (ref.root / "generator" / "templates" / tdir / "guide.yml.j2").is_file():
        return {}
    b = Book(ref, guide_files)
    mark = f"<!-- GENERATED by generator/build.py from inventory/lab.yml v{ref.v} (generator/solutions.py) - do not edit. -->\n\n"
    out = {f"{BASE}/guide.yml": modules.tidy_md(env.get_template(f"{tdir}/guide.yml.j2").render(b=b, w=b.w, lab=ref.lab))}

    def add(name, text):
        out[f"{BASE}/{name}.md"] = modules.tidy_md(mark + text)

    for name in ("01-how-to", "02-judge", "03-proof", "07-all-answers", "08-patterns"):
        add(name, env.get_template(f"{tdir}/{name}.md.j2").render(b=b, w=b.w, c=b.w.c, lab=ref.lab, table=table, code=code, heads=HEADS))
    for lv, ch in LEVEL_CHAPTER.items():
        info = b.d["levels"][lv]
        rows = [[p.ticket.link, cell(p.t["title"]), str(p.t["faults"]), ", ".join(p.t["leaf_ids"])] for p in b.level(lv)]
        add(f"{ch:02d}-0-level", f"# {info['title']}\n\n{b.text(info['intro'])}\n\n" + table(LEVEL_HEAD, rows))
        for p in b.level(lv):
            add(f"{ch:02d}-{p.id}", p.md())
    unknown = [(u.cmd, name) for name, text in out.items() for u in cmdref.md_uses(text, name, None) if u.cmd not in cmdref.DELIBERATE
               and not cmdref.fits(ref.rows, u)]
    if unknown:
        raise SolutionError("commands without a syntax row in the Command Reference: " + "; ".join(f"{c} ({n})" for c, n in unknown[:10]))
    return out

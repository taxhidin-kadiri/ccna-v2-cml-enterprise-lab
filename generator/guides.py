"""Markdown sources of the guides (docs/src/<guide>/), generated from the inventory and the practice modules (S5-1).

docs/src/01-Lab-Guide/ gets one file per chapter and one per module (D-265). The chapters about the lab come from the
templates in generator/templates/guides/01-Lab-Guide/; a module chapter is assembled from the module documents that
gate G45 already checks (README.md, solution.md, verify.md) plus its goal and common mistakes in modules.yml, so the
guide cannot drift from the modules. generator/docs.py turns the sources into Word and PDF.
"""
import csv
import re

import yaml

import capstone
import cmdref
import figures
import golden
import mddoc
import modules
import startstates

SRC = "docs/src"
LAB_GUIDE = "01-Lab-Guide"
TEMPLATE_DIR = "guides"
SRC_DIRS = (f"{SRC}/{LAB_GUIDE}", cmdref.BASE)          # stale generated files here are deleted by make build (the .png figures stay)
MODULE_SECTIONS = ("Goal", "Devices and links", "Start state", "Tasks", "Success criteria", "Configuration walkthrough",
                   "Verification", "Common mistakes")


class GuideSourceError(ValueError):
    pass


# ------------------------------------------------------------------ reading the module documents
def sections(text):
    """{level-2 heading: body} of a module document, without its title, notice and GENERATED comment."""
    out, name, body, fence = {}, None, [], False
    for line in text.splitlines():
        if line.startswith("```"):
            fence = not fence
        if not fence and line.startswith("## "):
            if name:
                out[name] = "\n".join(body).strip("\n")
            name, body = line[3:].strip(), []
        elif name:
            body.append(line)
    if name:
        out[name] = "\n".join(body).strip("\n")
    return out


def table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + " --- |" * len(head)]
    return "\n".join(out + ["| " + " | ".join(r) + " |" for r in rows])


# The module documents point to each other by file name; in the guide the same content is a section of the chapter.
REWRITE = [
    (r"\(`docs/IMPORT-AND-BOOT\.md`, lab-only credentials\)", "(credentials: section 4.5.1)"),
    (r"`(?:docs/)?IMPORT-AND-BOOT\.md`\s+section\s+(\d+(?:\.\d+)?)", r"section 4.\1"),
    (r"\s*\(how it works, console fallback: `labs/LAB-STATES\.md`\)", ""),
    (r"`labs/LAB-STATES\.md`\s+section\s+(\d+(?:\.\d+)?)", "chapter 5"),
    (r"`labs/LAB-STATES\.md`", "chapter 5"),
    (r"^`verify\.md` sections? (\d+(?:(?:, | and | to )\d+)*)(\.| and the module checks\.)", r"See Verification, \1\2"),
    (r"in `verify\.md`,? sections? ", "in Verification, "),
    (r"\(`verify\.md` sections? ([^)]+)\)", r"(Verification, \1)"),
    (r"`verify\.md` sections? (\d+)", r"Verification \1"),
    (r"(?:the )?`verify\.md`", "the Verification section"),
    (r"the table of the README", "the table under Devices and links"),
    (r"the README table", "the table under Devices and links"),
    (r"\(see README\)", "(see Start state)"),
    (r"matches `solution\.md`", "matches the configuration walkthrough"),
    (r"match `solution\.md`", "match the configuration walkthrough"),
    (r"`solution\.md`", "the configuration walkthrough"),
    (r"\[[^\]]+\]\(\.\./([^)]+)\)", r"`labs/\1`"),      # links between the lab documents: the repository path
    # references to the project's own specification, stages and gates: a reader of the guide does not have them
    (r" \(spec §\d+\)", ""),
    (r", spec §\d+\)", ")"),
    (r" \(Stage \d\)", ""),
    (r" \(G\d\d\)", ""),
    (r"\(G\d\d, ", "("),
    (r" \(gate G\d\d checks it\)", ""),
    (r"; gate G\d\d repeats it\)", ")"),
]


# The capstone README of labs/capstone/ in chapter 11: verify.md and solution.md stay files, the checkpoints are a section.
CAP_REWRITE = [
    (r"`docs/IMPORT-AND-BOOT\.md`\s+section 3 \(import, WAN-EMU1 settings\) and section 4 \(boot in waves\)",
     "section 4.3 (import, WAN-EMU1 settings) and section 4.4 (boot in waves)"),
    (r"\(section 5\.2\)", "(section 4.5.2)"),
    (r"\(`verify\.md`, (Before the clock)\)", r"(`labs/capstone/verify.md`, \1)"),
    (r"\(`verify\.md`, Automated check\)", "(see Score and acceptance)"),
    (r"\(`verify\.md`, Acceptance\)", "(see Score and acceptance)"),
    (r"(phase \d checkpoint) of\s+`verify\.md`", r"\1"),
    (r"this README", "this chapter"),
    (r"the\s+topology excerpt and the scorecard below", "chapters 2 and 3 and the scorecard below"),
    (r"Lines in solution\.md", "Lines"),
    (r"`solution\.md`", "`labs/capstone/solution.md`"),
    (r": the run log below records real\s+runs", ""),
    (r"in the run log", "together"),
    (r"the management address of the Devices table", "the management address of the table under Devices"),
]


def rewrite(text):
    """Apply REWRITE outside code fences."""
    out = []
    for k, part in enumerate(re.split(r"(?ms)(^```.*?^```$)", text)):
        if k % 2 == 0:
            for rx, new in REWRITE:
                part = re.sub(rx, new, part, flags=re.M)
        out.append(part)
    return "".join(out)


def shift(text, by):
    """Headings of a section body one or more levels down."""
    out, fence = [], False
    for line in text.splitlines():
        if line.startswith("```"):
            fence = not fence
        if not fence and re.match(r"^#+ ", line):
            line = "#" * by + line
        out.append(line)
    return "\n".join(out)


# ------------------------------------------------------------------ configuration walkthrough
def split_reasons(body):
    """(commands without the `! reason` lines, [(command, reason)]) of one ios block."""
    cmds, why, reason = [], [], None
    for line in body:
        s = line.strip()
        if s.startswith("! "):
            reason = s[2:]
            continue
        cmds.append(line)
        if reason:
            why.append((s, reason))
        reason = None
    return cmds, why


def walkthrough(text, seen):
    """ios blocks as clean commands to type, each followed by a table that explains the commands the module has not
    explained yet; seen = {(command, reason)} of the module."""
    def block(m):
        cmds, why = split_reasons(m[1].splitlines())
        rows = []
        for cmd, reason in why:
            if reason.startswith("Enter ") or (cmd, reason) in seen:
                continue
            seen.add((cmd, reason))
            rows.append([f"`{cmd}`".replace("|", "\\|"), reason.replace("|", "\\|")])
        out = "```ios\n" + "\n".join(cmds) + "\n```"
        return out + ("\n\n" + table(["Command", "What it does here"], rows) if rows else "")

    return re.sub(r"(?ms)^```ios\n(.*?)\n```$", block, text)


# ------------------------------------------------------------------ one module
DEVICE_HEAD = ["Device", "Platform", "Role", "Start state", "Login after module_start", "SSH path from ANSIBLE1"]
LINK_HEAD = ["Link", "Device", "Interface", "Address", "Peer", "Peer interface", "Peer address", "Purpose"]


def compact(body):
    """Device and link tables of a README with fewer, joined columns (a printed page is narrow); other tables stay."""
    def one(m):
        rows = [[c.strip() for c in re.split(r"(?<!\\)\|", ln.strip()[1:-1])] for ln in m[0].strip().splitlines()]
        head, rows = rows[0], rows[2:]
        if head == DEVICE_HEAD:
            return table(["Device", "Platform and role", "Start state", "Login after `module_start`"],
                         [[r[0], f"{r[1]}, {r[2]}", r[3], r[4] + ("" if r[5] == "kept" else f"; SSH {r[5]}")] for r in rows]) + "\n"
        if head == LINK_HEAD:
            return table(["Link", "From", "Address or profile", "To", "Address or profile", "Purpose"],
                         [[r[0], f"{r[1]} {r[2]}", port(r[3]), f"{r[4]} {r[5]}", port(r[6]), r[7]] for r in rows]) + "\n"
        return m[0]

    return re.sub(r"(?m)(?:^\|.*\|$\n?)+", one, body + "\n").strip("\n")


def port(text):
    """`switchport (pp-uplink)` -> `pp-uplink`: the profile says enough in a narrow table."""
    m = re.fullmatch(r"switchport \((pp-[\w-]+)\)", text)
    return m[1] if m else text


def start_text(body, mid):
    """Start state without the run instructions every README repeats (they are in chapter 5)."""
    head, _, _ = body.partition("On the ANSIBLE1 console as the lab user:")
    run = (f"```console\nlabadmin@ANSIBLE1:~/lab$ ansible-playbook playbooks/module_start.yml -e module={mid}\n```\n\n"
           "The module starts when the playbook prints `MODULE-START PASS`.")
    if head == body:
        raise GuideSourceError(f"{mid}: no run instructions in the Start state section")
    return head.strip("\n") + "\n\n" + run


def check_rows(c):
    out = []
    for dev, checks in c.checks.items():
        for k in checks:
            what = "; ".join([w["what"] for w in k["want"]] + [f"not: {w['what']}" for w in k.get("absent") or []])
            out.append([k["id"], f"{k['text']}", f"`{dev}# {k['cmd']}`".replace("|", "\\|"), what.replace("|", "\\|")])
    return out


def verification(text, c):
    secs = sections(text)
    out = []
    for name, body in secs.items():
        if name.startswith("Automated check"):
            continue
        out.append(f"#### {name}\n\n{body}")
    mid = c.m["id"]
    runs = []
    if c.areas:
        runs.append(f"the golden checks of the areas {', '.join(c.areas)}")
    if c.probes:
        runs.append(f"the ANSIBLE1 probes of {', '.join(c.probes)}")
    runs.append("the module checks in the table")
    auto = ["#### Automated check", f"```console\nlabadmin@ANSIBLE1:~/lab$ ansible-playbook playbooks/module_verify.yml -e module={mid}\n```",
            f"It runs {' and '.join([', '.join(runs[:-1]), runs[-1]]) if len(runs) > 1 else runs[0]}. The report ends with "
            f"`MODULE-VERIFY {mid} PASS` or `FAIL`."]
    rows = check_rows(c)
    if rows:
        auto.append(table(["Check", "Proves", "Command", "Looks for"], rows))
    return "\n\n".join(out + auto)


def notes_text(env, c, value):
    return " ".join(env.from_string(value).render(c=c).split())


def module_chapter(env, c, docs, note):
    """Markdown of one module: the eight sections of MODULE_SECTIONS."""
    m = c.m
    readme, sol = sections(docs["README.md"]), sections(docs["solution.md"])
    seen = set()
    walk = "\n\n".join(f"#### {name}\n\n{walkthrough(body, seen)}" for name, body in sol.items())
    mistakes = [[notes_text(env, c, row[k]).replace("|", "\\|") for k in ("mistake", "see", "fix")] for row in note["mistakes"]]
    leaf_rows = [[x["id"], x["title"]] for x in c.leaves]
    parts = {
        "Goal": notes_text(env, c, note["goal"]) + "\n\n" + table(["Blueprint leaf", "Topic"], leaf_rows),
        "Devices and links": shift(compact(readme["Devices"]) + "\n\n" + compact(readme["Topology excerpt"]), 1),
        "Start state": shift(start_text(readme["Start state"], m["id"]), 1),
        "Tasks": readme["Tasks"],
        "Success criteria": readme["Success criteria"],
        "Configuration walkthrough": "> **Try first.** Work through the tasks before you read on: this section gives the answers.\n\n" + walk,
        "Verification": verification(docs["verify.md"], c),
        "Common mistakes": table(["Mistake", "What you see", "How to find it and fix it"], mistakes),
    }
    out = [f"<!-- pagebreak -->\n## {m['id']} {m['title']}"]
    out += [f"### {name}\n\n{parts[name]}" for name in MODULE_SECTIONS]
    return rewrite("\n\n".join(out))


# ------------------------------------------------------------------ chapters
def boot_chapter(text):
    """docs/IMPORT-AND-BOOT.md as chapter 4: its section N becomes 4.N, command blocks become console blocks."""
    body = text[text.index("\n## "):]
    body = re.sub(r"(?m)^(#+) \d+(?:\.\d+)*\.? ", r"\1 ", body)
    out, prompt = [], re.compile(r"^((?:labadmin@)?[A-Za-z][\w-]*(?::[~/][^#$]*)?(?:\([\w-]+\))?[#$] )")
    for part in re.split(r"(?ms)(^```text\n.*?^```$)", body):
        if part.startswith("```text"):
            lines = part.splitlines()[1:-1]
            if all(prompt.match(ln) for ln in lines):
                part = "```console\n" + "\n".join(lines) + "\n```"
        else:
            part = re.sub(r"\bsections? (\d+(?:\.\d+)?)\b", r"section 4.\1", part)
            part = re.sub(r"(?m)^SAMPLE:$", "SAMPLE (not captured from a device), key lines:", part)
        out.append(part)
    return rewrite("".join(out).strip("\n"))


def coverage(root):
    with open(root / "design" / "coverage-matrix.csv", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


class GuideContext:
    """Facts for the chapter templates."""

    def __init__(self, lab, root, files, meta, mctx, lld):
        self.lab, self.root, self.files, self.meta = lab, root, files, meta
        self.v = lab.meta["inventory_version"]
        self.lld = lld
        self.states = startstates.doc_context(lab, meta)
        self.cov = coverage(root)
        self.domains = {}
        for r in self.cov:
            self.domains.setdefault(r["leaf_id"][0], r["domain"])
        self.mctx = mctx
        self.modules = [c.m for c in mctx.values() if not c.m.get("capstone")]
        self.cap = next(c for c in mctx.values() if c.m.get("capstone"))
        self.cap_secs = sections(files[f"labs/{self.cap.m['dir']}/README.md"])
        self.links = len(lab.links)

    def domain_modules(self, d):
        return [m for m in self.modules if m["leaf_ids"][0][0] == d]

    def anchor(self, m):
        return mddoc.slug(f"{m['id']} {m['title']}")[:32].strip("-")

    # -------------------------------------------------------------- facts for the tables of chapters 2 and 3
    def site_nodes(self, site):
        """Node names of a site, numbered series shortened: PC1 to PC4."""
        names, out = [n["name"] for n in self.lab.nodes if n["site"] == site], []
        for name in names:
            stem, num = re.match(r"^(.*?)(\d*)$", name).groups()
            if out and num and out[-1][0] == stem and out[-1][2] == int(num) - 1:
                out[-1][2] = int(num)
            else:
                out.append([stem, num and int(num), num and int(num)])
        return ", ".join(f"{s}{a}" if a == b else f"{s}{a}, {s}{b}" if b == a + 1 else f"{s}{a} to {s}{b}" for s, a, b in out)

    @staticmethod
    def function(node):
        """Task of a node for a reader of the guide: without the planning notes of the inventory."""
        return node["function"].replace("Reserved slot: ", "").replace("|", "\\|")

    def cabling(self):
        lab, rows = self.lab, []
        for k, link in enumerate(lab.links, start=1):
            (a, sa), (b, sb) = link["a"], link["b"]
            rows.append({"id": f"L{k:02d}", "a": f"{a} {lab.label(lab.node[a], sa)}", "b": f"{b} {lab.label(lab.node[b], sb)}",
                         "purpose": link["purpose"]})
        return rows

    def sub(self, sid):
        return self.lab.subnet[sid]

    def vip(self, sid):
        return self.sub(sid).gw4

    def lans(self):
        return [s for s in self.lab.subnets if s.gw4 and s.site != "INTERNET"]

    def transits(self):
        return [s for s in self.lab.subnets if s.site == "INFRA" and s.id != "lo"]

    def publics(self):
        return [s for s in self.lab.subnets if s.site == "INTERNET" and "Loopback0" not in s.purpose]

    def addr(self, name, ifname=None):
        for i in self.lab.l3_interfaces(self.lab.node[name]):
            if i.ipv4 is not None and i.kind != "oob" and ifname in (None, i.name):
                return str(i.ipv4.ip)
        raise KeyError(f"{name}: no IPv4 address on {ifname or 'any interface'}")

    def mgmt(self):
        """Loopback0, or the management SVI of a layer 2 switch and WLC1."""
        rows = []
        for n in self.lab.nodes:
            if not self.lab.is_cisco(n) or n["platform"] == "wireless-ap":
                continue
            ifs = [i for i in self.lab.l3_interfaces(n) if i.ipv4 is not None]
            i = next((x for x in ifs if x.kind == "loopback"), None) or next(x for x in ifs if x.name.lower().startswith("vlan"))
            rows.append({"node": n["name"], "ifname": i.name, "v4": str(i.ipv4), "v6": str(i.ipv6) if i.ipv6 is not None else "-",
                         "rid": (n.get("ospf") or {}).get("router_id", "-")})
        return rows

    def relay_vlans(self, server):
        ids = [r["ifname"][4:] for r in self.lld["relays"] if r["node"] == "CORE1" and r["helper"] == server]
        return ", ".join(ids[:-1]) + " and " + ids[-1]

    def static_hosts(self):
        """Hosts and servers with a fixed IPv4 address, their gateway and their internal DNS name."""
        names = {}
        for z in self.lab.data["dns"]["internal"]["zones"]:
            for r in z["records"]:
                if r.get("a"):
                    names.setdefault(r["a"], f"{r['name']}.{z['name']}")
        rows = []
        for n in self.lab.nodes:
            if self.lab.is_cisco(n):
                continue
            for i in self.lab.l3_interfaces(n):
                if i.ipv4 is not None and i.kind != "oob":
                    ip, vm = str(i.ipv4.ip), re.match(r"vm\d+", i.name)
                    rows.append({"node": f"{vm[0]} on {n['name']}" if vm else n["name"], "v4": str(i.ipv4),
                                 "gw": str(i.gw4 or (vm and self.lab.subnet_of(ip).gw4) or "-"),
                                 "name": f"`{names[ip]}`" if ip in names else "-"})
        return rows

    def md(self, text):
        return str(text).replace("|", "\\|")

    # -------------------------------------------------------------- chapters 11 (capstone) and 12 (coverage)
    def capstone(self, name):
        """A section of the capstone README with the references of chapter 11 instead of file names."""
        text = self.cap_secs[name]
        for rx, new in CAP_REWRITE:
            text = re.sub(rx, new, text)
        return shift(rewrite(text), 1)

    def leaf_modules(self, leaves):
        """Links to the modules that teach any of the leaves, in module order."""
        return ", ".join(f"[{m['id']}](#{self.anchor(m)})" for m in self.modules if set(m["leaf_ids"]) & set(leaves))

    def score_rows(self):
        return [{"id": it["id"], "phase": it["phase"], "points": it["points"], "checks": len(it["checks"]),
                 "text": it["text"], "modules": self.leaf_modules(it["leaves"])} for it in self.cap.score]

    def checkpoint(self, phase):
        """The commands of a phase checkpoint, each once, with the devices to run it on."""
        rows = {}
        for dev, checks in self.cap.phase_checks(phase).items():
            for k in checks:
                if "@RUN@" in k["cmd"]:         # the marker message module_verify sends itself to test syslog
                    continue
                devs = rows.setdefault(k["cmd"], [])
                if dev not in devs:
                    devs.append(dev)
        return [{"cmd": cmd, "devices": ", ".join(d)} for cmd, d in sorted(rows.items(), key=lambda x: (-len(x[1]), x[0]))]

    def solution_lines(self):
        return sum(sum(d["lines"].values()) for d in self.cap.device_rows())

    def coverage_rows(self, domain):
        """Blueprint leaves of a domain: module links, then tickets, captures, Ansible and AI-Ops exercises."""
        data, rows = self.lab.data, []
        for r in self.cov:
            if r["leaf_id"][0] != domain:
                continue
            leaf = r["leaf_id"]
            more = r["ticket_themes"].split()
            for items in (data["captures"], data["automation"]["exercises"], [data["aiops"]["exercise"]]):
                more += [x["id"] for x in items if leaf in x["leaves"]]
            mods = self.leaf_modules([leaf])
            rows.append({"leaf": leaf, "title": r["title"], "sample": "SAMPLE" in r["practice_mode"],
                         "module": mods or "`ai-ops/`", "more": " ".join(more) or "-"})
        return rows


def lab_guide(lab, env, root, files, meta, lld):
    """{repo path: text} of docs/src/01-Lab-Guide/."""
    tdir = root / "generator" / "templates" / TEMPLATE_DIR / LAB_GUIDE
    if not (tdir / "guide.yml.j2").is_file():
        return {}
    notes = yaml.safe_load((tdir / "modules.yml").read_text(encoding="utf-8"))
    mctx = {}
    for mid, mm in meta["modules"].items():
        cls = capstone.CapstoneContext if mm["module"].get("capstone") else modules.ModuleContext
        mctx[mid] = cls(lab, mm["module"], meta, files, root)
    ctx = GuideContext(lab, root, files, meta, mctx, lld)
    base = f"{SRC}/{LAB_GUIDE}"
    mark = f"<!-- GENERATED by generator/build.py from inventory/lab.yml v{ctx.v} (generator/guides.py) - do not edit. -->\n\n"
    out = {}

    def add(name, text):
        out[f"{base}/{name}"] = modules.tidy_md(mark + text)

    out[f"{base}/guide.yml"] = modules.tidy_md(env.get_template(f"{TEMPLATE_DIR}/{LAB_GUIDE}/guide.yml.j2").render(g=ctx))
    for tpl in sorted(tdir.glob("[0-9]*.md.j2")):
        text = env.get_template(f"{TEMPLATE_DIR}/{LAB_GUIDE}/{tpl.name}").render(g=ctx)
        if "{BOOT}" in text:
            text = text.replace("{BOOT}", boot_chapter(files[golden.BOOT_DOC]))
        add(tpl.name[:-3], text)
    for d, name in ctx.domains.items():
        mods = ctx.domain_modules(d)
        ch = 5 + int(d)
        add(f"{ch:02d}-0-domain-{d}.md", env.get_template(f"{TEMPLATE_DIR}/{LAB_GUIDE}/domain.md.j2").render(g=ctx, d=d, name=name, mods=mods))
        for m in mods:
            docs = {doc: files[f"labs/{m['dir']}/{doc}"] for doc in modules.DOCS}
            if m["id"] not in notes:
                raise GuideSourceError(f"{m['id']} has no goal and common mistakes in modules.yml")
            add(f"{ch:02d}-{m['dir']}.md", module_chapter(env, mctx[m["id"]], docs, notes[m["id"]]))
    figs = yaml.safe_load((tdir / "figures.yml").read_text(encoding="utf-8"))
    for name, spec in figs.items():
        out[f"{base}/figures/{name}.svg"] = figures.draw(lab, name.replace("-", " "), spec)
    return out


def guide_docs(lab, env, root, files, meta, lld):
    """{repo path: text} of every guide source; the S5-3 to S5-5 guides join here."""
    return {**lab_guide(lab, env, root, files, meta, lld), **cmdref.sources(lab, env, root, files, meta)}

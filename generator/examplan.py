"""Exam Map and Study Plan (docs/src/05-Exam-Map-and-Study-Plan/, S5-5): exam map, study plan, readiness checklist,
client commands, wireless principles, IPsec and the AI-Ops drills.

The map, the plan and the drills are computed from the registries (modules, tickets, captures, automation, aiops), so an
exercise that is added to the lab appears in the book or stops the build. People write plan.yml (the exam date and the
minutes), readiness.yml (one statement and one proof for each leaf) and the chapters of the template folder.

The exam date is the only value the reader gives (D-298). Without it the book has the ordered steps, a pace table and
week plans; with it the same steps are spread over the study days until the day before the exam.
"""
import datetime as dt
import math
import re
from collections import OrderedDict
from dataclasses import dataclass, field

import yaml

import aiops
import automation
import captures
import cmdref
import figures
import mddoc
import modules
import workbook
from cmdref import cell, table

GUIDE = "05-Exam-Map-and-Study-Plan"
BASE = f"docs/src/{GUIDE}"
TEMPLATE = f"guides/{GUIDE}"
CHAPTERS = ("01-about", "02-exam-map", "03-study-plan", "04-readiness", "05-clients", "06-wireless", "07-ipsec", "08-ai-ops", "09-answers", "10-sources")
MAP_HEAD = ["Leaf", "Topic", "Learn: Lab Guide", "Look up: Command Reference", "Practise"]
STEP_HEAD = ["No", "Work", "Leaves", "Minutes", "Done"]
CALENDAR_HEAD = ["Week", "Date", "Steps", "Work", "Minutes", "Done"]
READY_HEAD = ["Leaf", "I can ...", "Proof, without notes", "1st", "2nd"]
PACE_HEAD = ["Weeks until the exam", "3 days a week", "4 days a week", "5 days a week", "6 days a week"]
CUT_HEAD = ["Order", "What", "How to shorten it", "You save"]
HEADS = {"map": MAP_HEAD, "step": STEP_HEAD, "calendar": CALENDAR_HEAD, "ready": READY_HEAD, "pace": PACE_HEAD, "cut": CUT_HEAD}
KINDS = ("setup", "module", "capture", "ticket", "ansible", "read", "drill", "exercise", "capstone", "review", "again", "repeat")

# The AI-Ops pages of the repository link to each other; a reader of the book gets the name of the file or the section.
REWRITE = [
    (r"\[sanitize\.py\]\(sanitize\.py\)", "`sanitize.py`"),
    (r"\(?\[(?:drill|review) ([PR]\d\d)\]\([a-z-]+\.md\)\)?", r"(\1)"),
    (r" \(\[source 1\]\(#sources\)\)", ""),
    (r"the loop in section 4\b", "the loop in `ai-ops/agentic-ai.md`"),
]


class PlanError(ValueError):
    pass


@dataclass
class Step:
    kind: str
    ids: list
    text: str
    minutes: int
    leaves: list = field(default_factory=list)
    no: int = 0


def partition(minutes, days):
    """Spread the ordered minutes over at most `days` days: [number of steps of each day]. The order stays; the sum of the
    squared day totals is minimal, so no day is much longer than the others."""
    n, days = len(minutes), min(days, len(minutes))
    total = [0]
    for m in minutes:
        total.append(total[-1] + m)
    best = [[math.inf] * (n + 1) for _ in range(days + 1)]
    cut = [[0] * (n + 1) for _ in range(days + 1)]
    best[0][0] = 0
    for d in range(1, days + 1):
        for i in range(d, n - (days - d) + 1):
            for j in range(d - 1, i):
                v = best[d - 1][j] + (total[i] - total[j]) ** 2
                if v < best[d][i]:
                    best[d][i], cut[d][i] = v, j
    out, i = [], n
    for d in range(days, 0, -1):
        out.append(i - cut[d][i])
        i = cut[d][i]
    return out[::-1]


def human(day):
    """15 March 2027, without the locale of the machine."""
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class ExamPlan:
    GUIDE = GUIDE

    def __init__(self, ref, guide_files):
        self.ref, self.lab, self.c = ref, ref.lab, ref.ctx
        self.w = workbook.Workbook(ref, guide_files)
        tdir = ref.root / "generator" / "templates" / "guides" / GUIDE
        self.d, self.ready, self.concepts = (yaml.safe_load((tdir / f"{n}.yml").read_text(encoding="utf-8")) for n in ("plan", "readiness", "concepts"))
        if list(self.ready) != list(self.lab.leaf):
            raise PlanError("readiness.yml needs exactly the 52 leaf IDs, in the order of the blueprint")
        self.captures = [c for c in captures.registry(self.lab) if c["status"] == "ready"]
        self.ansible = [e for e in automation.registry(self.lab)["exercises"] if e["status"] == "ready"]
        self.reg = aiops.registry(self.lab)
        self.ai = aiops.AiopsContext(self.lab, ref.env, ref.files, ref.root, self.reg)
        self.prompts = aiops.drills(ref.env, ref.root, "prompt-drills", self.ai)
        self.reviews = aiops.drills(ref.env, ref.root, "output-reviews", self.ai)
        self.capstone, = (m for m in self.lab.data["modules"] if m.get("capstone"))
        self.domain = OrderedDict((int(float(d["id"])), d) for d in self.lab.bp["domains"])
        self.steps = self.make_steps()
        self.calendar = self.schedule(self.exam) if self.exam else None

    # -------------------------------------------------------------- helpers of the templates
    @property
    def exam(self):
        day = self.d["exam_date"]
        if day is None:
            return None
        if not isinstance(day, dt.date):
            raise PlanError(f"plan.yml: exam_date {day!r} is not a date: write YYYY-MM-DD without quotes")
        if day < self.d["first_exam_day"]:
            raise PlanError(f"plan.yml: exam_date {day} is before {self.d['first_exam_day']}, the first day of the v2.0 exam")
        return day

    @property
    def total(self):
        return sum(s.minutes for s in self.steps)

    @staticmethod
    def human(day):
        return human(day)

    @staticmethod
    def weekday(day):
        return day.strftime("%A")

    @staticmethod
    def hours(minutes):
        return round(minutes / 60)

    def text(self, value):
        """Jinja facts and [[key]] = the section number of an entry of the Command Reference."""
        out = self.ref.env.from_string(str(value)).render(x=self, w=self.w, c=self.c)
        return re.sub(r"\[\[([\w-]+)\]\]", lambda m: self.w.num(m[1]), out).strip()

    def leaves_of(self, domain):
        return [k for k in self.lab.leaf if k.split(".")[0] == str(domain)]

    # -------------------------------------------------------------- the exam map
    def practise(self, leaf):
        """IDs of the exercises that name a leaf, in the order of the plan."""
        ids = [t.id for t in self.w.tickets if leaf in t.t["leaf_ids"]] + [c["id"] for c in self.captures if leaf in c["leaves"]]
        ids += [e["id"] for e in self.ansible if leaf in e["leaves"]]
        if leaf in self.reg["exercise"]["leaves"]:
            ids.append(self.reg["exercise"]["id"])
        if leaf == "5.2":
            ids.append(f"P01 to P{self.reg['prompts']:02d}")
        if leaf in ("5.1", "5.2"):
            ids.append(f"R01 to R{self.reg['reviews']:02d}")
        if leaf in self.capstone_leaves():
            ids.append("CAP")
        return ids

    def capstone_leaves(self):
        out = []
        for s in self.capstone["capstone"]["score"]:
            out += [leaf for leaf in s["leaves"] if leaf not in out]
        return out

    def map_rows(self, domain):
        rows = []
        for leaf in self.leaves_of(domain):
            learn = [self.w.modules_of(leaf)] if self.w.modules_of(leaf) else []
            chap = self.own_chapter(leaf)
            if chap:
                learn.append(f"chapter [{chap[0]}](#{chap[1]}) here")
            rows.append([leaf, cell(self.lab.leaf[leaf]["title"]), "<br>".join(learn), self.w.entries_of(leaf) or "none", ", ".join(self.practise(leaf)) or "in the module"])
        return rows

    def own_chapter(self, leaf):
        """(number, anchor) of the chapter of this book that explains a leaf."""
        return {"1.5": (6, "wireless-principles"), "1.6": (5, "client-troubleshooting"), "4.5": (7, "ipsec-vpns"),
                "5.1": (8, "ai-in-network-operations"), "5.2": (8, "ai-in-network-operations")}.get(".".join(leaf.split(".")[:2]))

    def domain_rows(self):
        """Weight of each domain in the exam beside its share of the exercises."""
        rows, spent = [], {k: 0.0 for k in self.domain}
        for s in self.steps:
            doms = [int(x.split(".")[0]) for x in s.leaves]
            for k in doms:
                spent[k] += s.minutes / len(doms)
        for k, d in self.domain.items():
            ls = self.leaves_of(k)
            tick = sum(1 for t in self.w.tickets if set(t.t["leaf_ids"]) & set(ls))
            rows.append([f"{k}. {d['title']}", f"{d['weight']} %", str(len(ls)), str(len([m for m in self.w.modules if set(m["leaf_ids"]) & set(ls)])), str(tick),
                         f"{100 * spent[k] / sum(spent.values()):.0f} %"])
        return rows

    def verb_rows(self):
        """The verbs of the exam topics with their leaves; plan.yml says what each verb asks for."""
        groups = OrderedDict()
        for k, x in self.lab.leaf.items():
            groups.setdefault(x["verb"].capitalize(), []).append(k)
        if set(groups) != set(self.d["verbs"]):
            raise PlanError(f"plan.yml: verbs must be {sorted(groups)}")
        return [[f"**{v}**", str(len(groups[v])), self.text(self.d["verbs"][v][0]).rstrip("."), self.text(self.d["verbs"][v][1]).rstrip("."), " ".join(groups[v])] for v in self.d["verbs"]]

    def hands_on(self):
        """Leaf items whose verb needs a device."""
        return sum(1 for v in self.lab.leaf.values() if v["verb"] not in ("describe", "select"))

    # -------------------------------------------------------------- the steps of the plan
    def ticket_minutes(self, t):
        return t.minutes + self.d["minutes"]["ticket"]

    def ticket_steps(self, ts, size):
        out = []
        for k in range(0, len(ts), size):
            part = ts[k:k + size]
            leaves = sorted({x for t in part for x in t.t["leaf_ids"]}, key=list(self.lab.leaf).index)
            out.append(Step("ticket", [t.id for t in part], "Ticket" + ("s" if len(part) > 1 else "") + " " + " and ".join(f"{t.id}" for t in part) + ": "
                            + "; ".join(t.t["title"] for t in part), sum(map(self.ticket_minutes, part)), leaves))
        return out

    def make_steps(self):
        m, out = self.d["minutes"], []
        x01, size = self.reg["exercise"], self.d["tickets_per_step"]
        out.append(Step("setup", ["SETUP"], f"Import and boot the lab, first-boot tasks, `verify_golden.yml` (Lab Guide chapter {self.w.lg('Import and boot')})", m["setup"]))
        last = {}                                               # leaf -> index of the last module that teaches it
        for k, mod in enumerate(self.w.modules):
            last.update({leaf: k for leaf in mod["leaf_ids"]})
        late = {x01["ticket"]}                                  # X01 solves its ticket, so the plan does not list it twice
        ready_after = lambda leaves: max(last.get(x, -1) for x in leaves)      # noqa: E731
        for k, mod in enumerate(self.w.modules):
            chap = self.d["chapters"].get(mod["id"])
            tasks = len(re.findall(r"(?m)^\d+\. \*\*", mddoc.sections(self.ref.files[f"labs/{mod['dir']}/README.md"])["Tasks"]))
            minutes = m["module"]["read"] + m["module"]["task"] * tasks + m["module"]["check"] + (m["chapter"] if chap else 0)
            out.append(Step("module", [mod["id"]], f"Module {mod['id']} {mod['title']} (Lab Guide {self.w.lg(mod['id'] + ' ' + mod['title'])})"
                            + (f", with chapter {chap} of this book" if chap else ""), minutes, list(mod["leaf_ids"])))
            out += [Step("capture", [c["id"]], f"Capture {c['id']} {c['title']}", m["capture"], list(c["leaves"]))
                    for c in self.captures if ready_after(c["leaves"]) == k]
            out += self.ticket_steps([t for t in self.w.level("L1") if t.id not in late and ready_after(t.t["leaf_ids"]) == k], size)
            dom = int(mod["leaf_ids"][0].split(".")[0])
            nxt = self.w.modules[k + 1] if k + 1 < len(self.w.modules) else None
            if nxt is None:
                out += self.ai_steps(m, x01)
            if nxt is None or int(nxt["leaf_ids"][0].split(".")[0]) != dom:
                out += self.second_pass(dom)
                out.append(Step("repeat", [f"READY{dom}"], f"Readiness checklist, domain {dom}; repeat every topic below 2 points", m["readiness"], self.leaves_of(dom)))
        out += self.ticket_steps(self.w.level("L2"), size)
        out.append(Step("review", [r["id"] for r in self.reviews], f"Reviews R01 to R{len(self.reviews):02d}: check the answer of an assistant (section 8.4)", m["reviews"], ["5.1", "5.2"]))
        out.append(Step("repeat", ["REPEAT1"], "Second attempt: the tickets that needed the third hint, or more time than planned", m["repeat"]))
        out += self.second_pass("mixed")
        cap = self.capstone["capstone"]
        for p in cap["phases"]:
            leaves = [x for s in cap["score"] if s["phase"] == p["id"] for x in s["leaves"]]
            out.append(Step("capstone", [f"CAP{p['id']}"], f"Capstone phase {p['id']}: {p['name']} (Lab Guide chapter {self.w.lg('Capstone: rebuild the company network')})"
                            + (", after the import of the base lab" if p["id"] == 1 else ""), p["time_box"] + (m["capstone_start"] if p["id"] == 1 else 0),
                            sorted(set(leaves), key=list(self.lab.leaf).index)))
        out += self.ticket_steps(self.w.level("L3"), 1)
        out.append(Step("repeat", ["REPEAT2"], "Second attempt: tickets of your two weakest domains", m["repeat"]))
        out.append(Step("repeat", ["FINAL"], "Complete readiness checklist, second column; read the Command Reference sections of every topic below 2 points", m["final"]))
        for n, s in enumerate(out, start=1):
            s.no = n
        return out

    def second_pass(self, at):
        out = []
        for x in self.d["second_pass"]:
            if x["at"] == at:
                leaves = [leaf for mod in self.w.modules if mod["id"] in x["modules"] for leaf in mod["leaf_ids"]]
                out.append(Step("again", [x["id"]], f"Second pass of {' and '.join(x['modules'])}: start state again, tasks only, without the walkthrough", x["minutes"], leaves))
        return out

    def ai_steps(self, m, x01):
        out = [Step("ansible", [e["id"]], f"Ansible {e['id']} {e['title']}", e["minutes"], list(e["leaves"])) for e in self.ansible]
        out.append(Step("read", ["AGENTIC"], "Agentic AI and prompts (sections 8.1 and 8.2)", m["agentic"], ["5.1"]))
        out.append(Step("drill", [p["id"] for p in self.prompts], f"Prompt drills P01 to P{len(self.prompts):02d} (section 8.3)", m["prompts"], ["5.2"]))
        out.append(Step("exercise", [x01["id"], x01["ticket"]], f"Exercise {x01['id']} {x01['title']}, with ticket {x01['ticket']}", x01["minutes"], list(x01["leaves"])))
        return out

    def step_rows(self, steps=None):
        return [[str(s.no), cell(s.text), " ".join(self.short_leaves(s.leaves)) or {"SETUP": "none", "FINAL": "all"}.get(s.ids[0], "your choice"), str(s.minutes), ""] for s in (steps or self.steps)]

    def short_leaves(self, leaves):
        """1.5.a 1.5.b 1.5.c 1.5.d -> 1.5.a-d; a whole domain -> its number and 'all'."""
        for k in self.domain:
            if leaves == self.leaves_of(k):
                return [f"domain {k}"]
        groups = OrderedDict()
        for x in leaves:
            head, _, letter = x.rpartition(".")
            groups.setdefault(head if letter.isalpha() else x, []).append(letter if letter.isalpha() else "")
        out = []
        for head, letters in groups.items():
            run = "".join(letters)
            if len(run) > 2 and run in "abcdefg":
                out.append(f"{head}.{run[0]}-{run[-1]}")
            else:
                out += [f"{head}.{x}" if x else head for x in letters]
        return out

    def parts(self):
        """[(title, steps)]: the steps in the parts of chapter 3."""
        out, part = [], []
        for s in self.steps:
            part.append(s)
            if s.kind == "repeat" and s.ids[0].startswith("READY"):
                dom = int(s.ids[0][5:])
                out.append((f"Part {dom}: {self.domain[dom]['title']}", part))
                part = []
        out.append(("Part 6: Mixed practice and capstone", part))
        return out

    def step_no(self, key):
        return next(s.no for s in self.steps if key in s.ids)

    # -------------------------------------------------------------- pace, week plans, calendar
    def pace_rows(self):
        rows = []
        for weeks in self.d["pace_weeks"]:
            cells = []
            for days in (3, 4, 5, 6):
                per = 10 * math.ceil(self.total / (weeks * days) / 10)
                cells.append(f"{per} minutes" if per <= self.d["day_limit"] else f"{per} minutes (too much)")
            rows.append([str(weeks)] + cells)
        return rows

    def week_plan_rows(self):
        plans = [partition([s.minutes for s in self.steps], n) for n in self.d["week_plans"]]
        rows = []
        for k in range(max(self.d["week_plans"])):
            cells = []
            for plan in plans:
                if k >= len(plan):
                    cells.append("")
                    continue
                first = sum(plan[:k])
                part = self.steps[first:first + plan[k]]
                cells.append(f"{part[0].no} to {part[-1].no}<br>{self.hours(sum(s.minutes for s in part))} hours")
            rows.append([str(k + 1)] + cells)
        return rows

    def week_heads(self):
        return [f"{n} weeks" for n in self.d["week_plans"]]

    def saved(self, cut):
        """Minutes of the steps that a row of section 3.7 leaves out."""
        steps = [s for s in self.steps if set(s.ids) & set(cut["drop"])]
        if sorted(i for s in steps for i in s.ids) != sorted(cut["drop"]):
            raise PlanError(f"plan.yml: cut {cut['what']!r} names something that is not a step of its own")
        return sum(s.minutes for s in steps)

    def cut_rows(self):
        return [[str(n), x["what"], cell(x["how"]), f"{self.saved(x)} minutes"] for n, x in enumerate(self.d["cut"], start=1)]

    def cut_total(self):
        return sum(map(self.saved, self.d["cut"]))

    def fact_rows(self):
        return [[a, b] for a, b in self.d["facts"]]

    def study_days(self, start, end, per_week):
        """The study days from start to end (both included)."""
        days, day = [], start
        while day <= end:
            if day.weekday() in self.d["week_days"][per_week]:
                days.append(day)
            day += dt.timedelta(days=1)
        return days

    def schedule(self, exam):
        """{start, per_week, days: [(date, [steps])], average, longest}: the steps on the study days until two days before the exam."""
        start = max(self.d["edition"] + dt.timedelta(days=1), exam - dt.timedelta(weeks=self.d["longest_weeks"]))
        end = exam - dt.timedelta(days=2)
        for per_week in sorted(self.d["week_days"]):
            days = self.study_days(start, end, per_week)
            if self.total / len(days) <= self.d["day_goal"]:
                break
        counts, k, out = partition([s.minutes for s in self.steps], len(days)), 0, []
        for day, n in zip(days, counts):
            out.append((day, self.steps[k:k + n]))
            k += n
        sums = [sum(s.minutes for s in ss) for _, ss in out]
        return {"start": start, "per_week": per_week, "days": out, "average": round(self.total / len(out)), "longest": max(sums)}

    def calendar_rows(self):
        first = self.calendar["days"][0][0]
        monday, rows, week = first - dt.timedelta(days=first.weekday()), [], None
        for day, steps in self.calendar["days"]:
            n = (day - monday).days // 7 + 1
            nos = f"{steps[0].no}" + (f" to {steps[-1].no}" if len(steps) > 1 else "")
            rows.append([str(n) if n != week else "", f"{WEEKDAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1][:3]}", nos, "<br>".join(self.brief(s) for s in steps),
                         str(sum(s.minutes for s in steps)), ""])
            week = n
        eve = self.exam - dt.timedelta(days=1)
        rows.append(["", f"{WEEKDAYS[eve.weekday()]} {eve.day} {MONTHS[eve.month - 1][:3]}", "", "Light review, then rest (section [3.8](#the-last-week))", str(self.d["minutes"]["last_day"]), ""])
        rows.append(["", f"**{WEEKDAYS[self.exam.weekday()]} {self.exam.day} {MONTHS[self.exam.month - 1][:3]}**", "", "**Exam** (section [3.9](#the-exam-day))", "120", ""])
        return rows

    def brief(self, step):
        """A step in a few words, for the calendar."""
        if step.kind == "ticket":
            return "Ticket" + ("s " if len(step.ids) > 1 else " ") + " and ".join(step.ids)
        text = re.sub(r" \((?:Lab Guide|section)[^)]*\)|, with chapter \d of this book|, after the import of the base lab", "", step.text)
        return cell({"SETUP": "Import and boot the lab", "FINAL": "Complete readiness checklist"}.get(step.ids[0], re.split(r"[;:] ", text)[0] if step.kind in ("repeat", "review", "again") else text))

    # -------------------------------------------------------------- readiness checklist
    def ready_rows(self, domain):
        return [[leaf, cell(self.text(self.ready[leaf][0])), self.text(self.ready[leaf][1]), "", ""] for leaf in self.leaves_of(domain)]

    def result_rows(self):
        rows, total = [], 0
        for k, d in self.domain.items():
            points = 2 * len(self.leaves_of(k))
            total += points
            rows.append([f"{k}. {d['title']}", f"{d['weight']} %", str(points), str(math.ceil(0.8 * points)), "", ""])
        return rows + [["**All**", "100 %", str(total), str(math.ceil(0.8 * total)), "", ""]]

    @staticmethod
    def blank_rows(rows, cols):
        return [[str(n)] + [""] * (cols - 1) for n in range(1, rows + 1)]

    # -------------------------------------------------------------- clients, wireless, IPsec (concepts.yml)
    def rows(self, chapter, key):
        """A table of concepts.yml; | in a cell separates several commands."""
        return [[re.sub(r"`\|`", "`<br>`", self.text(v)) for v in r] for r in self.concepts[chapter][key]]

    def ladder_rows(self):
        return [[str(n)] + r for n, r in enumerate(self.rows("clients", "ladder"), start=1)]

    def wlan(self, ssid):
        """A WLAN of the inventory: the controller's or one of the standalone access point."""
        data = self.lab.data["wireless"]
        return next(x for x in data["wlans"] + data["standalone"] if x["ssid"] == ssid)

    def wlan_rows(self):
        data = self.lab.data["wireless"]
        rows = []
        for x in data["wlans"] + data["standalone"]:
            sec = x["security"]
            auth = "802.1X with EAP" if "802.1X" in sec else "SAE" if "SAE" in sec else "PSK"
            radio = f"{x['band']}, channel {x['channel']}" if "band" in x else "set by WLC1"
            rows.append([f"`{x['ssid']}`", sec, auth, str(x["vlan"]), ", ".join(x.get("aps", [x.get("ap")])), radio])
        return rows

    def host_in(self, vlan, host):
        """An address of a headquarters VLAN."""
        return str(self.w.net("HQ", vlan).net4.network_address + host)

    @staticmethod
    def mw(dbm):
        """Milliwatts of a power in dBm, rounded as people say it."""
        return f"{10 ** (dbm / 10):.3g}"

    @staticmethod
    def dbm(mw):
        return f"{10 * math.log10(mw):.0f}"

    def power_rows(self):
        return [[f"{p} dBm", f"{self.mw(p)} mW"] for p in (0, 3, 10, 14, 17, 20, 23)]

    def loss_rows(self):
        """Free-space path loss in dB: 20 log10(m) + 20 log10(MHz) - 27.55."""
        fspl = lambda m, mhz: f"{20 * math.log10(m) + 20 * math.log10(mhz) - 27.55:.0f} dB"      # noqa: E731
        return [[f"{m} m"] + [fspl(m, f) for f in (figures.centre24(6), 5000 + 5 * 36, 5950 + 5 * 37)] for m in (1, 10, 20, 40)]

    def crypto(self, what):
        """One value of the IPsec configuration of SOHO1, as the golden configuration has it."""
        ts = next(iter(self.c.lines("SOHO1", r"crypto ipsec transform-set "))).split()
        prop = next(iter(self.c.lines("SOHO1", r"crypto ikev2 proposal ")))
        if what in ("ipsec", "hmac", "mode"):
            return {"ipsec": " ".join(ts[4:-1]), "hmac": ts[-1], "mode": self.c.sub("SOHO1", " ".join(ts), "mode ")}[what]
        if what == "auth":
            return self.c.sub("SOHO1", next(iter(self.c.lines("SOHO1", r"crypto ikev2 profile "))), "authentication remote ")
        return self.c.sub("SOHO1", prop, f"{what} ")

    centre24 = staticmethod(figures.centre24)

    def tunnel_rows(self):
        """Both ends of the lab tunnel, from the golden configurations."""
        cols = []
        for dev in ("SOHO1", "EDGE2"):
            get = lambda rx: self.c.sub(dev, "interface Tunnel0", rx).split()[-1]      # noqa: B023, E731
            cols.append([self.c.ip4(dev, get("tunnel source ")), get("tunnel destination "), self.c.pfx4(dev, "Tunnel0"),
                         "<br>".join(r["prefix"] for r in self.c.routes(dev) if r["nh"] == "Tunnel0")])
        for rx in (r"crypto ikev2 proposal ", r"crypto ipsec transform-set "):
            if self.c.lines("SOHO1", rx) != self.c.lines("EDGE2", rx):
                raise PlanError("SOHO1 and EDGE2 no longer have the same IPsec proposal: correct tunnel_rows()")
        names = ("Outer address of this router", "Outer address of the peer", "Address of Tunnel0", "Networks behind the tunnel")
        rows = [[name, f"`{a}`" if "<br>" not in a else a, b if "<br>" in b else f"`{b}`"] for name, a, b in zip(names, *cols)]
        ike = ", ".join(f"`{self.crypto(k)}`" for k in ("encryption", "integrity", "group"))
        esp = ", ".join(f"`{self.crypto(k)}`" for k in ("ipsec", "hmac", "mode"))
        return rows + [["IKEv2 proposal", ike, "the same"], ["Transform set", esp, "the same"]]

    def questions(self, chapter):
        return [{k: self.text(v) for k, v in q.items()} for q in self.concepts[chapter]["questions"]]

    def answer_list(self, chapter):
        return [[str(n), q["a"]] for n, q in enumerate(self.questions(chapter), start=1)]

    def cases(self):
        return [{k: self.text(v) for k, v in q.items()} for q in self.concepts["clients"]["cases"]]

    # -------------------------------------------------------------- AI-Ops pages of the repository
    def rewrite(self, text):
        for rx, new in REWRITE:
            text = re.sub(rx, new, text)
        if re.search(r"\]\([^#h]", text):
            raise PlanError(f"an AI-Ops page links to a file: {re.search(r'.{20}][(][^#h].{20}', text)[0]!r}")
        return text

    def agentic(self, number):
        """The text of a section of ai-ops/agentic-ai.md, without its number."""
        for title, body in mddoc.sections(self.ref.files["ai-ops/agentic-ai.md"]).items():
            if title.startswith(f"{number}. "):
                return self.rewrite(body.strip("\n"))
        raise PlanError(f"ai-ops/agentic-ai.md has no section {number}")

    def policy_rows(self):
        return [[p["class"], p["data"], p["rule"]] for p in self.reg["policy"]]

    def component_rows(self):
        return [[f"**{k['title']}**", k["asks"]] for k in self.reg["components"]]

    def drill_rows(self):
        rows = []
        for k in self.reg["components"]:
            ids = [p["id"] for p in self.prompts if p["component"] == k["id"]]
            rows.append([k["title"], f"{ids[0]} to {ids[-1]}", f"___ of {len(ids)}", f"___ of {len(ids)}"])
        return rows

    def review_tickets(self):
        return ", ".join(f"{r['id']} {r['ticket']}" for r in self.reviews)

    @staticmethod
    def oneline(text):
        return " ".join(text.split())

    def claim_rows(self, r):
        return [[str(n), cell(cl["text"]), "", ""] for n, cl in enumerate(r["claims"], start=1)]

    def verdict_rows(self, r):
        return [[str(n), f"**{cl['verdict']}**", cell(cl["why"]) + (f" Proof: `{cl['proof']}`" if cl.get("proof") else "")] for n, cl in enumerate(r["claims"], start=1)]

    @staticmethod
    def fix_lines(r):
        return "\n".join(r["fix"]["lines"])

    def short_form(self):
        return mddoc.sections(self.ref.files["ai-ops/output-reviews.md"])["A short form for every AI answer"].strip("\n")

    def option_rows(self, p):
        return [[k, cell(p["options"][k])] for k in "ABCD"]

    def answer_rows(self, p):
        return [[f"**{k}**" if k == p["answer"] else k, ("Best. " if k == p["answer"] else "") + cell(p["why"][k])] for k in "ABCD"]


def sources(ref, guide_files):
    """{repository path: text} of docs/src/05-Exam-Map-and-Study-Plan/; guide_files holds the Lab Guide sources."""
    env, tdir = ref.env, TEMPLATE
    if not (ref.root / "generator" / "templates" / tdir / "guide.yml.j2").is_file():
        return {}
    x = ExamPlan(ref, guide_files)
    mark = f"<!-- GENERATED by generator/build.py from inventory/lab.yml v{ref.v} (generator/examplan.py) - do not edit. -->\n\n"
    render = lambda name: env.get_template(f"{tdir}/{name}.j2").render(x=x, w=x.w, c=x.c, lab=ref.lab, table=table, heads=HEADS)      # noqa: E731
    out = {f"{BASE}/guide.yml": modules.tidy_md(render("guide.yml"))}
    for name in CHAPTERS:
        out[f"{BASE}/{name}.md"] = modules.tidy_md(mark + re.sub(r"\[\[([\w-]+)\]\]", lambda m: x.w.num(m[1]), render(f"{name}.md")))
    for name, draw in figures.CONCEPTS.items():
        out[f"{BASE}/figures/{name}.svg"] = draw(x.c)
    unknown = [(u.cmd, name) for name, text in out.items() if name.endswith(".md") for u in cmdref.md_uses(text, name, None)
               if u.cmd not in cmdref.DELIBERATE and not cmdref.fits(ref.rows, u)]
    for name in CHAPTERS[:7]:                                   # commands without a prompt; the drills of chapter 8 also show wrong ones on purpose
        for span in re.findall(r"`(show [^`]+)`", out[f"{BASE}/{name}.md"]):
            if not cmdref.fits(ref.rows, cmdref.Use("exec", span.replace("\\|", "|"), None, "", name)):
                unknown.append((span, name))
    if unknown:
        raise PlanError("commands without a syntax row in the Command Reference: " + "; ".join(f"{c} ({n})" for c, n in unknown[:10]))
    return out

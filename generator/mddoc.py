"""Markdown subset of the guides (docs/src/<guide>/*.md) -> document model for the Word renderer (S5-1, D-264).

One parser serves the renderer (generator/docs.py -> generator/word/render.js) and the gates (G52, G53), so the
gates read the guide exactly as Word shows it. A construct outside the subset raises GuideError: nothing is
dropped silently.

Subset:
  # / ## / ### / ####   headings (# starts a chapter = a new Word section; levels 1-3 are numbered)
  paragraphs            joined source lines
  - item / 1. item      lists, one nested level (indent of the parent text), continuation lines indented
  | a | b |             tables with a header row; `---:` right-aligns a column; `\\|` is a literal pipe
  ```ios|console|text   configuration, device or host commands, SAMPLE output
  > **Note.** text      callout (first bold word = kind: Note, Important, Try first)
  > **From:** sender    a mail (S5-3, the ticket symptoms): header lines `**Name:** ...`, numbered items and
                        paragraphs stay separate paragraphs
  ![caption](file.png)  figure
  <!-- pagebreak -->    the next heading starts a new page; other comments are ignored
  <!-- widths 1 3 -->   shares of the text width for the columns of the next table, for forms with empty cells (S5-3)
  <!-- mark 2 5 -->     lines of the next code block that stand out: the proof in a SAMPLE output (S5-4)
  <!-- unnumbered -->   the chapter that starts at the next # heading carries no numbers (a front chapter, S5-2)
Inline: **bold**, *italic*, `code`, [text](url or #anchor), <https://...>, <br> (line break inside a table cell).
"""
import re

KINDS = ("Note", "Important", "Try first")
MAIL = "Mail"
FENCES = ("ios", "console", "text")
TEXT_WIDTH = 9638          # A4, 2 cm side margins, in DXA (1/1440 inch)
CELL_MARGIN = 85


class GuideError(ValueError):
    pass


INLINE_RE = re.compile(
    r"(?P<code>`+)(?P<codetext>.+?)(?P=code)(?!`)"
    r"|\*\*(?P<bold>.+?)\*\*"
    r"|(?<![\w*])\*(?P<ital>[^*\s](?:[^*]*[^*\s])?)\*(?![\w*])"
    r"|\[(?P<ltext>[^\]]+)\]\((?P<href>[^)\s]+)\)"
    r"|<(?P<url>https?://[^>\s]+)>"
    r"|(?P<br><br>)"
    r"|(?P<bare>https?://[^\s)|]*[^\s)|.,;:])")


def runs(text, **fmt):
    """Inline Markdown -> [{s, b?, i?, c?, href?, br?}]; a br run is a line break and has no text."""
    out, pos = [], 0

    def add(s, **extra):
        if s:
            r = {"s": s, **fmt, **extra}
            if out and not out[-1].get("br") and {k: v for k, v in out[-1].items() if k != "s"} == {k: v for k, v in r.items() if k != "s"}:
                out[-1]["s"] += s
            else:
                out.append(r)

    for m in INLINE_RE.finditer(text):
        add(text[pos:m.start()])
        if m["code"]:
            add(m["codetext"].strip() if len(m["code"]) > 1 else m["codetext"], c=1)
        elif m["bold"]:
            out += runs(m["bold"], **{**fmt, "b": 1})
        elif m["ital"]:
            out += runs(m["ital"], **{**fmt, "i": 1})
        elif m["ltext"]:
            out += runs(m["ltext"], **{**fmt, "href": m["href"]})
        elif m["br"]:
            out.append({"s": "", "br": 1})
        else:
            url = m["url"] or m["bare"]
            add(url, href=url)
        pos = m.end()
    add(text[pos:])
    return out


def plain(rs):
    return "".join(r["s"] for r in rs)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def split_row(line):
    cells = re.split(r"(?<!\\)\|", line.strip().strip("|") if not line.strip().endswith("\\|") else line.strip()[1:])
    return [c.strip().replace("\\|", "|") for c in cells]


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


LIST_RE = re.compile(r"^(?P<pad> *)(?P<mark>[-*]|\d+\.) +(?P<text>.*)$")


def parse(text, name="guide"):
    """[block] of one Markdown document. Blocks: h, p, li, lic, table, code, note, img."""
    out, para, page, bare, shares, marks = [], [], False, False, None, None
    lines = text.splitlines()
    i, listid, last_num, li_indent = 0, 0, {}, []

    def flush():
        if para:
            out.append({"t": "p", "runs": runs(" ".join(x.strip() for x in para))})
            para.clear()

    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if s.startswith("```"):
            flush()
            kind = s[3:].strip()
            if kind not in FENCES:
                raise GuideError(f"{name}:{i + 1}: code fence {kind or '(none)'!r}: use {', '.join(FENCES)}")
            body, i = [], i + 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i].rstrip())
                i += 1
            if i == len(lines):
                raise GuideError(f"{name}: unclosed code fence")
            out.append({"t": "code", "kind": kind, "lines": body})
            if marks:
                if marks[-1] > len(body) or marks != sorted(set(marks)) or not marks[0]:
                    raise GuideError(f"{name}:{i}: marks {marks} for a block of {len(body)} lines")
                out[-1]["marks"], marks = marks, None
            i += 1
            continue
        if s.startswith("<!--"):
            flush()
            m = re.fullmatch(r"<!-- widths((?: \d+)+) -->", s)
            if m:
                shares = [int(x) for x in m[1].split()]
                if not next((x for x in lines[i + 1:] if x.strip()), "").strip().startswith("|"):
                    raise GuideError(f"{name}:{i + 1}: a widths comment stands directly before a table")
            m = re.fullmatch(r"<!-- mark((?: \d+)+) -->", s)
            if m:
                marks = [int(x) for x in m[1].split()]
                if not (lines[i + 1:] or [""])[0].strip().startswith("```"):
                    raise GuideError(f"{name}:{i + 1}: a mark comment stands directly before a code block")
            while "-->" not in lines[i]:
                i += 1
            if "pagebreak" in s:
                page = True
            if "unnumbered" in s:
                bare = True
            i += 1
            continue
        if not s:
            flush()
            i += 1
            continue
        m = re.match(r"^(#{1,6}) +(.*)$", line)
        if m:
            flush()
            if len(m[1]) > 4:
                raise GuideError(f"{name}:{i + 1}: heading level {len(m[1])}")
            out.append({"t": "h", "level": len(m[1]), "runs": runs(m[2].strip()), "page": page})
            if bare:
                if len(m[1]) > 1:
                    raise GuideError(f"{name}:{i + 1}: only a chapter can be unnumbered")
                out[-1]["bare"] = True
            page, bare, last_num, li_indent = False, False, {}, []
            i += 1
            continue
        if s.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(split_row(lines[i]))
                i += 1
            if len(rows) < 3 or not all(re.fullmatch(r":?-{3,}:?", c) for c in rows[1]):
                raise GuideError(f"{name}:{i}: a table needs a header row, a separator row and a body: {rows[0]}")
            n = len(rows[0])
            if any(len(r) != n for r in rows):
                raise GuideError(f"{name}:{i}: table rows with different column counts under {rows[0]}")
            out.append(table(rows[0], rows[2:], ["r" if c.endswith(":") else "l" for c in rows[1]]))
            if shares:
                try:
                    out[-1]["cols"] = share_widths(out[-1]["head"], out[-1]["rows"], shares)
                except GuideError as exc:
                    raise GuideError(f"{name}:{i}: {exc}") from exc
                shares = None
            continue
        if s.startswith(">"):
            flush()
            paras, cur, mail = [], [], bool(re.match(r"^> ?\*\*From:\*\* \S", s))
            while i < len(lines) and lines[i].strip().startswith(">"):
                t = lines[i].strip()[1:].strip()
                if mail and cur and re.match(r"\*\*[A-Z][a-z]+:\*\* |\d+\. ", t):
                    paras.append(" ".join(cur))
                    cur = []
                if t:
                    cur.append(t)
                elif cur:
                    paras.append(" ".join(cur))
                    cur = []
                i += 1
            if cur:
                paras.append(" ".join(cur))
            if mail:
                out.append({"t": "note", "kind": MAIL, "paras": [runs(p) for p in paras]})
                continue
            m = re.match(r"^\*\*(" + "|".join(KINDS) + r")\.\*\* ", paras[0])
            if not m:
                raise GuideError(f"{name}:{i}: a callout starts with **Note.**, **Important.**, **Try first.** or **From:** (a mail)")
            out.append({"t": "note", "kind": m[1], "paras": [runs(p) for p in paras]})
            continue
        m = re.match(r"^!\[(?P<cap>[^\]]+)\]\((?P<src>[^)]+)\)$", s)
        if m:
            flush()
            out.append({"t": "img", "src": m["src"], "caption": m["cap"]})
            i += 1
            continue
        m = LIST_RE.match(line)
        if m and (not para or len(m["pad"]) >= 2 or m["mark"] in "-*" or m["mark"] == "1."):
            flush()
            pad = len(m["pad"])
            while li_indent and pad < li_indent[-1][0]:
                li_indent.pop()
            if not li_indent or pad >= li_indent[-1][1]:
                li_indent.append((pad, pad + len(m["mark"]) + 1))
            level = len(li_indent) - 1
            if level > 1:
                raise GuideError(f"{name}:{i + 1}: lists have at most two levels")
            ordered = m["mark"][0].isdigit()
            item = [m["text"]]
            i += 1
            while i < len(lines) and lines[i].strip() and not LIST_RE.match(lines[i]) and \
                    not re.match(r"^\s*(```|\||#|>|<!--|!\[)", lines[i]):
                item.append(lines[i].strip())
                i += 1
            block = {"t": "li", "level": level, "ordered": ordered, "runs": runs(" ".join(item))}
            if ordered:
                num = int(m["mark"][:-1])
                prev = last_num.get(level)
                if num == 1 or prev is None or prev[1] != num - 1:
                    if num != 1:
                        raise GuideError(f"{name}:{i}: numbered item {num} does not continue a list")
                    listid += 1
                    last_num[level] = (listid, 1)
                else:
                    last_num[level] = (prev[0], num)
                block.update(list=last_num[level][0], num=num)
            if level == 0:
                last_num.pop(1, None)
            out.append(block)
            continue
        if not line.startswith("  "):
            li_indent = []
        elif not para and li_indent and out and out[-1]["t"] in ("li", "lic", "code"):
            body = []
            while i < len(lines) and lines[i].strip() and not re.match(r"^\s*(```|\||#|>|<!--|!\[)", lines[i]) \
                    and not LIST_RE.match(lines[i]):
                body.append(lines[i].strip())
                i += 1
            out.append({"t": "lic", "level": len(li_indent) - 1, "runs": runs(" ".join(body))})
            continue
        para.append(line)
        i += 1
    flush()
    return out


# ------------------------------------------------------------------ table column widths
def text_units(rs, mono=1.0):
    """Approximate width of runs in em units: Calibri average per character class, Consolas 0.55. With line breaks,
    the width of the longest line."""
    total, best = 0.0, 0.0
    for r in rs:
        if r.get("br"):
            total, best = 0.0, max(best, total)
        for ch in r["s"]:
            if r.get("c"):
                total += 0.55 * mono
            elif ch in "ilj.,;:'|!()[]I ":
                total += 0.27
            elif ch in "mwMW@%":
                total += 0.86
            elif ch.isupper():
                total += 0.60
            else:
                total += 0.50
        if r.get("b"):
            total += 0.02 * len(r["s"])
    return max(best, total)


BREAK_RE = re.compile(r"(?<=[ \-])")     # Word breaks a line after a space or a hyphen


def longest_word(rs):
    """Width of the longest part that Word cannot break (runs of one word stay together)."""
    best = cur = 0.0
    for r in rs:
        if r.get("br"):
            best, cur = max(best, cur), 0.0
        parts = BREAK_RE.split(r["s"])
        for k, part in enumerate(parts):
            cur += text_units([{**r, "s": part.rstrip(" ")}])
            if k < len(parts) - 1:
                best, cur = max(best, cur), 0.0
    return max(best, cur)


TABLE_PT = 9.5


def table(head, body, align):
    heads = [runs(c, b=1) for c in head]
    rows = [[runs(c) for c in r] for r in body]
    return {"t": "table", "head": heads, "rows": rows, "align": align, "cols": col_widths(heads, rows)}


def share_widths(heads, rows, shares, width=TEXT_WIDTH):
    """Fixed column shares (`<!-- widths ... -->`); a column must hold its longest unbreakable word."""
    if len(shares) != len(heads):
        raise GuideError(f"{len(shares)} widths for {len(heads)} columns")
    cols = [width * x // sum(shares) for x in shares]
    cols[-1] += width - sum(cols)
    for k, c in enumerate(cols):
        need = max(longest_word(r[k]) for r in [heads] + rows) * TABLE_PT * 20 * 1.03 + 2 * CELL_MARGIN
        if need > c:
            raise GuideError(f"column {k + 1} ({plain(heads[k])}) is too narrow: {c} for a word of {int(need)}")
    return cols


def col_widths(heads, rows, width=TEXT_WIDTH):
    """HTML-like automatic layout: every column gets its longest unbreakable word, the rest is shared by how much
    text each column holds. The widths sum to the text width."""
    em = TABLE_PT * 20
    pad = 2 * CELL_MARGIN + 30
    n = len(heads)
    lo = [max(longest_word(r[k]) for r in [heads] + rows) * em * 1.03 + pad for k in range(n)]
    hi = [max(text_units(r[k]) for r in [heads] + rows) * em * 1.03 + pad for k in range(n)]
    if sum(hi) <= width:
        # everything fits on one line: widen all columns in proportion, long texts more
        extra = width - sum(hi)
        cols = [h + extra * h / sum(hi) for h in hi]
    elif sum(lo) >= width:
        cols = [x * width / sum(lo) for x in lo]
    else:
        need = [max(h - x, 1) ** 0.7 for h, x in zip(hi, lo)]
        spare = width - sum(lo)
        cols = [x + spare * q / sum(need) for x, q in zip(lo, need)]
        for _ in range(4):          # no column wider than its text needs
            over = [k for k in range(n) if cols[k] > hi[k]]
            if not over:
                break
            free = sum(cols[k] - hi[k] for k in over)
            for k in over:
                cols[k] = hi[k]
            rest = [k for k in range(n) if cols[k] < hi[k]]
            if not rest:
                break
            share = sum(hi[k] - cols[k] for k in rest)
            for k in rest:
                cols[k] += free * (hi[k] - cols[k]) / share
    out = [int(c) for c in cols]
    out[out.index(max(out))] += width - sum(out)
    return out


# ------------------------------------------------------------------ whole guide
def number(blocks):
    """Add number, anchor and title to every heading (levels 1-3 numbered, as the Word heading styles do; the
    headings of an unnumbered chapter get an empty number)."""
    cnt, seen, bare = [0, 0, 0], {}, False
    for b in blocks:
        if b["t"] != "h":
            continue
        b["title"] = plain(b["runs"])
        lv = b["level"]
        if lv == 1:
            bare = b.get("bare", False)
        if lv <= 3 and not bare:
            cnt[lv - 1] += 1
            for k in range(lv, 3):
                cnt[k] = 0
            b["num"] = ".".join(str(x) for x in cnt[:lv])
            if "0" in b["num"].split("."):
                raise GuideError(f"heading {b['title']!r} skips a level")
        else:
            b["num"] = ""
        a = slug(b["title"])[:32].strip("-") or "h"
        seen[a] = seen.get(a, 0) + 1
        b["id"] = a if seen[a] == 1 else f"{a}-{seen[a]}"
    return blocks


def check_links(blocks):
    """Internal links must point to a heading; returns the problems."""
    ids = {b["id"] for b in blocks if b["t"] == "h"}
    probs = []
    for r in all_runs(blocks):
        h = r.get("href", "")
        if h.startswith("#") and h[1:] not in ids:
            probs.append(f"link {h} has no heading")
        elif h and not h.startswith(("#", "https://")):
            probs.append(f"link target {h!r}: use #anchor or https://")
    return probs


def all_runs(blocks):
    for b in blocks:
        for key in ("runs",):
            yield from b.get(key, [])
        for p in b.get("paras", []):
            yield from p
        for row in [b.get("head", [])] + b.get("rows", []):
            for cell in row:
                yield from cell

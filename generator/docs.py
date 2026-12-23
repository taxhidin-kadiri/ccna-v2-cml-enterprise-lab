#!/usr/bin/env python3
"""Render the guides: docs/src/<guide>/ (Markdown) -> docs/dist/<guide>.docx and .pdf (S5-1, D-264 to D-268).

  python3 generator/docs.py            render every guide of docs/src/ (`make docs`)
  python3 generator/docs.py --guide 01-Lab-Guide
  python3 generator/docs.py --check    compare the committed files with a fresh render (what gate G53 does)

Steps: figures (*.svg -> *.png), Markdown -> model (mddoc.py), model -> Word (word/render.js, docx-js), fixed IDs and
dates, Word -> PDF (LibreOffice), page numbers of the headings from the PDF, second pass with the finished table of
contents. docs/dist/manifest.json keeps the page numbers and the hashes: with it a machine without LibreOffice (CI)
renders the same .docx again and proves that the committed file belongs to the committed source.
"""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import yaml

import mddoc

ROOT = Path(__file__).resolve().parent.parent
WORD = ROOT / "generator" / "word"
SRC, DIST = "docs/src", "docs/dist"
MANIFEST = f"{DIST}/manifest.json"
FIGURE_PX = 2000            # figure width in pixels: about 300 dpi over the text width


class DocsError(RuntimeError):
    pass


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode("utf-8")).hexdigest()


def guides(root=ROOT):
    return sorted(p.parent.name for p in (root / SRC).glob("*/guide.yml"))


# ------------------------------------------------------------------ source -> model
def source_files(root, gid):
    base = root / SRC / gid
    return [base / "guide.yml"] + sorted(base.glob("*.md")) + sorted((base / "figures").glob("*.svg"))


def source_hash(root, gid):
    """One hash over everything that shapes the document: the sources and the renderer."""
    h = hashlib.sha256()
    base = root / SRC / gid
    for p in source_files(root, gid):
        h.update(f"{p.relative_to(base).as_posix()}\0{sha(p.read_bytes())}\n".encode())
    for rel in ("generator/mddoc.py", "generator/word/render.js", "generator/word/package-lock.json"):
        h.update(f"{rel}\0{sha((root / rel).read_bytes())}\n".encode())
    return h.hexdigest()


def load(root, gid):
    """Document model of one guide: meta, numbered blocks per chapter, table of contents without pages."""
    base = root / SRC / gid
    meta = yaml.safe_load((base / "guide.yml").read_text(encoding="utf-8"))
    blocks, lists = [], {}
    for p in sorted(base.glob("*.md")):
        part = mddoc.parse(p.read_text(encoding="utf-8"), f"{gid}/{p.name}")
        for b in part:
            if "list" in b:         # the parser counts the numbered lists per file; Word restarts the numbers per list ID
                b["list"] = lists.setdefault((p.name, b["list"]), len(lists) + 1)
        blocks += part
    if not blocks or blocks[0]["t"] != "h" or blocks[0]["level"] != 1:
        raise DocsError(f"{gid}: the first block must be a chapter heading")
    mddoc.number(blocks)
    probs = mddoc.check_links(blocks)
    if probs:
        raise DocsError(f"{gid}: " + "; ".join(sorted(set(probs))[:10]))
    chapters = []
    for b in blocks:
        if b["t"] == "h" and b["level"] == 1:
            chapters.append({"num": b["num"], "title": b["title"], "blocks": []})
        chapters[-1]["blocks"].append(b)
    levels = meta.pop("contents_levels", 2)
    toc = [{"level": b["level"], "num": b["num"], "title": b["title"], "id": b["id"], "page": ""}
           for b in blocks if b["t"] == "h" and b["level"] <= levels]
    meta["facts"] = [[k, mddoc.runs(str(v))] for k, v in meta["facts"].items()]
    meta["notices"] = [mddoc.runs(n) for n in meta["notices"]]
    return {"meta": meta, "base": str(base), "chapters": chapters, "toc": toc, "toc_levels": levels}


# ------------------------------------------------------------------ model -> .docx
def tool(name):
    p = shutil.which(name)
    if not p:
        raise DocsError(f"{name} not found (see `make docs-tools` in the Makefile)")
    return p


def node(args):
    if not (WORD / "node_modules" / "docx").is_dir():
        raise DocsError("generator/word/node_modules missing: run `make docs-tools`")
    r = subprocess.run([tool("node"), str(WORD / "render.js"), *map(str, args)], capture_output=True, text=True)
    if r.returncode:
        raise DocsError(f"word/render.js: {r.stderr.strip()[-1500:]}")


BORDER_RE = re.compile(r"<w:pBdr>(.*?)</w:pBdr>", re.S)


def border_order(m):
    """Paragraph borders in the order of the schema (top, left, bottom, right); docx-js writes bottom before left."""
    sides = {re.match(r"<w:(\w+)", x)[1]: x for x in re.findall(r"<w:\w+[^>]*/>", m[1])}
    return "<w:pBdr>" + "".join(sides[k] for k in ("top", "left", "bottom", "right") if k in sides) + "</w:pBdr>"


def normalise(data, date):
    """Same model, same bytes: docx-js puts random link IDs, the current time and folder entries into the file."""
    src = zipfile.ZipFile(io.BytesIO(data))
    parts = {n: src.read(n) for n in src.namelist() if not n.endswith("/")}
    doc = parts["word/document.xml"].decode("utf-8")
    rels = parts["word/_rels/document.xml.rels"].decode("utf-8")
    ids = {}
    for m in re.finditer(r'<w:hyperlink [^>]*?r:id="([^"]+)"', doc):
        ids.setdefault(m[1], f"rIdLink{len(ids) + 1}")
    for old, new in ids.items():
        doc = doc.replace(f'r:id="{old}"', f'r:id="{new}"')
        rels = rels.replace(f'Id="{old}"', f'Id="{new}"')
    # the external links are written in random order of completion: sort the relationships
    items = sorted(re.findall(r"<Relationship [^>]*/>", rels), key=lambda x: (len(re.search(r'Id="([^"]+)"', x)[1]), x))
    rels = re.sub(r"(<Relationships[^>]*>).*(</Relationships>)", lambda m: m[1] + "".join(items) + m[2], rels, flags=re.S)
    # docx-js hard-codes the page-number tab of the contents for a 9025-wide page
    doc = re.sub(r'<w:tab w:val="clear" w:pos="\d+"/><w:tab w:val="right" w:pos="9025" w:leader="dot"/>|'
                 r'<w:tab w:val="clear" w:pos="\d+"/><w:tab w:val="right" w:leader="dot" w:pos="9025"/>',
                 f'<w:tab w:val="right" w:leader="dot" w:pos="{mddoc.TEXT_WIDTH}"/>', doc)
    # docx-js ends a section with an empty text line of its own, which can fall on a blank page: make it 1 pt high
    doc = re.sub(r'(?:<w:p><w:pPr><w:pStyle w:val="AfterTable"/></w:pPr></w:p>)?<w:p><w:pPr>(?=<w:sectPr)',
                 '<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="20" w:lineRule="exact"/>', doc)
    # docx-js gives every bookmark the ID 1: number them (a start and its end are neighbours, never nested)
    count = iter(range(1, 1 << 30))
    doc = re.sub(r'(<w:bookmarkStart [^>]*?w:id=")[^"]*("[^>]*>)(.*?)(<w:bookmarkEnd w:id=")[^"]*(")',
                 lambda m: (lambda n: f"{m[1]}{n}{m[2]}{m[3]}{m[4]}{n}{m[5]}")(next(count)), doc, flags=re.S)
    parts = {n: (BORDER_RE.sub(border_order, v.decode("utf-8")).encode("utf-8") if n.endswith(".xml") else v)
             for n, v in parts.items()}
    parts["word/document.xml"] = BORDER_RE.sub(border_order, doc).encode("utf-8")
    parts["word/_rels/document.xml.rels"] = rels.encode("utf-8")
    core = parts["docProps/core.xml"].decode("utf-8")
    parts["docProps/core.xml"] = re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+Z", f"{date}T00:00:00Z", core).encode("utf-8")
    out = io.BytesIO()
    order = ["[Content_Types].xml", "_rels/.rels"]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n in order + sorted(set(parts) - set(order)):
            info = zipfile.ZipInfo(n, (1980, 1, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            z.writestr(info, parts[n])
    return out.getvalue()


def render_docx(model, pages=None):
    """.docx bytes; pages = {heading id: page} fills the table of contents."""
    m = {**model, "toc": [{**e, "page": (pages or {}).get(e["id"], 0)} for e in model["toc"]]}
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = Path(tmp) / "model.json", Path(tmp) / "out.docx"
        src.write_text(json.dumps(m), encoding="utf-8")
        node([src, dst])
        return normalise(dst.read_bytes(), model["meta"]["date"])


def members(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    return {n: z.read(n) for n in z.namelist()}


# ------------------------------------------------------------------ .docx -> PDF, page numbers
def to_pdf(data, name):
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"{name}.docx"
        src.write_bytes(data)
        env = {**os.environ, "FONTCONFIG_FILE": str(WORD / "fonts.conf"), "SOURCE_DATE_EPOCH": "1764547200"}
        r = subprocess.run([tool("soffice"), f"-env:UserInstallation=file://{tmp}/profile", "--headless", "--convert-to",
                            "pdf:writer_pdf_Export", "--outdir", tmp, str(src)], capture_output=True, text=True, env=env, timeout=600)
        pdf = Path(tmp) / f"{name}.pdf"
        if not pdf.is_file():
            raise DocsError(f"soffice made no PDF: {(r.stderr or r.stdout).strip()[-500:]}")
        return pdf.read_bytes()


def pack(data):
    """The same PDF with its objects in compressed streams (a tagged PDF of LibreOffice is mostly structure objects)."""
    try:
        import pikepdf
    except ImportError as exc:
        raise DocsError("pikepdf missing: run `make docs-tools`") from exc
    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(data)) as pdf:
        pdf.save(out, object_stream_mode=pikepdf.ObjectStreamMode.generate, compress_streams=True, recompress_flate=True,
                 deterministic_id=True)
    return out.getvalue()


def pdf_pages(data):
    """Text of every page."""
    r = subprocess.run([tool("pdftotext"), "-layout", "-", "-"], input=data, capture_output=True)
    if r.returncode:
        raise DocsError(f"pdftotext: {r.stderr.decode()[-300:]}")
    return r.stdout.decode("utf-8").split("\f")[:-1]


def heading_pages(model, pages):
    """{heading id: page number}: headings are searched in order after the pages headed 'Contents'."""
    squash = lambda t: re.sub(r"\s+", "", t)      # noqa: E731
    first = next((i for i, p in enumerate(pages) if i and not p.lstrip().splitlines()[0].rstrip().endswith("Contents")), None)
    if first is None:
        raise DocsError("no page after the table of contents")
    out, at = {}, first
    for e in model["toc"]:
        want = squash(f"{e['num']}{e['title']}")[:28]
        for i in range(at, len(pages)):
            if any(squash(ln).startswith(want) for ln in pages[i].splitlines()):
                out[e["id"]] = i + 1
                at = i
                break
        else:
            raise DocsError(f"heading {e['num']} {e['title']} not found in the PDF")
    return out


def blank_pages(pages):
    """Numbers of the pages with nothing between the header and the footer (the title page has neither)."""
    return [i + 1 for i, p in enumerate(pages) if i and sum(1 for ln in p.splitlines() if ln.strip()) < 3]


# ------------------------------------------------------------------ figures and manifest
def read_manifest(root=ROOT):
    p = root / MANIFEST
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def figures(root, gid, old):
    """Draw the SVG figures whose source changed; returns {name: [svg hash, png hash]}."""
    out = {}
    for svg in sorted((root / SRC / gid / "figures").glob("*.svg")):
        png = svg.with_suffix(".png")
        now = sha(svg.read_bytes())
        if not png.is_file() or old.get(svg.stem) != [now, sha(png.read_bytes())]:
            node(["--png", svg, png, FIGURE_PX])
        out[svg.stem] = [now, sha(png.read_bytes())]
    return out


def tool_versions():
    lock = json.loads((WORD / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    lo = subprocess.run([tool("soffice"), "--version"], capture_output=True, text=True).stdout.split()
    return [f"docx-js {lock['node_modules/docx']['version']}", f"resvg-js {lock['node_modules/@resvg/resvg-js']['version']}",
            f"LibreOffice {lo[1] if len(lo) > 1 else '?'}"]      # name and version together: G37 reads a bare four-part version as an address


def recorded_tools(root=ROOT):
    """Tools that made the committed files (from the manifest), for the validation report."""
    return sorted({x for entry in read_manifest(root).values() for x in entry["tools"]})


def build(root, gid):
    manifest = read_manifest(root)
    fig = figures(root, gid, manifest.get(gid, {}).get("figures", {}))
    model = load(root, gid)
    old, dist = manifest.get(gid), root / DIST
    if old:                 # same Word file as before: keep its PDF (LibreOffice writes other bytes every time)
        pdf = dist / f"{gid}.pdf"
        docx = render_docx(model, old["toc"])
        if sha(docx) == old["docx"] and pdf.is_file() and sha(pdf.read_bytes()) == old["pdf"]:
            (dist / f"{gid}.docx").write_bytes(docx)
            old.update(source=source_hash(root, gid), figures=fig)
            (root / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            return old["pages"], len(docx), pdf.stat().st_size
    pages = {}
    for _ in range(4):
        docx = render_docx(model, pages)
        pdf = to_pdf(docx, gid)
        text = pdf_pages(pdf)
        got = heading_pages(model, text)
        if got == pages:
            break
        pages = got
    else:
        raise DocsError(f"{gid}: page numbers do not settle")
    if blank_pages(text):
        raise DocsError(f"{gid}: blank pages {blank_pages(text)}")
    pdf = pack(pdf)
    dist.mkdir(parents=True, exist_ok=True)
    (dist / f"{gid}.docx").write_bytes(docx)
    (dist / f"{gid}.pdf").write_bytes(pdf)
    manifest[gid] = {"source": source_hash(root, gid), "docx": sha(docx), "pdf": sha(pdf), "pages": len(text),
                     "toc": pages, "figures": fig, "tools": tool_versions()}
    (root / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return len(text), len(docx), len(pdf)


def check(root, gid):
    """Problems of the committed .docx/.pdf of one guide against its source (needs node, not LibreOffice)."""
    entry = read_manifest(root).get(gid)
    if not entry:
        return [f"{MANIFEST}: no entry for {gid}: run make docs"]
    probs = []
    for ext in ("docx", "pdf"):
        p = root / DIST / f"{gid}.{ext}"
        if not p.is_file():
            probs.append(f"{DIST}/{gid}.{ext} missing: run make docs")
        elif sha(p.read_bytes()) != entry[ext]:
            probs.append(f"{DIST}/{gid}.{ext} is not the file {MANIFEST} describes: run make docs")
    if entry["source"] != source_hash(root, gid):
        probs.append(f"{SRC}/{gid} or the renderer changed after the last `make docs`")
    for svg in sorted((root / SRC / gid / "figures").glob("*.svg")):
        png = svg.with_suffix(".png")
        if entry["figures"].get(svg.stem) != [sha(svg.read_bytes()), sha(png.read_bytes()) if png.is_file() else ""]:
            probs.append(f"{SRC}/{gid}/figures/{png.name} was not drawn from {svg.name}: run make docs")
    if probs:
        return probs
    fresh, have = members(render_docx(load(root, gid), entry["toc"])), members((root / DIST / f"{gid}.docx").read_bytes())
    for n in sorted(set(fresh) | set(have)):
        if fresh.get(n) != have.get(n):
            probs.append(f"{DIST}/{gid}.docx: {n} differs from a fresh render")
    return probs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--guide", action="append", help="guide directory under docs/src/ (default: all)")
    ap.add_argument("--check", action="store_true", help="compare the committed files with a fresh render")
    args = ap.parse_args(argv)
    todo = args.guide or guides()
    if not todo:
        print("no guide in docs/src/")
        return 1
    bad = 0
    for gid in todo:
        try:
            if args.check:
                probs = check(ROOT, gid)
                print(f"{gid}: {'FAIL' if probs else 'PASS'}")
                print("".join(f"  {p}\n" for p in probs), end="")
                bad += bool(probs)
            else:
                n, d, p = build(ROOT, gid)
                print(f"{gid}: {n} pages, {DIST}/{gid}.docx {d // 1024} KiB, {DIST}/{gid}.pdf {p // 1024} KiB")
        except (DocsError, mddoc.GuideError) as exc:
            print(f"{gid}: ERROR {exc}", file=sys.stderr)
            bad += 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

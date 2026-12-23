// Word renderer of the guides (S5-1, D-264): one style for the five documents of docs/dist/.
// Input: the document model of generator/mddoc.py as JSON (argv[2]); output: the .docx (argv[3]).
// Called by generator/docs.py, which then fixes IDs and dates so that the same source gives the same bytes.
// Second use: `node render.js --png in.svg out.png <width>` draws a figure.
"use strict";
const fs = require("fs");
const path = require("path");

if (process.argv[2] === "--png") {
  const { Resvg } = require("@resvg/resvg-js");
  const [, , , src, dst, width] = process.argv;
  const r = new Resvg(fs.readFileSync(src, "utf8"), {
    fitTo: { mode: "width", value: Number(width) },
    background: "#ffffff",
    font: { loadSystemFonts: true, defaultFontFamily: "Liberation Sans", sansSerifFamily: "Liberation Sans" },
  });
  fs.writeFileSync(dst, r.render().asPng());
  process.exit(0);
}

const D = require("docx");
const model = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));

// ---------------------------------------------------------------- style
const BODY = "Calibri", MONO = "Consolas";
const INK = "1F2933", NAVY = "1F3A5F", BLUE = "2F6690", GREY = "5B6770", RULE = "BFC9D4", HEAD = "DCE6F0", MARK = "FFE49C";
const PAGE = { width: 11906, height: 16838 };                      // A4 in DXA
const MARGIN = { top: 1418, bottom: 1247, left: 1134, right: 1134, header: 624, footer: 567 };
const TEXT_W = PAGE.width - MARGIN.left - MARGIN.right;            // 9638 = mddoc.TEXT_WIDTH
const CODE = {
  ios: { fill: "EEF4FA", bar: BLUE, size: 17 },                    // configuration you type
  console: { fill: "F1F2F4", bar: GREY, size: 17 },                // commands at a prompt
  text: { fill: "FFFFFF", bar: "C98A1B", size: 16 },               // SAMPLE output
};
const NOTE = { Note: [BLUE, "F3F7FB"], Important: ["B3541E", "FDF4EE"], "Try first": ["2E7D5B", "F1F8F4"], Mail: ["6B4E9B", "F7F4FB"] };

const none = { style: D.BorderStyle.NONE, size: 0, color: "auto" };
const line = (color, size = 4) => ({ style: D.BorderStyle.SINGLE, size, color });

// ---------------------------------------------------------------- inline runs
function textRun(r, { code = "CodeInline", ...extra } = {}) {
  const o = { text: r.s, bold: r.b ? true : undefined, italics: r.i ? true : undefined, ...extra };
  if (r.c) o.style = code;
  return new D.TextRun(o);
}

function inline(rs, extra = {}) {
  const out = [];
  for (const r of rs) {
    if (r.br) out.push(new D.TextRun({ break: 1 }));
    else if (r.href) {
      const kid = textRun(r, { ...extra, style: "Hyperlink" });
      out.push(r.href.startsWith("#")
        ? new D.InternalHyperlink({ anchor: r.href.slice(1), children: [kid] })
        : new D.ExternalHyperlink({ link: r.href, children: [kid] }));
    } else out.push(textRun(r, extra));
  }
  return out;
}

// ---------------------------------------------------------------- blocks
const PROMPT = /^((?:[a-z][\w-]*@)?[A-Za-z][\w-]*(?::[~/][^#$]*)?(?:\([\w-]+\))?[#$>]) (.*)$/;

function codeBlock(b, withNext) {
  const st = CODE[b.kind];
  const edge = b.kind === "text" ? { style: D.BorderStyle.DASHED, size: 4, color: "D8B26A" } : none;
  const small = b.lines.length <= 16;
  return b.lines.map((ln, i) => {
    let kids = [new D.TextRun({ text: ln, size: st.size })];
    const m = b.kind === "console" && PROMPT.exec(ln);
    if (b.marks && b.marks.includes(i + 1)) {          // the line that proves something: bold on a yellow ground
      const [, pad, txt] = /^(\s*)(.*)$/.exec(ln);
      kids = [new D.TextRun({ text: pad, size: st.size }), new D.TextRun({ text: txt, bold: true, size: st.size, shading: { type: D.ShadingType.CLEAR, fill: MARK, color: "auto" } })];
    }
    if (m) kids = [new D.TextRun({ text: m[1] + " ", color: GREY, size: st.size }), new D.TextRun({ text: m[2], bold: true, size: st.size })];
    const end = i === b.lines.length - 1;
    return new D.Paragraph({
      style: "CodeBlock",
      keepNext: end ? withNext : small || i < 3 || i >= b.lines.length - 4,
      keepLines: true,
      spacing: { before: i === 0 ? 40 : 0, after: end ? 160 : 0, line: st.size === 17 ? 226 : 214, lineRule: "exact" },
      shading: { type: D.ShadingType.CLEAR, fill: st.fill, color: "auto" },
      border: { left: { ...line(st.bar, 18), space: 6 }, top: { ...edge, space: 3 }, bottom: { ...edge, space: 3 }, right: { ...edge, space: 4 } },
      children: kids,
    });
  });
}

function cell(rs, w, align, head) {
  return new D.TableCell({
    width: { size: w, type: D.WidthType.DXA },
    margins: { top: 45, bottom: 45, left: 85, right: 85 },
    verticalAlign: head ? D.VerticalAlign.BOTTOM : D.VerticalAlign.TOP,
    shading: head ? { type: D.ShadingType.CLEAR, fill: HEAD, color: "auto" } : undefined,
    children: [new D.Paragraph({
      style: head ? "TableHead" : "TableText",
      keepNext: head ? true : undefined,
      alignment: align === "r" ? D.AlignmentType.RIGHT : undefined,
      children: inline(rs, { code: "CodeTable" }),
    })],
  });
}

function table(b, spacer) {
  return [
    new D.Table({
      width: { size: TEXT_W, type: D.WidthType.DXA },
      columnWidths: b.cols,
      layout: D.TableLayoutType.FIXED,
      borders: {
        top: line(NAVY, 8), bottom: line(NAVY, 6), left: none, right: none,
        insideHorizontal: line(RULE, 4), insideVertical: none,
      },
      rows: [
        new D.TableRow({ tableHeader: true, cantSplit: true, children: b.head.map((c, i) => cell(c, b.cols[i], b.align[i], true)) }),
        ...b.rows.map((r) => new D.TableRow({ cantSplit: true, children: r.map((c, i) => cell(c, b.cols[i], b.align[i], false)) })),
      ],
    }),
    ...(spacer ? [new D.Paragraph({ style: "AfterTable", children: [] })] : []),
  ];
}

function note(b, lead) {
  const [bar, fill] = NOTE[b.kind];
  return b.paras.map((rs, i) => new D.Paragraph({
    style: "Callout",
    keepNext: lead || i < b.paras.length - 1,
    keepLines: true,
    spacing: { before: i === 0 ? 120 : 0, after: i === b.paras.length - 1 ? 200 : 0 },
    shading: { type: D.ShadingType.CLEAR, fill, color: "auto" },
    border: { left: { ...line(bar, 24), space: 8 }, top: { ...line(fill), space: 4 }, bottom: { ...line(fill), space: 4 }, right: { ...line(fill), space: 4 } },
    children: inline(rs),
  }));
}

function pngSize(buf) {
  return [buf.readUInt32BE(16), buf.readUInt32BE(20)];
}

let figure = 0;
function image(b) {
  const data = fs.readFileSync(path.join(model.base, b.src));
  const [w, h] = pngSize(data);
  const width = Math.round((TEXT_W / 1440) * 96);                  // text width in CSS pixels
  figure += 1;
  return [
    new D.Paragraph({
      keepNext: true, alignment: D.AlignmentType.CENTER, spacing: { before: 120, after: 60 },
      children: [new D.ImageRun({
        type: "png", data, transformation: { width, height: Math.round((width * h) / w) },
        altText: { name: `Figure ${figure}`, title: b.caption, description: b.caption },
      })],
    }),
    new D.Paragraph({ style: "Caption", children: [new D.TextRun({ text: `Figure ${figure}. `, bold: true }), ...inline([{ s: b.caption }])] }),
  ];
}

const numbering = (e) => (e.num ? `${e.num}  ${e.title}` : e.title);
const HEADINGS = [D.HeadingLevel.HEADING_1, D.HeadingLevel.HEADING_2, D.HeadingLevel.HEADING_3, D.HeadingLevel.HEADING_4];

function render(blocks) {
  const out = [];
  blocks.forEach((b, i) => {
    const next = blocks[i + 1] || {};
    if (b.t === "h") {
      out.push(new D.Paragraph({
        heading: HEADINGS[b.level - 1],
        pageBreakBefore: b.page && b.level > 1 ? true : undefined,
        ...(b.level < 4 && !b.num ? { numbering: false, indent: { left: 0, hanging: 0 } } : {}),     // unnumbered chapter
        children: [new D.Bookmark({ id: b.id, children: inline(b.runs) })],
      }));
    } else if (b.t === "p") {
      const sample = next.t === "code" && next.kind === "text";
      const lead = next.t === "code" || next.t === "table" || next.t === "li";
      out.push(new D.Paragraph({ style: sample ? "SampleLabel" : undefined, keepNext: lead ? true : undefined, children: inline(b.runs, sample ? { code: "CodeTable" } : {}) }));
    } else if (b.t === "li") {
      out.push(new D.Paragraph({
        style: "ListItem",
        numbering: { reference: b.ordered ? "steps" : "bullets", level: b.level, instance: b.ordered ? b.list : 0, custom: true },
        spacing: { after: next.t === "li" ? 50 : 130 },
        keepNext: next.t === "code" ? true : undefined,
        children: inline(b.runs),
      }));
    } else if (b.t === "lic") {
      out.push(new D.Paragraph({ style: "ListItem", indent: { left: 425 * (b.level + 1) }, spacing: { after: 130 }, children: inline(b.runs) }));
    } else if (b.t === "code") {
      const after = blocks[i + 2] || {};              // a command stays on the page of its SAMPLE output
      out.push(...codeBlock(b, b.kind === "console" && next.t === "p" && after.t === "code" && after.kind === "text"));
    }
    else if (b.t === "table") out.push(...table(b, !next.page));   // a spacer before a page break can fall on a page of its own
    else if (b.t === "note") out.push(...note(b, next.t === "h" && !next.page));
    else if (b.t === "img") out.push(...image(b));
    else throw new Error("unknown block " + b.t);
  });
  return out;
}

// ---------------------------------------------------------------- headers, footers, title page
const tabRight = [{ type: D.TabStopType.RIGHT, position: TEXT_W }];

function header(right) {
  return new D.Header({ children: [new D.Paragraph({
    style: "Header", tabStops: tabRight,
    border: { bottom: { ...line(RULE, 6), space: 4 } },
    children: [new D.TextRun({ text: model.meta.title, bold: true }), new D.TextRun({ children: [new D.Tab(), right] })],
  })] });
}

function footer() {
  return new D.Footer({ children: [new D.Paragraph({
    style: "Footer", tabStops: tabRight,
    border: { top: { ...line(RULE, 6), space: 4 } },
    children: [
      new D.TextRun({ children: [model.meta.footer, new D.Tab(), "Page "] }),
      new D.TextRun({ children: [D.PageNumber.CURRENT] }),
      new D.TextRun({ text: " of " }),
      new D.TextRun({ children: [D.PageNumber.TOTAL_PAGES] }),
    ],
  })] });
}

const page = { size: PAGE, margin: MARGIN };
const blankH = new D.Header({ children: [new D.Paragraph({ children: [] })] });
const blankF = new D.Footer({ children: [new D.Paragraph({ children: [] })] });

function titlePage() {
  const m = model.meta;
  return [
    new D.Paragraph({ style: "TitleKicker", children: [new D.TextRun({ text: m.kicker })] }),
    new D.Paragraph({ heading: D.HeadingLevel.TITLE, children: [new D.TextRun({ text: m.name })] }),
    new D.Paragraph({ style: "Subtitle", children: [new D.TextRun({ text: m.subtitle })] }),
    new D.Paragraph({ border: { bottom: { ...line(BLUE, 12), space: 1 } }, spacing: { before: 200, after: 300 }, children: [] }),
    ...m.facts.map(([k, v]) => new D.Paragraph({
      style: "TitleFact", tabStops: [{ type: D.TabStopType.LEFT, position: 2600 }], indent: { left: 2600, hanging: 2600 },
      children: [new D.TextRun({ children: [k, new D.Tab()], bold: true, color: NAVY }), ...inline(v)],
    })),
    ...m.notices.map((n, i) => new D.Paragraph({ style: "TitleNotice", spacing: { before: i === 0 ? 900 : 0, after: 120 }, children: inline(n) })),
  ];
}

function toc() {
  return [
    new D.Paragraph({ style: "TocTitle", children: [new D.TextRun({ text: "Contents" })] }),
    new D.TableOfContents("Contents", {
      hyperlink: true, headingStyleRange: `1-${model.toc_levels}`, beginDirty: false,
      cachedEntries: model.toc.map((e) => ({ title: numbering(e), level: e.level, href: e.id, page: e.page })),
    }),
  ];
}

// ---------------------------------------------------------------- document
const head = (size, before, after, color = NAVY) => ({
  run: { font: BODY, size, bold: true, color }, paragraph: { spacing: { before, after, line: 240, lineRule: "auto" }, keepNext: true, keepLines: true },
});
const numbered = (h, level) => ({ ...h, paragraph: { ...h.paragraph, numbering: { reference: "headings", level, custom: true }, outlineLevel: level } });
const pstyle = (id, run, paragraph, basedOn = "Normal") => ({ id, name: id.replace(/([a-z])([A-Z])/g, "$1 $2"), basedOn, run, paragraph, quickFormat: true });
const lvl = (level, text, left, hanging) => ({
  level, format: D.LevelFormat.DECIMAL, text, alignment: D.AlignmentType.LEFT, suffix: D.LevelSuffix.TAB,
  style: { paragraph: { indent: { left, hanging } } },
});

const doc = new D.Document({
  title: model.meta.title,
  subject: model.meta.subject,
  creator: model.meta.creator,
  lastModifiedBy: model.meta.creator,
  description: model.meta.description,
  keywords: model.meta.keywords,
  compatabilityModeVersion: 15,
  styles: {
    default: {
      document: { run: { font: BODY, size: 22, color: INK }, paragraph: { spacing: { after: 130, line: 262, lineRule: "auto" } } },
      title: { run: { font: BODY, size: 60, bold: true, color: NAVY }, paragraph: { spacing: { before: 0, after: 120, line: 240, lineRule: "auto" }, keepNext: true } },
      heading1: numbered(head(40, 0, 220), 0),
      heading2: numbered(head(30, 340, 140), 1),
      heading3: numbered(head(25, 280, 100, BLUE), 2),
      heading4: { ...head(22, 220, 80, INK), paragraph: { spacing: { before: 220, after: 80, line: 240, lineRule: "auto" }, keepNext: true, keepLines: true, outlineLevel: 3 } },
      hyperlink: { run: { color: "1B5FA8", underline: { type: D.UnderlineType.SINGLE } } },
    },
    characterStyles: [
      { id: "CodeInline", name: "Code Inline", basedOn: "DefaultParagraphFont", quickFormat: true, run: { font: MONO, size: 20, color: "17324D" } },
      { id: "CodeTable", name: "Code Table", basedOn: "CodeInline", quickFormat: true, run: { font: MONO, size: 17, color: "17324D" } },
      { id: "IndexLink", name: "Index Link", basedOn: "DefaultParagraphFont", run: { color: INK } },
    ],
    paragraphStyles: [
      pstyle("CodeBlock", { font: MONO, size: 17, color: "17212B", noProof: true }, { spacing: { before: 0, after: 0, line: 226, lineRule: "exact" }, indent: { left: 170, right: 100 } }),
      pstyle("TableText", { size: 19 }, { spacing: { before: 0, after: 0, line: 236, lineRule: "auto" } }),
      pstyle("TableHead", { size: 19, bold: true, color: NAVY }, { spacing: { before: 0, after: 0, line: 236, lineRule: "auto" }, keepNext: true }),
      pstyle("AfterTable", { size: 8 }, { spacing: { before: 0, after: 0, line: 160, lineRule: "exact" } }),
      pstyle("SampleLabel", { size: 19, italics: true, color: "8A5A0B" }, { spacing: { before: 60, after: 60 }, keepNext: true }),
      pstyle("Callout", {}, { spacing: { before: 0, after: 0, line: 256, lineRule: "auto" }, indent: { left: 200, right: 120 } }),
      pstyle("ListItem", {}, { spacing: { after: 50 } }),
      pstyle("Caption", { size: 19, color: GREY }, { alignment: D.AlignmentType.CENTER, spacing: { before: 0, after: 220 } }),
      pstyle("TocTitle", { size: 40, bold: true, color: NAVY }, { spacing: { before: 0, after: 220 }, keepNext: true }),
      { id: "TOC1", name: "toc 1", basedOn: "Normal", next: "Normal", run: { bold: true, size: 21 }, paragraph: { spacing: { before: 110, after: 20, line: 240 } } },
      { id: "TOC2", name: "toc 2", basedOn: "Normal", next: "Normal", run: { size: 20 }, paragraph: { spacing: { before: 0, after: 10, line: 236, lineRule: "auto" }, indent: { left: 284 } } },
      ...(model.toc_levels > 2 ? [{ id: "TOC3", name: "toc 3", basedOn: "Normal", next: "Normal", run: { size: 18, color: GREY }, paragraph: { spacing: { before: 0, after: 0, line: 210, lineRule: "auto" }, indent: { left: 851 } } }] : []),
      { id: "Header", name: "header", basedOn: "Normal", run: { size: 17, color: GREY }, paragraph: { spacing: { before: 0, after: 0 } } },
      { id: "Footer", name: "footer", basedOn: "Normal", run: { size: 17, color: GREY }, paragraph: { spacing: { before: 0, after: 0 } } },
      { id: "Subtitle", name: "Subtitle", basedOn: "Normal", quickFormat: true, run: { font: BODY, size: 28, color: GREY }, paragraph: { spacing: { before: 0, after: 60 } } },
      pstyle("TitleKicker", { size: 24, bold: true, color: BLUE }, { spacing: { before: 3200, after: 160, line: 240 } }),
      pstyle("TitleFact", { size: 21 }, { spacing: { before: 0, after: 70 } }),
      pstyle("TitleNotice", { size: 20, color: GREY }, {}),
    ],
  },
  numbering: {
    config: [
      { reference: "headings", levels: [lvl(0, "%1", 680, 680), lvl(1, "%1.%2", 851, 851), lvl(2, "%1.%2.%3", 964, 964)] },
      { reference: "steps", levels: [lvl(0, "%1.", 425, 425), lvl(1, "%2.", 850, 425)] },
      { reference: "bullets", levels: [
        { level: 0, format: D.LevelFormat.BULLET, text: "\u2022", alignment: D.AlignmentType.LEFT, style: { paragraph: { indent: { left: 425, hanging: 283 } } } },
        { level: 1, format: D.LevelFormat.BULLET, text: "\u2013", alignment: D.AlignmentType.LEFT, style: { paragraph: { indent: { left: 850, hanging: 283 } } } },
      ] },
    ],
  },
  sections: [
    { properties: { page }, headers: { default: blankH }, footers: { default: blankF }, children: titlePage() },
    { properties: { page, type: D.SectionType.NEXT_PAGE }, headers: { default: header("Contents") }, footers: { default: footer() }, children: toc() },
    ...model.chapters.map((c) => ({
      properties: { page, type: D.SectionType.NEXT_PAGE },
      headers: { default: header(numbering(c)) }, footers: { default: footer() },
      children: render(c.blocks),
    })),
  ],
});

D.Packer.toBuffer(doc).then((buf) => fs.writeFileSync(process.argv[3], buf));

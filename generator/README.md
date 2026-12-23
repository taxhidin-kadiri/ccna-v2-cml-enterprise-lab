# Notes for editing the generator

Every published file is generated. Change `inventory/lab.yml`, a template in `generator/templates/` or a module in `generator/`, then run `make build docs validate`. The docstring at the top of each Python file says what it writes.

## Guides (`docs/src/`, `docs/dist/`)

| Step | File | Result |
| --- | --- | --- |
| 1 | `generator/guides.py` (Lab Guide), `generator/cmdref.py` (Command Reference), `generator/workbook.py` (Troubleshooting Workbook), `generator/solutions.py` (Troubleshooting Solutions) | Markdown sources and `guide.yml` in `docs/src/<guide>/` |
| 2 | `generator/mddoc.py` | document model; the docstring lists the Markdown subset, and anything else stops the render |
| 3 | `generator/word/render.js`, `generator/docs.py` | `docs/dist/<guide>.docx`, `.pdf` and one entry in `docs/dist/manifest.json` |

`make docs` needs the Python environment of the repository (pikepdf) and `make docs-tools` once. Options of a guide:

- `contents_levels` in `guide.yml.j2`: heading levels in the table of contents (default 2; the Command Reference uses 3).
- `<!-- unnumbered -->` before a `#` heading: the chapter carries no number. The Command Reference uses it for its first chapter, so that section 3.3 is exam objective 3.3.
- `<br>` in a table cell: a line break.
- `<!-- mark 2 5 -->` directly before a code fence: lines 2 and 5 of the block are bold on a yellow ground.
- `<!-- widths 26 74 -->` before a table: relative column widths. The render stops when a column is too narrow for its longest word.
- A quote that starts with `> **From:** ...`: the mail of a ticket, in its own colour.

`make docs` keeps the existing PDF when the new .docx is identical, because LibreOffice writes other bytes on every run.

## Registry of the Command Reference (`templates/guides/02-Command-Reference/domain-N.yml`)

Write only what cannot be looked up: syntax, meaning, symptoms. Devices, examples, configuration blocks and expected values come from the generated files. File 6 holds the commands outside the 52 leaves.

| Key of an entry | Content |
| --- | --- |
| `key`, `title`, `leaves` | name for `[[key]]` references, heading, blueprint leaf IDs (empty in file 6) |
| `dev` | devices to prefer for the examples, in this order |
| `intro`, `order`, `after` | text at the top, before the configuration blocks and at the end |
| `cmds` | rows `[mode, syntax, effect, example]`. The mode is a key of `MODES` in `cmdref.py`. An empty effect takes the reason from `generator/modules.py`. `example` is an optional pattern that picks the line to show, tested against `device context command` |
| `conf` | blocks to paste: `{dev, at, only, with, note}` cuts the lines of this entry out of the golden configuration (`at` = interfaces, `only` = pattern of the block header, `with` = pattern of extra lines); `{console, lead, note}` prints lines at a prompt |
| `verify` | rows `{s: syntax, shows: meaning}` plus `chk: <check ID>` (command and expected value from the inventory) or `run` and `look`; `host: true` for a Linux command |
| `samples` | check IDs whose SAMPLE output is printed |
| `trouble` | rows `[symptom, command or list of commands with prompt, cause and repair]` |

Syntax rows are matched against the commands, so they are checked and not only printed: `<name>` is a placeholder from `PLACEHOLDERS`, `[ ]` is optional, `{a | b}` is a choice, `...` repeats. The build stops when

- a command of the configurations, modules, tickets, captures, Ansible or AI-Ops exercises, playbooks or boot guide has no row,
- a row matches no command, or an example or a trouble command does not match a row,
- a blueprint leaf has no entry.

A command that only tickets use gets no example, and a trouble row must not name the device and the fault of a ticket: both would give the answer away.

Gate G54 reads the finished Markdown and repeats these checks with its own parser.

## Troubleshooting Workbook (`templates/guides/03-Troubleshooting-Workbook/`)

`generator/workbook.py` cuts each `tickets/<dir>/ticket.md` into the parts of a ticket page. Change a ticket in `templates/tickets/`, never in the book.

- `workbook.yml` holds the tables of chapters 2 and 3 (process, approaches, first commands, messages), the suggested minutes and the rows of the worksheet. Text is Jinja: `{{ w.port('ACC1', 'PC2') }}` looks up an interface, `{{ w.lg('Cabling') }}` a section number of the Lab Guide, `[[log]]` a section number of the Command Reference.
- A new reference to a repository file in a ticket needs a line in `REWRITE`, because the reader of the book does not have the file.
- A command without a syntax row in the Command Reference stops the build.
- A syslog message name that no lab or ticket shows needs its source in `CISCO_MESSAGES` (`generator/validate.py`).

Gate G55 compares the finished Markdown with the tickets, the registry and the golden configurations, and fails when a page shows a line of the fault or a sentence of a solution.

## Troubleshooting Solutions (`templates/guides/04-Troubleshooting-Solutions/`)

`generator/solutions.py` takes the text of each answer from `tickets/solutions/`. Change an answer in `templates/tickets/<ID>/solution.md.j2`. The table golden/fault and the lines to see after the repair are computed from the configurations and the checks of the registry.

`answers.yml` adds what the solutions do not have:

| Key of a ticket | Content |
| --- | --- |
| `causes` | one row for each fault: `cause` (the device in bold), `cmd` (with its prompt, from the evidence list), `line` (a part of the output line that proves it) or `gone: [text, words]` (a text that is missing, and how to say it), `family` (kind of fault, chapter 8) |
| `mark` | parts of other output lines to mark |
| `plain` | commands whose output has no line to mark |
| `hosts` | rows `[host, place, golden value, fault value]` for changes on a Linux host |

The build stops when the number of causes is not the number of faults, a command is not in the evidence list, a proof line is not in the output, an output has no marked line (unless `plain` or `gone`), or a changed host is not described. `levels`, `proofs`, `ends`, `families` and `symptoms` feed the chapters 3 to 8.

Every command of an evidence list needs an answer in the part Evidence of the solution: an output block or a row in the table `| Command | With the fault in place | What it tells you |`. Gate G47 names the command that has none.

Gate G56 reads the finished Markdown and repeats these checks with its own parser. It also fails when chapters 1 to 3 or the first pages of chapters 4 to 6 give a cause away.

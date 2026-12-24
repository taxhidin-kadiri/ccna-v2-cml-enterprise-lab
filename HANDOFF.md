# HANDOFF

Newest entry first. Each entry: done, changed, decisions, open issues, exact next steps, how the owner tests it in CML.

## Fix loop: real Internet access for every node — 2026-12-24

**Status**: pull request open, version 1.1.0. Gates 58 PASS / 0 FAIL / 1 PENDING (G58, the exam date) in
`reports/validation-fix-internet.md`, self-test 188/188, yamllint clean, 299 relative links with 0 broken.
Not tested in CML yet (R50).

**Done**
- The owner reported "It cant ping to internet" and asked for real Internet access on every computer and every other node.
  Cause: the lab Internet was simulated. INET had no default route and no link to the CML NAT connector, and PUB-DNS had
  no upstream resolver, so real addresses and names could not work from any lab path.
- INET Ethernet1/1 is now a DHCP client behind OOB-SW1 and EXT-NAT1, with a PAT for the public ranges of the lab and
  `ip dns server`; PUB-DNS forwards real names to it (D-317 to D-319).
- Nodes that would still have failed: routers and switches behind EDGE1 and EDGE2 (D-320), WEB-DMZ (D-321),
  BR2-V6HOST1 (D-322), ISP1 and ISP2 (no resolver).
- Checks: verify_golden area "Real Internet" (WARN only), boot guide section 5.4, gate G59 with eight self-test faults.
- Guides 01 to 05 rendered again.

**Decisions**: D-317 to D-324. D-317 goes beyond spec §5 at the owner's request; the merge approves it.

**Open issues**
- Not proven on a device: the lease on IOL, `ip dns server` with the resolver of the lease (R50; fallbacks in F180 to F182).
- WAN-EMU1, OOB-SW1 and EXT-NAT1 have no address of their own. IPv4 only. The base file has no Internet until configured.
- Lab nodes can now reach the network of the CML server (R51).
- The NMS1 import error ("Must provide Docker image tag") waits for the container image ISO on the owner's CML server.

**Exact next steps**
1. Owner merges the pull request and imports the new golden file.
2. Owner runs the test below; a failure goes to the fix loop with the output of the three INET commands.

**How the owner tests it in CML**
1. Import `cml/ccna-v2-ent60-golden.yaml` (delete or stop the old lab first: two copies do not fit into the RAM budget) and
   boot it as in `docs/IMPORT-AND-BOOT.md`. EXT-NAT1 must be in NAT mode.
2. On INET: `show ip interface brief` (Ethernet1/1 has an address), `show ip route 0.0.0.0` (distance 254),
   `ping example.com`.
3. On PC1, BR1-PC1, BR2-PC1 and REMOTE1: `nslookup example.com`, `ping -c 3 example.com`,
   `wget -q -O - http://example.com/`.
4. On CORE1, ACC1, BR1-R1 and ISP1: `ping example.com`.
5. On ANSIBLE1: `ansible-playbook playbooks/verify_golden.yml`; the area "Real Internet" must show PASS lines.
6. Exercises that touch the change: M18, M21, T33 and T34.

## S7-1 Independent QA audit — 2026-12-23

**Status**: merged (PR 24, merge commit ef99252), release 1.0.0. Gates 57 PASS / 0 FAIL / 1 PENDING / 0 N/A
(`reports/validation-stage7.md`; PENDING is G58, the exam date), self-test 180/180, yamllint clean, determinism
3 PASS, 299 relative links with 0 broken. Findings: 0 critical, 2 major, 5 minor (`reports/qa-audit.md`).

**Done**
- All brief items: gates re-run and the build compared with the committed files; blueprint against the official PDF;
  configurations (syntax, cross-device consistency, feature-support claims); 10 modules and 10 tickets drawn with a
  seed (D-315); documents; repository hygiene, licences, README and CI.
- QA-01 (major): M22 renews the DHCP clients of the DAI VLANs right after the switch configuration; LAB-STATES and the
  boot guide name the step for the way back to golden and for a switch reload (D-312).
- QA-02 (major): the WLC1 certificate command left the day-0 configuration and became boot-guide step 5.3 in EXEC
  mode, checked with `show wireless management trustpoint`; capstone, Command Reference, R13, F60, F92 and the
  inventory notes corrected (D-311, D-314).
- QA-03 and QA-07 (minor): README node table; licence field of the Word renderer's npm files.
- Version 1.0.0: inventory, every generated header, both CML files, CHANGELOG `[1.0.0]`, README status (D-313).

**Decisions**: D-311 to D-316.

**Open issues**
- No CML test has been run, so nothing is proven on real devices (R43); CHANGELOG and README say so.
- G58 PENDING until the owner gives the exam date (steps in the S5-5 entry below).
- Author name, GitHub owner and licences are the unconfirmed defaults of D-307; a licence change also touches
  `generator/word/package.json` and `package-lock.json`.
- QA-04 to QA-06 stay open as roadmap items (D-316): a host-route ticket, a PortFast ticket and a DNS record fault in
  M19; the T36 ACL sequence numbers, vty lines and day-0 key generation to watch in the first CML test; no gate for
  commands in the wrong CLI mode.

**Exact next steps**
1. Owner merges the pull request.
2. After the merge: tag `v1.0.0` on the merge commit (not before; brief Stage 7) and, if wanted, make the repository
   public (GitHub settings list in the S6-1 entry).
3. Owner's CML tests, then the fix loop (1.0.x).

**How the owner tests it in CML**
1. Import `cml/ccna-v2-ent60-golden.yaml` again (both CML files changed: WLC1 configuration and the start-state
   bundle); boot as in `docs/IMPORT-AND-BOOT.md`.
2. Section 5.3: on the WLC1 console run `show wireless management trustpoint`, then the `wireless config vwlc-ssc ...`
   line in privileged EXEC mode, then the show command again; both lines should say "Available", and AP1 should join
   (`show ap summary`).
3. M22: `ansible-playbook playbooks/module_start.yml -e module=M22`, configure as in `labs/M22-layer2-security/
   solution.md` tasks 1 to 3, run the renewal of task 4 on the clients, then check
   `show ip dhcp snooping binding` and that PC1 still pings its gateway; restore with `-e module=golden` and renew again
   as in `labs/LAB-STATES.md` section 5.
4. Report PASS/FAIL per step in the project chat; failures go to the fix loop.

## S6-1 GitHub packaging — 2026-12-23

**Status**: merged (PR 23, merge commit 562b936). Gate results are in `reports/validation-stage6.md`.

**Done**: README (all brief items), `docs/ai-build-process.md`, `LICENSE`, `LICENSE-docs`, `CONTRIBUTING.md`, CHANGELOG `1.0.0-rc`, `make links` plus CI step. `.gitignore`, `.editorconfig`, `.yamllint` and the CI workflow existed already and were kept.

**Decisions**: D-307 to D-310 (defaults for owner name, GitHub owner and licences are unconfirmed).

**Open issues**
- Nothing of Stages 2 to 4 is proven in CML (R43); the README says so. G58 stays PENDING (exam date).
- External links are not fetched by CI (D-309).

**Settings the owner changes on GitHub (not done by Claude)**
1. Visibility: make the repository public when ready (after the Stage 7 audit is recommended).
2. About box: description, for example "Reproducible 60-node Cisco Modeling Labs 2.11 lab for CCNA 200-301 v2.0 with 40 troubleshooting tickets, Ansible and AI-Ops exercises".
3. Topics: `ccna`, `cisco`, `cisco-modeling-labs`, `cml`, `networking`, `ansible`, `network-automation`, `troubleshooting`, `ospf`, `ipv6`.
4. Social preview image (optional): export `design/topology.svg` as PNG.
5. Settings, Pages: not needed. Branch protection on `main` requiring the `validate` check: recommended.
6. Check the author name, GitHub owner and licences of D-307, then tag releases only in Stage 7 (`v1.0.0`).

**Exact next steps**: owner merges; Stage 7 independent QA in a new thread; owner CML tests.

## S5-5 Exam Map and Study Plan — 2026-12-23

**Status**: complete except for the calendar, which needs the exam date of the owner; pull request open. It is merged without the date, because the plans for 6, 8 and 12 weeks make the book usable now; the calendar follows as a small pull request. Gates 57 PASS / 0 FAIL / 1 PENDING / 0 N/A (`reports/validation-stage5.md`, new G57 and G58; PENDING is G58, because the exam date is missing), self-test 180/180, yamllint and ansible-lint clean, two builds byte-identical.

**Done**
- `docs/dist/05-Exam-Map-and-Study-Plan.docx` (277 KiB) and `.pdf` (573 KiB): 65 pages.
- Chapter 2: the exam in short, weights, verbs, and each of the 52 leaf items with its sections in documents 01 and 02 and its exercises.
- Chapter 3: 86 steps, about 91 hours, in six parts; pace table for 6 to 16 weeks; what to leave out when time is short; the last week and the exam day. Without a date section 3.5 has plans for 6, 8 and 12 weeks, with a date it has a calendar.
- Chapter 4: readiness checklist, two columns for points, a proof for each leaf item, result table and weekly check.
- Chapters 5 to 8: client commands for Windows, macOS and Linux with six cases; wireless principles with calculations; IPsec VPNs with the values of the lab tunnel; agentic AI, 20 prompt drills and five reviews. Chapter 9 has all answers, chapter 10 the sources.
- Written by `generator/examplan.py` from `plan.yml`, `readiness.yml`, `concepts.yml`, the inventory and `ai-ops/`. Gates G57 (content) and G58 (plan, minutes, order, calendar) with 20 self-test faults.
- The calendar was tested in scratch copies with 3 February, 15 March and 30 June 2027; a date before version 2.0 starts (20 January 2027) stops the build, as intended.
- Documents 01 to 04, the CML files and the inventory (0.17.0) did not change (D-306): no new import.

**Decisions**: D-298 … D-306 in DECISIONS.md.

**Open issues**
- The exam date of the owner is missing (D-298). Until it is in, G58 stays PENDING and section 3.5 has week plans. Never fill in a guessed date.
- The minutes of the plan are estimates (R49). Facts of the exam can change (R48).
- Nothing of Stages 2 to 5 is proven in CML yet (R43). Checked with the schema validator and in LibreOffice, not in Microsoft Word (R44).

**Exact next steps**
1. Owner: name the exam date. Stage 6 does not wait for it.
2. When the date is in, on a new branch from main: write it into `exam_date:` of `generator/templates/guides/05-Exam-Map-and-Study-Plan/plan.yml`, and set `edition:` to the day of the new edition. Run `make build docs`, look at section 3.5, run `make selftest` and `make validate` (expected 58 PASS / 0 FAIL / 0 PENDING), add an entry here, open a pull request.
3. Stage 6 Packaging. It needs the author name for the README and the choice of licence from the owner.
4. Owner: the CML tests of Stage 2, Stage 3 and Stage 4 are still open, in this order.

**How the owner tests this**: no CML test for this package alone. Open the .docx in Word: contents with page numbers, tables of chapter 2, checklist of chapter 4, both figures in chapters 6 and 7. Fill in the first column of the checklist on paper before the first study day.

## S5-4 Troubleshooting Solutions — 2026-12-23

**Status**: merged (PR 21). Gates 56 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage5.md`, new G56), self-test 160/160, yamllint and ansible-lint clean, two builds byte-identical. The answers passed the offline gates; no ticket has been injected in CML yet, and chapter 1 says so.

**Done**
- `docs/dist/04-Troubleshooting-Solutions.docx` (180 KiB) and `.pdf` (770 KiB): 130 pages.
- Chapters 1 to 3, without answers: how to use the book and score a ticket; how to judge a cause, a proof and a different repair; eight kinds of evidence with commands of this lab.
- Chapters 4 to 6: T01 to T40 with the section numbers of the workbook. Each answer has the cause of each fault with the command and the output line that proves it, the reason, the evidence with marked lines, the difference from the golden configuration, the repair with a reason for each line, the lines to see after the repair, and the exam lesson with the sections to study again.
- Chapter 7: all 66 causes in one table. Chapter 8: the same faults by kind, by symptom and by the command that proved them.
- The solutions of the tickets now answer all 266 commands of the evidence lists (D-289). The solutions of T04, T29, T32 and T40, the SAMPLE of T23, module M20 and section 3.1 of the Command Reference had mistakes and are corrected (D-295, CHANGELOG).
- Written by `generator/solutions.py` from `tickets/solutions/*.md` and `answers.yml` (D-290 to D-294). Gate G56 with twelve self-test faults, and one more for G47.
- Documents 01, 02 and 03 have new files: corrected text in 01 and 02, and a command now stays on the page of its output in all guides (D-292). The Lab Guide has 254 pages.
- The CML files and the inventory (0.17.0) did not change (D-297): no new import.

**Decisions**: D-289 … D-297 in DECISIONS.md.

**Open issues**
- Nothing of Stages 2 to 5 is proven in CML yet (R43). A proof line can look different on the image (R47): send the ticket, the command and the output.
- After a change of a ticket: a proof line that no longer fits stops the build and names the ticket; correct `answers.yml`, then `make build docs`.
- Checked with the schema validator and in LibreOffice, not in Microsoft Word (R44).

**Exact next steps**
1. S5-5 Exam Map and Study Plan (`05-Exam-Map-and-Study-Plan.docx`), the last package of Stage 5. It needs the exam date from the owner.
2. Owner: the CML tests of Stage 2, Stage 3 and Stage 4 are still open, in this order. For Stage 4 solve T01, T08, T14, T27 and T35 with the workbook, then compare with this book.

**How the owner tests this**: no CML test for this package alone. Open the .docx in Word: contents with page numbers, a click on a ticket number in chapter 7 jumps to its answer, each answer starts on a new page, and the proof lines have a yellow ground. In the Stage 4 test compare the marked lines with the output of the devices and report each one that differs.

## S5-3 Troubleshooting Workbook — 2026-12-23

**Status**: done; merged (PR 20). Gates 55 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage5.md`, new G55), self-test 147/147, yamllint and ansible-lint clean, two builds byte-identical. The tickets passed the offline gates; none of them has been injected in CML yet, and chapter 1 says so.

**Done**
- `docs/dist/03-Troubleshooting-Workbook.docx` (131 KiB) and `.pdf` (602 KiB): 107 pages.
- Chapter 1: how to work on a ticket (inject, reproduce, collect, repair, verify, restore), what the last lines of the playbooks mean, the five tickets with a manual step. Chapter 2: a process of seven steps, one case solved from start to end, the approaches bottom-up, top-down, divide and conquer, follow the path and compare configurations with commands of this lab, first commands by layer, the characters of ping and traceroute. Chapter 3: syslog format, the table of severities 0 to 7, what each device sends to SYSLOG1, 21 messages with the first command to type.
- Chapters 4 to 6: T01 to T40 by level, two pages each: the mail, scope, start, evidence to collect and acceptance on the first, a worksheet, check and restore, and reading in documents 01 and 02 on the second. Chapter 7: 120 hints. Chapter 8: progress log and tickets by blueprint leaf (41 of 52 leaves have a ticket; the table names the module for the others).
- No answers: the cause, the repair and the exam lesson of each ticket belong to document 04 (S5-4).
- Written by `generator/workbook.py` from `tickets/*/ticket.md` (D-280 to D-285). Gate G55 and eleven self-test faults (D-286).
- One correction in the Command Reference, section 3.3.6: `%OSPF-4-DUP_RTRID1` (D-287). Its .docx and .pdf are new; the Lab Guide files are unchanged.
- The CML files and the inventory (0.17.0) did not change (D-288): no new import.

**Decisions**: D-280 … D-288 in DECISIONS.md.

**Open issues**
- Nothing of Stages 2 to 5 is proven in CML yet (R43). A ticket that behaves differently on the CML server is corrected in `generator/templates/tickets/` or the registry, then `make build docs`.
- The times for L1 and L2 (15 and 25 minutes) are a suggestion, not a measurement (D-283).
- The repository itself holds the answers; the book says which files to leave closed (R46).
- Checked with the schema validator and in LibreOffice, not in Microsoft Word (R44).

**Exact next steps**
1. S5-4 Troubleshooting Solutions (`04-Troubleshooting-Solutions.docx`): root cause, evidence, repair, verification and exam lesson of each ticket, from `tickets/solutions/`. Use the same chapter and section order as this book (4 to 6), so that ticket T08 is section 4.8 in both.
2. S5-5 Exam-day pack needs the exam date from the owner.
3. Owner: the CML tests of Stage 2, Stage 3 and Stage 4 are still open, in this order. For Stage 4 use this book: T01, T08, T14, T27 and T35.

**How the owner tests this**: no CML test for this package alone. Open the .docx in Word: contents with page numbers, a click on a ticket number jumps to the ticket, each ticket starts on a new page and its notes on the next one. The Stage 4 CML test is the real test of the book: solve one ticket of each level with it and note every step that was unclear.

## S5-2 Command Reference — 2026-12-23

**Status**: done; merged (PR 19). Gates 54 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage5.md`, new G54), self-test 136/136, yamllint and ansible-lint clean, two builds byte-identical. The book comes from configurations that pass the offline gates; nothing in it is proven in CML, and its first chapter says so.

**Done**
- `docs/dist/02-Command-Reference.docx` (179 KiB) and `.pdf` (897 KiB): 114 pages, 79 entries, 458 commands (237 configuration, 114 show and EXEC, 107 Linux and Ansible).
- Each entry: blueprint leaves and use in this topology; commands with mode, syntax, effect on a named device and the devices that use them; configuration block to paste; verification with the value to look for; troubleshooting (symptom, command that reveals it, cause and repair). 37 SAMPLE outputs come from the checks of the modules and tickets.
- Front chapter: modes and prompts, placeholders, table by symptom, table by blueprint leaf (52 of 52). Chapters 1 to 5 are the exam domains and section 3.3 is objective 3.3; chapter 6 holds supporting commands; chapter 7 is the index of all commands with the modules that practise them.
- Sources `docs/src/02-Command-Reference/`, written by `generator/cmdref.py` from the registry `generator/templates/guides/02-Command-Reference/domain-N.yml` (D-272 to D-277). Format of the registry: `generator/README.md`.
- Gate G54 and ten self-test faults. Renderer: unnumbered chapter, contents with three levels, line breaks in cells; PDFs stay when the .docx did not change (D-278). The Lab Guide files are unchanged.
- The CML files and the inventory (0.17.0) did not change (D-279): no new import.

**Decisions**: D-272 … D-279 in DECISIONS.md.

**Open issues**
- Nothing of Stages 2 to 5 is proven in CML yet (R43). The syntax lines show the forms of this lab, not every option of IOS XE (R45).
- After each fix loop or a new command in any exercise: a new command without a row in the registry stops the build and names the command; add the row, then `make build docs`.
- Checked with the schema validator and in LibreOffice, not in Microsoft Word (R44).

**Exact next steps**
1. S5-3 Troubleshooting Workbook (`03-Troubleshooting-Workbook.docx`): troubleshooting method, syslog severity table and all 40 tickets without answers (the answers are S5-4). It can point to the entries of this book by section number.
2. Owner: read one entry (for example 3.3.1 Neighbor adjacencies) and say whether depth and style fit.
3. Owner: the CML tests of Stage 2, Stage 3 and Stage 4 are still open, in this order.

**How the owner tests this**: no CML test for this package. Open the .docx in Word: contents with page numbers, a click on a section number jumps to the entry, long tables repeat their header row. During the CML tests keep the book open: paste a block, run the command of the Verify table and compare.

## S5-1 Lab Guide, first package of Stage 5 — 2026-12-23

**Status**: done; merged (PR 18). Gates 53 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage5.md`, new G52 and G53), self-test 126/126, yamllint and ansible-lint clean, two builds byte-identical. The guide is generated from configurations that pass the offline gates; nothing in it is proven in CML, and the guide says so on its first page of text.

**Done**
- `docs/dist/01-Lab-Guide.docx` (833 KiB) and `.pdf` (1.9 MB): 252 pages, title page, contents with page numbers, numbered headings, header with the chapter, footer with version and page, tables with repeated header rows, three figures.
- Content: 1 About, 2 Topology, 3 Addressing, 4 Import and boot, 5 Working with the lab, 6 to 10 the 24 modules by exam domain (goal, devices and links, start state, tasks, success criteria, configuration walkthrough, verification, common mistakes), 11 Capstone, 12 Blueprint coverage (52 leaves with module, tickets, captures, Ansible and AI-Ops exercises).
- Sources in `docs/src/01-Lab-Guide/` (36 Markdown files, `guide.yml`, figures), written by `generator/guides.py` and `generator/figures.py` (D-265 to D-267). New text: goals and 120 common mistakes in `generator/templates/guides/01-Lab-Guide/modules.yml`.
- Shared pipeline for S5-2 to S5-5 (D-264, D-268, D-269): `make docs-tools` once per sandbox, then `make build docs`. Details for the next package are below.
- Gates G52 (sources) and G53 (rendered files), nine self-test faults, Node in CI (D-270). R43, R44.
- Two wording fixes in the solutions of M15 and M19. The CML files and the inventory (0.17.0) did not change (D-271): no new import.

**Decisions**: D-264 … D-271 in DECISIONS.md.

**Open issues**
- Nothing of Stages 2 to 4 is proven in CML yet (R43). After each fix loop run `make build docs` and send the new files.
- The .docx was checked with the schema validator and in LibreOffice, not in Microsoft Word (none in the sandbox). Page numbers in the contents can be off by a page in Word (R44).
- The capstone solution is not printed: 2,326 lines in `labs/capstone/solution.md`.

**How S5-2 to S5-5 use the pipeline**
1. Put templates in `generator/templates/guides/<guide>/` with `guide.yml.j2` (title, subtitle, date, facts, notices; copy the one of the Lab Guide) and write `docs/src/<guide>/` from `generator/guides.py` (`guide_docs`, `SRC_DIRS`).
2. `python generator/docs.py` renders every folder of `docs/src/` that has a `guide.yml`; `docs/dist/manifest.json` gets one entry per guide.
3. Add the content checks of the guide next to G52; G53 checks every guide in the manifest.
4. The Markdown subset and its limits are in the docstring of `generator/mddoc.py`; an unknown construct stops the render.

**Exact next steps**
1. Owner: review and merge the S5-1 pull request; read one module of the guide and say whether depth and style fit, before four more documents use it.
2. S5-2 Command Reference (`02-Command-Reference.docx`).
3. Owner: the CML tests of Stage 2, Stage 3 and Stage 4 are still open, in this order.

**How the owner tests this**: no CML test for this package. Open the .docx in Word: the contents must show page numbers, a click on an entry must jump to the heading, and tables that cross a page must repeat their header row. The guide itself is the script for the open CML tests: chapter 4 for the Stage 2 test, then any three modules for Stage 3.

## S4-5 AI-Ops, last package of Stage 4 — 2026-12-23

**Status**: done; merged (PR 17). Gates 51 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage4.md`, new G51), self-test 117/117, yamllint and ansible-lint clean, two builds byte-identical. Nothing ran in CML: exercise X01 ran with the real Ansible and `sanitize.py` against simulated devices, and the AI answers are written for the exercises (SAMPLE).

**Done**
- `ai-ops/agentic-ai.md` (leaf 5.1): script, assistant and agent; the loop observe, reason, act with the tools of this lab; one case played by hand (T15, where the right action is no change); guardrails and where each one is enforced; levels of autonomy and the content of an approval request; the audit log and the records an agent cannot change; risks; six questions with answers.
- `ai-ops/prompt-drills.md` (leaf 5.2): P01-P20 "select the best prompt", five for each component (data classification, output format, persona, instructions), four options each, a reason for every option.
- `ai-ops/output-reviews.md`: R01-R05, AI answers on T19, T01, T27, T26 and T08 with 23 numbered statements to judge against the evidence, and the repair to approve.
- `ai-ops/sanitize.py`: removes passwords, keys, hashes, SNMP communities, certificates, serial numbers, e-mail and public addresses; `--strict` also private addresses, MAC addresses and user names; `--map` and `--restore` bring the addresses back into an answer; `--check` for the last look (D-257, D-258). On ANSIBLE1 in `~/lab/ai-ops/`.
- `ai-ops/assisted-troubleshooting.md` and `-answers.md`: exercise X01 on T14: collect, clean, prompt, judge six statements on the devices, approve, repair, verify, record, restore (D-261).
- Generated from the registry `aiops:` in `inventory/lab.yml` (0.17.0) and `generator/templates/ai-ops/` by `generator/aiops.py` (D-256). Gate G51 (D-259, D-260); G50 plays X01; self-test +12 faults; CI also compares `tickets/` and `ai-ops/` after a build.
- `design/coverage-matrix.csv` rows 2.4, 3.2.b, 5.1 and 5.2; F176-F179; R41, R42, R24.

**Stage 4 exit criteria** (01_STAGE_BRIEFS.md): coverage matrix updated (52 of 52 leaves with a hands-on task, tickets T01-T40, captures C01-C10, Ansible A01-A06 and AI-Ops named in their rows; G31, G32, G47, G48, G49, G51); gates PASS. The gate of the stage, the owner's CML test of 5 tickets, is open.

**Decisions**: D-256 … D-263 in DECISIONS.md.

**Open issues**
- `sanitize.py` knows formats, not meaning: descriptions, banners and names stay, and a format it does not know can slip through (R41).
- The golden and base YAML changed (ANSIBLE1 carries the script; user-data about 530 KB, R24): import the new files before you use X01, or copy `ai-ops/sanitize.py` to `~/lab/ai-ops/` by hand.
- Nothing of Stage 4 is proven in CML yet.

**Exact next steps**
1. Owner: review and merge the S4-5 pull request. Then all Stage 4 packages are merged.
2. Stage 5 plan (the five .docx guides).
3. Owner: the Stage 2 CML test, the Stage 3 gate test (3 modules) and the Stage 4 gate test (5 tickets, for example T01, T08, T14, T27 and T35) are open, in this order.

**How the owner tests this in CML** (with the golden lab from this pull request imported and `verify_golden.yml` passing; on ANSIBLE1 in `~/lab`)
1. `python3 ai-ops/sanitize.py --help` prints the help. Then `ansible-playbook playbooks/collect_show.yml` and `python3 ai-ops/sanitize.py --strict backup/*/CORE1.cfg | less`: no `LabOnly-` value and no address may be left (masks stay).
2. Work through `ai-ops/assisted-troubleshooting.md` (45 minutes); it ends with `TICKET-VERIFY T14 PASS` twice.
3. Send back: every line of real output that still held a secret after `sanitize.py` (describe the format, not the value), and the output of `show ip route 10.22.0.0` and `ping 10.255.5.1` from EDGE2.

## S4-4 Ansible exercises (A01-A06) — 2026-12-23

**Status**: done; merged (PR 16). Gates 50 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage4.md`, new G49 and G50), self-test 105/105, yamllint and ansible-lint clean, two builds byte-identical. Nothing ran in CML: the playbooks and every documented command ran with the real Ansible against simulated devices, so device behaviour is Expected (F170-F175).

**Done**
- `labs/ansible/`: index with the playbook reference (options, evidence sets, folders), `AD-HOC.md` (25 read-only ad-hoc commands sorted by blueprint leaf, all five domains) and 6 exercises with `README.md` and `answers.md`: A01 ad-hoc questions with patterns and conditions, A02 reading failed runs, A03 evidence before and after a change, A04 backups to SFTP1 over SCP and SFTP, A05 drift and rollback from the SFTP1 backup, A06 ticket T08 from inject to restore (D-251, D-255).
- `ansible/playbooks/collect_show.yml` extended (D-248, D-254): evidence sets `-e collect_set=` (baseline, l2, ospf, fhrp, services, security, wireless, logs), `-e ticket=Txx`, `-e collect_label=`, `INDEX.txt`, verdict `COLLECT-SHOW PASS|FAIL`, show and dir commands only. The old options and defaults still work; module M23 describes the new playbook.
- `ansible/playbooks/backup_config.yml` new (D-250, D-252): the device sends its configuration to `~/backups/<run>/` on SFTP1 over SCP (default) or SFTP, or ANSIBLE1 uploads it (always for INET, ISP1, ISP2); every file is read back and compared, `SHA256SUMS` and a report are written, verdict `BACKUP-CONFIG PASS|FAIL`.
- `ticket_inject.yml` and `ticket_restore.yml` (`-e ticket=Txx`) exist since S4-1 and are unchanged; G50 now runs them end to end (inject, evidence, repair, verify, restore) for T08.
- Registry `automation:` in `inventory/lab.yml` (0.16.0), `generator/automation.py`, templates `generator/templates/labs/ansible/`, generated `ansible/playbooks/vars/netops.yml`. ANSIBLE1 carries the new files (user-data about 504 KB, R24); SFTP1 links `/backups` (D-253).
- Gate G49 (static: sets, commands, options, documents, coverage) and gate G50 (dynamic, D-249): `generator/iossim.py` simulates the 18 Cisco devices and SFTP1 over SSH; about 95 documented commands run and print their SAMPLE, and four fault cases must end as FAIL or WARN. Self-test +10 faults; it now runs four cases at a time (`--jobs`).
- `design/coverage-matrix.csv` rows of 10 leaves name the exercises; F170-F175, R39, R40, R24 updated.

**Decisions**: D-248 … D-255 in DECISIONS.md.

**Open issues**
- Nothing proven in CML: the questions IOS asks during `copy running-config scp://...` (R39), the SFTP client without `ip ssh source-interface` (F171), `configure replace` from a plain backup file (F174), run times on real devices (R40).
- The ANSIBLE1 user-data grows with every playbook (R24); `gz+b64` encoding would shrink it if CML refuses the import.

**Exact next steps**
1. Owner: review and merge the S4-4 pull request.
2. S4-5 AI-Ops, the last package of Stage 4, then the Stage 5 plan.
3. Owner: the Stage 2 CML test and the Stage 3 gate test are still open; the Stage 4 gate test (5 tickets) needs the golden lab to pass first.

**How the owner tests this in CML** (with the golden lab from this pull request imported and `verify_golden.yml` passing; run everything on ANSIBLE1 in `~/lab`)
1. `ansible-playbook playbooks/collect_show.yml -e collect_set=ospf` must end with `COLLECT-SHOW PASS: 7 of 7 device(s) complete`.
2. `ansible-playbook playbooks/backup_config.yml` must end with `BACKUP-CONFIG PASS: 15 of 15 configuration(s) on SFTP1, read back and compared`. Then repeat it with `-e backup_protocol=sftp -e backup_target=CORE1`.
3. Work through A05 (the rollback) and A06 (the ticket) from `labs/ansible/`.
4. Send back: the last 25 lines of each run, `reports/backup_config-*.txt`, and for a failed copy the console text of `copy running-config scp:` typed by hand on that device (the questions IOS asks).

## S4-3 Packet capture exercises (C01-C10) — 2026-12-22

**Status**: done; pull request open. Gates 48 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage4.md`, new G48), self-test 95/95, yamllint clean, two builds byte-identical. No capture was taken in CML: every decode is SAMPLE (tshark 4.2.2 output for frames built from the design) and CML capture behaviour is Expected (F157-F169).

**Done**
- `labs/captures/`: an index (how a CML 2.11 link capture works, capture versus display filters, analysis workstation, exercise table, what the SAMPLE decodes are, restore) and 10 exercises, each with `README.md` (Blueprint, Capture points, Before you start, Steps, Questions, Restore, Success criteria) and `answers.md` (one tshark command and its SAMPLE per answer, device evidence commands, exam lesson): C01 DHCP DORA through two relays (access link and VLAN 900, giaddr, hops, option 82, broadcast flag), C02 ARP for the HSRP gateway, C03 OSPF hellos and the DR election on VLAN 900 plus the EDGE1 - BR1-R1 point-to-point link, C04 HSRP version 2 / HSRP IPv6 / VRRPv3 on the CORE1 - ACC1 trunk, C05 DNS records, a forwarded query and the AXFR to DNS2, C06 TACACS+ decoded with the lab key, C07 LACP on Po1 and a restarted Po2 member, C08 Rapid PVST+ BPDUs per VLAN, C09 IPv6 RA from the HSRP virtual link-local address and SLAAC with DAD, C10 PAT and static NAT on the inside, outside and DMZ links of EDGE1. 54 questions; leaf 2.4 on every exercise (D-246).
- Generated like modules and tickets (D-239): registry `captures:` in `inventory/lab.yml` (0.15.0), `generator/captures.py`, templates in `generator/templates/labs/captures/`. The registry names each capture point by node and interface; the link, peer, file name, BPF filter and stop limits in the documents come from it.
- Gate G48 (D-243): registry, document sections and tables, G45 document rules, shutdown/no shutdown pairing, coverage rows, and the proof of every answer key: scapy builds the frames from the inventory in a temporary folder, the real tshark runs each documented command (47 commands, 208 SAMPLE lines must match), and tcpdump checks that each of the 15 BPF filters keeps all 106 frames of its point. Nothing synthetic or captured is committed (D-241). Self-test +7 faults (wrong SAMPLE row, unknown tshark field, missing `no shutdown` in Restore, coverage row without its exercise, trunk filter on a UDP port, point on an uncabled interface, brief topic without an exercise).
- Toolchain (D-240): `scapy==2.8.0` in `requirements.txt`; `make service-tools` installs `tshark` and `tcpdump` (CI runs it before the gates).
- Placeholders are named in the documents (D-245): MAC addresses, IDs, client ports, option 82 module/port bytes, STP cost and port number, the TACACS+ line name; each answer gives the show command for the real value. Facts no source documents are not asserted (D-247).
- `design/coverage-matrix.csv` rows of 17 leaves name the exercises; feature support F157-F169 with sources S-CMLPCAP, S-PCAPFILTER, S-RFC2131, S-RFC3046, S-UDHCPC, S-OPT82FMT, S-HSRPFAQ, S-HSRP6NX, S-IP6FHRP, S-RFC5798, S-RFC4861, S-RFC4291, S-RFC2464, S-RFC5340, S-8021AX, S-RFC8907. G39 accepts the protocol multicast groups in design documents.

**Decisions**: D-239 … D-247 in DECISIONS.md.

**Open issues**
- Nothing proven in CML: the capture pane, BPF filters on IOL-L2 trunks (F159), several captures at the same time (F158, fallback: repeat the trigger per capture point), and every on-the-wire detail of F160-F169.
- The project Context held no .pcapng file, so no exercise was checked against an earlier real capture (D-241).
- IOL-L2 numbering in option 82, LACP and STP BPDUs is unknown (placeholders in the SAMPLE).

**Exact next steps**
1. Owner: review and merge the S4-3 pull request.
2. S4-4 Ansible (ad-hoc examples, evidence collection, backups to SFTP1), then the AI-Ops package of Stage 4.
3. Owner: the Stage 2 CML test and the Stage 3 gate test are still open; the Stage 4 gate test (5 tickets) needs the golden lab to pass first.

**How the owner tests this in CML** (with the golden lab running and `verify_golden.yml` passing)
1. Run C01, C04, C07 and C09 from `labs/captures/` (two capture points at once, a trunk filter on MAC addresses, an LACP member restart, the HSRP IPv6 RA): start each capture point as its Steps say, trigger the traffic, download the PCAP files under the names given.
2. On your computer run the tshark commands of `answers.md` (or the same display filters in Wireshark) and compare with the SAMPLE blocks: the fields the answers explain must match; MAC addresses, IDs and ports differ by design.
3. Do the Restore section of each exercise, then `ansible-playbook playbooks/verify_golden.yml` on ANSIBLE1; expect `VERIFY-GOLDEN PASS`.
4. Send back: whether two captures ran at the same time, every SAMPLE field that differs (with the tshark output), whether C08's trunk showed an IEEE BPDU, whether C01 showed one or two OFFERs, and the PCAP files if you want them checked here (they stay out of the repository).

## S4-2 Tickets T21-T40 (L2 and L3) — 2026-12-21

**Status**: done; merged (978bc8e). Gates 47 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage4.md`), self-test 88/88, yamllint and ansible-lint (production, in G29) clean, two builds byte-identical. The Stage 2 CML test and the Stage 3 gate test are still pending: every device output in the tickets is SAMPLE and every ticket behaviour is Expected (F146-F156, R36-R38). With S4-2 all 40 tickets of the brief are `ready`.

**Done**
- 20 tickets under `tickets/` (`T21-core2-dcsw1-port-channel` ... `T40-dns-names-fail`), generated like S4-1 (D-217) from `inventory/lab.yml` (`tickets:`), `design/ticket-themes.csv` and the templates in `generator/templates/tickets/T21` ... `T40`; same `ticket.md`, `solutions/Txx.md`, `inject.cfg` and `restore.cfg` layout; `tickets/README.md` now explains the three levels.
- 14 L2 tickets, two related faults on one path (D-230): T21 port channel CORE2-DCSW1 (LACP passive on both ends, one member out of the bundle), T22 HSRP VLAN 60 in INIT on CORE2, T23 PHONE2 voice (voice VLAN and port-security maximum), T24 HV1 trunk (VLAN 50 and a port-channel member), T25 option 82 + DHCP snooping on the VLAN 20 phones (relay trust on both cores, snooping trust on the ACC1 uplink to CORE2; D-231), T26 DAI on ACC2 plus a static PC4 address (D-236), T27 printer swap (sticky address, err-disable recovery; first use of `pre_triggers`), T28 RA guard policies on ACC2, T29 storm control on ACC1, T30 OSPFv3 router ID on DCSW1 (D-232), T31 DR of VLAN 900 moved to EDGE2 (D-233), T32 EDGE2 admin login (TACACS+ key, VTY ACL 10 entry), T33 HQ PAT (inside interface, NAT-INSIDE entry), T34 www from the Internet (ACL 120 entries, DMZ-IN reply entry).
- 6 L3 exam-style tickets, three faults on several devices or hosts and a `Time box: N minutes` line (25-35 minutes, D-228, D-230): T35 CORE2 backups and copies (TACACS+ server address, SCP server, SFTP1 directory owner; D-237), T36 NMS1 polling (CORE1 ACL 20, ACC3 SNMPv3 user, NMS1 address; D-234), T37 syslog (CORE1 trap level and facility, ACC1 logging host), T38 AP1 join (CORE1 trunk VLAN 99, option 43 address, AP1 port VLAN), T39 Branch-1 (OSPF network type, snooping trust on BR1-SW1, BR1-R2 pool gateway; D-233), T40 names (ACL 120 DNS reply entry, CNAME and MX targets without the trailing dot on DNS1, DNS2 refresh; D-235).
- Faults on 13 Cisco devices (ACC1, ACC2, ACC3, BR1-R1, BR1-R2, BR1-SW1, CORE1, CORE2, DCSW1, EDGE1, EDGE2 and, for the evidence only, the others of each path) and host steps on PC4 and NMS1 (console, pause) and SFTP1, DNS1, DNS2 (SSH with `sudo -S`, D-224). No fault cuts ANSIBLE1's privileged login to a ticket device: AAA faults fall back to the local account, VTY ACL faults keep the ANSIBLE1 entry (D-225).
- Framework (D-226 ... D-229): simulator single-value lines for 14 more keys; access lists edited by sequence number (`10 permit ...`, `no 20`), order-aware configuration comparison, and each fix replayed in the same simulator run as its fault (`tickets.fixed_tree`); registry keys `pre_triggers` (play 2/5 of `ticket_inject.yml`) and `timebox` (L3 only, 10-60 minutes, in ticket.md and the inject report); new known commands (`clear port-security sticky interface`, `show ip arp inspection interfaces`, `clear ipv6 ospf process`, `show ipv6 ospf neighbor detail`, `show ip dhcp snooping statistics`, `chown`).
- Gate G47 now covers 40 tickets: 85 ticket checks and probes PASS on their SAMPLE and FAIL on the fault SAMPLE and on empty output, 92 fix replays (registry and solution `ios` blocks) turn the faulted configuration into golden, 42 host steps, 80 documents (401 device and 305 host commands, 564 address references, 202 SAMPLE blocks), no inject line in any ticket.md. Self-test +5 faults (88 cases: missing L3 time box, ACL fix without a sequence number, missing pre-trigger, time box line renamed, solution ACL entry without its number).
- Sandbox dry runs without devices (`HOME` in a temporary folder, 5-second timeouts): `ticket_inject.yml -e ticket=T27` ran all five plays including "steps before the fault" and ended `TICKET-INJECT T27 FAIL: 0 of 1 node(s) took the inject steps from ANSIBLE1` as designed for an unreachable node; `-e ticket=T35` printed `Time box: 30 minutes from the DONE line (exam style)` and ended `TICKET-INJECT T35 FAIL: 0 of 2 node(s) ...` (CORE2 unreachable, SFTP1 SSH step exit 2), with the same restore hint.
- Inventory 0.14.0; `design/coverage-matrix.csv` rows of the T21-T40 leaves updated (every `ticket_min2` objective has at least two tickets); feature support F146-F156 with sources S-ACLSEQ, S-ACLORDER, S-OPT82, S-DUPRID, S-RFC2328, S-USM, S-OPT43; risks R36-R38 and R24 (ANSIBLE1 user-data about 456 KB, golden YAML about 874 KB).

**Decisions**: D-225 … D-238 in DECISIONS.md.

**Open issues**
- Nothing proven in CML: every L2/L3 symptom, SAMPLE output and settle time (R37, R34), the ACL sequence numbers and the display order of the entries on IOL (R36), the AAA fallback to the local account (F152), the console host steps on PC4 and NMS1.
- T29 (storm control) and T38 (AP join) are "CML + SAMPLE": the fault and the checks run in CML, the storm counters and the AP join messages are SAMPLE (F44, F58).
- The L3 time boxes are estimates (R38); no run is recorded.
- T36's theme title changed to "NMS1 cannot poll the network devices" (D-234).

**Exact next steps**
1. Owner: review and merge the S4-2 pull request.
2. S4-3 and S4-4 (Ansible: ad-hoc examples, evidence collection, backups to SFTP1; may extend the ticket playbooks), then the AI-Ops package of Stage 4.
3. Owner: the Stage 2 CML test and the Stage 3 gate test are still open; the Stage 4 gate test needs the golden lab to pass first.

**How the owner tests this in CML** (Stage 4 gate: 5 tickets, after `verify_golden.yml` passes on the golden lab)
1. On ANSIBLE1 (`cd ~/lab`), for each of T25, T27, T32, T35 and T40 (three devices on one DHCP path, steps before the fault plus restore triggers, an AAA fault with the local fallback and ACL sequence numbers, an L3 ticket with an SSH host step, an L3 ticket with DNS host steps and a zone retransfer): `ansible-playbook playbooks/ticket_inject.yml -e ticket=Txx`; expect `TICKET-INJECT Txx DONE` (L3 tickets print their time box).
2. Solve from `tickets/<Txx-slug>/ticket.md` against the time box (or apply the solution), then `ansible-playbook playbooks/ticket_verify.yml -e ticket=Txx`; expect `TICKET-VERIFY Txx PASS`.
3. `ansible-playbook playbooks/ticket_restore.yml -e ticket=Txx`, then `ansible-playbook playbooks/verify_golden.yml`; expect `VERIFY-GOLDEN PASS`.
4. Send back the reports `~/lab/reports/ticket_*-Txx-<run>.txt` and `verify_golden-<run>.txt`, the time you needed for each L3 ticket, every line a device rejected, every output line that differs from a SAMPLE block, and every symptom that did not show within the settle time.

## S4-1 Tickets T01-T20 (L1, one fault each) — 2026-12-19

**Status**: done; pull request open, not merged. Gates 47 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage4.md`, new gate G47), self-test 83/83, yamllint and ansible-lint (production, in G29) clean, two builds byte-identical. The Stage 2 CML test and the Stage 3 gate test are still pending: every device output in the tickets is SAMPLE and every ticket behaviour is Expected (F137-F145, R34, R35).

**Done**
- 20 L1 tickets under `tickets/` (`T01-ospf-mtu-exstart` ... `T20-dns-sftp-record`), generated from `inventory/lab.yml` (`tickets:`) and `design/ticket-themes.csv` by `generator/tickets.py` with per-ticket templates in `generator/templates/tickets/Txx/` (D-217):
  - `ticket.md`: user-style symptom, scope, start point, three graded hints (closed `<details>`), evidence to collect, done-when with `ticket_verify.yml`, restore; no inject line (G47 checks for spoilers).
  - `tickets/solutions/Txx.md`: root cause, the evidence lines that prove it (SAMPLE), fix (`ios` blocks with a reason per line, replayed by G47), verification (every ticket check with its pattern and SAMPLE), exam lesson with leaf IDs.
  - `inject.cfg` and `restore.cfg`: the same steps for the console, without Ansible; `tickets/README.md`: workflow, ticket table and the blueprint leaves covered.
- 19 hands-on tickets and one SAMPLE reading exercise (T02, duplex and counters: F24, F54). Faults on 10 Cisco devices (BR1-R1, BR1-R2, BR2-R1, CORE1, CORE2, DCSW1, ACC2, ACC3, EDGE2, ISP2), host faults over SSH (HV1 in T13; DNS1 and DNS2 in T20) and at the console (IOT1 in T03, PC3 in T07, ROGUE1 in T15) (D-224). T04 and T05 were redesigned so their symptom always shows (D-219, D-220); T10 uses ISP2 exclusions, a binding clear and an interface restart (D-221).
- Playbooks (D-218): `ticket_inject.yml`, `ticket_verify.yml` and `ticket_restore.yml` (`-e ticket=Txx`), tasks `ticket_device.yml` and `ticket_step.yml`, filters in `filter_plugins/labstate.py` (`ticket_busy`, `ticket_mark`, `ticket_apply_report`, `ticket_restored`, `ticket_symptom`), vars `vars/tickets.yml`; shipped in ANSIBLE1 user-data like the other playbooks. Sandbox dry runs without devices: T07 verify, T08 and T20 inject and restore ran end to end; inject now ends `TICKET-INJECT <id> FAIL` when a node misses its steps, and the state file keeps the ticket on such nodes.
- Gate G47 (D-222): 20 tickets, 29 ticket checks and probes PASS on their SAMPLE and FAIL on the fault SAMPLE and on empty output, 34 fix replays turn the faulted configuration into golden, 21 host steps, 40 documents (167 device and 145 host commands, 258 address references, 83 SAMPLE blocks). G45 and G47 share one document checker; G45's result is unchanged. Simulator: single-valued trunk allowed lists with `add`/`remove` (D-223). Every leaf of a ticket names it in `design/coverage-matrix.csv` (ticket_themes and hands_on_task, 21 rows updated). Self-test +9 faults (83 cases).
- Inventory 0.13.0; Makefile `STAGE ?= 4`; `labs/LAB-STATES.md` section 6 describes the ticket workflow; theme rows T04, T05, T16, T20 updated; feature support F137-F145 with sources S-OSPFMTU to S-BIND; risks R34, R35, R24 updated (ANSIBLE1 user-data now about 396 KB, golden YAML about 795 KB).

**Decisions**: D-217 … D-224 in DECISIONS.md.

**Open issues**
- Nothing proven in CML: injection and restore on IOL/IOL-L2 (F137), every symptom and SAMPLE output, the Linux bridge on the Alpine ROGUE1 (F141), `sudo -S` over SSH (F144), `rndc` on the running servers (F145).
- T07 has no automated check (console-only PC3); T03, T07 and T15 need console steps typed by a partner or before reading the ticket.
- Settle times are estimates (R34); state outside the configuration (err-disabled port, ARP, DHCP bindings, zone serial) is cleared by restore triggers and host steps, not by configure replace (R35).
- The option-82 + DHCP snooping case of the brief is T25 (L2), in S4-2.

**Exact next steps**
1. Owner: review and merge the S4-1 pull request.
2. S4-2 Tickets T21-T40 (14 L2, 6 L3), then S4-3 and S4-4 (Ansible: ad-hoc examples, evidence collection, backups to SFTP1; may extend the ticket playbooks).
3. Owner: the Stage 2 CML test and the Stage 3 gate test are still open; the Stage 4 gate test needs the golden lab to pass first.

**How the owner tests this in CML** (Stage 4 gate: 5 tickets, after `verify_golden.yml` passes on the golden lab)
1. On ANSIBLE1 (`cd ~/lab`), for each of T01, T08, T10, T15 and T20 (device lines with a prompt answer, a trunk list, provider router plus restore triggers, console host plus err-disable recovery, SSH host steps): `ansible-playbook playbooks/ticket_inject.yml -e ticket=Txx`; expect `TICKET-INJECT Txx DONE` (for T15, type the console steps of `tickets/T15-bpdu-guard-rogue/inject.cfg` on ROGUE1 when the play pauses).
2. Solve from `tickets/<Txx-slug>/ticket.md` (or apply the solution), then `ansible-playbook playbooks/ticket_verify.yml -e ticket=Txx`; expect `TICKET-VERIFY Txx PASS`.
3. `ansible-playbook playbooks/ticket_restore.yml -e ticket=Txx`, then `ansible-playbook playbooks/verify_golden.yml`; expect `VERIFY-GOLDEN PASS`.
4. Send back the reports `~/lab/reports/ticket_*-Txx-<run>.txt` and `verify_golden-<run>.txt`, and every output line that differs from a SAMPLE block or a symptom that did not show within the settle time.

## S3-6 Capstone: rebuild from the base YAML — 2026-12-18

**Status**: done; pull request open, not merged. Gates 46 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage3.md`, new gate G46), self-test 74/74, yamllint and ansible-lint (production, in G29) clean, two builds byte-identical. The Stage 2 CML test is still pending: every device output in the capstone is SAMPLE, and the given pastes, the OSPF typing order and the score run on ANSIBLE1 are Expected (F134-F136, R33). With S3-6 every Stage 3 package is done: M01-M24 and CAP are `ready`.

**Done**
- `labs/capstone/` (CAP, 39 leaves, `start: import-base`), generated from `inventory/lab.yml` (modules entry CAP) by `generator/capstone.py` and `generator/templates/labs/modules/CAP/`:
  - `README.md`: rules, the 13 rebuilt devices with their lines per phase and base management address, the 5 given devices, topology excerpt, start state, phases and time boxes with target times, six tasks (prepare, three phases, score, close the gaps and accept), scorecard, success criteria, run log.
  - `verify.md`: before the clock (given devices and their links), one checkpoint per phase with every scored check, its item and what it looks for (6 checks marked as passing only after a later phase), the automated score with a SAMPLE of the score lines, the 80 reused checks, acceptance with verify_golden.
  - `solution.md`: phase 0 (given pastes, AP1 policy tag), then per phase and device one ios block with a reason per line; G45 replays it on base and gets golden.
- Phases (D-211, D-212): 1 Switching (8 switches, 718 lines), 2 Addressing and routing (13 devices, 563 lines), 3 Services, security and operations (13 devices, 1,045 lines); 120 minutes each; estimated targets 70, 100 and 100 minutes (D-215). The OSPF process and its router ID are typed before the interfaces, the `passive-interface` lines after them (Cisco OSPF guide order).
- `labs/capstone/given/`: INET, ISP1, ISP2, SOHO1, WLC1 from base to golden in golden order (D-213).
- Score (D-214): 20 items, 100 points, pass mark 80, 366 checks (192 golden device checks, 80 reused module checks, 94 probes); filter `lab_score` in `module_verify.yml`. A sandbox run of `module_verify.yml -e module=CAP` without devices first scored 1/100 (best-effort WARNs without output counted as passed); fixed: such a WARN fails, a best-effort WARN of a device that answered is not counted; the run now prints `CAPSTONE-SCORE 0/100 (pass mark 80): FAIL`.
- Gates (D-216): new G46 (given pastes, base/golden node difference, scorecard partition, 8 `lab_score` cases, targets, run log); G45 replays import-base solutions from base; G31 checks module leaves against the coverage rows (11 rows gained CAP). 22 new WHY reasons, two corrected (M08, M09, M11, M17 solutions regenerated). Self-test +9 faults (74 cases).
- Inventory 0.12.0; modules.csv CAP row (39 leaves); feature support F134-F136; risk R33.

**Decisions**: D-211 … D-216 in DECISIONS.md.

**Open issues**
- Nothing proven in CML yet: the given pastes on IOL and on the 9800-CL (F134), the OSPF typing order (F135), the score run on ANSIBLE1 (F136).
- The target times are estimates from the size of the solution; no run is recorded (`capstone.runs: []`).
- Six checkpoint checks pass only after a later phase (marked in verify.md); the PCs and phones get DHCP leases only after phase 3 (R33).
- `module_start.yml -e module=CAP` refuses the capstone on purpose: importing the base YAML is the start.

**Exact next steps**
1. Owner: review and merge the S3-6 pull request (the last Stage 3 package).
2. Owner: Stage 2 CML test (pending), then the Stage 3 gate test of `module_start`/`module_verify` on 3 modules of your choice; a capstone run is optional and gives the first recorded time.
3. Stage 4 plan (tickets T01-T40, Ansible, AI-Ops) after the Stage 3 merges and the owner's go.

**How the owner tests this in CML** (after the golden lab passes)
1. Import `cml/ccna-v2-ent60-base.yaml` and boot it as `docs/IMPORT-AND-BOOT.md` sections 3 to 5.2 describe; wait for `LAB-BOOTSTRAP PASS` on the Ubuntu servers.
2. Paste the five files of `labs/capstone/given/` on the consoles of INET, ISP1, ISP2, SOHO1 and WLC1 in privileged EXEC mode, bind AP1's policy tag (section 5.3), then run "Before the clock" of `labs/capstone/verify.md`. Note any line a device rejects.
3. Run the three phases against the clock, or paste the `solution.md` blocks for a quick functional test; run each phase checkpoint.
4. On ANSIBLE1: `cd ~/lab && ansible-playbook playbooks/module_verify.yml -e module=CAP`; after a full rebuild expect `MODULE-VERIFY CAP PASS` and `CAPSTONE-SCORE 100/100 (pass mark 80): PASS`; then `ansible-playbook playbooks/verify_golden.yml`: expect `VERIFY-GOLDEN PASS`.
5. Send back `~/lab/reports/module_verify-CAP-<run>.txt`, the three phase times and the score (for `capstone.runs`), every rejected given-paste line, and every output line that differs from a SAMPLE block.

## S3-5 Domain 5 modules (M23-M24) — 2026-12-15

**Status**: done; pull request open, not merged. Gates 45 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage3.md`), self-test 65/65, yamllint and ansible-lint (production, 4 playbooks) clean, two builds byte-identical. The Stage 2 CML test is still pending: every device output in the modules is SAMPLE and every module behaviour is Expected (F129-F133, R32). With S3-5 every practice module (M01-M24) is `ready`; only the capstone (S3-6) is still `draft`.

**Done**
- Two modules, status `ready`, each with generated `README.md`, `verify.md` and `solution.md`:
  - M23 Management approaches and Ansible (5.3, 5.5): golden start on CORE1 and EDGE1 (D-204); device CLI, controller (WLC1 with AP1), standalone AP2, cloud as concept, Ansible and this repository as infrastructure as code; inventory groups and patterns, ad-hoc `ios_command`, `ios_facts`, `ios_config backup=true`, check mode, idempotency and a rollback of a Loopback0 description on CORE1; the new playbook `ansible/playbooks/collect_show.yml` (evidence and backups per run, copy to SFTP1) (D-207).
  - M24 SNMP and syslog (5.4, 5.6): SNMP and syslog removed on CORE1, ACC1, EDGE1 (D-208); message parts, severities 0-7, facilities and PRI; syslog restored facility-first, trap-level proof with `send log 6` and `send log 4` (ACC1 notifications against CORE1 informational); SNMP restored ACL-first; SNMPv2c and SNMPv3 polls from NMS1 with numeric OIDs (D-209), the poll from ANSIBLE1 denied and logged; a config trap read with `tshark` on NMS1 (D-210).
- G45: Domain 5 module and host commands, WHY reasons for syslog and SNMP lines (D-205); every ad-hoc Ansible line checked against the inventory and the module options, deprecated `-o`/`-t` rejected (D-206). `collect_show.yml` reaches ANSIBLE1 through `services.VERIFY_SOURCES`.
- NMS1 `snmp.conf` comment fixed: numeric OIDs instead of `system` (D-209).
- 11 new module checks with SAMPLE (87 in total); self-test +4 G45 faults (65 cases).
- Inventory 0.11.0; modules.csv notes M23-M24; feature support F129-F133, sources S-SNMPSEC to S-SYSLOGRFC; risk R32 (D-210). Coverage matrix rows 5.3-5.6 already pointed at M23-M24.

**Decisions**: D-204 … D-210 in DECISIONS.md.

**Open issues**
- Nothing proven in CML yet: the SNMP and syslog show formats and messages (F129), the hidden SNMPv3 user after `configure replace` (F130), Ansible against IOL over libssh (F131), Net-SNMP polls of IOL (F132), the config trap and `tshark` on NMS1 (F133).
- The Ansible SAMPLE output in M23 was captured against a simulated IOS command line in the sandbox, not against IOL (D-207).
- module_start and module_verify can report differences on SNMP devices for lines IOS hides (the SNMPv3 user, default values); the comparison is WARN only (R32).
- Sandbox dry run without devices: `module_verify.yml -e module=M24 --limit localhost,CORE1` runs end to end and reports FAIL (no device answers) as designed, with the three M24 checks of CORE1 listed.

**Exact next steps**
1. Owner: review and merge the S3-5 pull request.
2. Owner: Stage 2 CML test (pending), then the Stage 3 gate test of `module_start`/`module_verify` on 3 modules (for example M21, M23, M24).
3. S3-6 Capstone (rebuild from the base YAML, time-boxed, scored checklist, recorded target time), the last Stage 3 package; then the Stage 4 plan (tickets, Ansible and AI-Ops) after the Stage 3 merges and the owner's go; S4-4 reuses `collect_show.yml`.

**How the owner tests this in CML** (after the golden lab passes)
1. On ANSIBLE1: `cd ~/lab && ansible-playbook playbooks/module_start.yml -e module=M24`; expect `MODULE-START PASS`; on NMS1 `snmpget -v2c -c LabOnly-RO-2027 10.0.0.3 1.3.6.1.2.1.1.5.0` times out; on CORE1 `show snmp user` (does nmsadmin survive the start state?).
2. `ansible-playbook playbooks/module_verify.yml -e module=M24`: expect FAIL; type the `solution.md` blocks; run module_verify again: expect PASS.
3. M23: `ansible-playbook playbooks/module_start.yml -e module=M23`, then the ad-hoc commands of `verify.md` and `ansible-playbook playbooks/collect_show.yml`; expect `SUCCESS`/`CHANGED` as in the SAMPLE blocks and files under `~/lab/evidence/` and `~/lab/backup/`.
4. Send back the `~/lab/reports/module_*` files, one evidence file of collect_show.yml, the output of `show snmp`, `show snmp user` and `show running-config | include ^logging` on CORE1, the `tshark` lines of the trap, and every output line that differs from a SAMPLE block (module and section).

## S3-4 Domain 4 modules (M17-M22) — 2026-12-15

**Status**: done; pull request open, not merged. Gates 45 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage3.md`), self-test 61/61, yamllint and ansible-lint (production) clean, two builds byte-identical. The Stage 2 CML test is still pending: every device output in the modules is SAMPLE and every module behaviour is Expected (F124-F128, R31).

**Done**
- Six modules, status `ready`, each with generated `README.md`, `verify.md` and `solution.md`:
  - M17 Device access: local users, AAA, SCP and SFTP (4.1, 4.2): AAA and the SCP server removed on EDGE1, CORE1, BR1-R1 (local login only); TACACS+ against RADIUS table; TACGRP and RADGRP with local fallback, console list CONSOLE, exec authorization, session and command accounting; `test aaa group`, privilege levels of `netadmin` and `netoper`, the TACACS1 accounting log; backups to SFTP1 with `copy running-config scp:` and `sftp:`, `scp -O` from ANSIBLE1 into CORE1 (D-199, D-200).
  - M18 NAT and PAT (4.3): NAT removed on EDGE1, EDGE2, BR2-R1, SOHO1; inside/outside local/global table; PAT on all four edges (BR2-R1 on its DHCP address), static NAT of WEB-DMZ to 198.51.100.80 tested from REMOTE1; translations, statistics, timeouts.
  - M19 DNS records (4.4): golden start (D-202); resolution path, A/AAAA/CNAME/MX/NS/SOA/PTR, NXDOMAIN against NODATA, forwarding, split DNS (DNS1 against PUB-DNS), serial, NOTIFY, AXFR allowed to DNS2 and refused to ANSIBLE1, `named-checkzone`.
  - M20 IPsec VPN concepts (4.5): IKEv2/IPsec objects, Tunnel0 and the routes through it removed on SOHO1 and EDGE2 (D-198); site-to-site against remote access, IKE/ESP/AH, tunnel against transport mode, crypto map/VTI/GRE; rebuild and verify the SAs; what a capture on the Internet link shows.
  - M21 IPv4 ACLs (4.6): ACL 10, 120, DMZ-IN, GUEST-IN and their `access-group`/`access-class` removed on EDGE1, CORE1, CORE2; standard/extended, numbered/named, wildcard and placement tables; rebuild in object-first order; hit counters, log messages, sequence-number editing.
  - M22 Layer 2 security (4.7.a-e): L2 security removed on ACC1-ACC3, BR1-SW1, BR2-SW1; feature table; rebuild RA guard policies, ports, err-disable recovery, DHCP snooping, DAI (D-201); ROGUE1 ARP spoof against DAI; PRN1 port-security violation and recovery.
- 77 WHY reasons, 18 module commands, 6 host commands, `ModuleContext.dns()` and `ifs_with()` (D-200); `IMPLIED` side effect in the replay (D-199); `f_ipsec` removes the tunnel routes (D-198).
- 22 new module checks with SAMPLE (76 in total, the storm-control check best effort); self-test +4 G45 faults (61 cases).
- Inventory 0.10.0; modules.csv notes M17-M22; feature support F124-F128, source S-AAALOCAL; risk R31 (D-203). Coverage matrix rows 4.1-4.7.e already pointed at M17-M22.

**Decisions**: D-198 … D-203 in DECISIONS.md.

**Open issues**
- Nothing proven in CML yet: IPsec on IOL (F15, F124), the removal of `login local` by `aaa new-model` on IOL and the AAA start state by configure replace (F125), all Domain 4 show formats and log messages (F126), `scp -O` and the IOS SFTP client (F127), the ROGUE1 tests (F128), storm control counters (F44).
- M20 cuts SOHO1 from ANSIBLE1 (its management path is the tunnel): console work; module_verify runs after the fix (R31).
- M19 has no zone faults by design (D-202); DNS faults come with the S4 tickets.
- Sandbox dry run without devices: `module_verify.yml -e module=M22 --limit localhost,BR2-SW1` runs end to end, reports FAIL (no device answers) as designed, and the best-effort storm-control check reports WARN, not FAIL.

**Exact next steps**
1. Owner: review and merge the S3-4 pull request.
2. S3-5: modules M23-M24 (Domain 5).
3. Owner: Stage 2 CML test (pending), then the Stage 3 gate test of `module_start`/`module_verify` on 3 modules.

**How the owner tests this in CML** (after the golden lab passes)
1. On ANSIBLE1: `cd ~/lab && ansible-playbook playbooks/module_start.yml -e module=M21`; expect `MODULE-START PASS`; from SFTP1 `ssh labadmin@10.0.0.1` reaches the password prompt.
2. `ansible-playbook playbooks/module_verify.yml -e module=M21`: expect FAIL on the M21 checks; type the `solution.md` blocks; run module_verify again: expect PASS.
3. Same for M18 (no SSH risk) and M17 (local login until the fix); M20 needs the SOHO1 console; then `module_start.yml -e module=golden` and `verify_golden.yml`.
4. Send back the `~/lab/reports/module_*` files, whether `login local` left the lines after `aaa new-model` (M17 task 3), whether Tunnel0 came up on IOL (M20), what `show storm-control` prints on BR2-SW1 (M22), and every output line that differs from a SAMPLE block (module and section).

## S3-3 Domain 3 modules (M14-M16) — 2026-12-15

**Status**: done; pull request open, not merged. Gates 45 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage3.md`), self-test 57/57, yamllint and ansible-lint (production) clean, two builds byte-identical. The Stage 2 CML test is still pending: every device output in the modules is SAMPLE and every module behaviour is Expected (F120-F123, R30).

**Done**
- Three modules, status `ready`, each with generated `README.md`, `verify.md` and `solution.md`:
  - M14 Routing table and static routing (3.1, 3.2.a-d): every static route removed on EDGE1, EDGE2, BR2-R1, BR1-R1, BR1-R2; symptoms (no OSPF default without a static default, no route to Branch-2, BR2-R1 on its DHCP default only); route-reading task; forwarding-decision table computed from the golden routes (longest prefix, AD); defaults, network, host and floating routes rebuilt with reasons taken from the inventory; floating-default failover by `shutdown` of BR2-R1 Ethernet0/1 (D-192, D-194).
  - M15 Single-area OSPFv2 and OSPFv3 (3.3.a-d): OSPF removed on seven routers; segment, router-ID and passive tables; process-first solutions in the order DCSW1, cores, edges, Branch-1; DR CORE1 / BDR CORE2 / DROTHER edges on VLAN 900, point-to-point links, BR1 VLAN 99 election "record yours"; adjacency troubleshooting list (D-195).
  - M16 HSRP and VRRP status (3.4): HSRP, VRRP and `fhrp version vrrp v3` removed on CORE1, CORE2, BR1-R1, BR1-R2; group table with golden roles and virtual MACs; HSRP v2 against VRRP v3; state reading; failover and preemption tests on CORE1 Vlan10 and BR1-R1 Ethernet0/1.10 (D-196).
- `ModuleContext`: route reasons from the inventory, `routes`, `lookup`, `ospf_segments`, `neighbors`, `ospf_ifs`, `rid`, `fhrp`; 16 WHY rules (D-192); Domain 3 module commands (D-193).
- 15 new module checks with SAMPLE (54 in total); self-test +3 G45 faults (57 cases).
- Inventory 0.9.0; modules.csv notes M14-M16; feature support F120-F123, sources S-OSPFDEF, S-DHCPAD, S-VRRP; risk R30 (D-197). Coverage matrix rows 3.1-3.4 already pointed at M14-M16.

**Decisions**: D-192 … D-197 in DECISIONS.md.

**Open issues**
- Nothing proven in CML yet: the OSPF default withdrawal and the DHCP default AD 254 (F120), the floating failover by shutdown (F121), all Domain 3 show formats (F122), configure replace removing OSPF processes and VRRP (F123).
- M15 leaves only DCSW1 reachable from ANSIBLE1 and M14 cuts BR2-R1 (R30): README says to work on the consoles; module_verify runs after the fix.
- The BR1 VLAN 99 DR depends on boot order: M15 asks the student to record it.

**Exact next steps**
1. Owner: review and merge the S3-3 pull request.
2. S3-4: modules M17-M22 (Domain 4).
3. Owner: Stage 2 CML test (pending), then the Stage 3 gate test of `module_start`/`module_verify` on 3 modules.

**How the owner tests this in CML** (after the golden lab passes)
1. On ANSIBLE1: `cd ~/lab && ansible-playbook playbooks/module_start.yml -e module=M16`; expect `MODULE-START PASS`; on CORE1 `show standby brief` is empty; PC1 cannot ping 10.10.10.1.
2. `ansible-playbook playbooks/module_verify.yml -e module=M16`: expect FAIL in area 3 HSRP/VRRP; type the `solution.md` blocks; run module_verify again: expect PASS.
3. Same for M14 (BR2-R1 at the console) and M15 (six routers at the console, DCSW1 first); then `module_start.yml -e module=golden` and `verify_golden.yml`.
4. Send back the `~/lab/reports/module_*` files, the BR1 VLAN 99 DR seen in M15 task 5, whether BR2-R1 shows the DHCP default with AD 254 in M14 task 1, and every output line that differs from a SAMPLE block (module and section).

## S3-2 Domain 2 modules (M08-M13) — 2026-12-15

**Status**: done; pull request open, not merged. Gates 45 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage3.md`), self-test 54/54, yamllint and ansible-lint (production) clean, two builds byte-identical. The Stage 2 CML test is still pending: every device output in the modules is SAMPLE and every module behaviour is Expected (F115-F119, R29).

**Done**
- Six modules, status `ready`, each with generated `README.md`, `verify.md` and `solution.md`:
  - M08 Physical interfaces, trunks and SVIs (2.1.a, 2.1.b, 2.1.d): ACC2 uplinks and core ends without trunk settings (DTP leaves them access in VLAN 1), SVI Vlan30 removed on both cores, BR2-SW1 router-on-a-stick trunk removed; interface-type classification; rebuild with reasons (D-186).
  - M09 EtherChannel with LACP (2.1.c): L2 Po1 between the cores, L3 CORE1 Po2 / DCSW1 Po1 (new in the strip, D-187) and DCSW1 Po10 to the HV1 802.3ad bond; LACP mode table; member/port-channel order per bundle type.
  - M10 Edge ports (2.2.a-e): ACC1 desktop, phone (voice VLAN 20), printer and IoT ports; ACC3 AP1 (access 99) and AP2 (trunk) ports; CORE1 trunk to the WLC1 appliance; DCSW1 Po10 read-only for the virtualised host; PoE as a concept table (F53, D-190).
  - M11 CDP and LLDP against the documentation (2.3): six drifted descriptions on ACC1, CORE2, DCSW1 and BR1-SW1 found with CDP, LLDP and `lldpcli` on DNS1 and corrected (start state changed to `descriptions`, D-188).
  - M12 L2/L3 troubleshooting toolkit (2.4): golden start; bottom-up PC3 to WEB1, ARP/HSRP/route, extended ping with source and DF bit, traceroute to PUB-WEB, CML packet capture (HSRP v2 virtual MAC), link/line-protocol logs.
  - M13 Rapid PVST+ (2.5.a-d): default root by lowest MAC, roles and states, CORE1/CORE2 priorities aligned with FHRP, PortFast with BPDU guard, root guard, loop guard, convergence after an uplink shut, guard events (SAMPLE).
- `ModuleContext.delta` + `restore` macro: solutions generated from the golden-minus-start difference, 47 new WHY reasons (D-185); module command list for Domain 2 (D-189).
- 23 new module checks with SAMPLE (39 in total); self-test +3 G45 faults (54 cases).
- Coverage matrix rows 2.1.a-2.5.d point at M08-M13; modules.csv M08, M09, M11, M13; feature support F115-F119, source S-HSRP; risk R29; inventory 0.8.0 (D-191).

**Decisions**: D-185 … D-191 in DECISIONS.md.

**Open issues**
- Nothing proven in CML yet: the IOL-L2 default switchport mode (F115), the HV1 bond without a partner (F116), all Domain 2 show/log formats (F117), CML packet capture (F118), configure replace removing port-channels (F119).
- M08 cuts the management path of ACC2 and BR2-SW1, M09 the CORE1-DCSW1 bundle, M10 WLC1 (R29): the README says to work on the console; module_verify runs after the fix.
- M13's default root depends on the IOL MAC order: the module asks the student to record it.

**Exact next steps**
1. Owner: review and merge the S3-2 pull request.
2. S3-3: modules M14-M16 (Domain 3).
3. Owner: Stage 2 CML test (pending), then the Stage 3 gate test of `module_start`/`module_verify` on 3 modules.

**How the owner tests this in CML** (after the golden lab passes)
1. On ANSIBLE1: `cd ~/lab && ansible-playbook playbooks/module_start.yml -e module=M09`; expect `MODULE-START PASS`; on CORE1 `show etherchannel summary` lists no Po1/Po2; on HV1 `cat /proc/net/bonding/bond0`.
2. `ansible-playbook playbooks/module_verify.yml -e module=M09`: expect FAIL in area 4 Port-channels; type the `solution.md` blocks; run module_verify again: expect PASS.
3. Same for M13 (no SSH risk) and M08 (ACC2 and BR2-SW1 at the console); then `module_start.yml -e module=golden` and `verify_golden.yml`.
4. Send back the `~/lab/reports/module_*` files, the default switchport mode IOL-L2 shows in M08 task 1, the root elected in M13 task 1, and every output line that differs from a SAMPLE block (module and section).

## S3-1 Domain 1 modules (M01-M07) — 2026-12-15

**Status**: done; pull request open, not merged. Gates 45 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage3.md`), self-test 51/51, yamllint and ansible-lint (production) clean, two builds byte-identical. The Stage 2 CML test is still pending: every device output in the modules is SAMPLE and every module behaviour is Expected (F111-F114, R28).

**Done**
- Seven modules, status `ready`, each with generated `README.md` (leaf IDs, devices, topology excerpt, start state, numbered work-order tasks, success criteria), `verify.md` (commands and key expected lines, SAMPLE labels, the module_verify checks) and `solution.md` (exact commands in order, a one-line reason before each):
  - M01 Interfaces and cables (1.1): EDGE2, BR1-R2, ACC1, WAN-EMU1; counters, 200 x 1400-byte pings, loss on WAN-EMU1 vs zero interface errors, shut/no shut, SAMPLE duplex/cable/speed faults, cable choice table.
  - M02 Hypervisors, VMs, containers (1.2): HV1 bond/bridge/namespace VMs, kernels of container vs VM nodes, DCSW1 MAC table on Po10.
  - M03 IPv4 addressing (1.3): start state with three interface faults on BR1-R1 and BR2-R1 (D-179), subnet table, tickets, solution.
  - M04 IPv6 addressing (1.4): IPv6 removed from HQ VLAN 10 (CORE1/CORE2) and BR2 VLAN 10; rebuild global, link-local, EUI-64, OSPFv3, HSRP IPv6.
  - M05 Wireless principles (1.5.a-d): WLANs removed from WLC1; rebuild CORP-WIFI/GUEST-WIFI, policy profiles and tag; RF/AP-mode concept tasks with SAMPLE data.
  - M06 Client connectivity (1.6): Linux client checks on PC1, PC3, GUEST1, REMOTE1, ADMIN1, WCL1; split DNS; Windows/macOS equivalents.
  - M07 DHCPv4 (1.7): pools, relays and the BR2-R1 DHCP client removed; rebuild with reasons.
- `generator/modules.py` + templates `generator/templates/labs/modules/<ID>/` (D-180); new start-state feature `ipv4_addresses` (D-179); replay with single-value semantics (D-182).
- 16 module checks with `sample` in `inventory/lab.yml` (D-183); gate G45 (D-181, D-182); self-test +7 faults (51 cases).
- Coverage matrix rows 1.1-1.7 point at M01-M07; modules.csv M03 row; feature support F111-F114; risk R28; inventory 0.7.0; source `cml-wan-emulator`.

**Decisions**: D-179 … D-184 in DECISIONS.md.

**Open issues**
- Nothing proven in CML yet: show-command formats in the samples, the DUPADDR log (F112), WAN-EMU1 loss change (F113, configuration file name still CONFIRM-IN-CML), host commands on the containers (F114), wireless (beta, best-effort check).
- M05 depends on WLC1 and the APs joining (F60-F66); fallback: concept tasks with SAMPLE output.
- Sandbox dry run of `module_verify.yml -e module=M03` runs end to end and reports FAIL "not reachable" (no devices), as designed.

**Exact next steps**
1. Owner: review and merge the S3-1 pull request.
2. S3-2: modules M08-M13 (Domain 2).
3. Owner: Stage 2 CML test (pending), then the Stage 3 gate test of `module_start`/`module_verify` on 3 modules.

**How the owner tests this in CML** (after the golden lab passes)
1. On ANSIBLE1: `cd ~/lab && ansible-playbook playbooks/module_start.yml -e module=M03`; expect `MODULE-START PASS`; on BR1-R1 `show logging | include DUPADDR` (SAMPLE in `labs/M03-ipv4-addressing/verify.md`).
2. `ansible-playbook playbooks/module_verify.yml -e module=M03`: expect FAIL on the M03 checks; enter the `solution.md` blocks on BR1-R1 and BR2-R1; run module_verify again: expect PASS.
3. Same for M07 (DHCP) and M04 (IPv6); then `module_start.yml -e module=golden` and `verify_golden.yml`.
4. Send back the `~/lab/reports/module_*` files and every output line that differs from a SAMPLE block (module and section).

## S3-0 Shared tooling (lab states) — 2026-12-15

**Status**: done; pull request open, not merged. Gates 44 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage3.md`), self-test 44/44, yamllint and ansible-lint (production) clean, two builds byte-identical. Stage 3 started before the Stage 2 CML test (owner's "go"): nothing here is proven in CML yet (R27).

**Done**
- Module registry in `inventory/lab.yml` 0.6.0: `lab_states:` and `modules:` (M01-M24 + CAP, all `draft`, first start-state choice per module, D-167, D-178). Titles and leaf IDs come from `design/modules.csv`.
- `generator/startstates.py`: start state = golden render context minus catalogue features (22 features, D-168), rendered by the golden templates; replace-safe files without key-generating lines (D-169); console-paste files computed from the golden-to-start diff and replayed by G44 (D-174); SFTP1 bundle; Ansible vars; LAB-STATES.md.
- Generated: `labs/golden/<NODE>.cfg` (15 replace-safe golden files), `labs/<module>/start-state/<NODE>.cfg` + `.paste.txt` (61 device start states in 16 modules), `labs/LAB-STATES.md` (states, how module_start works, module and device tables, console fallback, tickets, refresh, Expected items), `ansible/playbooks/vars/lab_states.yml`.
- `ansible/playbooks/module_start.yml -e module=Mxx|golden [-e lab_all=true]`: plan from the registry and `~/lab/state/lab-state.yml`, login fallback AAA -> local admin, file system auto-detect, `copy scp:` from SFTP1, size check, `configure replace ... force`, re-login, config diff, second pass after 45 s, report + state file, never saves (D-172).
- `ansible/playbooks/module_verify.yml -e module=Mxx`: golden checks of the module areas on its devices + module checks + probes + best-effort diff with the staged golden file; report `MODULE-VERIFY <id> PASS/FAIL` (D-173).
- Delivery: SFTP1 user-data carries the xz bundle (76 files, 11 KB) unpacked into `/srv/lab/start-states` (status line `sftp: start-state files unpacked`); ANSIBLE1 user-data carries the playbooks, task files, filter plugin and vars (D-170); SFTP1 sshd appends legacy algorithms for IOS XE SCP clients (D-175).
- Gate G44, G34/G35 and CI cover labs/, self-test +5 faults (D-177). Sandbox dry run without devices: module_start (M17, CAP refusal) and module_verify (M16) run end to end and report FAIL "not reachable" as designed.

**Changed**
- Templates: `scp_server` context flag and routed-only `l3()` on switches (D-176); configs/golden and configs/base unchanged apart from the version header. `golden_report` filter takes a title. Makefile STAGE 3. Feature support F23, F105-F110; sources S-CLABIOL, S-SCPOPENSSH; risks R24 (sizes), R25-R27.

**Decisions**: D-167 … D-178 in DECISIONS.md.

**Open issues**
- Unproven until CML (Expected): configure replace from a generated file on IOL/IOL-L2/9800 (F23, R25), the IOL `unix:` file system (F105), `copy scp:` from IOS XE to OpenSSH 9.6 and its prompts (F106), `show archive config differences` (F107), paste negations (F109), the network_cli login switch (F110). The golden lab itself waits for the Stage 2 CML test.
- Linux-side start states (M03 host addressing, M19 DNS zone faults) are not covered by configure replace; S3-1 and S3-4 add their own tasks (D-178). M11 drift uses the `descriptions` feature (ready, unused).
- Start states marked "SSH path may be cut" cannot be confirmed by Ansible after the change (R26): restore at the console.
- ANSIBLE1 user-data about 235 KB, golden YAML about 600 KB (R24).

**Exact next steps**
1. Owner: review and merge the S3-0 pull request.
2. S3-1 … S3-5: per module write README.md, verify.md, solution.md under `labs/<dir>/`; refine `modules[].strip`, add `modules[].checks`, set `status: ready`; `make build validate` (G44 then requires the three files).
3. Owner: Stage 2 CML test (still pending), then the Stage 3 gate test of `module_start`/`module_verify` on 3 modules.

**Sandbox bootstrap for every new thread**
```
python3 -m venv .venv && . .venv/bin/activate && make deps
make service-tools        # Ubuntu packages for gate G41 (root in the sandbox)
apt-get install -y dnsutils iputils-ping sshpass   # only for a dry run of the playbooks
make build && make lint && make determinism && make selftest && make validate
```

**How the owner tests this in CML** (after the Stage 2 golden lab passes; full text `labs/LAB-STATES.md`)
1. Import `cml/ccna-v2-ent60-golden.yaml` of this branch (or replace the ANSIBLE1 and SFTP1 configs, wipe and restart them); wait for `LAB-BOOTSTRAP PASS` on SFTP1 and ANSIBLE1; on SFTP1 `ls /srv/lab/start-states` shows `golden` and the module folders.
2. On ANSIBLE1: `cd ~/lab && ansible-playbook playbooks/module_start.yml -e module=M16` (FHRP, no SSH-path risk); expect `MODULE-START PASS`; on CORE1 `show standby brief` is empty.
3. `ansible-playbook playbooks/module_verify.yml -e module=M16`: expect FAIL in area 3 HSRP/VRRP (features missing).
4. `ansible-playbook playbooks/module_start.yml -e module=golden`, then `module_verify.yml -e module=M16`: expect PASS; then `verify_golden.yml`.
5. Repeat with M17 (AAA removed: login switch) and M15 (OSPF: SSH path cut, console restore `configure replace unix:lab-golden.cfg force`).
6. Send back: the `~/lab/reports/module_start-*` and `module_verify-*` files, every line `configure replace` rejected (device name), the output of `show file systems` on one IOL and one IOL-L2 device, and any `copy scp:` error.

## S2-3 Validation, boot guide and golden verification — 2026-12-15

**Status**: done; pull request open, not merged. Gates 43 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage2.md`, with a spec §9 traceability table), self-test 39/39, yamllint clean, two builds byte-identical.

**Done**
- `generator/validate.py` implements every spec §9 check: G01-G43 (new G42 boot guide, G43 verify_golden expectations; G29 now also runs `ansible-playbook --syntax-check` and `ansible-lint --profile production` on `ansible/playbooks/`). `make validate` and CI run it (D-164).
- `docs/IMPORT-AND-BOOT.md` (generated): sizing calculator, import, WAN-EMU1 settings by hand, boot waves by node priority with a manual fallback by tag, console logins (local account), LAB-BOOTSTRAP PASS on the Ubuntu servers (Internet through EXT-NAT1, R20), AP1 policy tag by MAC (D-144), the ten manual checks with exact commands and SAMPLE output, running verify_golden, troubleshooting, what to send back (D-163).
- `ansible/playbooks/verify_golden.yml` + `filter_plugins/golden.py` + generated `vars/golden_expected.yml`: 327 checks, PASS/FAIL/WARN per check, totals per area, report file, fails the play on any FAIL (D-157, D-159). Delivered to ANSIBLE1 `~/lab/playbooks/` through its user-data (D-158).
- End-to-end syslog arrival (SYSLOG1 relays to ANSIBLE1 UDP 5514, D-160) and a live PAT flow (D-161).
- Sandbox dry run (`--limit localhost,CORE1,ACC1`, no lab): the three plays run end to end in 1 min 47 s and write the report; every check FAILs as expected without devices.

**Changed**
- `inventory/lab.yml` 0.5.0 (D-165); syslog-ng.conf of SYSLOG1 (relay destination); lab-bootstrap.sh of ANSIBLE1 (syntax-check step); `design/feature-support.md` F100-F104, sources S-TESTAAA/S-SENDLOG; `design/risks.md` R23-R24; CI diff covers docs/.

**Decisions**: D-157 … D-166 in DECISIONS.md.

**Open issues**
- Every verify_golden regex follows a documented output format and is Expected (F100-F102, R23): a FAIL for a working feature is a regex fix in the fix loop.
- Still CONFIRM-IN-CML: node staging order (D-133), image versions, file names of wireless-ap, wireless-client and wan_emulator, AP1 MAC.
- D-145 retried: CML 2.11 release notes still unreadable (D-166); the 9800 EEM applet is not configured.
- ANSIBLE1 user-data is about 164 KB (R24).

**Exact next steps**
1. Owner: review and merge the S2-3 pull request.
2. Owner: Stage 2 CML test (below), then send the results; the coordinator starts the fix loop.
3. Stage 3 plan after the CML test is PASS (or the owner says continue).

**Sandbox bootstrap for every new thread**
```
python3 -m venv .venv && . .venv/bin/activate && make deps
make service-tools        # Ubuntu packages for gate G41 (root in the sandbox)
apt-get install -y dnsutils iputils-ping sshpass   # only for a dry run of verify_golden.yml
make build && make lint && make determinism && make selftest && make validate
```

**How the owner tests this in CML** (full steps: `docs/IMPORT-AND-BOOT.md`)
1. Paste `cml/ccna-v2-ent60-golden.yaml` into the sizing calculator (section 2).
2. Import it into CML 2.11; set WAN-EMU1 by hand (section 3).
3. Start the lab; check that the waves start in priority order, else start by tag `wave-1` … `wave-6` (section 4).
4. Wait for `LAB-BOOTSTRAP PASS` on DNS1, DNS2, SFTP1, ANSIBLE1, HV1 (section 5.2); bind AP1's policy tag (section 5.3).
5. Optional: the ten manual checks (section 6).
6. On the ANSIBLE1 console as labadmin: `cd ~/lab && ansible-playbook playbooks/verify_golden.yml`.
7. Send back: `~/lab/reports/verify_golden-<run>.txt`, the five `/var/lib/lab-bootstrap.status` files, every `% Invalid input` line with its device, and the CONFIRM-IN-CML values (section 9).

## S2-2 Services — 2026-12-15

**Status**: done; pull request open, not merged. Gates 41 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage2.md`), self-test 35/35, yamllint clean, two builds byte-identical.

**Done**
- `generator/services.py` + `generator/templates/services/` render every service a node names in `inventory/lab.yml` (v0.4.0, `nodes[].services`) into `services/<service>/<NODE>/`; `hosts.py` embeds the same text in the node's CML configuration (both states): Ubuntu servers through cloud-init `write_files` + `runcmd`, containers as the CML files their node definition mounts or `boot.sh` heredocs, MAIL1 through node.cfg (D-149, D-155).
- DNS1/DNS2: BIND9 primary/secondary, zones corp.example, 10.in-addr.arpa and three ip6.arpa zones (A, AAAA, CNAME, MX, NS, PTR, 111 records), zone transfer and notify to DNS2, `forward only` to PUB-DNS (D-148).
- TACACS1 tac_plus (netadmin priv 15, netoper priv 1), RADIUS1 FreeRADIUS (client 10.0.0.0/8, Cisco-AVPair priv-lvl, 802.1X user wifi-user1), SYSLOG1 Syslog NG (UDP/TCP 514, `facility-<f>.log`, `host-<ip>.log`, `warnings.log`, `<facility>.<severity>` in every line).
- DHCP-EXT1 Dnsmasq: GUEST-WIRED 10.10.40.0/24 and GUEST-WIRELESS 10.10.70.0/24 behind the core relays; PUB-DNS public resolver (www.corp.example public view, example.net).
- WEB1, WEB-DMZ, PUB-WEB Nginx sites with `/health` (`OK <NODE> <name>`); NMS1 SNMPv3 defaults and device list; MAIL1 banner-only SMTP on TCP 25 (D-152).
- SFTP1 (sshd drop-in, /srv/lab/{backups,start-states,software}), ANSIBLE1 (Python 3.13 via uv, ansible-core 2.22.1, ansible-pylibssh 1.4.0, collections pinned, `~/lab/ansible.cfg` + inventory, SSH client fallbacks for IOS XE; D-150, D-153), HV1 (br50 over bond0.50, namespace VMs vm1/vm2 via lab-vms.service; D-154), lldpd on the five Ubuntu servers (D-151).
- Ubuntu bootstrap `/usr/local/sbin/lab-bootstrap.sh` (copy in `services/cloud-init/<NODE>/`): packages over the OOB NIC with the OOB resolver only while apt/pip run, files placed afterwards, PASS/FAIL per step in `/var/lib/lab-bootstrap.status`, LAB-BOOTSTRAP PASS/FAIL on the console (D-147).
- Generated `ansible/ansible.cfg` and `ansible/inventory/hosts.yml` (18 Cisco devices).
- Gate G41 + `make service-tools`; CI installs the tools; self-test +3 faults (tackey, dhcprange, zone).

**Changed**
- `inventory/lab.yml` 0.4.0 (D-156); `design/LLD.md` section 19 (services table); `design/feature-support.md` F68-F83 updated, F94-F99 new; `design/risks.md` R20-R22; CI diff covers services/ and ansible/.

**Decisions**: D-147 … D-156 in DECISIONS.md.

**Open issues**
- Expected until the CML test: the OOB resolver from the DHCP lease (F95), Python 3.13 download by uv (F96), container file mounts on the owner's 2.11 node definitions (F97, R22), busybox `nc -l` on MAIL1 (F99), every container and Ubuntu service in feature-support.md.
- The CML server needs Internet access through the NAT External Connector for the Ubuntu packages (R20). Without it DNS1/DNS2 have no BIND9, ANSIBLE1 no Ansible; SFTP1 and HV1 still work (only lldpd is missing).
- freeradius -XC needs root: it ran in the sandbox, CI (non-root) lists it as skipped.
- No SNMP trap receiver on NMS1 (F74, unchanged). LLDP is not available on the Alpine/Desktop/Tiny Core endpoints (F98).
- Golden configs are not yet staged on SFTP1 for configure replace (S3-0 start states).

**Exact next steps**
1. Owner: review and merge the S2-2 pull request.
2. S2-3: validate.py Ansible checks; `docs/IMPORT-AND-BOOT.md` (include: wait for LAB-BOOTSTRAP PASS on DNS1, DNS2, SFTP1, ANSIBLE1, HV1; AP1 policy tag; WAN-EMU1 settings); `ansible/playbooks/verify_golden.yml` (reads /var/lib/lab-bootstrap.status, `/health` of the three web sites, dig against DNS1/DNS2/PUB-DNS, AXFR on DNS2, TACACS+/RADIUS logins, syslog arrival, DHCP-EXT1 leases).
3. Stage 2 CML test by the owner after S2-3.

**Sandbox bootstrap for every new thread**
```
python3 -m venv .venv && . .venv/bin/activate && make deps
make service-tools        # Ubuntu packages for gate G41 (root in the sandbox)
make build && make lint && make determinism && make selftest && make validate
```

**How the owner tests this in CML**: full test after S2-3. Optional smoke test now: import `cml/ccna-v2-ent60-golden.yaml`, start waves 1-4, open the console of DNS1 and wait for `LAB-BOOTSTRAP PASS`, then `cat /var/lib/lab-bootstrap.status` and `dig @10.10.50.54 www.corp.example` on DNS2; on TACACS1 run `cat /etc/tac_plus.conf | head -5` to confirm the mounted file. Report any FAIL line.

## S2-1 Generator, network devices and CML files — 2026-12-15

**Status**: done; pull request open, not merged. Gates 40 PASS / 0 FAIL / 0 PENDING / 0 N/A (`reports/validation-stage2.md`), self-test 32/32, yamllint clean, two builds byte-identical.

**Done**
- `make build` (`generator/build.py all`) renders from `inventory/lab.yml` v0.3.0: design/ (unchanged generator), `configs/golden/` and `configs/base/` (18 IOS XE/9800 configs per state as `<NODE>.cfg`, 41 files of the other nodes per state as `<NODE>/<file>`), `cml/ccna-v2-ent60-golden.yaml` and `cml/ccna-v2-ent60-base.yaml` (60 nodes, 72 links, schema 0.3.1, node staging, priority per wave, text annotations per zone).
- New modules: `generator/devices.py` (Cisco contexts), `generator/hosts.py` (network part of host, server and container files), `generator/cml.py` (topology writer); role templates `generator/templates/ios/{router,switch-l3,switch-access,wlc,base-router,base-switch,base-wlc,_macros}.j2` and `generator/templates/hosts/` (D-137).
- Golden configs carry every LLD feature of the network devices: OSPFv2/OSPFv3 single area (p2p, broadcast DR/BDR on VLAN 900, passive interfaces, default origination), HSRPv2 (+ IPv6 group) and VRRPv3, Rapid PVST+ roots, PortFast/BPDU/root/loop guard, L2 and L3 LACP, router-on-a-stick, IOS DHCP server/relay/client, option 82 trust, DHCP snooping, DAI, storm control, RA guard, port security, PAT and static NAT, numbered/named standard/extended ACLs (inbound only), IPv4/IPv6 static, host and floating routes, IPsec SVTI SOHO1-EDGE2, AAA (TACACS+ at HQ, RADIUS at the branches, local console list), SSH v2/SCP, SNMPv2c/v3, syslog facilities, NTP, CDP/LLDP, WLC1 WLANs and policy profiles.
- Base configs (D-124, D-139): hostname, local admin, console/VTY, SSH v2 and the management interface only; the 40 auxiliary nodes keep the same files in both states.
- Gates: G29 implemented, G40 new, G34/G35 extended to configs/ and cml/, five new self-test faults (D-146). CI regenerates and diffs design/, configs/ and cml/.

**Changed**
- `inventory/lab.yml` 0.3.0: `credentials.wlc_ssc_password` (D-144), provider domain `example.net` (D-142), ROGUE1 on Alpine confirmed final (D-136).
- `design/feature-support.md`: F37 syntax note, F60 now "Expected, not configured" (D-145), new F92 and F93 (WLC bootstrap, AP1 policy tag).
- Makefile `build` is live; `STAGE` defaults to 2.

**Decisions**: D-136 … D-146 in DECISIONS.md.

**Open issues**
- Container service files (TACACS+, FreeRADIUS, Syslog NG, Dnsmasq, Nginx) and Ubuntu packages come in S2-2; until then the containers boot with addressing only (D-140). Do not run the Stage 2 CML test before S2-3.
- wireless-ap, wireless-client and wan_emulator have empty configurations (file names CONFIRM-IN-CML); WAN-EMU1 impairment and the AP/client association are set by hand or documented in S2-3.
- WLC1: the release-notes EEM applet is missing (D-145); the policy tag PT-HQ must be bound to AP1's MAC after first boot (D-144, F93).
- Syntax that only the CML test can prove (Expected): `spanning-tree portfast [trunk]` on IOL-L2 (fallback `portfast edge`), VRRPv3, RA guard, storm control, IPsec on IOL, 9800 bootstrap lines (feature-support.md).

**Exact next steps**
1. Owner: review and merge the S2-1 pull request.
2. S2-2 Services: extend `generator/hosts.py` and `generator/templates/hosts/` with the service files and packages listed in the brief; re-run `make build lint determinism selftest validate`.
3. S2-3: validate.py Ansible checks, `docs/IMPORT-AND-BOOT.md` (include the AP1 policy-tag step and the WAN-EMU1 settings), `ansible/playbooks/verify_golden.yml`.

**Sandbox bootstrap for every new thread**
```
python3 -m venv .venv && . .venv/bin/activate && make deps
make build && make lint && make determinism && make selftest && make validate
```

**How the owner tests this in CML**: not yet (Stage 2 CML test after S2-3). An optional smoke test: import `cml/ccna-v2-ent60-base.yaml`, start wave 1 (priority 60) and check on the console that each IOL router boots with its hostname and shows no "% Invalid input" lines; report any line the parser rejects.

## S1-1 Design (60-node lab) — 2026-12-14

**Status**: done; design approved by the owner on 2026-12-15, waiting for the merges. The environment lock from REF-EXPORT.yaml is in place (0 values pending); 14 values are CONFIRM-IN-CML (below).

**Update 2026-12-14 (REF-EXPORT.yaml)**: the owner uploaded REF-EXPORT.yaml (CML 2.11, 45 nodes of 42 node definitions, no links). Schema 0.3.1, node_definition IDs, interface labels, configuration format and the boot priority field are copied into `inventory/lab.yml` (v0.2.0, D-130 to D-133). Kali is not in the export: ROGUE1 runs on the spec §6 fallback Alpine (D-131). The digest `design/ref-export-digest.yml` lets CI check the lock (D-135). G01, G02 and G09 PASS.

**Update 2026-12-14 (licence)**: the owner reported a licence of 60 counted nodes. COUNTED_LIMIT is 60 (D-129); D-107 is superseded and D-104, D-105, D-106 no longer constrain the design. The node mix (20 counted + 40 auxiliary) and RAM_BUDGET are unchanged.

**Update 2026-12-14 (repository)**: the owner attached `taxhidin-kadiri/ccna-v2-cml-enterprise-lab`. `main` starts with an empty root commit; `s0/S0-1` and `s1/S1-1` are pushed with one pull request each (D-134).

**Done**
- `inventory/lab.yml` (single source of truth): 60 nodes, 72 links, sites, VLANs, subnets, profiles, port profiles, ACLs, DNS, wireless, OOB, lab-only credentials, environment lock. `inventory/blueprint.yml`: the 52 leaf IDs.
- Generator: `generator/model.py`, `generator/build.py`, `generator/refexport.py`, templates in `generator/templates/design/`. `make design` renders `design/node-budget.csv`, `ip-plan.csv`, `cabling.csv`, `topology.svg`, `LLD.md`, `PENDING-REF-EXPORT.md` (lock status); `make ref-digest REF_EXPORT=<path>` rewrites `design/ref-export-digest.yml`.
- Gates: `generator/validate.py` implements spec §9 as G01-G39; `generator/selftest.py` injects 27 known faults and all 27 are caught.
- Hand-written design files: `design/HLD.md`, `feature-support.md` (F01-F91), `risks.md` (R01-R19), `coverage-matrix.csv` (52 rows), `modules.csv` (26), `ticket-themes.csv` (40).
- `reports/validation-stage1.md`: 38 PASS, 0 FAIL, 0 PENDING, 1 N/A. `reports/design-review-stage1.md`: one-page review for the owner.
- Totals: 59264 MiB RAM (budget 76800), 61 vCPU in six waves of at most 20, 20 counted (worst case 29 of 60), worst-case RAM with every container on Ubuntu 69248 MiB.

**Changed**
- Makefile: `design`, `ref-digest`, `validate`, `selftest`, `determinism` are live; `build` renders design/ only until S2-1; `docs` stays a stub.
- CI (`.github/workflows/validate.yml`): lint, generated-files diff, determinism, self-test, validate. Without the raw export, G01, G02 and G09 run against the committed digest.

**Decisions**: D-101 … D-135 in DECISIONS.md. Settled by the owner: D-108 (SOHO1 reserved slot), D-109 (IP-plan additions) and D-124 (console-first base state), approved 2026-12-15; COUNTED_LIMIT 60 (D-129), the repository (D-134).

**CONFIRM-IN-CML** (list and how to close each: `design/PENDING-REF-EXPORT.md` section 4)
- Image versions of every platform (the export uses each node definition's default image and does not show its version).
- Configuration file names of wireless-ap, wireless-client and wan_emulator (no export or sample shows them).
- How AP-client association appears in the topology YAML (the export has no links).

**Open issues**
- Kali missing from REF-EXPORT.yaml (D-131): rogue DHCP and ARP tests depend on busybox applets in the CML Alpine image; rogue RA is SAMPLE output (F85, R12).
- Node staging order (priority, highest first) is Expected until the first CML test (D-133, R19).
- Container licence counting stays undocumented (D-104) but no longer matters: worst case 29 of 60 counted (G05).
- Expected features become Verified or Unsupported only in the Stage 2 CML test (feature-support.md).

**Exact next steps**
1. Owner: merge the S0 pull request, then the S1 pull request (design approved 2026-12-15: D-108, D-109, D-124).
2. Optional before the Stage 2 CML test: node_definitions.json, or REF-EXPORT.yaml again after starting each node once (closes the CONFIRM-IN-CML file names; add a Kali node if the CML has one). Then `make ref-digest REF_EXPORT=<path>` and `make design validate`.
3. Stage 2 (S2-1) after the owner's approval: configs and both CML topology files from `inventory/lab.yml`, using node_definition, labels, configuration files, `priority` and `node_staging` from the lock.

**Sandbox bootstrap for every new thread** (sandbox disk is not persistent)
```
python3 -m venv .venv && . .venv/bin/activate && make deps
make design && make lint && make determinism && make selftest && make validate
```

**How the owner tests this in CML**: no CML test in Stage 1.

## S0-1 Environment check and repository skeleton — 2026-12-13

**Done**
- Inventory, toolchain, web, skeleton: see `reports/validation-stage0.md` (3 PASS / 3 FAIL).
- Skeleton per spec §8 with live `make lint`; other make targets are STUBs.

**Changed**
- Everything is new (first commit).

**Decisions**: D-001 … D-012 in DECISIONS.md.

**Open issues**
- REF-EXPORT.yaml missing → Stage 1 cannot lock the environment. Blocking.
- No GitHub repository → zip fallback (spec §11): `ccna-v2-cml-lab_stage0.zip` + `HANDOFF_stage0.md` in `/mnt/project-files/deliverables/stage0/`. The next thread starts from the newest zip.
- CI workflow not yet run on GitHub.
- node_definitions.json, v1.1 material and START_HERE.md missing (non-blocking now).
- Licence counting of Kali and container nodes unconfirmed (D-012).

**Exact next steps**
1. Owner: upload REF-EXPORT.yaml and create/attach the repository (list in `reports/validation-stage0.md` section C).
2. Short thread: push this skeleton to branch `s0/S0-1`, open the PR, run CI, confirm green.
3. Stage 1 (S1-1) after the owner's "go".

**Sandbox bootstrap for every new thread** (sandbox disk is not persistent)
```
python3 -m venv .venv && . .venv/bin/activate && make deps
apt-get update && apt-get install -y tshark      # only when captures are analysed
make lint
```
Web research: use WebFetch/WebSearch; curl to cisco.com is blocked (D-009).

**How the owner tests this in CML**: no CML test in Stage 0.

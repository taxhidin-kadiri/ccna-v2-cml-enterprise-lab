# Validation report — Stage 0 (S0-1 Environment check and repository skeleton)

Run date: 2026-12-13 (cloud sandbox, Ubuntu 24.04, root, no persistent disk).

## Result table (brief items 1–6)

| # | Item | Result | Evidence |
| --- | --- | --- | --- |
| 1 | Inventory of project files | **FAIL** | Present: official PDF, 00_SPEC.md, 01_STAGE_BRIEFS.md. Missing: **REF-EXPORT.yaml** (blocks Stage 1), node_definitions.json (optional), v1.1 material (0 files; secondary), START_HERE.md (referenced by the Fix loop brief). See table A. |
| 2 | Repository: clone, default branch, test branch | **FAIL** | No repository named `ccna-v2-cml-enterprise-lab` visible: `list_repos` (20 repos of `taxhidin-kadiri`, queries "ccna" and "cml" return none) and GitHub search return 0. Nothing to clone or push. Spec §11 zip fallback applied. |
| 3 | Toolchain | **PASS** | Python 3.13.18; Jinja2 3.1.6, PyYAML 6.0.4, ansible-core 2.22.1, ansible 15.1.0 (bundles cisco.ios 11.7.1), ansible-lint 26.11.1, yamllint 1.38.0 installed from PyPI and re-installed from `requirements.txt` in a fresh venv with identical versions. tshark 4.2.2 (apt), scapy 2.8.0 (pip, not pinned), LibreOffice 24.2.7.2 (docx→pdf conversion tested OK), pandoc 3.1.3, docx skill present (npm docx 9.7.1). Blocked: galaxy.ansible.com (403) → full `ansible` package used (D-005). |
| 4 | Web research | **PASS** (via WebFetch) | WebFetch read a cisco.com page (IOS XE 17 DHCP server guide) and developer.cisco.com (CML 2.11 docs, release notes, FAQ, import page). Direct curl from the sandbox is blocked (403) for www.cisco.com, developer.cisco.com, learningnetwork.cisco.com, ciscolearning.github.io, galaxy.ansible.com (D-009). |
| 5 | REF-EXPORT.yaml analysis | **FAIL** | File not found, so schema version, node_definition IDs and interface-label patterns were not read and nothing was guessed. CML 2.11 release notes state schema 0.3.2 (to be confirmed from the export). Which node types to include: table B. |
| 6 | Repository skeleton | **PASS** | Spec §8 tree with `.gitkeep` placeholders; Makefile (stubs + live `lint`), pinned `requirements.txt`, `ansible/requirements.yml`, `.gitignore`, `.editorconfig`, `.yamllint`, PR template, CI workflow, HANDOFF.md, DECISIONS.md, README/CHANGELOG stubs. `make lint` (yamllint --strict) exit 0. CI workflow written but **not executed** (no GitHub repository). |

Gates: 3 PASS / 3 FAIL. Spec §9 gates (YAML, addressing, L2/L3, determinism, coverage, hygiene) do not apply yet: no generated files exist. `make validate` is a STUB (baseline: none).

## A. Project-file inventory

| File | Status | Note |
| --- | --- | --- |
| 200-301_CCNA_v2.0_Exam_Topics_PDF.pdf | present | 3 pages, 268 KB, sha256 5f0bf00d…a9923e. Pre-check: 29 objectives, 30 lettered sub-objectives, 22 objectives without sub-objectives, 52 leaf items, equal to spec §4. Formal comparison is S1-1 item 3. |
| 00_SPEC.md | present | v1.1, 22.5 KB, sha256 7d0dcf39…fb5e22 |
| 01_STAGE_BRIEFS.md | present | v1.1, 15.6 KB, sha256 ed5d6d60…f4ea7 |
| REF-EXPORT.yaml | **missing** | blocks Stage 1 (environment lock) |
| node_definitions.json | missing (optional) | gives RAM/vCPU per node type for the budget; without it Stage 1 uses the CML sizer output |
| v1.1 material (~247 files: .pkt, .pcapng, PDFs) | missing (0 files by type) | secondary; zip it into the project files if you want pcapng/PDF ideas used |
| START_HERE.md | missing | holds the CML test-report template used by the Fix loop; needed after Stage 2 |
| uploads/ | empty | only an empty `.incoming` folder |

## B. Node types the REF-EXPORT lab must contain (names from spec §5–§6, IDs come from your export)

| Group | Node types (one of each, each with at least two links) |
| --- | --- |
| Cisco | IOL, IOL-L2, Catalyst 9800-CL, Wireless AP (and IOSv, IOSvL2, Catalyst 8000v only if installed) |
| Linux | Alpine, Ubuntu, Desktop, Server (Tiny Core), Kali |
| Containers | Tacacs+, FreeRADIUS, Syslog NG, Nginx, Dnsmasq, Net-Tools |
| Other | Wireless Client, WAN Emulator, External Connector, Unmanaged Switch |

Any type missing from your CML must be listed by name; Stage 1 applies the spec §5 fallback.

## C. Exact list for the owner before Stage 1

1. **Upload `REF-EXPORT.yaml`** to the project files (blocking). Build a throw-away lab with one node of each type in table B, link every node to at least two others so the second interface label appears, then export it as YAML from the CML workbench (the CML docs say labs download as .yaml but do not give the menu path; use the Download/Export action of the lab). Do not start the nodes.
2. **Create the GitHub repository** `taxhidin-kadiri/ccna-v2-cml-enterprise-lab`, with an initial commit (tick "Add a README"; no .gitignore, no licence), and attach it to this project under [Project settings](#project-settings/resources). Then one short follow-up thread pushes this skeleton as branch `s0/S0-1` and opens the PR. Until then the zip in the project files is the source of truth.
3. Optional: `node_definitions.json` — on your CML server, `GET /api/v0/node_definitions` (path from the CML 2.x API; confirm in the server's Swagger UI at `/api/v0/ui/`) or the Tools → Node and Image Definitions page.
4. Optional: v1.1 material as one zip; `START_HERE.md`.
5. Optional, saves a round trip in Stage 1: with that lab open, start only Kali and the six container nodes and read Tools → Licensing; report whether the running-node count rises (spec §2). I did not touch your CML.

No network-policy change is needed: Galaxy and cisco.com are blocked for curl, but the workarounds (bundled collections, WebFetch) work.

## Tool versions

python 3.13.18 · pip 24.0 · git 2.43.0 · gh 2.89.0 · Jinja2 3.1.6 · PyYAML 6.0.4 · yamllint 1.38.0 · ansible-core 2.22.1 · ansible 15.1.0 · ansible-lint 26.11.1 · cisco.ios 11.7.1 · ansible.netcommon 8.8.0 · ansible.utils 6.1.1 · scapy 2.8.0 · tshark 4.2.2 · LibreOffice 24.2.7.2 · pandoc 3.1.3 · node 22.23.5 · docx (npm) 9.7.1 · pdftotext 24.02.0

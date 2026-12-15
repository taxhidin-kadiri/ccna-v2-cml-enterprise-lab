# HANDOFF

Newest entry first. Each entry: done, changed, decisions, open issues, exact next steps, how the owner tests it in CML.

## S1-1 Design (60-node lab) — 2026-12-14

**Status**: done, waiting for the owner's design review. The environment lock from REF-EXPORT.yaml is in place (0 values pending); 14 values are CONFIRM-IN-CML (below).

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

**Decisions**: D-101 … D-135 in DECISIONS.md. Owner to confirm: D-108 (SOHO1 reserved slot), D-109 (IP-plan additions), D-124 (base-state management). Settled by the owner: COUNTED_LIMIT 60 (D-129), the repository (D-134).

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
1. Owner: review `reports/design-review-stage1.md`, answer its two questions (D-108/D-109, D-124), and merge the S0 pull request, then the S1 pull request.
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

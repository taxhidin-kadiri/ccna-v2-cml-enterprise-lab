# HANDOFF

Newest entry first. Each entry: done, changed, decisions, open issues, exact next steps, how the owner tests it in CML.

## S1-1 Design (60-node lab) — 2026-12-14

**Status**: partial. Everything that does not depend on REF-EXPORT.yaml is done; the environment lock is PENDING (list below).

**Update 2026-12-14**: the owner reported a licence of 60 counted nodes. COUNTED_LIMIT is 60 (D-129); D-107 is superseded and D-104, D-105, D-106 no longer constrain the design. G05 now also checks the worst case (Kali and every container counted: 30 of 60). The node mix (20 counted + 40 auxiliary) and RAM_BUDGET are unchanged.

**Done**
- `inventory/lab.yml` (single source of truth): 60 nodes, 72 links, sites, VLANs, subnets, profiles, port profiles, ACLs, DNS, wireless, OOB, lab-only credentials. `inventory/blueprint.yml`: the 52 leaf IDs.
- Generator: `generator/model.py`, `generator/build.py`, templates in `generator/templates/design/`. `make design` renders `design/node-budget.csv`, `ip-plan.csv`, `cabling.csv`, `topology.svg`, `LLD.md`, `PENDING-REF-EXPORT.md`.
- Gates: `generator/validate.py` implements spec §9 as G01-G39; `generator/selftest.py` injects 22 known faults and all 22 are caught.
- Hand-written design files: `design/HLD.md`, `feature-support.md` (F01-F90), `risks.md` (R01-R18), `coverage-matrix.csv` (52 rows), `modules.csv` (26), `ticket-themes.csv` (40).
- `reports/validation-stage1.md`: 35 PASS, 0 FAIL, 3 PENDING, 1 N/A. `reports/design-review-stage1.md`: one-page review for the owner.

**Changed**
- Makefile: `design`, `validate`, `selftest`, `determinism` are live; `build` renders design/ only until S2-1; `docs` stays a stub.
- CI (`.github/workflows/validate.yml`): lint, generated-files diff, determinism, self-test, validate.

**Decisions**: D-101 … D-129 in DECISIONS.md. Owner to confirm: D-108 (SOHO1 reserved slot), D-109 (IP-plan additions), D-124 (base-state management). Settled by the owner: COUNTED_LIMIT 60 (D-129).

**Pending REF-EXPORT.yaml** (gates G01, G02, G09; full list in `design/PENDING-REF-EXPORT.md`)
- topology schema version (expected 0.3.2), node_definition and image_definition IDs for every platform, interface labels for every platform, configuration file format per platform, the boot priority field.

**Open issues**
- No GitHub repository attached: zip fallback (spec §11) in `/mnt/project-files/deliverables/stage1/`.
- Container and Kali licence counting stay undocumented (D-104, D-106) but no longer matter: worst case 30 of 60 counted (G05).
- Kali RAM/vCPU are placeholders until node_definitions.json (D-106).
- Expected features become Verified or Unsupported only in the Stage 2 CML test (feature-support.md).

**Exact next steps**
1. Owner: review `reports/design-review-stage1.md`; answer its two questions; upload REF-EXPORT.yaml (and node_definitions.json if possible); attach the repository.
2. Short follow-up in S1-1 when REF-EXPORT.yaml arrives: fill the PENDING values in `inventory/lab.yml` (platforms and environment), `make design validate` until G01, G02 and G09 PASS.
3. Stage 2 (S2-1) after the owner's approval: configs and both CML topology files from `inventory/lab.yml`.

**Sandbox bootstrap for every new thread** (sandbox disk is not persistent)
```
python3 -m venv .venv && . .venv/bin/activate && make deps
make design && make lint && make determinism && make selftest && make validate
```

**How the owner tests this in CML**: no CML test in Stage 1 (the licence test of D-104 is no longer needed since D-129).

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

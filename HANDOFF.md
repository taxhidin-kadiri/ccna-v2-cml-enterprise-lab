# HANDOFF

Newest entry first. Each entry: done, changed, decisions, open issues, exact next steps, how the owner tests it in CML.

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

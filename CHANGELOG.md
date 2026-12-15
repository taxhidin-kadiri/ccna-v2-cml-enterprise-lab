# Changelog

All notable changes to this project are recorded here. Format: Keep a Changelog; versions follow SemVer.

## [Unreleased]

### Changed
- The owner approved D-108 (SOHO1), D-109 (IP-plan additions) and D-124 (console-first base state) on 2026-12-15.
- Environment lock from the owner's REF-EXPORT.yaml (inventory 0.2.0): schema 0.3.1 (D-130), node_definition IDs for 17 of 18 platforms, interface label patterns checked against every exported label (D-132), configuration as a list of named files, boot waves as CML node `priority` with node staging (D-133). Kali is missing from the export, so ROGUE1 runs on the spec §6 fallback Alpine (D-131): 59264 MiB RAM, 61 vCPU, worst-case counted 29.
- Gates G01, G02 and G09 check the inventory against the committed digest `design/ref-export-digest.yml` and pass (38 PASS, 0 FAIL, 0 PENDING, 1 N/A); the self-test injects 27 faults (new: schema, node definition, label pattern, label extension source, unavailable platform).
- `design/PENDING-REF-EXPORT.md` now reports the lock status and the values to confirm on the owner's CML (CONFIRM-IN-CML).
- COUNTED_LIMIT raised from 20 to 60 after the owner's licence report (D-129); G05 also checks the worst case with every node of undocumented licence status counted.

### Added
- `generator/refexport.py` and `make ref-digest`: distil REF-EXPORT.yaml into `design/ref-export-digest.yml` (D-135); node-budget.csv gains a `cml_priority` column.
- Stage 1 design (S1-1): `inventory/lab.yml` (60 nodes, 72 links) and `inventory/blueprint.yml` (52 leaf IDs); generator (`model.py`, `build.py`, design templates) rendering node budget, IP plan, cabling, topology SVG, LLD and the REF-EXPORT gap list; spec §9 gates G01-G39 in `validate.py` with a fault-injection self-test; HLD, feature support, risks, coverage matrix, module plan and ticket themes; Stage 1 validation report and design review summary.
- Stage 0 repository skeleton: Makefile with stub targets, pinned requirements, ansible collection pins, yamllint config, PR template and a yamllint CI workflow.

# Changelog

All notable changes to this project are recorded here. Format: Keep a Changelog; versions follow SemVer.

## [Unreleased]

### Changed
- COUNTED_LIMIT raised from 20 to 60 after the owner's licence report (D-129); G05 also checks the worst case with Kali and every container counted.

### Added
- Stage 1 design (S1-1): `inventory/lab.yml` (60 nodes, 72 links) and `inventory/blueprint.yml` (52 leaf IDs); generator (`model.py`, `build.py`, design templates) rendering node budget, IP plan, cabling, topology SVG, LLD and the REF-EXPORT gap list; spec §9 gates G01-G39 in `validate.py` with a fault-injection self-test; HLD, feature support, risks, coverage matrix, module plan and ticket themes; Stage 1 validation report and design review summary.
- Stage 0 repository skeleton: Makefile with stub targets, pinned requirements, ansible collection pins, yamllint config, PR template and a yamllint CI workflow.

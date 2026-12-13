# Targets are shared by CI and every work package (spec §8).
# STUB targets print a loud message and exit 0 until the stage that owns them
# lands; they never claim a PASS. Replace the stub, keep the target name.
.DEFAULT_GOAL := help
PYTHON ?= python3
YAMLLINT_PATHS := .github ansible inventory cml configs services design

.PHONY: help deps build validate lint determinism docs

help:
	@echo "Targets: deps build validate lint determinism docs"

deps:  ## install pinned Python packages; collections come from the ansible package
	$(PYTHON) -m pip install -r requirements.txt
	@ansible-galaxy collection install -r ansible/requirements.yml \
	  || echo "NOTE: Galaxy unreachable; using collections bundled in ansible==15.1.0"

build:  ## STUB until Stage 2 (S2-1): generator/build.py
	@echo "STUB: build not implemented yet (Stage 2, S2-1). Nothing was generated."

validate:  ## STUB until Stage 2 (S2-3): generator/validate.py
	@echo "STUB: validate not implemented yet (Stage 2, S2-3). No spec §9 gate was run."

lint:  ## yamllint is live; ansible-lint joins when playbooks exist (Stage 2)
	yamllint --strict -c .yamllint $(YAMLLINT_PATHS)

determinism:  ## STUB until Stage 2 (S2-1)
	@echo "STUB: determinism not implemented yet (Stage 2, S2-1)."

docs:  ## STUB until Stage 5
	@echo "STUB: docs not implemented yet (Stage 5)."

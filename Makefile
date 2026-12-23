# Targets are shared by CI and every work package (spec §8).
# After a change: make build (configs, labs, guide sources), make docs (Word and PDF), make lint validate.
.DEFAULT_GOAL := help
PYTHON ?= python3
STAGE ?= 5
YAMLLINT_PATHS := .github ansible inventory cml configs services design

.PHONY: help deps service-tools docs-tools design ref-digest build validate selftest lint determinism docs links

help:
	@echo "Targets: deps service-tools docs-tools design ref-digest build validate selftest lint determinism docs links (STAGE=$(STAGE))"

deps:  ## install pinned Python packages; collections come from the ansible package
	$(PYTHON) -m pip install -r requirements.txt
	@ansible-galaxy collection install -r ansible/requirements.yml \
	  || echo "NOTE: Galaxy unreachable; using collections bundled in ansible==15.1.0"

SERVICE_TOOLS := bind9-utils syslog-ng-core dnsmasq-base nginx-light freeradius openssh-server openssh-client cloud-init netplan.io tshark tcpdump sshpass

service-tools:  ## Ubuntu/Debian: install the real tools gates G41 (service files), G48 (captures) and G50 (Ansible runs) use (needs root or sudo)
	$(if $(filter 0,$(shell id -u)),,sudo) env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends $(SERVICE_TOOLS)

design:  ## render design/ (CSVs, topology.svg, LLD.md, PENDING-REF-EXPORT.md) from inventory/lab.yml
	$(PYTHON) generator/build.py design

ref-digest:  ## rewrite design/ref-export-digest.yml from the raw export: make ref-digest REF_EXPORT=<path>
	$(PYTHON) generator/refexport.py digest $(if $(REF_EXPORT),--ref $(REF_EXPORT),)

build:  ## render design/, configs/, services/, ansible/ (cfg, inventory) and both CML topology files from inventory/lab.yml
	$(PYTHON) generator/build.py all

validate:  ## spec §9 gates; writes reports/validation-stage$(STAGE).md; exit 1 on any FAIL
	$(PYTHON) generator/validate.py --stage $(STAGE) --report reports/validation-stage$(STAGE).md

selftest:  ## inject known faults into a scratch copy; every one must make its gate FAIL
	$(PYTHON) generator/selftest.py

lint:  ## yamllint is live; ansible-lint joins when playbooks exist (Stage 2)
	yamllint --strict -c .yamllint $(YAMLLINT_PATHS)

determinism:  ## two builds byte-identical, no diff against committed generated files, Word files identical to a fresh render
	$(PYTHON) generator/validate.py --only G34,G35,G53

docs-tools:  ## packages of the Word renderer (Node 20+); LibreOffice, fonts and Poppler are only needed for `make docs`
	cd generator/word && npm ci --no-audit --no-fund
	@for t in soffice pdftotext; do command -v $$t >/dev/null || echo "NOTE: $$t missing: install $(DOCS_TOOLS) before make docs"; done
	@$(PYTHON) -c 'import pikepdf' 2>/dev/null || echo "NOTE: pikepdf missing: $(PYTHON) -m pip install -r generator/word/requirements.txt before make docs"

DOCS_TOOLS := libreoffice-writer-nogui fonts-crosextra-carlito fonts-liberation poppler-utils

docs:  ## render docs/src/<guide>/ to docs/dist/<guide>.docx and .pdf (after make build)
	$(PYTHON) generator/docs.py

links:  ## relative links of every tracked Markdown file must resolve (external links are listed with: python3 generator/linkcheck.py --external)
	$(PYTHON) generator/linkcheck.py

# Changelog

All notable changes to this project are recorded here. Format: Keep a Changelog; versions follow SemVer.

## [Unreleased]

### Added (Stage 3, S3-0)
- Lab-state tooling (spec §7): module registry in the inventory (`lab_states:`, `modules:` for M01-M24 and the capstone, D-167), `generator/startstates.py` (start state = golden minus catalogue features, replace-safe files, console-paste files, D-168, D-169, D-174), generated `labs/golden/`, `labs/<module>/start-state/`, `labs/LAB-STATES.md` and `ansible/playbooks/vars/lab_states.yml`.
- `ansible/playbooks/module_start.yml` (`-e module=Mxx|golden`) and `module_verify.yml` (`-e module=Mxx`) with `tasks/lab_connect.yml`, `tasks/lab_state_apply.yml`, `tasks/lab_module_checks.yml` and `filter_plugins/labstate.py` (D-172, D-173); delivered to ANSIBLE1; start-state bundle delivered to SFTP1 (D-170).
- Gate G44 and five self-test faults (44 cases) (D-177).

### Changed (Stage 3, S3-0)
- Inventory 0.6.0; SFTP1 sshd appends legacy KEX/host-key algorithms for IOS XE SCP clients (D-175); template refactor without golden change (D-176); feature support F23 updated, F105-F110 new; risks R25-R27; CI diff covers labs/; `golden_report` takes a title.

### Added (Stage 2, S2-3)
- `ansible/playbooks/verify_golden.yml` + filter plugin `filter_plugins/golden.py`: 327 checks (205 show-command checks on 18 Cisco devices, 107 probes from ANSIBLE1, 15 syslog arrivals) in the ten brief areas plus interfaces, STP roots, services, reachability and wireless; PASS/FAIL/WARN per check, report file, assert (D-157, D-159).
- `generator/golden.py` generates `ansible/playbooks/vars/golden_expected.yml` and `docs/IMPORT-AND-BOOT.md` (sizing, import, boot waves, first boot, AP1 policy tag, the ten manual checks with SAMPLE output, running verify_golden, troubleshooting, what to send back) (D-163).
- ANSIBLE1 receives the playbook, plugin and expectations in its user-data (D-158); SYSLOG1 relays to ANSIBLE1 UDP 5514 for the arrival check (D-160); PAT checked with a live ICMP flow (D-161).
- Gates G42 (boot guide) and G43 (verify_golden expectations); G29 runs ansible-playbook --syntax-check and ansible-lint (production profile); spec §9 traceability table in the report; self-test 39 cases (D-164).

### Changed (Stage 2, S2-3)
- Inventory 0.5.0 (`services.syslog.verify_relay`, D-165); feature support F100-F104, sources S-TESTAAA and S-SENDLOG; risks R23-R24; CI diff covers docs/.

### Added (Stage 2, S2-2)
- Services of the auxiliary nodes rendered from the inventory by `generator/services.py` into `services/<service>/<NODE>/` and embedded unchanged in both CML files: BIND9 primary/secondary (5 zones, zone transfer), tac_plus, FreeRADIUS (device login + 802.1X user), Syslog NG (file per facility and per sender), Dnsmasq external DHCP (guest VLANs via relay) and public resolver, Nginx sites with `/health`, OpenSSH SFTP/SCP, Ansible control node (Python 3.13 via uv, pinned ansible-core and collections), HV1 bridge + namespace VMs, lldpd on the Ubuntu servers, NMS1 SNMPv3 defaults, MAIL1 SMTP banner (D-147..D-156).
- Ubuntu first-boot bootstrap `services/cloud-init/<NODE>/lab-bootstrap.sh`: packages over the OOB NIC, PASS/FAIL per step in `/var/lib/lab-bootstrap.status`.
- Generated `ansible/ansible.cfg` and `ansible/inventory/hosts.yml` (18 Cisco devices, groups per platform and site).
- Gate G41 (service files: embedded unchanged, consistent with the device configs, accepted by named, syslog-ng, dnsmasq, nginx, freeradius, sshd, cloud-init, netplan, ansible); `make service-tools`; CI installs the tools; self-test 35 cases.

### Changed (Stage 2, S2-2)
- Inventory 0.4.0: `services:` section, `nodes[].services`, `nodes[].web`; LLD section 19; feature support F68-F83 updated, F94-F99 new; risks R20-R22.

### Added (Stage 2, S2-1)
- Generator for the lab itself: `generator/devices.py`, `generator/hosts.py`, `generator/cml.py` and Jinja2 role templates (`templates/ios/`, `templates/hosts/`); `make build` renders design/, configs/ and cml/ (D-137).
- `cml/ccna-v2-ent60-golden.yaml` and `cml/ccna-v2-ent60-base.yaml` (60 nodes, 72 links, schema 0.3.1, node staging by priority) and 120 configuration files under `configs/golden/` and `configs/base/` (D-138, D-139).
- Gates G29 (config checks) and G40 (generated CML files against REF-EXPORT and the inventory); G34/G35 cover configs/ and cml/; self-test 32 cases (D-146).

### Changed
- Inventory 0.3.0: lab credential `wlc_ssc_password` (D-144), provider management domain `example.net` (D-142), ROGUE1 on Alpine confirmed final by the owner (D-136).
- CI checks that configs/ and cml/ are up to date; `make validate` defaults to Stage 2.
- The owner approved D-108 (SOHO1), D-109 (IP-plan additions) and D-124 (console-first base state) on 2026-12-15.
- Environment lock from the owner's REF-EXPORT.yaml (inventory 0.2.0): schema 0.3.1 (D-130), node_definition IDs for 17 of 18 platforms, interface label patterns checked against every exported label (D-132), configuration as a list of named files, boot waves as CML node `priority` with node staging (D-133). Kali is missing from the export, so ROGUE1 runs on the spec §6 fallback Alpine (D-131): 59264 MiB RAM, 61 vCPU, worst-case counted 29.
- Gates G01, G02 and G09 check the inventory against the committed digest `design/ref-export-digest.yml` and pass (38 PASS, 0 FAIL, 0 PENDING, 1 N/A); the self-test injects 27 faults (new: schema, node definition, label pattern, label extension source, unavailable platform).
- `design/PENDING-REF-EXPORT.md` now reports the lock status and the values to confirm on the owner's CML (CONFIRM-IN-CML).
- COUNTED_LIMIT raised from 20 to 60 after the owner's licence report (D-129); G05 also checks the worst case with every node of undocumented licence status counted.

### Added
- `generator/refexport.py` and `make ref-digest`: distil REF-EXPORT.yaml into `design/ref-export-digest.yml` (D-135); node-budget.csv gains a `cml_priority` column.
- Stage 1 design (S1-1): `inventory/lab.yml` (60 nodes, 72 links) and `inventory/blueprint.yml` (52 leaf IDs); generator (`model.py`, `build.py`, design templates) rendering node budget, IP plan, cabling, topology SVG, LLD and the REF-EXPORT gap list; spec §9 gates G01-G39 in `validate.py` with a fault-injection self-test; HLD, feature support, risks, coverage matrix, module plan and ticket themes; Stage 1 validation report and design review summary.
- Stage 0 repository skeleton: Makefile with stub targets, pinned requirements, ansible collection pins, yamllint config, PR template and a yamllint CI workflow.

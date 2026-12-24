# Changelog

All notable changes to this project are recorded here. Format: Keep a Changelog; versions follow SemVer.

## [Unreleased]

## [1.1.0] - 2026-12-24

Fix loop after the owner's first CML test: every node with an IPv4 address reaches the real Internet, by address and by
name. Import the new golden file; the change is not tested on a device yet (R50).

### Added
- INET is connected to the CML NAT network (new link OOB-SW1 port6 to INET Ethernet1/1, 73 links): DHCP address, default
  route from the lease, PAT for the public ranges of the lab, DNS forwarding with `ip dns server` (D-317 to D-319).
- verify_golden area "Real Internet" (best effort), boot guide section 5.4 with tests and a troubleshooting table (D-323).
- Gate G59 "Real Internet" and eight self-test faults (D-324); Command Reference rows for `ip dns server` and Null0 routes.

### Changed
- EDGE1 and EDGE2 translate the transit links and loopbacks too, so routers and switches get out (D-320).
- DMZ-IN lets WEB-DMZ open DNS, web and ping sessions to the Internet and denies 10.0.0.0/8 first; T34 and M21 follow (D-321).
- BR2-V6HOST1 also takes an IPv4 lease (D-322); ISP1 and ISP2 resolve names through PUB-DNS.
- INET sends 10.0.0.0/8 to Null0 instead of having no route; the texts of M18 and M20 follow (D-318).

### Not included
- WAN-EMU1, OOB-SW1 and EXT-NAT1 have no address of their own. The base file has no Internet access until it is configured.
  IPv6 stays inside the lab.

## [1.0.0] - 2026-12-23

Release after the independent QA audit of Stage 7 ([reports/qa-audit.md](reports/qa-audit.md)). Still open and not
claimed by this release: no CML test has been run, so nothing is proven on real devices (R43); the exam date is
missing, so gate G58 stays PENDING; the author name and the licences are defaults the owner has not confirmed (D-307).

### Fixed (Stage 7, S7-1)
- QA-01: DAI drops the ARP of every DHCP client whose lease is older than the switch's DHCP snooping bindings. Module
  M22 now renews the clients of the DAI VLANs right after the switch configuration (table generated from the
  inventory), and `labs/LAB-STATES.md` and the boot guide name the same step for the way back to golden and for a
  switch reload (D-312).
- QA-02: `wireless config vwlc-ssc` is a privileged EXEC command of the 9800-CL, so it left the WLC1 day-0
  configuration; the boot guide (section 5.3) and the capstone run it after the first boot and check
  `show wireless management trustpoint`; the Command Reference lists it in EXEC mode; R13, F60, F92 and the WLC1
  notes no longer claim an EEM applet that was never configured (D-311, D-314).
- QA-03: README node table (seven nodes in the last row, not eight; the IoT device runs on the Server node and the
  mail server on Alpine).
- QA-07: the npm files of the Word renderer said `UNLICENSED`; they now say MIT like `LICENSE` (D-307 default).

### Changed (Stage 7, S7-1)
- Inventory 1.0.0 (D-313): every generated header, both CML files (WLC1 configuration, ANSIBLE1 and SFTP1 user-data
  with the start-state bundle). Import the new golden or base file before the next CML test.
- Guides rendered again: 01 (M22, import and boot, capstone), 02 (certificate command in EXEC mode, trustpoint
  check), 03 to 05 (version only).

### Added (Stage 7, S7-1)
- `reports/qa-audit.md` (findings by severity with evidence and fix) and `reports/validation-stage7.md`.

## [1.0.0-rc] - 2026-12-23

Release candidate: everything of Stages 0 to 6. No CML test has been run yet; the version becomes 1.0.0 after the independent QA audit (Stage 7).

### Added (Stage 6, S6-1)
- README with pitch, topology, coverage by domain, node and image table, quick start, lab-only credentials, index, automation, skills, "AI-assisted, human-validated" section with the true testing status, roadmap, disclaimer and licence.
- `docs/ai-build-process.md`, `LICENSE` (MIT), `LICENSE-docs` (CC BY 4.0), `CONTRIBUTING.md` (D-307, D-308).
- `generator/linkcheck.py` and `make links`: relative links of all tracked Markdown files must resolve; CI step added (D-309).

### Added (Stage 5, S5-5)
- Exam Map and Study Plan `docs/dist/05-Exam-Map-and-Study-Plan.docx` and `.pdf` (65 pages): each of the 52 leaf items with its sections in documents 01 and 02 and its exercises; a plan of 86 steps and about 91 hours with a pace table, week plans, a list of what to leave out and the exam day; a readiness checklist with a proof for each leaf item; client commands for Windows, macOS and Linux with six cases; wireless principles; IPsec VPNs; the 20 prompt drills and five reviews of `ai-ops/`; all answers in one chapter; sources in `docs/src/05-Exam-Map-and-Study-Plan/` (D-299 to D-304).
- One input for the exam date: `exam_date` in `plan.yml`. With a date the book has a calendar, without one it has week plans (D-298).
- `generator/examplan.py`; two figures (2.4 GHz channels, IPsec packets); gates G57 and G58 with 20 self-test faults (180 cases).

### Added (Stage 5, S5-4)
- Troubleshooting Solutions `docs/dist/04-Troubleshooting-Solutions.docx` and `.pdf` (130 pages): for each of the 40 tickets the causes with the output line that proves them, the reason, the evidence with marked lines, the difference from the golden configuration, the repair, the lines to see afterwards and the exam lesson; chapters on judging an answer and on kinds of proof; all 66 causes in one table, sorted again by kind, symptom and command; sources in `docs/src/04-Troubleshooting-Solutions/` (D-290 to D-294, D-296).
- `generator/solutions.py`; gate G56 and twelve self-test faults, one more for G47 (160 cases).
- The solutions of the tickets answer all 266 commands of the evidence lists (D-289).

### Changed (Stage 5, S5-4)
- Word renderer: marked output lines, and a command stays on the page of its output. The Lab Guide has 254 pages instead of 252 (D-292).

### Fixed (Stage 5, S5-4)
- `show ip route <address>` never shows the default route: solution of T04, module M20 and section 3.1 of the Command Reference (D-295).
- Solutions of T29, T32 and T40: wording and the order of the causes. SAMPLE of T23: the violation counter is 14, not 0.

### Added (Stage 5, S5-3)
- Troubleshooting Workbook `docs/dist/03-Troubleshooting-Workbook.docx` and `.pdf` (107 pages): how to work on a ticket, a troubleshooting method with one solved case and five approaches, syslog severity and message tables, all 40 tickets without answers with a worksheet each, graded hints in their own chapter, progress log and leaf table; sources in `docs/src/03-Troubleshooting-Workbook/` (D-280 to D-285).
- `generator/workbook.py`; gate G55 and eleven self-test faults (147 cases): the tickets are complete and no answer is in the book (D-286).

### Changed (Stage 5, S5-3)
- Word renderer: relative column widths and a mail box for the text of a ticket. The Lab Guide files are unchanged.

### Fixed (Stage 5, S5-3)
- Command Reference section 3.3.6: the message for a duplicate OSPF router ID is `%OSPF-4-DUP_RTRID1` (D-287).

### Added (Stage 5, S5-2)
- Command Reference `docs/dist/02-Command-Reference.docx` and `.pdf` (114 pages): 79 entries by blueprint leaf with 458 commands (mode, syntax, effect in this topology, configuration block, verification, troubleshooting), symptom table, leaf table and command index; sources in `docs/src/02-Command-Reference/` (D-272 to D-277).
- `generator/cmdref.py` with a registry of five domains and the supporting commands; `generator/README.md` describes its format.
- Gate G54 and ten self-test faults (136 cases): every command of the lab is in the book, and every example matches its printed syntax (D-273, D-274).

### Changed (Stage 5, S5-2)
- Word renderer: unnumbered front chapter, contents with three levels, line breaks in table cells; a PDF is only written again when its .docx changed (D-276, D-278). The Lab Guide files are unchanged.

### Added (Stage 5, S5-1)
- Lab Guide `docs/dist/01-Lab-Guide.docx` and `.pdf` (252 pages): topology, addressing, import and boot, 24 modules with goal, tasks, configuration walkthrough, verification and common mistakes, capstone, blueprint coverage; sources in `docs/src/01-Lab-Guide/` (D-264 to D-267).
- `make docs` and `make docs-tools`: shared Word renderer for the five guides (`generator/mddoc.py`, `generator/word/`, `generator/docs.py`) with page numbers in the table of contents (D-268, D-269).
- Gates G52 and G53 and nine self-test faults (126 cases); CI installs the Node packages of the renderer (D-270).

### Fixed (Stage 5, S5-1)
- Module M15 solution: wording of the OSPF introduction; module M19 solution: double dot after the mail server name.

### Added (Stage 4, S4-5)
- AI-Ops `ai-ops/`: agentic AI in network operations (loop, guardrails, approval, audit log), 20 "select the best prompt" drills, 5 reviews of AI answers, exercise X01 with answer key (D-256, D-261, D-262).
- `ai-ops/sanitize.py`: removes secrets, hashes, keys, SNMP communities and public addresses from show output, with consistent placeholders, `--strict`, `--map`, `--check` and `--restore`; ANSIBLE1 carries it (D-257, D-258).
- `generator/aiops.py`, gate G51 and twelve self-test faults (117 cases) (D-259, D-260).

### Changed (Stage 4, S4-5)
- Gate G50 plays X01 on the simulated devices and simulates the ping probe of the tickets; CI also checks `tickets/` and `ai-ops/` for differences after a build (D-263).
- Inventory 0.17.0; coverage rows 2.4, 3.2.b, 5.1 and 5.2; feature support F176-F179; risks R41, R42, R24 updated.

### Added (Stage 4, S4-4)
- Ansible exercises `labs/ansible/`: index and playbook reference, ad-hoc cookbook with 25 commands, exercises A01-A06 with answer keys (D-251, D-255).
- `ansible/playbooks/backup_config.yml`: configuration backups to SFTP1 over SCP or SFTP, read back and compared (D-250, D-252); filter plugin `netops.py`; generated `vars/netops.yml`.
- `generator/automation.py`, `generator/iossim.py` (simulated devices), gates G49 and G50, ten self-test faults (105 cases); `ansible-pylibssh` and `paramiko` pinned, `sshpass` in `make service-tools` (D-249, D-251).

### Changed (Stage 4, S4-4)
- `collect_show.yml`: evidence sets, ticket commands, run labels, `INDEX.txt`, verdict, show and dir commands only (D-248, D-254); module M23 updated.
- SFTP1 links `/backups` in the root directory (D-253); inventory 0.16.0; feature support F170-F175; risks R39, R40, R24 updated; the self-test runs four cases at a time and G50 runs beside the other gates.

### Added (Stage 4, S4-3)
- Packet capture exercises C01-C10 under `labs/captures/`, `generator/captures.py`, gate G48 and seven self-test faults (D-239 to D-247); inventory 0.15.0.

### Added (Stage 4, S4-2)
- Tickets T21-T40 under `tickets/`: 14 level 2 tickets (T21-T34, two related faults each) and 6 level 3 tickets (T35-T40, three faults on several devices or hosts, exam-style with a time box of 25-35 minutes), each with `ticket.md`, `inject.cfg`, `restore.cfg` and `tickets/solutions/Txx.md`; T25 is the option-82 + DHCP snooping case (D-230, D-231).
- Registry fields `pre_triggers` (steps before the fault) and `timebox` (L3), a fifth play in `ticket_inject.yml` and the time box in its report (D-228); five known commands and `chown` (D-229).
- Five self-test faults for G47 (L3 without time box, access-list fix without its number in the registry and in a solution, unknown pre-trigger command, ticket without its time box line).

### Changed (Stage 4, S4-2)
- Configuration simulator: 14 more single-value lines (D-226) and access-list mode with sequence numbers; ticket fixes replay in the same run as their fault, and configuration comparisons keep the order of access-list entries (D-227).
- Inventory 0.14.0; theme rows T21-T40 and coverage matrix (`ticket_themes`, `hands_on_task`) updated; `tickets/README.md` describes the three levels; feature support F146-F156 with sources S-ACLSEQ to S-OPT43; risks R36-R38; risk R24 sizes (ANSIBLE1 user-data about 456 KB, golden YAML about 874 KB).
- yamllint (G30) ignores the run-time folders `ansible/state/` and `ansible/reports/` (D-238).

### Added (Stage 4, S4-1)
- Tickets T01-T20 (L1, one fault each) under `tickets/`: `ticket.md` (symptom, scope, start point, three graded hints, evidence, done-when, restore), `inject.cfg` and `restore.cfg` for the console, `tickets/solutions/Txx.md` (root cause, evidence, fix, verification, exam lesson) and `tickets/README.md`; 19 hands-on tickets and one SAMPLE reading exercise (T02) (D-217, D-219, D-220, D-221, D-224).
- `ansible/playbooks/ticket_inject.yml`, `ticket_verify.yml`, `ticket_restore.yml` (`-e ticket=Txx`), tasks `ticket_device.yml` and `ticket_step.yml`, ticket filters in `filter_plugins/labstate.py` and `vars/tickets.yml` (D-218).
- `generator/tickets.py`, gate G47 (tickets) and nine self-test faults (83 cases) (D-222).

### Changed (Stage 4, S4-1)
- G45 and G47 share one document checker; new module and host commands for ticket evidence; the configuration simulator handles `switchport trunk allowed vlan add|remove` (D-222, D-223); inventory 0.13.0 (`tickets:` registry); ticket themes T04, T05, T16 and T20 updated; `labs/LAB-STATES.md` section 6 describes the ticket workflow; Makefile `STAGE ?= 4`; the coverage matrix names the S4-1 tickets in 21 hands-on task cells; feature support F137-F145 (sources S-OSPFMTU to S-BIND); risks R34, R35, R24 updated.

### Added (Stage 3, S3-6)
- Capstone `labs/capstone/` (CAP, 39 leaves): rebuild the 13 company devices from the base YAML to golden in three phases of 120 minutes (switching; addressing and routing; services, security and operations), with a checkpoint per phase in `verify.md`, the solution per phase and device in `solution.md`, a 100-point scorecard (20 items, pass mark 80) and estimated target times of 70, 100 and 100 minutes (D-211, D-212, D-215).
- `labs/capstone/given/<NODE>.paste.txt`: console pastes that bring INET, ISP1, ISP2, SOHO1 and WLC1 from base to golden before the clock starts (D-213).
- Filter `lab_score` and the capstone score in `module_verify.yml`: 366 checks (192 golden device checks, 80 reused module checks, 94 probes), points per item, per phase and in total (D-214).
- `generator/capstone.py`, gate G46 (capstone) and nine self-test faults (74 cases) (D-216).

### Changed (Stage 3, S3-6)
- G45 replays the solution of an import-base module from the base configuration; G31 also fails when a module lists a leaf its coverage row does not name (11 rows gained CAP); 22 new WHY reasons; the `ip tacacs/radius source-interface` and `description` reasons corrected, so the M08, M09, M11 and M17 solutions are regenerated; inventory 0.12.0 (CAP `ready`); modules.csv CAP row; feature support F134-F136, risk R33 (D-216).

### Added (Stage 3, S3-5)
- Practice modules M23-M24 (Domain 5) under `labs/`: management approaches (device CLI, controller WLC1, standalone AP2, cloud as concept, Ansible, infrastructure as code) with Ansible inventory, ad-hoc commands, backups, check mode, idempotency and rollback; SNMP (v2c and v3 polls from NMS1, ACL 20, a config trap read with tshark) and syslog (message parts, severities, facilities, PRI, trap levels).
- `ansible/playbooks/collect_show.yml`: show output and configuration backups per run on ANSIBLE1 (D-207); G45 checks of ad-hoc Ansible lines (D-206); Domain 5 module and host commands and WHY reasons (D-205); 11 module checks; four self-test faults (65 cases).

### Changed (Stage 3, S3-5)
- NMS1 `snmp.conf` comment uses numeric OIDs (D-209); inventory 0.11.0 (M23-M24 `ready`); modules.csv notes; feature support F129-F133, sources S-SNMPSEC to S-SYSLOGRFC; risk R32 (D-210).

### Added (Stage 3, S3-4)
- Practice modules M17-M22 (Domain 4) under `labs/`: device access with local users, TACACS+/RADIUS AAA and SCP/SFTP; NAT and PAT (four addresses, static NAT of WEB-DMZ); DNS records (every record type, NXDOMAIN against NODATA, split DNS, zone transfer); IPsec VPN concepts with the SOHO1-EDGE2 static VTI; IPv4 ACLs (standard/extended, numbered/named, VTY, guest, edge); Layer 2 security (DHCP snooping, DAI, storm control, RA guard, port security and err-disable recovery) (D-198 … D-202).
- 77 reasons and 18 module commands for Domain 4, host commands for SCP/SFTP, DNS and ARP tests, `ModuleContext.dns()` and `ifs_with()` (D-200); replay side effect of `aaa new-model` (D-199); 22 module checks; four self-test faults (61 cases).

### Changed (Stage 3, S3-4)
- Start-state feature `ipsec` also removes the static routes out of the tunnel (D-198); inventory 0.10.0 (M17-M22 `ready`); modules.csv notes (M19 starts from golden, D-202); feature support F124-F128, source S-AAALOCAL; risk R31 (D-203).

### Added (Stage 3, S3-3)
- Practice modules M14-M16 (Domain 3) under `labs/`: routing table and static routing (default, network, host, floating; forwarding-decision table; failover test), single-area OSPFv2 and OSPFv3 (router IDs, point-to-point, DR/BDR on VLAN 900), HSRP and VRRP status (states, virtual MACs, preemption, failover) (D-194 … D-196).
- Route reasons from the inventory and OSPF/FHRP helpers in `ModuleContext` (D-192); Domain 3 module command list (D-193); 15 module checks; three self-test faults (57 cases).

### Changed (Stage 3, S3-3)
- Inventory 0.9.0 (M14-M16 `ready`); modules.csv notes; feature support F120-F123, sources S-OSPFDEF, S-DHCPAD, S-VRRP; risk R30 (D-197).

### Added (Stage 3, S3-2)
- Practice modules M08-M13 (Domain 2) under `labs/`: interfaces, trunks and SVIs; EtherChannel with LACP (L2 and L3); edge ports; CDP/LLDP against the documentation; L2/L3 troubleshooting toolkit; Rapid PVST+ (D-186 … D-190).
- `ModuleContext.delta` and the `restore` macro: solutions generated from the golden-minus-start difference with 47 new reasons (D-185); Domain 2 module command list (D-189); 23 module checks; three self-test faults (54 cases).

### Changed (Stage 3, S3-2)
- Inventory 0.8.0 (M08-M13 `ready`, M09 strip adds the L3 bundle CORE1 Po2 / DCSW1 Po1, M11 start state `descriptions`); coverage matrix rows 2.1.a-2.5.d; modules.csv; feature support F115-F119, source S-HSRP; risk R29 (D-191).

### Added (Stage 3, S3-1)
- Practice modules M01-M07 (Domain 1) under `labs/`: README, verify and solution generated by `generator/modules.py` from `generator/templates/labs/modules/` (D-180); M03 start state with three interface addressing faults through the new start-state feature `ipv4_addresses` (D-179).
- 16 module checks with SAMPLE text in the inventory (D-183); gate G45 (module documents, commands, addresses, SAMPLE labels, solution replay to golden) and seven self-test faults (51 cases) (D-181, D-182).

### Changed (Stage 3, S3-1)
- Inventory 0.7.0 (modules M01-M07 `ready`, M03 strip, M02/M04 verify areas); coverage matrix rows 1.1-1.7; modules.csv M03; feature support F111-F114; risk R28; source `cml-wan-emulator` (D-184).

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

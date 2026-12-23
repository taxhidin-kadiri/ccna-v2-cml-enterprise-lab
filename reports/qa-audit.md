# Independent QA audit (Stage 7, S7-1)

Auditor: a new session that did not build the project (Claude Opus 5.5, highest effort), working as a strict senior
network engineer and CCNA instructor. HANDOFF.md, the validation reports and project memory were treated as claims to
check, not as evidence. Branch `s7/S7-1` from `main` 562b936, 2026-12-23.

**Result: 0 critical, 2 major and 5 minor findings. Both major findings and two minor findings are fixed in the
inventory, templates and generator; the build, all gates and the self-test pass after the fixes.** No finding needed a
change of the node budget, the IP plan, the image choices or the spec.

| ID | Severity | Finding | Status |
| --- | --- | --- | --- |
| QA-01 | major | Module M22 turns on DAI with an empty binding table, so every DHCP client loses its gateway | fixed |
| QA-02 | major | An EXEC-only 9800-CL command sits in the WLC1 day-0 configuration, so AP1 cannot join | fixed |
| QA-03 | minor | README node table sums to 61 and puts two hosts on the wrong image | fixed |
| QA-04 | minor | Blueprint weak spots: no ticket for 3.2.c and 2.5.c, no injected DNS record fault in M19 | open |
| QA-05 | minor | Untested assumptions to watch in the first CML test | open |
| QA-06 | minor | No gate can catch a command in the wrong CLI mode | open |
| QA-07 | minor | The Word renderer's npm files say `UNLICENSED`, the repository says MIT | fixed |

What this audit cannot prove: behaviour on real IOL, IOL-L2 and 9800-CL nodes. No CML test has been run (R43), so
every device output in the repository stays SAMPLE or Expected. The exam date is still missing (G58 PENDING).

## 1. Gates and rebuild (brief item 1)

Tools: Python 3.13.18, Jinja2 3.1.6, PyYAML 6.0.4, yamllint 1.38.0, ansible-core 2.22.1, ansible-lint 26.11.1,
Node v22.24.0 with docx 9.7.1, LibreOffice from the Ubuntu archive (see `reports/validation-stage7.md`).

| Check | Before (main 562b936) | After the fixes |
| --- | --- | --- |
| `make build`, then `git status` on generated paths | no difference | no difference |
| `make lint` (yamllint 1.38.0, strict) | clean | clean |
| `make determinism` (G34, G35, G53) | 3 PASS | 3 PASS |
| `make links` | 296 relative links, 0 broken | 299 relative links, 0 broken |
| `make validate` | 57 PASS / 0 FAIL / 1 PENDING | 57 PASS / 0 FAIL / 1 PENDING (`reports/validation-stage7.md`) |
| `make selftest` | 180/180 faults caught | 180/180 faults caught; CI runs it again on the final commit |

The self-test was read as well as run: each gate has injected faults that must make it fail, so a PASS is not
vacuous. The gates prove consistency (addresses, VLANs, references, replays, syntax of the service files), not device
behaviour; both major findings below passed every gate for that reason (QA-06).

## 2. Blueprint audit (brief item 2)

The official PDF (3 pages, read with pdftotext) has 5 domains weighted 25/25/20/20/10 %, 29 objectives and 30
lettered sub-objectives, so 52 leaf items. Spec §4, `inventory/blueprint.yml` and `design/coverage-matrix.csv` use the
same 52 IDs and verbs. Objective 3.1 lists "routing protocol, prefix/mask, administrative distance, metric, and default
route"; M14 has a task for each of them.

Every leaf has a hands-on task in the coverage matrix (G31 checks it; read by hand for 1.1, 1.2, 1.5.a, 4.5, 5.1, 5.3
and 5.4). The spec §9 ticket minimum holds: 1.1 (T01, and T02 as the documented SAMPLE exception, because IOL has no
physical layer) and 3.4 (T19, T22) have exactly two tickets, the other ten objectives three to six. Weak spots are in
QA-04.

## 3. Configuration audit (brief item 3)

Read in full: CORE1, EDGE1, EDGE2, ACC1, BR2-R1, ISP1, ISP2, INET, SOHO1 and WLC1; BR1-R1 and BR1-R2 (DHCP, VRRPv3,
OSPF); the DHCP snooping and DAI lines of all five access switches; the Linux files of HV1, DNS1, DHCP-EXT1, PHONE1 and
ROGUE1. Checked without a finding:

- IOS XE syntax of AAA (TACACS+ at HQ, RADIUS at the branches, `local` fallback, console list `CONSOLE`), SSH v2,
  SCP server, SNMPv2c with ACL 20 and SNMPv3 `priv`, syslog facility, severity and source, IKEv2 static VTI, VRRPv3
  (`address ... primary`), HSRPv2 with an IPv6 group on FE80::1, RA guard policies, port security, storm control,
  DHCP snooping with option 82 at HQ (`ip dhcp relay information trusted` on the core SVIs) and without insertion at
  the branches, whose routers are the DHCP servers; the HQ pools on EDGE1 and option 43 of the AP pool
  (`f104.0a0a.6305` = WLC1 10.10.99.5).
- Cross-device consistency: native VLAN 999 and the allowed lists on both ends of each trunk; STP root priorities
  against the FHRP priorities (CORE1 24576 and active for VLANs 10, 30, 70, 99; CORE2 for 20, 40, 60); OSPF router
  IDs equal Loopback0, point-to-point on the WAN links, broadcast on VLAN 900 with EDGE1/EDGE2 priority 0 and CORE1
  255; passive user interfaces; default routes originated with metrics 10 (EDGE1) and 20 (EDGE2).
- NAT and ACL logic and direction: ACL 120 inbound on EDGE1 Ethernet0/0 is evaluated before NAT, so it names the
  global address 198.51.100.80; ISP1 routes 198.51.100.64/27 to EDGE1; DMZ-IN and GUEST-IN are inbound; guests get
  PUB-DNS 203.0.113.53 from DHCP-EXT1, so `deny ip any 10.0.0.0 0.255.255.255` does not break their DNS; no outbound
  ACL on an IOL-to-IOL interface; no NAT on Tunnel0 of EDGE2 and SOHO1.
- Branch-2 static design: default via ISP2, floating default with AD 200 and 10.0.0.0/8 via EDGE2, IPv6 statics;
  EDGE2 carries the matching statics and the host routes 10.0.0.21/32 and 10.0.0.31/32, as no redistribution is used.
- Linux: servers keep their default route on the OOB NIC and reach the lab and the documentation ranges by explicit
  routes; HV1's netplan bridge sets `stp: false` (netplan's default is on, which would err-disable DCSW1 Po10 through
  BPDU guard); PHONE1 runs DHCP on eth0 and on eth0.20 (voice VLAN).
- Feature-support claims: the Verified rows F30 to F50 match the IOL-L2 test table of the CML documentation;
  storm control, DAI, RA guard and VRRPv3 are rightly Expected. F92 did not match its source (QA-02).

## 4. Lab audit (brief item 4)

Sample drawn with `random.Random(20261223).sample` (D-315): modules M03, M04, M06, M09, M17, M18, M19, M20, M22,
M23; tickets T02, T03, T05, T18, T20, T22, T28, T33, T36, T39. For each: start state (the console paste generated from
the golden-to-start difference), tasks, evidence and solution.

| Item | Solvable from its start | Evidence | Solution | Note |
| --- | --- | --- | --- | --- |
| M03 | yes (two wrong masks on BR2-R1, BR1-R1 takes BR1-R2's 10.21.20.3) | SAMPLE | correct, minimal | - |
| M04 | yes (IPv6 removed on CORE1/CORE2 Vlan10 and BR2-R1 Ethernet0/2.10) | SAMPLE | correct | - |
| M06 | yes (golden; the student makes the fault drills on PC3) | SAMPLE | correct | - |
| M09 | yes (CORE1 Po1/Po2, CORE2 Po1, DCSW1 Po1/Po10 removed; DCSW1 keeps HQ through CORE2 Po2) | SAMPLE | correct | - |
| M17 | yes (AAA and SCP removed, `login local` keeps the SSH path) | SAMPLE | correct | - |
| M18 | yes (NAT removed on EDGE1, EDGE2, BR2-R1, SOHO1) | SAMPLE | correct | - |
| M19 | yes (golden) | SAMPLE | correct | no injected record fault (QA-04) |
| M20 | yes (crypto and Tunnel0 removed; SOHO1 on its console) | SAMPLE | correct | - |
| M22 | no, as written | SAMPLE | restored golden, but cut off every DHCP client | QA-01, fixed |
| M23 | yes (golden) | SAMPLE | correct | - |
| T02 | reading exercise (SAMPLE, IOL has no physical layer) | SAMPLE | correct duplex analysis | - |
| T03 | yes (IOT1 default gateway) | SAMPLE | correct | - |
| T05 | yes (`no-autoconfig` prefix on both cores) | SAMPLE | correct, minimal | - |
| T18 | yes (hello 5, so dead 20, on BR1-R2; OSPFv3 stays FULL) | SAMPLE | correct | - |
| T20 | yes; the restore runs `rndc retransfer` on DNS2, which holds the higher serial of the fault | SAMPLE | correct | - |
| T22 | yes (VLAN 60 deleted and SVI shut on CORE2) | SAMPLE | correct, both faults needed | - |
| T28 | yes (policy role and attachment on ACC2) | SAMPLE | correct, both faults needed | - |
| T33 | yes (inside interface and ACL entry on EDGE1) | SAMPLE | correct | - |
| T36 | yes (three layered faults: CORE1 ACL 20, ACC3 SNMPv3 user, NMS1 address) | SAMPLE | correct | QA-05 |
| T39 | yes (snooping trust, pool gateway, OSPF network type) | SAMPLE | correct, SPF two-way check explained | - |

## 5. Documents audit (brief item 5)

The gates already check that the devices, interfaces, addresses and commands named in the documents exist in the
generated configurations and that output is labelled SAMPLE: G39 (design), G42 (boot guide), G45 (modules), G47
(tickets) and G52 to G57 (guides). Read by hand: README, IMPORT-AND-BOOT, LAB-STATES, the M22 and capstone texts, the
Command Reference rows of the controller, feature-support and risks. Nothing SAMPLE is presented as real; all five
guides say "No CML test of this lab has been run yet". Errors found: QA-02 (mode of the certificate command, a risk
mitigation that was never built) and QA-03 (README table).

## 6. Repository audit (brief item 6)

- Hygiene: no private keys, tokens or passwords outside the `LabOnly-` set; addresses only from the plan and the
  documentation ranges (G36, G37 and a separate grep); no third-party files (G38).
- Licences: `LICENSE` (MIT) and `LICENSE-docs` (full CC BY 4.0 legal code); author and licences are still the
  unconfirmed defaults of D-307. The npm files of the Word renderer disagreed (QA-07, fixed).
- CI: `.github/workflows/validate.yml` runs on every pull request and on pushes to `main`: yamllint, the rebuild with
  `git diff --exit-code` on the generated paths, determinism, links, self-test and validate, with the pinned
  `requirements.txt` and `package-lock.json`.
- README: accurate on the testing status; node table wrong (QA-03, fixed).

## 7. Findings

### QA-01 (major, fixed): DAI starts with an empty binding table

- **Evidence**: `labs/M22-layer2-security/solution.md` task 3 turned on `ip dhcp snooping` and
  `ip arp inspection vlan ...` in one block, with no step for the clients. The start state has no snooping, so no
  binding exists. The IOS pools lease for 1 day (`lease 1`) and the guest ranges of DHCP-EXT1 for 4 hours, so the
  clients renew only after 12 or 2 hours. DAI drops every ARP on an untrusted port without a binding, so PC1 to PC4,
  the phones, GUEST1, V6HOST1 and the branch PCs lose their gateway, and the success criteria ("the binding table
  holds the DHCP clients", "PC3 keeps the gateway's real MAC") cannot be met. The same happens on the way back to
  golden from M22 and after a reload of an access switch (`labs/LAB-STATES.md`, console fallback).
- **Fix** (D-312): task 4 of the M22 solution renews the DHCP clients of the DAI VLANs (table and commands generated
  from the inventory), and task 3 and `verify.md` say why; `labs/LAB-STATES.md` and the failure table of
  `docs/IMPORT-AND-BOOT.md` name the step; Lab Guide rendered again.

### QA-02 (major, fixed): an EXEC command in the WLC1 day-0 configuration

- **Evidence**: `configs/golden/WLC1.cfg` held `wireless config vwlc-ssc key-size 2048 signature-algo sha256 password
  0 ...`. The Catalyst 9800-CL deployment guide (cisco.com) says "In exec mode, issue the following command" and
  warns that without the certificate "APs will not be able to join". A day-0 file is parsed in configuration mode, so
  the line is rejected and AP1 cannot join. The Command Reference listed the command in global configuration mode,
  the capstone pasted it in configuration mode, and the failure table of the boot guide answered "WLC1 lost its
  management address after a wipe" with re-entering that line. `design/risks.md` R13 and the WLC1 inventory notes
  claimed the release-notes EEM applet was in the day-0 configuration, while D-145 and F60 say it was never
  configured.
- **Fix** (D-311, D-314): the line became a comment; boot-guide step 5.3 runs it in EXEC mode between two
  `show wireless management trustpoint`; the capstone README names the step; the Command Reference has mode `exec`
  and a verify row; G42/G52/G54 know the two commands; R13, F60, F92 and the inventory notes are corrected. The source
  conflict with the TAC recipe of D-144 is recorded in D-311. The CML files changed: inventory 1.0.0.

### QA-03 (minor, fixed): README node table

- **Evidence**: the last row said 8 nodes for Desktop 1, Server 1, WAN Emulator 1, Wireless Client 2, Unmanaged
  Switch 1 and External Connector 1, which is 7, so the table summed to 61; "IoT" stood in the Alpine row (IOT1 is the
  Server node) and "mail" in the Ubuntu row (MAIL1 is Alpine, spec §6).
- **Fix**: README rows corrected.

### QA-04 (minor, open): blueprint weak spots

- **Evidence**: no ticket for 3.2.c (host route) and 2.5.c (PortFast), although the lab has host routes (10.0.0.21/32,
  10.0.0.31/32 on EDGE2) and PortFast edge ports; M19 has no injected DNS record fault, so "diagnose" for 4.4 rests on
  T07, T20 and T40. Objectives 1.2, 1.5, 4.5, 5.1, 5.3 and 5.4 use the verb "describe" and have no ticket; their
  hands-on tasks are in the modules and exercises. The spec §9 minimums hold.
- **Recommendation**: after the first CML test add a host-route ticket, a PortFast ticket and a record fault in M19
  (README roadmap, D-316).

### QA-05 (minor, open): untested assumptions to watch in the first CML test

- T36 edits the numbered ACL 20 by sequence number (`no 10`, `10 permit ...`): this assumes the permit line is entry
  10 of `show access-lists 20` (the remark takes no sequence number). If the device numbers differently, adjust the
  inject.
- Only `line vty 0 4` carries `access-class 10`: if an image has more vty lines, those lines are not restricted.
- `crypto key generate rsa` in the day-0 files and `spanning-tree portfast [trunk]` on IOL-L2 are Expected (D-141).

### QA-06 (minor, open): no gate for device-mode errors

- **Evidence**: both major findings passed all 58 gates. The gates check consistency, not the CLI mode of a command
  or the order of operations on a live switch.
- **Recommendation**: keep the CML test as the real gate; when a fix loop finds a mode error, add the command to a
  list of EXEC-only commands that no configuration file may hold.

### QA-07 (minor, fixed): licence field of the Word renderer

- **Evidence**: `generator/word/package.json` and its lock file said `"license": "UNLICENSED"` (npm's word for "no
  permission to use"), while `LICENSE` puts the code under MIT.
- **Fix**: both files say MIT; the guide manifest records the new renderer hash, the guides themselves are byte for
  byte the same. If the owner changes the licence (D-307), change these two files too.

## 8. What changed in this package

Templates and generator: `generator/templates/ios/wlc.j2`, `generator/templates/docs/IMPORT-AND-BOOT.md.j2`,
`generator/templates/labs/LAB-STATES.md.j2`, `generator/templates/labs/modules/M22/*`,
`generator/templates/labs/modules/CAP/README.md.j2`, `generator/templates/guides/02-Command-Reference/domain-1.yml`,
`generator/validate.py` (two known commands), `generator/word/package.json` and `package-lock.json` (licence field).
Inventory: version 1.0.0, WLC1 notes, `replace_unsafe`. Hand-written: README, CHANGELOG `[1.0.0]`, DECISIONS D-311 to
D-316, `design/feature-support.md`, `design/risks.md`, `docs/ai-build-process.md`, HANDOFF. Regenerated:
configurations, both CML files, labs, docs sources, the five guides.

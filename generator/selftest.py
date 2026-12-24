#!/usr/bin/env python3
"""Self-test of the spec §9 gates: inject one known fault per case into a scratch
copy of the repository and confirm that the expected gate FAILs.

Usage: python generator/selftest.py [--only <case,case>] [--jobs <n>]
Exit code 1 if any injected fault is not caught. The repository itself is never changed.
"""
import argparse
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def node(d, name):
    return next(n for n in d["nodes"] if n["name"] == name)


def itf(n, slot):
    return next(i for i in n["interfaces"] if i["slot"] == slot)


def svi(n, vlan):
    return next(s for s in n["svis"] if s["vlan"] == vlan)


# A public address outside the plan and the documentation ranges, built at run time:
# G37 forbids such literals anywhere in the repository, and this test only needs it in a scratch copy.
OUTSIDE_PLAN = ".".join(("8", "8", "8", "1"))


# Each case: (name, mutation, gate that must FAIL)
def m_dup_ip(d): itf(node(d, "DNS2"), 0)["ipv4"] = "10.10.50.53/24"
def m_stp(d): node(d, "CORE1")["stp"]["priority"] = {"28672": [10, 30, 70, 99, 900, 998, 999], "24576": [20, 40, 60]}
def m_native(d): d["port_profiles"]["pp-downlink"]["native_vlan"] = 1
def m_ospf(d): itf(node(d, "EDGE1"), 2).pop("ospf")
def m_aclout(d): itf(node(d, "EDGE1"), 2)["acl_out"] = "GUEST-IN"
def m_dhcp(d): node(d, "EDGE1")["dhcp_server"]["pools"][2]["exclude"] = ["10.10.30.1-10.10.30.5"]
def m_dns(d): d["dns"]["internal"]["zones"][0]["records"][0]["a"] = "10.10.50.99"
def m_static(d): node(d, "EDGE1")["static_routes"][0]["next_hop"] = "198.51.100.9"
def m_trunk(d): itf(node(d, "CORE1"), 4)["allowed_vlans"] = [10, 20, 99, 999]
def m_gw(d): itf(node(d, "PRN1"), 0)["gw4"] = "10.10.30.254"
def m_link(d): d["links"][1]["b"] = ["CORE2", 0]
def m_secret(d): d["credentials"]["enable_secret"] = "cisco123"
def m_public(d): itf(node(d, "INET"), 1)["ipv4"] = OUTSIDE_PLAN + "/30"
def m_fhrp(d): svi(node(d, "CORE2"), 10)["fhrp"]["priority"] = 110
def m_lacp(d): node(d, "CORE1")["port_channels"][1]["lacp"] = "passive"
def m_vlanhost(d): itf(node(d, "ACC1"), 5)["profile"] = "pp-desktop"   # PRN1 static VLAN 30 address lands in VLAN 10
def m_floating(d): node(d, "BR1-R1")["static_routes"][0]["distance"] = 90
def m_relay(d): svi(node(d, "CORE1"), 10)["helper"] = ["10.10.50.67"]
def m_opt82(d): svi(node(d, "CORE2"), 30)["relay_trusted"] = False
def m_ramworst(d): d["platforms"]["ctr-dnsmasq"]["fallback_ram_mib"] = 6144   # two nodes: worst case 69248 -> 78464 MiB
def m_nodes(d): d["nodes"].pop(-1)
def m_licence(d): d["limits"]["counted_limit"] = 25   # 20 counted fit, the worst case of 29 does not
def m_schema(d): d["environment"]["topology_schema_version"] = "0.3.2"   # release-notes value, not the export
def m_nodedef(d): d["platforms"]["iol"]["node_definition"] = "iol"   # not a node definition in REF-EXPORT
def m_label(d): d["platforms"]["ubuntu"]["interface_label"]["pattern"] = "eth{n0}"   # export says ens2
def m_ext(d): d["platforms"]["iol-l2"]["interface_label"]["extension_sources"] = []   # slots 4-15 undocumented
def m_kali(d): node(d, "ROGUE1")["platform"] = "kali"   # platform missing from REF-EXPORT


# Lab-state registry faults (S3-0): a provider device in a start state, an unknown feature, a no-op strip.
def _mod(d, mid): return next(m for m in d["modules"] if m["id"] == mid)
def m_stprovider(d): _mod(d, "M14")["strip"]["ISP1"] = ["static_routes"]   # ISP1 cannot reach SFTP1
def m_stfeature(d): _mod(d, "M15")["strip"]["EDGE1"] = ["ospf", "eigrp"]
def m_stnoop(d): _mod(d, "M16")["strip"]["SOHO1"] = ["fhrp"]   # SOHO1 has no FHRP group: nothing to remove
def m_stset(d): _mod(d, "M03")["strip"]["BR2-R1"] = [{"feature": "ipv4_addresses", "set": {"Ethernet0/1": "192.0.2.10/29"}}]   # DHCP link
# Module faults (S3-1): a module check whose regex no longer matches its SAMPLE output.
def m_modcheck(d): _mod(d, "M03")["checks"]["BR2-R1"][0]["want"][0]["re"] = r"Internet address is 10\.22\.30\.1/25"
# Capstone faults (S3-6, G46): score points that no longer add up to 100, one check scored by two items, a given
# device dropped from the list (it still differs between base and golden).
def m_cappoints(d): _mod(d, "CAP")["capstone"]["score"][0]["points"] = 9
def m_capselect(d): _mod(d, "CAP")["capstone"]["score"][1]["select"].append(r"-trunk-\d+$")
def m_capgiven(d): _mod(d, "CAP")["capstone"]["given"].remove("WLC1")
# Ticket registry faults (S4-1, G47): a fix that leaves the wrong relay address, a check that also passes on the
# fault, an inject that changes nothing, a check command IOS does not have.
def _tk(d, tid): return next(t for t in d["tickets"] if t["id"] == tid)
def m_tkfix(d): _tk(d, "T09")["fix"]["CORE2"][1][0] = " ip helper-address 10.0.0.2"
def m_tkcheck(d): _tk(d, "T08")["checks"]["ACC3"][0]["want"][0]["re"] = r"(?m)^Et0/3\s+60,"
def m_tknoop(d): _tk(d, "T12")["inject"]["DCSW1"][0][0] = "lldp run"
def m_tkcmd(d): _tk(d, "T12")["checks"]["DCSW1"][0]["cmd"] = "show lldp neighbours"
# Ticket registry faults (S4-2, G47): an L3 ticket without its time box, an access-list fix typed without its
# sequence number (IOS appends it after the deny), a step before the fault that IOS does not have.
def m_tkbox(d): del _tk(d, "T35")["timebox"]
def m_tkseq(d): _tk(d, "T32")["fix"]["EDGE2"][4][0] = " permit 10.10.99.0 0.0.0.255"
def m_tkpre(d): _tk(d, "T27")["pre_triggers"]["ACC1"][1]["exec"] = "clear port-security sticky Ethernet1/1"
# Capture registry faults (S4-3, G48): a trunk filter on the UDP port that drops the 802.1Q-tagged hellos, a capture
# point on an interface that has no cable, a brief topic (STP BPDUs) left without an exercise.
def _cap(d, cid): return next(c for c in d["captures"] if c["id"] == cid)
def m_capbpf(d): _cap(d, "C04")["points"][0]["bpf"] = "udp port 1985"
def m_capif(d): _cap(d, "C02")["points"][0]["interface"] = "Ethernet9/0"
def m_captopic(d): d["captures"].remove(_cap(d, "C08"))
# Ansible exercise faults (S4-4, G49, G50): no exercise for the backup topic of the brief, an HSRP command sent to an
# access switch, a condition that golden never meets.
def _adhoc(d, hid): return next(h for h in d["automation"]["adhoc"] if h["id"] == hid)
def m_autotopic(d): d["automation"]["exercises"] = [x for x in d["automation"]["exercises"] if x["topic"] != "backup"]
def m_autotarget(d): _adhoc(d, "H16")["target"] = "CORE1,ACC1"
def m_autowait(d): _adhoc(d, "H14")["wait_for"] = "result[0] contains LOADING"
# AI-Ops faults (S4-5, G51): a drill count the drill file does not have, an exercise on a ticket that does not exist.
def m_aicount(d): d["aiops"]["prompts"] = 24
def m_aiticket(d): d["aiops"]["exercise"]["ticket"] = "T99"


# Generated-file faults (S2-1): fn(dst) edits a file in the scratch copy.
def f_leftover(dst): _edit(dst / "configs/golden/EDGE1.cfg", "hostname EDGE1", "hostname EDGE1\n{{ hostname }}")
def f_noend(dst): _edit(dst / "configs/golden/CORE1.cfg", "\nend\n", "\n")
def f_handedit(dst): _edit(dst / "configs/base/ACC1.cfg", "ip default-gateway 10.10.99.1", "ip default-gateway 10.10.99.2")
def f_cmllabel(dst): _edit(dst / "cml/ccna-v2-ent60-golden.yaml", "label: Ethernet0/1\n", "label: Ethernet0/9\n")
def f_cmllink(dst): _edit(dst / "cml/ccna-v2-ent60-base.yaml", "    i2: i1\n", "    i2: i99\n")


# Service-file faults (S2-2): the same edit in services/ and in both embedded copies, so only the
# semantic checks of G41 (keys, ranges, real-tool syntax) can catch them.
def _edit_svc(dst, svc_rel, node, fname, old, new):
    for rel in (svc_rel, f"configs/golden/{node}/{fname}", f"configs/base/{node}/{fname}"):
        _edit(dst / rel, old, new)
def f_tackey(dst): _edit_svc(dst, "services/tacacs/TACACS1/tac_plus.conf", "TACACS1", "tac_plus.conf",
                             "key = LabOnly-TacKey-2027", "key = LabOnly-WrongKey-2027")
def f_dhcprange(dst): _edit_svc(dst, "services/dnsmasq/DHCP-EXT1/dnsmasq.conf", "DHCP-EXT1", "dnsmasq.conf",
                                "10.10.70.100,10.10.70.200", "10.10.71.100,10.10.71.200")
def f_zone(dst): _edit_svc(dst, "services/bind/DNS1/db.corp.example", "DNS1", "user-data",
                          "mail IN A 10.10.50.25", "mail IN A 10.10.50")   # named rejects the address


# Verification and boot-guide faults (S2-3): a generator bug in the expectations (G43) or a wrong
# interface or unlabelled output in the boot guide (G42).
def f_ospfre(dst): _edit(dst / "generator/golden.py", 'state, label = r"FULL/\\s*-"', 'state, label = r"FULL/DR"')
def f_nocover(dst): _edit(dst / "generator/golden.py", "    add_nat(lab, book, ctx)\n", "    pass\n")
def f_docif(dst): _edit(dst / "docs/IMPORT-AND-BOOT.md", "CORE1# show ip ospf interface Vlan900", "CORE1# show ip ospf interface Vlan901")
# Lab-state file faults (S3-0): a paste file that no longer matches, a hand-edited replace-safe golden file.
def f_stpaste(dst): _edit(dst / "labs/M15-ospfv2-ospfv3/start-state/CORE1.paste.txt", "no router ospf 1\n", "")
def f_stgolden(dst): _edit(dst / "labs/golden/EDGE1.cfg", "hostname EDGE1", "hostname EDGE1\nip domain lookup")
def f_docsample(dst): _edit(dst / "docs/IMPORT-AND-BOOT.md", "\nSAMPLE:\n", "\nOutput:\n")
# Module-document faults (S3-1, G45): a solution that no longer restores golden, a command without its reason,
# an unlabelled output block, a command on an interface the device does not have, an address outside the plan.
def f_modsol(dst): _edit(dst / "labs/M03-ipv4-addressing/solution.md", "10.22.30.1 255.255.255.0", "10.22.30.1 255.255.255.128")
def f_modwhy(dst): _edit(dst / "labs/M04-ipv6-addressing/solution.md", " ! Take the planned role back after a reload\n", "")
def f_modsample(dst): _edit(dst / "labs/M01-interfaces-and-cables/verify.md", "SAMPLE (not captured from a device), golden emulator settings:",
                            "Golden emulator settings:")
def f_modif(dst): _edit(dst / "labs/M04-ipv6-addressing/verify.md", "CORE1# show ipv6 interface Vlan10", "CORE1# show ipv6 interface Vlan11")
def f_modaddr(dst): _edit(dst / "labs/M06-client-connectivity/solution.md", "10.10.40.200", "10.10.41.200")
# Domain 2 module faults (S3-2, G45): a solution that forgets one port-channel member, a show command that is not
# in the module command list, a drifted description left in the solution.
def f_modmember(dst): _edit(dst / "labs/M09-etherchannel-lacp/solution.md", " channel-group 10 mode active\n", "")
def f_modcmd(dst): _edit(dst / "labs/M11-cdp-lldp-documentation/verify.md", "DCSW1# show lldp neighbors\n", "DCSW1# show lldp entry DNS1\n")
def f_moddesc(dst): _edit(dst / "labs/M11-cdp-lldp-documentation/solution.md", " description Uplink to CORE1\n", " description Uplink to CORE2\n")
# Domain 3 module faults (S3-3, G45): a floating static typed without its AD, a wrong OSPF router ID, an HSRP
# priority that would hand the active role to the wrong core.
def f_modfloat(dst): _edit(dst / "labs/M14-routing-table-static-routes/solution.md", "ip route 0.0.0.0 0.0.0.0 10.255.1.1 250\n",
                           "ip route 0.0.0.0 0.0.0.0 10.255.1.1\n")
def f_modrid(dst): _edit(dst / "labs/M15-ospfv2-ospfv3/solution.md", " router-id 10.0.0.5\n", " router-id 10.0.0.15\n")
def f_modprio(dst): _edit(dst / "labs/M16-hsrp-vrrp/solution.md", " standby 10 priority 110\n", " standby 10 priority 100\n")
# Domain 4 module faults (S3-4, G45): AAA typed without `aaa new-model` (the lines keep `login local`), PAT without
# overload, a guest ACL whose wildcard lets 10.x through, an access switch whose uplink stays untrusted.
def f_modaaa(dst): _edit(dst / "labs/M17-aaa-scp-sftp/solution.md", "\naaa new-model\n", "\n")
def f_modnat(dst): _edit(dst / "labs/M18-nat-pat/solution.md", "ip nat inside source list NAT-INSIDE interface Ethernet0/0 overload\n",
                         "ip nat inside source list NAT-INSIDE interface Ethernet0/0\n")
def f_modacl(dst): _edit(dst / "labs/M21-ipv4-acls/solution.md", " deny ip any 10.0.0.0 0.255.255.255 log\n",
                         " deny ip any 10.0.0.0 0.0.255.255 log\n")
def f_modl2(dst): _edit(dst / "labs/M22-layer2-security/solution.md", " ip dhcp snooping trust\n", "")
# Domain 5 module faults (S3-5, G45): an SNMPv3 group at the wrong security level, syslog without its source
# interface, an ad-hoc command with an option the module does not have, a host pattern that is not in the inventory.
def f_modsnmp(dst): _edit(dst / "labs/M24-snmp-syslog/solution.md", "snmp-server group NETOPS v3 priv access 20\n",
                          "snmp-server group NETOPS v3 auth access 20\n")
def f_modsyslog(dst): _edit(dst / "labs/M24-snmp-syslog/solution.md", "logging source-interface Loopback0\n", "")
def f_modadhoc(dst): _edit(dst / "labs/M23-management-and-ansible/verify.md", "commands='show ip interface brief'",
                           "command='show ip interface brief'")
def f_modpattern(dst): _edit(dst / "labs/M23-management-and-ansible/verify.md", "ansible routers --list-hosts",
                             "ansible hq_routers --list-hosts")

# Capstone file faults (S3-6): a solution that forgets the root priority of CORE1 (G45 replays it from base), a given
# paste without its tunnel protection, a probe missing from verify.md, a lab_score that drops partial points (G46),
# a coverage row that no longer names the capstone (G31).
def f_capsol(dst): _edit(dst / "labs/capstone/solution.md", "\nspanning-tree vlan 10,30,70,99,900,998,999 priority 24576\n", "\n")
def f_capgfile(dst): _edit(dst / "labs/capstone/given/SOHO1.paste.txt", " tunnel protection ipsec profile IPSEC-PROF\n", "")
def f_capverify(dst): _edit(dst / "labs/capstone/verify.md", "- `DNS1-soa` (", "- DNS1-soa (")
def f_capscore(dst): _edit(dst / "ansible/playbooks/filter_plugins/labstate.py",
                           'pts = it["points"] * ok // counted if counted else 0', 'pts = it["points"] if ok == counted else 0')
def f_capwarn(dst): _edit(dst / "ansible/playbooks/filter_plugins/labstate.py",
                          'if res == "WARN" and str(r.get("detail", "")).startswith(NO_OUTPUT):', 'if False:')
def f_capmatrix(dst): _edit(dst / "design/coverage-matrix.csv", ",M11 CAP,", ",M11,")
# Ticket document faults (S4-1, G47): a ticket with two hints, a hint that gives the injected line away, a solution
# without its exam lesson, a solution fix that sets a timer instead of returning to the default, a coverage row that
# no longer names its ticket's task.
def f_tkhint(dst): _edit(dst / "tickets/T08-guest-ssid-trunk/ticket.md", "<details><summary>Hint 3 (almost the answer)</summary>",
                         "<details><summary>Last hint (almost the answer)</summary>")
def f_tkspoil(dst): _edit(dst / "tickets/T12-dcsw1-lldp-off/ticket.md", "it can also be switched off globally.",
                          "it can also be switched off globally (no lldp run).")
def f_tklesson(dst): _edit(dst / "tickets/solutions/T12.md", "## Exam lesson", "## Lesson")
def f_tksol(dst): _edit(dst / "tickets/solutions/T18.md", " no ip ospf hello-interval\n", " ip ospf hello-interval 10\n")
def f_tkmatrix(dst): _edit(dst / "design/coverage-matrix.csv", "; tickets (S4-1): T19 restore HSRP preemption after a core reload", "")
# Ticket document faults (S4-2, G47): an L3 ticket that no longer states its time box, a solution that types the
# DNS reply entry without its number (it lands after the deny of ACL 120).
def f_tkboxdoc(dst): _edit(dst / "tickets/T35-core2-backup-and-copy/ticket.md", "Time box: 30 minutes", "Time limit: 30 minutes")
def f_tkacldoc(dst): _edit(dst / "tickets/solutions/T40.md", "\n 20 permit udp any eq domain any\n", "\n permit udp any eq domain any\n")
# Capture document faults (S4-3, G48): a SAMPLE row that tshark does not print (TTL 63 instead of 62), a tshark field
# name that does not exist, a Restore that forgets the `no shutdown` of the LACP member, a coverage row that no longer
# names its capture exercise.
def f_capsample(dst): _edit(dst / "labs/captures/C02-arp-gateway/answers.md", "\t10.10.10.100\t62\t0\n", "\t10.10.10.100\t63\t0\n")
def f_capfield(dst): _edit(dst / "labs/captures/C01-dhcp-dora-relay/answers.md", " -e dhcp.hops", " -e dhcp.hop_count")
def f_caprestore(dst): _edit(dst / "labs/captures/C07-lacp/README.md", "! back into the bundle (golden state)\n no shutdown\n", "")
def f_capcover(dst): _edit(dst / "design/coverage-matrix.csv",
                           "; captures (S4-3): C06 decode TACACS+ authentication, authorization and accounting with the lab key", "")


# Ansible exercise faults (S4-4). G49: an evidence set with a command IOS does not know, a playbook option that does not
# exist, an interface that stays shut, a coverage row that no longer names its exercise. G50: a SAMPLE the playbook does
# not print, a report that calls a failed device PASS, a rollback that is never run.
def f_autovars(dst): _edit(dst / "ansible/playbooks/vars/netops.yml", "- show standby brief", "- show standby breif")
def f_autoopt(dst): _edit(dst / "labs/ansible/A03-evidence-before-after/answers.md", "-e collect_label=before", "-e collect_lable=before")
def f_autoshut(dst): _edit(dst / "labs/ansible/A03-evidence-before-after/answers.md", "lines='no shutdown'", "lines='description WAN'")
def f_autocover(dst): _edit(dst / "design/coverage-matrix.csv", "A05 find a port that lost port security by comparing two backups", "")
def f_autosample(dst): _edit(dst / "labs/ansible/A02-read-failed-runs/answers.md", "FAIL   CORE1    1/2", "FAIL   CORE1    2/2")
def f_autoverdict(dst): _edit(dst / "ansible/playbooks/filter_plugins/netops.py", "\"WARN\" if host in (best_effort or []) else \"FAIL\"",
                              "\"WARN\"")
def f_autorollback(dst): _edit(dst / "labs/ansible/A05-drift-and-rollback/answers.md", "ACC1# configure replace unix:rollback.cfg force\n", "")


# AI-Ops faults (S4-5). G51: sanitize.py misses a key, takes the public documentation ranges for private or replaces private
# addresses; a best prompt that sends a community, a proof that is not in the evidence, a repair that is not golden, a
# placeholder GitHub does not show, a statement without a verdict, a coverage row. G50: the right route without removing the wrong one.
TOOL, AI_TPL = "ai-ops/sanitize.py", "generator/templates/ai-ops"
def f_aikey(dst): _edit(dst / TOOL, r'("SECRET", _rx(r"\bpre-share\s+key\s+TYPE(?P<v>\S+)")),', "")
def f_aipublic(dst): _edit(dst / TOOL, '"224.0.0.0/4", ', '"224.0.0.0/4", "203.0.113.0/24", ')
def f_aiprivate(dst): _edit(dst / TOOL, '"0.0.0.0/8", "10.0.0.0/8", ', '"0.0.0.0/8", ')
def f_aibest(dst): _edit(dst / AI_TPL / "prompt-drills.yml", "  answer: C\n  why:\n    A: The sentence is a wish.",
                         "  answer: A\n  why:\n    A: The sentence is a wish.")
def f_aiproof(dst): _edit(dst / AI_TPL / "output-reviews.yml", 'proof: "Standby 10.10.10.3"', 'proof: "Standby 10.10.10.4"')
def f_aifix(dst): _edit(dst / AI_TPL / "output-reviews.yml", "vlan 60,70,99,999\"\n    check", "vlan 60,70,999\"\n    check")
def f_aihtml(dst): _edit(dst / "ai-ops/assisted-troubleshooting.md", "`<PUBLIC-IPV4-3>`", "<PUBLIC-IPV4-3>")
def f_aijudge(dst): _edit(dst / "ai-ops/assisted-troubleshooting-answers.md", "| 4 the address 10.255.5.0 is not valid | **contradicted**",
                          "| the address 10.255.5.0 is not valid | **contradicted**")
def f_aicover(dst): _edit(dst / "design/coverage-matrix.csv", "X01 check the statements of an AI answer with show commands and a ping", "")
def f_airoute(dst): _edit(dst / "ai-ops/assisted-troubleshooting-answers.md",
                          "10.255.90.1,ip route 10.22.0.0 255.255.0.0 10.255.5.1'\"\n```", "10.255.90.2,ip route 10.22.0.0 255.255.0.0 10.255.5.1'\"\n```")


def _edit(path, old, new):
    text = path.read_text(encoding="utf-8")
    if old not in text:
        raise SystemExit(f"selftest: {old!r} not found in {path}")
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


# Guide faults (S5-1): a command that does not exist, an unexplained command, a wrong walkthrough, a lost section, a missing
# leaf, a leftover file reference; a source newer than the Word file, a Word file edited by hand, a wrong page number.
GUIDE = "docs/src/01-Lab-Guide"


def f_guidecmd(r): _edit(r / GUIDE / "06-M01-interfaces-and-cables.md", "`ACC1# show interfaces status` separates", "`ACC1# show interface-states` separates")
def f_guidewhy(r): _edit(r / GUIDE / "09-M22-layer2-security.md", "| `ip arp inspection trust` |", "| `ip arp inspection trusted` |")
def f_guidesol(r): _edit(r / GUIDE / "08-M16-hsrp-vrrp.md", "\n standby 10 priority 110\n", "\n standby 10 priority 100\n")
def f_guidesec(r): _edit(r / GUIDE / "10-M24-snmp-syslog.md", "### Common mistakes", "### Mistakes")
def f_guideleaf(r): _edit(r / GUIDE / "12-blueprint-coverage.md", "| 3.2.c | ", "| 3.2.x | ")
def f_guideref(r): _edit(r / GUIDE / "08-M14-routing-table-static-routes.md", "See Verification, 2 to 5.", "See `solution.md`.")
def f_wordstale(r): _edit(r / GUIDE / "01-about.md", "a running company network", "a finished company network")
def f_wordpage(r): _manifest(r, lambda e: e["toc"].update({k: v + 1 for k, v in e["toc"].items() if k.startswith("m24-")}))


def _manifest(r, fn):
    path = r / "docs" / "dist" / "manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    fn(data["01-Lab-Guide"])
    path.write_text(json.dumps(data), encoding="utf-8")


def f_wordedit(r):
    """Someone corrects a word in Word, saves, and even updates the hash in the manifest."""
    path = r / "docs" / "dist" / "01-Lab-Guide.docx"
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    parts["word/document.xml"] = parts["word/document.xml"].replace(b"Common mistakes", b"Frequent mistakes", 1)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in parts.items():
            z.writestr(n, data)
    _manifest(r, lambda e: e.update(docx=hashlib.sha256(path.read_bytes()).hexdigest()))


# Command Reference faults (S5-2): a command without a syntax row, a command in the wrong mode, an example no device has, a wrong
# number of devices, a block line without the command that enters its mode, a leaf without its entry, a symptom table lost,
# a link to the wrong section, an unexplained index row, a command nobody added to the registry (a new line in a configuration).
CMDREF = "docs/src/02-Command-Reference"


def _row(r, name, start, base=CMDREF):
    """Delete the table row that starts with this text."""
    path = r / base / name
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    keep = [x for x in lines if not x.startswith(start)]
    if len(keep) != len(lines) - 1:
        raise SystemExit(f"selftest: {len(lines) - len(keep)} rows start with {start!r} in {path}")
    path.write_text("".join(keep), encoding="utf-8")


def f_refrow(r): _row(r, "1-7.md", "| `ip helper-address <ip>` |")
def f_refmode(r): _edit(r / CMDREF / "2-1.md", "| `switchport mode trunk` | interface |", "| `switchport mode trunk` | global |")
def f_refexample(r): _edit(r / CMDREF / "3-4.md", "`standby 10 priority 110`: ", "`standby 10 priority 120`: ")
def f_refcount(r): _edit(r / CMDREF / "6-1.md", "| WLC1 |", "| WLC1; 2 devices in all |")
def f_refblock(r): _edit(r / CMDREF / "3-3.md", "router ospf 1\n router-id 10.0.0.3\n", " router-id 10.0.0.3\n")
def f_refleaf(r): _edit(r / CMDREF / "4-7.md", "**Blueprint leaf 4.7.d.**", "**Outside the blueprint leaves.**")
def f_refsymptom(r): _edit(r / CMDREF / "5-4.md", "#### Troubleshoot", "#### Notes")
def f_reflink(r): _edit(r / CMDREF / "00-about.md", "[2.5.5](#", "[2.5.4](#")
def f_refindex(r): _row(r, "7-index.md", "| `ntp master <number>` |")
def f_refnew(r): _edit(r / "configs/golden/CORE1.cfg", "\nip routing\n", "\nip routing\nip multicast-routing\n")


# Troubleshooting Workbook faults (S5-3): the line of a fault on a ticket page, a sentence of a solution, a hint lost, a symptom
# reworded, a command on another device, a wrong section of the Lab Guide, a link to the wrong section, a log row lost, a
# logging level that changed in the golden configuration, a cable that does not exist, a message name IOS does not have.
WBOOK = "docs/src/03-Troubleshooting-Workbook"


def f_wbspoil(r): _edit(r / WBOOK / "04-T01.md", "When the problem is gone, run", "When `ip mtu 1400` is gone, run")
def f_wbsol(r): _edit(r / WBOOK / "02-method.md", "## Habits that save time\n",
                       "## Habits that save time\n\nThe allowed VLAN list of the ACC3 trunk to AP2 (Ethernet0/3) was retyped without VLAN 70: that was T08.\n")
def f_wbhint(r): _edit(r / WBOOK / "07-hints.md", "| [T27](#t27", "| [T72](#t27")
def f_wbword(r): _edit(r / WBOOK / "04-T10.md", "Since about 09:00", "Since about 10:00")
def f_wbcmd(r): _edit(r / WBOOK / "04-T10.md", "ISP2# show ip dhcp binding", "ISP1# show ip dhcp binding")
def f_wbsec(r): _edit(r / WBOOK / "04-T03.md", "| 6.3 (M03)", "| 6.4 (M03)")
def f_wblink(r): _edit(r / WBOOK / "04-T03.md", "[1.3](#", "[1.4](#")
def f_wblog(r): _edit(r / WBOOK / "08-progress.md", " | L2 | 25 |  |  |  |  |  |\n| [T22](", " | L1 | 25 |  |  |  |  |  |\n| [T22](")
def f_wbtrap(r): _edit(r / "configs/golden/CORE2.cfg", "\nlogging trap informational\n", "\nlogging trap errors\n")
def f_wbpath(r): _edit(r / WBOOK / "02-method.md", "| ACC1 | Et0/2 | Et0/0 |", "| ACC1 | Et0/2 | Et0/1 |")
def f_wbmsg(r): _edit(r / WBOOK / "03-syslog.md", "`%OSPF-4-DUP_RTRID1`", "`%OSPF-4-DUP_RID`")


# Troubleshooting Solutions faults (S5-4): a cause on the wrong device, a mark on the wrong output line, a proof that says the
# opposite, a sentence that differs from the solution, a golden value that is not the one of the configuration, an evidence command
# without an answer, a line to see that is not in the SAMPLE of the check, a fault line in the chapters without spoilers, a cause
# lost in the table of all answers, a wrong count, a wrong section of the Lab Guide, a value of the twin table that is not golden.
SBOOK = "docs/src/04-Troubleshooting-Solutions"


def f_solcause(r): _edit(r / SBOOK / "04-T08.md", "| 1 | **ACC3** Ethernet0/3", "| 1 | **ACC2** Ethernet0/3")
def f_solmark(r): _edit(r / SBOOK / "04-T18.md", "<!-- mark 3 -->", "<!-- mark 2 -->")
def f_solgone(r): _edit(r / SBOOK / "05-T21.md", "<br>The port is in no channel group |", "<br>The port is in channel group 2 |")
def f_solword(r): _edit(r / SBOOK / "05-T21.md", "Two changes on CORE2 stop the bundle.", "Two changes on DCSW1 stop the bundle.")
def f_soldiff(r): _edit(r / SBOOK / "05-T24.md", "| `switchport trunk allowed vlan 50,999` |", "| `switchport trunk allowed vlan 40,999` |")
def f_soltold(r): _row(r, "04-T08.md", "| `ACC3# show vlan brief` |", SBOOK)
def f_solline(r): _edit(r / SBOOK / "05-T24.md", "| `10 Po10(SU) LACP Et1/0(P) Et1/1(P)` |", "| `10 Po10(SU) LACP Et1/0(P) Et1/1(D)` |")
def f_solfront(r): _edit(r / SBOOK / "02-judge.md", "## What counts as proof\n",
                         "## What counts as proof\n\nOne port had `switchport trunk allowed vlan 60,99,999`, so the guests had no network.\n")
def f_solall(r): _row(r, "07-all-answers.md", "| [T10](", SBOOK)
def f_solkind(r): _edit(r / SBOOK / "08-patterns.md", "| `show running-config \\| include <text>` | 4 |", "| `show running-config \\| include <text>` | 3 |")
def f_solsec(r): _edit(r / SBOOK / "04-T08.md", "Lab Guide 7.3 (M10)", "Lab Guide 7.4 (M10)")
def f_solends(r): _edit(r / SBOOK / "03-proof.md", "| active | passive |", "| passive | passive |")


# Exam Map and Study Plan faults (S5-5). G57: an exercise lost in the map, a wrong section, a wrong weight, a leaf without a checklist
# row, a proof that uses up a ticket, a wrong EIRP, a radio and a tunnel address that are not those of the lab, a command that does not
# exist, a drill with another text, a wrong answer letter, an answer before chapter 9, a link to the wrong section. G58: a ticket before
# its module, wrong minutes, a lost step, a wrong pace, wrong hours on the title page, a date that the book does not have, a calendar
# with a wrong weekday.
PBOOK = "docs/src/05-Exam-Map-and-Study-Plan"
PLAN = "generator/templates/guides/05-Exam-Map-and-Study-Plan/plan.yml"


def _date(r, day):
    path = r / PLAN
    text = re.sub(r"(?m)^exam_date:.*$", f"exam_date: {day}", path.read_text(encoding="utf-8"))
    path.write_text(re.sub(r"(?m)^edition: \S+", "edition: 2026-12-23", text), encoding="utf-8")      # so the days below stay the same


def f_exmap(r): _edit(r / PBOOK / "02-exam-map.md", "| 3.3.5 | T31, C03, CAP |", "| 3.3.5 | C03, CAP |")
def f_exsec(r): _edit(r / PBOOK / "02-exam-map.md", "| 6.1 (M01) | 1.1.1 |", "| 6.1 (M01) | 1.2.1 |")
def f_exweight(r): _edit(r / PBOOK / "02-exam-map.md", "| 3. IP Routing | 20 % |", "| 3. IP Routing | 25 % |")
def f_exready(r): _row(r, "04-readiness.md", "| 3.3.c |", PBOOK)
def f_exproof(r): _edit(r / PBOOK / "04-readiness.md", "Predict the roles in VLAN 900, then", "Solve T31, then")
def f_excalc(r): _edit(r / PBOOK / "06-wireless.md", "17 dBm - 1 dB + 4 dBi = 20 dBm", "17 dBm - 1 dB + 4 dBi = 22 dBm")
def f_exwlan(r): _edit(r / PBOOK / "06-wireless.md", "| AP2 | 5 GHz, channel 36 |", "| AP2 | 5 GHz, channel 40 |")
def f_extunnel(r): _edit(r / PBOOK / "07-ipsec.md", "| `10.255.6.2/30` |", "| `10.255.6.1/30` |")
def f_excmd(r): _edit(r / PBOOK / "07-ipsec.md", "`show ip route static` on the other router", "`show ip static-routes` on the other router")
def f_exdrill(r): _edit(r / PBOOK / "08-ai-ops.md", "| A | TACACS+ logins fail on a Cisco router.", "| A | RADIUS logins fail on a Cisco router.")
def f_exletter(r): _edit(r / PBOOK / "09-answers.md", "### Answer P05: D", "### Answer P05: A")
def f_exleak(r): _edit(r / PBOOK / "08-ai-ops.md", "## Prompt drills\n",
                       "## Prompt drills\n\n400 lines of log are Internal data (names, users, addresses). They may not go to a public tool, and the question needs one line.\n")
def f_exlink(r): _edit(r / PBOOK / "04-readiness.md", "[6.5](#", "[6.4](#")


def f_plorder(r):
    path = r / PBOOK / "03-study-plan.md"
    text = path.read_text(encoding="utf-8").replace("Ticket T02:", "Ticket @:").replace("Ticket T15:", "Ticket T02:").replace("Ticket @:", "Ticket T15:")
    path.write_text(text, encoding="utf-8")


def f_plminutes(r): _edit(r / PBOOK / "03-study-plan.md", "(Lab Guide 7.2) | 2.1.c | 90 |", "(Lab Guide 7.2) | 2.1.c | 80 |")
def f_plstep(r): _edit(r / PBOOK / "03-study-plan.md", "Capture C04 HSRP and VRRP on the wire", "Read about HSRP and VRRP on the wire")
def f_plpace(r): _edit(r / PBOOK / "03-study-plan.md", "| 16 | 120 minutes |", "| 16 | 90 minutes |")
def f_plhours(r): _edit(r / PBOOK / "guide.yml", "steps, about ", "steps, about 1")
def f_pldate(r): _date(r, "2027-05-05")            # the book was built before the date came


def f_plday(r):
    _date(r, "2027-03-15")
    subprocess.run([sys.executable, str(r / "generator" / "build.py"), "all"], check=True, capture_output=True)
    _edit(r / PBOOK / "03-study-plan.md", "| Thu 31 Dec |", "| Thu 30 Dec |")
def f_tkevid(r): _row(r, "T08.md", "| `ACC3# show vlan brief` |", "tickets/solutions")


# Real Internet access (G59): transit links missing in the edge PAT ACL, the DMZ or the guests without a permit, private
# addresses that follow the default route, provider space missing in the PAT ACL of INET, the uplink not on the OOB segment,
# INET without its DNS forwarder, PUB-DNS without its upstream.
def _acl_drop(d, key, entry): d["acls"][key]["entries"].remove(entry)
def m_inetpat(d): _acl_drop(d, "NAT-INSIDE-EDGE", "permit 10.255.0.0 0.0.255.255")
def m_inetdmz(d): _acl_drop(d, "DMZ-IN", "permit udp host 10.10.100.80 any eq domain")
def m_inetguest(d): _acl_drop(d, "GUEST-IN", "permit ip any any")
def m_inetnull(d): node(d, "INET")["static_routes"] = [r for r in node(d, "INET")["static_routes"] if r["prefix"] != "10.0.0.0/8"]
def m_inetsrc(d): _acl_drop(d, "NAT-INSIDE-INET", "permit 192.0.2.0 0.0.0.255")
def m_inetoob(d): itf(node(d, "INET"), 5).pop("oob")
def f_inetdns(dst): _edit(dst / "configs/golden/INET.cfg", "ip dns server\n", "no ip domain lookup\n")
def f_inetup(dst): _edit(dst / "services/dnsmasq/PUB-DNS/dnsmasq.conf", "server=203.0.113.33\n", "")


FILE_CASES = [
    ("leftover", f_leftover, "G29"), ("noend", f_noend, "G29"), ("handedit", f_handedit, "G35"),
    ("cmllabel", f_cmllabel, "G40"), ("cmllink", f_cmllink, "G40"),
    ("tackey", f_tackey, "G41"), ("dhcprange", f_dhcprange, "G41"), ("zone", f_zone, "G41"),
    ("stpaste", f_stpaste, "G44"), ("stgolden", f_stgolden, "G44"),
    ("ospfre", f_ospfre, "G43"), ("nocover", f_nocover, "G43"), ("docif", f_docif, "G42"), ("docsample", f_docsample, "G42"),
    ("modsol", f_modsol, "G45"), ("modwhy", f_modwhy, "G45"), ("modsample", f_modsample, "G45"), ("modif", f_modif, "G45"),
    ("modaddr", f_modaddr, "G45"), ("modmember", f_modmember, "G45"), ("modcmd", f_modcmd, "G45"), ("moddesc", f_moddesc, "G45"),
    ("modfloat", f_modfloat, "G45"), ("modrid", f_modrid, "G45"), ("modprio", f_modprio, "G45"),
    ("modaaa", f_modaaa, "G45"), ("modnat", f_modnat, "G45"), ("modacl", f_modacl, "G45"), ("modl2", f_modl2, "G45"),
    ("modsnmp", f_modsnmp, "G45"), ("modsyslog", f_modsyslog, "G45"), ("modadhoc", f_modadhoc, "G45"),
    ("modpattern", f_modpattern, "G45"),
    ("capsol", f_capsol, "G45"), ("capgfile", f_capgfile, "G46"), ("capverify", f_capverify, "G46"),
    ("capscore", f_capscore, "G46"), ("capwarn", f_capwarn, "G46"), ("capmatrix", f_capmatrix, "G31"),
    ("tkhint", f_tkhint, "G47"), ("tkspoil", f_tkspoil, "G47"), ("tklesson", f_tklesson, "G47"), ("tksol", f_tksol, "G47"),
    ("tkmatrix", f_tkmatrix, "G47"), ("tkboxdoc", f_tkboxdoc, "G47"), ("tkacldoc", f_tkacldoc, "G47"),
    ("capsample", f_capsample, "G48"), ("capfield", f_capfield, "G48"), ("caprestore", f_caprestore, "G48"),
    ("capcover", f_capcover, "G48"),
    ("autovars", f_autovars, "G49"), ("autoopt", f_autoopt, "G49"), ("autoshut", f_autoshut, "G49"),
    ("autocover", f_autocover, "G49"), ("autosample", f_autosample, "G50:A02"), ("autoverdict", f_autoverdict, "G50:faults"),
    ("autorollback", f_autorollback, "G50:A05"),
    ("aikey", f_aikey, "G51"), ("aipublic", f_aipublic, "G51"), ("aiprivate", f_aiprivate, "G51"), ("aibest", f_aibest, "G51"),
    ("aiproof", f_aiproof, "G51"), ("aifix", f_aifix, "G51"), ("aihtml", f_aihtml, "G51"), ("aijudge", f_aijudge, "G51"),
    ("aicover", f_aicover, "G51"), ("airoute", f_airoute, "G50:X01"),
    ("guidecmd", f_guidecmd, "G52"), ("guidewhy", f_guidewhy, "G52"), ("guidesol", f_guidesol, "G52"), ("guidesec", f_guidesec, "G52"),
    ("guideleaf", f_guideleaf, "G52"), ("guideref", f_guideref, "G52"),
    ("refrow", f_refrow, "G54"), ("refmode", f_refmode, "G54"), ("refexample", f_refexample, "G54"), ("refcount", f_refcount, "G54"),
    ("refblock", f_refblock, "G54"), ("refleaf", f_refleaf, "G54"), ("refsymptom", f_refsymptom, "G54"), ("reflink", f_reflink, "G54"),
    ("refindex", f_refindex, "G54"), ("refnew", f_refnew, "G54"),
    ("wbspoil", f_wbspoil, "G55"), ("wbsol", f_wbsol, "G55"), ("wbhint", f_wbhint, "G55"), ("wbword", f_wbword, "G55"),
    ("wbcmd", f_wbcmd, "G55"), ("wbsec", f_wbsec, "G55"), ("wblink", f_wblink, "G55"), ("wblog", f_wblog, "G55"),
    ("wbtrap", f_wbtrap, "G55"), ("wbpath", f_wbpath, "G55"), ("wbmsg", f_wbmsg, "G55"),
    ("tkevid", f_tkevid, "G47"),
    ("solcause", f_solcause, "G56"), ("solmark", f_solmark, "G56"), ("solgone", f_solgone, "G56"), ("solword", f_solword, "G56"),
    ("soldiff", f_soldiff, "G56"), ("soltold", f_soltold, "G56"), ("solline", f_solline, "G56"), ("solfront", f_solfront, "G56"),
    ("solall", f_solall, "G56"), ("solkind", f_solkind, "G56"), ("solsec", f_solsec, "G56"), ("solends", f_solends, "G56"),
    ("exmap", f_exmap, "G57"), ("exsec", f_exsec, "G57"), ("exweight", f_exweight, "G57"), ("exready", f_exready, "G57"), ("exproof", f_exproof, "G57"),
    ("excalc", f_excalc, "G57"), ("exwlan", f_exwlan, "G57"), ("extunnel", f_extunnel, "G57"), ("excmd", f_excmd, "G57"), ("exdrill", f_exdrill, "G57"),
    ("exletter", f_exletter, "G57"), ("exleak", f_exleak, "G57"), ("exlink", f_exlink, "G57"),
    ("plorder", f_plorder, "G58"), ("plminutes", f_plminutes, "G58"), ("plstep", f_plstep, "G58"), ("plpace", f_plpace, "G58"),
    ("plhours", f_plhours, "G58"), ("pldate", f_pldate, "G58"), ("plday", f_plday, "G58"),
    ("inetdns", f_inetdns, "G59"), ("inetup", f_inetup, "G59"),
    ("wordstale", f_wordstale, "G53"), ("wordpage", f_wordpage, "G53"), ("wordedit", f_wordedit, "G53"),
]

CASES = [
    ("dup_ip", m_dup_ip, "G14"), ("stp", m_stp, "G21"), ("native", m_native, "G20"), ("ospf", m_ospf, "G22"),
    ("aclout", m_aclout, "G27"), ("dhcp", m_dhcp, "G16"), ("dns", m_dns, "G17"), ("static", m_static, "G23"),
    ("trunk", m_trunk, "G19"), ("gw", m_gw, "G15"), ("link", m_link, "G08"), ("secret", m_secret, "G36"),
    ("public", m_public, "G18"), ("fhrp", m_fhrp, "G15"), ("lacp", m_lacp, "G28"), ("vlanhost", m_vlanhost, "G19"),
    ("floating", m_floating, "G23"), ("relay", m_relay, "G16"), ("opt82", m_opt82, "G16"),
    ("ramworst", m_ramworst, "G10"), ("nodes", m_nodes, "G04"), ("licence", m_licence, "G05"),
    ("schema", m_schema, "G01"), ("nodedef", m_nodedef, "G02"), ("label", m_label, "G09"),
    ("ext", m_ext, "G09"), ("kali", m_kali, "G02"),
    ("stprov", m_stprovider, "G44"), ("stfeat", m_stfeature, "G44"), ("stnoop", m_stnoop, "G44"),
    ("stset", m_stset, "G44"), ("modcheck", m_modcheck, "G45"),
    ("cappoints", m_cappoints, "G46"), ("capselect", m_capselect, "G46"), ("capgiven", m_capgiven, "G46"),
    ("tkfix", m_tkfix, "G47"), ("tkcheck", m_tkcheck, "G47"), ("tknoop", m_tknoop, "G47"), ("tkcmd", m_tkcmd, "G47"),
    ("tkbox", m_tkbox, "G47"), ("tkseq", m_tkseq, "G47"), ("tkpre", m_tkpre, "G47"),
    ("capbpf", m_capbpf, "G48"), ("capif", m_capif, "G48"), ("captopic", m_captopic, "G48"),
    ("autotopic", m_autotopic, "G49"), ("autotarget", m_autotarget, "G49"), ("autowait", m_autowait, "G50:cookbook 2"),
    ("aicount", m_aicount, "G51"), ("aiticket", m_aiticket, "G51"),
    ("inetpat", m_inetpat, "G59"), ("inetdmz", m_inetdmz, "G59"), ("inetguest", m_inetguest, "G59"), ("inetnull", m_inetnull, "G59"),
    ("inetsrc", m_inetsrc, "G59"), ("inetoob", m_inetoob, "G59"),
]


def check(name, fn, target, base, scratch):
    """Inject one fault into its own scratch copy: (caught, first problem line of the gate)."""
    gid, _, runs = target.partition(":")        # "G50:A02" runs only that part of G50
    dst = scratch / name
    shutil.copytree(ROOT, dst, ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", "node_modules"))
    if gid == "G53":        # the Word renderer needs its packages; every other case saves the copy
        (dst / "generator" / "word" / "node_modules").symlink_to(ROOT / "generator" / "word" / "node_modules")
    if (name, fn, target) in FILE_CASES:
        fn(dst)
    else:
        d = copy.deepcopy(base)
        fn(d)
        (dst / "inventory" / "lab.yml").write_text(yaml.safe_dump(d, sort_keys=False), encoding="utf-8")
    env = {**os.environ, "AUTOMATION_RUNS": runs} if runs else None
    out = subprocess.run([sys.executable, str(dst / "generator" / "validate.py"), "--only", gid],
                         capture_output=True, text=True, check=False, env=env).stdout
    shutil.rmtree(dst, ignore_errors=True)
    line = next((x for x in out.splitlines() if x.startswith(gid)), "")
    first = next((x.strip() for x in out.splitlines() if x.strip().startswith("- ")), "")
    return " FAIL " in f" {line} ", first


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only", help="comma-separated case names")
    ap.add_argument("--jobs", type=int, default=min(os.cpu_count() or 1, 4), help="cases that run at the same time")
    args = ap.parse_args()
    base = yaml.safe_load((ROOT / "inventory" / "lab.yml").read_text(encoding="utf-8"))
    cases = [c for c in CASES + FILE_CASES if not args.only or c[0] in args.only.split(",")]
    caught = 0
    with tempfile.TemporaryDirectory(prefix="selftest-") as tmp, ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for (name, _, target), (ok, first) in zip(cases, pool.map(lambda c: check(*c, base, Path(tmp)), cases)):
            caught += ok
            print(f"{'CAUGHT' if ok else 'MISSED'} {name:12} {target}: {first[:110]}", flush=True)
    print(f"{caught}/{len(cases)} injected faults caught")
    return 0 if caught == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())

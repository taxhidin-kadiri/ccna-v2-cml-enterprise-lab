# S1-1 design review summary (one page)

For the owner's review before Stage 2. Details: [design/HLD.md](../design/HLD.md), [design/LLD.md](../design/LLD.md), [design/topology.svg](../design/topology.svg), [DECISIONS.md](../DECISIONS.md) D-101 to D-135, gate results in [validation-stage1.md](validation-stage1.md). Updated 2026-12-14 for the owner's licence report (60 counted nodes, D-129) and for REF-EXPORT.yaml (environment lock, D-130 to D-135).

## Totals

| Item | Design | Limit |
| --- | --- | --- |
| Nodes | 60 = 20 counted + 40 auxiliary (spec §6 mix, unchanged) | exactly 60 |
| Counted devices | 20: 9 IOL, 8 IOL-L2, 1 Catalyst 9800-CL, 2 Wireless AP; 29 in the worst case where all 9 containers also count | COUNTED_LIMIT 60 (owner's licence) |
| RAM | 59264 MiB (57.9 GiB); 69248 MiB if all 9 containers fall back to Ubuntu (spec §5) | 76800 MiB (75 GiB), strict 75000 MiB |
| vCPU | 61, booted in 6 waves of at most 20 (CML node priority + node staging, D-133) | host 32 |
| Links | 72 | one per interface |
| Coverage | 52 of 52 leaves: 44 CML hands-on, 6 CML + SAMPLE output, 2 concept; 24 modules + AI-Ops + capstone; 40 tickets (20 one-fault, 14 two-fault, 6 three-plus) | every leaf, at least 2 tickets per spec §9 objective |
| Environment lock | REF-EXPORT.yaml: schema 0.3.1 (release notes say 0.3.2, D-130); 17 of 18 platforms present; Kali missing, so ROGUE1 runs on Alpine (D-131); all interface labels match the export (D-132) | 0 values pending |
| Gates | 38 PASS, 0 FAIL, 0 PENDING, 1 N/A (G29: no configs before Stage 2); self-test 27 of 27 injected faults caught | 0 FAIL |

## The 10 decisions to check

1. **D-108 Reserved slot = SOHO1** (IOL teleworker router: PAT, DHCP, IPsec static VTI to EDGE2) with REMOTE1 behind it; covers 4.5 with a real tunnel, fallback concept + SAMPLE.
2. **D-109 IP-plan additions**: VLAN 900 transit 10.255.90.0/29, DMZ 10.10.100.0/24 (routed, no VLAN), SOHO 10.23.0.0/16, HQ public block 198.51.100.64/27.
3. **D-129 COUNTED_LIMIT 60** from your licence report; the node mix stays 20 counted + 40 auxiliary because spec §6 fixes the totals, so the extra licences are headroom, not more Cisco nodes.
4. **D-104 Containers stay** (Tacacs+, FreeRADIUS, Syslog NG, Nginx, Dnsmasq, Net-Tools); the licence test is no longer needed; Ubuntu at 1536 MiB only replaces a missing or unstable container image.
5. **D-102 RAM budget** "75 GB" read as 76800 MiB, with the strict 75000 MiB also enforced.
6. **D-119 WLC1 at 4 vCPU / 8 GiB** (local-mode APs need the Small profile), booted last.
7. **D-115 FHRP split**: HSRPv2 on HQ VLANs 10, 30, 60, 99; VRRPv3 on HQ VLANs 20, 40, 70 and at Branch-1; STP roots aligned per VLAN.
8. **D-110 IPv6 Internet single-homed** through EDGE1 and ISP1 (ISP2 is IPv4 only).
9. **D-118 NMS1 and ADMIN1 in MGMT VLAN 99** on ACC3, because DCSW1's 16 interfaces are all used.
10. **D-124 Base state**: management interface and address plus SSH ready on every device, CML console as the guaranteed path; inter-device paths are built by the learner.

## Open questions

1. Do you approve the SOHO1 reserved slot and the IP-plan additions of D-109?
2. Should the base state include pre-built management paths (D-124), or is console-first right?

## Needed before Stage 2

- Optional, closes the last CONFIRM-IN-CML items before the Stage 2 test: node_definitions.json, or the same reference lab exported again after starting its nodes once, with a Kali node if your CML has one ([design/PENDING-REF-EXPORT.md](../design/PENDING-REF-EXPORT.md) section 4).
- Check the Stage 2 topology YAML in the CML sizing calculator (the cloud sandbox cannot reach it).

# S1-1 design review summary (one page)

For the owner's review before Stage 2. Details: [design/HLD.md](../design/HLD.md), [design/LLD.md](../design/LLD.md), [design/topology.svg](../design/topology.svg), [DECISIONS.md](../DECISIONS.md) D-101 to D-128, gate results in [validation-stage1.md](validation-stage1.md).

## Totals

| Item | Design | Limit |
| --- | --- | --- |
| Nodes | 60 = 20 counted + 40 auxiliary | exactly 60 |
| Counted devices | 20: 9 IOL, 8 IOL-L2, 1 Catalyst 9800-CL, 2 Wireless AP | COUNTED_LIMIT 20 |
| RAM | 62848 MiB (61.4 GiB); 72832 MiB if all 9 containers fall back to Ubuntu | 76800 MiB (75 GiB), strict 75000 MiB |
| vCPU | 62, booted in 6 waves of at most 20 | host 32 |
| Links | 72 | one per interface |
| Coverage | 52 of 52 leaves: 44 CML hands-on, 6 CML + SAMPLE output, 2 concept; 24 modules + AI-Ops + capstone; 40 tickets (20 one-fault, 14 two-fault, 6 three-plus) | every leaf, at least 2 tickets per spec §9 objective |
| Gates | 35 PASS, 0 FAIL, 3 PENDING (G01, G02, G09: REF-EXPORT.yaml), 1 N/A (G29: no configs before Stage 2); self-test 21 of 21 injected faults caught | 0 FAIL |

## The 10 decisions to check

1. **D-108 Reserved slot = SOHO1** (IOL teleworker router: PAT, DHCP, IPsec static VTI to EDGE2) with REMOTE1 behind it; covers 4.5 with a real tunnel, fallback concept + SAMPLE.
2. **D-109 IP-plan additions**: VLAN 900 transit 10.255.90.0/29, DMZ 10.10.100.0/24 (routed, no VLAN), SOHO 10.23.0.0/16, HQ public block 198.51.100.64/27.
3. **D-105 Wireless AP counted** as the spec says (the CML FAQ says not counted), so all 20 counted slots are used and there is no headroom.
4. **D-104 Containers assumed not counted**, pending your 3-step licence test; fallback Ubuntu at 1536 MiB each still fits the RAM budget.
5. **D-107 COUNTED_LIMIT stays 20**; "60 nodes" read as the total node count.
6. **D-119 WLC1 at 4 vCPU / 8 GiB** (local-mode APs need the Small profile), booted last.
7. **D-115 FHRP split**: HSRPv2 on HQ VLANs 10, 30, 60, 99; VRRPv3 on HQ VLANs 20, 40, 70 and at Branch-1; STP roots aligned per VLAN.
8. **D-110 IPv6 Internet single-homed** through EDGE1 and ISP1 (ISP2 is IPv4 only).
9. **D-118 NMS1 and ADMIN1 in MGMT VLAN 99** on ACC3, because DCSW1's 16 interfaces are all used.
10. **D-124 Base state**: management interface and address plus SSH ready on every device, CML console as the guaranteed path; inter-device paths are built by the learner.

## Open questions

1. Is your CML licence 20 counted nodes (spec) or more? COUNTED_LIMIT changes only on your licence report.
2. Do you approve the SOHO1 reserved slot and the IP-plan additions of D-109?
3. Should the base state include pre-built management paths (D-124), or is console-first right?

## Needed before Stage 2

- Upload REF-EXPORT.yaml (one node of each type, at least 2 links each) and, if possible, node_definitions.json. Every gap is listed in [design/PENDING-REF-EXPORT.md](../design/PENDING-REF-EXPORT.md).
- Run the 3-step container licence test in DECISIONS.md D-104.
- Check the Stage 2 topology YAML in the CML sizing calculator (the cloud sandbox cannot reach it).

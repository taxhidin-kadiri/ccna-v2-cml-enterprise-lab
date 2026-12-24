# High-level design: CCNA 200-301 v2.0 enterprise lab, 60 nodes

Inventory version 0.1.0 (work package S1-1). This page explains the design and why it looks the way it does. Every value comes from [inventory/lab.yml](../inventory/lab.yml); the generated details are in [LLD.md](LLD.md), [ip-plan.csv](ip-plan.csv), [cabling.csv](cabling.csv), [node-budget.csv](node-budget.csv) and [topology.svg](topology.svg). Decisions and their reasons are in [DECISIONS.md](../DECISIONS.md) (D-101 onward), risks in [risks.md](risks.md), feature support per image in [feature-support.md](feature-support.md).

![Topology](topology.svg)

## 1. Purpose and scope

One reproducible Cisco Modeling Labs 2.11 lab gives hands-on, troubleshooting-heavy practice for all 52 leaf items of the CCNA 200-301 v2.0 blueprint (first test date 3 Feb 2027). The lab has exactly 60 nodes: 20 licence-counted Cisco devices and 40 auxiliary nodes. Every module, ticket and coverage-matrix row names its blueprint leaf IDs ([coverage-matrix.csv](coverage-matrix.csv)).

The company is fictional: Example Corp, internal domain `corp.example`, public domain `example.net`. Public addresses come only from the documentation ranges; private addresses follow the spec §6 plan.

## 2. Sites

| Site | Nodes | What it teaches |
| --- | --- | --- |
| Internet | INET, ISP1, ISP2, PUB-DNS, PUB-WEB | Two providers with static routing, public DNS and web, DHCP from a provider (ISP2 to BR2-R1), the exit to the real Internet (INET) |
| HQ edge and DMZ | EDGE1, EDGE2, WEB-DMZ | PAT on both edges, static NAT for WEB-DMZ, edge ACLs, IOS DHCP server (EDGE1), OSPF default route from both edges with different metrics |
| HQ core and access | CORE1, CORE2, ACC1, ACC2, ACC3 | Collapsed core with SVIs, HSRP and VRRP split by VLAN, Rapid PVST+ roots aligned with the FHRP active router, LACP, DHCP relay, Layer 2 security on every access port |
| HQ data centre | DCSW1, DNS1, DNS2, TACACS1, RADIUS1, SYSLOG1, DHCP-EXT1, WEB1, SFTP1, ANSIBLE1, MAIL1, HV1 | Routed server VLAN with L3 LACP to both cores, LACP trunk to a virtualised host, the network services the blueprint asks for |
| HQ endpoints | PC1-PC4, PHONE1, PHONE2, PRN1, IOT1, GUEST1, V6HOST1, ROGUE1, ADMIN1, NMS1 | Clients for DHCP, SLAAC, voice VLAN, static addressing, guest isolation, management and rogue-device validation |
| HQ wireless (beta) | WLC1, AP1, AP2, WCL1, WCL2 | Controller-based AP on an access port, standalone AP on a trunk, 802.1X and PSK WLANs |
| Branch-1 | BR1-R1, BR1-R2, BR1-SW1, BR1-PC1, BR1-PC2, BR1-PHONE1 | Dual routers with OSPF point-to-point to HQ, VRRP, split-scope DHCP, floating static backup, one WAN path through WAN-EMU1 |
| Branch-2 | BR2-R1, BR2-SW1, BR2-PC1, BR2-PC2, BR2-PRN1, BR2-V6HOST1 | Static routing only (default, network, host, floating; IPv4 and IPv6), router-on-a-stick, DHCP client WAN, PAT, local Internet breakout |
| SOHO (reserved slot) | SOHO1, REMOTE1 | Teleworker router with PAT and DHCP server and an IPsec static VTI to EDGE2 (blueprint 4.5 is "describe") |
| Infrastructure | WAN-EMU1, EXT-NAT1, OOB-SW1 | Delay and jitter on one WAN link; the CML NAT connection: real Internet through INET and package egress for the Ubuntu servers |

## 3. Design principles

1. **One source of truth.** `inventory/lab.yml` holds every node, link, address, VLAN, profile and service. `make design` renders the design files; `make validate` runs the spec §9 gates. Generated files are never edited by hand.
2. **Nothing invented.** Node definition IDs, interface labels, the schema version and the configuration format are copied from the owner's REF-EXPORT.yaml (locked 2026-12-14, D-130 to D-133; digest in [ref-export-digest.yml](ref-export-digest.yml)). Values the export cannot show (image versions, three configuration file names, the wireless link representation) are `CONFIRM-IN-CML` and listed in one place: [PENDING-REF-EXPORT.md](PENDING-REF-EXPORT.md). Kali is not in the export, so ROGUE1 runs on its spec §6 fallback, Alpine (D-131).
3. **IOL first.** Routers run IOL and switches IOL-L2, the lightest images that cover the blueprint. No IOSv, IOSvL2 or Catalyst 8000v is used.
4. **Design around the CML 2.11 known issues.** Every ACL is applied inbound (G27 enforces it); container configuration is rendered into the node configuration, never kept inside the container; WLC1 carries the day-0 trustpoint workaround; failover is tested with `shutdown` because IOL keeps an interface up when its CML link is set OFF.
5. **Documented fallbacks only.** Every feature is Verified, Expected or Unsupported with a source and a fallback, so a failed Stage 2 test changes one row instead of the design.
6. **Beyond v2.0 only as plumbing.** NTP and the IPsec configuration itself are labelled *beyond v2.0*.

## 4. Node and resource budget

| Group | Nodes | Counted | RAM MiB | vCPU |
| --- | --- | --- | --- | --- |
| IOL routers (EDGE1, EDGE2, BR1-R1, BR1-R2, BR2-R1, ISP1, ISP2, INET, SOHO1) | 9 | 9 | 9216 | 9 |
| IOL-L2 switches (CORE1, CORE2, ACC1-ACC3, DCSW1, BR1-SW1, BR2-SW1) | 8 | 8 | 8192 | 8 |
| Catalyst 9800-CL (WLC1) | 1 | 1 | 8192 | 4 |
| Wireless AP (AP1, AP2) | 2 | 2 | 4096 | 2 |
| Auxiliary nodes (Linux, containers, wireless clients, WAN emulator, plumbing) | 40 | 0 | 29568 | 38 |
| **Total** | **60** | **20** | **59264** | **61** |

- Counted devices: 20 of COUNTED_LIMIT 60 (the owner's licence, D-129). The Wireless AP is counted as the spec says, although the CML FAQ lists it as not counted (D-105). Container counting is undocumented (D-104): even if all nine containers count, the lab needs 29 of 60 (Kali is not used, D-131). The node mix stays 20 counted + 40 auxiliary as spec §6 fixes it.
- Container fallback (spec §5, image missing or unstable): Ubuntu + package at 1536 MiB each; with all nine replaced RAM is 69248 MiB, still inside the budget.
- RAM: 59264 MiB of RAM_BUDGET 76800 MiB (75 GiB), 17536 MiB headroom.
- vCPU: 61 on a 32-vCPU host, so the lab boots in six waves in the spec §7 order: providers, Internet and edges; core and DC; access and branches; servers; clients; wireless. No wave exceeds 20 vCPU (LLD §1). The CML topology carries the waves as node `priority` values with node staging enabled (D-133).

## 5. Addressing

- **IPv4.** HQ 10.10.0.0/16, Branch-1 10.21.0.0/16, Branch-2 10.22.0.0/16 with 10.x.V.0/24 per VLAN V; loopbacks 10.0.0.x/32 equal to the OSPF router IDs; transit links 10.255.x.0/30 and one /31 (EDGE2-BR2-R1, 10.255.5.0/31). Every LAN gateway is .1: the FHRP virtual address at HQ and Branch-1 (the cores and the Branch-1 routers use .2 and .3), the router address at Branch-2 and SOHO.
- **Public space.** Provider A and the HQ public block in 198.51.100.0/24 (HQ block 198.51.100.64/27, WEB-DMZ published as 198.51.100.80); provider B, EDGE2 and the Branch-2 DHCP WAN in 192.0.2.0/24; the Internet core, public services and the SOHO broadband link in 203.0.113.0/24.
- **IPv6.** 2001:db8:10::/48 HQ, 2001:db8:21::/48 Branch-1, 2001:db8:22::/48 Branch-2, /64 LANs, /127 transit links, /128 loopbacks, LAN gateways on FE80::1. USERS VLAN 10 at HQ, Branch-1 and Branch-2 use SLAAC; V6HOST1 shows modified EUI-64. IPv6 Internet access is single-homed through EDGE1 and ISP1.
- **Additions to the spec §6 plan** (D-109, approved by the owner on 2026-12-15): VLAN 900 transit 10.255.90.0/29, because the HQ pattern 10.10.V.0/24 cannot hold V = 900 (an octet ends at 255); the DMZ 10.10.100.0/24 as a routed segment on EDGE1 (no VLAN 100); the SOHO block 10.23.0.0/16 for the reserved slot.

The full address list is [ip-plan.csv](ip-plan.csv); gates G13-G18 check overlaps, prefix rules, gateways, DHCP and DNS against it.

## 6. Routing

- **OSPF.** Single-area OSPFv2 and OSPFv3 (area 0) on EDGE1, EDGE2, CORE1, CORE2, DCSW1, BR1-R1 and BR1-R2. WAN links and the L3 port-channels are point-to-point; user-facing SVIs and subinterfaces are passive. VLAN 900 (10.255.90.0/29) is a broadcast segment where CORE1 (priority 255) is the planned DR, CORE2 (priority 200) the BDR, and the edges never take part in the election (priority 0). On Branch-1 VLAN 99 the routers keep equal priority and BR1-R2 wins by router ID and boot order.
- **Default route.** EDGE1 (metric 10) and EDGE2 (metric 20) originate the IPv4 default, so EDGE1 is primary and EDGE2 takes over when EDGE1 loses its default. Only EDGE1 originates the IPv6 default.
- **Static routing.** Providers and INET use static routes only. Branch-2 is static only, with no redistribution: EDGE1 and EDGE2 carry static routes to 10.22.0.0/16 and BR2-R1 carries a 10.0.0.0/8 route to HQ, a local default to ISP2 (AD 1, ahead of the DHCP-learned default) and a floating default through HQ (AD 200). BR1-R1 and BR1-R2 keep a floating static default (AD 250) behind the OSPF default.
- **Real Internet.** INET is a DHCP client of the CML NAT network on Ethernet1/1. The lease installs the only default route of INET (AD 254); 10.0.0.0/8 and the unused part of 203.0.113.0/24 go to Null0, so private and lab addresses never leave the lab (D-317, D-318).
- **SOHO.** SOHO1 sends 10.0.0.0/8 through the IPsec tunnel to EDGE2 and everything else to the Internet through PAT (split tunnel).

## 7. Switching

- VLANs 10 USERS, 20 VOICE, 30 PRINT-IOT, 40 GUEST, 50 SERVERS, 60 WLAN-CORP, 70 WLAN-GUEST, 99 MGMT, 900 OSPF-TRANSIT, 998 PARKING (unused ports, shut down) and 999 NATIVE (unused native VLAN on every trunk, in each allowed list).
- Rapid PVST+ everywhere. CORE1 is root for VLANs 10, 30, 70, 99 and 900; CORE2 for VLANs 20, 40 and 60; each root is the FHRP active router of the same VLAN (G21 checks the alignment). DCSW1, BR1-SW1 and BR2-SW1 are root for their own VLANs.
- Edge ports: PortFast and BPDU guard; root guard on core downlinks; loop guard on uplinks and the inter-core trunk. Port profiles cover desktops, phones (voice VLAN), printers/IoT, guests, management hosts, APs in local mode (access) and standalone mode (trunk), the WLC uplink (PortFast trunk) and the virtualised host (LACP trunk).
- EtherChannel: CORE1-CORE2 L2 LACP trunk; CORE1-DCSW1 and CORE2-DCSW1 L3 LACP (point-to-point OSPF); DCSW1-HV1 LACP trunk to a Linux 802.3ad bond with 802.1Q.

## 8. First-hop redundancy

HQ splits the VLANs between HSRP version 2 (VLANs 10, 30, 60, 99) and VRRPv3 (VLANs 20, 40, 70), so the status of both protocols can be compared on the same pair of cores. Branch-1 runs VRRPv3 on its router-on-a-stick subinterfaces, with BR1-R1 master for VLANs 10 and 99 and BR1-R2 for VLAN 20. VLAN 10 also runs the IPv6 FHRP with the virtual link-local address FE80::1. If VRRPv3 does not run on IOL-L2, HQ moves to HSRP only and the comparison stays at Branch-1 (F48).

## 9. Network services

| Service | Design |
| --- | --- |
| DHCP | EDGE1 is the IOS DHCP server for HQ through relays on both cores (option 82 inserted by the access switches and trusted on the relays); DHCP-EXT1 serves the guest VLANs 40 and 70 through the same relays; BR1-R1 and BR1-R2 split each Branch-1 scope; BR2-R1 serves Branch-2 and is itself a DHCP client of ISP2; SOHO1 serves the SOHO LAN; option 43 points AP1 to WLC1 |
| DNS | DNS1 (BIND9 primary) and DNS2 (secondary by zone transfer) for `corp.example` with A, AAAA, CNAME, MX, NS and PTR records and IPv4/IPv6 reverse zones; forwarding to PUB-DNS, which answers for `example.net` and the public view of the DMZ web site and sends every other name to INET (`ip dns server`), which asks the resolver of its CML NAT lease. Real names get IPv4 addresses only |
| NAT | PAT on EDGE1, EDGE2, BR2-R1 and SOHO1; static NAT for WEB-DMZ on EDGE1; a second PAT on INET translates the public ranges of the lab to its CML NAT address |
| AAA | TACACS+ (TACACS1) at HQ, RADIUS (RADIUS1) at the branches, local fallback everywhere and a local console method list, so a lost server never locks out the console |
| File transfer | SCP server on every IOS device; SFTP1 holds configuration backups, module start states and software files |
| Monitoring | SNMPv2c (ACL-restricted) and SNMPv3 authPriv to NMS1; syslog to SYSLOG1 with one facility per device role; NTP from EDGE1 (beyond v2.0) |
| Discovery | CDP and LLDP on every Cisco device, lldpd on the Linux servers |
| Automation | ANSIBLE1 runs pinned ansible-core with cisco.ios over SSH (network_cli); IOL has no NETCONF or RESTCONF (F27) |

## 10. Security

- ACLs: standard numbered 10 (VTY access) and 20 (SNMP), extended numbered 120 (EDGE1 Internet edge), named standard NAT-INSIDE (PAT match), named extended GUEST-IN (guest VLANs on the cores) and DMZ-IN (EDGE1 DMZ interface). Guests and WEB-DMZ reach the Internet but no internal network. All inbound, per the IOL rule.
- Layer 2 security on every access switch: DHCP snooping, dynamic ARP inspection on the DHCP VLANs, storm control, RA guard and port security, with err-disable recovery. ROGUE1 proves that rogue DHCP, ARP and RA are blocked.
- Management: SSH version 2 only, VTY limited to the MGMT VLAN, ADMIN1 and ANSIBLE1; one documented lab-only credential set (`LabOnly-` prefix, LLD §18). No real secrets anywhere (G36).

## 11. Wireless (beta)

WLC1 (Catalyst 9800-CL, 4 vCPU and 8 GiB so local mode is available) serves CORP-WIFI (802.1X through RADIUS1, VLAN 60) and GUEST-WIFI (PSK, VLAN 70) through AP1 in local mode on an ACC3 access port in VLAN 99. AP2 is a standalone AP on an ACC3 trunk that maps two SSIDs to VLANs 60 and 70. WCL1 and WCL2 are the clients. The WLC uplink to CORE1 is a PortFast trunk because the controller acts as a Layer 2 host. If wireless does not work in CML 2.11, the switch side stays and the WLAN tasks move to Packet Tracer or SAMPLE output (risks.md R01).

## 12. Management, out-of-band egress and real Internet access

The management VLAN 99 carries the switch SVIs, WLC1, the APs, ADMIN1 and NMS1. Routers, the cores and DCSW1 send syslog from Loopback0; the access switches and WLC1 send it from their VLAN 99 interface (LLD §14). The Ubuntu servers DNS1, DNS2, SFTP1, ANSIBLE1 and HV1 have a second NIC on OOB-SW1 behind EXT-NAT1 (External Connector in NAT mode) for package installs; every lab prefix stays routed through the lab NIC, so no packet between two lab nodes crosses the OOB segment (LLD §17).

INET is the sixth client of that segment and the exit of the whole lab to the real Internet, as the owner asked on 2026-12-24 (D-317). Every node with an IPv4 address reaches real addresses and names through its own site edge, its provider and INET; gate G59 follows that path for each node. WAN-EMU1, OOB-SW1 and EXT-NAT1 have no address of their own, so they are the only exceptions. IPv6 stays inside the lab, because the CML NAT is IPv4 only. No exercise needs the real Internet: `shutdown` on INET Ethernet1/1 isolates the lab again.

## 13. Lab states and practice model

- **golden**: everything configured, all checks pass. **base**: same nodes and links; devices have hostname, local admin, console/VTY and management reachability only.
- **Module start states**: golden minus the module's features, applied to the running golden lab with configure replace from files staged on SFTP1, with an Ansible playbook and a console-paste fallback.
- **Tickets**: 40 fault injections on the running golden lab (20 with one fault, 14 with two, 6 with three or more); restore is configure replace back to golden.
- **AI-Ops** (leaves 5.1 and 5.2, [ai-ops/](../ai-ops/README.md)): 20 prompt drills and 5 reviews of AI answers on paper, and one exercise on ticket T14 in the running lab. No AI tool is connected to the lab: `sanitize.py` cleans the evidence, a person carries it to a tool and back, and every change needs a person's approval.
- **Practice modes** (coverage matrix, 52 leaf rows): 44 CML hands-on, 6 CML + SAMPLE output, 2 concept. The plan has 24 modules plus AI-Ops (concept) and a capstone rebuild from the base YAML ([modules.csv](modules.csv), [ticket-themes.csv](ticket-themes.csv)).

## 14. Open items for Stage 2

- REF-EXPORT.yaml is locked (G01, G02, G09 PASS). Still to confirm on the owner's CML: image versions, the configuration file names of the Wireless AP, Wireless Client and WAN Emulator nodes, the wireless link representation and the node staging order ([PENDING-REF-EXPORT.md](PENDING-REF-EXPORT.md), D-133).
- Owner decisions: the SOHO1 reserved slot and the IP-plan additions (D-108, D-109) and the console-first base state (D-124) were approved on 2026-12-15. The licence question is closed (COUNTED_LIMIT 60, D-129).
- The first CML test turns Expected features into Verified or Unsupported ([feature-support.md](feature-support.md)).

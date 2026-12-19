# Feature support per image

Every feature the design uses, classified on the image that runs it (spec §5, project rule "never invent feature support").

- **Verified**: listed as tested on this image by Cisco for CML 2.11 (source cml-iol, cml-iol-l2), or proven in the owner's CML test. No owner test has run yet; the first one is the Stage 2 CML test.
- **Expected**: documented for IOS XE 17.x (or for the Linux/container software) but not in the CML test list for this image. Stage 2 proves it in CML; on failure the fallback applies and this file changes.
- **Unsupported**: documented as not available on the image, or physically impossible on virtual gear. The fallback is the design.

Node types on the owner's CML come from REF-EXPORT.yaml (2026-12-14): every design platform except Kali is present (D-131), each with the default image of its node definition; the image versions are read at the first boot in Stage 2 ([PENDING-REF-EXPORT.md](PENDING-REF-EXPORT.md)). The CML 2.11 FAQ lists IOL and IOL-L2 as release 26.02.01, while the spec names IOS XE 17.x (D-103): Stage 2 uses only commands documented for both trains.

## IOL (routers: EDGE1, EDGE2, BR1-R1, BR1-R2, BR2-R1, ISP1, ISP2, INET, SOHO1)

| ID | Feature | Leaf IDs | Status | Source | Fallback |
| --- | --- | --- | --- | --- | --- |
| F01 | CDP | 2.3 | Verified | cml-iol test table | - |
| F02 | Single-area OSPFv2 | 3.3.a-d | Verified | cml-iol test table | - |
| F03 | Static NAT | 4.3 | Verified | cml-iol test table | - |
| F04 | HSRP | 3.4 | Verified | cml-iol test table | - (HSRP is used on the IOL-L2 cores; IOL routers run VRRP) |
| F05 | DHCP server and relay | 1.7 | Verified | cml-iol test table ("DHCP") | - |
| F06 | Routed 802.1Q subinterfaces (router-on-a-stick) | 2.1.a, 2.1.b | Verified | cml-iol test table | - |
| F07 | PAT (`ip nat inside source list ... overload`) | 4.3 | Expected | S-NAT | none needed: static NAT is Verified; PAT uses the same NAT engine |
| F08 | OSPFv3 (single area, point-to-point and broadcast) | 3.3.a-d | Expected | S-OSPFV3 | concept + SAMPLE for IPv6 adjacencies; IPv4 OSPF stays |
| F09 | IPv4/IPv6 static, host and floating routes | 3.2.a-d | Expected | S-STATIC (IOS XE routing guide) | - (core IOS function) |
| F10 | VRRPv3 for IPv4 and IPv6 (`fhrp version vrrp v3`) | 3.4 | Expected | S-VRRPV3 | BR1 moves to HSRP; the HSRP/VRRP comparison moves to the HQ cores |
| F11 | IOS DHCP client on a routed interface (`ip address dhcp`) | 1.7 | Expected | S-DHCP | static 192.0.2.10/29 on BR2-R1 plus a SAMPLE DHCP client exercise |
| F12 | IPv6 SLAAC and modified EUI-64 on a router interface | 1.4 | Expected | S-IPV6 | - |
| F13 | Standard/extended, numbered/named IPv4 ACLs **inbound** | 4.6 | Expected | S-ACL | - |
| F14 | Outbound ACL on an interface toward another IOL node | 4.6 | Unsupported | cml-rn-211 known issue (ARP dropped) | design applies every ACL inbound (G27 enforces it) |
| F15 | IPsec static VTI with IKEv2 PSK (SOHO1-EDGE2), beyond v2.0 plumbing for 4.5 | 4.5 | Expected | S-VTI | if IPsec does not come up on IOL, Tunnel0 and the 10.0.0.0/8 route through it are removed from SOHO1/EDGE2, SOHO1 keeps Internet access through PAT, and 4.5 ("describe") becomes concept + SAMPLE output |
| F16 | AAA client: TACACS+ and RADIUS with local fallback | 4.1 | Expected | S-TACACS, S-RADIUS | local accounts only, AAA servers shown with SAMPLE output |
| F17 | SSH v2 server, RSA 2048 keys | 4.1, 5.5 | Expected | S-SSH | client-side algorithm overrides on ANSIBLE1 (see F81) |
| F18 | SCP server (`ip scp server enable`) | 4.2 | Expected | S-SCP | copy to and from SFTP1 with `copy sftp:` initiated on the router |
| F19 | SNMPv2c with ACL and SNMPv3 authPriv agent | 5.4 | Expected | S-SNMP | - |
| F20 | Syslog to a remote host with facility, severity and source interface | 5.6 | Expected | S-SYSLOG | - |
| F21 | NTP master and client, beyond v2.0 plumbing | - | Expected | IOS XE basic system management | local clocks; timestamps compared relative |
| F22 | LLDP | 2.3 | Expected | IOS XE LLDP guide | CDP (Verified) |
| F23 | Configure replace from a file staged by SCP/SFTP | lab states | Expected | S-CFGREPLACE; S-CLABIOL (community use of `configure replace unix:<file> force` on IOL); S3-0: `module_start.yml` runs `configure replace <fs>lab-start.cfg force` with files generated from the golden templates, the key-generating lines left out (D-169) | console fallback (D-174): `reload` without saving returns to golden; paste `labs/<module>/start-state/<NODE>.paste.txt` (G44-checked) |
| F24 | Interface counters for CRC, collisions, duplex and speed faults | 1.1 | Unsupported | cml-iol (no physical layer; L1 signalling disabled) | SAMPLE output exercises (T02, M01) |
| F25 | Link loss when a CML link is set OFF | 3.2.d, 3.4 | Unsupported | cml-iol: "no link loss", interface stays UP | failover tests use `shutdown` on the interface |
| F26 | EEM applets | - | Unsupported | cml-iol | not used on IOL |
| F27 | NETCONF/RESTCONF | 5.3 | Unsupported | cml-iol | Ansible over SSH CLI (network_cli) |
| F28 | Layer-2 switching on IOL | - | Unsupported | cml-iol | switching runs on IOL-L2 |
| F29 | IP MTU change for an OSPF MTU-mismatch ticket | 1.1, 3.3.a | Expected | S-OSPF | SAMPLE output if IOL ignores the MTU in DBD exchange |
| F90 | L3 port-channel (802.3ad link bundling) on an IOL router | 2.1.c | Expected | S-LINKBUNDLE | not used: every port-channel in the design is on IOL-L2 |

## IOL-L2 (switches: CORE1, CORE2, DCSW1, ACC1, ACC2, ACC3, BR1-SW1, BR2-SW1)

| ID | Feature | Leaf IDs | Status | Source | Fallback |
| --- | --- | --- | --- | --- | --- |
| F30 | CDP | 2.3 | Verified | cml-iol-l2 test table | - |
| F31 | SVIs and inter-VLAN routing | 2.1.d | Verified | cml-iol-l2 test table ("SVI") | - |
| F32 | Routed port (`no switchport`) | 2.1.a | Verified | cml-iol-l2 test table | - |
| F33 | L2 port-channel with LACP | 2.1.c | Verified | cml-iol-l2 test table | - |
| F34 | L3 port-channel with LACP (CORE1/CORE2 Po2, DCSW1 Po1/Po2) | 2.1.c, 3.3.b | Expected | S-ETHERCHANNEL | routed single links between the cores and DCSW1; L3 LACP shown as SAMPLE |
| F35 | Spanning tree (per-VLAN) | 2.5.a, 2.5.b | Verified | cml-iol-l2 test table | - |
| F36 | Rapid PVST+ mode, root primary/secondary, per-VLAN priority | 2.5.a, 2.5.b | Expected | S-STP | PVST+ (Verified) with the same roots |
| F37 | PortFast, BPDU guard, root guard, loop guard | 2.5.c, 2.5.d | Expected | S-STP | SAMPLE output for the guard that fails; S2-1 uses `spanning-tree portfast` / `spanning-tree portfast trunk` (D-141): if IOL-L2 rejects them, `spanning-tree portfast edge [trunk]` |
| F38 | Port security (maximum, violation shutdown, err-disable) | 4.7.e | Verified | cml-iol-l2 test table | - |
| F39 | Port security sticky MAC and violation restrict | 4.7.e | Expected | S-PORTSEC | shutdown mode only |
| F40 | Err-disable autorecovery | 4.7.e | Verified | cml-iol-l2 test table ("Autorecovery") | - |
| F41 | DHCP snooping on untrusted ports | 4.7.a | Verified | cml-iol-l2 test table | - |
| F42 | DHCP snooping option 82 insertion and relay trust on the core | 4.7.a, 1.7 | Expected | S-DHCPSNOOP, S-RELAY | `no ip dhcp snooping information option` on the access switches |
| F43 | Dynamic ARP inspection | 4.7.b | Expected | S-DAI | SAMPLE output with the ROGUE1 test described |
| F44 | Storm control (broadcast level, trap action) | 4.7.c | Expected | S-STORM | configuration exercise with SAMPLE counters |
| F45 | IPv6 RA guard policies | 4.7.d | Expected | S-FHS | SAMPLE output with the ROGUE1 test described |
| F46 | HSRP version 2 for IPv4 | 3.4 | Verified | cml-iol-l2 test table ("HSRP") | - |
| F47 | HSRP for IPv6 (virtual link-local FE80::1) | 3.4, 1.4 | Expected | S-HSRP6 | static IPv6 gateway FE80::1 on one core only |
| F48 | VRRPv3 on SVIs (VLAN 20, 40, 70) | 3.4 | Expected | S-VRRPV3 | HSRP on every HQ VLAN; VRRP stays at BR1 on IOL |
| F49 | OSPFv2/OSPFv3 on SVIs and routed port-channels | 3.3.a-d | Expected | cml-iol-l2 ("Layer-3 control plane present"), S-OSPF | static routes between the cores and DCSW1 (would remove DCSW1 from 3.3) |
| F50 | DHCP relay (`ip helper-address`) on SVIs | 1.7 | Verified | cml-iol-l2 test table ("DHCP") | - |
| F51 | Inbound ACLs on SVIs (GUEST-IN) | 4.6 | Expected | S-ACL | ACL on EDGE1 inbound instead |
| F52 | Voice VLAN on access ports | 2.2.c | Expected | S-VOICE | tagged VLAN 20 on a trunk to the phone |
| F53 | PoE | 2.2.c | Unsupported | no power on virtual ports | SAMPLE `show power inline` output |
| F54 | Speed/duplex mismatch symptoms | 1.1 | Unsupported | cml-iol-l2 (L1 signalling disabled) | SAMPLE output |
| F55 | Link loss when a CML link is set OFF | 2.5.b, 3.4 | Unsupported | cml-iol-l2 | `shutdown` on the interface |
| F56 | EEM, NETCONF, RESTCONF | 5.3 | Unsupported | cml-iol-l2 | Ansible over SSH CLI |
| F57 | SNMP, syslog, AAA client, SSH, SCP, LLDP, configure replace | 4.1, 4.2, 5.4, 5.6, 2.3 | Expected | same sources as F16-F23 | same fallbacks as F16-F23 |

## Catalyst 9800-CL (WLC1), wireless beta

| ID | Feature | Leaf IDs | Status | Source | Fallback |
| --- | --- | --- | --- | --- | --- |
| F58 | Local-mode AP join (AP1) with 4 vCPU / 8 GB (Small profile) | 2.2.b, 1.5 | Expected | cml-9800 (Ultra-Low 2 vCPU/6 GB has no local mode) | Packet Tracer (WLC+Config.pkt, Day 58 Wireless LANs) or SAMPLE |
| F59 | WLANs with WPA2-PSK and 802.1X to RADIUS1 | 1.5.c | Expected | cml-9800, S-9800 | PSK only; 802.1X as SAMPLE |
| F60 | Day-0 EEM applet that re-imports the trustpoint after a wipe | - | Expected, not configured | cml-rn-211 known issue workaround; the release-notes text could not be read on 2026-12-15, so it is not in the WLC1 config (D-145) | re-run the `wireless config vwlc-ssc ...` line of configs/golden/WLC1.cfg after a wipe |
| F61 | High availability (SSO) | - | Unsupported | cml-9800 | not used |
| F62 | Controller as an L2 host (no STP participation); PortFast trunk on CORE1 | 2.2.e | Expected | S-9800BP (STP on uplink ports) | remove BPDU guard from pp-appliance-trunk if CORE1 sees BPDUs |
| F63 | Web GUI from ADMIN1 | 5.3 | Expected | cml-9800 | CLI only |
| F92 | 9800 bootstrap: `wireless management interface Vlan99`, `wireless config vwlc-ssc` self-signed certificate, `wireless country`, WLAN / policy profile / policy tag | 1.5.c, 2.2.b | Expected | TAC 9800 minimum bootstrap CLI recipe (D-144) | Packet Tracer or SAMPLE (spec §5) |
| F93 | Policy tag PT-HQ assigned to AP1 by MAC (`ap <mac>`, `policy-tag PT-HQ`) after the first boot | 2.2.b | Expected | TAC 9800 recipe (D-144); AP MAC known only at boot | AP1 stays on the default policy tag; the WLAN-to-VLAN mapping is shown as SAMPLE output |

## Wireless AP and Wireless Client nodes (AP1 vAP, AP2 host AP, WCL1, WCL2), beta

| ID | Feature | Leaf IDs | Status | Source | Fallback |
| --- | --- | --- | --- | --- | --- |
| F64 | vAP image on the Wireless AP node joining WLC1 | 2.2.b | Expected | cml-faq, cml-vm-images | Packet Tracer or SAMPLE |
| F65 | Standalone host AP: two SSIDs bridged to VLAN 60/70 over 802.1Q | 2.2.b, 1.5.a, 1.5.c | Expected | cml-vm-images (Wireless AP node) | switch-side trunk only, WLAN part SAMPLE |
| F66 | Wireless client WPA2-PSK and WPA2/WPA3-Enterprise (wpa_supplicant) | 1.6, 1.5.c | Expected | cml-vm-images (Wireless Client node) | PSK only |
| F67 | RF behaviour: RSSI, interference, channel overlap | 1.5.b, 1.5.d | Unsupported | virtual radios | SAMPLE output exercises |

## Containers (TACACS1, RADIUS1, SYSLOG1, DHCP-EXT1, PUB-DNS, WEB1, WEB-DMZ, PUB-WEB, NMS1)

| ID | Feature | Leaf IDs | Status | Source | Fallback |
| --- | --- | --- | --- | --- | --- |
| F68 | tac_plus with two users and privilege levels | 4.1 | Expected | cml-containers (Tacacs+ template); S2-2: `tac_plus.conf` in the sample S4E4 format, groups priv15/priv1, users netadmin/netoper (services/tacacs/) | Ubuntu + tacacs+ package |
| F69 | FreeRADIUS for device login and 802.1X | 4.1, 1.5.c | Expected | cml-containers (FreeRADIUS template); S2-2: radiusd.conf (client 10.0.0.0/8) and users (Cisco-AVPair shell:priv-lvl) pass `freeradius -XC` 3.2.5 in the sandbox; 802.1X uses the image's default EAP certificates | Ubuntu + freeradius |
| F70 | Syslog NG, one file per facility | 5.6 | Expected | cml-containers (Syslog NG template); S2-2: UDP/TCP 514, files per facility and per sender plus warnings.log, `@version: 4.3`, passes `syslog-ng --syntax-only` 4.3.1 | Ubuntu + syslog-ng |
| F71 | Dnsmasq as DHCP server behind a relay and as public DNS | 1.7, 4.4 | Expected | cml-containers (Dnsmasq template); S2-2: DHCP-EXT1 `dhcp-range` with netmask per relayed subnet, DNS off; PUB-DNS `host-record`/`cname`, no upstream; both pass `dnsmasq --test` 2.91 | Ubuntu + dnsmasq |
| F72 | Nginx web sites | 4.3, 4.4 | Expected | cml-containers (Nginx template); S2-2: boot.sh writes conf.d/default.conf and index.html and reloads nginx (sample S3E2 method); `/health` returns `OK <NODE> <name>`; `nginx -t` 1.24 passes | Ubuntu + nginx (known issue: Nginx container may stop) |
| F73 | Net-Tools SNMP polling (snmpget, snmpwalk) | 5.4 | Expected | cml-containers (Net-Tools Dockerfile); S2-2: /root/.snmp/snmp.conf with SNMPv3 authPriv defaults, /root/lab-devices.txt | Ubuntu + snmp |
| F74 | SNMP trap receiver | 5.4 | Unsupported | Net-Tools ships no snmptrapd | traps read from a CML link packet capture |
| F75 | Configuration survives a full Docker storage | - | Unsupported | cml-rn-211 known issue (fixed in 2.11.1) | every container config is rendered from services/ into its node config |
| F76 | Container licence not counted | - | Expected | undocumented for paid editions (D-104) | no constraint since COUNTED_LIMIT 60 (D-129): worst case 29 counted. Ubuntu + package at 1536 MiB stays the spec §5 fallback for a missing or unstable container image (all nine: 69248 MiB total, inside RAM_BUDGET) |

## Linux VMs (Ubuntu, Alpine, Desktop, Server, WAN Emulator; Kali not available)

| ID | Feature | Leaf IDs | Status | Source | Fallback |
| --- | --- | --- | --- | --- | --- |
| F77 | Ubuntu cloud-init package installs over the OOB NIC | 4.4, 4.2, 5.5 | Expected | spec §5, cml-free (External Connector NAT); S2-2: `lab-bootstrap.sh` (runcmd) installs with 5 attempts and writes PASS/FAIL per step to /var/lib/lab-bootstrap.status; user-data passes `cloud-init schema` 26.2 | log in and re-run `sudo bash /usr/local/sbin/lab-bootstrap.sh` once the OOB path works; SFTP1 needs no package except lldpd |
| F78 | BIND9 primary/secondary with zone transfer (DNS1, DNS2) | 4.4 | Expected | BIND 9.18 ARM; S2-2: 5 zones (corp.example + 4 reverse), `type primary/secondary`, allow-transfer and also-notify to DNS2; `named-checkconf -z` and `named-compilezone` 9.18.39 pass with all 111 inventory records | Dnsmasq with static records (no transfer) |
| F79 | OpenSSH SFTP/SCP server (SFTP1) | 4.2 | Expected | Ubuntu OpenSSH; S2-2: drop-in 60-lab-sftp.conf passes `sshd -t` (OpenSSH 9.6); /srv/lab/{backups,start-states,software} linked from the lab user's home | - |
| F80 | Ansible control node with pinned ansible-core and cisco.ios (ANSIBLE1) | 5.5 | Expected | requirements.txt pins; S2-2: venv /opt/ansible-venv on CPython 3.13 (F96), ansible-core 2.22.1 + ansible-pylibssh 1.4.0, collections from ansible/requirements.yml (Galaxy) or `ansible==15.1.0`; inventory passes `ansible-inventory`, ansible.cfg passes `ansible-config validate` | run playbooks from the owner's PC |
| F81 | Ubuntu OpenSSH client to IOS XE SSH (host key and KEX algorithms) | 4.1, 5.5 | Expected | S-SSHALG; S2-2: ~/.ssh/config on ANSIBLE1 adds `diffie-hellman-group14-sha1` and `ssh-rsa` after the defaults for lab addresses (`ssh -G` checked) | network_cli over paramiko (`ansible_network_cli_ssh_type: paramiko`) |
| F82 | Linux bonding 802.3ad + 802.1Q + network namespaces (HV1) | 1.2, 2.2.d | Expected | Ubuntu netplan; S2-2: bond0 (802.3ad, lacp-rate fast) + bond0.50 in bridge br50 holding 10.10.50.100; vm1/vm2 namespaces on veth ports (lab-vms.service); `netplan generate` 1.1.2 passes | single NIC access port (loses 2.1.c on HV1) |
| F83 | lldpd on Linux servers | 2.3 | Expected | lldpd documentation; S2-2: DNS1, DNS2, SFTP1, ANSIBLE1, HV1 (lab NICs only, port ID = ifname) | CDP/LLDP on switches only |
| F84 | Alpine DHCP client, SLAAC, VLAN subinterface for phones | 1.6, 1.7, 2.2.c | Expected | Alpine busybox/iproute2 | phones as untagged hosts in VLAN 20 |
| F85 | Rogue DHCP, ARP and RA tests from ROGUE1 (Alpine fallback, D-131) | 4.7.a, 4.7.b, 4.7.d | Expected | spec §6 fallback; busybox applets udhcpd and arping, if the CML Alpine image ships them (checked at the first boot in Stage 2) | rogue DHCP or ARP as SAMPLE output when an applet is missing; the rogue RA test is SAMPLE output |
| F86 | Kali node (ROGUE1) | 4.7.a, 4.7.b, 4.7.d | Unsupported | not in the owner's REF-EXPORT.yaml (2026-12-14) | Alpine (F85); switch back when a Kali node appears in a new export (D-131) |
| F87 | Desktop browser for the WLC1 GUI (ADMIN1) | 5.3 | Expected | cml-faq (Desktop) | CLI only |
| F88 | WAN Emulator delay, jitter and loss as a transparent bridge (WAN-EMU1) | 1.1, 2.4 | Expected | cml-vm-images (WAN Emulator) | direct link EDGE2-BR1-R2, impairment as SAMPLE |
| F89 | Tiny Core Server node with a static address (IOT1) | 2.2.a, 1.3 | Expected | cml-faq (Server) | Alpine |
| F91 | Node staging: CML starts nodes by `priority`, highest first (boot waves, D-133) | - | Expected | REF-EXPORT.yaml keys; cml-community S4E4 sample | start the waves by hand (D-123) |
| F94 | BIND9 `forward only` to PUB-DNS with `dnssec-validation no` (DNS1, DNS2) | 4.4 | Expected | BIND 9.18 ARM; the servers' default route is the OOB NIC, so recursion from the root would leak to the real Internet; the lab Internet is unsigned (D-148) | - |
| F95 | OOB resolver window: the OOB DHCP lease's DNS server (or the OOB gateway) is added to the OOB NIC with `resolvectl` only while apt and pip run | 4.4, 5.5 | Expected | cml-nat (DHCP documented, DNS not documented); systemd-resolved per-link DNS (D-147) | `sudo resolvectl dns ens3 <resolver>` by hand, then re-run the bootstrap |
| F96 | CPython 3.13 on ANSIBLE1 through uv 0.13.15 (python-build-standalone download over the OOB NIC) | 5.5 | Expected | PyPI: ansible-core 2.22.1 requires Python >= 3.13, Ubuntu 24.04 ships 3.12 (D-150) | deadsnakes PPA python3.13, or run Ansible from the owner's PC |
| F97 | Container service files as CML configuration files mounted by the node definitions (tac_plus.conf, radiusd.conf, users, syslog-ng.conf, dnsmasq.conf); Nginx and Net-Tools files written by boot.sh | 4.1, 5.6, 1.7, 4.4 | Expected | cml-containers node definitions (mount lists); samples S4E4, S3E1, S3E2 (partial file lists import) (D-149) | Ubuntu + package (spec §5) |
| F98 | LLDP on the Alpine, Desktop and Tiny Core endpoints | 2.3 | Unsupported | cml-alpine lists the pre-installed tools (no lldpd); endpoints have no OOB NIC to install it (D-151) | 2.3 exercises use switch-to-switch, switch-to-router and switch-to-Ubuntu-server LLDP/CDP |
| F99 | Banner-only SMTP listener on MAIL1 with busybox `nc -l -p 25` | 4.4 | Expected | busybox nc applet in the Alpine base (not listed on the CML Alpine page) (D-152) | MX tests by DNS only (`dig MX corp.example`, ping mail.corp.example) |

## Verification (verify_golden.yml and IMPORT-AND-BOOT.md, S2-3)

| ID | Feature | Leaf IDs | Status | Source | Fallback |
| --- | --- | --- | --- | --- | --- |
| F100 | Show-command output formats the checks match (`show ip ospf neighbor`/`interface`, `show standby`, `show vrrp`, `show etherchannel summary`, `show interfaces trunk`, `show spanning-tree vlan`, `show ip dhcp pool`, `show ip dhcp snooping binding`, `show ip nat translations`, `show logging`) on IOL/IOL-L2 26.02.01 | 2.1, 2.4, 2.5, 3.4, 3.5, 4.1, 4.3, 4.6 | Expected | S-OSPF, S-VRRPV3, S-HSRP6, S-ETHERCHANNEL, S-STP, S-DHCP, S-DHCPSNOOP, S-NAT, S-SYSLOG (D-157, D-162) | A check that FAILs while the feature works is a regex fix in `generator/golden.py` (fix loop), not a lab fault: compare the report line with the device output |
| F101 | `test aaa group <G> <user> <password> legacy` prints `User successfully authenticated` | 5.4 | Expected | S-TESTAAA (D-162) | Log in over SSH as netadmin from ADMIN1 and check `show users` |
| F102 | `send log 5 <text>` produces `%SYS-5-USERLOG_NOTICE` sent to the logging host | 5.6 | Expected | S-SENDLOG (D-162) | WARN only; any other event (`login on-success log` after an SSH login) proves arrival in `facility-local7.log` on SYSLOG1 |
| F103 | syslog-ng network() UDP relay from SYSLOG1 to ANSIBLE1:5514 | 5.6 | Expected | syslog-ng 4.3 (G41 syntax check) (D-160) | Read `/var/log/lab/host-<ip>.log` on the SYSLOG1 console |
| F104 | 9800 `show ap summary`, `show ap tag summary`, `show wlan summary` on CML 9800-CL | 1.5, 2.2.b | Expected | S-9800 | best effort: WARN only (wireless beta, R01) |

## Lab states (module_start.yml and module_verify.yml, S3-0)

| ID | Feature | Leaf IDs | Status | Source | Fallback |
| --- | --- | --- | --- | --- | --- |
| F105 | IOL/IOL-L2 `unix:` file system for staged files: `show file systems`, `delete /force unix:<f>`, `dir unix:<f>`, `configure replace unix:<f> force` | lab states, 4.2 | Expected | S-CLABIOL (IOL has no flash; `unix:` is the working directory) | the playbook takes the first of bootflash:, flash:, unix: that `show file systems` lists (`inventory lab_states.fs_preference`); fix loop adds the real name |
| F106 | IOS XE `copy scp://user:pass@10.10.50.22/start-states/...` client to OpenSSH 9.6 on SFTP1 (legacy SCP protocol on the server side; prompts answered by the playbook) | 4.2 | Expected | S-SCP; S-SCPOPENSSH; SFTP1 appends `diffie-hellman-group14-sha1` and `ssh-rsa` (D-175, `sshd -t` in G41) | `copy sftp://...` with the same path; or the console paste file |
| F107 | `show archive config differences <file> system:running-config` (Contextual Configuration Diff) after the replace and in module_verify | lab states | Expected | S-CLABIOL | containerlab community pull request "Bind a persistent flash folder into the Cisco IOL nodes" (IOL file system `unix:`, `configure replace unix:/flash/<name>.cfg force`), https://github.com/devogs-org/containerlab/pull/4 (retrieved 2026-12-15; community, not Cisco) |
| S-SCPOPENSSH | Cisco TAC document 220371, SCP from clients on OpenSSH 9.0 to IOS XE, https://www.cisco.com/c/en/us/support/docs/troubleshooting/220371-scp-from-clients-on-openssh9-0-to-ios-xe.html |
| S-CFGREPLACE | informational only: WARN in module_verify, note in module_start |
| F108 | Catalyst 9800-CL configure replace from bootflash: (M05 removes the WLANs) | 1.5, lab states | Expected | S-CFGREPLACE, S-9800 | best effort (wireless beta): M05 falls back to golden + concept/SAMPLE (spec §5) |
| F109 | Console paste files: negated lines (`no ...`) and value-less forms (`no switchport trunk allowed vlan`, `no channel-group`, `no snmp-server user U G v3`, `no access-list N`) accepted by IOL/IOL-L2 | lab states | Expected | generator/startstates.py NEG table; G44 replays every paste file on the golden text | configure replace from the device copy (`copy scp:`), or `reload` without saving |
| F110 | network_cli login switch inside one play (set_fact `ansible_user`/`ansible_password` + `meta: reset_connection`) between the AAA account and the local admin | 4.1, 5.5 | Expected | ansible-core 2.22 connection variables | `-e ansible_user=labadmin -e ansible_password=...` on the command line for the module's devices |

## Practice modules (labs/Mxx, S3-1 onwards)

| ID | Feature | Leaf IDs | Status | Source | Fallback |
| --- | --- | --- | --- | --- | --- |
| F111 | Show commands the Domain 1 module documents and module checks read: `show interfaces <if>` and `show interfaces status` (IOL-L2), `show ip interface <if>` (`Internet address is`, `Helper address is`), `show ipv6 interface <if>` (`[EUI]`, link-local), `show mac address-table interface Port-channel10`, `show ip dhcp binding`, `show ip route static`, `show logging \| include DUPADDR`, `show standby brief`, `show wireless tag policy detailed PT-HQ` | 1.1, 1.3, 1.4, 1.5.c, 1.7 | Expected | IOS XE 17.x command references (output formats documented, not captured); 16 module checks PASS on their SAMPLE output (G45) | a check that misreads real output is a regex fix in the fix loop (like R23) |
| F112 | Start-state feature `ipv4_addresses` (M03): configure replace from a file whose subinterface address or mask differs from the running one (the paste file uses `no ip address` + `ip address`), and the duplicate 10.21.20.3 on BR1-R1 accepted by IOS (`%IP-4-DUPADDR` logged) | 1.3 | Expected | S-CFGREPLACE; G44 replays the paste file, G45 replays the solution | console paste `labs/M03-ipv4-addressing/start-state/<NODE>.paste.txt` |
| F113 | WAN-EMU1 loss changed at run time (console text UI) or by `LOSS` in Edit Config plus a node restart (M01 task 3) | 1.1 | Expected | cml-wan-emulator page (static variables LATENCY, JITTER, LOSS, BANDWIDTH; text UI on the console, retrieved 2026-12-15) | edit the config and restart the node; or SAMPLE output of section 3 of M01 verify.md |
| F114 | Host-side commands of the modules: busybox `udhcpc -n -q`, `wget -qO-`, `nslookup` on Alpine; `ip netns`, `bridge link`, `/proc/net/bonding/bond0` on HV1; `uname -r` and `ps` in the TACACS1/SYSLOG1 containers; `wpa_cli status` on WCL1; `sudo` for the lab user on Alpine | 1.2, 1.6, 1.7 | Expected | Alpine/busybox and Ubuntu 24.04 documentation; CML node definitions | read-only alternatives in the module text; the wireless client part is SAMPLE (F66) |
| F115 | Default administrative mode of an IOL-L2 switchport without `switchport mode` (Expected `dynamic auto`, as on Catalyst access switches): two such ends form an access link in VLAN 1 (M08 and M10 start states) | 2.1.b, 2.2.a | Expected | S-STP (Catalyst Layer 2 guide, VLAN and trunk chapters); IOL-L2 behaviour not captured | M08/M10 task 1 asks the student to record the mode shown; if IOL-L2 defaults to `dynamic desirable` the link becomes a trunk and the symptom moves to the native VLAN and allowed list (update the SAMPLE in the fix loop) |
| F116 | Linux 802.3ad bond on HV1 without an LACP partner (M09 start state): no partner MAC, one member carries the traffic | 2.1.c, 2.2.d | Expected | Linux bonding documentation (kernel `Documentation/networking/bonding.rst`, 802.3ad mode) | read `/proc/net/bonding/bond0`; if HV1 loses VLAN 50 in the start state, the module text still holds (fix in task 5) |
| F117 | Show commands and log formats of the Domain 2 modules: `show interfaces <if> switchport`, `show interfaces description`, `show interfaces trunk`, `show etherchannel summary`, `show lacp neighbor`, `show interfaces Port-channel2` (`Members in this channel`), `show spanning-tree vlan <n>` / `summary` / `interface <if> detail`, `show cdp neighbors [detail]`, `show lldp neighbors`, `show ip arp`, `show errdisable recovery`, one-line extended ping (`source`, `repeat`, `size`, `df-bit`), `%LINK`, `%LINEPROTO`, `%SPANTREE-2-*` and `%PM-4-ERR_DISABLE` messages | 2.1, 2.2, 2.3, 2.4, 2.5 | Expected | S-ETHERCHANNEL, S-STP, S-HSRP and the IOS XE 17.x command references (formats documented, not captured); 23 Domain 2 module checks PASS on their SAMPLE output (G45) | a check that misreads real output is a regex fix in the fix loop (like R23) |
| F118 | CML link packet capture on the ACC2-PC3 link (M12 task 5), decoded in the CML UI or a downloaded pcap | 2.4 | Expected | CML 2.11 documentation (packet capture on links, F102 context) | capture on ANSIBLE1 is not possible for the PC3 link: use the SAMPLE decode in `labs/M12-l2-l3-troubleshooting-toolkit/verify.md` |
| F119 | Start states of M08, M09 and M11 by configure replace: removal of trunk settings, of whole L2/L3 port-channels with their `channel-group` lines, and description changes | 2.1, 2.3 | Expected | S-CFGREPLACE; G44 replays the paste files, G45 replays the solutions | console paste `labs/<module>/start-state/<NODE>.paste.txt` |
| F120 | `default-information originate` without `always` stops advertising the default when the router loses its own static default (M14 start state: no OSPF default in HQ and Branch-1); the DHCP client on BR2-R1 installs a default with AD 254 | 3.1, 3.2.a | Expected | S-OSPFDEF, S-DHCPAD | M14 task 1 asks the student to read the tables; if the DHCP default does not appear, Branch-2 also loses the Internet in the start state (README note in the fix loop) |
| F121 | Floating static failover on IOL by `shutdown` of the primary next-hop interface (BR2-R1 Ethernet0/1, M14 task 5): the static via ISP2 and the DHCP default leave the table, the AD 200 route enters | 3.2.d | Expected | S-OSPFDEF (route selection by AD); coverage matrix note: IOL ignores CML link state, so the test uses `shutdown` | if the DHCP default stays after the shutdown, read it as the lower-AD route and compare with the floating one |
| F122 | Show commands and messages of the Domain 3 modules: `show ip route` / `static` / `ospf` / `<address>`, `show ipv6 route static`, `show running-config \| include route`, `show ip protocols`, `show ip ospf` / `interface <if>` / `interface brief` / `neighbor`, `show ipv6 ospf` / `interface brief` / `neighbor`, `show standby` / `brief` / `<if>`, `show vrrp` / `brief`, `%HSRP-5-STATECHANGE` | 3.1-3.4 | Expected | S-OSPFDEF, S-HSRP, S-VRRP and the IOS XE 17.x command references (formats documented, not captured); 15 Domain 3 module checks PASS on their SAMPLE output (G45) | a check that misreads real output is a regex fix in the fix loop (like R23) |
| F123 | Start states of M14, M15 and M16 by configure replace: removal of every static route, of both OSPF processes with all OSPF interface commands, and of HSRP, VRRP and `fhrp version vrrp v3` | 3.2, 3.3, 3.4 | Expected | S-CFGREPLACE; G44 replays the paste files, G45 replays the solutions | console paste `labs/<module>/start-state/<NODE>.paste.txt` |
| F124 | Start state of M20 by configure replace: removal of the IKEv2 and IPsec objects, of Tunnel0 and of the static routes out of Tunnel0 (D-198); IOS drops a static route with its exit interface | 4.5 | Expected | S-CFGREPLACE, S-VTI | console paste `labs/M20-ipsec-vpn/start-state/<NODE>.paste.txt` on SOHO1 (its SSH path is the tunnel) |
| F125 | `aaa new-model` removes `login local` from the lines (D-199); M17 start state by configure replace removes AAA and puts `login local` back on the lines | 4.1 | Expected (TAC 200173 shows the removal on IOS; IOL not yet seen) | S-AAALOCAL, S-CFGREPLACE | type `no login local` under the lines after `aaa new-model` if the line stays; console paste for the start state |
| F126 | Show commands and messages of the Domain 4 modules: `show running-config \| include <word>`, `show tacacs`, `show aaa servers`, `show users`, `dir unix:`, `copy running-config scp:` / `sftp:`, `show ip nat statistics` / `translations`, `clear ip nat translation *`, `show crypto ikev2 sa`, `show crypto ipsec sa`, `show interfaces Tunnel0`, `show access-lists` / `show ip access-lists`, `show ip interface <if>`, `show ip dhcp snooping`, `show ip arp inspection vlan` / `statistics`, `show ipv6 nd raguard policy`, `show storm-control`, `show port-security`, `show interfaces status err-disabled`; `%SEC-6-IPACCESSLOGP`, `%SW_DAI-4-DHCP_SNOOPING_DENY`, `%PM-4-ERR_DISABLE` | 4.1-4.7.e | Expected | S-TACACS, S-RADIUS, S-SCP, S-VTI, S-ACL, S-DHCPSNOOP, S-DAI, S-FHS, S-STORM, S-PORTSEC | every output in the module documents is labelled SAMPLE; report the real lines in the fix loop |
| F127 | SCP from OpenSSH 9.6 on ANSIBLE1 to the IOS SCP server with `scp -O` (classic protocol), and `copy running-config sftp:` from IOL to SFTP1 | 4.2 | Expected | S-SCP, S-SCPOPENSSH | SCP in both directions only; the SFTP backup becomes a reading exercise |
| F128 | ROGUE1 tests of M22 with BusyBox: `udhcpc`, `arping -U -s` (gratuitous ARP for the gateway), and a Linux neighbour entry overwritten by it | 4.7.a, 4.7.b | Expected | F85 | DAI drop log and counters as SAMPLE output when the applet is missing |
| F129 | Show commands and messages of the Domain 5 modules: `show snmp` (`%SNMP agent not enabled` without SNMP), `show snmp user` / `group` / `community`, `show running-config \| include ^snmp-server` / `^logging`, `show logging`, `send log <0-7> <text>` (`%SYS-<n>-USERLOG_<level>`), `show interfaces description`, `show ip ssh`; `%SEC-6-IPACCESSLOGS` for a poll that ACL 20 denies | 5.3, 5.4, 5.6 | Expected | S-SNMPSEC, S-SNMP9K, S-SNMPCOMM, S-SNMPUSER, S-SHOWSNMP, S-SENDLOG, S-SSHTAC | every output in the module documents is labelled SAMPLE; report the real lines in the fix loop |
| F130 | IOS hides some lines from `show running-config`: SNMPv3 users (stored in the private configuration) and default values such as `logging trap informational` and `logging facility local7`; `configure replace` therefore cannot remove the user, and the archive comparison of module_start/module_verify can list these lines | 5.4, 5.6 | Expected (the SNMPv3 user rule is documented by Cisco; the default values are the usual IOS behaviour) | S-SNMPUSER, S-CFGREPLACE | module checks read `show snmp user` and `show logging` for these values; the comparison stays WARN only (R32) |
| F131 | Ansible ad-hoc commands and `playbooks/collect_show.yml` with cisco.ios 11.7.1 over network_cli and libssh: `ios_command`, `ios_facts`, `ios_config` with `backup`, check mode (`--check` lists the commands, sends nothing) and idempotent lines (`changed: false`) | 5.5 | Expected (sandbox dry run against a simulated IOS command line with ansible-core 2.22.1 and ansible-pylibssh 1.4.0, D-207) | S-IOSCOLL | the same commands over paramiko (`ansible_network_cli_ssh_type: paramiko`, F81) |
| F132 | Net-SNMP on NMS1 (Debian trixie build): SNMPv2c and SNMPv3 authPriv SHA/AES polls of IOL agents with numeric OIDs; MIB names fail because Debian disables MIB loading (`mibs :`), the image's `/mibs` loads only with `-M +/mibs -m ALL` | 5.4 | Expected (client side checked in the sandbox with Net-SNMP 5.9.4 and the NMS1 `snmp.conf`) | S-NETTOOLS | poll from ANSIBLE1 after adding it to ACL 20 by hand (not part of golden) |
| F133 | Trap capture on NMS1 with `tshark` (the image ships tshark with termshark) and the `config` trap (ciscoConfigManEvent 1.3.6.1.4.1.9.9.43.2.0.1) when CORE1 leaves configuration mode | 5.4 | Expected | S-NETTOOLS, S-SNMPCR | CML packet capture on the ACC3-NMS1 link (F74) |
| F134 | Console paste of the capstone's given files (`labs/capstone/given/<NODE>.paste.txt`) on INET, ISP1, ISP2, SOHO1 (IOL) and WLC1 (Catalyst 9800-CL) in privileged EXEC mode: base to golden in golden order, with `no` lines for the top-level base lines golden lacks | capstone | Expected | G46 replays every paste on the base configuration (simulation, not a device); F109 (negated lines on IOL), F108 (9800-CL configuration) | put `labs/golden/<NODE>.cfg` into the node's configuration in CML before its first start, so the node boots golden; WLC1 stays best effort (wireless beta, spec §5) |
| F135 | Capstone OSPF order: `router ospf 1` and `ipv6 router ospf 1` with `router-id` before the interfaces, `ip ospf 1 area 0` and `ipv6 ospf 1 area 0` on the interfaces, then `passive-interface <name>` once the interface exists | 3.3.a, 3.3.d | Expected | S-OSPF ("Enabling OSPF" creates the process first; router ID rules; from IOS XE 17.13.1a a new router ID applies at once) | `clear ip ospf process` and `clear ipv6 ospf process` when `show ip ospf` shows another router ID |
| F136 | Capstone score in module_verify: the filter `lab_score` (`ansible/playbooks/filter_plugins/labstate.py`) turns the 366 check results into item, phase and total points (a best-effort WARN of a device that answered is not counted) and prints `CAPSTONE-SCORE <n>/100 (pass mark 80): PASS` or `FAIL` as the verdict | capstone | Expected (G46 runs the filter in the sandbox on 8 result sets; `module_verify.yml -e module=CAP` ran end to end in the sandbox with ansible-core 2.22.1 and no device reachable: `CAPSTONE-SCORE 0/100 (pass mark 80): FAIL`; the run against the lab waits for the CML test) | D-214, G46 | add up the PASS lines of each item by hand with the README scorecard |

## Tickets (tickets/Txx, S4-1)

Tickets T04, T06, T08, T09, T11, T12, T14, T17, T18 and T19 change features classified above (addressing, trunks,
DHCP relay, CDP, LLDP, static routes, OSPF timers, HSRP); T02 is a SAMPLE reading exercise (F24, F54). The rows
below cover what the tickets add.

| ID | Feature | Leaf IDs | Status | Source | Fallback |
| --- | --- | --- | --- | --- | --- |
| F137 | Ticket inject and restore from ANSIBLE1: `cisco.ios.ios_config` lines under their parents (`match: none`, nothing saved), trigger steps with `cisco.ios.ios_command` (exec commands with a prompt answer such as `clear ip ospf process`, configuration blocks such as an interface `shutdown`/`no shutdown`, waits), restore by `configure replace` through `module_start.yml -e module=golden` | tickets | Expected (sandbox dry run with ansible-core 2.22.1 and no device: `ticket_inject.yml` and `ticket_restore.yml` ran end to end, reported FAIL per unreachable node and kept the ticket in the state file) | S-IOSCOLL, D-218 | type the console steps of `tickets/<ticket>/inject.cfg` and `restore.cfg` |
| F138 | OSPF MTU mismatch (T01, `ip mtu 1400` on one end): the neighbour on the smaller-MTU side stays in EXSTART, the other side in EXCHANGE, because the Database Description packets of the larger side are dropped; OSPFv3 follows the IPv6 MTU and stays FULL | 1.1, 3.3.a | Expected | S-OSPFMTU | read the SAMPLE `show ip ospf neighbor` of the solution |
| F139 | RA prefix option without the autonomous flag (T05, `ipv6 nd prefix <prefix> 2592000 604800 no-autoconfig` on both gateways): SLAAC hosts form no address from the prefix after a link restart; `show ipv6 interface <if> prefix` lists the prefix and its flags | 1.4 | Expected (command and flag: S-NDPREFIX; host side: RFC 4862 autonomous flag; the `prefix` output format is SAMPLE) | S-NDPREFIX, S-SLAAC | read the RA flags with `tcpdump` on V6HOST1 (F84) |
| F140 | Native VLAN mismatch messages on IOL-L2 (T16): `%CDP-4-NATIVE_VLAN_MISMATCH` on both ends, `%SPANTREE-2-RECV_PVID_ERR` and the port VLAN ID inconsistent block on the receiving end, `show spanning-tree inconsistentports` | 2.1.b, 2.3 | Expected (message names from S-PVID; the exact IOL-L2 text is unproven) | S-PVID, S-CDPNATIVE | compare `show interfaces trunk` on both ends |
| F141 | BPDU guard err-disable caused by a Linux bridge with kernel STP on ROGUE1 (T15: `ip link add name br0 type bridge`, eth0 as a bridge port, `stp_state` 1), errdisable recovery after 300 s, `%SPANTREE-2-BLOCK_BPDUGUARD` and `%PM-4-ERR_DISABLE` | 2.5.d, 5.6 | Expected (the Alpine image's `ip` must create bridges; S-ERRDIS shows the messages with the Catalyst 6500 `-SP` infix) | S-ERRDIS, S-LINUXBR, F85 | read the SAMPLE output of the solution; restore with `ip link del br0` at the console |
| F142 | IOS DHCP client on BR2-R1 Ethernet0/1 after ISP2 excludes its pool range and clears the binding (T10): no address after the interface restarts; the address returns once the exclusion is gone; `show dhcp lease` | 1.7 | Expected | S-DHCP, F11 | static 192.0.2.10/29 on BR2-R1 (F11 fallback) and the SAMPLE output of the solution |
| F143 | Duplicate IPv4 address on the server VLAN (T13, vm2 in an HV1 network namespace takes WEB1's 10.10.50.80): the ARP entry on DCSW1 changes between the two MAC addresses; `show ip arp <ip>`, `clear ip arp <ip>` | 2.4, 1.3 | Expected | S-ARP, F82 | read the SAMPLE output of the solution |
| F144 | Ticket host steps: over SSH from ANSIBLE1 with `sudo -S` on the Ubuntu servers (DNS1, DNS2, HV1), at the console on the Alpine and Tiny Core hosts (IOT1, PC3, ROGUE1) while the playbook pauses | tickets | Expected (sandbox dry run of the SSH path: connection refused without hosts, reported per node) | S-SUDO, F81 | type the host steps of `inject.cfg` and `restore.cfg` at the console |
| F145 | Zone change on DNS1 (T20: record edit with `sed`, serial increment, `rndc reload`) and transfer to DNS2 (`rndc refresh`, `rndc retransfer`) | 4.4 | Expected (G41 checks the zone files with `named-checkzone` in the sandbox; `rndc` against the running servers is unproven) | S-BIND, F78 | restart `named` on DNS2 to force the transfer |

## Sources

Ids starting with `cml-` are listed with URL and retrieval date under `sources` in `inventory/lab.yml`. The others:

| ID | Document |
| --- | --- |
| S-TESTAAA | Cisco TAC document 200467, Troubleshoot TACACS Authentication Issue, https://www.cisco.com/c/en/us/support/docs/security-vpn/terminal-access-controller-access-control-system-tacacs-/200467-Troubleshoot-TACACS-Authentication-Issue.html |
| S-SENDLOG | Cisco Community, Send custom message to syslog, https://community.cisco.com/t5/network-management/send-custom-message-to-syslog/m-p/1315739 |
| S-LINKBUNDLE | Carrier Ethernet Configuration Guide (Cisco IOS): IEEE 802.3ad link bundling, https://www.cisco.com/en/US/docs/ios/cether/configuration/guide/ce_lnkbndl.html (no IOS XE 17 page was found; the design does not depend on F90) |
| S-NAT | IP Addressing Configuration Guide, IOS XE 17.x: Configuring NAT for IP address conservation, https://www.cisco.com/c/en/us/td/docs/routers/ios/config/17-x/ip-addressing/b-ip-addressing/m_iadnat-addr-consv-xe.html |
| S-OSPF | IP Routing: OSPF Configuration Guide, IOS XE 17, https://cisco.com/c/en/us/td/docs/ios-xml/ios/iproute_ospf/configuration/xe-17/iro-xe-17-book/iro-cfg.html; chapter "Configuring OSPF" of the IP Routing Configuration Guide, IOS XE 17.x (process before the interfaces, router ID selection, router ID change from 17.13.1a), https://www.cisco.com/c/en/us/td/docs/routers/ios/config/17-x/ip-routing/b-ip-routing/m_iro-cfg-0.html (retrieved 2026-12-18) |
| S-OSPFV3 | IP Routing Configuration Guide, IOS XE 17.x: OSPFv3, https://www.cisco.com/c/en/us/td/docs/routers/ios/config/17-x/ip-routing/b-ip-routing/m_ip6-route-ospfv3-xe.html |
| S-STATIC | IP Routing Configuration Guide, IOS XE 17.x (static routes chapter of the same book as S-OSPFV3) |
| S-VRRPV3 | Network Services Configuration Guide, IOS XE 17.x: FHRP VRRPv3, https://www.cisco.com/c/en/us/td/docs/routers/ios/config/17-x/ntw-servs/b-network-services/m_fhrp-vrrpv3-xe.html |
| S-HSRP6 | Network Services Configuration Guide, IOS XE 17.x: HSRP for IPv6, https://www.cisco.com/c/en/us/td/docs/routers/ios/config/17-x/ntw-servs/b-network-services/m_ip6-fhrp-hsrp-xe.html |
| S-DHCP | IP Addressing Configuration Guide, IOS XE 17.x: DHCP server, https://www.cisco.com/c/en/us/td/docs/routers/ios/config/17-x/ip-addressing/b-ip-addressing/m_config-dhcp-server-xe.html |
| S-RELAY | DHCP relay agent, IOS XE, https://www.cisco.com/c/en/us/td/docs/ios-xml/ios/ipaddr_dhcp/configuration/xe-16/dhcp-xe-16-book/dhcp-relay-agent-xe.html |
| S-IPV6 | IP Addressing Configuration Guide, IOS XE 17.x (IPv6 addressing chapter of the S-NAT book) |
| S-ACL | Security Configuration Guide, IOS XE 17.x (IP access lists) |
| S-VTI | Security and VPN Configuration Guide, IOS XE 17.x: IPsec virtual tunnel interfaces, https://www.cisco.com/c/en/us/td/docs/routers/ios/config/17-x/sec-vpn/b-security-vpn/m_sec-ipsec-virt-tunnl-0.html |
| S-TACACS | Security and VPN Configuration Guide, IOS XE 17.x: TACACS+, https://www.cisco.com/c/en/us/td/docs/routers/ios/config/17-x/sec-vpn/b-security-vpn/m_sec-cfg-tacacs-0.html |
| S-RADIUS | Catalyst 9300 Security Configuration Guide, IOS XE 17.17: RADIUS (same guide family as S-DAI) |
| S-SSH, S-SSHALG | Security and VPN Configuration Guide, IOS XE 17.x: Secure Shell algorithms, https://www.cisco.com/c/en/us/td/docs/routers/ios/config/17-x/sec-vpn/b-security-vpn/m_sec-secure-shell-algorithm-ccc.html |
| S-SCP | Security and VPN Configuration Guide, IOS XE 17.x: Secure Copy (same book as S-SSH) |
| S-SNMP, S-SYSLOG | Network Management Configuration Guide, IOS XE 17.x (SNMP and system message logging) |
| S-CFGREPLACE | System Management Configuration Guide, IOS XE 17.x: Configuration replace and rollback, https://www.cisco.com/c/en/us/td/docs/routers/ios/config/17-x/syst-mgmt/b-system-management/m_cm-config-rollback-0.html |
| S-ETHERCHANNEL, S-STP, S-PORTSEC, S-VOICE, S-STORM | Catalyst 9300 Layer 2 Configuration Guide, IOS XE 17.17, https://www.cisco.com/c/en/us/td/docs/switches/lan/catalyst9300/software/release/17-17/configuration_guide/lyr2/b_1717_lyr2_9300_cg.pdf (Catalyst syntax; IOL-L2 support is what Stage 2 proves) |
| S-DAI, S-DHCPSNOOP | Catalyst 9300 Security Configuration Guide, IOS XE 17.17: Dynamic ARP inspection and DHCP snooping |
| S-FHS | Catalyst 9300 IPv6 First Hop Security (RA guard), IOS XE 17.15 |
| S-9800 | Catalyst 9800-CL in CML 2.11 (cml-9800) and the Catalyst 9800 configuration guides |
| S-9800BP | Cisco Catalyst 9800 Series Configuration Best Practices, section "Spanning Tree Protocol (STP) setting on uplink ports", https://www.cisco.com/c/en/us/products/collateral/wireless/catalyst-9800-series-wireless-controllers/guide-c07-743627.html (the controller acts as an L2 host; enable PortFast or PortFast trunk on the switch) |
| S-OSPFDEF | Cisco TAC document 13692-21 "How Does OSPF Generate Default Routes?" (`default-information originate` needs a default in the table unless `always`), https://www.cisco.com/c/en/us/support/docs/ip/open-shortest-path-first-ospf/13692-21.html (retrieved 2026-12-15) |
| S-DHCPAD | Cisco TAC document 221891 "Configure Administrative Distance for DHCP Default Route" (the default learned by `ip address dhcp` has AD 254), https://www.cisco.com/c/en/us/support/docs/routers/sd-wan/221891-configure-administrative-distance-for-dh.html (retrieved 2026-12-15) |
| S-VRRP | Cisco IOS First Hop Redundancy Protocols configuration guide, "VRRPv3 Protocol Support" (`fhrp version vrrp v3`, address-family groups, preemption on by default), https://cisco.com/en/US/docs/ios-xml/ios/ipapp_fhrp/configuration/15-s/fhrp-vrrpv3.html (retrieved 2026-12-15); virtual MAC 00-00-5E-00-01/02-{VRID}: RFC 5798 |
| S-HSRP | Cisco IOS XE First Hop Redundancy Protocols configuration guide, "Configuring HSRP" (HSRP version 2 virtual MAC range 0000.0C9F.F000 to 0000.0C9F.FFFF, group number in the last 12 bits), https://www.cisco.com/en/US/docs/ios-xml/ios/ipapp_fhrp/configuration/15-0s/fhp-hsrp.html (retrieved 2026-12-15) |
| S-AAALOCAL | Cisco TAC document 200173 "Verify AAA behaviour when login local" (`aaa new-model` removes `login local` from the VTY lines), https://www.cisco.com/c/en/us/support/docs/ios-nx-os-software/authentication-authorization-accounting-aaa/200173-Verify-AAA-behaviour-when-login-local.html |
| S-SNMPSEC | Cisco TAC document 20370 "Secure Simple Network Management Protocol" (`show snmp user` / `group` / `show snmp` formats, `%SEC-6-IPACCESSLOGS` for an SNMP ACL deny), https://www.cisco.com/c/en/us/support/docs/ip/simple-network-management-protocol-snmp/20370-snmpsecurity-20370.html (retrieved 2026-12-15) |
| S-SNMP9K | Cisco TAC document 224891 "Configure SNMPv2c/v3 on Catalyst 9000 Series Switches" (`Privacy Protocol: AES128`, `show snmp community`), https://www.cisco.com/c/en/us/support/docs/switches/catalyst-9500-series-switches/224891-configure-snmpv2c-v3-on-catalyst-9000.html (retrieved 2026-12-15) |
| S-SNMPCOMM | Cisco TAC document 7282-12 "Configure SNMP Community Strings" (`%SNMP agent not enabled`), https://www.cisco.com/c/en/us/support/docs/ip/simple-network-management-protocol-snmp/7282-12.html (retrieved 2026-12-15) |
| S-SNMPUSER | Cisco IOS Network Management Command Reference, `snmp-server user` (authPriv and authNoPriv users are not shown by `show running-config`; `show snmp user` shows them) and `snmp-server host` (default UDP port 162), https://www3-realm.cisco.com/en/US/docs/ios/netmgmt/command/reference/nm_20.html (retrieved 2026-12-15) |
| S-SHOWSNMP | Cisco IOS Configuration Fundamentals Command Reference 12.2, `show snmp` (`SNMP logging: enabled`, `Logging to <host>.162 ...`), https://www3-realm.cisco.com/en/US/docs/ios/12_2/configfun/command/reference/frf014.html (retrieved 2026-12-15) |
| S-SNMPCR | CISCO-CONFIG-MAN-MIB ciscoConfigManEvent 1.3.6.1.4.1.9.9.43.2.0.1 and CISCO-SYSLOG-MIB clogMessageGenerated 1.3.6.1.4.1.9.9.41.2.0.1, resolved with `snmptranslate` from the MIB collection of the Net-Tools image (S-NETTOOLS) in the sandbox |
| S-SSHTAC | Cisco TAC document 4145 "Configure SSH on Routers and Switches" (`show ip ssh`: `SSH Enabled - version 2.0`, `Authentication timeout ... Authentication retries`), https://www.cisco.com/c/en/us/support/docs/security-vpn/secure-shell-ssh/4145-ssh.html (retrieved 2026-12-15) |
| S-NETTOOLS | CiscoLearning/cml-docker-containers, `containers/net-tools/Dockerfile` and `motd` at commit bbc330a5fea6560798d76b264696824c4e37cb49 (Debian trixie-slim, `snmp`, `termshark`, MIBs in `/mibs`, no `snmptrapd`), https://github.com/CiscoLearning/cml-docker-containers/tree/bbc330a5fea6560798d76b264696824c4e37cb49/containers/net-tools (retrieved 2026-12-15) |
| S-IOSCOLL | cisco.ios collection 11.7.1 (bundled by ansible 15.1.0): `ansible-doc` of `ios_command`, `ios_facts`, `ios_config` and the module code read in the sandbox; https://docs.ansible.com/ansible/latest/collections/cisco/ios/ (retrieved 2026-12-15) |
| S-SYSLOGRFC | RFC 5424 "The Syslog Protocol" (severities 0-7, facility codes local0-local7 = 16-23, PRI = facility x 8 + severity), https://www.rfc-editor.org/rfc/rfc5424 |
| S-OSPFMTU | Cisco TAC document 13684 "Why Are OSPF Neighbors Stuck in Exstart/Exchange State?" (MTU mismatch: the smaller-MTU side stays in EXSTART, the larger in EXCHANGE), https://www.cisco.com/c/en/us/support/docs/ip/open-shortest-path-first-ospf/13684-12.html (retrieved 2026-12-19) |
| S-NDPREFIX | Cisco IOS IPv6 Command Reference, `ipv6 nd prefix` (`no-autoconfig`: the prefix is not used for autoconfiguration), https://www3-realm.cisco.com/en/US/docs/ios-xml/ios/ipv6/command/ipv6-i3.html (retrieved 2026-12-19) |
| S-SLAAC | RFC 4862 "IPv6 Stateless Address Autoconfiguration" (a prefix option without the autonomous flag forms no address), https://www.rfc-editor.org/rfc/rfc4862 |
| S-PVID | Cisco TAC document 24063 "Spanning Tree PVID- and Type-Inconsistencies" (both VLANs blocked on the receiving port, `show spanning-tree inconsistentports`), https://www.cisco.com/c/en/us/support/docs/lan-switching/spanning-tree-protocol/24063-pvid-inconsistency-24063.html; IOS message text (`%SPANTREE-2-RECV_PVID_ERR`, `%SPANTREE-2-BLOCK_PVID_LOCAL`) in Cisco Community thread 677863, https://community.cisco.com/t5/switching/need-urgent-help/m-p/677863 (retrieved 2026-12-19) |
| S-CDPNATIVE | Cisco Community document "Frequent %CDP-4-NVLANMISMATCH or %CDP-4-NATIVE_VLAN_MISMATCH" (cause: different native VLANs on the two ends; fix: the same `switchport trunk native vlan`), https://community.cisco.com/t5/networking-documents/frequent-cdp-4-nvlanmismatch-or-cdp-4-native-vlan-mismatch/ta-p/3130899 (retrieved 2026-12-19) |
| S-ERRDIS | Cisco TAC document 69980 "Errdisable Port State Recovery on the Cisco IOS Platforms" (BPDU guard messages, recovery disabled by default, 300 s interval once enabled, `show interfaces status err-disabled`, `show errdisable recovery`), https://www.cisco.com/c/en/us/support/docs/lan-switching/spanning-tree-protocol/69980-errdisable-recovery.html (retrieved 2026-12-19) |
| S-LINUXBR | Linux kernel documentation "Ethernet Bridging" (spanning tree on when the STP state is above 0, kernel STP when no user-space helper answers; the sysfs interface is deprecated but kept), https://docs.kernel.org/networking/bridge.html (retrieved 2026-12-19) |
| S-ARP | RFC 826 "An Ethernet Address Resolution Protocol" (a received ARP packet updates the sender's entry), https://www.rfc-editor.org/rfc/rfc826 |
| S-SUDO | sudo manual, option `-S` (read the password from standard input), https://www.sudo.ws/docs/man/sudo.man/ |
| S-BIND | BIND 9 Administrator Reference Manual, `rndc reload`, `rndc refresh`, `rndc retransfer` and NOTIFY, https://bind9.readthedocs.io/en/stable/ |

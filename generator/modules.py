"""Practice-module documents (S3-1 onwards, spec §7 and 01_STAGE_BRIEFS Stage 3).

Every module of the registry (`inventory/lab.yml` `modules:`) that has a template directory
`generator/templates/labs/modules/<ID>/` gets three generated files in `labs/<dir>/`:

- README.md: leaf IDs, devices, topology excerpt, start state, numbered work orders, success criteria;
- verify.md: verification commands with the key lines of expected output (SAMPLE until captured
  from a device) and the automated module checks of the inventory (`modules[].checks`);
- solution.md: the exact commands in order, each preceded by a one-line reason (`! ...`).

The templates get a `ModuleContext` (`c`) whose helpers read the inventory and the generated golden and
start-state configurations, so every name, interface and address in a module comes from the same
source as the configs. Gate G45 (generator/validate.py) checks the rendered files: references, command
prompts against the device configs, SAMPLE labels, the module checks against their SAMPLE output and,
by replaying every `ios` block, that the solution turns the start state back into golden.
"""
from __future__ import annotations

import ipaddress
import re

import golden
import startstates

DOCS = ("README.md", "verify.md", "solution.md")
TEMPLATE_DIR = "labs/modules"


# Syslog severity keywords of IOS `logging trap` / `logging buffered`, index = severity number (RFC 5424) (S3-5).
SEVERITIES = ["emergencies", "alerts", "critical", "errors", "warnings", "notifications", "informational", "debugging"]


# One-line reasons for configuration lines the solutions take from the golden configs (first match wins).
# {0}, {1}, ... are the regex groups. Modules add rules here instead of hand-writing the same reason twice.
WHY = [
    (r"^ip dhcp excluded-address (\S+) (\S+)$", "Never lease {0} to {1} (reserved for static addresses or for the other server's scope)"),
    (r"^ip dhcp pool (\S+)$", "Create the pool {0}"),
    (r"^network (\S+) (\S+)$", "Lease addresses of {0} mask {1}; the relay's giaddr (or the receiving interface) selects this pool"),
    (r"^default-router (\S+)$", "Default gateway option: the FHRP virtual address {0}"),
    (r"^dns-server (.+)$", "DNS servers option: {0}"),
    (r"^domain-name (\S+)$", "DNS suffix option {0}"),
    (r"^option 43 hex (\S+)$", "Option 43 (type f1, length 04, then WLC1's address in hex): AP discovery of the controller"),
    (r"^lease (\d+)$", "Lease time {0} day(s)"),
    (r"^ip helper-address (10\.0\.0\.\d+)$", "Relay DHCP broadcasts as unicast to the IOS DHCP server on EDGE1 ({0}, Loopback0)"),
    (r"^ip helper-address (\S+)$", "Relay DHCP broadcasts as unicast to the external server DHCP-EXT1 ({0})"),
    (r"^ip dhcp relay information trusted$", "Accept requests that carry the option 82 the access switches insert (DHCP snooping) instead of dropping them"),
    (r"^ip address dhcp$", "Lease the provider address from ISP2 (DHCP client); the lease also installs a default route with AD 254"),
    # S3-2 Domain 2 (interfaces, trunks, SVIs, port-channels, edge ports, STP)
    (r"^interface (Port-channel\d+)$", "Enter {0} (created by this command or by the first channel-group of its members)"),
    (r"^interface (Vlan\d+)$", "Create or enter the SVI {0}: the routed interface of the VLAN on this switch"),
    (r"^interface (\S+)$", "Enter {0}"),
    (r"^description (IPsec .+)$", "Description '{0}': documents the far end of the tunnel"),
    (r"^description (.+)$", "Description '{0}': documentation on the device; on a cabled port it names the neighbour CDP and LLDP report (M11)"),
    (r"^switchport trunk encapsulation dot1q$", "802.1Q tagging (IOL-L2 also offers ISL, so the encapsulation must be set before trunk mode)"),
    (r"^switchport mode trunk$", "Static trunk: carry several VLANs tagged on this link"),
    (r"^switchport trunk native vlan (\d+)$", "Native (untagged) VLAN {0}, an unused VLAN, the same on both ends (a mismatch leaks frames between VLANs)"),
    (r"^switchport trunk allowed vlan (\S+)$", "Carry only VLANs {0}: prune what the far side does not need"),
    (r"^switchport nonegotiate$", "No DTP frames: the trunk is static on both ends"),
    (r"^switchport mode access$", "Access port: one untagged data VLAN, never a trunk"),
    (r"^switchport access vlan (\d+)$", "Data VLAN {0} for the endpoint"),
    (r"^switchport voice vlan (\d+)$", "Voice VLAN {0}: the phone tags its own traffic (learned through CDP/LLDP-MED), the PC behind it stays untagged in the access VLAN"),
    (r"^switchport port-security maximum (\d+)$", "Allow at most {0} MAC address(es) on the port (M22)"),
    (r"^switchport port-security violation (\S+)$", "Port-security violation mode {0} (M22)"),
    (r"^switchport port-security mac-address sticky$", "Learn the endpoint MAC into the running configuration (sticky, M22)"),
    (r"^switchport port-security$", "Enable port security on the port (M22)"),
    (r"^storm-control broadcast level (\S+)$", "Broadcast storm control at {0} % of the link (M22)"),
    (r"^storm-control action trap$", "Send an SNMP trap when storm control acts (M22)"),
    (r"^spanning-tree portfast$", "PortFast: an edge port goes straight to forwarding (no 30 s wait for the DHCP client)"),
    (r"^spanning-tree portfast trunk$", "PortFast on a trunk to a host that does not run STP (appliance, AP or hypervisor)"),
    (r"^spanning-tree bpduguard enable$", "BPDU guard: err-disable the edge port if a switch appears behind it"),
    (r"^spanning-tree guard root$", "Root guard: an access switch behind this downlink may never become root (port goes root-inconsistent)"),
    (r"^spanning-tree guard loop$", "Loop guard: a non-designated port that stops receiving BPDUs goes loop-inconsistent instead of forwarding"),
    (r"^spanning-tree vlan (\S+) priority (24576)$", "Bridge priority {1} in VLANs {0}: this switch is the root bridge there (the same VLANs as its FHRP active role)"),
    (r"^spanning-tree vlan (\S+) priority (28672)$", "Bridge priority {1} in VLANs {0}: secondary root, takes over if the primary fails"),
    (r"^ip dhcp snooping trust$", "DHCP snooping: trust the uplink toward the DHCP relay (M22)"),
    (r"^ip dhcp snooping limit rate (\d+)$", "DHCP snooping: at most {0} DHCP packets per second from the endpoint (M22)"),
    (r"^ip arp inspection trust$", "Dynamic ARP inspection: trust the uplink (M22)"),
    (r"^ipv6 nd raguard attach-policy (\S+)$", "RA guard policy {0} (M22)"),
    (r"^channel-group (\d+) mode active$", "Bundle into Port-channel{0} with LACP active (sends LACPDUs; active-active or active-passive bundles)"),
    (r"^channel-group (\d+) mode passive$", "Bundle into Port-channel{0} with LACP passive (answers LACPDUs only; the partner must be active)"),
    (r"^no switchport$", "Routed (L3) port: no VLAN membership, the interface takes an IP address"),
    (r"^no ip address$", "The member carries no address: the address lives on the port-channel"),
    (r"^ip address (\S+) (255\.255\.255\.25[24])$", "Point-to-point address {0} mask {1} (design/ip-plan.csv)"),
    (r"^ip address (\S+) (\S+)$", "Interface address {0} mask {1} (design/ip-plan.csv)"),
    (r"^ipv6 address (\S+)$", "IPv6 address {0} (design/ip-plan.csv)"),
    (r"^ip ospf (\d+) area (\d+)$", "Run OSPFv2 process {0} on this interface, area {1}"),
    (r"^ipv6 ospf (\d+) area (\d+)$", "Run OSPFv3 process {0} on this interface, area {1}"),
    (r"^ip ospf network point-to-point$", "OSPFv2 point-to-point network: no DR/BDR election on a two-router link"),
    (r"^ipv6 ospf network point-to-point$", "OSPFv3 point-to-point network: no DR/BDR election on a two-router link"),
    (r"^router ospf (\d+)$", "Enter OSPFv2 process {0}"),
    (r"^passive-interface (\S+)$", "Advertise the subnet of {0} but send no OSPF hellos to the hosts there"),
    # S3-3 Domain 3 (OSPF, FHRP; static routes take their reason from the inventory, ModuleContext.why)
    (r"^ipv6 router ospf (\d+)$", "Enter OSPFv3 process {0} (IPv6 unicast routing is already on)"),
    (r"^router-id (\S+)$", "Router ID {0} (Loopback0): set by hand so it never changes with interface addresses (3.3.d)"),
    (r"^default-information originate metric (\d+) metric-type 2$", "Advertise this router's static default into OSPF as an external type 2 route, metric {0} (only while a default route is in the routing table)"),
    (r"^default-information originate$", "Advertise this router's static IPv6 default into OSPFv3 (only while it is in the routing table)"),
    (r"^ip ospf priority 0$", "OSPFv2 priority 0: never DR or BDR on this broadcast segment (3.3.c)"),
    (r"^ip ospf priority (\d+)$", "OSPFv2 priority {0}: the highest priority on the segment wins the DR election, the next one is BDR (3.3.c)"),
    (r"^ipv6 ospf priority 0$", "OSPFv3 priority 0: never DR or BDR on this broadcast segment (3.3.c)"),
    (r"^ipv6 ospf priority (\d+)$", "OSPFv3 priority {0}: the same DR/BDR order as OSPFv2 (3.3.c)"),
    (r"^fhrp version vrrp v3$", "VRRP version 3 (IPv4 and IPv6 address families); must come before any vrrp group"),
    (r"^vrrp (\d+) address-family ipv4$", "VRRPv3 group {0} for IPv4"),
    (r"^vrrp (\d+) address-family ipv6$", "VRRPv3 group {0} for IPv6"),
    (r"^address (\S+) primary$", "Virtual address {0}: the gateway the hosts use (the same on both routers)"),
    (r"^priority (\d+)$", "VRRP priority {0} (default 100; the higher priority becomes master, preemption is on by default)"),
    (r"^exit-vrrp$", "Leave the VRRP group"),
    (r"^standby (\d+) ipv6 (\S+)$", "HSRP IPv6 group {0}: virtual link-local gateway {1} (hosts learn it from the router advertisements)"),
    (r"^standby version 2$", "HSRP version 2 (group numbers above 255, IPv6 groups)"),
    (r"^standby (\d+) ip (\S+)$", "HSRP group {0}: virtual gateway {1} the hosts use"),
    (r"^standby (\d+) priority (\d+)$", "HSRP priority {1} in group {0} (the higher priority becomes active)"),
    (r"^standby (\d+) preempt$", "HSRP group {0}: take the active role back after a recovery"),
    (r"^no shutdown$", "Enable the interface"),
    # S3-4 Domain 4 (D-200): AAA, SCP, NAT, IPsec, ACLs, Layer 2 security
    (r"^aaa new-model$", "Enable AAA: logins follow method lists from now on (IOS removes `login local` from the lines)"),
    (r"^tacacs server (\S+)$", "Define the TACACS+ server {0} (TCP 49, the whole payload encrypted)"),
    (r"^radius server (\S+)$", "Define the RADIUS server {0} (UDP, only the password encrypted)"),
    (r"^address ipv4 (\S+) auth-port (\d+) acct-port (\d+)$", "Its address {0}; authentication on UDP {1}, accounting on UDP {2}"),
    (r"^address ipv4 (\S+)$", "Its address {0}"),
    (r"^key (\S+)$", "Shared secret (lab-only) that the device and the server both hold"),
    (r"^aaa group server (?:tacacs\+|radius) (\S+)$", "Server group {0}: the method lists name the group, not the server"),
    (r"^server name (\S+)$", "Member {0}"),
    (r"^ip (tacacs|radius) source-interface (\S+)$", "Send {0} requests from {1}: the server knows this device by the address of {1}"),
    (r"^aaa authentication login default group (\S+) local$", "Logins on the VTY lines ask group {0} first; the local users only when no server answers"),
    (r"^aaa authentication login CONSOLE local$", "Method list CONSOLE: local users only, so the console works with every server down"),
    (r"^aaa authorization exec default group (\S+) local if-authenticated$", "Exec authorization from {0} (privilege level); without a server any authenticated user gets the shell"),
    (r"^aaa accounting exec default start-stop group (\S+)$", "Accounting: send a start and a stop record of every session to {0}"),
    (r"^aaa accounting commands 15 default start-stop group (\S+)$", "Accounting: record every privilege-15 command on {0} (TACACS+ only)"),
    (r"^ip scp server enable$", "SCP server: copy files to and from this device over SSH (needs AAA exec authorization)"),
    (r"^line (con 0|vty 0 4)$", "Enter line {0}"),
    (r"^login authentication (\S+)$", "Console logins use the method list {0}"),
    (r"^access-class (\d+) in$", "Accept SSH sessions only from the sources standard ACL {0} permits"),
    (r"^ip nat inside$", "NAT inside: the sources of packets that enter here are translated"),
    (r"^ip nat outside$", "NAT outside: translated packets leave here and their replies come back here"),
    (r"^ip access-list standard (NAT-INSIDE)$", "Named standard ACL {0}: the inside local sources NAT may translate"),
    (r"^ip nat inside source list (\S+) interface (\S+) overload$", "PAT: every source {0} permits shares the address of {1}, told apart by port (overload)"),
    (r"^ip nat inside source static (\S+) (\S+)$", "Static NAT: inside local {0} is always inside global {1} (published server, reachable from outside)"),
    (r"^remark (.+)$", "Remark (documentation inside the ACL): {0}"),
    (r"^permit (\d+\.\d+\.\d+\.\d+) (\d+\.\d+\.\d+\.\d+)$", "Match the sources {0} wildcard {1}"),
    (r"^access-list (\d+) remark (.+)$", "ACL {0} remark: {1}"),
    (r"^access-list (\d+) permit (\d+\.\d+\.\d+\.\d+) (\d+\.\d+\.\d+\.\d+)$", "Standard ACL {0}: permit the sources {1} wildcard {2}"),
    (r"^access-list (\d+) permit host (\S+)$", "Standard ACL {0}: permit the single source {1}"),
    (r"^access-list (\d+) deny any log$", "Standard ACL {0}: deny and log every other source (the implicit deny logs nothing)"),
    (r"^access-list (\d+) permit tcp any any established$", "Extended ACL {0}: TCP replies (ACK or RST set) to sessions opened from inside"),
    (r"^access-list (\d+) permit udp any eq domain any$", "Extended ACL {0}: DNS replies (source port 53)"),
    (r"^access-list (\d+) permit icmp any any (echo-reply|time-exceeded|unreachable)$", "Extended ACL {0}: ICMP {1} back to inside hosts (ping, traceroute, path MTU)"),
    (r"^access-list (\d+) permit tcp any host (\S+) eq (\S+)$", "Extended ACL {0}: new sessions to the published server {1}, port {2}"),
    (r"^access-list (\d+) permit icmp any host (\S+) echo$", "Extended ACL {0}: ping to {1}"),
    (r"^access-list (\d+) deny ip any any log$", "Extended ACL {0}: deny and log the rest (the implicit deny logs nothing)"),
    (r"^ip access-group (\S+) in$", "Filter the packets that enter this interface with ACL {0} (inbound; no outbound ACL on IOL links, spec §5)"),
    (r"^ip access-list extended (\S+)$", "Named extended ACL {0}: protocol, source, destination and port"),
    (r"^permit udp any eq bootpc any eq bootps$", "DHCP requests (UDP 68 to 67) to the relay"),
    (r"^permit icmp any (\S+) (\S+) echo$", "Ping to the gateway addresses in {0} wildcard {1}"),
    (r"^deny ip any 10\.0\.0\.0 0\.255\.255\.255 log$", "No access to any internal 10.0.0.0/8 network; each hit is logged"),
    (r"^permit ip any any$", "Everything else is allowed (the Internet through PAT)"),
    (r"^permit tcp host (\S+) eq (\S+) any established$", "Replies from the web server {0} port {1} to sessions that others opened"),
    (r"^permit icmp host (\S+) any echo-reply$", "Ping replies from {0}"),
    (r"^permit udp host (\S+) any eq domain$", "DNS queries of {0} to a public resolver (the internal ones are already denied)"),
    (r"^permit tcp host (\S+) any eq (www|443)$", "New sessions from {0} to port {1} on the Internet"),
    (r"^permit icmp host (\S+) any echo$", "Ping from {0} to the Internet"),
    (r"^deny ip any any log$", "Deny and log the rest (the implicit deny logs nothing)"),
    (r"^crypto ikev2 proposal (\S+)$", "IKEv2 proposal {0}: the algorithms offered for the IKE SA"),
    (r"^encryption aes-cbc-256$", "Encrypt the IKE SA with AES-CBC 256"),
    (r"^integrity sha256$", "Integrity and PRF SHA-256"),
    (r"^group (\d+)$", "Diffie-Hellman group {0} (2048-bit MODP) for the key exchange"),
    (r"^crypto ikev2 policy (\S+)$", "IKEv2 policy {0}: the proposals this router accepts"),
    (r"^proposal (\S+)$", "Use proposal {0}"),
    (r"^crypto ikev2 keyring (\S+)$", "Keyring {0}: the pre-shared key of each peer"),
    (r"^peer (\S+)$", "Entry for the peer {0}"),
    (r"^address (\d+\.\d+\.\d+\.\d+)$", "The peer's public address {0}"),
    (r"^pre-shared-key (\S+)$", "Pre-shared key (lab-only), the same on both peers"),
    (r"^crypto ikev2 profile (\S+)$", "IKEv2 profile {0}: which peer, how both sides authenticate"),
    (r"^match identity remote address (\S+) (\S+)$", "Use this profile for the peer {0}"),
    (r"^authentication (remote|local) pre-share$", "Authenticate the {0} side with the pre-shared key"),
    (r"^keyring local (\S+)$", "Take the keys from keyring {0}"),
    (r"^crypto ipsec transform-set (\S+) (\S+) (\d+) (\S+)$", "Transform set {0}: ESP with {1} {2}-bit encryption and {3} integrity for the user data (IPsec SAs)"),
    (r"^mode tunnel$", "Tunnel mode: ESP protects the whole original IP packet behind a new outer IP header"),
    (r"^crypto ipsec profile (\S+)$", "IPsec profile {0}: binds the transform set and the IKEv2 profile to a tunnel interface"),
    (r"^set transform-set (\S+)$", "Use transform set {0}"),
    (r"^set ikev2-profile (\S+)$", "Negotiate with IKEv2 profile {0}"),
    (r"^tunnel source (\S+)$", "Outer source: the public address of {0}"),
    (r"^tunnel mode ipsec ipv4$", "Static VTI: IPv4 inside IPsec, no GRE header"),
    (r"^tunnel destination (\S+)$", "Outer destination: the peer's public address {0}"),
    (r"^tunnel protection ipsec profile (\S+)$", "Protect the tunnel with IPsec profile {0}: the tunnel is up only while the SAs are up"),
    (r"^ip dhcp snooping vlan (\S+)$", "DHCP snooping in VLANs {0}: DHCP server messages are accepted on trusted ports only"),
    (r"^ip dhcp snooping$", "Turn DHCP snooping on; it also builds the binding table that DAI reads"),
    (r"^no ip dhcp snooping information option$", "Insert no option 82: the Branch router (DHCP relay or server) does not trust it and would drop the requests"),
    (r"^ip arp inspection vlan (\S+)$", "Dynamic ARP inspection in VLANs {0}: ARP on untrusted ports must match a DHCP snooping binding"),
    (r"^errdisable recovery cause (\S+)$", "Bring ports err-disabled by {0} back automatically"),
    (r"^errdisable recovery interval (\d+)$", "Retry an err-disabled port after {0} s"),
    (r"^ipv6 nd raguard policy (\S+)$", "RA guard policy {0}"),
    (r"^device-role host$", "Role host: router advertisements arriving on these ports are dropped"),
    (r"^device-role router$", "Role router: router advertisements are allowed (uplinks toward the gateways)"),
    # S3-5 Domain 5 (D-205): syslog and SNMP
    (r"^logging facility (local(\d))$", "Facility {0} (code 16 + {1}) in every message to the server: SYSLOG1 files the messages by facility"),
    (r"^logging source-interface (\S+)$", "Send syslog from {0}: SYSLOG1 knows the device by this one address whichever path a message takes"),
    (r"^logging host (\S+)$", "Send the messages to the syslog server SYSLOG1 {0} (UDP 514); sending starts with this line"),
    (r"^snmp-server community (\S+) RO (\S+)$", "SNMPv2c read-only community (lab-only); only the sources ACL {1} permits may use it, and it crosses the network in clear text"),
    (r"^snmp-server group (\S+) v3 priv access (\S+)$", "SNMPv3 group {0} with security level priv (authentication and encryption); only the sources of ACL {1}"),
    (r"^snmp-server user (\S+) (\S+) v3 auth sha \S+ priv aes 128 \S+$", "SNMPv3 user {0} in group {1}: HMAC-SHA authentication and AES-128 encryption with the lab-only keys; `show running-config` never shows this line (`show snmp user` does)"),
    (r"^snmp-server location (.+)$", "sysLocation the manager reads: {0}"),
    (r"^snmp-server contact (.+)$", "sysContact the manager reads: {0}"),
    (r"^snmp-server enable traps snmp$", "Send the standard SNMP traps (authentication failure, link up and down, cold and warm start)"),
    (r"^snmp-server enable traps config$", "Send a trap when the configuration changes (CISCO-CONFIG-MAN-MIB ciscoConfigManEvent)"),
    (r"^snmp-server host (\S+) version 2c \S+$", "Send the enabled traps to the manager NMS1 {0} (UDP 162) as SNMPv2c traps with the community"),
    # S3-6 capstone (D-216): the lines a rebuild from the base lab adds and no module types
    (r"^vtp mode transparent$", "VTP transparent: this switch keeps its own VLAN list and applies no VTP update from another switch (VTP is beyond v2.0, plumbing)"),
    (r"^vlan (\d+)$", "Create VLAN {0} (design/LLD.md VLAN table); a trunk carries only VLANs that exist on the switch"),
    (r"^name (\S+)$", "VLAN name {0}: the same name on every switch documents the VLAN"),
    (r"^spanning-tree mode rapid-pvst$", "Rapid PVST+: one rapid spanning tree (802.1w) per VLAN"),
    (r"^spanning-tree extend system-id$", "Extended system ID: the bridge ID carries the VLAN number (shown as the priority plus the VLAN ID)"),
    (r"^shutdown$", "Unused port: keep it administratively down"),
    (r"^lldp run$", "LLDP on: the standard neighbour discovery the Linux servers (lldpd) speak too; CDP is on by default"),
    (r"^ip routing$", "Route IPv4 between the SVIs and routed ports of this switch"),
    (r"^ipv6 unicast-routing$", "Route IPv6 between interfaces and send router advertisements (off by default)"),
    (r"^encapsulation dot1Q (\d+)$", "This subinterface takes the frames tagged with VLAN {0} on the trunk (router on a stick)"),
    (r"^ipv6 address (\S+) link-local$", "Link-local address {0}: the gateway address the hosts learn from the router advertisements"),
    (r"^ipv6 address (\S+) eui-64$", "Prefix {0} with a modified EUI-64 interface ID built from the interface MAC address"),
    (r"^no cdp enable$", "No CDP toward the provider: do not describe this device to a network you do not control"),
    (r"^no lldp (transmit|receive)$", "No LLDP {0} toward the provider (same reason as CDP)"),
    (r"^ip domain lookup$", "Turn DNS lookups on again (the base lab has `no ip domain lookup`): names now resolve through DNS1 and DNS2"),
    (r"^ip name-server (.+)$", "DNS servers of the device: {0} (DNS1, DNS2)"),
    (r"^logging buffered (\d+) (\S+)$", "Keep the latest messages up to severity {1} in a {0}-byte local buffer (`show logging`)"),
    (r"^logging console (\S+)$", "Print only severities up to {0} on the console, so it stays usable"),
    (r"^login on-failure log$", "Log every failed login (SEC_LOGIN-4-LOGIN_FAILED) to the buffer and to SYSLOG1"),
    (r"^login on-success log$", "Log every successful login (SEC_LOGIN-5-LOGIN_SUCCESS)"),
    (r"^ntp server (\S+)$", "Take the time from {0}, the NTP master EDGE1 (NTP is beyond v2.0: plumbing for the log timestamps)"),
    (r"^ntp master (\d+)$", "EDGE1 is the time source of the lab at stratum {0}: the lab has no outside clock (beyond v2.0, plumbing)"),
] + [(rf"^logging trap {kw}$", f"Send severities 0 to {n} ({kw}) to the server; less severe messages (higher numbers) are not sent to it")
     for n, kw in enumerate(SEVERITIES)]



# Route kinds of the inventory (`static_routes[].kind`, blueprint 3.2.a-d) as reason prefixes (S3-3).
ROUTE_KIND = {
    "default": "Default route (3.2.a)",
    "network": "Network route (3.2.b)",
    "host": "Host route, /32 or /128 (3.2.c)",
    "floating": "Floating static, AD {ad} above the dynamic route it backs up (3.2.d)",
}


def why(line):
    text = line.strip()
    for rx, reason in WHY:
        m = re.match(rx, text)
        if m:
            return reason.format(*m.groups())
    raise KeyError(f"no reason rule for {text!r} (generator/modules.py WHY)")


class ModuleContext:
    """Facts for one module's templates (read-only)."""

    def __init__(self, lab, module, meta, files, root):
        self.lab = lab
        self.m = module
        self.meta = meta["modules"][module["id"]]
        self._files = files
        self.root = root
        self.v = lab.meta["inventory_version"]
        self.notice = lab.data["credentials"]["notice"]
        self.leaves = [{"id": leaf, "title": lab.leaf[leaf]["title"]} for leaf in module["leaf_ids"]]
        self.areas = [golden.AREAS[a] for a in module["verify"]["areas"]]
        self.probes = [startstates.PROBE_AREAS[p] for p in module["verify"]["probes"]]
        self.checks = module["checks"]
        self.ls = lab.data["lab_states"]

    # ------------------------------------------------------------------ configurations
    def golden(self, name):
        path = self.root / "configs" / "golden" / f"{name}.cfg"
        rel = f"configs/golden/{name}.cfg"
        if rel in self._files:
            return self._files[rel]
        return path.read_text(encoding="utf-8")

    def start(self, name):
        """Start-state text of a device (golden when the module does not strip it)."""
        rel = f"labs/{self.m['dir']}/start-state/{name}.cfg"
        return self._files.get(rel) or self.golden(name)

    def block(self, name, header, state="golden"):
        """Lines of one top-level block (header line plus its indented children) of a device configuration."""
        text = self.golden(name) if state == "golden" else self.start(name)
        out, inside = [], False
        for line in text.splitlines():
            if line == header:
                inside = True
                out.append(line)
                continue
            if inside:
                if line.startswith(" "):
                    out.append(line)
                    continue
                break
        if not out:
            raise KeyError(f"{name}: no block {header!r} in the {state} configuration")
        return out

    def sub(self, name, header, pattern, state="golden"):
        """The first child line (stripped) of a block that matches pattern (anchored, without the indent)."""
        rx = re.compile(pattern)
        for ln in self.block(name, header, state)[1:]:
            if rx.match(ln.strip()):
                return ln.strip()
        raise KeyError(f"{name}: no line {pattern!r} under {header!r}")

    @staticmethod
    def grep(lines, pattern):
        rx = re.compile(pattern)
        return [ln for ln in lines if rx.match(ln)]

    def why(self, line, dev=None):
        """Reason of a configuration line; static routes of dev take their reason from the inventory (S3-3, D-192)."""
        if dev:
            r = self.route(dev, line)
            if r is not None:
                return f"{ROUTE_KIND[r['kind']].format(ad=r['ad'])}: {r['purpose']}"
        return why(line)

    def routes(self, name):
        """Static routes of a device as the golden template renders them: [{line, af, kind, ad, purpose, prefix, nh}]."""
        out = []
        for r in self.lab.node[name].get("static_routes", []):
            net = ipaddress.ip_network(r["prefix"])
            ad = r.get("distance")
            tail = f" {ad}" if ad else ""
            if net.version == 4:
                line = f"ip route {net.network_address} {net.netmask} {r['next_hop']}{tail}"
            else:
                line = f"ipv6 route {net} {r['next_hop']}{tail}"
            out.append({"line": line, "af": net.version, "kind": r["kind"], "ad": ad or 1, "purpose": r["purpose"],
                        "prefix": str(net), "nh": str(r["next_hop"])})
        return out

    def lookup(self, name, dest):
        """Forwarding decision of a device for dest from its connected and static routes only (S3-3, task tables):
        longest prefix first, then the lowest administrative distance. {prefix, ad, via, kind, others}."""
        addr = ipaddress.ip_address(dest)
        cands = []
        for i in self.lab.l3_interfaces(self.lab.node[name]):
            ip = i.ipv4 if addr.version == 4 else i.ipv6
            if ip is not None and addr in ip.network:
                cands.append({"prefix": str(ip.network), "ad": 0, "via": f"directly connected, {i.name}", "kind": "connected"})
        for r in self.routes(name):
            net = ipaddress.ip_network(r["prefix"])
            if net.version == addr.version and addr in net:
                via = f"via {r['nh']}" if r["nh"][0].isdigit() or ":" in r["nh"] else f"directly connected, {r['nh']}"
                cands.append({"prefix": r["prefix"], "ad": r["ad"], "via": via, "kind": r["kind"]})
        if not cands:
            raise KeyError(f"{name}: no connected or static route for {dest}")
        cands.sort(key=lambda x: (-ipaddress.ip_network(x["prefix"]).prefixlen, x["ad"]))
        best = dict(cands[0])
        best["others"] = [f"{x['prefix']} [{x['ad']}]" for x in cands[1:]]
        return best

    def addr(self, name, af=4):
        """First static non-OOB address of a node (IPv4 or IPv6), without the prefix length."""
        for i in self.l3(name):
            ip = i.ipv4 if af == 4 else i.ipv6
            if ip is not None and i.kind not in ("oob",):
                return str(ip.ip)
        raise KeyError(f"{name}: no IPv{af} address")

    def ospf_segments(self, names=None):
        """OSPF segments that form adjacencies (golden.ospf_segments), for module tables (S3-3):
        [{sid, net4, net6, type, roles (or None), members: [{node, ifname, ip4, prio, role}]}]."""
        out = []
        for sid, members in golden.ospf_segments(self.lab).items():
            if names and not any(m.node in names for m in members):
                continue
            s = self.lab.subnet[sid]
            roles = golden.dr_roles(members) if s.ospf == "broadcast" else None
            rows = []
            for m in members:
                prio = int(m.ospf.get("priority", 1)) if s.ospf == "broadcast" else None
                role = roles[m.node] if roles else ("-" if s.ospf != "broadcast" else "election (equal priorities)")
                rows.append({"node": m.node, "ifname": m.name, "ip4": str(m.ipv4.ip) if m.ipv4 is not None else "",
                             "prio": prio, "role": role, "v6": m.ipv6 is not None})
            out.append({"sid": sid, "net4": str(s.net4) if s.net4 else "", "net6": str(s.net6) if s.net6 else "",
                        "type": s.ospf, "roles": roles, "members": rows})
        return out

    def neighbors(self, name, af=4):
        """Expected OSPF neighbour rows of a router in golden (same rules as golden.add_ospf):
        [{rid, prio, state, addr, ifname, node}] (addr = the neighbour's interface address, IPv4 only)."""
        out = []
        for seg in self.ospf_segments([name]):
            me = next(m for m in seg["members"] if m["node"] == name)
            for nb in seg["members"]:
                if nb is me or (af == 6 and not (nb["v6"] and me["v6"])):
                    continue
                if seg["type"] == "point-to-point":
                    state = "FULL/  -"
                elif seg["roles"]:
                    if nb["role"] in ("DR", "BDR"):
                        state = f"FULL/{nb['role']}"
                    elif me["role"] in ("DR", "BDR"):
                        state = "FULL/DROTHER"
                    else:
                        state = "2WAY/DROTHER"
                else:
                    state = "FULL/DR"
                out.append({"rid": self.rid(nb["node"]), "prio": nb["prio"] or 0, "state": state, "addr": nb["ip4"],
                            "ifname": me["ifname"], "node": nb["node"]})
        return out

    def ospf_ifs(self, name, af=4):
        """Interfaces of the golden configuration with `ip ospf <pid> area` (af 6: `ipv6 ospf <pid> area`)."""
        key = " ip ospf " if af == 4 else " ipv6 ospf "
        out, cur = [], None
        for line in self.golden(name).splitlines():
            if line.startswith("interface "):
                cur = line.split(" ", 1)[1]
            elif not line.startswith(" "):
                cur = None
            elif cur and line.startswith(key) and " area " in line and cur not in out:
                out.append(cur)
        return out

    def fhrp(self, names=None):
        """FHRP groups of the golden lab, one row per router, interface and address family (S3-3, M16):
        [{node, ifname, proto, group, af, vip, prio, preempt, role, peer, vmac, real}]. The role follows the rule of
        golden.add_fhrp: the highest priority, then the highest interface address, is active/master."""
        groups = {}
        for i in self.lab.all_l3():
            if i.fhrp:
                groups.setdefault((str(i.ipv4.network), i.fhrp["protocol"]), []).append(i)
        out = []
        for (_, proto), members in groups.items():
            top = max(members, key=lambda m: (int(m.fhrp["priority"]), int(m.ipv4.ip)))
            for m in members:
                if names and m.node not in names:
                    continue
                f = m.fhrp
                peer = next((x.node for x in members if x is not m), "")
                fams = [("IPv4", f["group"], f["vip"])]
                if f.get("ipv6_vip"):
                    fams.append(("IPv6", f.get("ipv6_group", f["group"]), f["ipv6_vip"]))
                for af, grp, vip in fams:
                    if proto == "hsrp":
                        role = "Active" if m is top else "Standby"
                        vmac = f"0000.0c9f.f{grp:03x}" if af == "IPv4" else f"0005.73a0.0{grp:03x}"
                        preempt = bool(f.get("preempt"))
                    else:
                        role = "Master" if m is top else "Backup"
                        vmac = f"0000.5e00.01{grp:02x}" if af == "IPv4" else f"0000.5e00.02{grp:02x}"
                        preempt = True
                    out.append({"node": m.node, "ifname": m.name, "proto": proto, "group": grp, "af": af, "vip": vip,
                                "prio": int(f["priority"]), "preempt": preempt, "role": role, "peer": peer,
                                "vmac": vmac, "real": str(m.ipv4.ip)})
        out.sort(key=lambda r: (r["node"], [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", r["ifname"])], r["af"]))
        return out

    def dns(self):
        """Internal DNS facts for the DNS module (S3-4, M19): {zone, serial, zones, rec(owner, type) -> [data],
        ptr(ip) -> name, public: [records of the public view]}."""
        import services
        zones = services.zone_data(self.lab)
        fwd = zones[0]

        def rec(owner, rtype):
            return [d for o, t, d in fwd["records"] if o == owner and t == rtype]

        def ptr(ip):
            want = ipaddress.ip_address(ip).reverse_pointer + "."
            for z in zones[1:]:
                for o, t, d in z["records"]:
                    if o == want and t == "PTR":
                        return d
            raise KeyError(f"no PTR record for {ip}")

        return {"zone": fwd["name"], "serial": self.lab.meta["dns_serial"], "zones": [z["name"] for z in zones],
                "axfr": len(fwd["records"]) + 2,     # AXFR: the SOA, every record, the SOA again
                "rec": rec, "ptr": ptr, "public": self.lab.data["dns"]["public"]["records"]}

    def syslog(self, name):
        """Syslog profile of a device (S3-5, M24): host, facility, trap, buffered, console, source, source_ip,
        severity number of the trap level and the facility code (RFC 5424: local0-local7 = 16-23)."""
        import devices
        s = devices.syslog_ctx(self.lab, self.lab.node[name])
        if s.get("host"):
            s["source_ip"] = golden.source_ip(self.lab, self.lab.node[name], s["source"])
            s["trap_num"] = SEVERITIES.index(s["trap"])
            s["facility_code"] = 16 + int(s["facility"][-1])
        return s

    def snmp(self, name):
        """SNMP context of a device as the golden template renders it (S3-5, M24), or None."""
        import devices
        return devices.snmp_ctx(self.lab, self.lab.node[name])

    def ansible_groups(self):
        """{group: [hosts]} of the generated Ansible inventory (S3-5, M23), in inventory order."""
        import services
        return services.ansible_hosts(self.lab)[1]

    def ansible_host(self, name):
        """Ansible inventory row of a device: {name, addr, src, user, aaa, kind, site} (S3-5, M23; no password)."""
        import services
        row = next(h for h in services.ansible_hosts(self.lab)[0] if h["name"] == name)
        return {k: v for k, v in row.items() if k != "password"}

    def ansible_cfg(self):
        """Settings of the Ansible control node (inventory services.ansible_control)."""
        return self.lab.data["services"]["ansible_control"]

    def sftp_dir(self, sub):
        return f"{self.lab.data['services']['sftp']['root']}/{sub}"

    def rid(self, name):
        return self.lab.node[name]["ospf"]["router_id"]

    def route(self, name, line):
        for r in self.routes(name):
            if r["line"] == line.strip():
                return r
        return None

    def delta(self, name, pattern=None):
        """Golden lines the start state lacks (S3-2, D-185): [[header, missing child lines ...], ...] in golden order,
        one list per top-level line or block of the replace-safe golden file; a block the start state lacks comes
        whole, a block it has comes with its header and the missing children (a child block with its missing
        grandchildren). pattern (anchored regex) keeps only the top-level lines it matches. The lines keep their
        golden indent, so they can be typed in configuration mode as they are."""
        gold = self._files.get(f"labs/golden/{name}.cfg")
        if gold is None:
            raise KeyError(f"{name}: no replace-safe golden file (not a managed device)")
        start = self.start(name) if self.m["start"] == "import-base" else (
            self._files.get(f"labs/{self.m['dir']}/start-state/{name}.cfg") or gold)
        rx = re.compile(pattern) if pattern else None

        def flat(line, children, depth):
            out = [" " * depth + line]
            for ln, ch in children:
                out += flat(ln, ch, depth + 1)
            return out

        out = []
        have = dict(startstates.tree(start))
        for line, children in startstates.tree(gold):
            if rx and not rx.match(line):
                continue
            if line not in have:
                out.append(flat(line, children, 0))
                continue
            sub = dict(have[line])
            miss = []
            for ln, ch in children:
                if ln not in sub:
                    miss += flat(ln, ch, 1)
                    continue
                inner = [x for x in ch if x[0] not in dict(sub[ln])]
                if inner:
                    miss.append(" " + ln)
                    for gl, gch in inner:
                        miss += flat(gl, gch, 2)
            if miss:
                out.append([line] + miss)
        return out

    def delta_lines(self, name, pattern=None):
        return [ln for blk in self.delta(name, pattern) for ln in blk]

    def ifs_with(self, name, pattern, state="golden"):
        """Interfaces of a device configuration with a child line that matches pattern (anchored, stripped) (S3-4)."""
        text = self.golden(name) if state == "golden" else self.start(name)
        rx, out, cur = re.compile(pattern), [], None
        for line in text.splitlines():
            if line.startswith("interface "):
                cur = line.split(" ", 1)[1]
            elif not line.startswith(" "):
                cur = None
            elif cur and rx.match(line.strip()) and cur not in out:
                out.append(cur)
        return out

    def lines(self, name, pattern, state="golden"):
        """Configuration lines of a device that match a regular expression (anchored at the line start)."""
        text = self.golden(name) if state == "golden" else self.start(name)
        rx = re.compile(pattern)
        return [ln for ln in text.splitlines() if rx.match(ln)]

    def has(self, name, pattern, state="golden"):
        return bool(self.lines(name, pattern, state))

    # ------------------------------------------------------------------ inventory facts
    def node(self, name):
        return self.lab.node[name]

    def l3(self, name, ifname=None):
        """L3 interfaces of a node (model.L3If list), or the one named ifname."""
        ifs = self.lab.l3_interfaces(self.lab.node[name])
        if ifname is None:
            return ifs
        for i in ifs:
            if i.name == ifname:
                return i
        raise KeyError(f"{name}: no L3 interface {ifname}")

    def ip4(self, name, ifname=None):
        """'A.B.C.D' of an interface (the first static IPv4 address when ifname is None)."""
        if ifname is None:
            for i in self.l3(name):
                if i.ipv4 is not None and i.kind not in ("oob",):
                    return str(i.ipv4.ip)
            raise KeyError(f"{name}: no static IPv4 address")
        i = self.l3(name, ifname)
        if i.ipv4 is None:
            raise KeyError(f"{name} {ifname}: no static IPv4 address")
        return str(i.ipv4.ip)

    def pfx4(self, name, ifname):
        i = self.l3(name, ifname)
        return str(i.ipv4) if i.ipv4 is not None else ""

    def net4(self, name, ifname):
        i = self.l3(name, ifname)
        return str(i.ipv4.network)

    def ip6(self, name, ifname):
        i = self.l3(name, ifname)
        return str(i.ipv6) if i.ipv6 is not None else ""

    def label(self, name, slot):
        return self.lab.label(self.lab.node[name], slot)

    def peer(self, name, slot):
        """(peer node, peer interface label) of a cabled slot."""
        (pn, ps), _ = self.lab.peer(name, slot)
        return pn, self.lab.label(self.lab.node[pn], ps)

    def links_of(self, names):
        """Topology excerpt: cabled links between any of names and anything, as rows."""
        rows, seen = [], set()
        names = list(names)
        for idx, link in enumerate(self.lab.links, start=1):
            (an, aslot), (bn, bslot) = link["a"], link["b"]
            if an not in names and bn not in names:
                continue
            if bn in names and an not in names:
                an, aslot, bn, bslot = bn, bslot, an, aslot
            key = idx
            if key in seen:
                continue
            seen.add(key)
            rows.append({"id": f"L{idx:02d}", "a": an, "a_if": self.label(an, aslot), "b": bn,
                         "b_if": self.label(bn, bslot), "purpose": link["purpose"],
                         "a_addr": self._addr(an, aslot), "b_addr": self._addr(bn, bslot)})
        rows.sort(key=lambda r: (names.index(r["a"]), r["a_if"]))
        return rows

    def _addr(self, name, slot):
        node = self.lab.node[name]
        label = self.lab.label(node, slot)
        for i in self.lab.l3_interfaces(node):
            if i.name == label and i.ipv4 is not None:
                return str(i.ipv4)
        for itf in node.get("interfaces", []):
            if itf["slot"] == slot:
                if itf.get("ipv4") == "dhcp":
                    return "DHCP"
                if itf.get("channel_group"):
                    return f"Po{itf['channel_group']} member"
                if itf.get("mode") == "trunk-subif":
                    return "802.1Q subinterfaces"
                if itf.get("profile"):
                    return f"switchport ({itf['profile']})"
                if itf.get("bond"):
                    return f"{itf['bond']} member"
        return ""

    def subnet(self, addr):
        return self.lab.subnet_of(addr)

    def pools(self, name):
        return (self.lab.node[name].get("dhcp_server") or {}).get("pools", [])

    def mask(self, prefix):
        return str(ipaddress.ip_network(prefix, strict=False).netmask)

    def net(self, prefix):
        return ipaddress.ip_network(prefix, strict=False)

    def wildcard(self, prefix):
        return str(ipaddress.ip_network(prefix, strict=False).hostmask)

    # ------------------------------------------------------------------ module facts
    def devices(self):
        """Rows for the devices table: name, platform, role, features removed, login, SSH path."""
        out = []
        for d, e in self.meta["devices"].items():
            out.append({"name": d, "platform": self.lab.node[d]["platform"], "role": self.lab.node[d]["role"],
                        "features": e["features"], "risk": e["risk"], "login": e["login"],
                        "best_effort": e["best_effort"]})
        return out

    def stripped(self):
        return [d for d, e in self.meta["devices"].items() if e["features"]]

    def strip_params(self, name):
        return self.m["strip"].get(name, [])

    def paste(self, name):
        return f"labs/{self.m['dir']}/start-state/{name}.paste.txt"

    def feature_what(self, feature):
        return startstates.FEATURES[feature]["what"]


def tidy_md(text):
    """Strip line ends, collapse runs of blank lines and drop blank lines inside code fences."""
    out, fence = [], False
    for line in text.strip("\n").splitlines():
        line = line.rstrip()
        if line.startswith("```"):
            fence = not fence
        if not line and ((out and not out[-1]) or fence):
            continue
        out.append(line)
    return "\n".join(out) + "\n"


def module_docs(lab, env, root, files, meta):
    """{repo path: text} of the module documents whose templates exist."""
    out = {}
    for mid, mm in meta["modules"].items():
        m = mm["module"]
        tdir = root / "generator" / "templates" / TEMPLATE_DIR / mid
        if not (tdir / "README.md.j2").is_file():
            continue
        if m.get("capstone"):            # S3-6: the capstone context adds phases, given pastes and the scorecard
            import capstone
            ctx = capstone.CapstoneContext(lab, m, meta, files, root)
        else:
            ctx = ModuleContext(lab, m, meta, files, root)
        for doc in DOCS:
            tpl = f"{TEMPLATE_DIR}/{mid}/{doc}.j2"
            text = env.get_template(tpl).render(c=ctx)
            out[f"labs/{m['dir']}/{doc}"] = tidy_md(text)
    return out

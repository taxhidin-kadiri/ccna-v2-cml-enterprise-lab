"""Packet capture exercises (S4-3, 01_STAGE_BRIEFS Stage 4: labs/captures/).

An exercise is a CML link packet capture on the running golden lab: the learner starts a capture on one to three
links (CML 2.11 workbench, Packet Capture pane: a BPF capture filter and a stop limit), makes a protocol talk (a DHCP
renewal, a login, an interface restart) and reads the decode in Wireshark or tshark. `inventory/lab.yml`
`captures:` holds what the documents and the gate need: the blueprint leaves, the brief topic, the devices and the
capture points (node and interface of the link, the file name the download is saved as, the BPF and the stop
limits). The work orders and the answer key are templates in generator/templates/labs/captures/<ID>/.

Outputs (written by build.py):
- labs/captures/<dir>/README.md: leaf IDs, capture points, steps, questions, restore, success criteria;
- labs/captures/<dir>/answers.md: one tshark command per answer with its SAMPLE decode, the expected values
  (taken from the inventory and the golden configurations) and the device evidence;
- labs/captures/README.md: how to capture in CML 2.11, the analysis workstation, the index.

Gate G48 (generator/validate.py) checks the registry and the documents, compiles every capture filter with tcpdump
and every display filter and field with tshark, and runs every documented tshark command on synthetic frames that
frames() builds from the same inventory facts: the output must equal the SAMPLE block below the command, and the
capture filter of the point must keep every frame the answers read. The synthetic frames exist only in a temporary
directory of the gate; nothing captured or synthetic is committed (D-239, D-241).
"""
from __future__ import annotations

import hashlib
import ipaddress
import re
import struct

import modules
import services

TEMPLATE_DIR = "labs/captures"
OUT_DIR = "labs/captures"
INDEX = "labs/captures/README.md"
DOCS = ("README.md", "answers.md")
STATUSES = ("draft", "ready")
# The capture list of the S4-3 brief (01_STAGE_BRIEFS.md); gate G48 wants one ready exercise per topic.
BRIEF_TOPICS = {
    "dhcp-relay": "DHCP DORA through relay",
    "arp": "ARP",
    "ospf": "OSPF hello and DR election",
    "fhrp": "HSRP/VRRP",
    "dns": "DNS",
    "tacacs": "TACACS+",
    "lacp": "LACP",
    "stp": "STP BPDUs",
    "ipv6-ra": "IPv6 RA",
}
EXTRA_TOPICS = {"nat": "NAT/PAT inside and outside"}
TOPICS = {**BRIEF_TOPICS, **EXTRA_TOPICS}
MIN_EXERCISES, MAX_EXERCISES = 8, 10
FILE_RE = re.compile(r"^(C\d{2})-[a-z0-9-]+\.pcap$")
ID_RE = re.compile(r"^C\d{2}$")
# The analysis workstation of the documents: the learner's own computer with Wireshark (tshark) installed.
WORKSTATION = "you@workstation:~/captures$"
SAMPLE_LABEL = "SAMPLE (tshark 4.2.2 decode of frames built from the lab design, not captured in CML):"
T0 = 1800000000            # 2027-01-15 08:00:00 UTC: timestamp of the first synthetic frame
# C06: (client port, session ID, packet type, packets) of the TACACS+ exchanges of one login: authentication,
# authorization, EXEC accounting, command accounting; and the privileged command the learner runs.
TAC_SESSIONS = ((11001, 0x5a17a001, 1, 4), (11002, 0x5a17a002, 2, 2), (11003, 0x5a17a003, 3, 2), (11004, 0x5a17a004, 3, 2))
TAC_COMMAND = "show running-config | include hostname"
# C10: ICMP identifier of PC1's ping and the TCP source ports of PC1's and REMOTE1's web requests (PAT keeps them
# when they are free, so the same values appear on both sides of EDGE1 in the SAMPLE).
NAT_SAMPLE = {"icmp_id": 0x0c01, "pc_port": 40312, "remote_port": 51544}


class CaptureError(Exception):
    pass


# --------------------------------------------------------------------- registry
def link_index(lab):
    """{(node, interface name): link row} of every cabled interface; a row is the design/cabling.csv view of the link
    seen from that end: {id, node, ifname, slot, peer, peer_if, peer_slot, purpose, iol_to_iol}."""
    out = {}
    for idx, link in enumerate(lab.links, start=1):
        (an, aslot), (bn, bslot) = link["a"], link["b"]
        a_if, b_if = lab.label(lab.node[an], aslot), lab.label(lab.node[bn], bslot)
        base = {"id": f"L{idx:02d}", "purpose": link["purpose"]}
        out[(an, a_if)] = {**base, "node": an, "ifname": a_if, "slot": aslot, "peer": bn, "peer_if": b_if, "peer_slot": bslot}
        out[(bn, b_if)] = {**base, "node": bn, "ifname": b_if, "slot": bslot, "peer": an, "peer_if": a_if, "peer_slot": aslot}
    return out


def stop_text(p):
    parts = []
    if p.get("max_packets"):
        parts.append(f"{p['max_packets']} packets")
    if p.get("max_seconds"):
        parts.append(f"{p['max_seconds']} s")
    return " or ".join(parts)


def registry(lab):
    """The `captures:` entries with their capture points resolved; raises CaptureError on an invalid entry."""
    caps = lab.data.get("captures") or []
    links = link_index(lab)
    seen, files, out = set(), set(), []
    for cap in caps:
        cid = cap.get("id", "")
        if not ID_RE.match(cid) or cid in seen:
            raise CaptureError(f"capture id {cid!r}: not C<nn> or not unique")
        seen.add(cid)
        if not re.match(rf"^{cid}-[a-z0-9-]+$", cap.get("dir", "")):
            raise CaptureError(f"{cid}: dir {cap.get('dir')!r} must be {cid}-<slug>")
        if cap.get("status") not in STATUSES:
            raise CaptureError(f"{cid}: status must be one of {STATUSES}")
        if cap.get("topic") not in TOPICS:
            raise CaptureError(f"{cid}: topic {cap.get('topic')!r} is not one of {sorted(TOPICS)}")
        for leaf in cap.get("leaves") or []:
            if leaf not in lab.leaf:
                raise CaptureError(f"{cid}: unknown leaf ID {leaf!r}")
        if not cap.get("leaves"):
            raise CaptureError(f"{cid}: no leaf IDs")
        for name in (cap.get("devices") or []) + (cap.get("hosts") or []):
            if name not in lab.node:
                raise CaptureError(f"{cid}: unknown node {name}")
        points = []
        for n, p in enumerate(cap.get("points") or [], start=1):
            row = links.get((p.get("node"), p.get("interface")))
            if row is None:
                raise CaptureError(f"{cid} point {n}: {p.get('node')} {p.get('interface')} is not a cabled interface")
            m = FILE_RE.match(p.get("file", ""))
            if not m or m.group(1) != cid or p["file"] in files:
                raise CaptureError(f"{cid} point {n}: file {p.get('file')!r} must be {cid}-<name>.pcap and unique")
            files.add(p["file"])
            if not str(p.get("bpf", "")).strip():
                raise CaptureError(f"{cid} point {n}: no BPF capture filter")
            if not (p.get("max_packets") or p.get("max_seconds")):
                raise CaptureError(f"{cid} point {n}: CML needs Max Packets or Max Time")
            points.append({**row, "n": n, "file": p["file"], "bpf": p["bpf"], "max_packets": p.get("max_packets"),
                           "max_seconds": p.get("max_seconds"), "stop": stop_text(p), "sees": p.get("sees", "")})
        if not points:
            raise CaptureError(f"{cid}: no capture point")
        out.append({**cap, "points": points})
    return out


# --------------------------------------------------------------------- facts for the templates and the frames
def node_index(lab, name):
    return next(i for i, n in enumerate(lab.nodes, start=1) if n["name"] == name)


class CaptureContext(modules.ModuleContext):
    """Facts for one capture exercise (read-only). Reuses the module helpers (golden configurations, OSPF segments,
    FHRP rows, DNS zone data); MAC addresses are SAMPLE placeholders because CML assigns them at import."""

    def __init__(self, lab, cap, files, root, reg):
        self.lab = lab
        self.m = {"id": cap["id"], "dir": f"captures/{cap['dir']}", "start": "golden"}
        self._files = files
        self.root = root
        self.v = lab.meta["inventory_version"]
        self.notice = lab.data["credentials"]["notice"]
        self.cap = cap
        self.reg = reg
        self.leaves = [{"id": leaf, "title": lab.leaf[leaf]["title"]} for leaf in cap["leaves"]]
        self.points = cap["points"]
        self.ws = WORKSTATION
        self.sample_label = SAMPLE_LABEL
        self.cred = lab.data["credentials"]
        self.nat_sample = NAT_SAMPLE

    # ---------------------------------------------------------------- capture points
    def point(self, n):
        return self.points[n - 1]

    # ---------------------------------------------------------------- SAMPLE rows of `tshark -T fields`
    @staticmethod
    def row(*vals):
        """One line of `tshark -T fields` output: the values joined by tabs (tshark's default separator)."""
        return "\t".join("" if v is None else str(v) for v in vals)

    @staticmethod
    def header_row(cmd):
        """First line of `tshark -T fields -E header=y` output: the -e field names of the command."""
        return "\t".join(re.findall(r"(?:^|\s)-e (\S+)", cmd))

    @staticmethod
    def colon(mac):
        """0000.0c9f.f00a -> 00:00:0c:9f:f0:0a (Wireshark notation of an IOS MAC address)."""
        h = mac.replace(".", "").replace(":", "").lower()
        return ":".join(h[i:i + 2] for i in range(0, 12, 2))

    def file(self, n):
        return self.points[n - 1]["file"]

    # ---------------------------------------------------------------- SAMPLE placeholders
    def mac(self, name, slot=0):
        """SAMPLE MAC address of a node interface: aa:bb:cc:00:<node>:<slot>0 on IOL, 52:54:00:<node>:00:<slot+1>
        on the other nodes (CML assigns the real ones at import)."""
        idx = node_index(self.lab, name)
        if self.lab.is_ios(self.lab.node[name]):
            return f"aa:bb:cc:00:{idx:02x}:{(slot % 16) * 16:02x}"
        return f"52:54:00:{idx:02x}:00:{slot + 1:02x}"

    @staticmethod
    def dotted(mac):
        h = mac.replace(":", "")
        return f"{h[0:4]}.{h[4:8]}.{h[8:12]}"

    @staticmethod
    def eui64(mac):
        """Modified EUI-64 interface ID of a MAC address (RFC 4291 appendix A), e.g. 5054:ff:fe13:1."""
        b = bytearray(bytes.fromhex(mac.replace(":", "")))
        b[0] ^= 0x02
        iid = bytes(b[:3]) + b"\xff\xfe" + bytes(b[3:])
        words = [int.from_bytes(iid[i:i + 2], "big") for i in range(0, 8, 2)]
        return ":".join(f"{w:x}" for w in words)

    def slaac(self, prefix, mac):
        """SLAAC address of a /64 prefix with the modified EUI-64 interface ID of mac."""
        net = ipaddress.ip_network(prefix)
        iid = int("".join(f"{int(w, 16):04x}" for w in self.eui64(mac).split(":")), 16)
        return str(ipaddress.ip_address(int(net.network_address) + iid))

    @staticmethod
    def reverse(addr):
        """Reverse-zone owner name of an address (10.10.50.80 -> 80.50.10.10.in-addr.arpa)."""
        return ipaddress.ip_address(addr).reverse_pointer

    def link_local(self, mac):
        return self.slaac("fe80::/64", mac)

    @staticmethod
    def mcast_mac(addr):
        """Ethernet address of an IPv6 multicast address: 33:33 plus its last 32 bits (RFC 2464 section 7)."""
        return "33:33:" + ":".join(f"{b:02x}" for b in ipaddress.ip_address(addr).packed[-4:])

    @staticmethod
    def ul_flipped(mac):
        """First byte of a MAC address with the universal/local bit inverted (modified EUI-64), as two hex digits."""
        return f"{int(mac[:2], 16) ^ 0x02:02x}"

    @staticmethod
    def solicited_node(addr):
        a = ipaddress.ip_address(addr).packed
        return str(ipaddress.ip_address(b"\xff\x02" + b"\x00" * 9 + b"\x01\xff" + a[-3:]))

    def lease(self, network, k=0):
        """SAMPLE DHCP lease: the k-th address after the excluded range of the pool that serves network."""
        pool = self.pool(network)
        net = ipaddress.ip_network(pool["network"])
        excluded = set()
        for e in pool.get("exclude", []):
            a, b = (ipaddress.ip_address(x) for x in e.split("-"))
            excluded |= {ipaddress.ip_address(x) for x in range(int(a), int(b) + 1)}
        free = [h for h in net.hosts() if h not in excluded]
        return str(free[k])

    # ---------------------------------------------------------------- inventory facts
    def pool(self, network):
        for n in self.lab.nodes:
            for p in (n.get("dhcp_server") or {}).get("pools", []):
                if p["network"] == network:
                    return {**p, "server": n["name"]}
        raise KeyError(f"no DHCP pool for {network}")

    def svi(self, name, vlan):
        for s in self.lab.node[name].get("svis", []):
            if s["vlan"] == vlan:
                return s
        raise KeyError(f"{name}: no SVI for VLAN {vlan}")

    def ip(self, value):
        """Address of an inventory value with a prefix length (10.10.10.2/24 -> 10.10.10.2)."""
        return str(ipaddress.ip_interface(value).ip)

    def mask(self, value):
        return str(ipaddress.ip_interface(value).netmask)

    def net(self, value):
        """Prefix of an inventory value with a prefix length (2001:db8:10:10::2/64 -> 2001:db8:10:10::/64)."""
        return str(ipaddress.ip_interface(value).network)

    def relays(self, vlan):
        """SVIs that relay DHCP for a VLAN: [{node, ip, helper}] in inventory order."""
        out = []
        for n in self.lab.nodes:
            for s in n.get("svis", []):
                if s["vlan"] == vlan and s.get("helper"):
                    out.append({"node": n["name"], "ip": self.ip(s["ipv4"]), "helper": s["helper"][0],
                                "trusted": bool(s.get("relay_trusted"))})
        return out

    def owner(self, addr):
        """Node that owns an address (interface, loopback or SVI)."""
        return self.lab.owner_of(addr)

    def stp_priority(self, name, vlan):
        for prio, vlans in self.lab.node[name]["stp"]["priority"].items():
            if vlan in vlans:
                return int(prio)
        return 32768

    def stp_root(self, vlan, names=("CORE1", "CORE2")):
        return min(names, key=lambda x: (self.stp_priority(x, vlan), self.mac(x)))

    def port_channel(self, name, pc_id):
        pc = next(p for p in self.lab.node[name]["port_channels"] if p["id"] == pc_id)
        return {**pc, "ifnames": [self.lab.label(self.lab.node[name], s) for s in pc["members"]]}

    def lacp_pair(self, n):
        """Port channels at both ends of capture point n: (the capture node's, the peer's), inventory dicts."""
        p = self.point(n)
        mine = next(pc for pc in self.lab.node[p["node"]]["port_channels"] if p["slot"] in pc["members"])
        peer = next(pc for pc in self.lab.node[p["peer"]]["port_channels"] if p["peer_slot"] in pc["members"])
        return mine, peer

    def allowed(self, name, slot):
        return self.lab.iface(self.lab.node[name], slot).get("allowed_vlans") or []

    def rid_list(self, names):
        """Router IDs of nodes joined by commas (how tshark prints a repeated field such as the hello neighbors)."""
        return ",".join(self.rid(n) for n in names)

    def segment_of(self, n):
        """OSPF segment (ModuleContext.ospf_segments) that capture point n sees: the one with the capture interface or
        its peer among the members."""
        p = self.point(n)
        ends = {(p["node"], p["ifname"]), (p["peer"], p["peer_if"])}
        for seg in self.ospf_segments():
            if any((m["node"], m["ifname"]) in ends for m in seg["members"]):
                return seg
        raise KeyError(f"capture point {n}: no OSPF segment on {p['node']} {p['ifname']}")

    def hsrp_rows(self, vlans):
        return [r for r in self.fhrp(["CORE1", "CORE2"]) if int(r["ifname"].replace("Vlan", "")) in vlans]

    def tacacs(self):
        """TACACS+ facts of C06: server, key, users, and the SAMPLE values of the exchange (line, client port and session
        ID of each exchange, accounting arguments) that the frames and the answer key share."""
        node = self.lab.node["TACACS1"]
        cmd = TAC_COMMAND
        return {"server": self.ip(node["interfaces"][0]["ipv4"]), "key": self.cred["tacacs_key"],
                "users": self.cred["aaa_users"], "line": "tty2", "command": cmd, "sessions": TAC_SESSIONS,
                "acct_exec": ["task_id=41", "timezone=UTC", "service=shell"],
                "acct_cmd": ["task_id=42", "timezone=UTC", "service=shell", "priv-lvl=15", f"cmd={cmd} <cr>"]}

    def nat(self, name="EDGE1"):
        """PAT outside interface and static entries of a router: {outside_if, outside_ip, statics: [{inside, outside}]}."""
        n = self.lab.node[name]
        outside = next(i for i in n["interfaces"] if i.get("nat") == "outside")
        return {"outside_if": self.lab.label(n, outside["slot"]), "outside_ip": self.ip(outside["ipv4"]),
                "statics": [{"inside": str(x["inside"]), "outside": str(x["outside"])}
                            for x in (n.get("nat") or {}).get("static", []) or []]}


# --------------------------------------------------------------------- documents
def capture_docs(lab, env, root, files):
    """{repo-relative path: text} of every ready exercise with templates, plus the index."""
    reg = registry(lab)
    out = {}
    for cap in reg:
        tdir = f"{TEMPLATE_DIR}/{cap['id']}"
        if cap["status"] != "ready" or not (root / "generator" / "templates" / tdir / "README.md.j2").is_file():
            continue            # gate G48 reports a ready exercise without templates
        c = CaptureContext(lab, cap, files, root, reg)
        for doc in DOCS:
            text = env.get_template(f"{tdir}/{doc}.j2").render(c=c)
            out[f"{OUT_DIR}/{cap['dir']}/{doc}"] = modules.tidy_md(text)
    c = CaptureContext(lab, reg[0], files, root, reg) if reg else None
    if c:
        out[INDEX] = modules.tidy_md(env.get_template(f"{TEMPLATE_DIR}/README.md.j2").render(c=c, reg=reg, topics=TOPICS))
    return out


# --------------------------------------------------------------------- synthetic frames (gate G48 only)
def tacacs_packet(ptype, seq, session, body, key, version=0xC0):
    """One TACACS+ packet (RFC 8907 section 4.1) with the body obfuscated by the MD5 pad of section 4.5."""
    pad, prev = b"", b""
    while len(pad) < len(body):
        prev = hashlib.md5(struct.pack("!I", session) + key.encode() + bytes([version, seq]) + prev).digest()
        pad += prev
    data = bytes(a ^ b for a, b in zip(body, pad))
    return struct.pack("!BBBBII", version, ptype, seq, 0, session, len(data)) + data


def _tac_args(args):
    raw = [a.encode() for a in args]
    return bytes([len(raw)]) + bytes(len(a) for a in raw), b"".join(raw)


def tac_authen_start(user, port, rem):
    u, p, r = user.encode(), port.encode(), rem.encode()
    return struct.pack("!8B", 1, 1, 1, 1, len(u), len(p), len(r), 0) + u + p + r


def tac_authen_reply(status, msg="", noecho=False):
    m = msg.encode()
    return struct.pack("!BBHH", status, 1 if noecho else 0, len(m), 0) + m


def tac_authen_continue(user_msg):
    """CONTINUE of an ASCII login: the user's answer to the prompt (here the password) travels in user_msg."""
    m = user_msg.encode()
    return struct.pack("!HHB", len(m), 0, 0) + m


def tac_author_request(user, port, rem, args, priv=1):
    u, p, r = user.encode(), port.encode(), rem.encode()
    cnt, raw = _tac_args(args)
    return struct.pack("!7B", 6, priv, 1, 1, len(u), len(p), len(r)) + cnt + u + p + r + raw


def tac_author_reply(status, args):
    cnt, raw = _tac_args(args)
    return struct.pack("!BBHH", status, cnt[0], 0, 0) + cnt[1:] + raw


def tac_acct_request(flags, user, port, rem, args, priv=15):
    u, p, r = user.encode(), port.encode(), rem.encode()
    cnt, raw = _tac_args(args)
    return struct.pack("!8B", flags, 6, priv, 1, 1, len(u), len(p), len(r)) + cnt + u + p + r + raw


def tac_acct_reply(status=1):
    return struct.pack("!HHB", 0, 0, status)


def frames(lab, files, root, cid):
    """{file name: [scapy packets]} of one exercise: frames built from the inventory that the documented tshark
    commands read (SAMPLE). Raises CaptureError when the exercise has no builder."""
    reg = registry(lab)
    cap = next((x for x in reg if x["id"] == cid), None)
    if cap is None or cid not in BUILDERS:
        raise CaptureError(f"{cid}: no synthetic frame builder in generator/captures.py")
    c = CaptureContext(lab, cap, files, root, reg)
    out = BUILDERS[cid](c)
    for pkts in out.values():
        for i, p in enumerate(pkts):
            if getattr(p, "time", None) is None or float(p.time) < T0:
                p.time = T0 + i
    return out


def _t(pkts, start, step):
    for i, p in enumerate(pkts):
        p.time = T0 + start + i * step
    return pkts


def _b_c01(c):
    """DHCP DORA of PC1 through the CORE1 and CORE2 relays to the IOS DHCP server on EDGE1."""
    from scapy.all import BOOTP, DHCP, IP, UDP, Ether
    pc, vlan = "PC1", 10
    pool = c.pool("10.10.10.0/24")
    yi = c.lease(pool["network"])
    chaddr = bytes.fromhex(c.mac(pc).replace(":", "")) + b"\0" * 10
    xid = 0x3c6a1f02
    relays = c.relays(vlan)
    helper = relays[0]["helper"]
    lease_s = int(pool.get("lease_days", 1)) * 86400
    slot = c.point(1)["slot"]       # circuit ID: VLAN, module, port of the access port (Cisco default format)
    opt82 = (b"\x01\x06\x00\x04" + vlan.to_bytes(2, "big") + bytes([slot // 4, slot % 4])
             + b"\x02\x08\x00\x06" + bytes.fromhex(c.mac(c.point(1)["node"]).replace(":", "")))

    def opts(mtype, server=True, req=False, o82=False):
        o = [("message-type", mtype)]
        if req:
            o += [("requested_addr", yi), ("server_id", helper)]
        if server:
            o += [("server_id", helper), ("lease_time", lease_s), ("subnet_mask", "255.255.255.0"),
                  ("router", pool["default_router"]), ("name_server", *pool["dns"]), ("domain", pool["domain"])]
        if o82:
            o += [("relay_agent_information", opt82)]
        return o + ["end"]

    def client(mtype, req=False):
        return (Ether(src=c.mac(pc), dst="ff:ff:ff:ff:ff:ff") / IP(src="0.0.0.0", dst="255.255.255.255") /
                UDP(sport=68, dport=67) / BOOTP(op=1, chaddr=chaddr, xid=xid) / DHCP(options=opts(mtype, server=False, req=req)))

    def to_client(mtype, relay):
        return (Ether(src=c.mac(relay["node"]), dst=c.mac(pc)) / IP(src=relay["ip"], dst=yi) / UDP(sport=67, dport=68) /
                BOOTP(op=2, chaddr=chaddr, xid=xid, yiaddr=yi, giaddr=relay["ip"]) / DHCP(options=opts(mtype)))

    def relayed(mtype, relay, req=False):
        return (Ether(src=c.mac(relay["node"]), dst=c.mac("EDGE1", 1)) / IP(src=relay["ip"], dst=helper) /
                UDP(sport=67, dport=67) / BOOTP(op=1, chaddr=chaddr, xid=xid, giaddr=relay["ip"], hops=1) /
                DHCP(options=opts(mtype, server=False, req=req, o82=True)))

    def answer(mtype, relay):
        return (Ether(src=c.mac("EDGE1", 1), dst=c.mac(relay["node"])) / IP(src=helper, dst=relay["ip"]) /
                UDP(sport=67, dport=67) / BOOTP(op=2, chaddr=chaddr, xid=xid, yiaddr=yi, giaddr=relay["ip"], hops=0) /
                DHCP(options=opts(mtype, o82=True)))

    r1, r2 = relays[0], relays[1]
    access = [client("discover"), to_client("offer", r1), to_client("offer", r2), client("request", req=True),
              to_client("ack", r1), to_client("ack", r2)]
    relay = [relayed("discover", r1), relayed("discover", r2), answer("offer", r1), answer("offer", r2),
             relayed("request", r1, req=True), relayed("request", r2, req=True), answer("ack", r1), answer("ack", r2)]
    return {c.file(1): _t(access, 0, 0.01), c.file(2): _t(relay, 0, 0.005)}


def _b_c02(c):
    """ARP of PC1 for its gateway (HSRP virtual MAC) and for CORE1's own SVI address, with the echoes to both and
    to WEB1 in the server VLAN."""
    from scapy.all import ARP, ICMP, IP, Ether
    pc = "PC1"
    me = c.lease("10.10.10.0/24")
    vip = c.svi("CORE1", 10)["fhrp"]["vip"]
    vmac = c.fhrp(["CORE1"])[0]["vmac"]
    vmac = ":".join(vmac.replace(".", "")[i:i + 2] for i in range(0, 12, 2))
    core1 = c.ip(c.svi("CORE1", 10)["ipv4"])
    web = c.addr("WEB1")
    bcast = "ff:ff:ff:ff:ff:ff"
    pk = [
        Ether(src=c.mac(pc), dst=bcast) / ARP(op=1, hwsrc=c.mac(pc), psrc=me, pdst=vip),
        Ether(src=vmac, dst=c.mac(pc)) / ARP(op=2, hwsrc=vmac, psrc=vip, hwdst=c.mac(pc), pdst=me),
        Ether(src=c.mac(pc), dst=vmac) / IP(src=me, dst=vip, ttl=64) / ICMP(type=8, id=0x0b01, seq=0),
        Ether(src=vmac, dst=c.mac(pc)) / IP(src=vip, dst=me, ttl=255) / ICMP(type=0, id=0x0b01, seq=0),
        Ether(src=c.mac(pc), dst=bcast) / ARP(op=1, hwsrc=c.mac(pc), psrc=me, pdst=core1),
        Ether(src=c.mac("CORE1"), dst=c.mac(pc)) / ARP(op=2, hwsrc=c.mac("CORE1"), psrc=core1, hwdst=c.mac(pc), pdst=me),
        Ether(src=c.mac(pc), dst=c.mac("CORE1")) / IP(src=me, dst=core1, ttl=64) / ICMP(type=8, id=0x0b02, seq=0),
        Ether(src=c.mac("CORE1"), dst=c.mac(pc)) / IP(src=core1, dst=me, ttl=255) / ICMP(type=0, id=0x0b02, seq=0),
        Ether(src=c.mac(pc), dst=vmac) / IP(src=me, dst=web, ttl=64) / ICMP(type=8, id=0x0b03, seq=0),
        Ether(src=vmac, dst=c.mac(pc)) / IP(src=web, dst=me, ttl=62) / ICMP(type=0, id=0x0b03, seq=0),
    ]
    return {c.file(1): _t(pk, 0, 0.2)}


def _b_c03(c):
    """OSPFv2 hellos on the VLAN 900 segment (steady state, CORE2 Vlan900 shut, CORE2 back), OSPFv3 hellos of
    CORE1 and CORE2, and the point-to-point hellos on EDGE1 - BR1-R1."""
    from scapy.all import IP, IPv6, Ether
    from scapy.contrib.ospf import OSPF_Hdr, OSPF_Hello, OSPFv3_Hdr, OSPFv3_Hello
    seg = c.segment_of(1)
    mem = {m["node"]: m for m in seg["members"]}
    dr = next(m["ip4"] for m in seg["members"] if m["role"] == "DR")
    bdr = next(m["ip4"] for m in seg["members"] if m["role"] == "BDR")
    bdr_node = next(m["node"] for m in seg["members"] if m["role"] == "BDR")
    mask = str(ipaddress.ip_network(seg["net4"]).netmask)
    order = [m["node"] for m in seg["members"]]

    def hello(node, d, b, nbrs):
        m = mem[node]
        return (Ether(src=c.mac(node, 1), dst="01:00:5e:00:00:05") / IP(src=m["ip4"], dst="224.0.0.5", ttl=1, tos=0xc0) /
                OSPF_Hdr(src=c.rid(node), area="0.0.0.0") /
                OSPF_Hello(mask=mask, prio=m["prio"], router=d, backup=b, options=0x02, neighbors=nbrs))

    def rids(skip=()):
        return [c.rid(n) for n in order if n not in skip]

    steady = [hello(n, dr, bdr, [r for r in rids() if r != c.rid(n)]) for n in order]
    down = [hello(n, dr, "0.0.0.0", [r for r in rids((bdr_node,)) if r != c.rid(n)]) for n in order if n != bdr_node]
    back = [hello(bdr_node, "0.0.0.0", "0.0.0.0", [])]     # first hello after no shutdown: nothing heard yet
    after = [hello(n, dr, bdr, [r for r in rids() if r != c.rid(n)]) for n in order]
    v3 = []
    for n in order:
        m = mem[n]
        if not m["v6"]:
            continue
        roles = {x["node"]: x["role"] for x in seg["members"]}
        d6 = c.rid(next(k for k, v in roles.items() if v == "DR"))
        b6 = c.rid(next(k for k, v in roles.items() if v == "BDR"))
        v3.append(Ether(src=c.mac(n, 1), dst="33:33:00:00:00:05") /
                  IPv6(src=c.link_local(c.mac(n, 1)), dst="ff02::5", hlim=1) /
                  OSPFv3_Hdr(src=c.rid(n), area="0.0.0.0") /
                  OSPFv3_Hello(intid=node_index(c.lab, n), prio=m["prio"], router=d6, backup=b6, options=0x13,
                               neighbors=[c.rid(x) for x in order if x != n and mem[x]["v6"]]))
    p2p = c.segment_of(2)
    pm = p2p["members"]
    pmask = str(ipaddress.ip_network(p2p["net4"]).netmask)
    pt2 = c.point(2)
    p2 = [Ether(src=c.mac(m["node"], pt2["slot"] if m["node"] == pt2["node"] else pt2["peer_slot"]), dst="01:00:5e:00:00:05") /
          IP(src=m["ip4"], dst="224.0.0.5", ttl=1, tos=0xc0) / OSPF_Hdr(src=c.rid(m["node"]), area="0.0.0.0") /
          OSPF_Hello(mask=pmask, prio=1, router="0.0.0.0", backup="0.0.0.0", options=0x12,
                     neighbors=[c.rid(x["node"]) for x in pm if x is not m]) for m in pm]
    seq = _t(steady, 0, 2) + _t(down, 60, 2) + _t(back, 100, 1) + _t(after, 110, 2) + _t(v3, 120, 1)
    return {c.file(1): seq, c.file(2): _t(p2, 0, 5)}


def _b_c04(c):
    """HSRPv2 hellos (both cores, IPv4 and IPv6 groups) and VRRPv3 advertisements of the master on the CORE1 - ACC1
    trunk, in the VLANs the trunk carries."""
    from scapy.all import IP, UDP, Dot1Q, Ether, IPv6
    from scapy.layers.hsrp import HSRPv2
    from scapy.layers.vrrp import VRRPv3
    vlans = c.allowed("CORE1", c.point(1)["slot"])
    pk = []
    for r in c.hsrp_rows(vlans):
        vlan = int(r["ifname"].replace("Vlan", ""))
        vmac = ":".join(r["vmac"].replace(".", "")[i:i + 2] for i in range(0, 12, 2))
        own = c.mac(r["node"])
        if r["proto"] == "hsrp":
            state = 6 if r["role"] == "Active" else 5
            src = vmac if r["role"] == "Active" else own
            if r["af"] == "IPv4":
                pk.append(Ether(src=src, dst="01:00:5e:00:00:66") / Dot1Q(vlan=vlan) /
                          IP(src=r["real"], dst="224.0.0.102", ttl=1) / UDP(sport=1985, dport=1985) /
                          HSRPv2(state=state, group=r["group"], identifier=own, priority=r["prio"], virtualIP=r["vip"]))
            else:
                pk.append(Ether(src=src, dst="33:33:00:00:00:66") / Dot1Q(vlan=vlan) /
                          IPv6(src=c.link_local(own), dst="ff02::66", hlim=255) / UDP(sport=2029, dport=2029) /
                          HSRPv2(state=state, ipVer=6, group=r["group"], identifier=own, priority=r["prio"],
                                 virtualIP=r["vip"]))
        elif r["role"] == "Master":
            pk.append(Ether(src=vmac, dst="01:00:5e:00:00:12") / Dot1Q(vlan=vlan) /
                      IP(src=r["real"], dst="224.0.0.18", ttl=255, proto=112) /
                      VRRPv3(vrid=r["group"], priority=r["prio"], adv=100, addrlist=[r["vip"]]))
    return {c.file(1): _t(pk, 0, 0.25)}


def _b_c05(c):
    """DNS queries of PC1 to DNS1 (CNAME, AAAA, MX, PTR, a forwarded name) and the zone transfer to DNS2."""
    from scapy.all import DNS, DNSQR, DNSRR, IP, TCP, UDP, Ether
    from scapy.layers.dns import DNSRRMX, DNSRRSOA
    d = c.dns()
    zone = d["zone"]
    pc = c.lease("10.10.10.0/24")
    ns1, ns2 = c.addr("DNS1"), c.addr("DNS2")
    fwd = c.lab.data["dns"]["internal"]["forwarders"][0]
    pub = {r["name"]: r for r in d["public"]}
    cn = next(x for x in c.lab.data["dns"]["internal"]["zones"][0]["cnames"] if x["name"] == "portal")
    tgt = f"{cn['target']}.{zone}"
    a = d["rec"](cn["target"], "A")[0]
    aaaa = d["rec"](cn["target"], "AAAA")[0]
    mx = c.lab.data["dns"]["internal"]["zones"][0]["mx"][0]
    web = c.addr("WEB1")
    sport = iter(range(40001, 40100))

    def q(name, qtype, rid, src=pc, dst=ns1, smac="DCSW1", dmac="DNS1", rd=1):
        return (Ether(src=c.mac(smac), dst=c.mac(dmac)) / IP(src=src, dst=dst) / UDP(sport=next(sport), dport=53) /
                DNS(id=rid, rd=rd, qd=DNSQR(qname=name, qtype=qtype)))

    def r(qp, an, aa=1, ra=1, smac="DNS1", dmac="DCSW1"):
        ip, udp, dns = qp[IP], qp[UDP], qp[DNS]
        return (Ether(src=c.mac(smac), dst=c.mac(dmac)) / IP(src=ip.dst, dst=ip.src) / UDP(sport=53, dport=udp.sport) /
                DNS(id=dns.id, qr=1, aa=aa, rd=dns.rd, ra=ra, qd=dns.qd, an=an))

    pk = []
    q1 = q(f"portal.{zone}", "A", 0x1a01)
    pk += [q1, r(q1, [DNSRR(rrname=f"portal.{zone}", type="CNAME", rdata=tgt), DNSRR(rrname=tgt, type="A", rdata=a)])]
    q2 = q(f"portal.{zone}", "AAAA", 0x1a02)
    pk += [q2, r(q2, [DNSRR(rrname=f"portal.{zone}", type="CNAME", rdata=tgt), DNSRR(rrname=tgt, type="AAAA", rdata=aaaa)])]
    q3 = q(zone, "MX", 0x1a03)
    pk += [q3, r(q3, [DNSRRMX(rrname=zone, preference=mx["preference"], exchange=f"{mx['host']}.{zone}")])]
    rev = ipaddress.ip_address(web).reverse_pointer
    q4 = q(rev, "PTR", 0x1a04)
    pk += [q4, r(q4, [DNSRR(rrname=rev, type="PTR", rdata=d["ptr"](web))])]
    name = "web.example.net"
    q5 = q(name, "A", 0x1a05)
    f5 = q(name, "A", 0x7f05, src=ns1, dst=fwd, smac="DNS1", dmac="DCSW1")
    pk += [q5, f5, r(f5, [DNSRR(rrname=name, type="A", rdata=pub[name]["a"])], aa=1, ra=1, smac="DCSW1", dmac="DNS1"),
           r(q5, [DNSRR(rrname=name, type="A", rdata=pub[name]["a"])], aa=0, ra=1)]
    q6 = q(name, "AAAA", 0x1a06)            # BusyBox nslookup asks for A and AAAA
    f6 = q(name, "AAAA", 0x7f06, src=ns1, dst=fwd, smac="DNS1", dmac="DCSW1")
    pk += [q6, f6, r(f6, [DNSRR(rrname=name, type="AAAA", rdata=pub[name]["aaaa"])], aa=1, ra=1, smac="DCSW1", dmac="DNS1"),
           r(q6, [DNSRR(rrname=name, type="AAAA", rdata=pub[name]["aaaa"])], aa=0, ra=1)]
    bind = c.lab.data["services"]["bind"]
    ttl = int(bind["ttl"])
    soa = DNSRRSOA(rrname=zone, ttl=ttl, mname=f"ns1.{zone}", rname=f"{bind['contact']}.{zone}", serial=d["serial"],
                   refresh=bind["soa"]["refresh"], retry=bind["soa"]["retry"], expire=bind["soa"]["expire"],
                   minimum=bind["soa"]["negative_ttl"])
    s1 = q(zone, "SOA", 0x2b01, src=ns2, smac="DNS2", rd=0)
    pk += [s1, r(s1, [soa], ra=1, dmac="DNS2")]
    ax = (Ether(src=c.mac("DNS2"), dst=c.mac("DNS1")) / IP(src=ns2, dst=ns1) /
          TCP(sport=41003, dport=53, flags="PA", seq=1000, ack=5000) / DNS(id=0x2b02, rd=0, qd=DNSQR(qname=zone, qtype="AXFR")))
    recs = []       # every record of the zone file, in file order (services.zone_data)
    for owner, rtype, data in services.zone_data(c.lab)[0]["records"]:
        name = zone if owner == "@" else f"{owner}.{zone}"
        if rtype == "MX":
            pref, host = data.split()
            recs.append(DNSRRMX(rrname=name, ttl=ttl, preference=int(pref), exchange=host.rstrip(".")))
        else:
            recs.append(DNSRR(rrname=name, ttl=ttl, type=rtype, rdata=data.rstrip(".")))
    ans = (Ether(src=c.mac("DNS1"), dst=c.mac("DNS2")) / IP(src=ns1, dst=ns2) /
           TCP(sport=53, dport=41003, flags="PA", seq=5000, ack=1000 + len(ax[TCP].payload)) /
           DNS(id=0x2b02, qr=1, aa=1, qd=DNSQR(qname=zone, qtype="AXFR"), an=[soa] + recs + [soa]))
    pk += [ax, ans]       # scapy adds the two-byte length of DNS over TCP (RFC 1035 4.2.2) itself
    return {c.file(1): _t(pk, 0, 0.05)}


def _b_c06(c):
    """TACACS+ of an SSH login of netadmin to CORE1 from ADMIN1: authentication, authorization and accounting,
    obfuscated with the lab key."""
    from scapy.all import IP, TCP, Ether
    t = c.tacacs()
    key = t["key"]
    user = next(u for u in t["users"] if u["privilege"] == 15)
    nas = c.lab.node["CORE1"]["loopback0"]["ipv4"].split("/")[0]
    port, rem = t["line"], c.addr("ADMIN1")
    pk, seqs = [], {}

    def tcp(src, dst, sport, dport, payload, sid):
        a, b = seqs.setdefault(sid, [1000, 9000])
        if src == nas:
            p = Ether(src=c.mac("DCSW1"), dst=c.mac("TACACS1")) / IP(src=src, dst=dst, ttl=254) / TCP(
                sport=sport, dport=dport, flags="PA", seq=a, ack=b) / payload
            seqs[sid][0] += len(payload)
        else:
            p = Ether(src=c.mac("TACACS1"), dst=c.mac("DCSW1")) / IP(src=src, dst=dst, ttl=64) / TCP(
                sport=sport, dport=dport, flags="PA", seq=b, ack=a) / payload
            seqs[sid][1] += len(payload)
        return p

    def sess(n, steps):
        sport, sid, _, _ = t["sessions"][n]
        for who, ptype, seq, body in steps:
            raw = tacacs_packet(ptype, seq, sid, body, key)
            if who == "nas":
                pk.append(tcp(nas, t["server"], sport, 49, raw, sid))
            else:
                pk.append(tcp(t["server"], nas, 49, sport, raw, sid))

    sess(0, [
        ("nas", 1, 1, tac_authen_start(user["username"], port, rem)),
        ("srv", 1, 2, tac_authen_reply(5, "Password: ", noecho=True)),
        ("nas", 1, 3, tac_authen_continue(user["password"])),
        ("srv", 1, 4, tac_authen_reply(1)),
    ])
    sess(1, [
        ("nas", 2, 1, tac_author_request(user["username"], port, rem, ["service=shell", "cmd*"])),
        ("srv", 2, 2, tac_author_reply(1, [f"priv-lvl={user['privilege']}"])),
    ])
    sess(2, [
        ("nas", 3, 1, tac_acct_request(0x02, user["username"], port, rem, t["acct_exec"])),
        ("srv", 3, 2, tac_acct_reply()),
    ])
    sess(3, [
        ("nas", 3, 1, tac_acct_request(0x04, user["username"], port, rem, t["acct_cmd"])),
        ("srv", 3, 2, tac_acct_reply()),
    ])
    return {c.file(1): _t(pk, 0, 0.1)}


def _b_c07(c):
    """LACPDUs on a member of CORE1 Po1 (active - active with CORE2) and of CORE1 Po2 (active - passive with
    DCSW1), the second one through a member restart."""
    from scapy.all import Ether
    from scapy.contrib.lacp import LACP, SlowProtocol

    def lacpdu(a, a_slot, a_pc, b, b_slot, b_pc, a_state, b_state, partner=True):
        pa, pb = c.port_channel(a, a_pc), c.port_channel(b, b_pc)
        return (Ether(src=c.mac(a, a_slot), dst="01:80:c2:00:00:02", type=0x8809) / SlowProtocol(subtype=1) /
                LACP(actor_system_priority=32768, actor_system=c.mac(a), actor_key=pa["id"], actor_port_priority=32768,
                     actor_port_number=a_slot + 1, actor_state=a_state,
                     partner_system_priority=32768 if partner else 0, partner_system=c.mac(b) if partner else "00:00:00:00:00:00",
                     partner_key=pb["id"] if partner else 0, partner_port_priority=32768 if partner else 0,
                     partner_port_number=b_slot + 1 if partner else 0, partner_state=b_state, collector_max_delay=0))

    def state(active, sync=True, defaulted=False):
        return (0x01 if active else 0) | 0x04 | ((0x08 | 0x10 | 0x20) if sync else 0) | (0x40 if defaulted else 0)

    p1, p2 = c.point(1), c.point(2)
    po1, ppo1 = c.lacp_pair(1)
    act1, pact1 = po1["lacp"] == "active", ppo1["lacp"] == "active"
    po1_frames = [
        lacpdu(p1["node"], p1["slot"], po1["id"], p1["peer"], p1["peer_slot"], ppo1["id"], state(act1), state(pact1)),
        lacpdu(p1["peer"], p1["peer_slot"], ppo1["id"], p1["node"], p1["slot"], po1["id"], state(pact1), state(act1)),
    ]
    po2, ppo2 = c.lacp_pair(2)
    act2, pact2 = po2["lacp"] == "active", ppo2["lacp"] == "active"
    po2_frames = [      # member restart: the active end starts with no partner (defaulted), the passive end answers
        lacpdu(p2["node"], p2["slot"], po2["id"], p2["peer"], p2["peer_slot"], ppo2["id"],
               state(act2, sync=False, defaulted=True), 0, partner=False),
        lacpdu(p2["peer"], p2["peer_slot"], ppo2["id"], p2["node"], p2["slot"], po2["id"], 0x04 | 0x08,
               state(act2, sync=False)),
        lacpdu(p2["node"], p2["slot"], po2["id"], p2["peer"], p2["peer_slot"], ppo2["id"], state(act2), state(pact2)),
        lacpdu(p2["peer"], p2["peer_slot"], ppo2["id"], p2["node"], p2["slot"], po2["id"], state(pact2), state(act2)),
    ]
    return {c.file(1): _t(po1_frames, 0, 0.5), c.file(2): _t(po2_frames, 0, 0.5)}


def _b_c08(c):
    """Rapid PVST+ BPDUs that CORE1 sends on its designated port to ACC1: one SSTP BPDU per allowed VLAN (tagged,
    the native VLAN untagged) with the root bridge of the VLAN."""
    from scapy.all import LLC, SNAP, STP, Dot1Q, Dot3, Ether, Raw
    p = c.point(1)
    native = c.lab.port_profiles[c.lab.iface(c.lab.node["CORE1"], p["slot"])["profile"]].get("native_vlan")
    pk = []
    for vlan in c.allowed("CORE1", p["slot"]):
        root = c.stp_root(vlan)
        rprio = c.stp_priority(root, vlan)
        bprio = c.stp_priority("CORE1", vlan)
        cost = 0 if root == "CORE1" else 56
        bpdu = (LLC(dsap=0xAA, ssap=0xAA, ctrl=3) / SNAP(OUI=0x00000C, code=0x010B) /
                STP(proto=0, version=2, bpdutype=2, bpduflags=0x3C, rootid=rprio + vlan, rootmac=c.mac(root),
                    pathcost=cost, bridgeid=bprio + vlan, bridgemac=c.mac("CORE1"), portid=0x8000 + p["slot"] + 1,
                    age=0 if root == "CORE1" else 1, maxage=20, hellotime=2, fwddelay=15) /
                Raw(b"\x00" + b"\x00\x00\x00\x02" + vlan.to_bytes(2, "big")))
        src = c.mac("CORE1", p["slot"])
        if vlan == native:      # the native VLAN's BPDU leaves untagged (802.3 length field)
            frame = Dot3(src=src, dst="01:00:0c:cc:cc:cd") / bpdu
        else:                   # 802.1Q tag whose type field carries the 802.3 length of the LLC frame
            frame = Ether(src=src, dst="01:00:0c:cc:cc:cd", type=0x8100) / Dot1Q(vlan=vlan, type=len(bytes(bpdu))) / bpdu
        pk.append(frame)
    return {c.file(1): _t(pk, 0, 0.1)}


def _b_c09(c):
    """IPv6 neighbour discovery of V6HOST1 after a link restart: DAD for the link-local and the SLAAC address, the
    router solicitation and the router advertisement of the HSRP active router (virtual link-local)."""
    from scapy.all import Ether, IPv6
    from scapy.layers.inet6 import (ICMPv6ND_NS, ICMPv6ND_RA, ICMPv6ND_RS, ICMPv6NDOptMTU, ICMPv6NDOptPrefixInfo,
                                    ICMPv6NDOptSrcLLAddr)
    host = "V6HOST1"
    hmac = c.mac(host)
    svi = c.svi("CORE1", 10)
    prefix = str(ipaddress.ip_interface(svi["ipv6"]).network)
    row = next(r for r in c.fhrp(["CORE1", "CORE2"]) if r["af"] == "IPv6" and r["role"] == "Active")
    vmac = ":".join(row["vmac"].replace(".", "")[i:i + 2] for i in range(0, 12, 2))
    ll = c.link_local(hmac)
    gua = c.slaac(prefix, hmac)

    def ns(target):
        snm = c.solicited_node(target)
        return Ether(src=hmac, dst=c.mcast_mac(snm)) / IPv6(src="::", dst=snm, hlim=255) / ICMPv6ND_NS(tgt=target)

    pk = [
        ns(ll),
        Ether(src=hmac, dst="33:33:00:00:00:02") / IPv6(src=ll, dst="ff02::2", hlim=255) / ICMPv6ND_RS() /
        ICMPv6NDOptSrcLLAddr(lladdr=hmac),
        Ether(src=vmac, dst="33:33:00:00:00:01") / IPv6(src=row["vip"], dst="ff02::1", hlim=255) /
        ICMPv6ND_RA(chlim=64, M=0, O=0, routerlifetime=1800, reachabletime=0, retranstimer=0) /
        ICMPv6NDOptSrcLLAddr(lladdr=vmac) / ICMPv6NDOptMTU(mtu=1500) /
        ICMPv6NDOptPrefixInfo(prefix=prefix.split("/")[0], prefixlen=64, L=1, A=1, validlifetime=2592000,
                              preferredlifetime=604800),
        ns(gua),
    ]
    return {c.file(1): _t(pk, 0, 0.5)}


def _b_c10(c):
    """PAT of PC1 on EDGE1 (inside VLAN 900 link, outside link to ISP1) and the static NAT of WEB-DMZ for REMOTE1."""
    from scapy.all import ICMP, IP, TCP, Ether
    n = c.nat()
    ns = c.nat_sample
    pc = c.lease("10.10.10.0/24")
    pub = c.addr("PUB-WEB")
    web_in = c.addr("WEB-DMZ")
    st = n["statics"][0]["outside"]
    remote = c.nat("SOHO1")["outside_ip"]
    p1, p2, p3 = c.point(1), c.point(2), c.point(3)
    e_in, e_out, e_dmz = c.mac(p1["peer"], p1["peer_slot"]), c.mac(p2["node"], p2["slot"]), c.mac(p3["node"], p3["slot"])
    core, isp, dmz = c.mac(p1["node"]), c.mac(p2["peer"], p2["peer_slot"]), c.mac(p3["peer"])
    inside = [
        Ether(src=core, dst=e_in) / IP(src=pc, dst=pub, ttl=63) / ICMP(type=8, id=ns["icmp_id"], seq=1),
        Ether(src=e_in, dst=core) / IP(src=pub, dst=pc, ttl=61) / ICMP(type=0, id=ns["icmp_id"], seq=1),
        Ether(src=core, dst=e_in) / IP(src=pc, dst=pub, ttl=63) / TCP(sport=ns["pc_port"], dport=80, flags="S"),
    ]
    outside = [
        Ether(src=e_out, dst=isp) / IP(src=n["outside_ip"], dst=pub, ttl=62) / ICMP(type=8, id=ns["icmp_id"], seq=1),
        Ether(src=isp, dst=e_out) / IP(src=pub, dst=n["outside_ip"], ttl=62) / ICMP(type=0, id=ns["icmp_id"], seq=1),
        Ether(src=e_out, dst=isp) / IP(src=n["outside_ip"], dst=pub, ttl=62) / TCP(sport=ns["pc_port"], dport=80, flags="S"),
        Ether(src=isp, dst=e_out) / IP(src=remote, dst=st, ttl=61) / TCP(sport=ns["remote_port"], dport=80, flags="S"),
        Ether(src=e_out, dst=isp) / IP(src=st, dst=remote, ttl=63) / TCP(sport=80, dport=ns["remote_port"], flags="SA"),
    ]
    dmz_frames = [
        Ether(src=e_dmz, dst=dmz) / IP(src=remote, dst=web_in, ttl=60) / TCP(sport=ns["remote_port"], dport=80, flags="S"),
        Ether(src=dmz, dst=e_dmz) / IP(src=web_in, dst=remote, ttl=64) / TCP(sport=80, dport=ns["remote_port"], flags="SA"),
    ]
    return {c.file(1): _t(inside, 0, 0.2), c.file(2): _t(outside, 0.05, 0.2), c.file(3): _t(dmz_frames, 0.6, 0.1)}


BUILDERS = {"C01": _b_c01, "C02": _b_c02, "C03": _b_c03, "C04": _b_c04, "C05": _b_c05, "C06": _b_c06, "C07": _b_c07,
            "C08": _b_c08, "C09": _b_c09, "C10": _b_c10}


def write_pcaps(lab, files, root, cid, out_dir):
    """Write the synthetic frames of one exercise as pcap files into out_dir (gate G48, debugging); returns the paths."""
    from scapy.all import wrpcap
    from pathlib import Path
    out = []
    for name, pkts in frames(lab, files, root, cid).items():
        path = Path(out_dir) / name
        wrpcap(str(path), pkts)
        out.append(path)
    return out

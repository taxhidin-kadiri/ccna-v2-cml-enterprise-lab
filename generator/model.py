"""Read-only model of inventory/lab.yml and inventory/blueprint.yml.

build.py (renders files) and validate.py (spec §9 gates) both use this module,
so the two never disagree about names, addresses or interface labels.
Standard library + PyYAML only. Nothing here writes files.
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
PENDING = "PENDING-REF-EXPORT"
CONFIRM = "CONFIRM-IN-CML"   # a value REF-EXPORT.yaml cannot give; closed on the owner's CML (D-132)
LINUX_KINDS = {"linux", "container"}


def ip_if(value):
    """'10.0.0.1/30' -> ip_interface, anything else (dhcp, slaac, None) -> None."""
    if not isinstance(value, str) or "/" not in value:
        return None
    return ipaddress.ip_interface(value)


def parse_range(text):
    """'10.0.0.1-10.0.0.9' or '10.0.0.1' -> (first, last) ip_address objects."""
    first, _, last = str(text).partition("-")
    a = ipaddress.ip_address(first.strip())
    b = ipaddress.ip_address(last.strip()) if last else a
    return a, b


@dataclass
class Subnet:
    id: str
    site: str
    vlan: int | None
    net4: ipaddress.IPv4Network | None
    net6: ipaddress.IPv6Network | None
    gw4: str | None
    gw6: str | None
    ospf: str
    purpose: str
    slaac: bool
    raw: dict

    @classmethod
    def from_raw(cls, raw):
        return cls(
            id=raw["id"],
            site=raw["site"],
            vlan=raw.get("vlan"),
            net4=ipaddress.ip_network(raw["ipv4"]) if raw.get("ipv4") else None,
            net6=ipaddress.ip_network(raw["ipv6"]) if raw.get("ipv6") else None,
            gw4=raw.get("gw4"),
            gw6=raw.get("gw6"),
            ospf=raw.get("ospf", "none"),
            purpose=str(raw.get("purpose", "")),
            slaac=bool(raw.get("slaac", False)),
            raw=raw,
        )


@dataclass
class L3If:
    """One layer-3 interface (physical, SVI, port-channel, subinterface, ...)."""

    node: str
    name: str
    kind: str  # loopback phys svi po subif host-subif tunnel bond-vlan vm wireless oob
    slot: int | None
    ipv4: object | None  # IPv4Interface
    ipv4_mode: str | None  # static | dhcp | None
    ipv6: object | None  # IPv6Interface
    ipv6_mode: str | None  # static | slaac | slaac-eui64 | eui64 | None
    ipv6_prefix: object | None  # IPv6Network for eui64
    ipv6_ll: str | None
    ospf: dict | None
    fhrp: dict | None
    acl_in: str | None
    acl_out: str | None
    nat: str | None
    helper: list = field(default_factory=list)
    relay_trusted: bool = False
    gw4: str | None = None
    gw6: str | None = None
    desc: str = ""
    vlan: int | None = None


class Lab:
    def __init__(self, data, blueprint):
        self.data = data
        self.bp = blueprint
        self.meta = data["meta"]
        self.limits = data["limits"]
        self.platforms = data["platforms"]
        self.nodes = data["nodes"]
        self.node = {n["name"]: n for n in self.nodes}
        self.vlans = {v["id"]: v for v in data["vlans"]}
        self.sites = {s["id"]: s for s in data["sites"]}
        self.subnets = [Subnet.from_raw(s) for s in data["subnets"]]
        self.subnet = {s.id: s for s in self.subnets}
        self.acls = data["acls"]
        self.profiles = data["profiles"]
        self.port_profiles = data["port_profiles"]
        self.links = data["links"]
        self.leaves = [leaf["id"] for leaf in blueprint["leaves"]]
        self.leaf = {leaf["id"]: leaf for leaf in blueprint["leaves"]}
        self._peer = {}
        for idx, link in enumerate(self.links, start=1):
            a, b = tuple(link["a"]), tuple(link["b"])
            self._peer.setdefault(a, []).append((b, idx))
            self._peer.setdefault(b, []).append((a, idx))
        self._l3 = None

    # ------------------------------------------------------------ platform facts
    def plat(self, node):
        return self.platforms[node["platform"]]

    def ram(self, node):
        return int(node.get("ram_mib", self.plat(node)["ram_mib"]))

    def vcpus(self, node):
        return int(node.get("vcpus", self.plat(node)["vcpus"]))

    def counted(self, node):
        return bool(self.plat(node).get("counted"))

    def kind(self, node):
        return self.plat(node)["kind"]

    def is_cisco(self, node):
        return self.kind(node) == "cisco"

    def is_ios(self, node):
        return node["platform"] in ("iol", "iol-l2")

    def label(self, node, slot):
        """Interface label of a slot from the platform pattern (REF-EXPORT.yaml, D-132), or 'slotN' without one."""
        return label_for(self.plat(node), slot)

    def label_source(self, node, slot):
        """Where the label of a slot comes from: ref-export (default interface in the export),
        documented (an extension source covers it) or the platform status when neither holds."""
        il = self.plat(node).get("interface_label") or {}
        if il.get("status") == "ref-export" and slot < int(il.get("ref_export_slots") or 0):
            return "ref-export"
        if il.get("status") == "ref-export" and il.get("extension_sources"):
            return "documented"
        return str(il.get("status") or PENDING)

    def cml_priority(self, node):
        """CML node priority for node staging: wave 1 = 60 ... wave 6 = 10, higher starts first (D-133)."""
        return 70 - 10 * int(node["boot"]["wave"])

    # ------------------------------------------------------------ links
    def peers(self, name, slot):
        return self._peer.get((name, slot), [])

    def peer(self, name, slot):
        found = self.peers(name, slot)
        return found[0][0] if found else (None, None)

    def iface(self, node, slot):
        for itf in node.get("interfaces", []):
            if itf["slot"] == slot:
                return itf
        return None

    # ------------------------------------------------------------ L2 view
    def port_channel(self, node, pc_id):
        for pc in node.get("port_channels", []):
            if pc["id"] == pc_id:
                return pc
        return None

    def l2cfg(self, node, slot):
        """Effective switchport settings: port profile merged with overrides.

        Port-channel members inherit the settings of their port-channel.
        Returns None for routed ports and ports without a profile.
        """
        itf = self.iface(node, slot)
        if itf is None:
            return None
        src = itf
        if "channel_group" in itf:
            pc = self.port_channel(node, itf["channel_group"])
            if pc is None or pc.get("type") != "l2":
                return None
            src = pc
        if "profile" in src:
            cfg = dict(self.port_profiles[src["profile"]])
            cfg["profile"] = src["profile"]
        elif src.get("mode") == "trunk":
            cfg = {"mode": "trunk"}
        else:
            return None
        for key in ("allowed_vlans", "access_vlan", "native_vlan", "voice_vlan"):
            if key in src:
                cfg[key] = src[key]
            elif key in itf:
                cfg[key] = itf[key]
        return cfg

    # ------------------------------------------------------------ L3 view
    def l3_interfaces(self, node):
        name = node["name"]
        out = []

        def mk(ifname, kind, src, slot=None, vlan=None):
            v4 = src.get("ipv4")
            v6 = src.get("ipv6")
            ipv6_mode = None
            if isinstance(v6, str) and "/" in v6:
                ipv6_mode = "static"
            elif v6 in ("slaac", "slaac-eui64"):
                ipv6_mode = v6
            prefix = None
            if src.get("ipv6_eui64"):
                ipv6_mode = "eui64"
                prefix = ipaddress.ip_network(src["ipv6_eui64"])
            return L3If(
                node=name,
                name=ifname,
                kind=kind,
                slot=slot,
                ipv4=ip_if(v4),
                ipv4_mode="dhcp" if v4 == "dhcp" else ("static" if ip_if(v4) else None),
                ipv6=ip_if(v6),
                ipv6_mode=ipv6_mode,
                ipv6_prefix=prefix,
                ipv6_ll=src.get("ipv6_ll"),
                ospf=src.get("ospf"),
                fhrp=src.get("fhrp"),
                acl_in=src.get("acl_in"),
                acl_out=src.get("acl_out"),
                nat=src.get("nat"),
                helper=list(src.get("helper", [])),
                relay_trusted=bool(src.get("relay_trusted", False)),
                gw4=src.get("gw4"),
                gw6=src.get("gw6"),
                desc=str(src.get("desc", "")),
                vlan=vlan,
            )

        if node.get("loopback0"):
            out.append(mk("Loopback0", "loopback", node["loopback0"]))
        for itf in node.get("interfaces", []):
            label = self.label(node, itf["slot"])
            has_l3 = any(k in itf for k in ("ipv4", "ipv6", "ipv6_eui64"))
            if itf.get("oob"):
                out.append(mk(label, "oob", itf, slot=itf["slot"]))
            elif has_l3:
                out.append(mk(label, "phys", itf, slot=itf["slot"]))
            for sub in itf.get("subinterfaces", []):
                if sub.get("bridge_only"):
                    continue
                out.append(mk(f"{label}.{sub['vlan']}", "host-subif", sub, slot=itf["slot"], vlan=sub["vlan"]))
        for pc in node.get("port_channels", []):
            if pc.get("type") == "l3":
                out.append(mk(f"Port-channel{pc['id']}", "po", pc))
        for svi in node.get("svis", []):
            out.append(mk(f"Vlan{svi['vlan']}", "svi", svi, vlan=svi["vlan"]))
        for sub in node.get("subinterfaces", []):
            parent = self.label(node, sub["parent_slot"])
            out.append(mk(f"{parent}.{sub['vlan']}", "subif", sub, slot=sub["parent_slot"], vlan=sub["vlan"]))
        for tun in node.get("tunnels", []):
            out.append(mk(f"Tunnel{tun['id']}", "tunnel", tun))
        for bond in node.get("bonds", []):
            for bv in bond.get("vlans", []):
                out.append(mk(f"{bond['name']}.{bv['vlan']}", "bond-vlan", bv, vlan=bv["vlan"]))
        for vm in node.get("vms", []):
            out.append(mk(vm["name"], "vm", vm, vlan=vm.get("vlan")))
        if node.get("wireless"):
            w = node["wireless"]
            out.append(mk(f"wireless ({w['ssid']})", "wireless", w))
        return out

    def all_l3(self):
        if self._l3 is None:
            self._l3 = [i for n in self.nodes for i in self.l3_interfaces(n)]
        return self._l3

    def subnet_of(self, addr):
        """Most specific plan subnet that contains an address (str or ip object)."""
        ip = ipaddress.ip_address(str(addr).split("/")[0])
        best = None
        for s in self.subnets:
            net = s.net4 if ip.version == 4 else s.net6
            if net is not None and ip in net:
                if best is None or net.prefixlen > (best.net4 if ip.version == 4 else best.net6).prefixlen:
                    best = s
        return best

    def nat_globals(self):
        """{global_ip: (router, inside_ip)} for every static NAT entry."""
        out = {}
        for n in self.nodes:
            for st in (n.get("nat") or {}).get("static", []) or []:
                out[str(st["outside"])] = (n["name"], str(st["inside"]))
        return out

    def owner_of(self, addr):
        """Node names that own an address (interface address or static NAT global)."""
        addr = str(addr)
        owners = set()
        for i in self.all_l3():
            for ipi in (i.ipv4, i.ipv6):
                if ipi is not None and str(ipi.ip) == addr:
                    owners.add(i.node)
        nat = self.nat_globals()
        if addr in nat:
            owners |= self.owner_of(nat[addr][1])
        return owners

    def node_addresses(self, name):
        found = set()
        for i in self.all_l3():
            if i.node != name:
                continue
            for ipi in (i.ipv4, i.ipv6):
                if ipi is not None:
                    found.add(str(ipi.ip))
        return found

    def vips(self):
        """[(node, ifname, family, vip, fhrp dict)] for every FHRP member."""
        out = []
        for i in self.all_l3():
            if i.fhrp:
                out.append((i.node, i.name, 4, str(i.fhrp["vip"]), i.fhrp))
                if i.fhrp.get("ipv6_vip"):
                    out.append((i.node, i.name, 6, str(i.fhrp["ipv6_vip"]), i.fhrp))
        return out

    def site_vlan_subnet(self, site, vlan):
        for s in self.subnets:
            if s.site == site and s.vlan == vlan:
                return s
        return None

    def wave_totals(self):
        waves = {}
        for n in self.nodes:
            w = n["boot"]["wave"]
            t = waves.setdefault(w, {"nodes": 0, "ram_mib": 0, "vcpus": 0})
            t["nodes"] += 1
            t["ram_mib"] += self.ram(n)
            t["vcpus"] += self.vcpus(n)
        return dict(sorted(waves.items()))

    def totals(self):
        return {
            "nodes": len(self.nodes),
            "counted": sum(1 for n in self.nodes if self.counted(n)),
            "ram_mib": sum(self.ram(n) for n in self.nodes),
            "vcpus": sum(self.vcpus(n) for n in self.nodes),
            "ram_worst_mib": sum(self.fallback_ram(n) for n in self.nodes),
            "fallback_nodes": sum(1 for n in self.nodes if self.fallback_ram(n) != self.ram(n)),
            "counted_worst": sum(1 for n in self.nodes if self.counted(n) or self.licence_undocumented(n)),
        }

    def licence_undocumented(self, n):
        """Spec §2 leaves the licence counting of Kali and the container node types undocumented."""
        return bool(self.plat(n).get("licence_unconfirmed"))

    def fallback_ram(self, n):
        """RAM of a node on its spec §5 fallback platform (container image missing or unstable -> Ubuntu + package)."""
        p = self.plat(n)
        if p.get("fallback_platform") and "fallback_ram_mib" in p:
            return p["fallback_ram_mib"]
        return self.ram(n)


def load(root=ROOT):
    root = Path(root)
    data = yaml.safe_load((root / "inventory" / "lab.yml").read_text(encoding="utf-8"))
    bp = yaml.safe_load((root / "inventory" / "blueprint.yml").read_text(encoding="utf-8"))
    return Lab(data, bp)


def label_for(platform, slot):
    """Label of a slot from a platform's interface_label.pattern. Placeholders: s4 = slot div 4,
    m4 = slot mod 4, n0 = slot, n1 = slot + 1, n2 = slot + 2. A pattern without placeholders is a fixed label."""
    pattern = (platform.get("interface_label") or {}).get("pattern")
    if not pattern:
        return f"slot{slot}"
    return pattern.format(s4=slot // 4, m4=slot % 4, n0=slot, n1=slot + 1, n2=slot + 2)


def pending_items(data, path="", marker=PENDING):
    """Yield (dotted path, value) for every value equal to marker (default PENDING-REF-EXPORT)."""
    if isinstance(data, dict):
        for k, v in data.items():
            yield from pending_items(v, f"{path}.{k}" if path else str(k), marker)
    elif isinstance(data, list):
        for idx, v in enumerate(data):
            key = v.get("name", v.get("id", idx)) if isinstance(v, dict) else idx
            yield from pending_items(v, f"{path}[{key}]", marker)
    elif data == marker:
        yield path, data

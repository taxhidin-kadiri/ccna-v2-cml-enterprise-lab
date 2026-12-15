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
]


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

    def why(self, line):
        return why(line)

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
        ctx = ModuleContext(lab, m, meta, files, root)
        for doc in DOCS:
            tpl = f"{TEMPLATE_DIR}/{mid}/{doc}.j2"
            text = env.get_template(tpl).render(c=ctx)
            out[f"labs/{m['dir']}/{doc}"] = tidy_md(text)
    return out

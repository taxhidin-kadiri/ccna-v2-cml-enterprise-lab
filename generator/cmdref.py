"""Command Reference (docs/src/02-Command-Reference/, S5-2): every command of the lab, grouped by blueprint leaf.

The registry (generator/templates/guides/02-Command-Reference/domain-N.yml) holds what a person has to write: the
syntax of each command, what the output shows, symptoms. Everything about the lab is looked up, not written: which
devices use a command, the example line, the configuration block of a device, the expected value of a check. The
corpus is every command line of the generated files (configurations, module start states, labs, tickets, captures,
Ansible exercises, playbook variables). A command of the corpus without a syntax row stops the build (D-273), and
gate G54 repeats that check on the finished documents.
"""
import json
import re
import shlex
from collections import OrderedDict

import yaml

import mddoc
import modules

GUIDE = "02-Command-Reference"
BASE = f"docs/src/{GUIDE}"
SUPPORT = "6"            # chapter of the commands outside the 52 leaves
CONFIG_HEAD = ["Command", "Mode", "What it does in this lab", "Used on"]
VERIFY_HEAD = ["Command", "What it shows", "In this lab"]
TROUBLE_HEAD = ["What you see", "Command that reveals it", "Cause and fix"]


class CmdRefError(ValueError):
    pass


# ------------------------------------------------------------------ modes
# key: (name in the tables, IOS prompt or shell, the command that enters the mode, pattern of the header line)
MODES = OrderedDict([
    ("exec", ("privileged EXEC", "#", "`enable`, or a login with privilege level 15", None)),
    ("config", ("global", "(config)#", "`configure terminal`", None)),
    ("if", ("interface", "(config-if)#", "`interface <interface>`", r"^interface [^.]+$")),
    ("subif", ("subinterface", "(config-subif)#", "`interface <interface>.<number>`", r"^interface \S+\.\d+$")),
    ("vrrp", ("VRRP group", "(config-if-vrrp)#", "`vrrp <group> address-family {ipv4 | ipv6}`", r"^vrrp \d+ address-family ")),
    ("vlan", ("VLAN", "(config-vlan)#", "`vlan <vlan>`", r"^vlan \d+$")),
    ("line", ("line", "(config-line)#", "`line {con 0 | vty 0 4}`", r"^line ")),
    ("dhcp", ("DHCP pool", "(dhcp-config)#", "`ip dhcp pool <name>`", r"^ip dhcp pool ")),
    ("router", ("OSPFv2 process", "(config-router)#", "`router ospf <process>`", r"^router ospf ")),
    ("rtr", ("OSPFv3 process", "(config-rtr)#", "`ipv6 router ospf <process>`", r"^ipv6 router ospf ")),
    ("std-nacl", ("standard ACL", "(config-std-nacl)#", "`ip access-list standard <acl>`", r"^ip access-list standard ")),
    ("ext-nacl", ("extended ACL", "(config-ext-nacl)#", "`ip access-list extended <acl>`", r"^ip access-list extended ")),
    ("tacacs", ("TACACS+ server", "(config-server-tacacs)#", "`tacacs server <name>`", r"^tacacs server ")),
    ("radius", ("RADIUS server", "(config-radius-server)#", "`radius server <name>`", r"^radius server ")),
    ("sg-tacacs", ("TACACS+ server group", "(config-sg-tacacs+)#", "`aaa group server tacacs+ <name>`", r"^aaa group server tacacs\+ ")),
    ("sg-radius", ("RADIUS server group", "(config-sg-radius)#", "`aaa group server radius <name>`", r"^aaa group server radius ")),
    ("ike-prop", ("IKEv2 proposal", "(config-ikev2-proposal)#", "`crypto ikev2 proposal <name>`", r"^crypto ikev2 proposal ")),
    ("ike-pol", ("IKEv2 policy", "(config-ikev2-policy)#", "`crypto ikev2 policy <name>`", r"^crypto ikev2 policy ")),
    ("ike-key", ("IKEv2 keyring", "(config-ikev2-keyring)#", "`crypto ikev2 keyring <name>`", r"^crypto ikev2 keyring ")),
    ("ike-peer", ("IKEv2 keyring peer", "(config-ikev2-keyring-peer)#", "`peer <name>`", r"^peer ")),
    ("ike-prof", ("IKEv2 profile", "(config-ikev2-profile)#", "`crypto ikev2 profile <name>`", r"^crypto ikev2 profile ")),
    ("trans", ("transform set", "(cfg-crypto-trans)#", "`crypto ipsec transform-set <name> ...`", r"^crypto ipsec transform-set ")),
    ("ipsec", ("IPsec profile", "(ipsec-profile)#", "`crypto ipsec profile <name>`", r"^crypto ipsec profile ")),
    ("raguard", ("RA guard policy", "(config-nd-raguard)#", "`ipv6 nd raguard policy <name>`", r"^ipv6 nd raguard policy ")),
    ("wlan", ("WLAN", "(config-wlan)#", "`wlan <name> <wlan-id> <ssid>`", r"^wlan ")),
    ("wpol", ("wireless policy profile", "(config-wireless-policy)#", "`wireless profile policy <name>`", r"^wireless profile policy ")),
    ("wtag", ("policy tag", "(config-policy-tag)#", "`wireless tag policy <name>`", r"^wireless tag policy ")),
    ("ap", ("AP tag", "(config-ap-tag)#", "`ap <mac>`", r"^ap ")),
    ("host", ("Linux shell", "$ or #", "the console or an SSH session of a host", None)),
])
MODE_KEY = {v[0]: k for k, v in MODES.items()}
CONFIG_MODES = [k for k in MODES if k not in ("exec", "host")]

# ------------------------------------------------------------------ placeholders
IPV4 = r"\d{1,3}(?:\.\d{1,3}){3}"
IPV6 = r"[0-9A-Fa-f]*:[0-9A-Fa-f:]*"
NUM = r"\d+"
WORD = "[^\x1f]+"
# name: (pattern of the value, meaning); names of several forms share one line in the printed table
PLACEHOLDERS = OrderedDict([
    ("interface", (r"(?:Ethernet|GigabitEthernet|Loopback|Vlan|Port-channel|Tunnel)\d\S*", "interface name in full, for example `Ethernet0/2` or `Vlan10`")),
    ("ip", (IPV4, "IPv4 address")),
    ("mask", (IPV4, "subnet mask, for example `255.255.255.0`")),
    ("source", (None, "source of an access list entry: `any`, `host <ip>` or `<ip> <wildcard>`")),
    ("target", (None, "destination of an access list entry, in the same three forms")),
    ("wildcard", (IPV4, "wildcard mask: the inverted subnet mask, for example `0.0.0.255`")),
    ("prefix", (IPV4 + r"/\d+", "IPv4 address with a prefix length (Linux)")),
    ("ipv6", (IPV6, "IPv6 address")),
    ("ipv6-prefix", (IPV6 + r"/\d+", "IPv6 prefix or address with its length")),
    ("destination", (WORD, "IPv4 or IPv6 address, or a DNS name")),
    ("vlan", (NUM, "VLAN ID")),
    ("vlan-list", (r"\d[\d,-]*", "VLAN IDs, for example `10,20,30`")),
    ("group", (NUM, "number of a channel, HSRP, VRRP or Diffie-Hellman group")),
    ("process", (NUM, "OSPF process number, local to the device")),
    ("area", (NUM, "OSPF area")),
    ("number", (NUM, "a number; the text beside it says of what")),
    ("seconds", (NUM, "time in seconds")),
    ("minutes", (NUM, "time in minutes")),
    ("percent", (r"\d+(?:\.\d+)?", "percentage of the link speed")),
    ("ad", (NUM, "administrative distance")),
    ("severity", (r"[0-7]|[a-z]+", "syslog severity: name or number 0 to 7")),
    ("sequence", (NUM, "sequence number of an ACL entry")),
    ("mac", (WORD, "MAC address")),
    ("name", (WORD, "a name you choose; it is case-sensitive")),
    ("acl", (WORD, "number or name of an access list")),
    ("user", (WORD, "username")),
    ("password", (WORD, "password or key (lab-only values here)")),
    ("community", (WORD, "SNMP community string (lab-only value here)")),
    ("ssid", (WORD, "name of the wireless network")),
    ("hex", (WORD, "hexadecimal value")),
    ("domain", (WORD, "domain name")),
    ("port", (WORD, "TCP or UDP port: number or name such as `www`")),
    ("file", (WORD, "file name, with its path or file system")),
    ("url", (r"[a-z]+:[^\x1f]*", "address of a file or a page, for example `scp://user@host/path`")),
    ("oid", (WORD, "SNMP object identifier")),
    ("dev", (WORD, "network interface of a Linux host, for example `eth0`")),
    ("host", (WORD, "name or address of a host")),
    ("ns", (WORD, "network namespace: here a virtual machine of HV1")),
    ("type", (WORD, "DNS record type")),
    ("pattern", ("[^\x1f-][^\x1f]*", "search text, display filter or Ansible host pattern")),
    ("module", (WORD, "Ansible module name")),
    ("arguments", (WORD, "module arguments in quotes")),
    ("variable", (WORD, "`name=value` pair")),
    ("option", ("[-+][^\x1f]*", "a command option")),
    ("script", (WORD, "shell command in quotes")),
    ("text", (r".+", "free text up to the end of the line")),
    ("mode", (WORD, "file mode or value")),
])
WILD = "\x00"            # a <placeholder> the lab documents leave to the reader


def tokens(cmd, host):
    cmd = re.sub(r"<[^<>\n]{1,70}>", WILD, cmd) if re.search(r"<[^<>\n]{1,70}>", cmd) else cmd
    if host:
        try:
            return shlex.split(cmd)
        except ValueError as exc:
            raise CmdRefError(f"{cmd!r}: {exc}") from exc
    return cmd.split()


SEP = "\x1f"             # joins the words of a command, so that a quoted argument with spaces stays one word
# Address of an access list entry: three forms that would make the printed lines unreadable.
MACROS = {"<source>": "{any | host <ip> | <ip> <wildcard>}", "<target>": "{any | host <ip> | <ip> <wildcard>}"}
TOKEN_RE = re.compile(r"[{}\[\]]|\.\.\.| \| | +|<[a-z0-9-]+>|[^ {}\[\]<.]+|[<.]")


def parse(syntax):
    """`ping <ip> [repeat <number>]` -> tree: words, " ", placeholders and ("opt" | "alt", [alternatives], repeated)."""
    for name, form in MACROS.items():
        syntax = syntax.replace(name, form)
    toks, pos = TOKEN_RE.findall(syntax), 0

    def seq(closer):
        nonlocal pos
        alts, out = [], []
        while pos < len(toks):
            t = toks[pos]
            pos += 1
            if t == closer:
                return alts + [out]
            if t in "{[":
                kind = ("opt", "]") if t == "[" else ("alt", "}")
                out.append([kind[0], seq(kind[1]), False])
            elif t == "..." and out and (isinstance(out[-1], list) or out[-1].startswith("<")):
                if isinstance(out[-1], list):
                    out[-1][2] = True
                else:
                    out[-1] = ["alt", [[out[-1]]], True]
            elif t == " | " and closer:
                alts, out = alts + [out], []
            else:
                out += [" ", "|", " "] if t == " | " else [" "] if not t.strip() else [t]
        if closer:
            raise CmdRefError(f"syntax {syntax!r}: {closer} is missing")
        return [out]

    return seq(None)[0]


def node_re(node):
    if isinstance(node, list):
        return "(?:" + "|".join(seq_re(a) for a in node[1]) + ")"
    if node == " ":
        return SEP
    if re.fullmatch(r"<[a-z0-9-]+>", node):
        if node[1:-1] not in PLACEHOLDERS:
            raise CmdRefError(f"unknown placeholder {node} (cmdref.PLACEHOLDERS)")
        return f"(?:{PLACEHOLDERS[node[1:-1]][0]}|[^{SEP}]*{WILD}[^{SEP}]*)"
    return re.escape(node.replace('"', ""))


def seq_re(nodes):
    """Regular expression of a node list; an optional group takes the space beside it along."""
    out, i = "", 0
    while i < len(nodes):
        n = nodes[i]
        opt = isinstance(n, list) and n[0] == "opt"
        nxt = nodes[i + 1] if i + 1 < len(nodes) else None
        if n == " " and isinstance(nxt, list) and nxt[0] == "opt":
            out += f"(?:{SEP}{node_re(nxt)}){'*' if nxt[2] else '?'}"
            i += 2
        elif opt and i == 0 and nxt == " ":
            out += f"(?:{node_re(n)}{SEP})?"
            i += 2
        else:
            body = node_re(n)
            if isinstance(n, list) and n[2]:
                body += f"(?:{SEP}{body})*"
            out += body + ("?" if opt else "")
            i += 1
    return out


class Syntax:
    """A printed syntax and the matcher built from the same string."""

    def __init__(self, text, host=False):
        self.text, self.host = text, host
        nodes = parse(text)
        self.full = re.compile(seq_re(nodes), re.S)
        cuts = [i for i, n in enumerate(nodes) if n == " "]
        self.start = re.compile("|".join(f"(?:{seq_re(nodes[:i])})" for i in cuts) or "(?!)", re.S)

    def fits(self, toks, prefix=False):
        line = SEP.join(toks)
        return bool(self.full.fullmatch(line) or (prefix and self.start.fullmatch(line)))


# ------------------------------------------------------------------ corpus: every command of the generated files
class Use:
    __slots__ = ("mode", "cmd", "dev", "ctx", "tag", "golden", "toks")

    def __init__(self, mode, cmd, dev, ctx, tag, golden=False):
        self.mode, self.cmd, self.dev, self.ctx, self.tag, self.golden = mode, cmd, dev, ctx, tag, golden
        self.toks = tokens(cmd, mode == "host")


HEADERS = [(k, re.compile(v[3])) for k, v in MODES.items() if v[3]]
PROMPT_RE = re.compile(r"^(?P<dev>[A-Z][A-Z0-9-]*)(?:\((?P<mode>[\w+-]+)\))?# ?(?P<cmd>\S.*)$")
SHELL_RE = re.compile(r"^(?:(?P<user>[a-z][\w-]*)@)?(?P<host>[A-Z][A-Z0-9-]*|[a-z][a-z0-9]*):(?P<path>~\S*|/\S*)[#$] (?P<cmd>.+)$")
HOST_CONFIG = ("ip", "udhcpc", "ifconfig", "route", "sysctl")
SECTION_RE = re.compile(r"^! ===== (\S+?)(?::.*)? =====$")
# Commands that are wrong on purpose: exercises about error handling. They are the only lines without a syntax row.
DELIBERATE = {"show ip ospf neighbour": "typing error for the error handling tasks of M23 and A02"}
FRAME = {"configure terminal", "end", "exit"}
CFG_DOCS = re.compile(r"^(labs|tickets)/.*\.(cfg|txt)$")
MD_DOCS = re.compile(r"^(?:labs/.*|tickets/.*|ai-ops/.*|docs/IMPORT-AND-BOOT)\.md$")
PLAY_DOCS = re.compile(r"^ansible/playbooks/(?:tasks/)?[^/]+\.yml$")
VAR_DOCS = re.compile(r"^ansible/playbooks/vars/.*\.yml$")


def header_mode(line):
    text = line.strip()
    for key, rx in HEADERS:
        if rx.match(text):
            return key
    return None


def config_uses(lines, dev, tag, golden=False):
    """Uses of a configuration text; the indentation says which mode a line is typed in."""
    out, stack, banner = [], [(-1, "config", "")], None
    for raw in lines:
        s = raw.strip()
        if banner:
            banner = None if banner in s else banner
            continue
        if not s or s.startswith("!") or s in FRAME or s.startswith("GENERATED"):
            continue
        ind = len(raw) - len(raw.lstrip(" "))
        while stack[-1][0] >= ind:
            stack.pop()
        mode, ctx = stack[-1][1], stack[-1][2]
        out.append(Use(mode, s, dev, ctx, tag, golden))
        sub = header_mode(s)
        if sub:
            stack.append((ind, sub, s if not ctx else f"{ctx} / {s}"))
        m = re.match(r"^banner \w+ (\S)", s)
        if m and s.count(m[1]) < 2:
            banner = m[1]
    return out


def paste_uses(text, tag, dev=None):
    """Ticket and start-state files: EXEC commands, and configuration between `configure terminal` and `end`."""
    out, conf, in_conf = [], [], False
    for raw in text.splitlines():
        m = SECTION_RE.match(raw)
        if m:
            dev = m[1]
            continue
        s = raw.strip()
        if s == "configure terminal":
            in_conf, conf = True, []
        elif s == "end" and in_conf:
            out += config_uses(conf, dev, tag)
            in_conf = False
        elif in_conf:
            conf.append(raw)
        elif s and not s.startswith("!"):
            host = s.split()[0] in HOST_CONFIG or raw.startswith("$ ")
            out.append(Use("host" if host else "exec", s, dev, "", tag))
    if in_conf:
        out += config_uses(conf, dev, tag)
    return out


def adhoc_uses(cmd, tag):
    """IOS commands inside an ad-hoc `ansible` command or the collect_commands list."""
    out = []
    m = re.search(r"commands='([^']*)'", cmd)
    if m:
        out += [Use("exec", c.strip(), None, "", tag) for c in m[1].split(",") if c.strip()]
    m = re.search(r'"collect_commands": (\[.*?\])', cmd)
    if m:
        out += [Use("exec", c, None, "", tag) for c in json.loads(m[1])]
    par = re.search(r"parents='([^']*)'", cmd)
    m = re.search(r"\blines='([^']*)'", cmd)
    if m:
        out += config_uses(([par[1]] if par else []) + [(" " if par else "") + x for x in m[1].split(",")], None, tag)
    return out


def md_uses(text, tag, home):
    """Commands at a prompt (console lines and inline code) and ios blocks of one Markdown document."""
    out, dev, lang, block = [], home, None, []

    def one(s):
        m = SHELL_RE.match(s)
        if m:
            cmd = m["cmd"]
            cmd = cmd[5:] if cmd.startswith("sudo ") else cmd
            if m["host"] == "workstation" or not cmd.startswith("<"):
                host = m["host"] if m["host"] == "workstation" else m["host"].upper()
                out.append(Use("host", cmd, host, "", tag))
                out.extend(adhoc_uses(cmd, tag))
            return
        m = PROMPT_RE.match(s)
        if m and not m["cmd"].startswith("<"):
            if m["mode"] is None:
                if m["cmd"] not in FRAME:
                    out.append(Use("exec", m["cmd"], m["dev"], "", tag))
            elif m["cmd"] not in FRAME:
                key = next((k for k, v in MODES.items() if v[1] == f"({m['mode']})#"), None)
                if key is None:
                    raise CmdRefError(f"{tag}: prompt ({m['mode']})# is not in cmdref.MODES")
                out.append(Use(key, m["cmd"], m["dev"], "", tag))

    for line in text.splitlines():
        on = re.findall(r"On \*\*([A-Z0-9-]+)\*\*", line)
        dev = on[-1] if on else dev
        s = line.strip()
        if s.startswith("```"):
            if lang == "ios":
                out += config_uses(block, dev, tag)
            lang, block = (None, []) if lang else (s[3:] or "none", [])
            continue
        if lang == "ios":
            block.append(line)
        elif lang in ("console", "text"):       # the boot guide prints its commands in text blocks
            one(s)
        elif lang is None:
            for span in re.findall(r"`([^`]+)`", line):
                one(span.replace("\\|", "|"))
    return out


def probe_uses(argv, host, tag):
    """A host command the playbooks run on ANSIBLE1, or on another host through `sshpass ... ssh`."""
    if argv[0] != "sshpass":
        return [Use("host", shlex.join(argv), "ANSIBLE1", "", tag)]
    inner = argv[-1]
    m = re.search(r"sudo -S -p '' sh -c (.*)$", inner, re.S)
    inner = shlex.split(m[1])[0] if m else inner
    out = [Use("host", shlex.join(argv[:-1]) + " <command>", "ANSIBLE1", "", tag)]
    if re.fullmatch(r"[^;&|\n]+", inner):
        out.append(Use("host", inner, host, "", tag))
    return out


def var_uses(data, tag):
    """Commands in the playbook variables: checks, triggers, evidence sets, probes."""
    out = []

    def walk(o, dev):
        if isinstance(o, dict):
            for k, v in o.items():
                here = k if re.fullmatch(r"[A-Z][A-Z0-9-]+", str(k)) else dev
                if k in ("cmd", "command") and isinstance(v, str) and v != "syslog-relay":    # a marker, not a command
                    out.append(Use("exec", v, dev, "", tag))
                elif k == "commands" and isinstance(v, list):
                    out.extend(Use("exec", c, dev, "", tag) for c in v if isinstance(c, str))
                elif k == "argv" and isinstance(v, list):
                    out.extend(probe_uses([str(x) for x in v], o.get("host"), tag))
                elif k == "devices" and isinstance(v, dict) and all(isinstance(x, list) for x in v.values()):
                    for d, cmds in v.items():
                        out.extend(Use("exec", c, d, "", tag) for c in cmds if isinstance(c, str))
                else:
                    walk(v, here)
        elif isinstance(o, list):
            for v in o:
                walk(v, dev)

    walk(data, None)
    return out


def play_uses(text, tag):
    """IOS commands the playbooks themselves send (`ios_command` tasks); a Jinja expression counts as a placeholder."""
    out = []

    def walk(o):
        if isinstance(o, dict):
            task = o.get("cisco.ios.ios_command")
            for c in task.get("commands", []) if isinstance(task, dict) else []:
                cmd = re.sub(r"\{\{.*?\}\}", "<value>", c["command"] if isinstance(c, dict) else c)
                if cmd != "<value>":        # the whole command comes from the variables, which var_uses() reads
                    out.append(Use("exec", cmd, None, "", tag))
            o = list(o.values())
        for v in o if isinstance(o, list) else []:
            walk(v)

    walk(yaml.safe_load(text))
    return out


def host_config_uses(text, dev, tag):
    """Address and link commands of a Linux boot file, without the service files it writes (here-documents)."""
    out, skip = [], None
    for raw in text.splitlines():
        s = raw.strip()
        if skip:
            skip = None if s == skip else skip
            continue
        m = re.search(r"<<'(\w+)'", s)
        if m:
            skip = m[1]
            continue
        s = re.sub(r"\s*(2>/dev/null)?\s*(\|\|.*)?$", "", s)
        if s.split(" ")[0] in HOST_CONFIG and "$" not in s:
            out.append(Use("host", s, dev, "", tag, True))
    return out


def tag_of(path):
    p = path.split("/")
    if p[0] == "tickets":
        return "tickets"
    if p[0] == "ai-ops":
        return "X01"
    if p[0] == "docs" or path.startswith("labs/LAB-STATES"):
        return "boot guide"
    if p[0] == "ansible":
        return "playbooks"
    m = re.match(r"([MCA]\d\d)-", p[2] if p[1] in ("captures", "ansible") and len(p) > 2 else p[1])
    return m[1] if m else {"capstone": "CAP", "captures": "captures", "ansible": "Ansible"}.get(p[1], "labs")


def playbook_files(root):
    """The playbooks and task files are written by hand, so the generator does not have them in memory."""
    base = root / "ansible" / "playbooks"
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for d in (base, base / "tasks") for p in sorted(d.glob("*.yml"))}


def corpus(files):
    """[Use] of {repository path: text}; golden first, so that examples come from the finished network."""
    out = []
    for path in sorted(files, key=lambda p: (not p.startswith("configs/golden/"), p)):
        text, parts = files[path], path.split("/")
        if parts[0] == "configs":
            golden = parts[1] == "golden"
            if len(parts) == 3 and path.endswith(".cfg"):
                out += config_uses(text.splitlines(), parts[2][:-4], "golden" if golden else "base", golden)
            elif len(parts) == 4 and parts[3] in ("node.cfg", "boot.sh", "user-data", "iosxe_config.txt") and golden:
                out += host_config_uses(text, parts[2], "golden")
        elif CFG_DOCS.match(path):
            dev = parts[-1].split(".")[0]
            dev = dev if re.fullmatch(r"[A-Z][A-Z0-9-]+", dev) else None
            whole = path.endswith(".cfg") and "\nhostname " in text      # a complete configuration file
            tag = "start states" if "/start-state/" in path else tag_of(path)      # the playbook loads them, nobody types them
            out += config_uses(text.splitlines(), dev, tag) if whole else paste_uses(text, tag, dev)
        elif MD_DOCS.match(path):
            out += md_uses(text, tag_of(path), None)
        elif VAR_DOCS.match(path):
            out += var_uses(yaml.safe_load(text), "tickets" if path.endswith("tickets.yml") else "playbooks")
        elif PLAY_DOCS.match(path):
            out += play_uses(text, "playbooks")
    return [u for u in out if u.cmd not in DELIBERATE]


# ------------------------------------------------------------------ matching
def fits(rows, use):
    """Rows [(mode, Syntax)] that describe a use. `no <command>` belongs to the row of the command it removes, also
    when it names only the first words of it (IOS accepts `no switchport access vlan`)."""
    same = [r for r in rows if r.mode == use.mode or (use.mode == "subif" and r.mode == "if")]
    hit = [r for r in same if r.syntax.fits(use.toks)]
    if not hit and use.mode in CONFIG_MODES:
        toks = use.toks[1:] if use.toks[0] == "no" else use.toks
        if use.toks[0] == "no":
            hit = [r for r in same if r.syntax.fits(toks, prefix=True)]
        else:                       # the opposite of a listed `no <command>`
            hit = [r for r in same if r.syntax.fits(["no"] + toks)]
    return hit


class Row:
    """One command of an entry: configuration, EXEC or host command, or a verification command."""

    def __init__(self, entry, mode, text, does=None, ex=None, shows=None, look=None, chk=None, run=None):
        if mode not in MODES:
            raise CmdRefError(f"{entry.title}: unknown mode {mode!r}")
        self.entry, self.mode, self.syntax = entry, mode, Syntax(text, mode == "host")
        self.does, self.ex, self.shows, self.look, self.chk, self.run = does, ex, shows, look, chk, run
        self.uses = []


class Entry:
    def __init__(self, obj, data):
        unknown = set(data) - {"key", "title", "leaves", "intro", "dev", "cmds", "order", "conf", "verify", "samples", "trouble", "after"}
        if unknown:
            raise CmdRefError(f"{obj} {data.get('title')}: unknown keys {sorted(unknown)}")
        self.obj, self.d = obj, data
        self.title, self.key = data["title"], data["key"]
        self.leaves = [str(x) for x in data.get("leaves") or []]
        self.dev = data.get("dev") or []
        self.cmds = [Row(self, r[0], r[1], does=r[2] if len(r) > 2 else None, ex=r[3] if len(r) > 3 else None) for r in data.get("cmds") or []]
        self.verify = [Row(self, "host" if v.get("host") else "exec", v["s"], shows=v["shows"], look=v.get("look"), chk=v.get("chk"),
                           run=v.get("run")) for v in data.get("verify") or []]
        self.num = self.anchor = None

    @property
    def rows(self):
        return self.cmds + self.verify


# ------------------------------------------------------------------ the document
def cell(text):
    return re.sub(r"(?<!\\)\|", r"\\|", " ".join(str(text).split()))


def code(text):
    return "`" + text.replace("|", "\\|") + "`"


def table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + " --- |" * len(head)]
    return "\n".join(out + ["| " + " | ".join(r) + " |" for r in rows])


# The reasons of generator/modules.py point to the project's own documents; a printed table does not need them.
CLEAN = [(r"; on a cabled port it names the neighbour CDP and LLDP report \(M\d\d\)", ""), (r" \(M\d\d\)", ""), (r", M\d\d\)", ")"),
         (r" \(design/[\w./-]+(?: [\w ]+)?\)", ""), (r", spec §\d+\)", ")"), (r" \(\d\.\d\.[a-e]\)", "")]


def clean(text):
    for rx, new in CLEAN:
        text = re.sub(rx, new, text)
    return text


class Reference:
    """Registry plus corpus: resolves examples, devices, configuration blocks and check results."""

    def __init__(self, lab, env, root, files, meta):
        self.lab, self.env, self.files, self.meta = lab, env, files, meta
        self.v = lab.meta["inventory_version"]
        self.tdir = root / "generator" / "templates" / "guides" / GUIDE
        mm = next(iter(meta["modules"].values()))
        self.ctx = modules.ModuleContext(lab, mm["module"], meta, files, root)
        self.root = root
        self.objectives, self.entries = [], []
        chapters = {}
        for path in sorted(self.tdir.glob("domain-*.yml")):
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            ch = path.stem.split("-")[1]
            chapters[ch] = {"title": data["title"], "intro": data["intro"], "sections": []}
            for k, sec in enumerate(data["sections"], start=1):
                obj = f"{ch}.{k}"
                if str(sec["id"]) != obj:
                    raise CmdRefError(f"{path.name}: section {sec['id']} stands at position {obj}: the section number must be the objective")
                ents = []
                for j, e in enumerate(sec["entries"], start=1):
                    entry = Entry(obj, e)
                    entry.num, entry.anchor = f"{obj}.{j}", mddoc.slug(entry.title)[:32].strip("-")
                    ents.append(entry)
                chapters[ch]["sections"].append({"id": obj, "title": sec["title"], "intro": sec.get("intro", ""), "entries": ents})
                self.entries += ents
        self.chapters = OrderedDict(sorted(chapters.items()))
        self.bykey = {}
        for e in self.entries:
            if e.key in self.bykey:
                raise CmdRefError(f"entry key {e.key} is used twice")
            self.bykey[e.key] = e
        anchors = [e.anchor for e in self.entries]
        twice = {a for a in anchors if anchors.count(a) > 1}
        if twice:
            raise CmdRefError(f"entry titles give the same link target: {sorted(twice)}")
        self.checks = {k["id"]: (dev, k) for dev, k in self.all_checks()}
        self.uses = corpus(files)
        self.rows = [r for e in self.entries for r in e.rows]
        self.match()

    def all_checks(self):
        data = self.lab.data
        for group in (data["modules"], data["tickets"]):
            for item in group:
                for dev, checks in (item.get("checks") or {}).items():
                    for k in checks:
                        yield dev, k

    def match(self):
        missing = OrderedDict()
        cache = {}
        for u in self.uses:
            key = (u.mode, u.cmd)
            if key not in cache:
                cache[key] = fits(self.rows, u)
            for r in cache[key]:
                r.uses.append(u)
            if not cache[key]:
                missing.setdefault(key, set()).add(u.tag)
        if missing:
            lines = [f"  [{m}] {c[:120]}  ({', '.join(sorted(t)[:4])})" for (m, c), t in missing.items()]
            raise CmdRefError(f"{len(missing)} commands of the lab have no syntax row in {self.tdir.name}/domain-*.yml:\n" + "\n".join(lines))
        unused = [f"  {r.entry.num} [{r.mode}] {r.syntax.text}" for r in self.rows if not r.uses]
        if unused:
            raise CmdRefError("syntax rows that no command of the lab uses:\n" + "\n".join(unused))
        have = {x for e in self.entries for x in e.leaves}
        if have != set(self.lab.leaf):
            raise CmdRefError(f"blueprint leaves without an entry: {sorted(set(self.lab.leaf) - have)}, unknown: {sorted(have - set(self.lab.leaf))}")

    # -------------------------------------------------------------- facts and texts
    def vip(self, sid):
        """Virtual gateway address of a subnet."""
        return str(self.lab.subnet[sid].gw4)

    def addr(self, name, ifname=None):
        """First static IPv4 address of a node, or the one of an interface."""
        for i in self.lab.l3_interfaces(self.lab.node[name]):
            if i.ipv4 is not None and i.kind != "oob" and ifname in (None, i.name):
                return str(i.ipv4.ip)
        raise CmdRefError(f"{name}: no IPv4 address on {ifname or 'any interface'}")

    def text(self, value, entry=None):
        """Registry text: Jinja facts and [[key]] references to other entries."""
        out = self.env.from_string(str(value)).render(c=self.ctx, r=self, e=entry)

        def ref(m):
            if m[1] not in self.bykey:
                raise CmdRefError(f"[[{m[1]}]]: no entry with this key")
            e = self.bykey[m[1]]
            return f"[{e.num}](#{e.anchor})"

        return re.sub(r"\[\[([\w-]+)\]\]", ref, out).strip()

    # -------------------------------------------------------------- examples
    def example(self, row):
        """The use shown in the table: golden configuration first, on the devices the entry prefers."""
        uses = [u for u in row.uses if row.syntax.fits(u.toks)] or row.uses
        if row.ex:
            uses = [u for u in uses if re.search(row.ex, f"{u.dev} {u.ctx} {u.cmd}")]
            if not uses:
                raise CmdRefError(f"{row.entry.num} {row.syntax.text}: no use matches ex: {row.ex}")
        order = {d: i for i, d in enumerate(row.entry.dev)}
        return min(uses, key=lambda u: (WILD in "".join(u.toks), not u.golden, u.tag == "tickets", order.get(u.dev, 99)))

    @staticmethod
    def place(use):
        """CORE1 Vlan10 for a line under `interface Vlan10`."""
        m = re.match(r"interface (\S+)", use.ctx)
        return f"{use.dev} {m[1]}" if m else use.dev or ""

    def used_on(self, row, use):
        golden = [u for u in row.uses if u.golden]
        if golden:
            devs = list(OrderedDict.fromkeys(u.dev for u in golden))
            text = self.place(use)
            if len(devs) > 1:
                text += f"; {len(devs)} {'hosts' if row.mode == 'host' else 'devices'} in all"
            return text
        return self.practice(row)

    PRACTICE = re.compile(r"^(?:M\d\d|CAP|A\d\d|C\d\d|X01)$")

    def practice(self, row, limit=6):
        """Modules and exercises that use a command, in the order of the course."""
        tags = {u.tag for u in row.uses}
        rank = {"M": 0, "CAP": 1, "A": 2, "C": 3, "X": 4}
        named = sorted((t for t in tags if self.PRACTICE.match(t)), key=lambda t: (rank["CAP" if t == "CAP" else t[0]], t))
        out = named if len(named) <= limit else named[:limit] + [f"{len(named) - limit} more"]
        for t, name in (("tickets", "tickets"), ("boot guide", "boot guide"), ("playbooks", "playbooks"), ("golden", "configurations"),
                        ("base", "base configurations"), ("start states", "module start states")):
            if t in tags and (not named or t == "tickets"):
                out.append(name)
        return ", ".join(out)

    def why(self, use):
        try:
            return clean(self.ctx.why(use.cmd, use.dev if use.golden else None))
        except KeyError as exc:
            raise CmdRefError(f"{use.cmd!r} ({use.dev}): write what it does in the registry: {exc}") from exc

    # -------------------------------------------------------------- parts of an entry
    def cmd_table(self, e):
        out = []
        for r in e.cmds:
            use = self.example(r)
            does = self.text(r.does, e) if r.does else self.why(use)
            shown = use.cmd
            # a line that only a ticket uses is its fault or its repair: the row explains the command without the example
            if shown != r.syntax.text and WILD not in "".join(use.toks) and use.tag != "tickets":
                does = f"{code(shown)}: {does[0].lower() + does[1:] if re.match(r'[A-Z][a-z]', does) and not re.match(self.KEEP, does) else does}"
            out.append([code(r.syntax.text), MODES[r.mode][0], cell(does), cell(self.used_on(r, use))])
        return table(CONFIG_HEAD, out)

    KEEP = r"(?:Ethernet|Loopback|Vlan|Port|Branch|Headquarters|Diffie|Rapid|Internet|Facility local|Wi|Ansible|Linux|Cisco)"

    def block(self, e, spec):
        """Lines of the golden configuration that belong to this entry, as a block to type."""
        dev, at = spec["dev"], spec.get("at")
        only = re.compile(spec["only"]) if spec.get("only") else None
        extra = re.compile(spec["with"]) if spec.get("with") else None
        text = self.files[f"configs/golden/{dev}.cfg"]
        uses = config_uses(text.splitlines(), dev, "golden", True)
        out, opened = [], []
        for u in uses:
            mine = bool(fits(e.cmds, u)) or bool(extra and extra.search(u.cmd))
            head = u.ctx.split(" / ")[0] if u.ctx else u.cmd
            if at is not None and head.startswith("interface "):
                if head[10:] not in at:
                    continue
                mine = mine or not u.ctx
            elif head.startswith("interface "):
                continue
            if not mine or (only and not head.startswith("interface ") and not only.search(head)):
                continue
            chain = [x for x in u.ctx.split(" / ") if x]
            for k, parent in enumerate(chain):          # a line of a sub-mode needs the command that enters the mode
                if (k, parent) not in opened:
                    opened = opened[:k] + [(k, parent)]
                    out.append(" " * k + parent)
            opened = opened[:len(chain)]
            if header_mode(u.cmd):
                opened.append((len(chain), u.cmd))
            out.append(" " * len(chain) + u.cmd)
        body = [ln for i, ln in enumerate(out)]
        # an interface without a matching line would be an empty header
        body = [ln for i, ln in enumerate(body) if not (ln.startswith("interface ") and at and (i + 1 == len(body) or not body[i + 1].startswith(" "))
                                                        and not fits(e.cmds, Use("config", ln, dev, "", "golden")))]
        if not body:
            raise CmdRefError(f"{e.num} {e.title}: no configuration lines on {dev} ({at})")
        if len(body) > 46:
            raise CmdRefError(f"{e.num} {e.title}: {len(body)} lines on {dev}: limit the block with at/only")
        return "```ios\n" + "\n".join(["configure terminal"] + body + ["end"]) + "\n```"

    def configure(self, e):
        out = []
        if e.d.get("order"):
            out.append(self.text(e.d["order"], e))
        for spec in e.d.get("conf") or []:
            if spec.get("note"):
                out.append(self.text(spec["note"], e))
            if "console" in spec:
                out.append(spec.get("lead") or "At the prompt:")
                out.append("```console\n" + "\n".join(self.text(x, e) for x in spec["console"]) + "\n```")
            else:
                out += [f"On **{spec['dev']}**, configuration:", self.block(e, spec)]
        return "\n\n".join(out)

    def verify_table(self, e):
        out = []
        for r in e.verify:
            if r.chk:
                dev, k = self.checks[r.chk]
                run = f"{dev}# {k['cmd']}"
                look = r.look or "; ".join(w["what"] for w in k["want"])
            else:
                run, look = self.text(r.run, e), r.look
            m = PROMPT_RE.match(run) or SHELL_RE.match(run)
            cmd = re.sub(r"^sudo ", "", m["cmd"]) if m else ""
            if not m or not r.syntax.fits(tokens(cmd, r.mode == "host")):
                raise CmdRefError(f"{e.num}: the example {run!r} does not match the syntax {r.syntax.text!r}")
            out.append([code(r.syntax.text), cell(self.text(r.shows, e)), f"{code(run)}: {cell(self.text(look, e))}"])
        return table(VERIFY_HEAD, out)

    def sample(self, cid):
        """SAMPLE output of a check of the inventory."""
        if cid not in self.checks:
            raise CmdRefError(f"no check {cid} in the inventory")
        dev, k = self.checks[cid]
        lines = [ln.rstrip() for ln in k["sample"].strip("\n").splitlines()]
        return f"On **{dev}**, SAMPLE (not captured from a device) of `{k['cmd']}`:\n\n```text\n" + "\n".join(lines) + "\n```"

    def trouble_table(self, e):
        out = []
        for see, run, fix in e.d["trouble"]:
            runs = run if isinstance(run, list) else [run]
            for x in runs:
                m = PROMPT_RE.match(x) or SHELL_RE.match(x)
                if not m:
                    raise CmdRefError(f"{e.num}: {x!r} has no device prompt")
                u = Use("host" if SHELL_RE.match(x) else "exec", re.sub(r"^sudo ", "", m["cmd"]), None, "", "")
                if not fits(self.rows, u):
                    raise CmdRefError(f"{e.num}: {x!r} has no syntax row")
            out.append([cell(self.text(see, e)), "<br>".join(code(x) for x in runs), cell(self.text(fix, e))])
        return table(TROUBLE_HEAD, out)

    def entry_md(self, e):
        out = [f"### {e.title}"]
        leaves = ", ".join(e.leaves)
        lead = f"**Blueprint {'leaves' if len(e.leaves) > 1 else 'leaf'} {leaves}.** " if e.leaves else "**Outside the blueprint leaves.** "
        out.append(lead + self.text(e.d["intro"], e))
        if e.cmds:
            out += ["#### Commands", self.cmd_table(e)]
        conf = self.configure(e)
        if conf:
            out += ["#### Configure", conf]
        if not e.verify or not e.d.get("trouble"):
            raise CmdRefError(f"{e.num} {e.title}: an entry needs verify and trouble rows")
        out += ["#### Verify", self.verify_table(e)]
        out += [self.sample(x) for x in e.d.get("samples") or []]
        out += ["#### Troubleshoot", self.trouble_table(e)]
        if e.d.get("after"):
            out.append(self.text(e.d["after"], e))
        return "\n\n".join(out)

    # -------------------------------------------------------------- tables of the first and the last chapter
    def leaf_rows(self):
        out = []
        for leaf, x in self.lab.leaf.items():
            links = ", ".join(f"[{e.num}](#{e.anchor})" for e in self.entries if leaf in e.leaves)
            out.append([leaf, cell(x["title"]), links])
        return out

    def mode_rows(self):
        return [[name, "" if prompt is None else code(prompt) if key != "host" else "`$` or `#`", cell(how)] for key, (name, prompt, how, _) in MODES.items()]

    def placeholder_rows(self):
        used = {p for r in self.rows for p in re.findall(r"<([a-z0-9-]+)>", r.syntax.text)}
        idle = set(PLACEHOLDERS) - used
        if idle:
            raise CmdRefError(f"placeholders no syntax uses: {sorted(idle)}")
        return [[code(f"<{k}>"), cell(v[1])] for k, v in PLACEHOLDERS.items()]

    def index_rows(self, modes):
        rows = OrderedDict()
        for r in self.rows:
            if r.mode in modes:
                rows.setdefault((r.syntax.text, r.mode), []).append(r)
        out = []
        for (text, mode), rs in sorted(rows.items(), key=lambda x: (re.sub(r"[^a-z0-9 ]", "", x[0][0].lower().removeprefix("no ")), x[0][0], x[0][1])):
            ents = list(OrderedDict.fromkeys(r.entry for r in rs))
            merged = Row(rs[0].entry, mode, text)
            merged.uses = rs[0].uses
            line = [code(text), MODES[mode][0], ", ".join(f"[{e.num}](#{e.anchor})" for e in ents), self.practice(merged)]
            out.append(line)
        return out

    def index_table(self, which):
        if which == "config":
            return table(["Command", "Mode", "Section", "Practised in"], self.index_rows(CONFIG_MODES))
        rows = [[r[0], r[2], r[3]] for r in self.index_rows([which])]
        return table(["Command", "Section", "Practised in"], rows)

    def counts(self):
        cfg = {(r.mode, r.syntax.text) for r in self.rows if r.mode in CONFIG_MODES}
        ex = {r.syntax.text for r in self.rows if r.mode == "exec"}
        host = {r.syntax.text for r in self.rows if r.mode == "host"}
        lines = {(u.mode, u.cmd) for u in self.uses}
        return {"config": len(cfg), "exec": len(ex), "host": len(host), "lines": len(lines), "entries": len(self.entries)}


def reference(lab, env, root, files, meta):
    """The resolved registry, or None in a tree without this guide. The Troubleshooting Workbook reads it too (S5-3)."""
    if not (root / "generator" / "templates" / "guides" / GUIDE / "guide.yml.j2").is_file():
        return None
    return Reference(lab, env, root, {**playbook_files(root), **files}, meta)


def sources(ref):
    """{repository path: text} of docs/src/02-Command-Reference/."""
    lab, env = ref.lab, ref.env
    mark = f"<!-- GENERATED by generator/build.py from inventory/lab.yml v{ref.v} (generator/cmdref.py) - do not edit. -->\n\n"
    out = {}

    def add(name, text):
        out[f"{BASE}/{name}"] = modules.tidy_md(mark + text)

    def template(name):
        return ref.text(env.get_template(f"guides/{GUIDE}/{name}").render(r=ref, lab=lab, table=table, n=ref.counts()))

    out[f"{BASE}/guide.yml"] = modules.tidy_md(env.get_template(f"guides/{GUIDE}/guide.yml.j2").render(r=ref, lab=lab, n=ref.counts()))
    add("00-about.md", "<!-- unnumbered -->\n" + template("00-about.md.j2"))
    for ch, c in ref.chapters.items():
        head = f"# {c['title']}\n\n{ref.text(c['intro'])}"
        add(f"{ch}-0.md", head)
        for sec in c["sections"]:
            parts = [f"## {sec['title']}"] + ([ref.text(sec["intro"])] if sec["intro"] else []) + [ref.entry_md(e) for e in sec["entries"]]
            add(f"{sec['id'].replace('.', '-')}.md", "\n\n".join(parts))
    add(f"{int(max(ref.chapters)) + 1}-index.md", template("index.md.j2"))
    return out

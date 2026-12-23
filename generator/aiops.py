"""AI-Ops exercises (S4-5): agentic AI, prompt drills, output reviews and the AI-assisted troubleshooting exercise.

Sources of the generated documents ai-ops/*.md:

- inventory `aiops:`: the data policy, the prompt components, the facts of exercise X01 and the SAMPLE outputs only it needs.
- generator/templates/ai-ops/prompt-drills.yml and output-reviews.yml: the texts of the drills. Every string in them is a
  Jinja template of its own (rendered after the YAML is parsed), so device output and addresses come from the inventory.
- generator/templates/ai-ops/*.md.j2: the documents around them.

ai-ops/sanitize.py is hand-written. The generator runs it to produce the sanitized excerpts the drills show, so a drill can
never show an excerpt the tool would not produce. Gate G51 tests the tool on every configuration of the lab and checks the
documents; gate G50 plays exercise X01 on simulated devices.
"""
from __future__ import annotations

import importlib.util
import re

import golden
import modules

TEMPLATE_DIR = "ai-ops"
OUT_DIR = "ai-ops"
TOOL = "ai-ops/sanitize.py"
DOCS = {"README.md": "README.md.j2", "agentic-ai.md": "agentic-ai.md.j2", "prompt-drills.md": "prompt-drills.md.j2",
        "output-reviews.md": "output-reviews.md.j2", "assisted-troubleshooting.md": "assisted-troubleshooting.md.j2",
        "assisted-troubleshooting-answers.md": "assisted-troubleshooting-answers.md.j2"}
LETTERS = ("A", "B", "C", "D")
# A statement of an AI answer is checked against the evidence, a recommendation is decided.
FACT_VERDICTS = ("supported", "contradicted", "not shown")
ACTION_VERDICTS = ("apply", "change", "reject")
TYPE7_KEY = "dsfd;kfoA,.iyewrkldJKDHSUBsgvca69834ncxv9873254k;fg87"      # public since the 1990s


class AiopsError(Exception):
    pass


def load_tool(root):
    """ai-ops/sanitize.py as a module."""
    spec = importlib.util.spec_from_file_location("sanitize", root / TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def type7(text, salt=8):
    """Cisco type 7 string of a text. It shows in drill P01 that type 7 is an encoding, not protection."""
    out = f"{salt:02d}"
    for i, ch in enumerate(text):
        out += f"{ord(ch) ^ ord(TYPE7_KEY[(salt + i) % len(TYPE7_KEY)]):02X}"
    return out


def type7_decode(code):
    salt, data = int(code[:2]), bytes.fromhex(code[2:])
    return "".join(chr(b ^ ord(TYPE7_KEY[(salt + i) % len(TYPE7_KEY)])) for i, b in enumerate(data))


def registry(lab):
    """The `aiops:` section, checked; None when the inventory has none."""
    data = lab.data.get("aiops")
    if not data:
        return None
    ids = [c["id"] for c in data["components"]]
    if len(set(ids)) != 4 or data["prompts"] % len(ids):
        raise AiopsError("four prompt components and the same number of drills for each")
    x = data["exercise"]
    for leaf in x["leaves"]:
        if leaf not in lab.leaf:
            raise AiopsError(f"{x['id']}: unknown leaf ID {leaf!r}")
    for name in x["devices"] + x["hosts"] + [s["device"] for s in data["samples"] + data["changed"]]:
        if name not in lab.node:
            raise AiopsError(f"{x['id']}: unknown node {name}")
    if x["ticket"] not in {t["id"] for t in lab.data["tickets"]}:
        raise AiopsError(f"{x['id']}: unknown ticket {x['ticket']}")
    return data


def outputs(lab):
    """({(device, command): SAMPLE text in golden}, {(device, command): text while the ticket of the exercise is in place})."""
    reg = registry(lab)
    good = {k: v.rstrip("\n") for k, v in golden.build(lab)[1]["devices"].items()}
    for m in lab.data.get("modules", []):
        for dev, checks in (m.get("checks") or {}).items():
            for c in checks:
                good.setdefault((dev, c["cmd"]), c["sample"].rstrip("\n"))
    good.update({(s["device"], s["cmd"]): s["sample"].rstrip("\n") for s in reg["samples"]})
    bad = {}
    for ch in reg["changed"]:
        text = good[(ch["device"], ch["cmd"])]
        if ch["old"] not in text:
            raise AiopsError(f"{ch['device']} `{ch['cmd']}`: {ch['old']!r} is not in the golden SAMPLE")
        bad[(ch["device"], ch["cmd"])] = text.replace(ch["old"], ch["new"])
    return good, bad


class AiopsContext(modules.ModuleContext):
    """Facts for the templates of ai-ops/ (read-only). Reuses the module helpers."""

    def __init__(self, lab, env, files, root, reg):
        self.lab, self.env = lab, env
        self.m = {"id": "AIOPS", "dir": "ai-ops", "start": "golden"}
        self._files = files
        self.root = root
        self.v = lab.meta["inventory_version"]
        self.notice = lab.data["credentials"]["notice"]
        self.cred = lab.data["credentials"]
        self.reg = reg
        self.x = reg["exercise"]
        self.prompt = "labadmin@ANSIBLE1:~/lab$"
        self.tool = load_tool(root)
        self.good, self.bad = outputs(lab)
        self.tickets = {t["id"]: t for t in lab.data["tickets"]}
        self.type7_key = type7(self.cred["tacacs_key"])
        evidence = [self.evidence(dev) for dev in self.x["devices"]]
        self.x_tool = self.tool.Sanitizer()
        self.x_clean = dict(zip(self.x["devices"], self.x_tool.clean(*evidence)))
        self.x_names = {v: k for k, v in self.x_tool.address_map().items()}

    def title(self, leaf):
        return self.lab.leaf[leaf]["title"]

    def sample(self, dev, cmd):
        """SAMPLE output in golden."""
        return self.good[(dev, cmd)]

    def fault(self, tid, dev, cmd):
        """The fault SAMPLE of a ticket check."""
        for c in self.tickets[tid]["checks"][dev]:
            if c["cmd"] == cmd:
                return c["fault_sample"].rstrip("\n")
        raise AiopsError(f"{tid}: no check of `{cmd}` on {dev}")

    def conf(self, dev, pattern):
        """Lines of the golden configuration of a device that match a pattern."""
        return "\n".join(self.lines(dev, pattern))

    def clean(self, text, strict=False):
        """What sanitize.py makes of a text."""
        return self.tool.Sanitizer(strict).clean(text)[0]

    # ---------------------------------------------------------------- exercise X01
    def x_sample(self, dev, cmd):
        """SAMPLE output of the exercise while the ticket is in place."""
        for c in (self.tickets[self.x["ticket"]]["checks"].get(dev) or []):
            if c["cmd"] == cmd:
                return c["fault_sample"].rstrip("\n")
        return self.bad.get((dev, cmd)) or self.good[(dev, cmd)]

    def evidence(self, dev):
        """The body of evidence/<run>-<label>/<device>.txt, without its header line."""
        return "\n\n".join(f"{dev}# {cmd}\n{self.x_sample(dev, cmd)}" for cmd in self.x["commands"])

    def x_lines(self, dev):
        """The lines of the cleaned evidence the answer page shows: next hops, static routes, transit and Branch-2 interfaces."""
        keep = re.compile(r"\s+\* |S\*? |Ethernet0/[013] ")
        return "\n".join(ln for ln in self.x_clean[dev].splitlines() if keep.match(ln))

    @property
    def x_answer(self):
        """The AI answer of the exercise, written for it (generator/templates/ai-ops/x01-answer.txt.j2)."""
        return self.env.get_template(f"{TEMPLATE_DIR}/x01-answer.txt.j2").render(c=self).strip("\n")

    @property
    def x_report(self):
        return self.report(*[self.evidence(dev) for dev in self.x["devices"]])

    def name(self, addr):
        """Placeholder of an address in the evidence of the exercise."""
        return self.x_names[addr]

    def report(self, *texts, strict=False):
        """The first report line of sanitize.py for these texts."""
        tool = self.tool.Sanitizer(strict)
        tool.clean(*texts)
        return "sanitize: " + ", ".join(f"{n} {kind}" for kind, n in sorted(tool.counts().items()))


def _render(env, value, c):
    """A YAML value with every string rendered as a Jinja template."""
    if isinstance(value, str):
        return env.from_string(value).render(c=c).strip("\n")
    if isinstance(value, dict):
        return {k: _render(env, v, c) for k, v in value.items()}
    if isinstance(value, list):
        return [_render(env, v, c) for v in value]
    return value


def drills(env, root, name, c):
    """The drills of generator/templates/ai-ops/<name>.yml, rendered."""
    import yaml
    path = root / "generator" / "templates" / TEMPLATE_DIR / f"{name}.yml"
    return _render(env, yaml.safe_load(path.read_text(encoding="utf-8")), c)


def quote(text):
    """A Markdown block quote: prompts and AI answers are quotes, device output stays in SAMPLE blocks."""
    return "\n".join(f"> {ln}".rstrip() for ln in text.splitlines())


def slug(title):
    """The anchor GitHub gives a heading."""
    return re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")


def aiops_docs(lab, env, root, files):
    """{repo-relative path: text} of ai-ops/*.md."""
    reg = registry(lab)
    c = AiopsContext(lab, env, files, root, reg)
    env.filters.setdefault("quote_md", quote)
    env.filters.setdefault("anchor", slug)
    prompts, reviews = drills(env, root, "prompt-drills", c), drills(env, root, "output-reviews", c)
    return {f"{OUT_DIR}/{doc}": modules.tidy_md(env.get_template(f"{TEMPLATE_DIR}/{tpl}").render(
        c=c, reg=reg, prompts=prompts, reviews=reviews, n_cases=len(CASES) + len(KEPT))) for doc, tpl in DOCS.items()}


# --------------------------------------------------------------------- tests of sanitize.py (gate G51)
# (input, expected output). Formats of the IOS XE configuration and of show output; the values are made up.
CASES = [
    ("enable secret 9 $9$2MJBozw/9R3UsU$2lFhcKvpghcyw8deP25GOfyZaagyUOGBymkryvOdfo6", "enable secret 9 <HASH-1>"),
    ("enable password 7 0822455D0A16", "enable password 7 <SECRET-1>"),
    ("username netadmin privilege 15 secret 5 $1$mERr$hx5rVt7rPNoS4wqbXKX7m0", "username netadmin privilege 15 secret 5 <HASH-1>"),
    ("username bob secret four words are secret", "username bob secret <SECRET-1>"),
    ("CORE1(config)# username eve password 0 hunter22", "CORE1(config)# username eve password 0 <SECRET-1>"),
    (" password 7 0822455D0A16", " password 7 <SECRET-1>"),
    ("+ key 7 0822455D0A16\n- key 7 104D000A0618", "+ key 7 <SECRET-1>\n- key 7 <SECRET-2>"),
    ("key chain OSPF\n key 1\n  key-string 7 0822455D0A16", "key chain OSPF\n key 1\n  key-string 7 <SECRET-1>"),
    ("crypto isakmp key 6 AbCdEf address 203.0.113.98", "crypto isakmp key 6 <SECRET-1> address <PUBLIC-IPV4-1>"),
    (" pre-shared-key address 203.0.113.98 key AbCdEf12", " pre-shared-key address <PUBLIC-IPV4-1> key <SECRET-1>"),
    (" pre-shared-key local 6 XyZ12\n authentication remote pre-share key foo12",
     " pre-shared-key local 6 <SECRET-1>\n authentication remote pre-share key <SECRET-2>"),
    ("tacacs-server host 10.10.50.49 key 7 0822455D0A16", "tacacs-server host 10.10.50.49 key 7 <SECRET-1>"),
    ("radius-server host 10.10.50.18 auth-port 1812 acct-port 1813 key sharedkey",
     "radius-server host 10.10.50.18 auth-port 1812 acct-port 1813 key <SECRET-1>"),
    ("snmp-server community s3cr3t view V RO 20\nsnmp-server host 10.10.99.161 version 2c s3cr3t config\nCommunity name: s3cr3t",
     "snmp-server community <COMMUNITY-1> view V RO 20\nsnmp-server host 10.10.99.161 version 2c <COMMUNITY-1> config\nCommunity name: <COMMUNITY-1>"),
    ("snmp-server user u G v3 encrypted auth sha A1:B2:C3 priv aes 256 D4:E5:F6",
     "snmp-server user u G v3 encrypted auth sha <SECRET-1> priv aes 256 <SECRET-2>"),
    ("ntp authentication-key 1 md5 02050D480809 7", "ntp authentication-key 1 md5 <SECRET-1> 7"),
    (" ip ospf message-digest-key 1 md5 7 02050D480809", " ip ospf message-digest-key 1 md5 7 <SECRET-1>"),
    (" neighbor 203.0.113.98 password 7 02050D480809", " neighbor <PUBLIC-IPV4-1> password 7 <SECRET-1>"),
    (" standby 10 authentication md5 key-string 7 02050D480809", " standby 10 authentication md5 key-string 7 <SECRET-1>"),
    (" standby 10 authentication md5 key-chain HSRP", " standby 10 authentication md5 key-chain HSRP"),
    (" security wpa akm psk set-key ascii 0 GuestPass1", " security wpa akm psk set-key ascii 0 <SECRET-1>"),
    ("wireless config vwlc-ssc key-size 2048 signature-algo sha256 password 0 CertPass1",
     "wireless config vwlc-ssc key-size 2048 signature-algo sha256 password 0 <SECRET-1>"),
    ("copy running-config scp://labadmin:Pa55word@10.10.50.22/backups/x", "copy running-config scp://labadmin:<SECRET-1>@10.10.50.22/backups/x"),
    ("snmpwalk -v 2c -c s3cr3t 10.0.0.3 system", "snmpwalk -v 2c -c <COMMUNITY-1> 10.0.0.3 system"),
    ("snmpget -v3 -u nmsadmin -l authPriv -a SHA -A authpw12 -x AES -X privpw12 10.0.0.3 system",
     "snmpget -v3 -u nmsadmin -l authPriv -a SHA -A <SECRET-1> -x AES -X <SECRET-2> 10.0.0.3 system"),
    ("defAuthPassphrase Pa55word\ndefPrivPassphrase Pa66word\ndefCommunity s3cr3t",
     "defAuthPassphrase <SECRET-1>\ndefPrivPassphrase <SECRET-2>\ndefCommunity <COMMUNITY-1>"),
    ("test aaa group TACGRP netadmin Pa55word legacy", "test aaa group TACGRP netadmin <SECRET-1> legacy"),
    ("ansible_password: \"Pa55word\"\nLogin with Pa55word failed", "ansible_password: \"<SECRET-1>\"\nLogin with <SECRET-1> failed"),
    ("ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQC7 labadmin", "ssh-rsa <KEY-1> labadmin"),
    (" certificate self-signed 01\n  30820330 30820218 A0030201 02020101 300D0609 2A864886 F70D0101 05050030\n  31312F30 2D060355\n  \tquit",
     " certificate self-signed 01\n  <KEY-1>\n  \tquit"),
    ("Processor board ID FOC1234X0AB", "Processor board ID <SERIAL-1>"),
    ("snmp-server contact netops@corp.example", "snmp-server contact <EMAIL-1>"),
    ("tcp 198.51.100.70:443 10.10.100.80:443 203.0.113.5:51000", "tcp <PUBLIC-IPV4-1>:443 10.10.100.80:443 <PUBLIC-IPV4-2>:51000"),
    ("access-list 1 permit 198.51.100.64 0.0.0.31", "access-list 1 permit <PUBLIC-IPV4-1> 0.0.0.31"),
    (" ip address 192.0.2.2 255.255.255.252", " ip address <PUBLIC-IPV4-1> 255.255.255.252"),
    ("O   2001:DB8:10:10::/64 via FE80::1, Vlan900\nping 2001:db8:10:10::", "O   <PUBLIC-IPV6-1>/64 via FE80::1, Vlan900\nping <PUBLIC-IPV6-1>"),
    ("70.100.51.198.in-addr.arpa. IN PTR www\n53.50.10.10.in-addr.arpa. IN PTR dns1",
     "<PUBLIC-IPV4-1>.in-addr.arpa. IN PTR www\n53.50.10.10.in-addr.arpa. IN PTR dns1"),
]
# What must stay as it is: an over-eager tool destroys the evidence.
KEPT = [
    "service password-encryption", "crypto key generate rsa modulus 2048", "ip ssh version 2", "aaa authentication login default group TACGRP local",
    "Cisco IOS XE Software, Version 17.15.1a", "Mar  1 10:15:02.123: %SYS-5-CONFIG_I: Configured from console by netadmin on vty0 (10.10.50.30)",
    "ip route 0.0.0.0 0.0.0.0 10.255.1.1 250", "Vl10        10   110   Standby 10.10.10.3      local           10.10.10.1",
    "52:54:00:12:34:56   10.10.10.100     86321       dhcp-snooping   10    Ethernet0/2", " authentication remote pre-share",
    "  Known via \"static\", distance 1, metric 0", "224.0.0.5 is a multicast group, 127.0.0.1 the loopback",
]
STRICT = ("Vl10 10.10.10.1 aabb.cc00.0100 client 01aa.bbcc.0001.00\n%SYS-5-CONFIG_I: Configured from console by netadmin on vty0 (10.10.50.30)",
          "Vl10 <PRIVATE-IPV4-1> <MAC-1> client <MAC-1>\n%SYS-5-CONFIG_I: Configured from console by <USER-1> on vty0 (<PRIVATE-IPV4-2>)")
NEUTRAL = "Zq7x"            # stands for the LabOnly- prefix in the tests: the rules must find a secret without its help


def tool_problems(tool):
    """Problems of sanitize.py on the case table: replaced values, kept lines, strict mode, restore, second run."""
    probs = []
    for text, want in CASES + [(k, k) for k in KEPT]:
        got = tool.Sanitizer().clean(text)[0]
        if got != want:
            probs.append(f"sanitize.py: {text.splitlines()[0][:60]!r} becomes {got[:120]!r}, expected {want[:120]!r}")
    box = tool.Sanitizer(strict=True)
    got = box.clean(STRICT[0])[0]
    if got != STRICT[1]:
        probs.append(f"sanitize.py --strict: {got!r}")
    box = tool.Sanitizer()
    text = "tunnel destination 203.0.113.98\nsnmp-server community s3cr3t RO 20"
    clean = box.clean(text)[0]
    if tool.restore(clean, box.address_map()) != text.replace("s3cr3t", "<COMMUNITY-1>"):
        probs.append("sanitize.py --restore: the addresses must come back, the community must not")
    a, b = tool.Sanitizer().clean("key 7 0822455D0A16", "key 7 0822455D0A16")
    if a != b:
        probs.append("sanitize.py: the same key gets different placeholders in two files of one call")
    return probs


def corpus_problems(tool, name, text, secrets):
    """Problems of sanitize.py on one real text of the lab. secrets: the values of the credential set, without prefix."""
    probs = []
    raw = text.replace("LabOnly-", NEUTRAL)
    clean = tool.Sanitizer().clean(raw)[0]
    probs += [f"{name}: sanitize.py leaves the secret {s!r}" for s in secrets if NEUTRAL + s in clean]
    left = re.findall(r"(?<![\w.])(?:203\.0\.113|198\.51\.100|192\.0\.2)\.\d+|2001:db8[:0-9a-f]*", clean, re.I)
    if left:
        probs.append(f"{name}: sanitize.py leaves the public address {left[0]}")
    ten = re.compile(r"(?<![\w.])10\.\d+\.\d+\.\d+")
    if len(ten.findall(raw)) != len(ten.findall(clean)):
        probs.append(f"{name}: sanitize.py changed a private address")
    if clean.count("\n") != raw.count("\n"):
        probs.append(f"{name}: sanitize.py changed the number of lines")
    if tool.Sanitizer().clean(clean)[0] != clean:
        probs.append(f"{name}: a second run of sanitize.py changes its own result")
    return probs

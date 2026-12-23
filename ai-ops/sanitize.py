#!/usr/bin/env python3
"""sanitize.py - remove secrets and public addresses from show output before it goes to an AI tool.

Usage (ANSIBLE1, in ~/lab):
    python3 ai-ops/sanitize.py evidence/<run>/EDGE2.txt > edge2-clean.txt
    python3 ai-ops/sanitize.py --map edge.map backup/<run>/EDGE1.cfg backup/<run>/EDGE2.cfg > edge-clean.txt
    python3 ai-ops/sanitize.py --check edge-clean.txt
    python3 ai-ops/sanitize.py --restore edge.map ai-answer.txt

What it replaces, each value by a numbered placeholder. The same value gets the same number in every file of one call,
so an AI tool can still see that two lines name the same peer or the same key:
    <SECRET-n>       passwords, shared keys, pre-shared keys, SNMPv3 passwords, passwords in URLs and command options
    <HASH-n>         password hashes ($1$, $5$, $6$, $8$, $9$, ...)
    <COMMUNITY-n>    SNMP community strings
    <KEY-n>          SSH public keys and key fingerprints; PEM blocks and certificate dumps become one <KEY-n> line
    <PUBLIC-IPV4-n>  every address that is not private, shared, loopback, link-local, multicast, a mask or a wildcard;
    <PUBLIC-IPV6-n>  the documentation ranges count as public, because they play the public Internet in this lab
    <SERIAL-n>       serial numbers
    <EMAIL-n>        e-mail addresses
With --strict also <PRIVATE-IPV4-n>, <PRIVATE-IPV6-n>, <MAC-n> and <USER-n>, for a tool that may not see internal data.

What it cannot do: free text. A description, a banner or a host name can name a customer or a site. The report on the
error output counts those lines; read the result before you send it. Only the Python standard library is needed.

Exit status: 0 = done, 1 = --check found something to replace, 2 = wrong usage or unreadable file.
"""
import argparse
import ipaddress
import json
import os
import re
import sys

LOCAL_V4 = [ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16",
    "224.0.0.0/4", "240.0.0.0/4")]
PRIVATE_V4 = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "100.64.0.0/10", "172.16.0.0/12", "192.168.0.0/16")]
LOCAL_V6 = [ipaddress.ip_network(n) for n in ("::/128", "::1/128", "fc00::/7", "fe80::/10", "ff00::/8")]
PRIVATE_V6 = [ipaddress.ip_network(n) for n in ("fc00::/7", "fe80::/10")]
MASKS = {int(ipaddress.ip_network(f"0.0.0.0/{p}").netmask) for p in range(33)}
WILDCARDS = {int(ipaddress.ip_network(f"0.0.0.0/{p}").hostmask) for p in range(33)}

PLACEHOLDER = re.compile(r"<[A-Z][A-Z0-9-]*-\d+>")
# What may stand before a configuration line: indentation, diff or list signs, quotes, a configuration prompt.
START = r"^(?:[\s+<>|\"'*-]*|\S+\(config[^)]*\)#\s*)"
# Encryption type in front of a password or key (0 clear text, 7 reversible, 5/8/9 hash): it stays, the value goes.
TYPE = r"(?:(?:0|4|5|6|7|8|9|10|14)\s+)?"


def _rx(pattern, flags=re.I):
    return re.compile(pattern.replace("TYPE", TYPE).replace("START", START), flags)


# (kind, pattern): the groups v and v2 are the values to replace. Patterns are searched in the whole line, because show
# output, logs, diffs and terminal captures put other text before a configuration line. They prefer to take too much.
RULES = [
    ("HASH", _rx(r"(?P<v>\$(?:1|5|6|8|9|14|y|apr1|2[aby])\$[./A-Za-z0-9$]+)", 0)),
    ("SECRET", _rx(r"\benable\s+(?:secret|password)\s+(?:level\s+\d+\s+)?TYPE(?P<v>\S.*)$")),
    ("SECRET", _rx(r"\busername\s+\S+\s(?:.*\s)?(?:secret|password)\s+TYPE(?P<v>\S.*)$")),
    ("SECRET", _rx(r"STARTpassword\s+TYPE(?P<v>\S.*)$")),
    ("SECRET", _rx(r"\bkey\s+config-key\s+password-encrypt\s+(?P<v>\S+)")),
    ("SECRET", _rx(r"STARTkey\s+(?!chain\b|generate\b|zeroize\b|config-key\b)TYPE(?P<v>\S.*)$")),
    ("SECRET", _rx(r"\bkey-string\s+TYPE(?P<v>\S+)")),
    ("SECRET", _rx(r"\bpre-shared-key\s+(?:(?:local|remote)\s+)?(?:(?:address|hostname)\s+.*?\bkey\s+)?TYPE(?:hex\s+)?(?P<v>\S+)")),
    ("SECRET", _rx(r"\bpre-share\s+key\s+TYPE(?P<v>\S+)")),
    ("SECRET", _rx(r"\bcrypto\s+isakmp\s+key\s+TYPE(?P<v>\S+)")),
    ("SECRET", _rx(r"\b(?:tacacs|radius)-server\s(?:.*\s)?key\s+TYPE(?P<v>\S.*)$")),
    ("SECRET", _rx(r"\bserver-key\s+TYPE(?P<v>\S+)")),
    ("COMMUNITY", _rx(r"\bsnmp-server\s+community\s+(?P<v>\S+)")),
    ("COMMUNITY", _rx(r"\bsnmp-server\s+host\s+\S+\s+(?:vrf\s+\S+\s+)?(?:(?:traps|informs)\s+)?"
                      r"(?:version\s+(?:1|2c|3\s+(?:auth|noauth|priv))\s+)?(?P<v>\S+)")),
    ("COMMUNITY", _rx(r"\bcommunity(?:[ _-](?:name|string|index))?\s*[:=]\s*[\"']?(?P<v>[^\s\"',;]+)")),
    ("SECRET", _rx(r"\bsnmp-server\s+user\s+.*?\bauth\s+(?:md5|sha(?:-?\d+)?(?:\s+(?:224|256|384|512))?)\s+(?P<v>\S+)"
                   r"(?:\s+priv\s+(?:des|3des|aes)(?:\s+(?:128|192|256))?\s+(?P<v2>\S+))?")),
    # Net-SNMP: snmp.conf and snmpd.conf
    ("SECRET", _rx(r"START(?:def(?:Auth|Priv)?Passphrase|createUser\s+\S+\s+\S+)\s+(?P<v>\"[^\"]+\"|\S+)(?:\s+(?:DES|AES\S*)\s+(?P<v2>\"[^\"]+\"|\S+))?")),
    ("COMMUNITY", _rx(r"START(?:defCommunity|r[ow]community6?)\s+(?P<v>\S+)")),
    ("SECRET", _rx(r"\bmessage-digest-key\s+\d+\s+md5\s+TYPE(?P<v>\S+)")),
    ("SECRET", _rx(r"\bauthentication-key\s+(?:\d+\s+(?:md5|hmac\S*|cmac\S*|sha\S*)\s+)?TYPE(?P<v>\S+)")),
    ("SECRET", _rx(r"\bneighbor\s+\S+\s+password\s+TYPE(?P<v>\S.*)$")),
    ("SECRET", _rx(r"\b(?:standby|vrrp|glbp)\s+(?:\d+\s+)?authentication\s+(?:text\s+|md5\s+key-string\s+TYPE)?(?!md5\b)(?P<v>\S+)")),
    ("SECRET", _rx(r"\bppp\s+(?:chap|pap\s+sent-username\s+\S+)\s+password\s+TYPE(?P<v>\S+)")),
    ("SECRET", _rx(r"\b(?:wpa-psk|set-key)\s+(?:ascii|hex)\s+TYPE(?P<v>\S+)")),
    ("SECRET", _rx(r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:(?P<v>[^\s@]+)@")),
    ("SECRET", _rx(r"(?<![\w-])[\w.-]*(?:password|passwd|passphrase|secret|psk|token|api[_-]?key|(?:auth|priv|shared|private)[_-]?key)"
                   r"[\"']?\s*(?::=|==|[:=])\s*[\"']?(?P<v>[^\s\"',;}]+)")),
    ("SECRET", _rx(r"(?<![\w-])key\s*=\s*[\"']?(?P<v>[^\s\"',;}]+)")),
    ("SECRET", _rx(r"\bcleartext\s+[\"']?(?P<v>[^\s\"';]+)")),
    ("SECRET", _rx(r"\b(?:sshpass\s+-p|bearer)\s*(?P<v>\S+)")),
    ("SECRET", _rx(r"\btest\s+aaa\s+group\s+\S+\s+\S+\s+(?P<v>\S+)")),
    ("SECRET", _rx(r"\bradtest\s+\S+\s+(?P<v>\S+)\s+\S+\s+\d+\s+(?P<v2>\S+)")),
    ("SECRET", _rx(r"\b(?:password|secret|key)\s+(?:0|4|5|6|7|8|9|10)\s+(?P<v>\S+)")),     # any other command with a type
    ("SECRET", _rx(r"\bLabOnly-[\w-]+", 0)),            # the lab credential set, wherever it shows
    ("KEY", _rx(r"\b(?:ssh-(?:rsa|dss|ed25519)|ecdsa-sha2-\S+)\s+(?P<v>[A-Za-z0-9+/=]{16,})", 0)),
    ("KEY", _rx(r"\b(?:SHA256:|MD5:)(?P<v>[A-Za-z0-9+/=:]{20,})", 0)),
    ("SERIAL", _rx(r"\b(?:Processor board ID|(?:System )?Serial (?:Number|No\.?|#)\s*:?|SN:)\s*(?P<v>[A-Z0-9]{6,})")),
    ("EMAIL", _rx(r"(?<![\w.+-])(?P<v>[\w.+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,})(?![\w-])", 0)),
]
SNMP_TOOL = re.compile(r"\bsnmp(?:get|getnext|walk|bulkget|bulkwalk|set|table|status|trap)\b")
SNMP_OPTIONS = [("COMMUNITY", re.compile(r"\s-c\s+(?P<v>\S+)")), ("SECRET", re.compile(r"\s-[AX]\s+(?P<v>\S+)"))]
STRICT_RULES = [
    ("USER", _rx(r"\b(?:username|snmp-server\s+user|sent-username)\s+(?P<v>\S+)")),
    ("USER", _rx(r"\buser(?:\s?(?:id|name))?\s*[:=]\s*(?P<v>[\w.-]+)")),
    ("USER", _rx(r"\bconfigured from \S+ by (?P<v>[\w.-]+)")),
    ("MAC", _rx(r"(?<![\w.:-])(?P<v>(?:[0-9a-f]{4}\.){2,3}[0-9a-f]{2,4}|(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2})(?![\w.:-])")),
]
IPV4 = re.compile(r"(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(?P<ptr>\.in-addr\.arpa)?(?!\.?\d)")
IPV6 = re.compile(r"(?<![\w:.])(?=[0-9A-Fa-f]*:[0-9A-Fa-f:]*:|::)[0-9A-Fa-f:]{2,39}(?![\w:])")
IP6_ARPA = re.compile(r"(?<![\w.])((?:[0-9A-Fa-f]\.){8,32})ip6\.arpa")
PEM = re.compile(r"-----BEGIN [^-\n]+-----.*?(?:-----END [^-\n]+-----|\Z)", re.S)
# `show running-config` prints certificates and RSA public keys as lines of hexadecimal words, ended by `quit`.
HEX_DUMP = re.compile(r"(?m)^[ \t]*(?:[0-9A-Fa-f]{8}[ \t]+){2,}[0-9A-Fa-f \t]*\n(?:[ \t]*(?:[0-9A-Fa-f]{2,8}[ \t]*)+\n)*")
FREE_TEXT = re.compile(r"^\W*(?:description|remark|banner|access-list \S+ remark|snmp-server (?:contact|location)|name)\s", re.I)
SENSITIVE = re.compile(r"\b(?:passwords?|passwd|passphrase|secrets?|community|psk|private[- ]key|token|credentials?)\b", re.I)
HARMLESS = re.compile(r"^\s*!|\bakm psk\s*$|password-encryption|password-recovery|\blogin\b|authentication (?:local|remote) pre-share\s*$", re.I)
NOT_IN_MAP = {"SECRET", "HASH", "COMMUNITY", "KEY"}


class Sanitizer:
    """Replaces values by placeholders and keeps one numbering for all texts it sees."""

    def __init__(self, strict=False):
        self.strict = strict
        self.names = {}             # {(kind, original value): placeholder}

    # ---------------------------------------------------------------- placeholders
    def token(self, kind, value):
        key = (kind, value)
        if key not in self.names:
            for (k, v), name in self.names.items():     # one value, one placeholder, even if two rules find it
                if v == value and k in NOT_IN_MAP and kind in NOT_IN_MAP:
                    return name
            self.names[key] = f"<{kind}-{sum(1 for k, _ in self.names if k == kind) + 1}>"
        return self.names[key]

    def _apply(self, rules, line):
        for kind, rx in rules:
            def swap(m, kind=kind):
                if not m.re.groupindex:
                    return self.token(kind, m.group(0))
                text, shift = m.group(0), -m.start()
                for group in sorted(m.re.groupindex):       # v, then v2: the order they have in the line
                    value = (m.group(group) or "").rstrip()
                    if not value or PLACEHOLDER.fullmatch(value):
                        continue
                    a, name = m.start(group) + shift, self.token(kind, _canon(kind, value))
                    text = text[:a] + name + text[a + len(value):]
                    shift += len(name) - len(value)
                return text
            line = rx.sub(swap, line)
        return line

    # ---------------------------------------------------------------- addresses
    def _v4(self, m):
        text, ptr = m.group(1), m.group("ptr") or ""
        try:
            ip = ipaddress.ip_address(".".join(reversed(text.split("."))) if ptr else text)
        except ValueError:
            return m.group(0)
        if int(ip) in MASKS or int(ip) in WILDCARDS:
            return m.group(0)
        if not any(ip in n for n in LOCAL_V4):
            return self.token("PUBLIC-IPV4", str(ip)) + ptr
        if self.strict and any(ip in n for n in PRIVATE_V4):
            return self.token("PRIVATE-IPV4", str(ip)) + ptr
        return m.group(0)

    def _v6(self, m):
        text = m.group(0)
        tail = ":" if text.endswith(":") and not text.endswith("::") else ""
        try:
            ip = ipaddress.IPv6Address(text[:-1] if tail else text)
        except ValueError:
            return text                 # a time, a MAC address, an interface list
        return (self._v6_name(ip) or text.removesuffix(tail)) + tail

    def _v6_name(self, ip):
        if not any(ip in n for n in LOCAL_V6):
            return self.token("PUBLIC-IPV6", str(ip))
        if self.strict and any(ip in n for n in PRIVATE_V6):
            return self.token("PRIVATE-IPV6", str(ip))
        return None

    def _arpa6(self, m):
        nibbles = "".join(reversed(m.group(1).replace(".", ""))).ljust(32, "0")
        name = self._v6_name(ipaddress.IPv6Address(int(nibbles, 16)))
        return f"{name}.ip6.arpa" if name else m.group(0)

    # ---------------------------------------------------------------- text
    def _pass(self, text):
        text = PEM.sub(lambda m: self.token("KEY", m.group(0)), text)
        text = HEX_DUMP.sub(lambda m: f"  {self.token('KEY', m.group(0))}\n", text)
        # A value learned in one place is replaced everywhere, longest first: a password can come back in a log line.
        learned = sorted((v for k, v in self.names if (k in NOT_IN_MAP or k == "USER") and len(v) >= 4 and "\n" not in v),
                         key=len, reverse=True)
        if learned:
            rx = re.compile(r"(?<![\w-])(?:" + "|".join(map(re.escape, learned)) + r")(?![\w-])")
            text = rx.sub(lambda m: next(n for (k, v), n in self.names.items() if v == m.group(0)), text)
        out, block = [], ""
        for line in text.split("\n"):
            if line and not line[0].isspace():
                block = line
            if not (block.startswith("key chain") and re.match(r"^\s+key\s+\d+\s*$", line)):    # a key number, no key
                if SNMP_TOOL.search(line):
                    line = self._apply(SNMP_OPTIONS, line)
                line = self._apply(RULES, line)
            if self.strict:
                line = self._apply(STRICT_RULES, line)
            line = IP6_ARPA.sub(self._arpa6, line)
            out.append(IPV6.sub(self._v6, IPV4.sub(self._v4, line)))
        return "\n".join(out)

    def clean(self, *texts):
        """The sanitized texts. The first pass learns the values, the second one replaces them everywhere."""
        for text in texts:
            self._pass(text)
        return [self._pass(text) for text in texts]

    # ---------------------------------------------------------------- report
    def counts(self):
        out = {}
        for kind, _ in self.names:
            out[kind] = out.get(kind, 0) + 1
        return out

    def address_map(self):
        """{placeholder: original} without any secret: enough to read an AI answer with the real addresses."""
        return {name: value for (kind, value), name in self.names.items() if kind not in NOT_IN_MAP}


def _canon(kind, value):
    """One spelling per value, so that the same MAC address gets one placeholder in every notation."""
    if kind == "MAC":
        digits = re.sub(r"[^0-9a-f]", "", value.lower())
        digits = digits[2:] if len(digits) == 14 and digits.startswith("01") else digits    # DHCP client ID: 01 + MAC
        return ":".join(digits[i:i + 2] for i in range(0, len(digits), 2))
    return value


def review(text):
    """(lines that still speak of a password or key, number of free-text lines) of a sanitized text."""
    rows = text.split("\n")
    odd = [(i, ln.strip()) for i, ln in enumerate(rows, 1)
           if SENSITIVE.search(ln) and not PLACEHOLDER.search(ln) and not HARMLESS.search(ln) and not FREE_TEXT.match(ln)]
    return odd, sum(1 for ln in rows if FREE_TEXT.match(ln))


def restore(text, names):
    """An AI answer with the original addresses in place of the placeholders."""
    return PLACEHOLDER.sub(lambda m: names.get(m.group(0), m.group(0)), text)


def _read(path):
    if path == "-":
        return sys.stdin.read()
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def _write_private(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(data)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Remove secrets and public addresses from show output before it goes to an AI tool.",
                                 epilog="Free text (descriptions, banners, host names) stays: read the result before you send it.")
    ap.add_argument("files", nargs="*", default=["-"], metavar="file", help="text files; standard input without one")
    ap.add_argument("--strict", action="store_true", help="also replace private addresses, MAC addresses and user names")
    ap.add_argument("--map", metavar="FILE", help="write placeholder -> address to FILE (mode 0600; keep it, never send it)")
    ap.add_argument("--check", action="store_true", help="print nothing but the report; exit status 1 if anything must be replaced")
    ap.add_argument("--restore", metavar="FILE", help="put the addresses of a --map file back into the text, for example an AI answer")
    args = ap.parse_args(argv)
    if args.restore and (args.map or args.check or args.strict):
        ap.error("--restore stands alone")
    try:
        texts = [_read(p) for p in args.files]
        if args.restore:
            sys.stdout.write("".join(restore(t, json.loads(_read(args.restore))) for t in texts))
            return 0
        tool = Sanitizer(args.strict)
        cleaned = tool.clean(*texts)
        if args.map:
            _write_private(args.map, json.dumps(tool.address_map(), indent=2) + "\n")
    except (OSError, ValueError) as exc:
        print(f"sanitize: {exc}", file=sys.stderr)
        return 2
    counts = tool.counts()
    print("sanitize: " + (", ".join(f"{n} {kind}" for kind, n in sorted(counts.items())) if counts else "nothing to replace"),
          file=sys.stderr)
    for path, text in zip(args.files, cleaned):
        odd, free = review(text)
        for number, line in odd:
            print(f"review: {os.path.basename(path)} line {number} speaks of a password or key: {line}", file=sys.stderr)
        if free:
            print(f"review: {os.path.basename(path)} has {free} free-text lines (description, remark, banner, contact, name): read them",
                  file=sys.stderr)
    if args.check:
        return 1 if cleaned != texts else 0
    for path, text in zip(args.files, cleaned):
        if len(cleaned) > 1:
            print(f"===== {os.path.basename(path)} =====")
        sys.stdout.write(text if text.endswith("\n") else text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

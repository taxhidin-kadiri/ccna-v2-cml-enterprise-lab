"""Checks of the service files (S2-2, gate G41).

Two layers:
1. Consistency (always runs, pure Python): the files under services/ are the text the CML
   files carry; server-side keys, users, ports and addresses match the device configs and
   the inventory (TACACS+/RADIUS keys and users, syslog host, DHCP relay targets, DNS
   records of the web sites, BIND primary/secondary, Ansible inventory vs VTY ACLs).
2. Real tools (run when installed; `make service-tools` installs them on Ubuntu/Debian):
   named-checkconf/named-compilezone, syslog-ng --syntax-only, dnsmasq --test, nginx -t,
   freeradius -XC, sshd -t, ssh -G, cloud-init schema, netplan generate, bash -n / sh -n,
   ansible-inventory and ansible-config validate. A missing tool is listed as skipped.
"""
from __future__ import annotations

import base64

import ipaddress
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

import build
import services

TOOLS = ["named-checkconf", "named-compilezone", "syslog-ng", "dnsmasq", "nginx", "freeradius", "sshd",
         "ssh", "ssh-keygen", "cloud-init", "netplan", "bash", "sh", "ansible-inventory", "ansible-config"]


def which(tool):
    for cand in (tool, f"/usr/sbin/{tool}", f"/sbin/{tool}"):
        p = shutil.which(cand)
        if p:
            return p
    return None


def run(cmd, **kw):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120, **kw)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 99, str(exc)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def tail(text, n=3):
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    return " | ".join(lines[-n:])[:300]


class Checker:
    def __init__(self, lab, root):
        self.lab = lab
        self.root = Path(root)
        self.probs = []
        self.ran = []
        self.skipped = set()
        self.env = build.jinja_env()

    # ------------------------------------------------------------------ helpers
    def read(self, rel):
        p = self.root / rel
        return p.read_text(encoding="utf-8") if p.is_file() else None

    def cfg(self, node, state="golden"):
        return self.read(f"configs/{state}/{node}.cfg") or ""

    def node_file(self, node, name, state="golden"):
        return self.read(f"configs/{state}/{node}/{name}")

    def tool(self, name):
        path = which(name)
        if path is None:
            self.skipped.add(name)
        return path

    # ------------------------------------------------------------------ 1. consistency
    def embedded(self):
        """services/<dir>/<NODE>/<file> == the text the node's CML configuration carries (both states)."""
        n = 0
        for node in self.lab.nodes:
            for f in services.node_files(self.lab, self.env, node):
                if isinstance(f["content"], bytes):
                    continue  # SFTP1 start-state bundle: gate G44 compares it with labs/
                rel = f["repo_path"] if f["repo_path"] and f["name"] not in ("ansible.cfg", "hosts.yml") \
                    else f"services/{f['dir']}/{node['name']}/{f['name']}"
                text = self.read(rel)
                if text is None:
                    self.probs.append(f"{rel} missing: run make build")
                    continue
                for state in build.STATES:
                    if node["platform"] == "ubuntu":
                        ud = yaml.safe_load(self.node_file(node["name"], "user-data", state) or "") or {}
                        stage = self.lab.data["services"]["ubuntu"]["stage_dir"]
                        wf = {w["path"]: (base64.b64decode(w["content"]).decode("utf-8", errors="replace") if w.get("encoding") == "b64"
                                          else w["content"]) for w in ud.get("write_files", [])}
                        got = wf.get(f"{stage}/{f['dir']}/{f['name']}")
                        ok = got is not None and got.rstrip("\n") == text.rstrip("\n")
                    elif f["cml_file"]:
                        ok = self.node_file(node["name"], f["cml_file"], state) == text
                    else:
                        boot = self.node_file(node["name"], "boot.sh", state) or ""
                        ok = f"<<'LABEOF'\n{text}LABEOF\n" in boot
                    n += 1
                    if not ok:
                        self.probs.append(f"{rel}: not carried unchanged by the {state} configuration of {node['name']}")
        self.ran.append(f"{n} service files carried unchanged in both states")

    def aaa(self):
        creds = self.lab.data["credentials"]
        tac = self.read("services/tacacs/TACACS1/tac_plus.conf") or ""
        rad = self.read("services/radius/RADIUS1/radiusd.conf") or ""
        users = self.read("services/radius/RADIUS1/users") or ""
        m = re.search(r"^key = (\S+)$", tac, re.M)
        tac_key = m.group(1) if m else None
        rad_keys = set(re.findall(r"^\s*secret = (\S+)$", rad, re.M))
        tac_users = set(re.findall(r"^user = (\S+) \{", tac, re.M))
        rad_users = set(re.findall(r"^(\S+) Cleartext-Password", users, re.M))
        for groupref in re.findall(r"member = (\S+)", tac):
            if f"group = {groupref} {{" not in tac:
                self.probs.append(f"tac_plus.conf: member {groupref} has no group")
        n = 0
        for node in self.lab.nodes:
            if not self.lab.is_cisco(node) or node["platform"] == "wireless-ap":
                continue
            text = self.cfg(node["name"])
            for block, keys, label in ((r"^tacacs server \S+\n((?: .*\n)+)", {tac_key}, "TACACS+"),
                                       (r"^radius server \S+\n((?: .*\n)+)", rad_keys, "RADIUS")):
                for b in re.findall(block, text, re.M):
                    km = re.search(r"^ key (\S+)$", b, re.M)
                    n += 1
                    if not km or km.group(1) not in keys:
                        self.probs.append(f"{node['name']}: {label} key does not match the server")
        for u in creds["aaa_users"]:
            if u["username"] not in tac_users:
                self.probs.append(f"tac_plus.conf: AAA user {u['username']} missing")
            if u["username"] not in rad_users:
                self.probs.append(f"RADIUS users: AAA user {u['username']} missing")
        if creds["wlan_8021x_user"]["username"] not in rad_users:
            self.probs.append("RADIUS users: WLAN 802.1X user missing")
        clients = re.findall(r"^\s*ipaddr = (\S+)$", rad, re.M)
        for node in self.lab.nodes:
            prof = node.get("profiles", {}).get("aaa")
            if prof and "radius" in prof:
                src = self._mgmt_v4(node)
                if src and not any(ipaddress.ip_address(src) in ipaddress.ip_network(c) for c in clients):
                    self.probs.append(f"{node['name']}: RADIUS source {src} is not a FreeRADIUS client")
        self.ran.append(f"AAA: {n} device server blocks use the server keys; users and RADIUS clients present")

    def _mgmt_v4(self, node):
        if node.get("loopback0"):
            return str(ipaddress.ip_interface(node["loopback0"]["ipv4"]).ip)
        for s in node.get("svis", []):
            if s["vlan"] == 99:
                return str(ipaddress.ip_interface(s["ipv4"]).ip)
        return None

    def syslog(self):
        conf = self.read("services/syslog/SYSLOG1/syslog-ng.conf") or ""
        port = str(self.lab.data["services"]["syslog"]["port"])
        if f"port({port})" not in conf:
            self.probs.append(f"syslog-ng.conf: no listener on port {port}")
        addr = services.first_v4(self.lab.node["SYSLOG1"])
        n = 0
        for node in self.lab.nodes:
            if not self.lab.is_cisco(node):
                continue
            hosts = re.findall(r"^logging host (\S+)", self.cfg(node["name"]), re.M)
            for h in hosts:
                n += 1
                if h != addr:
                    self.probs.append(f"{node['name']}: logging host {h} is not SYSLOG1 ({addr})")
        self.ran.append(f"syslog: {n} devices log to SYSLOG1 {addr}, UDP/TCP {port}")

    def dhcp_ext(self):
        node = self.lab.node["DHCP-EXT1"]
        addr = services.first_v4(node)
        conf = self.read("services/dnsmasq/DHCP-EXT1/dnsmasq.conf") or ""
        ranges = []
        for start, end, mask in re.findall(r"^dhcp-range=set:\S+?,([\d.]+),([\d.]+),([\d.]+),", conf, re.M):
            ranges.append(ipaddress.ip_network(f"{start}/{mask}", strict=False))
        n = 0
        for core in self.lab.nodes:
            for s in core.get("svis", []):
                if addr in s.get("helper", []):
                    n += 1
                    net = ipaddress.ip_interface(s["ipv4"]).network
                    if net not in ranges:
                        self.probs.append(f"{core['name']} Vlan{s['vlan']} relays to DHCP-EXT1 but {net} has no dhcp-range")
        self.ran.append(f"DHCP-EXT1: {n} relaying SVIs, each subnet has a dhcp-range")

    def dns(self):
        dns = self.lab.data["dns"]["internal"]
        p1 = services.first_v4(self.lab.node[dns["primary"]])
        p2 = services.first_v4(self.lab.node[dns["secondary"]])
        local2 = self.read("services/bind/DNS2/named.conf.local") or ""
        local1 = self.read("services/bind/DNS1/named.conf.local") or ""
        zones = [z["name"] for z in services.zone_data(self.lab)]
        for z in zones:
            if f'zone "{z}"' not in local1 or f'zone "{z}"' not in local2:
                self.probs.append(f"zone {z} not on both DNS1 and DNS2")
        if local2.count(f"primaries {{ {p1}; }};") != len(zones):
            self.probs.append(f"DNS2: every secondary zone must name primary {p1}")
        if local1.count(f"        {p2};") < len(zones):
            self.probs.append(f"DNS1: allow-transfer/also-notify must name {p2} in every zone")
        # web sites: the name a site answers to resolves to the node (internal) or its NAT global (public view)
        names = {}
        for z in dns["zones"]:
            for r in z["records"]:
                names.setdefault(f"{r['name']}.{z['name']}", set()).update(x for x in (r.get("a"), r.get("aaaa")) if x)
            for c in z.get("cnames", []):
                names[f"{c['name']}.{z['name']}"] = names.get(f"{c['target']}.{z['name']}", set())
        pub = self.lab.data["dns"]["public"]
        pub_names = {r["name"]: {x for x in (r.get("a"), r.get("aaaa")) if x} for r in pub["records"]}
        for c in pub.get("cnames", []):
            pub_names[c["name"]] = pub_names.get(c["target"], set())
        for node in services.svc_nodes(self.lab, "web"):
            own = {services.first_v4(node), services.first_v6(node)} - {None}
            for name in [node["web"]["server_name"]] + node["web"]["aliases"]:
                got = names.get(name, set()) | pub_names.get(name, set())
                if not got:
                    self.probs.append(f"{node['name']}: web name {name} has no DNS record")
                elif not (got & own) and node["name"] != "WEB-DMZ":
                    self.probs.append(f"{node['name']}: {name} resolves to {sorted(got)}, not to the node")
        self.ran.append(f"DNS: {len(zones)} zones on DNS1 (primary {p1}) and DNS2 (secondary {p2}); web names resolve")

    def ansible(self):
        hosts, _ = services.ansible_hosts(self.lab)
        inv = yaml.safe_load(self.read("ansible/inventory/hosts.yml") or "") or {}
        inv_hosts = inv.get("all", {}).get("children", {}).get("cisco", {}).get("hosts", {}) or {}
        want = {n["name"] for n in self.lab.nodes if self.lab.is_cisco(n) and n["platform"] != "wireless-ap"}
        if set(inv_hosts) != want:
            self.probs.append(f"ansible inventory hosts differ from the Cisco devices: {sorted(set(inv_hosts) ^ want)}")
        ans = services.first_v4(self.lab.node["ANSIBLE1"])
        n = 0
        for h in hosts:
            text = self.cfg(h["name"])
            m = re.search(r"^ access-class (\S+) in", text, re.M)
            if m:
                n += 1
                acl = m.group(1)
                ok = re.search(rf"^access-list {re.escape(acl)} permit host {re.escape(ans)}$", text, re.M) or \
                    re.search(rf"^ip access-list standard {re.escape(acl)}\n(?: .*\n)*? permit (?:host )?{re.escape(ans)}\b", text, re.M)
                if not ok:
                    self.probs.append(f"{h['name']}: VTY ACL {acl} does not permit ANSIBLE1 {ans}")
        self.ran.append(f"Ansible: {len(inv_hosts)} hosts; {n} VTY ACLs permit ANSIBLE1 {ans}")

    def leftovers(self):
        from validate import LEFTOVER
        n = 0
        for d in ("services", "ansible/inventory"):
            for p in sorted((self.root / d).rglob("*")):
                if p.is_file() and p.name != ".gitkeep":
                    n += 1
                    for k, line in enumerate(p.read_text(encoding="utf-8").splitlines(), start=1):
                        if LEFTOVER.search(line):
                            self.probs.append(f"{p.relative_to(self.root)}:{k}: template leftover: {line.strip()[:80]}")
                        if line != line.rstrip():
                            self.probs.append(f"{p.relative_to(self.root)}:{k}: trailing whitespace")
        self.ran.append(f"{n} files under services/ and ansible/inventory/ free of template leftovers")

    # ------------------------------------------------------------------ 2. real tools
    def t_bind(self):
        if not (self.tool("named-checkconf") and self.tool("named-compilezone")):
            return
        for node in ("DNS1", "DNS2"):
            with tempfile.TemporaryDirectory() as td:
                d = Path(td)
                for name in ("named.conf.options", "named.conf.local"):
                    text = self.read(f"services/bind/{node}/{name}") or ""
                    text = text.replace("/var/lib/bind/", f"{d}/").replace("/var/cache/bind", str(d))
                    (d / name).write_text(text)
                for z in (self.root / "services/bind" / node).glob("db.*"):
                    shutil.copy(z, d / z.name)
                (d / "named.conf").write_text(f'include "{d}/named.conf.options";\ninclude "{d}/named.conf.local";\n')
                rc, out = run([which("named-checkconf"), "-z", str(d / "named.conf")])
                if rc:
                    self.probs.append(f"named-checkconf -z {node}: {tail(out)}")
        # compiled zones contain exactly the inventory records
        n = 0
        for z in services.zone_data(self.lab):
            path = self.root / "services/bind/DNS1" / z["file"]
            rc, out = run([which("named-compilezone"), "-q", "-f", "text", "-F", "text", "-o", "-", z["name"], str(path)])
            if rc:
                self.probs.append(f"named-compilezone {z['name']}: {tail(out)}")
                continue
            got = set()
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[3] in ("A", "AAAA", "PTR", "CNAME", "MX", "NS"):
                    got.add((parts[0].lower(), parts[3], " ".join(parts[4:]).lower()))
            for owner, rtype, data in z["records"]:
                fq = f"{z['name']}." if owner == "@" else (owner if owner.endswith(".") else f"{owner}.{z['name']}.")
                if rtype == "AAAA":
                    data = str(ipaddress.ip_address(data))
                n += 1
                if (fq.lower(), rtype, data.lower()) not in got:
                    self.probs.append(f"zone {z['name']}: {fq} {rtype} {data} missing after compilation")
        self.ran.append(f"named-checkconf -z (DNS1, DNS2); named-compilezone: {n} records present")

    def t_simple(self):
        checks = []
        if self.tool("syslog-ng"):
            checks.append(("syslog-ng --syntax-only", [which("syslog-ng"), "--syntax-only", "-f",
                                                        str(self.root / "services/syslog/SYSLOG1/syslog-ng.conf")]))
        if self.tool("dnsmasq"):
            for node in ("DHCP-EXT1", "PUB-DNS"):
                checks.append((f"dnsmasq --test {node}", [which("dnsmasq"), "--test",
                                                          f"--conf-file={self.root / 'services/dnsmasq' / node / 'dnsmasq.conf'}"]))
        if self.tool("bash"):
            for p in sorted((self.root / "services").rglob("*.sh")):
                checks.append((f"bash -n {p.relative_to(self.root)}", ["bash", "-n", str(p)]))
        if self.tool("sh"):
            for state in build.STATES:
                for p in sorted((self.root / "configs" / state).glob("*/*")):
                    if p.name in ("boot.sh", "node.cfg", "iosxe_config.txt"):
                        checks.append((f"sh -n {p.relative_to(self.root)}", ["sh", "-n", str(p)]))
        if self.tool("ssh"):
            checks.append(("ssh -G (ANSIBLE1 ssh_config)", ["ssh", "-G", "-F",
                                                            str(self.root / "services/ansible/ANSIBLE1/ssh_config"), "10.0.0.1"]))
        if self.tool("ansible-inventory"):
            checks.append(("ansible-inventory --list", [which("ansible-inventory"), "-i",
                                                        str(self.root / "ansible/inventory/hosts.yml"), "--list"]))
        for label, cmd in checks:
            rc, out = run(cmd, stdin=subprocess.DEVNULL)
            if rc:
                self.probs.append(f"{label}: {tail(out)}")
        if self.tool("ansible-config"):
            env = dict(os.environ, ANSIBLE_CONFIG=str(self.root / "ansible/ansible.cfg"))
            rc, out = run([which("ansible-config"), "validate"], env=env)
            if rc or "Found unknown" in out:
                self.probs.append(f"ansible-config validate: {tail(out)}")
            else:
                checks.append(("ansible-config validate", None))
        self.ran.append(f"{len(checks)} syntax checks (syslog-ng, dnsmasq, bash/sh -n, ssh -G, ansible)")

    def t_nginx(self):
        if not self.tool("nginx"):
            return
        n = 0
        for node in services.svc_nodes(self.lab, "web"):
            with tempfile.TemporaryDirectory() as td:
                d = Path(td)
                text = self.read(f"services/nginx/{node['name']}/default.conf") or ""
                # bind test-only sockets: port 80 needs root and the sandbox may lack IPv6 (syntax is unchanged)
                text = text.replace("listen 80 default_server;", "listen 127.0.0.1:18080 default_server;")
                text = "\n".join(ln for ln in text.splitlines() if "listen [::]:80" not in ln) + "\n"
                (d / "site.conf").write_text(text)
                (d / "nginx.conf").write_text(f"pid {d}/nginx.pid;\nerror_log {d}/error.log;\nevents {{}}\n"
                                              f"http {{\n    access_log off;\n    include {d}/site.conf;\n}}\n")
                rc, out = run([which("nginx"), "-t", "-q", "-c", str(d / "nginx.conf"), "-p", f"{d}/"])
                n += 1
                if rc:
                    self.probs.append(f"nginx -t {node['name']}: {tail(out)}")
        self.ran.append(f"nginx -t: {n} sites")

    def t_radius(self):
        fr = self.tool("freeradius")
        base = Path("/etc/freeradius/3.0")
        if not fr:
            return
        if os.geteuid() != 0 or not os.access(base / "certs", os.R_OK):
            self.skipped.add("freeradius (needs root to read /etc/freeradius/3.0)")
            return
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "raddb"
            shutil.copytree(base, d, symlinks=True)
            text = (self.read("services/radius/RADIUS1/radiusd.conf") or "").replace(
                "raddbdir = /etc/freeradius/3.0", f"raddbdir = {d}")
            (d / "radiusd.conf").write_text(text)
            shutil.copy(self.root / "services/radius/RADIUS1/users", d / "mods-config/files/authorize")
            os.chmod(td, 0o755)
            subprocess.run(["chgrp", "-R", "freerad", str(d)], check=False)
            subprocess.run(["chmod", "-R", "g+rX", str(d)], check=False)
            rc, out = run([fr, "-XC", "-d", str(d)])
            if rc or "Configuration appears to be OK" not in out:
                self.probs.append(f"freeradius -XC: {tail(out)}")
            for line in out.splitlines():
                if "authorize]:" in line:
                    self.probs.append(f"freeradius users: {line.strip()[:200]}")
        self.ran.append("freeradius -XC: radiusd.conf + users load")

    def t_ssh(self):
        if not (self.tool("sshd") and self.tool("ssh-keygen")):
            return
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            run([which("ssh-keygen"), "-q", "-t", "ed25519", "-N", "", "-f", str(d / "hk")])
            shutil.copy(self.root / "services/sftp/SFTP1/60-lab-sftp.conf", d / "60.conf")
            (d / "sshd_config").write_text(f"HostKey {d}/hk\nInclude {d}/60.conf\nSubsystem sftp /usr/lib/openssh/sftp-server\n")
            Path("/run/sshd").mkdir(exist_ok=True) if os.geteuid() == 0 else None
            rc, out = run([which("sshd"), "-t", "-f", str(d / "sshd_config")])
            if rc and "privilege separation" not in out:
                self.probs.append(f"sshd -t SFTP1 drop-in: {tail(out)}")
            elif rc:
                self.skipped.add("sshd -t (no /run/sshd)")
                return
        self.ran.append("sshd -t: SFTP1 drop-in")

    def t_cloud(self):
        n = 0
        ci, npl = self.tool("cloud-init"), self.tool("netplan")
        for node in self.lab.nodes:
            if node["platform"] != "ubuntu":
                continue
            for state in build.STATES:
                ud = self.root / "configs" / state / node["name"] / "user-data"
                nc = self.root / "configs" / state / node["name"] / "network-config"
                text = ud.read_text(encoding="utf-8")
                if not text.startswith("#cloud-config\n"):
                    self.probs.append(f"{ud.relative_to(self.root)}: does not start with #cloud-config")
                try:
                    yaml.safe_load(text)
                    yaml.safe_load(nc.read_text(encoding="utf-8"))
                except yaml.YAMLError as exc:
                    self.probs.append(f"{node['name']} {state}: YAML error {str(exc)[:120]}")
                if ci:
                    rc, out = run([ci, "schema", "-c", str(ud)])
                    if rc:
                        self.probs.append(f"cloud-init schema {ud.relative_to(self.root)}: {tail(out)}")
                if npl and state == "golden":
                    with tempfile.TemporaryDirectory() as td:
                        npd = Path(td) / "etc/netplan"
                        npd.mkdir(parents=True)
                        tgt = npd / "50-cloud-init.yaml"
                        shutil.copy(nc, tgt)
                        os.chmod(tgt, 0o600)
                        rc, out = run([npl, "generate", "--root-dir", td])
                        if rc:
                            self.probs.append(f"netplan generate {node['name']}: {tail(out)}")
                n += 1
        self.ran.append(f"cloud-init: {n} user-data/network-config pairs parse"
                        + (", pass `cloud-init schema`" if ci else "") + (" and `netplan generate`" if npl else ""))


def check(lab, root):
    c = Checker(lab, root)
    for step in (c.embedded, c.aaa, c.syslog, c.dhcp_ext, c.dns, c.ansible, c.leftovers,
                 c.t_bind, c.t_simple, c.t_nginx, c.t_radius, c.t_ssh, c.t_cloud):
        step()
    info = list(c.ran)
    if c.skipped:
        info.append("skipped (tool not installed here; `make service-tools`): " + ", ".join(sorted(c.skipped)))
    return c.probs, info


def tool_versions():
    """Versions of the service tools for the validation report."""
    out = []
    for label, cmd in (("BIND", ["named-checkconf", "-v"]), ("syslog-ng", ["syslog-ng", "--version"]),
                       ("dnsmasq", ["dnsmasq", "--version"]), ("nginx", ["nginx", "-v"]),
                       ("FreeRADIUS", ["freeradius", "-v"]), ("OpenSSH", ["ssh", "-V"]),
                       ("cloud-init", ["cloud-init", "--version"]),
                       ("netplan.io", ["dpkg-query", "-W", "-f", "${Version}", "netplan.io"]),
                       ("tshark (G48)", ["tshark", "--version"]), ("tcpdump (G48)", ["tcpdump", "--version"])):
        path = which(cmd[0])
        if not path:
            out.append((label, "not installed"))
            continue
        _, text = run([path] + cmd[1:])
        line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "?")
        out.append((label, line[:80]))
    return out

"""Simulated devices for gate G50 (S4-4): the real Ansible playbooks run end to end without CML.

This is a test double, not a source of device behaviour. Nothing it prints may be presented as captured from a device:
the documents label every block SAMPLE, and the show output it returns is the SAMPLE text that the inventory and
generator/golden.py already hold for the checks. What it proves is the logic of the playbooks and of the documented
commands: targets, logins, prompts, files, comparisons, verdicts, and that a ticket goes in, shows and comes out again.

- SimDevice: one Cisco device behind a paramiko SSH server on its own 127.0.0.0/8 address. It keeps a configuration
  tree (startstates.simulate has the IOS line semantics), a small file system and the outputs of its show commands. It
  understands what the playbooks and the exercises send: show, configure terminal, copy scp:/sftp:, dir, delete,
  configure replace. Anything else gets the IOS "Invalid input" answer.
- SimFileServer: SFTP1, a paramiko SSH server with password login, a shell for the commands ANSIBLE1 sends and an SFTP
  subsystem (OpenSSH scp and sftp both use it), on a directory tree like the one lab-bootstrap.sh creates.
- SimLab: both of them plus a working copy of ~/lab. The inventory points at the 127.x addresses; `ssh`, `scp` and
  `sftp` get a client configuration that maps SFTP1's address to the simulated server. run() executes a documented
  command there and returns its output with the simulated addresses, paths and the run marker put back.
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import threading
from pathlib import Path

import golden
import services
import startstates

HOSTNAME_OK = re.compile(r"^[A-Z0-9-]+$")
# Commands that open a configuration mode: ios_config sends a block without indentation (parents, then their lines).
OPENS_MODE = re.compile(r"^(interface|router ospf|ipv6 router ospf|line|vlan|ip access-list|ip dhcp pool|tacacs server|"
                        r"radius server|aaa group server|crypto ikev2 \S+|crypto ipsec (profile|transform-set)|"
                        r"ipv6 nd raguard policy|route-map|wireless|wlan)\b")
OPENS_SUBMODE = re.compile(r"^(vrrp \d+ address-family|address-family)\b")
INVALID = "              ^\n% Invalid input detected at '^' marker.\n"
RUN_MARKER = re.compile(r"\b\d{8}T\d{6}Z\b")
MARKER_GLOB = "[0-9]" * 8 + "T" + "[0-9]" * 6 + "Z"
# `<run>` in a documented path: the folder it is in, the text before the marker and the label behind it.
RUN_PATH = re.compile(r"(?P<dir>evidence|backups|backup|reports)/(?P<pre>[\w-]*)<run>(?P<label>[\w-]*)")
RESULT_HEAD = re.compile(r"^\S+ \| (SUCCESS|CHANGED|FAILED!|UNREACHABLE!)")
# Lines of the simulation itself: the cryptography package warns about DSA on every start of ansible.
NOISE = re.compile(r"CryptographyDeprecationWarning|from cryptography\.")


def loopback(addr):
    """127.x address that stands for a lab address: 10.10.99.11 -> 127.10.99.11, 10.0.0.3 -> 127.100.0.3 (127.0.0.1 is
    the source address of every client here); provider addresses get their own block."""
    a, b, c, d = addr.split(".")
    if b == "0":
        b = "100"
    return f"127.{b}.{c}.{d}" if a == "10" else f"127.{200 + int(a) % 50}.{c}.{d}"


def indent(lines):
    """Lines as ios_config sends them (no indentation) with one space per configuration mode."""
    out, depth = [], 0
    for line in lines:
        if line != line.lstrip():           # typed with indentation: keep it
            out.append(line)
            continue
        if OPENS_MODE.match(line.removeprefix("no ")):
            depth = 0
            out.append(line)
            depth = 0 if line.startswith("no ") else 1
        elif OPENS_SUBMODE.match(line) and depth:
            out.append(" " * depth + line)
            depth += 1
        elif line == "exit":
            depth = max(depth - 1, 0)
        else:
            out.append(" " * depth + line)
    return out


class SimDevice:
    """State and command line of one Cisco device."""

    def __init__(self, name, config, logins, files, fs="unix:"):
        self.name = name
        self.golden = startstates.canon(startstates.tree(config))
        self.config = shown(startstates.tree(config))
        self.logins = logins                # {user: password}
        self.outputs = {}                   # {command: text} in golden
        self.fault_outputs = {}             # {command: text} while a device of the lab differs from golden
        self.lab_changed = lambda: not self.is_golden()
        self.on_change = lambda: None       # called after every configuration change
        self.server = files                 # SimFileServer the copy commands reach (None: no route)
        self.fs = fs
        self.disk = {}
        self.known = None                   # known(command) -> bool: a command the lab documents use on this device
        self.commands = []
        self.lock = threading.Lock()

    # ---------------------------------------------------------------- state
    def text(self):
        return "\n".join(startstates.untree(self.config)) + "\nend\n"

    def is_golden(self):
        return startstates.canon(self.config) == self.golden

    def configure(self, lines):
        with self.lock:
            self.config = startstates.simulate(self.text(), indent(lines), replace=True)
        self.on_change()

    # ---------------------------------------------------------------- EXEC commands
    def execute(self, line, ask=lambda prompt: ""):
        """Output of one EXEC command; ask(prompt) returns what the user answers."""
        line = " ".join(line.split())
        self.commands.append(line)
        if line.startswith("terminal "):
            return ""
        if line == "show privilege":
            return "Current privilege level is 15\n"
        if line == "show version":
            return f"Cisco IOS Software, simulated command line of gate G50, Version 17.x\n{self.name} uptime is 1 hour\n"
        if line == "show clock":
            return "10:15:02.123 UTC Fri Jan 15 2027\n"
        if line == "show file systems":
            return f"File Systems:\n\n       Size(b)       Free(b)      Type  Flags  Prefixes\n*   2147479552    1073741824      disk     rw   {self.fs}\n"
        for rx, fn in ((r"show running-config(?: \| include (?P<inc>.+)| interface (?P<itf>\S+))?$", self._running),
                       (r"copy (?P<src>\S+) (?P<dst>\S+)$", self._copy),
                       (r"dir (?P<path>\S+)$", self._dir),
                       (r"delete /force (?P<path>\S+)$", self._delete),
                       (r"configure replace (?P<path>\S+) force$", self._replace),
                       (r"show archive config differences (?P<a>\S+) (?P<b>\S+)$", self._differences)):
            m = re.match(rx, line)
            if m:
                return fn(ask=ask, **m.groupdict())
        if line in self.fault_outputs and self.lab_changed():
            return self.fault_outputs[line].rstrip("\n") + "\n"
        if line in self.outputs:
            return self.outputs[line].rstrip("\n") + "\n"
        if self.known and self.known(line):
            return ""
        return INVALID

    def _running(self, inc=None, itf=None, ask=None):
        if itf:
            body = next((startstates.untree([n]) for n in self.config if n[0] == f"interface {itf}"), None)
            return INVALID if body is None else "\n".join(["Building configuration...", ""] + body + ["end"]) + "\n"
        if inc:
            return "\n".join(x for x in self.text().splitlines() if re.search(inc, x)) + "\n"
        return f"Building configuration...\n\nCurrent configuration : {len(self.text())} bytes\n!\n{self.text()}"

    def _remote(self, url, ask, what, name=""):
        """(server file path, device file name) of a scp: or sftp: URL, or (None, error). The questions and their order are
        those of DECISIONS.md D-250 (a published IOS session; classified Expected)."""
        m = re.match(r"^(scp|sftp):(?://(?:(?P<user>[^:@/]+)(?::(?P<pw>[^@/]+))?@)?(?P<host>[^/]+)/(?P<path>\S+))?$", url)
        if what == "Destination" or not m["host"]:      # with a complete source URL IOS asks for the destination only
            host = ask(f"Address or name of remote host [{m['host'] or ''}]? ") or m["host"]
            user = ask(f"{what} username [{m['user'] or self.name}]? ") or m["user"] or self.name
            path = ask(f"{what} filename [{m['path'] or self.name.lower() + '-confg'}]? ") or m["path"]
        else:
            host, user, path = m["host"], m["user"], m["path"]
        if what == "Source":
            name = ask(f"Destination filename [{name}]? ") or name
        password = m["pw"] or ask("Password: ")
        srv = self.server
        if srv is None or not srv.up or host != srv.address:
            return None, f"%Error opening {m[1]}://*****@{host}/{path} (Undefined error)\n"
        if (user, password) != srv.login:
            return None, f"%Error opening {m[1]}://*****@{host}/{path} (Permission denied)\n"
        return srv.home / path, name

    def _copy(self, src, dst, ask):
        if src == "running-config" and dst.startswith(("scp:", "sftp:")):
            target, err = self._remote(dst, ask, "Destination")
            if target is None:
                return err
            if not target.parent.is_dir():
                return f"%Error writing {target.name} (No such file or directory)\n"
            target.write_text(self.text(), encoding="utf-8")
            return f"Writing {target.name}\n!\n{len(self.text())} bytes copied in 0.512 secs\n"
        if src.startswith(("scp:", "sftp:")) and dst.startswith(self.fs):
            source, name = self._remote(src, ask, "Source", dst[len(self.fs):])
            if source is None:
                return name
            if not source.is_file():
                return f"%Error opening {source.name} (No such file or directory)\n"
            self.disk[name] = source.read_text(encoding="utf-8")
            return f"!\n{len(self.disk[name].encode())} bytes copied in 0.498 secs\n"
        return INVALID

    def _dir(self, path, ask=None):
        name = path[len(self.fs):] if path.startswith(self.fs) else ""
        rows = {n: t for n, t in self.disk.items() if not name or n == name}
        if name and not rows:
            return f"%Error opening {path} (No such file or directory)\n"
        body = "".join(f"{i:>5}  -rw-  {len(t.encode()):>10}  Jan 15 2027 08:00:00 +00:00  {n}\n"
                       for i, (n, t) in enumerate(sorted(rows.items()), start=1))
        return f"Directory of {self.fs}/\n\n{body}\n2147479552 bytes total (1073741824 bytes free)\n"

    def _delete(self, path, ask=None):
        self.disk.pop(path[len(self.fs):], None)
        return ""

    def _file(self, path):
        if path == "system:running-config":
            return self.text()
        return self.disk.get(path[len(self.fs):]) if path.startswith(self.fs) else None

    def _replace(self, path, ask=None):
        text = self._file(path)
        if text is None:
            return f"%Error opening {path} (No such file or directory)\n"
        with self.lock:
            self.config = shown(startstates.tree(text))
        self.on_change()
        return "Total number of passes: 1\nRollback Done\n"

    def _differences(self, a, b, ask=None):
        texts = [self._file(a), self._file(b)]
        if None in texts:
            return f"%Error opening {a if texts[0] is None else b} (No such file or directory)\n"
        flat = [{(p, ln) for p, ln in _paths(shown(startstates.tree(t)))} for t in texts]
        if startstates.canon(startstates.tree(texts[0])) == startstates.canon(startstates.tree(texts[1])):
            return "!Contextual Config Diffs:\n!No changes were found\n"
        out = ["!Contextual Config Diffs:"]
        for sign, rows in (("+", flat[1] - flat[0]), ("-", flat[0] - flat[1])):
            last = None
            for parent, line in sorted(rows):
                if parent and parent != last:
                    out.append(parent)
                last = parent
                out.append(f" {sign}{line}" if parent else f"{sign}{line}")
        return "\n".join(out) + "\n"


def shown(tree):
    """The tree without `no shutdown`: IOS accepts the line and never shows it, so a later `shutdown` is a new line."""
    return [(ln, shown(ch)) for ln, ch in tree if ln != "no shutdown"]


def _paths(tree, parent=""):
    for line, children in tree:
        yield parent, line
        yield from _paths(children, line)


# --------------------------------------------------------------------- SSH servers
def _paramiko():
    import logging

    import paramiko
    logging.getLogger("paramiko").setLevel(logging.CRITICAL)
    return paramiko


class _Listener:
    """Accept loop of one simulated SSH server."""

    def __init__(self, address, port, key, make_server, on_channel, subsystem=None):
        self.key, self.make_server, self.on_channel, self.subsystem = key, make_server, on_channel, subsystem
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((address, port))
        self.sock.listen(50)
        self.port = self.sock.getsockname()[1]
        self.transports = []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        paramiko = _paramiko()
        transport = paramiko.Transport(conn)
        self.transports.append(transport)
        transport.add_server_key(self.key)
        if self.subsystem:
            transport.set_subsystem_handler("sftp", _sftp_server_class(), self.subsystem)
        server = self.make_server()
        try:
            transport.start_server(server=server)
            while transport.is_active():
                chan = transport.accept(1)
                if chan is not None and server.wants_shell(chan):
                    threading.Thread(target=self.on_channel, args=(chan, server), daemon=True).start()
        except (paramiko.SSHException, EOFError, OSError):
            pass            # a port check (wait_for) connects and leaves; a refused login ends the session

    def close(self):
        self.sock.close()
        for t in self.transports:
            t.close()


def _sftp_server_class():
    paramiko = _paramiko()

    class SftpServer(paramiko.SFTPServer):
        """scp and sftp report the exit status of the remote sftp-server, which paramiko does not send."""

        def start_subsystem(self, name, transport, channel):
            super().start_subsystem(name, transport, channel)
            channel.send_exit_status(0)
    return SftpServer


def _server_class():
    paramiko = _paramiko()

    class Server(paramiko.ServerInterface):
        def __init__(self, logins):
            self.logins = logins
            self.command = None
            self.ready = threading.Event()
            self.subsystem = False

        def get_allowed_auths(self, username):
            return "password"

        def check_auth_password(self, username, password):
            return paramiko.AUTH_SUCCESSFUL if self.logins.get(username) == password else paramiko.AUTH_FAILED

        def check_channel_request(self, kind, chanid):
            return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

        def check_channel_pty_request(self, *args):
            return True

        def check_channel_shell_request(self, channel):
            self.ready.set()
            return True

        def check_channel_exec_request(self, channel, command):
            self.command = command.decode()
            self.ready.set()
            return True

        def check_channel_subsystem_request(self, channel, name):
            self.subsystem = True
            self.ready.set()
            return super().check_channel_subsystem_request(channel, name)

        def wants_shell(self, channel):
            self.ready.wait(10)
            return not self.subsystem
    return Server


def _shell(dev, chan):
    """The interactive session of one device: echo, prompt, configuration mode."""
    buf = b""

    def readline():
        nonlocal buf
        while True:
            m = re.search(rb"[\r\n]", buf)
            if m:
                line, buf = buf[:m.start()], buf[m.end():]
                return line.decode("utf-8", errors="replace")
            data = chan.recv(4096)
            if not data:
                raise EOFError
            buf += data

    def write(text):
        chan.sendall(text.replace("\n", "\r\n").encode())

    def ask(prompt):
        write(prompt)
        answer = readline()
        write(("" if "assword" in prompt else answer) + "\n")
        return answer

    config = None
    try:
        write(f"\n{dev.name}#")
        while True:
            line = readline().rstrip()
            write(line + "\n")
            if config is not None:
                if line == "end":
                    dev.configure(config)
                    config = None
                elif line:
                    config.append(line)
            elif line == "configure terminal":
                config = []
                write("Enter configuration commands, one per line.  End with CNTL/Z.\n")
            elif line == "exit":
                break
            elif line:
                write(dev.execute(line, ask))
            write(f"{dev.name}{'(config)' if config is not None else ''}#")
        chan.close()
    except (EOFError, OSError):
        pass            # the client ended the session


class SimFileServer:
    """SFTP1: the directories of lab-bootstrap.sh under `root`, reached with ssh, scp and sftp."""

    def __init__(self, address, login, root, states):
        self.address, self.login, self.root, self.up = address, login, Path(root), True
        self.home = self.root / "home" / login[0]
        self.home.mkdir(parents=True)
        for name in ("backups", "start-states", "software"):
            (self.root / "srv" / "lab" / name).mkdir(parents=True)
            (self.home / name).symlink_to(f"../../srv/lab/{name}")
        for rel, text in states.items():
            path = self.home / "start-states" / rel
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def shell(self, chan, server):
        """Run one command in the lab user's home directory."""
        cp = subprocess.run(["sh", "-c", server.command or "true"], cwd=self.home, capture_output=True, timeout=60,
                            env={"PATH": os.environ["PATH"], "HOME": str(self.home), "LC_ALL": "C.UTF-8"})
        chan.sendall(cp.stdout)
        chan.sendall_stderr(cp.stderr)
        chan.send_exit_status(cp.returncode)
        chan.close()

    def sftp_interface(self):
        paramiko = _paramiko()
        home, root = self.home, self.root

        def real(path):
            virtual = os.path.normpath(os.path.join("/" + str(home.relative_to(root)), path))
            return root / virtual.lstrip("/")

        def guard(fn):
            def wrapped(*args, **kwargs):
                try:
                    return fn(*args, **kwargs)
                except OSError as exc:
                    return paramiko.SFTPServer.convert_errno(exc.errno)
            return wrapped

        class Handle(paramiko.SFTPHandle):
            """An open file: scp also reads and sets the attributes of the open file (fstat, fsetstat)."""

            @guard
            def stat(self):
                return paramiko.SFTPAttributes.from_stat(os.fstat(self.writefile.fileno()))

            @guard
            def chattr(self, attr):
                if attr.st_mode is not None:
                    os.fchmod(self.writefile.fileno(), stat.S_IMODE(attr.st_mode))
                return paramiko.SFTP_OK

        class Files(paramiko.SFTPServerInterface):
            def canonicalize(self, path):
                return "/" + str(real(path).relative_to(root)).removeprefix(".")

            @guard
            def list_folder(self, path):
                out = []
                for name in sorted(os.listdir(real(path))):
                    attr = paramiko.SFTPAttributes.from_stat(os.stat(real(path) / name))
                    attr.filename = name
                    out.append(attr)
                return out

            @guard
            def stat(self, path):
                return paramiko.SFTPAttributes.from_stat(os.stat(real(path)))

            lstat = stat

            @guard
            def open(self, path, flags, attr):
                fd = os.open(real(path), flags, 0o644)
                mode = "r+b" if flags & os.O_RDWR else ("wb" if flags & os.O_WRONLY else "rb")
                handle = Handle(flags)
                handle.readfile = handle.writefile = os.fdopen(fd, mode)
                return handle

            @guard
            def mkdir(self, path, attr):
                os.mkdir(real(path))
                return paramiko.SFTP_OK

            @guard
            def chattr(self, path, attr):
                if attr.st_mode is not None:
                    os.chmod(real(path), stat.S_IMODE(attr.st_mode))
                return paramiko.SFTP_OK
        return Files


# --------------------------------------------------------------------- the lab of one gate run
def sample_outputs(lab):
    """{device: {command: SAMPLE text}} of the golden checks, the module checks and the evidence samples."""
    out = {}
    _, samples = golden.build(lab)
    for (dev, cmd), text in samples["devices"].items():
        out.setdefault(dev, {})[cmd] = text
    extra = [(d, c) for m in lab.data.get("modules", []) for d, cs in (m.get("checks") or {}).items() for c in cs]
    for dev, check in extra:
        out.setdefault(dev, {}).setdefault(check["cmd"], check["sample"])
    for item in [s for key in ("automation", "aiops") for s in (lab.data.get(key) or {}).get("samples", [])]:
        out.setdefault(item["device"], {})[item["cmd"]] = item["sample"]
    return out


class SimLab:
    """Simulated devices and SFTP1 plus a working copy of ~/lab below `work`. Use as a context manager."""

    def __init__(self, lab, root, work, outputs, known=None, ticket=None, changed=None, down=()):
        self.lab, self.root, self.work = lab, Path(root), Path(work)
        self.outputs, self.known, self.ticket, self.down = outputs, known, ticket, set(down)
        self.changed = changed or {}        # {(device, command): SAMPLE text while the lab differs from golden}
        self.status = 0                     # exit status of the last command (echo $?)
        self.devices, self.listeners, self.names = {}, [], {}
        self.home = self.work / "home" / "labadmin"
        self.cwd = self.home / "lab"

    def __enter__(self):
        paramiko = _paramiko()
        key = paramiko.ECDSAKey.generate(bits=256)
        make = _server_class()
        creds = self.lab.data["credentials"]
        sftp = startstates.sftp_access(self.lab)
        states = {f"golden/{p.name}": p.read_text(encoding="utf-8") for p in (self.root / "labs" / "golden").glob("*.cfg")}
        self.sftp1 = SimFileServer(sftp["host"], (sftp["user"], sftp["password"]), self.work / "sftp1", states)
        logins = {self.sftp1.login[0]: self.sftp1.login[1]}
        lis = _Listener("127.0.0.1", 0, key, lambda: make(logins), self.sftp1.shell, self.sftp1.sftp_interface())
        self.listeners.append(lis)
        self.sftp_port = lis.port
        managed = startstates.managed(self.lab)
        admin = creds["local_admin"]
        self.port = 0
        for h in services.ansible_hosts(self.lab)[0]:
            name = h["name"]
            src = self.root / ("labs/golden" if name in managed else "configs/golden") / f"{name}.cfg"
            dev = SimDevice(name, src.read_text(encoding="utf-8"), {h["user"]: h["password"], admin["username"]: admin["password"]},
                            self.sftp1 if name in managed else None, "bootflash:" if h["kind"] == "wlc" else "unix:")
            dev.outputs = dict(self.outputs.get(name, {}))
            dev.known = (lambda cmd, n=name: self.known(n, cmd)) if self.known else None
            self.devices[name] = dev
            self.names[loopback(h["addr"])] = h["addr"]
            if name in self.down:
                continue
            lis = _Listener(loopback(h["addr"]), self.port, key, lambda d=dev: make(d.logins), lambda c, s, d=dev: _shell(d, c))
            self.port = lis.port        # one port for every device: it differs from 22 only in this simulation
            self.listeners.append(lis)
        for dev in self.devices.values():
            dev.lab_changed, dev.on_change = self.is_changed, self.mark
        for (name, cmd), text in self.changed.items():
            self.devices[name].fault_outputs[cmd] = text
        if self.ticket:
            self._load_ticket(self.ticket)
        self._write_workdir()
        return self

    def __exit__(self, *exc):
        for lis in self.listeners:
            lis.close()

    def is_changed(self):
        """True while one of the devices differs from golden: a fault shows on its neighbours too."""
        return any(not d.is_golden() for d in self.devices.values())

    def mark(self):
        """Keep the marker file of the simulated `ping` in step with the devices."""
        if self.is_changed():
            self.marker.touch()
        else:
            self.marker.unlink(missing_ok=True)

    def _load_ticket(self, tid):
        t = next(x for x in self.lab.data["tickets"] if x["id"] == tid)
        for dev, checks in t["checks"].items():
            for c in checks:
                d = self.devices[dev]
                d.outputs[c["cmd"]] = merge_lines(d.outputs.get(c["cmd"], ""), c["sample"])
                d.fault_outputs[c["cmd"]] = swap_lines(d.fault_outputs.get(c["cmd"], d.outputs[c["cmd"]]),
                                                       c["sample"], c["fault_sample"])

    def _write_workdir(self):
        import yaml
        shutil.copytree(self.root / "ansible", self.cwd, ignore=shutil.ignore_patterns("__pycache__", "state", "reports"))
        tool = (self.lab.data.get("aiops") or {}).get("tool")       # S4-5: ANSIBLE1 carries sanitize.py as ~/lab/ai-ops/
        if tool:
            (self.cwd / tool).parent.mkdir()
            shutil.copy(self.root / tool, self.cwd / tool)
        inv = self.cwd / "inventory" / "hosts.yml"
        data = yaml.safe_load(inv.read_text(encoding="utf-8"))
        for entry in data["all"]["children"]["cisco"]["hosts"].values():
            entry["ansible_host"] = loopback(entry["ansible_host"])
            entry["ansible_port"] = self.port
        inv.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        ssh_config = self.work / "ssh_config"
        ssh_config.write_text(f"Host {self.sftp1.address}\n  HostName 127.0.0.1\n  Port {self.sftp_port}\n"
                              f"  UserKnownHostsFile {self.work}/known_hosts\n  StrictHostKeyChecking accept-new\n"
                              "  LogLevel ERROR\n", encoding="utf-8")
        bindir = self.work / "bin"
        bindir.mkdir()
        for tool in ("ssh", "scp", "sftp"):
            path = bindir / tool
            # a tool the reader types asks for the password; here sshpass answers, as the playbooks do with SSHPASS
            real = f'{shutil.which(tool)} -F {ssh_config} "$@"'
            path.write_text(f'#!/bin/sh\n[ -n "$SSHPASS" ] && exec {real}\nexec sshpass -p {self.sftp1.login[1]} {real}\n',
                            encoding="utf-8")
            path.chmod(0o755)
        # `ping` from ANSIBLE1 (probes of the tickets): hosts answer while the lab is golden, a ticket cuts them off
        self.marker = self.work / "lab-changed"
        self.mark()
        ping = bindir / "ping"
        ping.write_text(f'#!/bin/sh\nif [ -e {self.marker} ]; then\n'
                        '  echo "3 packets transmitted, 0 received, 100% packet loss, time 2003ms"; exit 1\nfi\n'
                        'echo "3 packets transmitted, 3 received, 0% packet loss, time 2003ms"\n', encoding="utf-8")
        ping.chmod(0o755)
        venv = str(Path(sys.executable).parent)
        self.env = {"PATH": f"{bindir}:{venv}:/usr/bin:/bin:/usr/sbin", "HOME": str(self.home), "LC_ALL": "C.UTF-8",
                    "LANG": "C.UTF-8", "ANSIBLE_NOCOLOR": "1", "ANSIBLE_LOCALHOST_WARNING": "false",
                    "ANSIBLE_DEPRECATION_WARNINGS": "false", "COLUMNS": "80",
                    "ANSIBLE_COLLECTIONS_PATH": os.environ.get("ANSIBLE_COLLECTIONS_PATH", "")}
        # faster tasks on localhost, same results: no interpreter discovery and no temporary module files
        self.env.update(ANSIBLE_PIPELINING="true", ANSIBLE_PYTHON_INTERPRETER=sys.executable)
        if not self.env["ANSIBLE_COLLECTIONS_PATH"]:
            del self.env["ANSIBLE_COLLECTIONS_PATH"]

    # ---------------------------------------------------------------- documented commands
    def normal(self, text):
        """Output with the lab's own addresses and paths and one fixed run marker."""
        text = text.replace(str(self.home), "/home/labadmin")
        for sim, real in self.names.items():
            text = re.sub(rf"(?<![\d.]){re.escape(sim)}(?![\d.])", real, text)
        text = re.sub(rf"(?<=[ :]){self.port}\b", "22", text)
        return RUN_MARKER.sub("<run>", text)

    def run(self, cmd, timeout=240):
        """(exit status, normalised standard output, error output) of a shell command typed in ~/lab on ANSIBLE1."""
        cp = subprocess.run(["bash", "-c", f"(exit {self.status}); {cmd}"], cwd=self.cwd, env=self.env, capture_output=True,
                            text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        self.status = cp.returncode
        err = "\n".join(ln for ln in cp.stderr.splitlines() if not NOISE.search(ln))
        return cp.returncode, self.normal(cp.stdout), self.normal(err)

    def with_run(self, text):
        """The documented text with `<run>` replaced by the marker of the newest matching run."""
        def newest(m):
            base = self.sftp1.home if m["dir"] == "backups" else self.cwd
            hits = sorted(p.name for p in (base / m["dir"]).glob(f"{m['pre']}{MARKER_GLOB}{m['label']}*")
                          if m["label"] or not p.name[len(m["pre"]) + 16:].startswith("-"))
            if not hits:
                raise LookupError(f"no run matches {m[0]}")
            return f"{m['dir']}/{m['pre']}{hits[-1][len(m['pre']):len(m['pre']) + 16]}{m['label']}"
        return RUN_PATH.sub(newest, text)

    def type_line(self, line):
        """Run one documented console line, whatever node its prompt names: (exit status or None, output)."""
        m = re.match(r"^\w+@(?P<host>[A-Z0-9]+):(?P<cwd>~\S*)\$ (?P<cmd>.+)$", line)
        if m and m["host"] == "ANSIBLE1":
            rc, out, err = self.run(self.with_run(m["cmd"]))
            return rc, f"{err}\n{out}"
        if m and m["host"] == "SFTP1":
            cwd = self.sftp1.home / self.with_run(m["cwd"]).removeprefix("~").lstrip("/")
            cp = subprocess.run(["bash", "-c", self.with_run(m["cmd"])], cwd=cwd, capture_output=True, text=True, timeout=60)
            return cp.returncode, self.normal(cp.stdout + cp.stderr)
        m = re.match(r"^(?P<dev>[A-Z0-9-]+)# (?P<cmd>.+)$", line)
        if m and m["dev"] in self.devices:
            # the documents tell the reader to press Enter, except for the password question
            out = self.devices[m["dev"]].execute(self.with_run(m["cmd"]),
                                                 lambda prompt: self.sftp1.login[1] if "assword" in prompt else "")
            return None, self.normal(out)
        raise LookupError(f"no simulated node for the prompt of {line!r}")

    def play(self, blocks):
        """Type every console line of a document in order and compare the output with the SAMPLE block that follows.
        blocks: (language, lines, text before) of its code blocks. Returns (problems, commands, SAMPLE lines)."""
        probs, typed, n_cmd, n_lines = [], [], 0, 0
        for lang, lines, _ in blocks:
            if lang == "console":
                for line in (x for x in lines if x.strip()):
                    try:
                        rc, out = self.type_line(line)
                    except (LookupError, OSError, subprocess.TimeoutExpired) as exc:
                        return probs + [f"`{line[:110]}`: {exc}"], n_cmd, n_lines
                    n_cmd += 1
                    if typed and "echo $?" in line:
                        typed[-1] = (*typed[-1][:2], None)          # the document shows the exit status itself
                    typed.append((line, out, rc))
            elif lang == "text":
                n_lines += len(lines)
                output = "\n".join(out for _, out, _ in typed)
                prob = sample_problem(lines, output)
                if not typed:
                    probs.append(f"SAMPLE without a command before it: {lines[0][:80]}")
                elif prob:
                    probs.append(f"`{typed[-1][0][:110]}`: {prob}")
                shown = any(re.search(r"FAIL|^\s+msg: ", x) for x in lines)
                for line, out, rc in typed:
                    if rc and not shown and not re.search(r"\$ diff ", line):
                        probs.append(f"`{line[:110]}` ends with exit status {rc}: {last_message(out)}")
                typed = []
        for line, out, rc in typed:
            if rc:
                probs.append(f"`{line[:110]}` ends with exit status {rc}: {last_message(out)}")
        return probs, n_cmd, n_lines


def last_message(output):
    """The most useful line of a failed command."""
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    return next((ln for ln in lines if re.search(r"ERROR|msg:|FAIL", ln)), lines[-1] if lines else "no output")[:200]


def _squeeze(line):
    return " ".join(line.split())


def _chunks(lines):
    """Lines split before every result header of an ad-hoc command: hosts answer in any order."""
    out = [[]]
    for line in lines:
        if RESULT_HEAD.match(line):
            out.append([])
        out[-1].append(line)
    return [c for c in out if c]


def _missing(want, have):
    """First SAMPLE line that does not follow in the output (a SAMPLE may leave lines out, never add or change one)."""
    rest = iter(have)
    for line in want:
        rx = re.compile(re.escape(line).replace(re.escape("<n>"), r"\d+"))
        if not any(rx.fullmatch(x) for x in rest):
            return line
    return None


def sample_problem(sample, output):
    """None when every SAMPLE line appears in the output in the same order; `<n>` stands for a number."""
    have = _chunks([_squeeze(x) for x in output.splitlines() if x.strip()])
    for chunk in _chunks([_squeeze(x) for x in sample if x.strip()]):
        same = [c for c in have if c[0] == chunk[0]] if RESULT_HEAD.match(chunk[0]) else [[x for c in have for x in c]]
        misses = [_missing(chunk, c) for c in same] or [chunk[0]]
        if all(misses):
            return f"the SAMPLE line {misses[-1][:110]!r} is not in the output (or not in this order)"
    return None


def merge_lines(first, second):
    """Lines of both SAMPLE texts without repeats (two checks can read the same command)."""
    return "\n".join(dict.fromkeys(first.splitlines() + second.splitlines()))


def swap_lines(text, sample, fault):
    """The golden output with the lines of a check's SAMPLE replaced by the ones of its fault SAMPLE. A check shows only
    a part of the output; without the same number of lines the fault SAMPLE stands for the whole output."""
    old, new = sample.splitlines(), fault.splitlines()
    if len(old) != len(new):
        return fault
    swap = {a: b for a, b in zip(old, new) if a != b}
    return "\n".join(swap.get(ln, ln) for ln in text.splitlines())

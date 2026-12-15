#!/usr/bin/env python3
"""nagweb-api: the token API of Home Assistant's nagweb integration, on its own, for any Nagios Core server.

One file, Python 3.10 or later, standard library only. It reads Nagios's status the way Nagios's own CGIs do
(status.dat, objects.cache) and sends commands through Nagios's external command pipe (nagios.cmd).

It answers exactly as the Nagios Web UI's token API (1.3.0 and later), so the integration works with either:

  GET  /api/v1/status    every host and service, the counts, the engine        (viewer or operator token)
  POST /api/v1/command   re-check, acknowledge, downtime, notifications on/off  (operator token)
  GET  /healthz          {"ok": true, "version": ...}                           (no token)

Tokens are made on the server and kept as SHA-256 hashes only (tokens.json, same format as the Web UI's):

  python3 -I nagweb_api.py token add homeassistant --role operator
  python3 -I nagweb_api.py token list | token del NAME
  python3 -I nagweb_api.py serve

Settings are environment variables (see nagweb-api.env). The security checks of every request, in order:
  1. Host allowlist (421): loopback with the port, and NAGWEB_PUBLIC_HOST's names (anti DNS rebinding).
  2. Client address in NAGWEB_CLIENT_NETS (403): private networks by default.
  3. A write from a browser page of another site (Origin, Sec-Fetch-Site) is refused (403).
  4. A valid bearer token in the Authorization header (401); never a cookie, never in the URL.
  5. A write needs an operator token (403) and a JSON body (415) of at most 16 KiB (413).
Every refusal and every command goes to the audit log (NAGWEB_AUDIT_LOG), one JSON line each, without the token.

MIT License, Copyright (c) 2026 jcassar. See the LICENSE file of https://github.com/jcassar/ha-nagweb.
"""
from __future__ import annotations

import datetime
import errno
import hashlib
import hmac
import http.server
import ipaddress
import json
import os
import re
import secrets
import socketserver
import ssl
import stat
import sys
import tempfile
import threading
import time

VERSION = "1.0.0"


# ---------------------------------------------------------------- settings

def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


class Settings:
    """Every setting, read from the environment when the object is made."""

    def __init__(self, env: dict | None = None):
        e = os.environ if env is None else env
        g = e.get
        self.data_dir = g("NAGWEB_DATA", "/var/lib/nagweb-api")
        self.tokens_path = os.path.join(self.data_dir, "tokens.json")
        self.bind = g("NAGWEB_BIND", "127.0.0.1")
        try:
            self.port = int(g("NAGWEB_PORT", "8781"))
        except ValueError:
            self.port = 8781
        base = g("NAGWEB_BASE_PATH", "").strip().strip("/")
        self.base_path = "/" + base if base else ""
        self.public_hosts = [h.strip().lower() for h in g("NAGWEB_PUBLIC_HOST", "").split(",") if h.strip()]
        self.behind_proxy = g("NAGWEB_BEHIND_PROXY", "0") == "1"
        self.client_nets = _nets(g("NAGWEB_CLIENT_NETS",
                                   "192.168.0.0/16,10.0.0.0/8,172.16.0.0/12,127.0.0.0/8,::1/128,fc00::/7,fe80::/10"))
        self.audit_log = g("NAGWEB_AUDIT_LOG", "")
        self.tls_cert = g("NAGWEB_TLS_CERT", "")
        self.tls_key = g("NAGWEB_TLS_KEY", "")
        self.allow_http = g("NAGWEB_ALLOW_HTTP", "0") == "1"
        self.nagios_cfg = g("NAGWEB_NAGIOS_CFG", "")
        self.status_file = g("NAGWEB_STATUS_FILE", "")
        self.objects_file = g("NAGWEB_OBJECTS_FILE", "")
        self.command_file = g("NAGWEB_COMMAND_FILE", "")
        try:
            self.stale_seconds = int(g("NAGWEB_STALE_SECONDS", "300"))
        except ValueError:
            self.stale_seconds = 300
        # Tests and development only: the command file may be a plain file instead of Nagios's FIFO.
        self.dev_command_file = g("NAGWEB_DEV_COMMAND_FILE", "0") == "1"

    def allowed_hosts(self) -> set[str]:
        hosts = {f"{h}:{self.port}" for h in ("127.0.0.1", "localhost", "[::1]")}
        return hosts | set(self.public_hosts)


NAGIOS_CFG_CANDIDATES = ["/usr/local/nagios/etc/nagios.cfg", "/etc/nagios4/nagios.cfg", "/etc/nagios/nagios.cfg"]


# ---------------------------------------------------------------- network guard

def _nets(spec: str):
    """A comma-separated CIDR list as ip_network objects; a malformed entry stops the service (ValueError)."""
    return [ipaddress.ip_network(n.strip(), strict=False) for n in spec.split(",") if n.strip()]


def in_nets(ip: str, nets) -> bool:
    """Whether the address lies in one of nets; anything that does not parse is not allowed."""
    try:
        a = ipaddress.ip_address((ip or "").split("%")[0])
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return any(a.version == n.version and a in n for n in nets)


# ---------------------------------------------------------------- audit log

class AuditLog:
    """One JSON line per refusal and command; rolls over at 5 MB keeping 5 old files. path "": off."""

    MAX_BYTES, KEEP = 5 * 1024 * 1024, 5

    def __init__(self, path: str):
        self.path = path
        self.lock = threading.Lock()
        if path:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

    def _roll(self):
        try:
            if os.path.getsize(self.path) < self.MAX_BYTES:
                return
        except OSError:
            return
        for i in range(self.KEEP - 1, 0, -1):
            if os.path.exists(f"{self.path}.{i}"):
                os.replace(f"{self.path}.{i}", f"{self.path}.{i + 1}")
        os.replace(self.path, f"{self.path}.1")

    def write(self, event: str, user=None, role=None, ip=None, via="api", **fields) -> dict:
        rec = {"t": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")
               .replace("+00:00", "Z"), "user": user or "-", "role": role or "-", "ip": ip or "-",
               "via": via or "-", "event": event}
        rec.update(fields)
        if self.path:
            line = json.dumps(rec, separators=(",", ":"), default=str)
            with self.lock:
                self._roll()
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
        return rec


# ---------------------------------------------------------------- tokens

ROLES = ("viewer", "operator")
PREFIX = "nagweb_"
TOKEN_MAX_LEN = 128
NAME_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,31}$")


class TokenError(ValueError):
    """A refused token change, with a message for the person at the command line."""


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def write_private(path: str, text: str):
    """Writes a file readable by its owner only, atomically (a temporary file renamed over it)."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class TokenStore:
    """tokens.json: {"tokens": {name: {"hash": sha256 hex, "role": viewer|operator, "created": t}}}, the Nagios
    Web UI's format. Read again whenever the file changes, so the CLI's changes apply without a restart."""

    def __init__(self, path: str):
        self.path = path
        self.lock = threading.Lock()
        self._key = None
        self._data: dict = {}

    def _load(self) -> dict:
        try:
            st = os.stat(self.path)
        except FileNotFoundError:
            self._key, self._data = None, {}
            return {}
        key = (st.st_mtime_ns, st.st_size)
        if key != self._key:
            with open(self.path, encoding="utf-8") as f:
                self._data = json.load(f).get("tokens", {})
            self._key = key
        return self._data

    def _save(self, data: dict):
        write_private(self.path, json.dumps({"tokens": data}, indent=1, sort_keys=True))
        self._key = None

    def add(self, name: str, role: str) -> str:
        name = (name or "").strip().lower()
        if not NAME_RE.match(name):
            raise TokenError("a token name is 2 to 32 characters: a-z first, then a-z 0-9 _ . -")
        if role not in ROLES:
            raise TokenError(f"the role is one of {', '.join(ROLES)}")
        with self.lock:
            data = dict(self._load())
            if name in data:
                raise TokenError(f"{name} already exists (delete it first to replace it)")
            token = PREFIX + secrets.token_urlsafe(32)
            data[name] = {"hash": _digest(token), "role": role, "created": int(time.time())}
            self._save(data)
        return token

    def delete(self, name: str):
        name = (name or "").strip().lower()
        with self.lock:
            data = dict(self._load())
            if name not in data:
                raise TokenError(f"no token named {name}")
            del data[name]
            self._save(data)

    def names(self) -> dict:
        with self.lock:
            return {n: v.get("role", "") for n, v in sorted(self._load().items())}

    def check(self, token: str | None):
        """(name, role) for a valid token, else None. Every stored hash is compared in constant time."""
        if not token or len(token) > TOKEN_MAX_LEN or not token.startswith(PREFIX):
            return None
        d = _digest(token)
        with self.lock:
            try:
                data = self._load()
            except (OSError, ValueError):
                return None
        found = None
        for name, v in data.items():
            if hmac.compare_digest(d, str(v.get("hash", ""))) and v.get("role") in ROLES:
                found = (name, v["role"])
        return found


# ---------------------------------------------------------------- Nagios: where the files are

def cfg_values(path: str) -> dict:
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith(("#", ";")) and "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def nagios_paths(s: Settings) -> dict:
    cfg = s.nagios_cfg or next((p for p in NAGIOS_CFG_CANDIDATES if os.path.exists(p)), "")
    v = cfg_values(cfg) if cfg else {}
    return {"cfg": cfg,
            "status": s.status_file or v.get("status_file", ""),
            "objects": s.objects_file or v.get("object_cache_file", ""),
            "command": s.command_file or v.get("command_file", "")}


# ---------------------------------------------------------------- Nagios: status.dat and objects.cache

HOST_STATES = {0: "UP", 1: "DOWN", 2: "UNREACHABLE"}
SVC_STATES = {0: "OK", 1: "WARNING", 2: "CRITICAL", 3: "UNKNOWN"}
HOST_KEYS = ("UP", "DOWN", "UNREACHABLE", "PENDING")
SVC_KEYS = ("OK", "WARNING", "CRITICAL", "UNKNOWN", "PENDING")
_BLOCK = re.compile(r"^\s*(?:define\s+)?(\w+)\s*\{\s*$")


def parse_blocks(text: str, sep: str = "="):
    """status.dat's "kind {" key=value blocks, or objects.cache's "define kind {" key<TAB>value blocks."""
    blocks, cur, kind = [], None, None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if cur is None:
            m = _BLOCK.match(line)
            if m:
                kind, cur = m.group(1), {}
            continue
        if line == "}":
            blocks.append((kind, cur))
            cur = None
            continue
        if sep == "=":
            k, _, v = line.partition("=")
        else:
            parts = line.split(None, 1)
            k, v = parts[0], parts[1] if len(parts) > 1 else ""
        cur[k.strip()] = v.strip()
    return blocks


def _i(d: dict, k: str, default: int = 0) -> int:
    try:
        return int(float(d.get(k, default)))
    except (TypeError, ValueError):
        return default


def _row(d: dict, state: str, problem: bool) -> dict:
    return {"host": d.get("host_name", ""), "state": state, "problem": problem,
            "hard": _i(d, "state_type") == 1, "attempt": _i(d, "current_attempt"),
            "max_attempts": _i(d, "max_attempts"), "output": d.get("plugin_output", ""),
            "long_output": d.get("long_plugin_output", "").replace("\\n", "\n"),
            "last_check": _i(d, "last_check"), "next_check": _i(d, "next_check"),
            "last_change": _i(d, "last_state_change"),
            "acked": _i(d, "problem_has_been_acknowledged") == 1, "downtime": _i(d, "scheduled_downtime_depth") > 0,
            "notifications": _i(d, "notifications_enabled", 1) == 1,
            "active_checks": _i(d, "active_checks_enabled", 1) == 1, "flapping": _i(d, "is_flapping") == 1}


class Snapshot:
    """The hosts and services of one reading of status.dat and objects.cache."""

    def __init__(self, status_text: str = "", objects_text: str = "", mtime: float = 0.0, error: str = ""):
        self.error, self.mtime = error, mtime
        self.program: dict = {}
        self.hosts: dict = {}
        self.services: dict = {}
        for kind, d in parse_blocks(status_text, "="):
            if kind == "programstatus":
                self.program = d
            elif kind == "hoststatus":
                st = HOST_STATES.get(_i(d, "current_state"), "UNREACHABLE") if _i(d, "has_been_checked") else "PENDING"
                r = _row(d, st, st not in ("UP", "PENDING"))
                self.hosts[r["host"]] = r
            elif kind == "servicestatus":
                st = SVC_STATES.get(_i(d, "current_state"), "UNKNOWN") if _i(d, "has_been_checked") else "PENDING"
                r = _row(d, st, st not in ("OK", "PENDING"))
                r["service"] = d.get("service_description", "")
                self.services[(r["host"], r["service"])] = r
        groups: dict = {}
        for kind, d in parse_blocks(objects_text, "\t"):
            if kind == "host" and d.get("host_name") in self.hosts:
                h = self.hosts[d["host_name"]]
                h["alias"], h["address"] = d.get("alias", ""), d.get("address", "")
            elif kind == "hostgroup":
                for m in d.get("members", "").split(","):
                    groups.setdefault(m.strip(), []).append(d.get("hostgroup_name", ""))
        for h in self.hosts.values():
            h.setdefault("alias", "")
            h.setdefault("address", "")
            h["groups"] = sorted(groups.get(h["host"], []))
            h["handled"] = h["acked"] or h["downtime"]
        # A service problem is handled when acknowledged, in downtime, or explained by its host being down.
        for (hn, _), r in self.services.items():
            host = self.hosts.get(hn)
            r["host_problem"] = bool(host and host["problem"])
            r["handled"] = r["acked"] or r["downtime"] or r["host_problem"] or bool(host and host["downtime"])

    def counts(self) -> dict:
        hc = {k: 0 for k in HOST_KEYS}
        sc = {k: 0 for k in SVC_KEYS}
        for r in self.hosts.values():
            hc[r["state"]] = hc.get(r["state"], 0) + 1
        for r in self.services.values():
            sc[r["state"]] = sc.get(r["state"], 0) + 1
        return {"hosts": hc, "services": sc,
                "unhandled_hosts": sum(1 for r in self.hosts.values() if r["problem"] and not r["handled"]),
                "unhandled_services": sum(1 for r in self.services.values() if r["problem"] and not r["handled"])}


class StatusReader:
    """The current Snapshot, read again only when status.dat or objects.cache changed."""

    def __init__(self, settings: Settings):
        self.s = settings
        self.lock = threading.Lock()
        self._key, self._snap = None, None

    def snapshot(self) -> Snapshot:
        p = nagios_paths(self.s)
        if not p["status"]:
            return Snapshot(error="Nagios's status file was not found: set NAGWEB_NAGIOS_CFG or NAGWEB_STATUS_FILE.")
        try:
            st = os.stat(p["status"])
        except OSError as e:
            return Snapshot(error=f"Cannot read {p['status']}: {e.strerror}.")
        try:
            ot = os.stat(p["objects"]) if p["objects"] else None
        except OSError:
            ot = None
        key = (p["status"], st.st_mtime_ns, st.st_size, ot and ot.st_mtime_ns, ot and ot.st_size)
        with self.lock:
            if self._key == key:
                return self._snap
            try:
                with open(p["status"], encoding="utf-8", errors="replace") as f:
                    status_text = f.read()
            except OSError as e:
                return Snapshot(error=f"Cannot read {p['status']}: {e.strerror}.")
            objects_text = ""
            if ot:
                try:
                    with open(p["objects"], encoding="utf-8", errors="replace") as f:
                        objects_text = f.read()
                except OSError:
                    pass
            self._snap, self._key = Snapshot(status_text, objects_text, st.st_mtime), key
            return self._snap


# ---------------------------------------------------------------- Nagios: commands

class CommandError(ValueError):
    """A command refused before it reaches Nagios; its message is the API's answer."""


OPS = ("recheck", "recheck_services", "ack", "unack", "downtime", "notify_on", "notify_off")
TEXT_MAX = 255
PIPE_BUF = 4096
DOWNTIME_MAX_MIN = 366 * 24 * 60
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


def clean_text(s, maxlen: int = TEXT_MAX) -> str:
    """Free text safe on a command line: no control characters, ';' becomes ',', trimmed."""
    return _CTRL.sub(" ", str(s)).replace(";", ",").strip()[:maxlen]


def _name_ok(s: str) -> bool:
    return bool(s) and not _CTRL.search(s) and ";" not in s


def build(body: dict, snap: Snapshot, author: str, now: int | None = None) -> list[str]:
    """The command lines (without "[time] ") for one API command. Hosts and services must be ones status.dat lists
    now; no command name ever comes from the request. Raises CommandError."""
    now = int(now or time.time())
    op = str(body.get("op", ""))
    if op not in OPS:
        raise CommandError(f"unknown op (one of {', '.join(OPS)})")
    host, svc = str(body.get("host") or ""), str(body.get("service") or "")
    if host not in snap.hosts or not _name_ok(host):
        raise CommandError("unknown host")
    if svc and ((host, svc) not in snap.services or not _name_ok(svc)):
        raise CommandError("unknown service")
    tgt, kind = (f"{host};{svc}", "SVC") if svc else (host, "HOST")
    row = snap.services[(host, svc)] if svc else snap.hosts[host]
    author = clean_text(author, 64) or "nagweb"
    flag = lambda k: "1" if body.get(k) is True else "0"  # noqa: E731

    if op == "recheck":
        return [f"SCHEDULE_FORCED_{kind}_CHECK;{tgt};{now}"]
    if op == "recheck_services":
        if svc:
            raise CommandError("re-check all services applies to a host")
        return [f"SCHEDULE_FORCED_HOST_SVC_CHECKS;{host};{now}"]
    if op in ("notify_on", "notify_off"):
        return [f"{'ENABLE' if op == 'notify_on' else 'DISABLE'}_{kind}_NOTIFICATIONS;{tgt}"]
    if op == "unack":
        if not row["acked"]:
            raise CommandError("that problem is not acknowledged")
        return [f"REMOVE_{kind}_ACKNOWLEDGEMENT;{tgt}"]
    text = clean_text(body.get("comment") or "")
    if not text:
        raise CommandError("a comment is required")
    if op == "ack":
        if not row["problem"]:
            raise CommandError("there is no problem to acknowledge")
        sticky = "2" if flag("sticky") == "1" else "0"
        return [f"ACKNOWLEDGE_{kind}_PROBLEM;{tgt};{sticky};{flag('notify')};{flag('persistent')};{author};{text}"]
    # downtime: fixed, `duration` minutes from `start` (a Unix time; default now), rounded down to the minute
    try:
        minutes = int(body.get("duration"))
        start = int(body.get("start") or now)
    except (TypeError, ValueError):
        raise CommandError("duration (minutes) and start (Unix time) are whole numbers")
    if not 1 <= minutes <= DOWNTIME_MAX_MIN:
        raise CommandError("a downtime lasts between a minute and a year")
    start -= start % 60
    end = start + minutes * 60
    if end <= now:
        raise CommandError("the downtime ends in the past")
    tail = f"{start};{end};1;0;{minutes * 60};{author};{text}"
    lines = [f"SCHEDULE_{kind}_DOWNTIME;{tgt};{tail}"]
    if not svc and flag("services") == "1":
        lines.append(f"SCHEDULE_HOST_SVC_DOWNTIME;{host};{tail}")
    return lines


def send(settings: Settings, lines: list[str], now: int | None = None):
    """Writes the lines to Nagios's command pipe in one write (atomic under PIPE_BUF). Raises CommandError."""
    now = int(now or time.time())
    payload = "".join(f"[{now}] {line}\n" for line in lines).encode("utf-8")
    if len(payload) >= PIPE_BUF:
        raise CommandError("the command is too long")
    path = nagios_paths(settings)["command"]
    if not path:
        raise CommandError("Nagios's command file was not found (command_file in nagios.cfg)")
    try:
        st = os.stat(path)
    except OSError:
        raise CommandError("Nagios's command pipe does not exist: is Nagios running?")
    if settings.dev_command_file and stat.S_ISREG(st.st_mode):
        with open(path, "ab") as f:
            f.write(payload)
        return
    if not stat.S_ISFIFO(st.st_mode):
        raise CommandError("Nagios's command file is not a pipe")
    try:
        fd = os.open(path, os.O_WRONLY | getattr(os, "O_NONBLOCK", 0))
    except OSError as e:
        if e.errno == errno.ENXIO:
            raise CommandError("Nagios is not reading its command pipe: is it running?")
        if e.errno == errno.EACCES:
            raise CommandError("this service may not write Nagios's command pipe (add its user to Nagios's group)")
        raise CommandError(f"cannot open Nagios's command pipe: {e.strerror}")
    try:
        os.write(fd, payload)
    except OSError as e:
        raise CommandError(f"cannot write Nagios's command pipe: {e.strerror}")
    finally:
        os.close(fd)


DONE = {"recheck": "Re-check scheduled", "recheck_services": "Re-check of every service scheduled",
        "ack": "Problem acknowledged", "unack": "Acknowledgement removed", "downtime": "Downtime scheduled",
        "notify_on": "Notifications on", "notify_off": "Notifications off"}


# ---------------------------------------------------------------- the API, independent of the HTTP server

ROW_KEYS = ("host", "service", "alias", "address", "groups", "state", "problem", "handled", "hard", "attempt",
            "max_attempts", "output", "long_output", "last_check", "next_check", "last_change", "acked", "downtime",
            "notifications", "active_checks", "flapping", "host_problem")
BODY_MAX = 16 * 1024
HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
           "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'", "X-Frame-Options": "DENY",
           "Referrer-Policy": "no-referrer", "Cross-Origin-Resource-Policy": "same-origin"}


class Response:
    def __init__(self, status: int, body: dict, headers: dict | None = None):
        self.status, self.body = status, body
        self.headers = {**HEADERS, "Content-Type": "application/json", **(headers or {})}

    def bytes(self) -> bytes:
        return json.dumps(self.body, separators=(",", ":")).encode("utf-8")


class Api:
    """The checks and the three routes. handle() takes a request's parts and returns a Response."""

    def __init__(self, settings: Settings):
        self.s = settings
        self.tokens = TokenStore(settings.tokens_path)
        self.audit = AuditLog(settings.audit_log)
        self.status = StatusReader(settings)
        self.hosts = settings.allowed_hosts()

    def client_ip(self, peer: str, headers: dict) -> str:
        """The client's address; behind a proxy, X-Forwarded-For's last entry, trusted from loopback only."""
        xff = headers.get("x-forwarded-for", "")
        if self.s.behind_proxy and xff and in_nets(peer, _nets("127.0.0.0/8,::1/128")):
            return xff.split(",")[-1].strip()
        return peer

    def handle(self, method: str, target: str, headers: dict, body: bytes, peer: str) -> Response:
        headers = {k.lower(): v for k, v in headers.items()}
        path = target.split("?", 1)[0]
        ip = self.client_ip(peer, headers)
        host = headers.get("host", "").lower()
        if host not in self.hosts:
            return Response(421, {"error": "refused: unknown Host"})
        if not in_nets(ip, self.s.client_nets):
            self.audit.write("refused", ip=ip, path=path, why="not on the LAN")
            return Response(403, {"error": "this service is only available on the local network"})
        base = self.s.base_path
        if base:
            if path != base and not path.startswith(base + "/"):
                return Response(404, {"error": "not found"})
            path = path[len(base):] or "/"
        writes = method not in ("GET", "HEAD")
        origin, site = headers.get("origin"), headers.get("sec-fetch-site")
        if writes and ((origin and origin.split("://", 1)[-1].lower() != host) or site in ("cross-site", "same-site")):
            self.audit.write("refused", ip=ip, path=path, why="cross-origin")
            return Response(403, {"error": "cross-origin request refused"})
        if path == "/healthz" and method in ("GET", "HEAD"):
            return Response(200, {"ok": True, "version": VERSION})
        routes = {"/api/v1/status": "GET", "/api/v1/command": "POST"}
        if path not in routes:
            return Response(404, {"error": "not found"})
        scheme, _, token = headers.get("authorization", "").partition(" ")
        who = self.tokens.check(token.strip()) if scheme.lower() == "bearer" else None
        if who is None:
            self.audit.write("refused", ip=ip, path=path, why="bad token" if scheme else "no token")
            return Response(401, {"error": "a valid API token is required"},
                            {"WWW-Authenticate": 'Bearer realm="nagweb"'})
        if method != routes[path] and not (method == "HEAD" and routes[path] == "GET"):
            return Response(405, {"error": "method not allowed"}, {"Allow": routes[path]})
        if writes and who[1] != "operator":
            self.audit.write("refused", who[0], who[1], ip, path=path, why="viewer")
            return Response(403, {"error": f"token {who[0]} is a viewer: an operator token is needed"})
        if writes and headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return Response(415, {"error": "send JSON (Content-Type: application/json)"})
        if path == "/api/v1/status":
            return Response(200, self.status_body(who))
        return self.command(body, who, ip)

    def status_body(self, who) -> dict:
        snap = self.status.snapshot()
        row = lambda r: {k: r[k] for k in ROW_KEYS if k in r}  # noqa: E731
        return {"version": VERSION, "token": {"name": who[0], "role": who[1]},
                "error": snap.error or None,
                "stale": not snap.mtime or time.time() - snap.mtime > self.s.stale_seconds,
                "status_time": int(snap.mtime), "program_start": _i(snap.program, "program_start") or None,
                "counts": snap.counts(),
                "hosts": [row(r) for r in sorted(snap.hosts.values(), key=lambda r: r["host"].lower())],
                "services": [row(r) for r in sorted(snap.services.values(),
                                                    key=lambda r: (r["host"].lower(), r["service"].lower()))]}

    def command(self, raw: bytes, who, ip: str) -> Response:
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            body = None
        if not isinstance(body, dict):
            return Response(400, {"error": "the body is a JSON object"})
        op = str(body.get("op", ""))[:40]
        host, svc = str(body.get("host") or "")[:200], str(body.get("service") or "")[:200]
        try:
            lines = build(body, self.status.snapshot(), who[0])
            send(self.s, lines)
        except CommandError as e:
            self.audit.write("command", who[0], who[1], ip, op=op or None, host=host or None,
                             service=svc or None, ok=False, why=str(e))
            return Response(400, {"error": str(e)})
        self.audit.write("command", who[0], who[1], ip, op=op, host=host or None, service=svc or None, ok=True,
                         command=" | ".join(lines))
        return Response(200, {"ok": True, "message": DONE[op] + ": Nagios applies it within a few seconds."})


# ---------------------------------------------------------------- the HTTP server

class Handler(http.server.BaseHTTPRequestHandler):
    """Hands each request to Api.handle(); says nothing about itself (no Server version)."""

    api: Api = None  # set by make_server
    timeout = 15
    server_version = "nagweb-api"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def _go(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > BODY_MAX:
            resp = Response(413, {"error": "the body is too large"})
            self.close_connection = True
        else:
            body = self.rfile.read(length) if length else b""
            resp = self.api.handle(self.command, self.path, dict(self.headers.items()), body, self.client_address[0])
        data = b"" if self.command == "HEAD" else resp.bytes()
        self.send_response(resp.status)
        for k, v in resp.headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(resp.bytes())))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_PATCH = _go

    def log_message(self, fmt, *args):  # the audit log is the record; keep the service log short
        pass


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(settings: Settings) -> Server:
    """The HTTP(S) server, ready to serve_forever(). Refuses to send tokens in clear text off loopback."""
    loopback = in_nets(settings.bind, _nets("127.0.0.0/8,::1/128"))
    tls = bool(settings.tls_cert and settings.tls_key)
    if not tls and not loopback and not settings.allow_http:
        raise SystemExit("nagweb-api: listening off loopback needs TLS (NAGWEB_TLS_CERT and NAGWEB_TLS_KEY), "
                         "or a reverse proxy in front with NAGWEB_BIND=127.0.0.1")
    handler = type("BoundHandler", (Handler,), {"api": Api(settings)})
    if ":" in settings.bind:
        Server.address_family = __import__("socket").AF_INET6
    srv = Server((settings.bind, settings.port), handler)
    if tls:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(settings.tls_cert, settings.tls_key)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    return srv


# ---------------------------------------------------------------- command line

USAGE = """usage: nagweb_api.py serve
       nagweb_api.py check
       nagweb_api.py token add NAME [--role viewer|operator]   (default operator)
       nagweb_api.py token del NAME
       nagweb_api.py token list"""


def main(argv: list[str]) -> int:
    s = Settings()
    if argv[:1] == ["serve"]:
        srv = make_server(s)
        p = nagios_paths(s)
        scheme = "https" if s.tls_cert and s.tls_key else "http"
        print(f"[nagweb-api] {VERSION} on {scheme}://{s.bind}:{s.port}{s.base_path}/ ; nagios.cfg {p['cfg'] or '-'}"
              f"; status {p['status'] or '-'}; commands {p['command'] or '-'}", flush=True)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0
    if argv[:1] == ["check"]:
        p = nagios_paths(s)
        snap = StatusReader(s).snapshot()
        print(json.dumps({"paths": p, "error": snap.error or None, "hosts": len(snap.hosts),
                          "services": len(snap.services), "tokens": len(TokenStore(s.tokens_path).names())}, indent=1))
        return 1 if snap.error else 0
    if argv[:1] == ["token"] and len(argv) >= 2:
        store = TokenStore(s.tokens_path)
        try:
            if argv[1] == "add" and len(argv) >= 3:
                role = argv[argv.index("--role") + 1] if "--role" in argv[3:] else "operator"
                token = store.add(argv[2], role)
                print(f"Token for {argv[2].lower()} ({role}), shown once: copy it into Home Assistant now.\n{token}")
                return 0
            if argv[1] == "del" and len(argv) >= 3:
                store.delete(argv[2])
                print(f"Deleted {argv[2].lower()}.")
                return 0
            if argv[1] == "list":
                for name, role in store.names().items():
                    print(f"{name}\t{role}")
                return 0
        except (TokenError, IndexError) as e:
            print(f"nagweb-api: {e or 'missing value'}", file=sys.stderr)
            return 2
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

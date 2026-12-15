"""Tests of nagweb-api (server/nagweb_api.py): the checks, the two API routes, the commands, the tokens, the CLI."""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import nagweb_api as na  # noqa: E402

NOW = int(time.time())
STATUS = f"""
info {{
    created={NOW}
}}
programstatus {{
    program_start={NOW - 3600}
}}
hoststatus {{
    host_name=nas
    has_been_checked=1
    current_state=0
    state_type=1
    plugin_output=PING OK
    last_state_change={NOW - 7200}
}}
hoststatus {{
    host_name=garage-cam
    has_been_checked=1
    current_state=1
    state_type=1
    plugin_output=CRITICAL - Host Unreachable
}}
hoststatus {{
    host_name=new-box
    has_been_checked=0
}}
servicestatus {{
    host_name=nas
    service_description=Disk /srv
    has_been_checked=1
    current_state=1
    plugin_output=DISK WARNING - 91% used
    long_plugin_output=line 1\\nline 2
}}
servicestatus {{
    host_name=nas
    service_description=PING
    has_been_checked=1
    current_state=0
}}
servicestatus {{
    host_name=garage-cam
    service_description=RTSP
    has_been_checked=1
    current_state=2
    problem_has_been_acknowledged=1
}}
"""
OBJECTS = "define host {\n\thost_name\tnas\n\talias\tThe NAS\n\taddress\t192.168.103.20\n}\n" \
          "define hostgroup {\n\thostgroup_name\tstorage\n\tmembers\tnas\n}\n"


@pytest.fixture
def env(tmp_path):
    (tmp_path / "status.dat").write_text(STATUS)
    (tmp_path / "objects.cache").write_text(OBJECTS)
    (tmp_path / "nagios.cmd").write_text("")
    (tmp_path / "nagios.cfg").write_text(
        f"status_file={tmp_path / 'status.dat'}\nobject_cache_file={tmp_path / 'objects.cache'}\n"
        f"command_file={tmp_path / 'nagios.cmd'}\n")
    return {"NAGWEB_DATA": str(tmp_path / "data"), "NAGWEB_NAGIOS_CFG": str(tmp_path / "nagios.cfg"),
            "NAGWEB_AUDIT_LOG": str(tmp_path / "audit.log"), "NAGWEB_DEV_COMMAND_FILE": "1",
            "NAGWEB_PUBLIC_HOST": "nagios.test", "NAGWEB_PORT": "8781"}


@pytest.fixture
def api(env):
    a = na.Api(na.Settings(env))
    a.op_token = a.tokens.add("homeassistant", "operator")
    a.view_token = a.tokens.add("wallpanel", "viewer")
    return a


def call(api, method="GET", path="/api/v1/status", token=None, body=None, peer="192.168.1.20", **headers):
    h = {"Host": "nagios.test", **headers}
    if token:
        h["Authorization"] = f"Bearer {token}"
    raw = b""
    if body is not None:
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        h.setdefault("Content-Type", "application/json")
    return api.handle(method, path, h, raw, peer)


def commands(env):
    with open(os.path.join(os.path.dirname(env["NAGWEB_NAGIOS_CFG"]), "nagios.cmd")) as f:
        return f.read().splitlines()


def audit(env):
    with open(env["NAGWEB_AUDIT_LOG"]) as f:
        return [json.loads(x) for x in f]


# ---------------------------------------------------------------- reading

def test_status(api):
    r = call(api, token=api.view_token)
    assert r.status == 200 and r.headers["Cache-Control"] == "no-store"
    b = r.body
    assert b["version"] == na.VERSION and b["token"] == {"name": "wallpanel", "role": "viewer"}
    assert b["error"] is None and b["stale"] is False and b["program_start"] == NOW - 3600
    assert [h["host"] for h in b["hosts"]] == ["garage-cam", "nas", "new-box"]
    nas = b["hosts"][1]
    assert nas["state"] == "UP" and nas["alias"] == "The NAS" and nas["address"] == "192.168.103.20"
    assert nas["groups"] == ["storage"] and nas["problem"] is False
    assert b["hosts"][2]["state"] == "PENDING"
    svc = {(s["host"], s["service"]): s for s in b["services"]}
    assert svc[("nas", "Disk /srv")]["state"] == "WARNING" and svc[("nas", "Disk /srv")]["handled"] is False
    assert svc[("nas", "Disk /srv")]["long_output"] == "line 1\nline 2"
    assert svc[("garage-cam", "RTSP")]["handled"] is True and svc[("garage-cam", "RTSP")]["host_problem"] is True
    assert "perfdata" not in svc[("nas", "PING")]
    c = b["counts"]
    assert c["hosts"] == {"UP": 1, "DOWN": 1, "UNREACHABLE": 0, "PENDING": 1}
    assert c["services"]["WARNING"] == 1 and c["services"]["CRITICAL"] == 1
    assert c["unhandled_hosts"] == 1 and c["unhandled_services"] == 1


def test_status_file_missing(api, env):
    os.remove(os.path.join(os.path.dirname(env["NAGWEB_NAGIOS_CFG"]), "status.dat"))
    b = call(api, token=api.view_token).body
    assert b["error"].startswith("Cannot read") and b["stale"] is True and b["hosts"] == []


def test_no_nagios_found(env):
    env = {**env, "NAGWEB_NAGIOS_CFG": "/nonexistent/nagios.cfg"}
    a = na.Api(na.Settings(env))
    t = a.tokens.add("ha", "viewer")
    assert "not found" in call(a, token=t).body["error"]


def test_healthz_needs_no_token(api):
    r = call(api, path="/healthz")
    assert r.status == 200 and r.body == {"ok": True, "version": na.VERSION}


# ---------------------------------------------------------------- the checks

def test_unknown_host_header(api):
    assert call(api, Host="evil.example", token=api.op_token).status == 421


def test_loopback_host_allowed(api):
    assert call(api, Host="127.0.0.1:8781", token=api.view_token, peer="127.0.0.1").status == 200


def test_outside_address_refused(api, env):
    r = call(api, token=api.op_token, peer="8.8.8.8")
    assert r.status == 403 and audit(env)[-1]["why"] == "not on the LAN"


def test_tokens_required(api, env):
    r = call(api)
    assert r.status == 401 and r.headers["WWW-Authenticate"] == 'Bearer realm="nagweb"'
    assert audit(env)[-1]["why"] == "no token"
    assert call(api, token="nagweb_wrong").status == 401 and audit(env)[-1]["why"] == "bad token"
    assert call(api, token="x" * 500).status == 401
    assert call(api, Authorization="Basic abc").status == 401
    assert call(api, Cookie=f"nagweb={api.op_token}").status == 401


def test_viewer_cannot_command(api, env):
    r = call(api, "POST", "/api/v1/command", api.view_token, {"op": "recheck", "host": "nas"})
    assert r.status == 403 and audit(env)[-1]["why"] == "viewer" and commands(env) == []


def test_cross_origin_write_refused(api, env):
    body = {"op": "recheck", "host": "nas"}
    assert call(api, "POST", "/api/v1/command", api.op_token, body, Origin="https://evil.example").status == 403
    assert call(api, "POST", "/api/v1/command", api.op_token, body, **{"Sec-Fetch-Site": "cross-site"}).status == 403
    assert commands(env) == []


def test_json_required(api):
    r = call(api, "POST", "/api/v1/command", api.op_token, b"op=recheck", **{"Content-Type": "text/plain"})
    assert r.status == 415
    assert call(api, "POST", "/api/v1/command", api.op_token, b"not json").status == 400
    assert call(api, "POST", "/api/v1/command", api.op_token, [1, 2]).status == 400


def test_routes_and_methods(api):
    assert call(api, path="/", token=api.op_token).status == 404
    assert call(api, "POST", "/api/v1/status", api.op_token, {}).status == 405
    assert call(api, "GET", "/api/v1/command", api.op_token).status == 405
    assert call(api, "HEAD", "/api/v1/status", api.op_token).status == 200


def test_base_path(env):
    a = na.Api(na.Settings({**env, "NAGWEB_BASE_PATH": "/nagweb/"}))
    t = a.tokens.add("ha", "viewer")
    assert call(a, path="/nagweb/api/v1/status", token=t).status == 200
    assert call(a, path="/api/v1/status", token=t).status == 404


def test_behind_proxy(env):
    a = na.Api(na.Settings({**env, "NAGWEB_BEHIND_PROXY": "1"}))
    t = a.tokens.add("ha", "viewer")
    assert call(a, token=t, peer="127.0.0.1", **{"X-Forwarded-For": "8.8.8.8"}).status == 403
    assert call(a, token=t, peer="127.0.0.1", **{"X-Forwarded-For": "1.2.3.4, 192.168.1.9"}).status == 200
    # Only a proxy on loopback is believed.
    assert call(a, token=t, peer="8.8.4.4", **{"X-Forwarded-For": "192.168.1.9"}).status == 403


# ---------------------------------------------------------------- commands

def post(api, **body):
    return call(api, "POST", "/api/v1/command", api.op_token, body)


def test_recheck(api, env):
    r = post(api, op="recheck", host="nas", service="Disk /srv")
    assert r.status == 200 and r.body["ok"] is True
    assert commands(env)[-1].endswith("SCHEDULE_FORCED_SVC_CHECK;nas;Disk /srv;" + commands(env)[-1].split(";")[-1])
    rec = audit(env)[-1]
    assert rec["event"] == "command" and rec["user"] == "homeassistant" and rec["via"] == "api" and rec["ok"]
    assert post(api, op="recheck_services", host="nas").status == 200
    assert "SCHEDULE_FORCED_HOST_SVC_CHECKS;nas;" in commands(env)[-1]
    assert post(api, op="recheck_services", host="nas", service="PING").status == 400


def test_ack_and_unack(api, env):
    assert post(api, op="ack", host="nas", service="Disk /srv", comment="on it; really\nnow", sticky=True,
                notify=False, persistent=True).status == 200
    assert commands(env)[-1].split("] ")[1] == \
        "ACKNOWLEDGE_SVC_PROBLEM;nas;Disk /srv;2;0;1;homeassistant;on it, really now"
    assert post(api, op="ack", host="nas", service="PING", comment="x").body["error"] == \
        "there is no problem to acknowledge"
    assert post(api, op="ack", host="nas", service="Disk /srv").body["error"] == "a comment is required"
    assert post(api, op="unack", host="nas", service="Disk /srv").status == 400
    assert post(api, op="unack", host="garage-cam", service="RTSP").status == 200
    assert "REMOVE_SVC_ACKNOWLEDGEMENT;garage-cam;RTSP" in commands(env)[-1]
    assert audit(env)[-2]["ok"] is False


def test_downtime(api, env):
    start = NOW + 3600
    assert post(api, op="downtime", host="nas", comment="maint", duration=30, start=start, services=True).status == 200
    s0 = start - start % 60
    lines = [x.split("] ")[1] for x in commands(env)[-2:]]
    assert lines == [f"SCHEDULE_HOST_DOWNTIME;nas;{s0};{s0 + 1800};1;0;1800;homeassistant;maint",
                     f"SCHEDULE_HOST_SVC_DOWNTIME;nas;{s0};{s0 + 1800};1;0;1800;homeassistant;maint"]
    assert post(api, op="downtime", host="nas", comment="m", duration=0).status == 400
    assert post(api, op="downtime", host="nas", comment="m", duration="x").status == 400
    assert post(api, op="downtime", host="nas", comment="m", duration=5, start=1000).body["error"] == \
        "the downtime ends in the past"
    assert post(api, op="downtime", host="nas", service="PING", comment="m", duration=5).status == 200
    assert "SCHEDULE_SVC_DOWNTIME;nas;PING;" in commands(env)[-1]


def test_notifications(api, env):
    assert post(api, op="notify_off", host="nas").status == 200
    assert commands(env)[-1].endswith("DISABLE_HOST_NOTIFICATIONS;nas")
    assert post(api, op="notify_on", host="nas", service="PING").status == 200
    assert commands(env)[-1].endswith("ENABLE_SVC_NOTIFICATIONS;nas;PING")


def test_refused_targets_and_ops(api, env):
    assert post(api, op="recheck", host="nope").body["error"] == "unknown host"
    assert post(api, op="recheck", host="nas", service="nope").body["error"] == "unknown service"
    assert post(api, op="recheck", host="nas;evil").body["error"] == "unknown host"
    assert post(api, op="del_comment", host="nas").body["error"].startswith("unknown op")
    assert post(api, op="DISABLE_NOTIFICATIONS").status == 400
    assert commands(env) == []


def test_command_pipe_problems(api, env):
    cmd = os.path.join(os.path.dirname(env["NAGWEB_NAGIOS_CFG"]), "nagios.cmd")
    os.remove(cmd)
    assert "does not exist" in post(api, op="recheck", host="nas").body["error"]
    os.mkdir(cmd)
    assert "not a pipe" in post(api, op="recheck", host="nas").body["error"]
    api.s.command_file, api.s.nagios_cfg = "", "/nonexistent"
    api.s.status_file = os.path.join(os.path.dirname(env["NAGWEB_NAGIOS_CFG"]), "status.dat")
    assert "command file was not found" in post(api, op="recheck", host="nas").body["error"]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFOs are POSIX only")
def test_real_fifo(api, env, tmp_path):
    fifo = str(tmp_path / "fifo.cmd")
    os.mkfifo(fifo)
    api.s.command_file, api.s.dev_command_file = fifo, False
    assert "not reading" in post(api, op="recheck", host="nas").body["error"]   # nobody reads: ENXIO
    fd = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
    try:
        assert post(api, op="recheck", host="nas").status == 200
        assert b"SCHEDULE_FORCED_HOST_CHECK;nas;" in os.read(fd, 4096)
    finally:
        os.close(fd)


# ---------------------------------------------------------------- tokens and the CLI

def test_token_store(env):
    store = na.TokenStore(na.Settings(env).tokens_path)
    t = store.add("HomeAssistant", "operator")
    assert t.startswith("nagweb_") and store.check(t) == ("homeassistant", "operator")
    raw = json.load(open(store.path))
    assert t not in json.dumps(raw) and raw["tokens"]["homeassistant"]["role"] == "operator"
    if os.name == "posix":
        assert os.stat(store.path).st_mode & 0o777 == 0o600
    with pytest.raises(na.TokenError):
        store.add("homeassistant", "viewer")
    with pytest.raises(na.TokenError):
        store.add("x", "viewer")
    with pytest.raises(na.TokenError):
        store.add("admin", "admin")
    store.delete("homeassistant")
    assert store.check(t) is None
    with pytest.raises(na.TokenError):
        store.delete("homeassistant")


def test_web_ui_tokens_file_is_read(env):
    """A tokens.json written by the Nagios Web UI works as it is (same format, same hash)."""
    token = "nagweb_" + "a" * 43
    path = na.Settings(env).tokens_path
    na.write_private(path, json.dumps({"tokens": {"ha": {"hash": na._digest(token), "role": "operator",
                                                         "created": 1}}}))
    assert na.TokenStore(path).check(token) == ("ha", "operator")


def test_cli(env, monkeypatch, capsys):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert na.main(["token", "add", "ha", "--role", "viewer"]) == 0
    assert "nagweb_" in capsys.readouterr().out
    assert na.main(["token", "list"]) == 0 and capsys.readouterr().out == "ha\tviewer\n"
    assert na.main(["token", "add", "ha"]) == 2
    assert na.main(["token", "del", "ha"]) == 0
    assert na.main(["check"]) == 0 and json.loads(capsys.readouterr().out.split("\n", 1)[1])["hosts"] == 3
    assert na.main([]) == 2


def test_refuses_clear_text_off_loopback(env):
    with pytest.raises(SystemExit):
        na.make_server(na.Settings({**env, "NAGWEB_BIND": "0.0.0.0"}))


# ---------------------------------------------------------------- over a real socket

def test_http_server(env):
    env = {**env, "NAGWEB_PORT": "0"}
    s = na.Settings(env)
    token = na.TokenStore(s.tokens_path).add("ha", "operator")
    srv = na.make_server(s)
    port = srv.server_address[1]
    srv.RequestHandlerClass.api.hosts.add(f"127.0.0.1:{port}")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{port}"
        req = urllib.request.Request(url + "/api/v1/status", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 200 and json.load(r)["hosts"][1]["host"] == "nas"
            assert r.headers["Server"].startswith("nagweb-api") and "Python" not in r.headers["Server"]
        req = urllib.request.Request(url + "/api/v1/command", method="POST",
                                     data=json.dumps({"op": "recheck", "host": "nas"}).encode(),
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert json.load(r)["ok"] is True
        big = urllib.request.Request(url + "/api/v1/command", method="POST", data=b"x" * 20000,
                                     headers={"Authorization": f"Bearer {token}"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(big, timeout=5)
        assert e.value.code == 413
    finally:
        srv.shutdown()
        srv.server_close()

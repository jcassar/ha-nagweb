"""End-to-end: docs/server.md's install as written, on a real Nagios Core, then the integration's own client against it.

It runs the guide's bash blocks one after the other, with two substitutions only: the download URL becomes this
checkout (file://), and the example address 192.168.1.10 becomes this machine's. The guide's prose steps (the
address in nagweb-api.env, check_external_commands) are done the way a reader would. Then it uses
custom_components/nagweb/api.py, unchanged, as Home Assistant does: status, every command, and Nagios applying them.

It installs packages, adds a user and changes system files: run it on a throwaway machine only, as a user with
sudo (GitHub Actions: .github/workflows/server-e2e.yaml). Exit status 0 when everything passed.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import aiohttp

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "server.md"
RAW = "https://raw.githubusercontent.com/jcassar/ha-nagweb/main/"
NAGIOS_LOG = "/var/log/nagios4/nagios.log"
AUDIT_LOG = "/var/log/nagweb-api/audit.log"
CERT = "/etc/nagweb-api/tls/cert.pem"
CLI = ["sudo", "-u", "nagweb-api", "python3", "-I", "/opt/nagweb-api/nagweb_api.py"]

spec = importlib.util.spec_from_file_location("nagweb_api_client", ROOT / "custom_components/nagweb/api.py")
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

failures: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("  ok    " if ok else "  FAIL  ") + what, flush=True)
    if not ok:
        failures.append(what)


def sh(cmd: str, quiet: bool = False) -> subprocess.CompletedProcess:
    r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True)
    if not quiet:
        print(f"$ {cmd}\n{r.stdout}{r.stderr}".rstrip(), flush=True)
    return r


def sudo_read(path: str) -> str:
    return subprocess.run(["sudo", "cat", path], capture_output=True, text=True).stdout


def install_blocks() -> list[str]:
    text = DOC.read_text(encoding="utf-8")
    section = text[text.index("## Install"):text.index("## Tokens")]
    return re.findall(r"```bash\n(.*?)```", section, re.S)


async def wait_for(client, test, what: str, timeout: int = 180):
    """Polls the status until test(status) is true: Nagios has applied the command and written status.dat."""
    end = time.time() + timeout
    while time.time() < end:
        st = await client.async_get_status()
        if test(st):
            check(True, what)
            return st
        await asyncio.sleep(3)
    check(False, f"{what} (not within {timeout} s)")
    return None


def svc(st, host, name):
    return next((s for s in st["services"] if s["host"] == host and s["service"] == name), None)


def host_row(st, name):
    return next((h for h in st["hosts"] if h["host"] == name), None)


def in_log(text: str, timeout: int = 30) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if text in sudo_read(NAGIOS_LOG):
            return True
        time.sleep(1)
    return False


def http(url: str, token: str | None = None, method: str = "GET", body: dict | None = None,
         host: str | None = None, ctx=None) -> int:
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if host:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as err:
        return err.code


async def main() -> None:
    ip = sh("hostname -I | awk '{print $1}'", quiet=True).stdout.strip()
    print(f"This machine: {ip}\n")

    print("== docs/server.md, Install ==")
    blocks = install_blocks()
    check(len(blocks) == 4, f"the guide has 4 install blocks (found {len(blocks)})")
    outputs = []
    for n, code in enumerate(blocks, 1):
        code = code.replace(RAW, f"file://{ROOT}/").replace("192.168.1.10", ip)
        print(f"\n-- block {n} --")
        r = sh(code)
        outputs.append(r.stdout + r.stderr)
        if n == 1:
            # The prose after block 1: the server's own address in NAGWEB_PUBLIC_HOST.
            sh(f"sudo sed -i 's/^NAGWEB_PUBLIC_HOST=.*/NAGWEB_PUBLIC_HOST={ip}:8781/' /etc/nagweb-api/nagweb-api.env")
        if n == 2:
            # The prose of step 2: Nagios must accept external commands.
            val = sh("grep '^check_external_commands=' /etc/nagios4/nagios.cfg", quiet=True).stdout.strip()
            print(f"nagios.cfg as the package ships it: {val or '(not set)'}")
            if val != "check_external_commands=1":
                sh("sudo sed -i 's/^check_external_commands=.*/check_external_commands=1/' /etc/nagios4/nagios.cfg"
                   " && sudo systemctl restart nagios4")
            groups = re.findall(r"\d+\(([^)]+)\)", r.stdout.split("groups=")[-1]) if "groups=" in r.stdout else []
            check(len([g for g in groups if g != "nagweb-api"]) >= 1, f"step 2: nagweb-api joined Nagios's groups {groups}")
            check("Permission denied" not in r.stderr, "step 2 runs without Permission denied")

    print("\n== The service ==")
    check(sh("systemctl is-active nagweb-api", quiet=True).stdout.strip() == "active", "nagweb-api is active")
    m = re.search(r"^\{.*?^\}", outputs[3], re.S | re.M)
    report = json.loads(m.group(0)) if m else {}
    check(report.get("error") is None, f"step 4: check reports no error ({report.get('error')})")
    check(report.get("hosts", 0) >= 1 and report.get("services", 0) >= 1,
          f"step 4: check reads the hosts and services ({report.get('hosts')} / {report.get('services')})")
    tokens = re.findall(r"nagweb_[A-Za-z0-9_-]{20,}", outputs[3])
    check(len(tokens) == 1, "step 4: token add printed one token")
    if not tokens:
        return
    operator = tokens[0]
    r = sh(" ".join(CLI) + " token add dashboard --role viewer")
    viewer = re.findall(r"nagweb_[A-Za-z0-9_-]{20,}", r.stdout + r.stderr)[0]
    check("homeassistant" in sh(" ".join(CLI) + " token list").stdout, "token list shows homeassistant")
    sh("systemd-analyze security nagweb-api --no-pager | tail -1")

    url = f"https://{ip}:8781"
    ca = Path(CERT).read_text()
    print("\n== The integration's client, as Home Assistant uses it ==")
    async with aiohttp.ClientSession() as session:
        client = api.NagwebClient(session, url, operator, api.build_ssl(True, ca))
        st = await client.async_get_status()
        check(host_row(st, "localhost") is not None, "status lists the localhost host")
        check(len(st["services"]) >= 5, f"status lists the services ({len(st['services'])})")
        check(st["token"] == {"name": "homeassistant", "role": "operator"}, "status names the token and its role")

        msg = await client.async_command({"op": "recheck_services", "host": "localhost"})
        check(in_log("SCHEDULE_FORCED_HOST_SVC_CHECKS;localhost"), f"re-check all services reached Nagios ({msg})")

        # No web server on this machine: Nagios's default HTTP check on localhost fails, a real problem.
        st = await wait_for(client, lambda s: (x := svc(s, "localhost", "HTTP")) and x["problem"] and x["hard"],
                            "localhost HTTP becomes a hard problem", timeout=300)
        if st:
            msg = await client.async_command({"op": "ack", "host": "localhost", "service": "HTTP",
                                              "comment": "e2e: on it", "sticky": True})
            check(in_log("ACKNOWLEDGE_SVC_PROBLEM;localhost;HTTP;2;0;0;homeassistant;e2e: on it"),
                  f"acknowledge reached Nagios ({msg})")
            await wait_for(client, lambda s: svc(s, "localhost", "HTTP")["acked"], "Nagios shows it acknowledged")
            await client.async_command({"op": "unack", "host": "localhost", "service": "HTTP"})
            await wait_for(client, lambda s: not svc(s, "localhost", "HTTP")["acked"],
                           "remove acknowledgement: Nagios shows it not acknowledged")

        await client.async_command({"op": "notify_off", "host": "localhost", "service": "PING"})
        await wait_for(client, lambda s: not svc(s, "localhost", "PING")["notifications"], "notifications off applied")
        await client.async_command({"op": "notify_on", "host": "localhost", "service": "PING"})
        await wait_for(client, lambda s: svc(s, "localhost", "PING")["notifications"], "notifications on applied")

        await client.async_command({"op": "downtime", "host": "localhost", "duration": 5, "comment": "e2e: reboot",
                                    "services": True})
        await wait_for(client, lambda s: host_row(s, "localhost")["downtime"], "a host downtime is applied")

        try:
            await client.async_command({"op": "recheck", "host": "nosuchhost"})
            check(False, "an unknown host is refused")
        except api.NagwebCommandError as err:
            check("unknown host" in str(err), f"an unknown host is refused ({err})")

        viewer_client = api.NagwebClient(session, url, viewer, api.build_ssl(True, ca))
        check(len((await viewer_client.async_get_status())["hosts"]) >= 1, "a viewer token reads")
        try:
            await viewer_client.async_command({"op": "recheck", "host": "localhost"})
            check(False, "a viewer token cannot send commands")
        except api.NagwebCommandError as err:
            check(True, f"a viewer token cannot send commands ({err})")

        try:
            await api.NagwebClient(session, url, "nagweb_wrong", api.build_ssl(True, ca)).async_get_status()
            check(False, "a wrong token is refused")
        except api.NagwebAuthError:
            check(True, "a wrong token is refused (Home Assistant asks for a new one)")

        try:
            await api.NagwebClient(session, url, operator, api.build_ssl(True, None)).async_get_status()
            check(False, "without the pasted certificate, TLS fails")
        except api.NagwebSSLError:
            check(True, "without the pasted certificate, TLS fails (the integration's TLS error)")

    print("\n== The other checks ==")
    import ssl  # noqa: PLC0415

    ctx = ssl.create_default_context(cadata=ca)
    check(http(f"{url}/healthz", ctx=ctx) == 200, "healthz answers without a token")
    check(http(f"{url}/api/v1/status", ctx=ctx, host="evil.example:8781") == 421, "another Host name gets 421")
    check(http(f"https://127.0.0.1:8781/api/v1/status", operator, ctx=_no_verify()) == 200,
          "loopback is allowed")
    check(http(f"{url}/api/v1/command", operator, "POST", {"op": "recheck", "host": "localhost"}, ctx=ctx) == 200,
          "a command with a JSON body: 200")
    check(sh(f"curl -s -o /dev/null -w '%{{http_code}}' --cacert {CERT} -X POST -H 'Authorization: Bearer {operator}'"
             f" -H 'Content-Type: text/plain' --data x {url}/api/v1/command", quiet=True).stdout == "415",
          "a command without a JSON body: 415")
    check(sh(f"curl -s -o /dev/null -w '%{{http_code}}' --cacert {CERT} -X POST -H 'Authorization: Bearer {operator}'"
             f" -H 'Origin: https://evil.example' -H 'Content-Type: application/json' --data '{{}}'"
             f" {url}/api/v1/command", quiet=True).stdout == "403", "a write from another site's page: 403")
    check(sh("curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8781/healthz", quiet=True).stdout != "200",
          "no clear-text HTTP")

    audit = [json.loads(line) for line in sudo_read(AUDIT_LOG).splitlines() if line.strip()]
    check(any(e.get("event") == "command" and e.get("user") == "homeassistant" and e.get("op") == "ack"
              for e in audit), f"the audit log has the commands ({len(audit)} lines)")
    check(any(e.get("user") == "dashboard" and e.get("event") != "command" for e in audit)
          or any("dashboard" in json.dumps(e) for e in audit), "the audit log has the viewer's refused command")
    check(not any(operator in line or viewer in line for line in sudo_read(AUDIT_LOG).splitlines()),
          "the audit log never holds a token")
    perms = sh("sudo stat -c '%U %a' /var/lib/nagweb-api/tokens.json", quiet=True).stdout.strip()
    check(perms == "nagweb-api 600", f"tokens.json: owner and mode ({perms})")

    sh(" ".join(CLI) + " token del dashboard")
    async with aiohttp.ClientSession() as session:
        try:
            await api.NagwebClient(session, url, viewer, api.build_ssl(True, ca)).async_get_status()
            check(False, "a deleted token stops working at once")
        except api.NagwebAuthError:
            check(True, "a deleted token stops working at once, without a restart")


def _no_verify():
    import ssl  # noqa: PLC0415

    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as err:  # noqa: BLE001
        import traceback  # noqa: PLC0415

        traceback.print_exc()
        check(False, f"the test stopped: {type(err).__name__}: {err}")
    print("\nnagweb-api's journal:")
    sh("sudo journalctl -u nagweb-api --no-pager -n 30")
    if failures:
        print(f"\n{len(failures)} FAILED:\n- " + "\n- ".join(failures))
        sys.exit(1)
    print("\nEverything passed.")

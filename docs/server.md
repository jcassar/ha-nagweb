# nagweb-api: the server side

The integration does not read Nagios's files itself: it asks a small API on the Nagios server, with a token.
**nagweb-api** is that API. It is one Python file, [`server/nagweb_api.py`](../server/nagweb_api.py), with no
packages to install: Python 3.10 or newer and its standard library are enough.

It reads Nagios Core's status the way Nagios's own CGIs do (`status.dat`, `objects.cache`), and sends commands the
way they do too: one line in Nagios's external command pipe (`nagios.cmd`). It never edits Nagios's configuration.

| Request | Token | What it does |
|---|---|---|
| `GET /api/v1/status` | viewer or operator | Every host and service, the counts, and whether Nagios is still updating |
| `POST /api/v1/command` | operator | Re-check, acknowledge, remove acknowledgement, downtime, notifications on/off |
| `GET /healthz` | none | `{"ok": true, "version": "..."}`, to check that it runs |

The commands are the ones the integration's [actions](actions.md) send. Nothing else can be sent: each command
line is built by the server, for a host or service that Nagios lists at that moment. Comments lose their `;` and
control characters, so a command cannot carry a second one.

## Install (Debian, Ubuntu, Raspberry Pi OS)

These steps assume Nagios Core 4 from the distribution's `nagios4` package. With a source install, the paths are
under `/usr/local/nagios` instead: nagweb-api finds `nagios.cfg` in either place.

**1. The file, its user, its settings**

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin nagweb-api
sudo install -d /opt/nagweb-api /etc/nagweb-api /etc/nagweb-api/tls
sudo curl -fsSL -o /opt/nagweb-api/nagweb_api.py \
  https://raw.githubusercontent.com/jcassar/ha-nagweb/main/server/nagweb_api.py
sudo curl -fsSL -o /etc/systemd/system/nagweb-api.service \
  https://raw.githubusercontent.com/jcassar/ha-nagweb/main/server/nagweb-api.service
sudo curl -fsSL -o /etc/nagweb-api/nagweb-api.env \
  https://raw.githubusercontent.com/jcassar/ha-nagweb/main/server/nagweb-api.env
```

Edit `/etc/nagweb-api/nagweb-api.env`: put the Nagios server's own address in `NAGWEB_PUBLIC_HOST`, for example
`192.168.1.10:8781`. The comments in the file explain every other setting.

**2. Let it send commands to Nagios**

Nagios must accept external commands: `check_external_commands=1` in `nagios.cfg`. nagweb-api's user joins
the groups that own Nagios's status files, its command pipe and the pipe's folder (`www-data` or `nagios` with the
`nagios4` package, `nagcmd` with a source install), and no other. Those files are in a folder other users cannot
read, hence `sudo stat`:

```bash
cfg=/etc/nagios4/nagios.cfg     # or /usr/local/nagios/etc/nagios.cfg
val() { grep "^$1=" "$cfg" | cut -d= -f2; }
for f in "$(val status_file)" "$(val object_cache_file)" "$(val command_file)" "$(dirname "$(val command_file)")"; do
  g=$(sudo stat -c %G "$f") && [ "$g" != root ] && sudo usermod -aG "$g" nagweb-api
done
id nagweb-api
```

**3. A certificate for HTTPS**

The token travels with every request, so nagweb-api refuses to listen on the network without TLS. Make a
certificate for the address Home Assistant uses (change the IP address, and add a `DNS:` name if you use one):

```bash
cd /etc/nagweb-api/tls
sudo openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -sha256 -days 3650 -nodes \
  -keyout key.pem -out cert.pem -subj "/CN=nagweb-api" \
  -addext "subjectAltName=IP:192.168.1.10" \
  -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,digitalSignature,keyCertSign"
sudo chown root:nagweb-api key.pem cert.pem && sudo chmod 640 key.pem && sudo chmod 644 cert.pem
```

`cert.pem` is what you paste into Home Assistant: the integration then trusts this certificate and nothing else.
It is self-signed, so it is valid for ten years and is not trusted by anything you did not give it to.

Already have Apache, nginx or Caddy on that machine with a certificate? Keep `NAGWEB_BIND=127.0.0.1`, set
`NAGWEB_BEHIND_PROXY=1` (and `NAGWEB_BASE_PATH`, for example `/nagweb`), and forward that path to
`http://127.0.0.1:8781`. Home Assistant's URL is then `https://your-server/nagweb`.

**4. Start it, and make a token**

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now nagweb-api
sudo -u nagweb-api python3 -I /opt/nagweb-api/nagweb_api.py check
sudo -u nagweb-api python3 -I /opt/nagweb-api/nagweb_api.py token add homeassistant --role operator
```

`check` shows which Nagios files it found and how many hosts and services it reads. An `error` such as
*Permission denied* there means step 2 is missing a group: rerun it, then `sudo systemctl restart nagweb-api`. `token add` prints the token
once: copy it into Home Assistant now. Then continue with [the integration's setup](installation.md#3-set-it-up).

## Tokens

```bash
sudo -u nagweb-api python3 -I /opt/nagweb-api/nagweb_api.py token add NAME [--role viewer|operator]
sudo -u nagweb-api python3 -I /opt/nagweb-api/nagweb_api.py token list
sudo -u nagweb-api python3 -I /opt/nagweb-api/nagweb_api.py token del NAME
```

A **viewer** token reads; an **operator** token can also send commands. The token's name is the author of its
acknowledgements and downtimes in Nagios, and the user in the audit log. Changes apply at once, without a restart.
A deleted token stops working immediately, and Home Assistant asks for a new one.

## The audit log

`/var/log/nagweb-api/audit.log`, one JSON line per command and per refused request (a bad token, an outside
address, a viewer sending a command). The token itself is never written. It rolls over at 5 MB, keeping five old
files.

```json
{"t":"2026-12-15T09:10:46.701Z","user":"homeassistant","role":"operator","ip":"192.168.1.21","via":"api","event":"command","op":"ack","host":"nas","service":"Disk /srv","ok":true,"command":"ACKNOWLEDGE_SVC_PROBLEM;nas;Disk /srv;2;0;0;homeassistant;Replacing the disk"}
```

## Already running the Nagios Web UI?

The Nagios Web UI (1.3 or later) has the same API built in, at its own address (for example
`https://192.168.1.10/nagios4`), with its own tokens: you do not need nagweb-api as well. Both answer the same
way, so you can move from one to the other by changing the URL and the token in **Reconfigure**. Both use the
same `tokens.json` format.

## Security, in short

Every request goes through these checks, in this order; each refusal is in the audit log.

1. **The Host header** must be one of `NAGWEB_PUBLIC_HOST` (or loopback): 421 otherwise. This stops DNS
   rebinding, where a web page makes your browser talk to a LAN address under another name.
2. **The client's address** must be in `NAGWEB_CLIENT_NETS`, the private networks by default: 403 otherwise.
3. **A write from a web page of another site** (its `Origin` or `Sec-Fetch-Site`) is refused: 403.
4. **A valid token** in an `Authorization: Bearer` header: 401 otherwise. Never a cookie, never in the URL, so a
   browser cannot be tricked into using it.
5. **A command** needs an operator token (403) and a JSON body (415) of at most 16 KiB (413).

Tokens are 256-bit random secrets starting with `nagweb_`, so a leaked one is easy to spot. `tokens.json` keeps
only their SHA-256, readable by the service alone. The systemd unit runs it as its own user with no privileges,
a read-only view of the system and only its own two folders writable.

[← Back to the README](../README.md)

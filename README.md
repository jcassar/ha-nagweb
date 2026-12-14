# Nagios Web UI for Home Assistant

A Home Assistant integration that shows Nagios Core's hosts and services as entities and sends the basic Nagios
commands (re-check, acknowledge, downtime, notifications). It talks to the
[Nagios Web UI](https://github.com/jcassar/csi-nagios-web-ui) (version 1.3 or later) through that UI's token API:
it never touches Nagios's files or its command pipe directly, and the Web UI checks and audits every command.

## What you get

**One device for the Nagios server**, with:

| Entity | What |
|---|---|
| Host problems, Unhandled host problems | Hosts DOWN or UNREACHABLE; *unhandled*: not acknowledged and not in downtime |
| Service problems, Unhandled service problems | Services WARNING, CRITICAL or UNKNOWN; *unhandled*: not acknowledged, not in downtime, and their host is up |
| Services critical, warning, unknown | Counts per state |
| Hosts, Services (diagnostic) | How many Nagios monitors |
| Status not updating (diagnostic) | On when Nagios has stopped updating its status, or the Web UI cannot read it |

**One device per Nagios host** (under the server's device), with:

| Entity | What |
|---|---|
| `binary_sensor.<host>_problem` | On while the host is DOWN or UNREACHABLE |
| `sensor.<host>_state` | `up`, `down`, `unreachable`, `pending`; attributes: acknowledged, in downtime, handled, notifications, hard state, alias, address, last state change |
| `binary_sensor.<host>_<service>` | One per service: on while it is WARNING, CRITICAL or UNKNOWN |
| `sensor.<host>_<service>_state` | `ok`, `warning`, `critical`, `unknown`, `pending`, with the same attributes |
| `sensor.<host>_output`, `sensor.<host>_<service>_output` | The check's output. **Disabled by default** (it changes at every check); enable the ones you want |

Hosts and services added to Nagios appear at the next poll (every 30 seconds). The ones removed from Nagios lose
their entities, and a removed host's device is deleted.

## Actions

Each action takes one or more of this integration's host or service entities (any entity of a host or service
names it). They need an **operator** token (see below). Nagios applies a command within a few seconds, and the
entities update at the next poll.

| Action | What Nagios does |
|---|---|
| `nagweb.recheck` | Runs the check now. `all_services: true` on a host also re-checks every one of its services. |
| `nagweb.acknowledge` | Marks the problem as known, with a `comment`; notifications stop until it recovers. `sticky` (default on) keeps it through state changes until OK, `notify` tells the contacts, `persistent` keeps the comment through a Nagios restart. |
| `nagweb.remove_acknowledgement` | Notifications resume. |
| `nagweb.schedule_downtime` | A fixed downtime of `duration` minutes, from `start` (default: now), with a `comment`. `include_services: true` on a host gives its services the same downtime. |
| `nagweb.enable_notifications`, `nagweb.disable_notifications` | For those hosts or services only. |

Example: acknowledge a problem from an automation.

```yaml
action: nagweb.acknowledge
data:
  entity_id: binary_sensor.nas_disk_srv
  comment: "New disk ordered"
  sticky: true
```

A refused command (no problem to acknowledge, an unknown host) raises an error with the Web UI's reason.

## Installation

### 1. On the Nagios server: an API token

The Nagios Web UI must be version 1.3 or later. On the server, make a token for Home Assistant. It is printed only
once, so copy it:

```bash
sudo -u nagweb NAGWEB_DATA=/var/lib/nagweb /opt/nagweb/venv/bin/python -I -m app token add homeassistant --role operator
```

Use `--role viewer` to get the entities without the actions. `token list` shows the tokens and `token del
homeassistant` revokes this one (Home Assistant then asks for a new one).

### 2. In Home Assistant: the integration

With the Marketplace (HACS): open **Settings → Marketplace**, search for **Nagios Web UI**, and install it.
Until it is listed, add this repository as a custom repository first: **⋮ → Custom repositories**, URL
`https://github.com/jcassar/ha-nagweb`, type **Integration**. Then restart Home Assistant.

By hand: copy `custom_components/nagweb` into your Home Assistant's `config/custom_components/`, then restart.

### 3. Set it up

**Settings → Devices & services → Add integration → Nagios Web UI**:

| Field | What to enter |
|---|---|
| URL | The Web UI's address with its path, for example `https://192.168.103.52/nagios4` |
| API token | The token from step 1 (it starts with `nagweb_`) |
| Verify the certificate | Leave on |
| Certificate authority (PEM) | The Web UI's own CA certificate: the contents of `/etc/nagweb/tls/ca.pem` on the Nagios server, from `-----BEGIN CERTIFICATE-----` to `-----END CERTIFICATE-----`. Leave empty when the certificate comes from a public authority. |

The address must be one the Web UI answers to (its `NAGWEB_PUBLIC_HOST`) and one its certificate covers: the
address, `nagios` or `nagios.local`. The Home Assistant server must be on the LAN: the Web UI refuses other
networks.

Later changes: **⋮ → Reconfigure** on the integration changes the address or the certificate settings. A
refused token (deleted or replaced on the server) starts a **re-authentication** that asks for a new one.

## Security

- The token is sent only in an `Authorization: Bearer` header, over HTTPS, with the certificate verified against
  the CA you gave. Home Assistant keeps it in its configuration storage, and diagnostics leave it out.
- The Web UI keeps only a hash of the token. It refuses tokens from outside the LAN or by an unknown name, and
  writes every command and every refused token to its audit log, with the token's name as the user.
- A `viewer` token cannot send commands: the Web UI refuses them, and this integration refuses them before
  anything is sent.

## Troubleshooting

| Seen | Cause and fix |
|---|---|
| "The server's certificate was refused" | Paste the Web UI's `ca.pem` in *Certificate authority*, and use an address the certificate covers. |
| "does not answer to this name or address" | The URL's name is not in the Web UI's `NAGWEB_PUBLIC_HOST`: use the IP address or `nagios`. |
| "Cannot reach the Nagios Web UI's API" | Wrong address or path (it ends with `/nagios4`), the Web UI is older than 1.3, or Home Assistant is not on the LAN. |
| "The API token was refused" | The token was mistyped, deleted, or replaced: make a new one (step 1). |
| *Status not updating* is on | Nagios is stopped or stuck on the server: `systemctl status nagios4`. |
| "is a viewer token" | Make an `operator` token and enter it through **Reconfigure** or re-authentication. |

**Download diagnostics** on the integration gives the server version, the token's role and the counts, without
the token.

## Development

```bash
python -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest --cov
```

The tests use `pytest-homeassistant-custom-component` against a mocked Web UI. GitHub Actions runs them with
`hassfest` and the HACS validation on every push.

## License

MIT, see [LICENSE](LICENSE).

# Installation and setup

## 1. On the Nagios server: the API and a token

The integration talks to a small API on the Nagios server. Install **nagweb-api**, one Python file with nothing
else to install: [the server guide](server.md) takes about ten minutes and ends with a token. It is printed only
once, so copy it.

Already running the Nagios Web UI 1.3 or later? It has the same API built in: make the token with its own
`token add` command and skip nagweb-api.

Use `--role viewer` to get the entities without the actions. `token list` shows the tokens and `token del
homeassistant` revokes this one (Home Assistant then asks for a new one).

## 2. In Home Assistant: the integration

With the Marketplace (HACS): open **Settings → Marketplace**, search for **Nagios Web UI**, and install it.
Until it is listed, add this repository as a custom repository first: **⋮ → Custom repositories**, URL
`https://github.com/jcassar/ha-nagweb`, type **Integration**. Then restart Home Assistant.

By hand: copy `custom_components/nagweb` into your Home Assistant's `config/custom_components/`, then restart.

## 3. Set it up

**Settings → Devices & services → Add integration → Nagios Web UI**:

| Field | What to enter |
|---|---|
| URL | nagweb-api's address, for example `https://192.168.1.10:8781`. The Nagios Web UI's, with its path, for example `https://192.168.1.10/nagios4`. |
| API token | The token from step 1 (it starts with `nagweb_`) |
| Verify the certificate | Leave on |
| Certificate authority (PEM) | nagweb-api's `cert.pem` (or the Web UI's `ca.pem`), from `-----BEGIN CERTIFICATE-----` to `-----END CERTIFICATE-----`. Leave empty when the certificate comes from a public authority. |

The address must be one the server answers to (its `NAGWEB_PUBLIC_HOST`) and one its certificate covers. The Home
Assistant server must be on the LAN: the server refuses other networks.

Later changes, all in the UI, with no YAML: **⋮ → Reconfigure** on the integration changes the address, the
certificate settings or the API token (leave the token empty to keep it). A refused token (deleted or replaced on
the server) starts a **re-authentication** that asks for a new one. The integration reloads itself after either;
Home Assistant does not restart.

## 4. A dashboard (optional)

[A ready-made dashboard](dashboard.md): the counts, the problems that need attention, and every host with its
services.

[← Back to the README](../README.md)

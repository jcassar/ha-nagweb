# Installation and setup

## 1. On the Nagios server: an API token

The Nagios Web UI must be version 1.3 or later. On the server, make a token for Home Assistant. It is printed only
once, so copy it:

```bash
sudo -u nagweb NAGWEB_DATA=/var/lib/nagweb /opt/nagweb/venv/bin/python -I -m app token add homeassistant --role operator
```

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
| URL | The Web UI's address with its path, for example `https://192.168.103.52/nagios4` |
| API token | The token from step 1 (it starts with `nagweb_`) |
| Verify the certificate | Leave on |
| Certificate authority (PEM) | The Web UI's own CA certificate: the contents of `/etc/nagweb/tls/ca.pem` on the Nagios server, from `-----BEGIN CERTIFICATE-----` to `-----END CERTIFICATE-----`. Leave empty when the certificate comes from a public authority. |

The address must be one the Web UI answers to (its `NAGWEB_PUBLIC_HOST`) and one its certificate covers: the
address, `nagios` or `nagios.local`. The Home Assistant server must be on the LAN: the Web UI refuses other
networks.

Later changes: **⋮ → Reconfigure** on the integration changes the address or the certificate settings. A
refused token (deleted or replaced on the server) starts a **re-authentication** that asks for a new one.

[← Back to the README](../README.md)

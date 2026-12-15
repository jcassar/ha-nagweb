<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/jcassar/ha-nagweb/main/images/logo_wordmark_dark.png">
  <img alt="Nagios Web UI for Home Assistant" src="https://raw.githubusercontent.com/jcassar/ha-nagweb/main/images/logo_wordmark.png">
</picture>

# Your Nagios, right where you already look 🩺

Every host and service Nagios watches becomes a Home Assistant entity. Something goes down, and your dashboards,
automations and phone know about it. Acknowledge it, re-check it or plan its downtime from Home Assistant.

Set up in a few minutes. No YAML.

[![Latest release](https://img.shields.io/github/release/jcassar/ha-nagweb.svg)](https://github.com/jcassar/ha-nagweb/releases)
[![Validate](https://github.com/jcassar/ha-nagweb/actions/workflows/validate.yaml/badge.svg)](https://github.com/jcassar/ha-nagweb/actions/workflows/validate.yaml)
[![Tests](https://github.com/jcassar/ha-nagweb/actions/workflows/tests.yaml/badge.svg)](https://github.com/jcassar/ha-nagweb/actions/workflows/tests.yaml)
[![Home Assistant 2026.2 or newer](https://img.shields.io/badge/Home%20Assistant-2026.2%2B-41bdf5.svg)](https://github.com/jcassar/ha-nagweb/blob/main/docs/installation.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](https://github.com/jcassar/ha-nagweb/blob/main/LICENSE)

![A Nagios host in Home Assistant: its device, its problem and state sensors, one service critical.](https://raw.githubusercontent.com/jcassar/ha-nagweb/main/images/screenshot_device.png)

This is a Nagios host in Home Assistant: one device, with a problem sensor and a state for the host and for each
of its services. [Devices and entities](https://github.com/jcassar/ha-nagweb/blob/main/docs/entities.md)

## Sound familiar?

- The file server's disk filled up on Friday. You found out on Monday.
- Nagios sends its alerts by email, and nobody reads that mailbox.
- To see what is red, you open another web page, sign in again, and squint.

Nagios already knows. This brings what it knows into Home Assistant.

## What you get

**🖥️ Every host is a device.** Each host Nagios watches shows up as its own device, with its services in it: a
problem sensor that turns on when something fails, and its state (up, down, warning, critical...). New hosts and
services appear on their own, and the ones you remove from Nagios go away too.
[Devices and entities](https://github.com/jcassar/ha-nagweb/blob/main/docs/entities.md)

**🚨 The big picture in a few numbers.** How many hosts are down, how many services fail, and how many of those
nobody has acknowledged yet. Put them on a dashboard, or let an automation tell you when one goes above zero. And
if Nagios itself stops updating, a sensor says so.

**✅ Act on a problem without leaving Home Assistant.** Re-check a service now, acknowledge a problem with a
comment, plan an hour of downtime before you reboot the router, or turn the notifications off for a noisy host.
From a dashboard button, a script or an automation.
[Actions](https://github.com/jcassar/ha-nagweb/blob/main/docs/actions.md)

**🔒 It goes through the front door.** It talks to the
[Nagios Web UI](https://github.com/jcassar/csi-nagios-web-ui) with its own API token, over HTTPS, on your LAN. It
never touches Nagios's files. The Web UI checks every command and writes it to its audit log, under the token's name.
[Security](https://github.com/jcassar/ha-nagweb/blob/main/docs/security.md)

## Safe to try

- **Free and open source.** MIT licensed, no account, nothing leaves your network.
- **Look before you touch.** Give it a *viewer* token and it only reads; actions need an *operator* token.
- **Easy to remove.** Delete the integration and its devices and entities go with it. Revoke its token on the
  server, and it can no longer reach Nagios.

> **This is not part of the Home Assistant or Nagios projects.** It is a community project, not made, endorsed
> or supported by either, and it comes as-is, without warranty. Nagios is a trademark of Nagios Enterprises.

## Get it

You need Home Assistant 2026.2 or newer, and the
[Nagios Web UI](https://github.com/jcassar/csi-nagios-web-ui) 1.3 or newer in front of your Nagios Core.

[![Open this repository in the Marketplace of your Home Assistant.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=jcassar&repository=ha-nagweb&category=integration)

1. **Make a token** on the Nagios server (it is shown only once, copy it):
   ```bash
   sudo -u nagweb NAGWEB_DATA=/var/lib/nagweb /opt/nagweb/venv/bin/python -I -m app token add homeassistant --role operator
   ```
2. **Install** Nagios Web UI from the Marketplace of your Home Assistant, and restart Home Assistant.
3. **Add the integration**: Settings → Devices & services → Add integration → **Nagios Web UI**. Enter the Web
   UI's address (for example `https://192.168.103.52/nagios4`), the token, and its CA certificate
   (`/etc/nagweb/tls/ca.pem` on the server).

Done. Your hosts are in Settings → Devices & services → Nagios Web UI.
[Installation and setup, step by step](https://github.com/jcassar/ha-nagweb/blob/main/docs/installation.md)

## More

- **Something not working?** The [troubleshooting page](https://github.com/jcassar/ha-nagweb/blob/main/docs/troubleshooting.md)
  covers the usual suspects; for the rest, [open an issue](https://github.com/jcassar/ha-nagweb/issues).
- **Documentation:** [entities](https://github.com/jcassar/ha-nagweb/blob/main/docs/entities.md),
  [actions](https://github.com/jcassar/ha-nagweb/blob/main/docs/actions.md),
  [installation](https://github.com/jcassar/ha-nagweb/blob/main/docs/installation.md),
  [security](https://github.com/jcassar/ha-nagweb/blob/main/docs/security.md).
- **The server side:** the [Nagios Web UI](https://github.com/jcassar/csi-nagios-web-ui) and its token API.
- **Contributing:** start with the [development guide](https://github.com/jcassar/ha-nagweb/blob/main/docs/development.md).
- **License:** [MIT](https://github.com/jcassar/ha-nagweb/blob/main/LICENSE).

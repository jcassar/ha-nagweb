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

![The Nagios card in a Home Assistant dashboard, after a tap on Critical: the count tiles, the problems over 24 hours and 7 days, and the four critical services with their HOST DOWN, ACK and NOTIF OFF flags and their output.](https://raw.githubusercontent.com/jcassar/ha-nagweb/main/images/screenshot_dashboard.png)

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

**📋 The Nagios pages in a dashboard card.** The **Nagios** card comes with the integration: the overview, the
problems, the hosts and the services, as tables that look like the Nagios Web UI. You get state pills, ACK, HOST
DOWN and NOTIF OFF flags, the plugin's output, and filters. Tap a row for its page and its commands. Tap "Critical"
and you see *which* services are critical, not just how many. Add it and set it up from the dashboard's visual
editor; no YAML needed.
[Dashboard](https://github.com/jcassar/ha-nagweb/blob/main/docs/dashboard.md)

**🔒 It goes through the front door.** It talks to
[nagweb-api](https://github.com/jcassar/ha-nagweb/blob/main/docs/server.md), one small file on your Nagios server
with nothing else to install, with its own API token, over HTTPS, on your LAN. The server checks every command
and writes it to its audit log, under the token's name.
[Security](https://github.com/jcassar/ha-nagweb/blob/main/docs/security.md)

## Safe to try

- **Free and open source.** MIT licensed, no account, nothing leaves your network.
- **Look before you touch.** Give it a *viewer* token and it only reads; actions need an *operator* token.
- **Easy to remove.** Delete the integration and its devices and entities go with it. Revoke its token on the
  server, and it can no longer reach Nagios.

> **This is not part of the Home Assistant or Nagios projects.** It is a community project, not made, endorsed
> or supported by either, and it comes as-is, without warranty. Nagios is a trademark of Nagios Enterprises.

## Get it

You need Home Assistant 2026.2 or newer, Nagios Core 4, and Python 3.10 or newer on the Nagios server.

[![Open this repository in the Marketplace of your Home Assistant.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=jcassar&repository=ha-nagweb&category=integration)

1. **On the Nagios server**, install [nagweb-api](https://github.com/jcassar/ha-nagweb/blob/main/docs/server.md)
   and make a token (it is shown only once, copy it):
   ```bash
   sudo -u nagweb-api python3 -I /opt/nagweb-api/nagweb_api.py token add homeassistant --role operator
   ```
2. **Install** Nagios Web UI from the Marketplace of your Home Assistant, and restart Home Assistant.
3. **Add the integration**: Settings → Devices & services → Add integration → **Nagios Web UI**. Enter the
   server's address (for example `https://192.168.1.10:8781`), the token, and its certificate (`cert.pem`).

Done. Your hosts are in Settings → Devices & services → Nagios Web UI.
[Installation and setup, step by step](https://github.com/jcassar/ha-nagweb/blob/main/docs/installation.md)

## More

- **Something not working?** The [troubleshooting page](https://github.com/jcassar/ha-nagweb/blob/main/docs/troubleshooting.md)
  covers the usual suspects; for the rest, [open an issue](https://github.com/jcassar/ha-nagweb/issues).
- **Documentation:** [entities](https://github.com/jcassar/ha-nagweb/blob/main/docs/entities.md),
  [actions](https://github.com/jcassar/ha-nagweb/blob/main/docs/actions.md),
  [installation](https://github.com/jcassar/ha-nagweb/blob/main/docs/installation.md),
  [dashboard](https://github.com/jcassar/ha-nagweb/blob/main/docs/dashboard.md),
  [security](https://github.com/jcassar/ha-nagweb/blob/main/docs/security.md).
- **The server side:** [nagweb-api](https://github.com/jcassar/ha-nagweb/blob/main/docs/server.md), in
  [`server/`](https://github.com/jcassar/ha-nagweb/tree/main/server). Running the Nagios Web UI 1.3 or later? It
  has the same API built in.
- **Contributing:** start with the [development guide](https://github.com/jcassar/ha-nagweb/blob/main/docs/development.md).
- **Thanks** to the authors of the cards the example dashboard uses:
  [button-card](https://github.com/custom-cards/button-card) (the custom-cards team),
  [ApexCharts Card](https://github.com/RomRider/apexcharts-card) (RomRider) and
  [mini-graph-card](https://github.com/kalkih/mini-graph-card) (kalkih).
- **License:** [MIT](https://github.com/jcassar/ha-nagweb/blob/main/LICENSE).

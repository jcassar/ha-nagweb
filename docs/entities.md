# Devices and entities

![A Nagios host in Home Assistant: its device, its problem and state sensors, one service critical.](https://raw.githubusercontent.com/jcassar/ha-nagweb/main/images/screenshot_device.png)

**One device for the Nagios server**, with:

| Entity | What |
|---|---|
| Host problems, Unhandled host problems | Hosts DOWN or UNREACHABLE; *unhandled*: not acknowledged and not in downtime |
| Service problems, Unhandled service problems | Services WARNING, CRITICAL or UNKNOWN; *unhandled*: not acknowledged, not in downtime, and their host is up |
| Services critical, warning, unknown | Counts per state |
| Hosts, Services (diagnostic) | How many Nagios monitors |
| Status not updating (diagnostic) | On when Nagios has stopped updating its status, or the server cannot read it |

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

[← Back to the README](../README.md)

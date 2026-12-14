# Actions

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

[← Back to the README](../README.md)

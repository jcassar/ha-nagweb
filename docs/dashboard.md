# A dashboard

![The Overview view: the counts in tiles that turn red above zero, the unhandled problems, then the acknowledged ones.](https://raw.githubusercontent.com/jcassar/ha-nagweb/main/images/screenshot_dashboard.png)

Two views: an **Overview** with the counts and the problems that need someone, and a **Hosts** view with every
host and its services. Tap a problem for its details, **hold** it to re-check it now, **double-tap** an unhandled
one to acknowledge it (Home Assistant asks first).

## What it needs

Two cards from the Marketplace, both widely used: **Mushroom** (the count tiles) and **auto-entities** (the
problem lists, which follow Nagios on their own: a new problem appears without editing the dashboard).

## Add it

1. **Settings → Dashboards → Add dashboard → New dashboard from scratch**, named for example *Nagios Status*.
2. Open it, **✏️ → ⋮ → Raw configuration editor**, and paste the YAML below.
3. Replace `nagios_192_168_1_10` with your server's prefix: open **Settings → Devices & services → Nagios Web UI**,
   the Nagios server's device, and look at one of its sensors' entity IDs, for example
   `sensor.nagios_192_168_1_10_host_problems`. If you put that device in an area, the area's name comes first.
4. In the **Hosts** view, copy the `nas` section once per host and use its entity IDs (step 3 shows where).

```yaml
views:
  - title: Overview
    path: overview
    icon: mdi:monitor-dashboard
    type: sections
    max_columns: 3
    sections:
      - type: grid
        column_span: 3
        cards:
          - type: heading
            heading: Summary
            icon: mdi:counter
          - &count
            type: custom:mushroom-template-card
            entity: sensor.nagios_192_168_1_10_host_problems
            primary: Host problems
            secondary: "{{ states(entity) }}"
            icon: mdi:server-off
            color: "{{ 'red' if states(entity)|int(0) > 0 else 'green' }}"
            tap_action:
              action: more-info
            grid_options:
              columns: 9
          - <<: *count
            entity: sensor.nagios_192_168_1_10_unhandled_host_problems
            primary: Unhandled host problems
            icon: mdi:server-remove
          - <<: *count
            entity: sensor.nagios_192_168_1_10_service_problems
            primary: Service problems
            icon: mdi:alert
          - <<: *count
            entity: sensor.nagios_192_168_1_10_unhandled_service_problems
            primary: Unhandled service problems
            icon: mdi:alert-octagon
          - <<: *count
            entity: sensor.nagios_192_168_1_10_services_critical
            primary: Critical
            icon: mdi:close-circle
          - <<: *count
            entity: sensor.nagios_192_168_1_10_services_warning
            primary: Warning
            icon: mdi:alert-circle
          - <<: *count
            entity: sensor.nagios_192_168_1_10_services_unknown
            primary: Unknown
            icon: mdi:help-circle
          - <<: *count
            entity: sensor.nagios_192_168_1_10_hosts
            primary: Hosts
            icon: mdi:server-network
            color: blue
          - <<: *count
            entity: sensor.nagios_192_168_1_10_services
            primary: Services
            icon: mdi:format-list-checks
            color: blue
          - type: tile
            entity: binary_sensor.nagios_192_168_1_10_status_not_updating
            name: Status not updating
            icon: mdi:clock-alert-outline
            color: red
            grid_options:
              columns: 9
      - type: grid
        column_span: 3
        cards:
          - type: heading
            heading: Unhandled problems
            icon: mdi:alert-octagon
          - type: markdown
            text_only: true
            content: Tap a problem for its details. Hold it to re-check now. Double-tap it to acknowledge.
          - type: custom:auto-entities
            show_empty: true
            filter:
              include:
                - integration: nagweb
                  domain: binary_sensor
                  state: "on"
                  attributes:
                    handled: false
                  options:
                    type: tile
                    color: red
                    state_content: [state, last_changed]
                    hold_action: &recheck
                      action: perform-action
                      perform_action: nagweb.recheck
                      target:
                        entity_id: this.entity_id
                    double_tap_action:
                      action: perform-action
                      perform_action: nagweb.acknowledge
                      target:
                        entity_id: this.entity_id
                      data:
                        comment: Acknowledged from Home Assistant
                      confirmation:
                        text: Acknowledge this problem in Nagios?
              exclude:
                - entity_id: "*status_not_updating"
            sort:
              method: last_changed
              reverse: true
            card:
              type: grid
              columns: 3
              square: false
            card_param: cards
            else:
              type: markdown
              content: ✅ No unhandled problems.
            grid_options:
              columns: full
          - type: heading
            heading: Acknowledged or in downtime
            heading_style: subtitle
            icon: mdi:check-circle-outline
          - type: custom:auto-entities
            show_empty: true
            filter:
              include:
                - integration: nagweb
                  domain: binary_sensor
                  state: "on"
                  attributes:
                    handled: true
                  options:
                    type: tile
                    color: amber
                    state_content: [state, last_changed]
                    hold_action: *recheck
              exclude:
                - entity_id: "*status_not_updating"
            sort:
              method: last_changed
              reverse: true
            card:
              type: grid
              columns: 3
              square: false
            card_param: cards
            else:
              type: markdown
              content: None.
            grid_options:
              columns: full

  - title: Hosts
    path: hosts
    icon: mdi:server-network
    type: sections
    max_columns: 4
    sections:
      # One section per host: copy this one and change the entity IDs.
      - type: grid
        cards:
          - type: heading
            heading: nas
            icon: mdi:server
            badges:
              - type: entity
                entity: sensor.nas_state
                show_icon: false
          - type: tile
            entity: binary_sensor.nas_problem
            name: Host
            color: red
            grid_options:
              columns: 6
            hold_action:
              action: perform-action
              perform_action: nagweb.recheck
              target:
                entity_id: binary_sensor.nas_problem
          - type: tile
            entity: binary_sensor.nas_disk_srv
            name: Disk /srv
            color: red
            grid_options:
              columns: 6
            hold_action:
              action: perform-action
              perform_action: nagweb.recheck
              target:
                entity_id: binary_sensor.nas_disk_srv
```

## Good to know

- In the problem lists, `this.entity_id` is replaced by auto-entities with each problem's own entity. The
  built-in tiles of the Hosts view do not do that, so each one names its entity in its `hold_action`.
- A problem is **handled** when it is acknowledged, in downtime, or caused by its host being down: that is the
  `handled` attribute of every problem sensor, the same rule as Nagios's tactical overview.
- The actions need an **operator** token. With a viewer token, holding or double-tapping shows Home Assistant's
  error and changes nothing.
- No Mushroom? Use the built-in `tile` card for the counts instead: they only lose their red and green.

[← Back to the README](../README.md)

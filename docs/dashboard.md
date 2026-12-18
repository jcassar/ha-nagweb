# A dashboard

The integration brings its own card, **Nagios** (`custom:nagweb-card`): the Nagios Web UI's pages inside Home
Assistant, with the same look. Its tabs are **Overview**, **Problems**, **Hosts** and **Services**:

- **The lists:** each list has a state filter and a search box. The problem rows have the coloured edge, the state
  pills and the ACK, HOST DOWN, NOTIF OFF, DOWNTIME, SOFT and FLAPPING flags. Each row shows the plugin's output,
  how long it has been in that state, and the last check.
- **A host or service page:** tap a row to open it. It shows the status and the check details, plus the commands:
  re-check, acknowledge, remove the acknowledgement, schedule a downtime, and notifications on or off. **In Home
  Assistant** opens the entity's history.

Nothing to install for it: the integration loads the card in every dashboard. Its data comes straight from the
integration after every poll, so it shows every host and service with no YAML to keep up to date.

The commands go through the integration's [actions](actions.md), so they need an operator token, and each one is in
the server's audit log. With a viewer token the card only reads.

## The card alone

**Add card** → **Nagios** (or search for "Nagios"). The card picker shows it with a live preview, and its editor
sets every option with no YAML:

![The Nagios card's editor: the Nagios server, the page it opens on, a state filter and the title, next to the card's live preview.](https://raw.githubusercontent.com/jcassar/ha-nagweb/main/images/screenshot_card_editor.png)

| Option | What it does |
| --- | --- |
| Nagios server | Which server, when several are set up; the first one otherwise. |
| Opens on | The page shown when the dashboard opens: Overview, Problems, Hosts or Services. |
| Only this state | On Hosts or Services: show only one state (Critical, Down...). |
| Title | The heading, instead of the server's name. |

The same in YAML (**Show code editor**, or a dashboard in YAML mode):

```yaml
type: custom:nagweb-card
view: overview      # the tab it opens on: overview, problems, hosts or services
# state: CRITICAL                 # on hosts or services: only this state
# server: Nagios (192.168.1.10)   # with several Nagios servers: the entry's title (or ID); the first one otherwise
# title: Nagios                   # the card's title; the entry's title otherwise
```

In a **sections** view, give it the full width (`grid_options: {columns: full}`): it is a table.

### Opening it on a page from elsewhere

The card follows the page's address, so any card or link can open it on a list or a host:

| Address | Opens |
|---|---|
| `?nagweb_view=services&nagweb_state=CRITICAL` | the services, filtered to CRITICAL |
| `?nagweb_view=hosts&nagweb_state=DOWN` | the hosts that are down |
| `?nagweb_view=problems` | the unhandled problems (`&nagweb_all=1`: the handled ones too) |
| `?nagweb_view=services&nagweb_q=disk` | the services whose host, name or output contains *disk* |
| `?nagweb_host=nas` | the host *nas* (`&nagweb_service=PING`: one of its services) |

For example, a button whose `tap_action` is `{action: navigate, navigation_path: "?nagweb_view=problems"}` opens the
card's Problems tab. The dashboard below uses it for its count tiles.

## A full dashboard

![The Nagios dashboard after a tap on Critical: the count tiles, the problems over the last 24 hours and the unhandled ones over 7 days, then the Nagios card listing the four critical services with their flags and output.](https://raw.githubusercontent.com/jcassar/ha-nagweb/main/images/screenshot_dashboard.png)

Above the card, this dashboard has:

- **Count tiles:** host problems, critical, warning, unknown, unhandled, and the number of services. Each tile gets
  a coloured top edge when its count is above zero, as in the Web UI. **Tap** a tile and the card below opens on
  that list, for example the critical services. **Hold** it for the count's history.
- **A chart of the problems over the last 24 hours:** stacked by state, in the Nagios colours.
- **A small graph of the unhandled problems over 7 days.**

### What it needs

Three cards from the Marketplace (HACS), all widely used. Thanks to their authors:

- [**button-card**](https://github.com/custom-cards/button-card) by the custom-cards team, for the count tiles;
- [**ApexCharts Card**](https://github.com/RomRider/apexcharts-card) by RomRider, for the 24-hour chart;
- [**mini-graph-card**](https://github.com/kalkih/mini-graph-card) by kalkih, for the 7-day graph.

The Nagios card itself needs none of them.

### Add it

1. **Settings → Dashboards → Add dashboard → New dashboard from scratch**, named for example *Nagios Status*.
2. Open it, **✏️ → ⋮ → Raw configuration editor**, and paste the YAML below.
3. Replace `nagios_192_168_1_10` with your server's prefix: open **Settings → Devices & services → Nagios Web UI**,
   the Nagios server's device, and look at one of its sensors' entity IDs, for example
   `sensor.nagios_192_168_1_10_host_problems`. If you put that device in an area, the area's name comes first.

```yaml
# The count tiles' look (button-card): the number over a small label, a coloured top edge above zero.
button_card_templates:
  nagweb_tile:
    show_icon: false
    show_state: true
    show_name: true
    hold_action:
      action: more-info
    variables:
      color: "#c62828"
      count: "[[[ return Number(entity.state) || 0 ]]]"
    state_display: "[[[ return String(variables.count) ]]]"
    styles:
      card:
        - padding: 10px 14px
        - border-radius: 10px
        - border-top: "[[[ return `3px solid ${variables.count > 0 ? variables.color : 'var(--divider-color)'}` ]]]"
      grid:
        - grid-template-areas: '"s" "n"'
        - grid-template-columns: 1fr
        - grid-template-rows: min-content min-content
        - justify-items: start
      state:
        - font-size: 24px
        - font-weight: 700
        - font-variant-numeric: tabular-nums
        - color: var(--primary-text-color)
        - justify-self: start
      name:
        - font-size: 11px
        - text-transform: uppercase
        - letter-spacing: .05em
        - color: var(--secondary-text-color)
        - justify-self: start

views:
  - title: Nagios
    path: nagios
    icon: nagweb:logo
    type: sections
    max_columns: 3
    sections:
      - type: grid
        column_span: 3
        cards:
          # The counts. Tap: the card below opens on that list. Hold: the count's history.
          - type: grid
            columns: 6
            square: false
            grid_options:
              columns: full
            cards:
              - type: custom:button-card
                template: nagweb_tile
                entity: sensor.nagios_192_168_1_10_host_problems
                name: Host problems
                tap_action:
                  action: navigate
                  navigation_path: "?nagweb_view=problems&nagweb_all=1"
              - type: custom:button-card
                template: nagweb_tile
                entity: sensor.nagios_192_168_1_10_services_critical
                name: Critical
                tap_action:
                  action: navigate
                  navigation_path: "?nagweb_view=services&nagweb_state=CRITICAL"
              - type: custom:button-card
                template: nagweb_tile
                entity: sensor.nagios_192_168_1_10_services_warning
                name: Warning
                variables:
                  color: "#e0a100"
                tap_action:
                  action: navigate
                  navigation_path: "?nagweb_view=services&nagweb_state=WARNING"
              - type: custom:button-card
                template: nagweb_tile
                entity: sensor.nagios_192_168_1_10_services_unknown
                name: Unknown
                variables:
                  color: "#7a4fb0"
                tap_action:
                  action: navigate
                  navigation_path: "?nagweb_view=services&nagweb_state=UNKNOWN"
              - type: custom:button-card
                template: nagweb_tile
                entity: sensor.nagios_192_168_1_10_unhandled_service_problems
                name: Unhandled
                variables:
                  # the unhandled host problems and service problems together
                  count: >-
                    [[[ return (Number(states['sensor.nagios_192_168_1_10_unhandled_host_problems']?.state) || 0)
                    + (Number(entity.state) || 0) ]]]
                tap_action:
                  action: navigate
                  navigation_path: "?nagweb_view=problems"
              - type: custom:button-card
                template: nagweb_tile
                entity: sensor.nagios_192_168_1_10_services
                name: Services
                variables:
                  color: "#085DAD"
                tap_action:
                  action: navigate
                  navigation_path: "?nagweb_view=services"

          # The problems over the last 24 hours, by state (ApexCharts Card).
          - type: custom:apexcharts-card
            grid_options:
              columns: 24
              rows: 4
            header:
              show: true
              title: Problems, last 24 hours
              show_states: false
            graph_span: 24h
            stacked: true
            apex_config:
              chart:
                height: 180
              legend:
                show: true
                position: bottom
              yaxis:
                min: 0
                decimalsInFloat: 0
              plotOptions:
                bar:
                  columnWidth: 85%
            series:
              - entity: sensor.nagios_192_168_1_10_services_critical
                name: Critical
                color: "#c62828"
                type: column
                group_by: &every30min
                  func: max
                  duration: 30min
              - entity: sensor.nagios_192_168_1_10_services_warning
                name: Warning
                color: "#e0a100"
                type: column
                group_by: *every30min
              - entity: sensor.nagios_192_168_1_10_services_unknown
                name: Unknown
                color: "#7a4fb0"
                type: column
                group_by: *every30min
              - entity: sensor.nagios_192_168_1_10_host_problems
                name: Hosts down or unreachable
                color: "#7f1d1d"
                type: column
                group_by: *every30min

          # The unhandled problems over 7 days (mini-graph-card).
          - type: custom:mini-graph-card
            grid_options:
              columns: 12
              rows: 4
            name: Unhandled problems, 7 days
            icon: mdi:alert-octagon
            hours_to_show: 168
            points_per_hour: 1
            aggregate_func: max
            group_by: hour
            line_width: 2
            lower_bound: 0
            show:
              fill: fade
              legend: true
              labels: false
              points: false
              state: true
            entities:
              - entity: sensor.nagios_192_168_1_10_unhandled_service_problems
                name: Services
                color: "#e0a100"
              - entity: sensor.nagios_192_168_1_10_unhandled_host_problems
                name: Hosts
                color: "#c62828"

          # The Nagios Web UI's pages.
          - type: custom:nagweb-card
            view: overview
            grid_options:
              columns: full
```

## Notes

- **Several Nagios servers:** one card per server, each with its `server:`, or one dashboard per server.
- **The tiles' address** is relative (`?nagweb_view=...`): it stays on the same dashboard view, so the card on that
  view opens the list. To open a card on another view, give that view's path, for example
  `/nagios-status/nagios?nagweb_view=problems`.
- **The card's look** follows Home Assistant's light or dark theme.
- **The nagweb icon** is there for any icon field: `nagweb:logo`. For the dashboard in the sidebar: **Settings →
  Dashboards**, the dashboard, **Icon**: `nagweb:logo`.

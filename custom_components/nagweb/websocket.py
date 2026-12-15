"""The data of the Nagios card (frontend/nagweb-card.js), pushed over Home Assistant's websocket.

nagweb/subscribe sends every loaded Nagios server's hosts and services at once, then again after each poll. Each
row carries the entity IDs of its problem and state sensors, so the card can open them and call the actions.
Nothing of it goes into the recorder: the plugin output changes too often to be kept in entity attributes.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN, SIGNAL_UPDATE
from .entity import SEP

# The fields of a row the card shows; the rest of the API's row is left out.
ROW_KEYS = (
    "host", "service", "alias", "address", "groups", "state", "problem", "handled", "hard", "attempt",
    "max_attempts", "output", "long_output", "last_check", "next_check", "last_change", "acked", "downtime",
    "notifications", "active_checks", "flapping", "host_problem",
)  # fmt: skip


@callback
def async_setup_websocket(hass: HomeAssistant) -> None:
    """Registers nagweb/subscribe."""
    websocket_api.async_register_command(hass, ws_subscribe)


@callback
def snapshot(hass: HomeAssistant) -> dict[str, Any]:
    """Every loaded Nagios server, as the card reads it."""
    ent_reg = er.async_get(hass)
    servers = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is not ConfigEntryState.LOADED:
            continue
        coordinator = entry.runtime_data
        data = coordinator.data
        if data is None:
            continue

        def ids(host: str, service: str, eid: str = entry.entry_id) -> dict[str, str | None]:
            base = SEP.join((eid, host, service))
            return {
                "entity": ent_reg.async_get_entity_id("binary_sensor", DOMAIN, f"{base}{SEP}problem"),
                "state_entity": ent_reg.async_get_entity_id("sensor", DOMAIN, f"{base}{SEP}state"),
            }

        hosts = [
            {**{k: h[k] for k in ROW_KEYS if k in h}, **ids(name, "")}
            for name, h in sorted(data.hosts.items(), key=lambda x: x[0].lower())
        ]
        services = [
            {**{k: s[k] for k in ROW_KEYS if k in s}, **ids(host, svc)}
            for (host, svc), s in sorted(data.services.items(), key=lambda x: (x[0][0].lower(), x[0][1].lower()))
        ]
        servers.append(
            {
                "entry_id": entry.entry_id,
                "title": entry.title,
                "url": coordinator.client.url,
                "version": data.version,
                "role": data.role,
                "can_command": data.can_command,
                "stale": data.stale,
                "error": data.error,
                "available": coordinator.last_update_success,
                "counts": data.counts,
                "hosts": hosts,
                "services": services,
            }
        )
    return {"servers": servers}


@websocket_api.websocket_command({vol.Required("type"): "nagweb/subscribe"})
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Sends the snapshot now and after every poll, until the card unsubscribes."""
    msg_id = msg["id"]

    @callback
    def send() -> None:
        connection.send_message(websocket_api.event_message(msg_id, snapshot(hass)))

    connection.subscriptions[msg_id] = async_dispatcher_connect(hass, SIGNAL_UPDATE, send)
    connection.send_result(msg_id)
    send()

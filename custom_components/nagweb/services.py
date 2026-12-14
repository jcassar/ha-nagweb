"""The integration's actions: re-check, acknowledge, downtime, notifications on/off.

Each takes one or more of this integration's host or service entities (any of a host's or service's entities
names it). They need an operator token; the Nagios Web UI checks and audits every command again.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.util import dt as dt_util

from .api import NagwebCommandError, NagwebError
from .const import DOMAIN, DOWNTIME_MAX_MINUTES
from .coordinator import NagwebConfigEntry, NagwebCoordinator

SERVICE_RECHECK = "recheck"
SERVICE_ACKNOWLEDGE = "acknowledge"
SERVICE_REMOVE_ACKNOWLEDGEMENT = "remove_acknowledgement"
SERVICE_SCHEDULE_DOWNTIME = "schedule_downtime"
SERVICE_ENABLE_NOTIFICATIONS = "enable_notifications"
SERVICE_DISABLE_NOTIFICATIONS = "disable_notifications"

ATTR_ALL_SERVICES = "all_services"
ATTR_COMMENT = "comment"
ATTR_STICKY = "sticky"
ATTR_NOTIFY = "notify"
ATTR_PERSISTENT = "persistent"
ATTR_DURATION = "duration"
ATTR_START = "start"
ATTR_INCLUDE_SERVICES = "include_services"

BASE = {vol.Required(ATTR_ENTITY_ID): cv.entity_ids}
COMMENT = vol.All(cv.string, vol.Length(min=1, max=255))

SCHEMAS: dict[str, vol.Schema] = {
    SERVICE_RECHECK: vol.Schema({**BASE, vol.Optional(ATTR_ALL_SERVICES, default=False): cv.boolean}),
    SERVICE_ACKNOWLEDGE: vol.Schema(
        {
            **BASE,
            vol.Required(ATTR_COMMENT): COMMENT,
            vol.Optional(ATTR_STICKY, default=True): cv.boolean,
            vol.Optional(ATTR_NOTIFY, default=False): cv.boolean,
            vol.Optional(ATTR_PERSISTENT, default=False): cv.boolean,
        }
    ),
    SERVICE_REMOVE_ACKNOWLEDGEMENT: vol.Schema(BASE),
    SERVICE_SCHEDULE_DOWNTIME: vol.Schema(
        {
            **BASE,
            vol.Required(ATTR_COMMENT): COMMENT,
            vol.Required(ATTR_DURATION): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=DOWNTIME_MAX_MINUTES)
            ),
            vol.Optional(ATTR_START): cv.datetime,
            vol.Optional(ATTR_INCLUDE_SERVICES, default=False): cv.boolean,
        }
    ),
    SERVICE_ENABLE_NOTIFICATIONS: vol.Schema(BASE),
    SERVICE_DISABLE_NOTIFICATIONS: vol.Schema(BASE),
}


def _targets(hass: HomeAssistant, call: ServiceCall) -> list[tuple[NagwebCoordinator, str, str]]:
    """(coordinator, host, service) for each distinct host or service the call's entities name."""
    registry = er.async_get(hass)
    out: list[tuple[NagwebCoordinator, str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for entity_id in call.data[ATTR_ENTITY_ID]:
        reg = registry.async_get(entity_id)
        if reg is None or reg.platform != DOMAIN or reg.config_entry_id is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="not_a_nagweb_entity",
                translation_placeholders={"entity_id": entity_id},
            )
        entry: NagwebConfigEntry | None = hass.config_entries.async_get_entry(reg.config_entry_id)
        if entry is None or entry.state is not ConfigEntryState.LOADED:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="not_loaded",
                translation_placeholders={"entity_id": entity_id},
            )
        coordinator = entry.runtime_data
        target = coordinator.targets.get(reg.unique_id)
        if target is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="not_a_host_or_service",
                translation_placeholders={"entity_id": entity_id},
            )
        if not coordinator.data.can_command:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="read_only_token",
                translation_placeholders={"name": coordinator.data.token_name},
            )
        key = (entry.entry_id, *target)
        if key not in seen:
            seen.add(key)
            out.append((coordinator, *target))
    return out


def _bodies(op_name: str, data: dict[str, Any], host: str, service: str) -> list[dict[str, Any]]:
    """The Nagios Web UI commands for one target."""
    target = {"host": host, "service": service}
    if op_name == SERVICE_RECHECK:
        bodies = [{"op": "recheck", **target}]
        if not service and data[ATTR_ALL_SERVICES]:
            bodies.append({"op": "recheck_services", **target})
        return bodies
    if op_name == SERVICE_ACKNOWLEDGE:
        return [
            {
                "op": "ack",
                **target,
                "comment": data[ATTR_COMMENT],
                "sticky": data[ATTR_STICKY],
                "notify": data[ATTR_NOTIFY],
                "persistent": data[ATTR_PERSISTENT],
            }
        ]
    if op_name == SERVICE_REMOVE_ACKNOWLEDGEMENT:
        return [{"op": "unack", **target}]
    if op_name == SERVICE_SCHEDULE_DOWNTIME:
        start: datetime | None = data.get(ATTR_START)
        body: dict[str, Any] = {
            "op": "downtime",
            **target,
            "comment": data[ATTR_COMMENT],
            "duration": data[ATTR_DURATION],
            "services": bool(data[ATTR_INCLUDE_SERVICES]) and not service,
        }
        if start is not None:
            body["start"] = int(dt_util.as_utc(start).timestamp())
        return [body]
    op = "notify_on" if op_name == SERVICE_ENABLE_NOTIFICATIONS else "notify_off"
    return [{"op": op, **target}]


async def _handle(call: ServiceCall) -> None:
    targets = _targets(call.hass, call)
    coordinators: dict[str, NagwebCoordinator] = {}
    for coordinator, host, service in targets:
        name = f"{host}/{service}" if service else host
        for body in _bodies(call.service, dict(call.data), host, service):
            try:
                await coordinator.client.async_command(body)
            except NagwebCommandError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="command_refused",
                    translation_placeholders={"target": name, "error": str(err)},
                ) from err
            except NagwebError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="command_failed",
                    translation_placeholders={"target": name, "error": str(err)},
                ) from err
        coordinators[coordinator.config_entry.entry_id] = coordinator
    for coordinator in coordinators.values():
        await coordinator.async_request_refresh()


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Registers the actions (once, for every config entry)."""
    for name, schema in SCHEMAS.items():
        hass.services.async_register(DOMAIN, name, _handle, schema=schema)

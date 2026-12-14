"""Sensors: each host's and service's state and output, and the server's problem counts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import HOST_STATES, SERVICE_STATES
from .coordinator import NagwebConfigEntry, NagwebCoordinator
from .entity import NagwebObjectEntity, NagwebServerEntity

PARALLEL_UPDATES = 0
STATE_MAX = 255  # Home Assistant's longest state


@dataclass(frozen=True, kw_only=True)
class NagwebCountDescription(SensorEntityDescription):
    """A summary count, from /api/v1/status's counts."""

    value_fn: Callable[[dict[str, Any]], int]


def _sum(group: str, *states: str) -> Callable[[dict[str, Any]], int]:
    return lambda c: sum(int(c.get(group, {}).get(s, 0)) for s in states)


COUNTS: tuple[NagwebCountDescription, ...] = (
    NagwebCountDescription(key="host_problems", value_fn=_sum("hosts", "DOWN", "UNREACHABLE")),
    NagwebCountDescription(
        key="unhandled_host_problems", value_fn=lambda c: int(c.get("unhandled_hosts", 0))
    ),
    NagwebCountDescription(
        key="service_problems", value_fn=_sum("services", "WARNING", "CRITICAL", "UNKNOWN")
    ),
    NagwebCountDescription(
        key="unhandled_service_problems",
        value_fn=lambda c: int(c.get("unhandled_services", 0)),
    ),
    NagwebCountDescription(key="services_critical", value_fn=_sum("services", "CRITICAL")),
    NagwebCountDescription(key="services_warning", value_fn=_sum("services", "WARNING")),
    NagwebCountDescription(key="services_unknown", value_fn=_sum("services", "UNKNOWN")),
    NagwebCountDescription(
        key="hosts_total",
        value_fn=lambda c: sum(int(v) for v in c.get("hosts", {}).values()),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    NagwebCountDescription(
        key="services_total",
        value_fn=lambda c: sum(int(v) for v in c.get("services", {}).values()),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NagwebConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Adds the server's counts, then every host's and service's sensors, and new ones as Nagios lists them."""
    coordinator = entry.runtime_data
    async_add_entities(NagwebCountSensor(coordinator, d) for d in COUNTS)
    known: set[tuple[str, str]] = set()

    @callback
    def _add_new() -> None:
        data = coordinator.data
        current = {(h, "") for h in data.hosts} | set(data.services)
        if data.complete:
            known.intersection_update(current)
        new = current - known
        if new:
            known.update(new)
            entities: list[SensorEntity] = []
            for host, service in sorted(new):
                entities.append(NagwebStateSensor(coordinator, host, service))
                entities.append(NagwebOutputSensor(coordinator, host, service))
            async_add_entities(entities)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class NagwebCountSensor(NagwebServerEntity, SensorEntity):
    """How many hosts or services are in some state."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    entity_description: NagwebCountDescription

    def __init__(
        self, coordinator: NagwebCoordinator, description: NagwebCountDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> int:
        return self.entity_description.value_fn(self.coordinator.data.counts)


class NagwebStateSensor(NagwebObjectEntity, SensorEntity):
    """The host's state (up, down, unreachable, pending) or the service's (ok, warning, critical, unknown, pending)."""

    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, coordinator: NagwebCoordinator, host: str, service: str) -> None:
        super().__init__(coordinator, host, service, "state")
        self._attr_options = list(SERVICE_STATES if service else HOST_STATES)

    @property
    def native_value(self) -> str | None:
        row = self.row
        if not row:
            return None
        state = str(row.get("state", "")).lower()
        return state if state in (self._attr_options or []) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        row = self.row
        if not row:
            return None
        attrs: dict[str, Any] = {
            "hard_state": row.get("hard"),
            "acknowledged": row.get("acked"),
            "in_downtime": row.get("downtime"),
            "handled": row.get("handled"),
            "notifications_enabled": row.get("notifications"),
            "active_checks_enabled": row.get("active_checks"),
            "flapping": row.get("flapping"),
            "last_state_change": (
                dt_util.utc_from_timestamp(row["last_change"]).isoformat()
                if row.get("last_change")
                else None
            ),
        }
        if not self.service:
            attrs["alias"] = row.get("alias")
            attrs["address"] = row.get("address")
        return attrs


class NagwebOutputSensor(NagwebObjectEntity, SensorEntity):
    """The check's latest output (its first line). Off by default: it changes at every check."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: NagwebCoordinator, host: str, service: str) -> None:
        super().__init__(coordinator, host, service, "output")

    @property
    def native_value(self) -> str | None:
        row = self.row
        if not row:
            return None
        return str(row.get("output", ""))[:STATE_MAX]

"""Binary sensors: a problem sensor per host and service, and the server's "status not updating"."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import NagwebConfigEntry, NagwebCoordinator
from .entity import NagwebObjectEntity, NagwebServerEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NagwebConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Adds the server's entity, then every host's and service's, and new ones as Nagios lists them."""
    coordinator = entry.runtime_data
    async_add_entities([NagwebStaleBinarySensor(coordinator)])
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
            async_add_entities(
                NagwebProblemBinarySensor(coordinator, host, service)
                for host, service in sorted(new)
            )

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class NagwebStaleBinarySensor(NagwebServerEntity, BinarySensorEntity):
    """On when Nagios's status is not being updated (Nagios stopped) or cannot be read."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: NagwebCoordinator) -> None:
        super().__init__(coordinator, "status_stale")

    @property
    def is_on(self) -> bool:
        data = self.coordinator.data
        return data.stale or data.error is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"error": self.coordinator.data.error}


class NagwebProblemBinarySensor(NagwebObjectEntity, BinarySensorEntity):
    """On while the host is DOWN or UNREACHABLE, or the service WARNING, CRITICAL or UNKNOWN."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator: NagwebCoordinator, host: str, service: str) -> None:
        super().__init__(coordinator, host, service, "problem")

    @property
    def is_on(self) -> bool | None:
        row = self.row
        return bool(row["problem"]) if row else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        row = self.row
        if not row:
            return None
        return {
            "state": row.get("state"),
            "handled": row.get("handled"),
            "acknowledged": row.get("acked"),
            "in_downtime": row.get("downtime"),
        }

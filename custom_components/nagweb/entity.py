"""Base entities: the Nagios server's own, and one host's or service's."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import NagwebCoordinator

# Nagios forbids "|" in host names and service descriptions (illegal_object_name_chars), so it separates the parts.
SEP = "|"


def server_device_fields(coordinator: NagwebCoordinator) -> dict[str, Any]:
    """The Nagios server's device, as keyword arguments (for DeviceInfo and the device registry alike)."""
    entry = coordinator.config_entry
    return dict(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="Nagios Core",
        model="Nagios Web UI",
        sw_version=coordinator.data.version if coordinator.data else None,
        configuration_url=f"{coordinator.client.url}/",
        entry_type=DeviceEntryType.SERVICE,
    )


def server_device(coordinator: NagwebCoordinator) -> DeviceInfo:
    """The Nagios server itself: the summary entities, and the parent of every host."""
    return DeviceInfo(**server_device_fields(coordinator))


def host_device_id(entry_id: str, host: str) -> str:
    """The device identifier of a Nagios host."""
    return f"{entry_id}{SEP}{host}"


def host_device(coordinator: NagwebCoordinator, host: str) -> DeviceInfo:
    """A Nagios host: its own entities and its services'. It is linked to the server's device once it exists
    (link_to_server): DeviceInfo's via_device is refused by recent Home Assistant versions."""
    row = coordinator.data.hosts.get(host, {}) if coordinator.data else {}
    entry_id = coordinator.config_entry.entry_id
    return DeviceInfo(
        identifiers={(DOMAIN, host_device_id(entry_id, host))},
        name=host,
        manufacturer="Nagios Core",
        model=row.get("alias") or "Nagios host",
        configuration_url=f"{coordinator.client.url}/host?name={quote(host, safe='')}",
    )


class NagwebServerEntity(CoordinatorEntity[NagwebCoordinator]):
    """An entity of the Nagios server device (summary counts, staleness)."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: NagwebCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}{SEP}{SEP}{SEP}{key}"
        self._attr_translation_key = key
        self._attr_device_info = server_device(coordinator)


class NagwebObjectEntity(CoordinatorEntity[NagwebCoordinator]):
    """An entity of one Nagios host (service "") or service, on the host's device."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: NagwebCoordinator, host: str, service: str, key: str
    ) -> None:
        super().__init__(coordinator)
        self.host = host
        self.service = service
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = SEP.join((entry_id, host, service, key))
        self._attr_device_info = host_device(coordinator, host)
        if service:
            # A service's entities are named after it: "{service}", "{service} state", "{service} output".
            self._attr_translation_key = f"service_{key}"
            self._attr_translation_placeholders = {"service": service}
        else:
            self._attr_translation_key = f"host_{key}"

    @property
    def row(self) -> dict[str, Any] | None:
        """This host's or service's latest status, or None when Nagios no longer lists it."""
        data = self.coordinator.data
        if self.service:
            return data.services.get((self.host, self.service))
        return data.hosts.get(self.host)

    @property
    def available(self) -> bool:
        """Unavailable when the poll failed or Nagios no longer lists it."""
        return super().available and self.row is not None

    async def async_added_to_hass(self) -> None:
        """Registers this entity as a target of the integration's actions."""
        await super().async_added_to_hass()
        uid = self._attr_unique_id
        assert uid is not None
        self.coordinator.targets[uid] = (self.host, self.service)
        self.async_on_remove(lambda: self.coordinator.targets.pop(uid, None))
        if self.registry_entry and self.registry_entry.device_id:
            link_to_server(self.hass, self.coordinator, self.registry_entry.device_id)


def find_device(dev_reg: dr.DeviceRegistry, entry_id: str, ident: str) -> dr.DeviceEntry | None:
    """This entry's device with the identifier (DOMAIN, ident). Home Assistant 2026.10 deprecates
    async_get_device (identifiers are unique per config entry only); older versions lack its replacement."""
    if hasattr(dev_reg, "async_get_device_by_identifier"):
        return dev_reg.async_get_device_by_identifier((DOMAIN, ident), entry_id)
    return dev_reg.async_get_device(identifiers={(DOMAIN, ident)})  # pragma: no cover - before 2026.10


def link_to_server(hass: HomeAssistant, coordinator: NagwebCoordinator, device_id: str) -> None:
    """Shows a host's device as connected through the Nagios server's device."""
    dev_reg = dr.async_get(hass)
    entry_id = coordinator.config_entry.entry_id
    server = find_device(dev_reg, entry_id, entry_id)
    device = dev_reg.async_get(device_id)
    if server and device and device.id != server.id and device.via_device_id != server.id:
        dev_reg.async_update_device(device.id, via_device_id=server.id)


def parse_unique_id(unique_id: str) -> tuple[str, str, str, str] | None:
    """(entry_id, host, service, key) of an entity's unique_id, or None when it is not one of ours."""
    parts = unique_id.split(SEP)
    if len(parts) != 4:
        return None
    return parts[0], parts[1], parts[2], parts[3]

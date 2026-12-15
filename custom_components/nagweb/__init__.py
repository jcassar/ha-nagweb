"""The Nagios Web UI integration: Nagios Core's hosts and services in Home Assistant."""

from __future__ import annotations

from homeassistant.const import CONF_API_TOKEN, CONF_URL, CONF_VERIFY_SSL, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .api import NagwebClient, build_ssl
from .const import CONF_CA_PEM, DOMAIN, SIGNAL_UPDATE
from .coordinator import NagwebConfigEntry, NagwebCoordinator
from .entity import SEP, host_device_id, parse_unique_id, server_device_fields
from .frontend import async_register_card
from .services import async_setup_services
from .websocket import async_setup_websocket

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Registers the actions, the card's data feed and the card itself."""
    async_setup_services(hass)
    async_setup_websocket(hass)
    await async_register_card(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: NagwebConfigEntry) -> bool:
    """Connects to one Nagios Web UI."""
    try:
        ssl_param = await hass.async_add_executor_job(
            build_ssl, entry.data.get(CONF_VERIFY_SSL, True), entry.data.get(CONF_CA_PEM)
        )
    except ValueError as err:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="invalid_ca"
        ) from err
    client = NagwebClient(
        async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_API_TOKEN], ssl_param
    )
    coordinator = NagwebCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    # The server's device first: every host's device is linked to it (entity.link_to_server).
    dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, **server_device_fields(coordinator))

    @callback
    def _remove_gone() -> None:
        _async_remove_gone(hass, entry, coordinator)

    entry.async_on_unload(coordinator.async_add_listener(_remove_gone))
    entry.async_on_unload(coordinator.async_add_listener(lambda: async_dispatcher_send(hass, SIGNAL_UPDATE)))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _remove_gone()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: NagwebConfigEntry) -> bool:
    """Disconnects."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        # The card drops this server once the entry is no longer loaded.
        hass.loop.call_soon(async_dispatcher_send, hass, SIGNAL_UPDATE)
    return unloaded


@callback
def _async_remove_gone(
    hass: HomeAssistant, entry: NagwebConfigEntry, coordinator: NagwebCoordinator
) -> None:
    """Removes the devices of hosts and the entities of services that Nagios no longer lists."""
    data = coordinator.data
    if data is None or not data.complete:
        return
    ent_reg = er.async_get(hass)
    for ent in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        parts = parse_unique_id(ent.unique_id)
        if parts is None:
            continue
        _entry_id, host, service, _key = parts
        if not host:
            continue  # the server's own entities
        gone = (host, service) not in data.services if service else host not in data.hosts
        if gone:
            ent_reg.async_remove(ent.entity_id)
    dev_reg = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
        for domain, ident in device.identifiers:
            if domain != DOMAIN or SEP not in ident:
                continue
            host = ident.split(SEP, 1)[1]
            if host not in data.hosts and ident == host_device_id(entry.entry_id, host):
                dev_reg.async_update_device(device.id, remove_config_entry_id=entry.entry_id)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: NagwebConfigEntry, device: dr.DeviceEntry
) -> bool:
    """A host's device may be deleted by hand once Nagios no longer lists it."""
    data = entry.runtime_data.data
    for domain, ident in device.identifiers:
        if domain == DOMAIN and ident == entry.entry_id:
            return False  # the server itself
        if domain == DOMAIN and SEP in ident and ident.split(SEP, 1)[1] in data.hosts:
            return False
    return True

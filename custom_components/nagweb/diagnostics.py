"""Diagnostics: the settings without the token or the CA, and a summary of the last reading."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_API_TOKEN
from homeassistant.core import HomeAssistant

from .const import CONF_CA_PEM
from .coordinator import NagwebConfigEntry

TO_REDACT = {CONF_API_TOKEN, CONF_CA_PEM}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: NagwebConfigEntry
) -> dict[str, Any]:
    """The diagnostics of one Nagios Web UI."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "last_update_success": coordinator.last_update_success,
        "server": {
            "version": data.version,
            "token_role": data.role,
            "stale": data.stale,
            "error": data.error,
            "counts": data.counts,
            "hosts": len(data.hosts),
            "services": len(data.services),
        },
    }

"""The coordinator: one poll of /api/v1/status feeds every entity."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import NagwebAuthError, NagwebClient, NagwebError
from .const import DOMAIN, LOGGER, ROLE_OPERATOR, SCAN_INTERVAL

type NagwebConfigEntry = ConfigEntry[NagwebCoordinator]


@dataclass
class NagwebData:
    """One reading of the Nagios Web UI."""

    version: str
    role: str
    token_name: str
    stale: bool
    error: str | None
    counts: dict[str, Any]
    hosts: dict[str, dict[str, Any]] = field(default_factory=dict)
    services: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def from_api(cls, raw: dict[str, Any]) -> NagwebData:
        """From /api/v1/status's JSON."""
        token = raw.get("token") or {}
        return cls(
            version=str(raw.get("version", "")),
            role=str(token.get("role", "")),
            token_name=str(token.get("name", "")),
            stale=bool(raw.get("stale")),
            error=raw.get("error") or None,
            counts=raw.get("counts") or {},
            hosts={h["host"]: h for h in raw.get("hosts", []) if h.get("host")},
            services={
                (s["host"], s["service"]): s
                for s in raw.get("services", [])
                if s.get("host") and s.get("service")
            },
        )

    @property
    def can_command(self) -> bool:
        """True when the token may send commands."""
        return self.role == ROLE_OPERATOR

    @property
    def complete(self) -> bool:
        """True when Nagios's status was read: then a host or service missing from it is really gone."""
        return self.error is None and bool(self.hosts)


class NagwebCoordinator(DataUpdateCoordinator[NagwebData]):
    """Polls the Nagios Web UI."""

    config_entry: NagwebConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: NagwebConfigEntry, client: NagwebClient
    ) -> None:
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self.client = client
        # unique_id of each host or service entity -> (host, service); service "" for a host.
        self.targets: dict[str, tuple[str, str]] = {}

    async def _async_update_data(self) -> NagwebData:
        try:
            raw = await self.client.async_get_status()
        except NagwebAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except NagwebError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err
        return NagwebData.from_api(raw)

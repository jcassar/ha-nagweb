"""Config flow: the Nagios Web UI's URL, an API token, and how to trust its certificate."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_API_TOKEN, CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    NagwebAuthError,
    NagwebClient,
    NagwebConnectionError,
    NagwebHostNotAllowedError,
    NagwebSSLError,
    build_ssl,
    normalize_url,
)
from .const import CONF_CA_PEM, DEFAULT_URL, DOMAIN, LOGGER

TOKEN_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


def _server_schema(defaults: Mapping[str, Any]) -> dict[vol.Marker, Any]:
    return {
        vol.Required(CONF_URL, default=defaults.get(CONF_URL, DEFAULT_URL)): TextSelector(
            TextSelectorConfig(type=TextSelectorType.URL)
        ),
        vol.Required(CONF_VERIFY_SSL, default=defaults.get(CONF_VERIFY_SSL, True)): bool,
        vol.Optional(CONF_CA_PEM, default=defaults.get(CONF_CA_PEM, "")): TextSelector(
            TextSelectorConfig(multiline=True)
        ),
    }


async def validate(hass: HomeAssistant, data: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, Any]]:
    """(errors, status): tries the settings against the server. errors is empty when they work."""
    url = normalize_url(str(data[CONF_URL]))
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return {CONF_URL: "invalid_url"}, {}
    try:
        ssl_param = await hass.async_add_executor_job(
            build_ssl, bool(data.get(CONF_VERIFY_SSL, True)), data.get(CONF_CA_PEM)
        )
    except ValueError:
        return {CONF_CA_PEM: "invalid_ca"}, {}
    client = NagwebClient(async_get_clientsession(hass), url, str(data[CONF_API_TOKEN]), ssl_param)
    try:
        status = await client.async_get_status()
    except NagwebAuthError:
        return {"base": "invalid_auth"}, {}
    except NagwebSSLError:
        return {"base": "ssl_error"}, {}
    except NagwebHostNotAllowedError:
        return {"base": "host_not_allowed"}, {}
    except NagwebConnectionError:
        return {"base": "cannot_connect"}, {}
    except Exception:  # noqa: BLE001
        LOGGER.exception("Unexpected error checking the Nagios Web UI")
        return {"base": "unknown"}, {}
    return {}, status


def _clean(data: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(data)
    out[CONF_URL] = normalize_url(str(out[CONF_URL]))
    out[CONF_CA_PEM] = str(out.get(CONF_CA_PEM) or "").strip()
    return out


class NagwebConfigFlow(ConfigFlow, domain=DOMAIN):
    """Sets up a Nagios Web UI."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The URL, token and certificate settings."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _clean(user_input)
            await self.async_set_unique_id(data[CONF_URL].lower())
            self._abort_if_unique_id_configured()
            errors, _status = await validate(self.hass, data)
            if not errors:
                host = urlparse(data[CONF_URL]).hostname
                return self.async_create_entry(title=f"Nagios ({host})", data=data)
        schema = vol.Schema(
            {
                **_server_schema(user_input or {}),
                vol.Required(CONF_API_TOKEN): TOKEN_SELECTOR,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The token was refused: ask for a new one."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """A new API token."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, CONF_API_TOKEN: user_input[CONF_API_TOKEN]}
            errors, _status = await validate(self.hass, data)
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_API_TOKEN: user_input[CONF_API_TOKEN]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_API_TOKEN): TOKEN_SELECTOR}),
            description_placeholders={"url": entry.data[CONF_URL]},
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """A new URL, certificate setting or token (an empty token keeps the current one)."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            new = dict(user_input)
            if not str(new.get(CONF_API_TOKEN) or "").strip():
                new.pop(CONF_API_TOKEN, None)
            else:
                new[CONF_API_TOKEN] = str(new[CONF_API_TOKEN]).strip()
            data = _clean({**entry.data, **new})
            uid = data[CONF_URL].lower()
            if any(
                e.unique_id == uid and e.entry_id != entry.entry_id
                for e in self._async_current_entries(include_ignore=False)
            ):
                return self.async_abort(reason="already_configured")
            errors, _status = await validate(self.hass, data)
            if not errors:
                return self.async_update_reload_and_abort(entry, unique_id=uid, data=data)
        defaults = {k: v for k, v in (user_input or entry.data).items() if k != CONF_API_TOKEN}
        schema = vol.Schema(
            {**_server_schema(defaults), vol.Optional(CONF_API_TOKEN, default=""): TOKEN_SELECTOR}
        )
        return self.async_show_form(step_id="reconfigure", data_schema=schema, errors=errors)

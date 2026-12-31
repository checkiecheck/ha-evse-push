"""Config flow: endpoint -> EVSE entities -> meter -> meta -> template (sectie 8.1).

Options flow prefillt uit entry.data/options (add_suggested_values_to_schema),
zodat heropenen de opgeslagen waarden toont.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

from .const import (
    CONF_AUTH_HEADER,
    CONF_AUTH_TOKEN,
    CONF_EVSE_CHARGE_ENTITY,
    CONF_EVSE_ID,
    CONF_EVSE_STATE_ENTITY,
    CONF_METER_ENTITY,
    CONF_METER_SERIAL,
    CONF_TEMPLATE,
    CONF_TIMEOUT,
    CONF_URL,
    DEFAULT_TEMPLATE,
    DEFAULT_TIMEOUT,
    DOMAIN,
)

STEP_ENDPOINT = vol.Schema({
    vol.Required(CONF_URL): str,
    vol.Optional(CONF_AUTH_HEADER, default="Authorization"): str,
    vol.Optional(CONF_AUTH_TOKEN): str,
    vol.Required(CONF_TIMEOUT, default=DEFAULT_TIMEOUT): int,
})

STEP_ENTITIES = vol.Schema({
    vol.Required(CONF_EVSE_STATE_ENTITY): selector.EntitySelector(
        selector.EntitySelectorConfig(domain="sensor")
    ),
    vol.Required(CONF_EVSE_CHARGE_ENTITY): selector.EntitySelector(
        selector.EntitySelectorConfig(domain="sensor")
    ),
    vol.Required(CONF_METER_ENTITY): selector.EntitySelector(
        selector.EntitySelectorConfig(domain="sensor", device_class="energy")
    ),
})

STEP_META = vol.Schema({
    vol.Optional(CONF_EVSE_ID): str,
    vol.Optional(CONF_METER_SERIAL): str,
})

STEP_TEMPLATE = vol.Schema({
    vol.Required(CONF_TEMPLATE, default=DEFAULT_TEMPLATE): selector.TextSelector(
        selector.TextSelectorConfig(multiline=True)
    ),
})


class EvsePushConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            self._endpoint = user_input
            return await self.async_step_entities()
        return self.async_show_form(step_id="user", data_schema=STEP_ENDPOINT)

    async def async_step_entities(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            self._entities = user_input
            return await self.async_step_meta()
        return self.async_show_form(step_id="entities", data_schema=STEP_ENTITIES)

    async def async_step_meta(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            self._meta = user_input
            return await self.async_step_template()
        return self.async_show_form(step_id="meta", data_schema=STEP_META)

    async def async_step_template(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="EVSE Push",
                data={**self._endpoint, **self._entities, **self._meta, **user_input},
            )
        return self.async_show_form(step_id="template", data_schema=STEP_TEMPLATE)

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return EvsePushOptionsFlow(config_entry)


class EvsePushOptionsFlow(config_entries.OptionsFlow):
    """Alle vier de stappen ook wijzigbaar na setup (endpoint, entities, meta, template)."""

    def __init__(self, entry: config_entries.ConfigEntry) -> None:
        self._entry = entry

    def _current(self) -> dict[str, Any]:
        return {**self._entry.data, **self._entry.options}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            self._endpoint = user_input
            return await self.async_step_entities()
        schema = self.add_suggested_values_to_schema(STEP_ENDPOINT, self._current())
        return self.async_show_form(step_id="init", data_schema=schema)

    async def async_step_entities(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            self._entities = user_input
            return await self.async_step_meta()
        schema = self.add_suggested_values_to_schema(STEP_ENTITIES, self._current())
        return self.async_show_form(step_id="entities", data_schema=schema)

    async def async_step_meta(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            self._meta = user_input
            return await self.async_step_template()
        schema = self.add_suggested_values_to_schema(STEP_META, self._current())
        return self.async_show_form(step_id="meta", data_schema=schema)

    async def async_step_template(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={**self._endpoint, **self._entities, **self._meta, **user_input},
            )
        schema = self.add_suggested_values_to_schema(STEP_TEMPLATE, self._current())
        return self.async_show_form(step_id="template", data_schema=schema)

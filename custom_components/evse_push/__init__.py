"""EVSE Push integration: push MID-metered charging sessions to a webhook."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import EvsePushCoordinator
from .outbox import Outbox
from .services import async_register_services

PLATFORMS = ["sensor"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    outbox = Outbox(hass, entry.entry_id)
    # Options gaan bóven data bij conflicten.
    config = {**entry.data, **entry.options}
    coordinator = EvsePushCoordinator(hass, config, outbox)
    await coordinator.async_start()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    async_register_services(hass, coordinator)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
        if not hass.data[DOMAIN]:
            hass.services.async_remove(DOMAIN, "test_webhook")
            hass.services.async_remove(DOMAIN, "resend_session")
            hass.services.async_remove(DOMAIN, "mark_delivered")
    return unload_ok

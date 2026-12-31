"""Services: test_webhook (dry_run, fake), resend_session, mark_delivered (sectie 8.5)."""

from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .coordinator import EvsePushCoordinator

_LOGGER = logging.getLogger(__name__)

TEST_WEBHOOK_SCHEMA = vol.Schema({
    vol.Optional("dry_run", default=False): cv.boolean,
    vol.Optional("fake", default=False): cv.boolean,
})


@callback
def async_register_services(hass: HomeAssistant, coordinator: EvsePushCoordinator) -> None:
    async def handle_test_webhook(call: ServiceCall) -> None:
        payload = coordinator.last_payload
        if payload is None and call.data.get("fake"):
            payload = coordinator.make_fake_payload()
        if payload is None:
            _LOGGER.warning(
                "test_webhook: no session payload available yet "
                "(call with fake: true to generate a fictitious payload)"
            )
            return
        if call.data.get("dry_run"):
            _LOGGER.info("test_webhook dry_run payload: %s", payload)
            return
        await coordinator.push_now(payload)

    async def handle_resend(call: ServiceCall) -> None:
        await coordinator.async_retry_pending()

    async def handle_mark_delivered(call: ServiceCall) -> None:
        await coordinator.outbox.clear_pending()
        _LOGGER.info("queue manually marked as delivered")

    hass.services.async_register(DOMAIN, "test_webhook", handle_test_webhook, TEST_WEBHOOK_SCHEMA)
    hass.services.async_register(DOMAIN, "resend_session", handle_resend)
    hass.services.async_register(DOMAIN, "mark_delivered", handle_mark_delivered)

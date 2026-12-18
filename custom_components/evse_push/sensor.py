"""Diagnostics entities: queue length and current state (section 8.3)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        EvsePushQueueSensor(coordinator, entry),
        EvsePushActiveSensor(coordinator, entry),
    ])


class EvsePushQueueSensor(SensorEntity):
    _attr_name = "EVSE Push queue"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "sessies"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_queue"

    @property
    def native_value(self) -> int:
        return self._coordinator.outbox.pending_count


class EvsePushActiveSensor(SensorEntity):
    _attr_name = "EVSE Push state"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_state"

    @property
    def native_value(self) -> str:
        return self._coordinator.machine.state.value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        session = self._coordinator.machine.current
        if session is None:
            return {}
        return {"session_id": session.session_id, "started_at": session.started_at}

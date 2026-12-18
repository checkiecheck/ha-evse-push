"""Coordinator: wires the pure state machine to HA state events (sectie 8.2).

Flow: PLUGGED -> CHARGING opens and persists the session; unplug triggers
homeassistant.update_entity on the meter, then CLOSING -> meter_end closes.
"""

from __future__ import annotations

import hashlib
import logging
import time
from datetime import UTC, datetime
from typing import Any

from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.helpers.event import async_track_state_change_event

from .const import (
    CONF_EVSE_CHARGE_ENTITY,
    CONF_EVSE_ID,
    CONF_EVSE_STATE_ENTITY,
    CONF_METER_ENTITY,
    CONF_METER_SERIAL,
    CONF_SETTLE_TIMEOUT,
    DEFAULT_SETTLE_TIMEOUT,
    K_DURATION_S,
    K_ENDED_AT,
    K_INCOMPLETE,
    K_KWH,
    K_METER_END_WH,
    K_METER_SERIAL,
    K_METER_START_WH,
    K_SESSION_ID,
    K_STARTED_AT,
    K_STALE,
    PLUG_CONNECTED,
    PLUG_DISCONNECTED,
    STATEID_CHARGING,
)
from .outbox import Outbox
from .pusher import PushResult, push_session
from .statemachine import Session, SessionMachine, energy_kwh_to_wh, session_kwh

_LOGGER = logging.getLogger(__name__)


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def make_session_id(evse_id: str, started_at: str) -> str:
    """Deterministic idempotency key — same on every retry."""
    return hashlib.sha256(f"{evse_id}:{started_at}".encode()).hexdigest()[:32]


class EvsePushCoordinator:
    def __init__(self, hass: HomeAssistant, config: dict[str, Any], outbox: Outbox) -> None:
        self.hass = hass
        self.config = config
        self.outbox = outbox
        self.machine = SessionMachine()
        self._stale = False
        self._unsubscribe = []
        self.last_payload: dict[str, Any] | None = None

    async def async_start(self) -> None:
        """Restart recovery (sectie 8.3), then subscribe to state events."""
        stored = await self.outbox.async_load()
        active = stored.get("active_session")
        if active:
            plug = self._state_value(self.config[CONF_EVSE_STATE_ENTITY])
            charging = self._state_value(self.config[CONF_EVSE_CHARGE_ENTITY]) == STATEID_CHARGING
            state = self.machine.resume(
                Session(
                    session_id=active[K_SESSION_ID],
                    started_at=active[K_STARTED_AT],
                    meter_start_wh=active[K_METER_START_WH],
                    evse_id=active.get("evse_id", ""),
                    meter_serial=active.get(K_METER_SERIAL, ""),
                ),
                plug_connected=(plug == PLUG_CONNECTED),
                charging=charging,
            )
            if state.value == "closing":
                _LOGGER.warning("open session found after restart with plug disconnected: closing incomplete")
                await self._finalize(incomplete=True)
        self._unsubscribe.append(
            async_track_state_change_event(
                self.hass,
                [self.config[CONF_EVSE_STATE_ENTITY], self.config[CONF_EVSE_CHARGE_ENTITY]],
                self._on_state,
            )
        )

    @callback
    def _state_value(self, entity_id: str) -> str | None:
        state: State | None = self.hass.states.get(entity_id)
        return state.state if state else None

    async def _on_state(self, event: Event) -> None:
        entity_id = event.data["entity_id"]
        new_state: State | None = event.data.get("new_state")
        if new_state is None:
            return
        value = new_state.state

        if entity_id == self.config[CONF_EVSE_STATE_ENTITY]:
            if value == PLUG_CONNECTED:
                self._on_plug_connected()
            elif value == PLUG_DISCONNECTED:
                await self._on_plug_disconnected()
        elif entity_id == self.config[CONF_EVSE_CHARGE_ENTITY]:
            if value == STATEID_CHARGING:
                self._on_charging()

    # -- transitions ----------------------------------------------------
    @callback
    def _on_plug_connected(self) -> None:
        if self.machine.state.value != "idle":
            return
        started_at = utc_now_iso()
        evse_id = self.config.get(CONF_EVSE_ID) or self.config[CONF_EVSE_STATE_ENTITY]
        self.machine.on_plug_connected(
            Session(
                session_id=make_session_id(evse_id, started_at),
                started_at=started_at,
                meter_start_wh=self._read_meter_wh(),
                evse_id=evse_id,
                meter_serial=self.config.get(CONF_METER_SERIAL, ""),
            )
        )
        # Persist at start: the single mandatory persist moment.
        self.outbox.open_session({
            K_SESSION_ID: self.machine.current.session_id,
            K_STARTED_AT: self.machine.current.started_at,
            K_METER_START_WH: self.machine.current.meter_start_wh,
            "evse_id": self.machine.current.evse_id,
            K_METER_SERIAL: self.machine.current.meter_serial,
        })

    @callback
    def _on_charging(self) -> None:
        if self.machine.state.value == "plugged":
            self.machine.on_charging()

    async def _on_plug_disconnected(self) -> None:
        if self.machine.state.value == "plugged":
            dropped = self.machine.on_plug_disconnected_from_plugged()
            self.outbox.clear_active_session()
            _LOGGER.info("plug pulled without energy, session dropped: %s", dropped.session_id)
            return
        if self.machine.state.value == "charging":
            self.machine.on_plug_disconnected()
            await self._force_meter_refresh()

    async def _force_meter_refresh(self) -> None:
        """Besluit ronde 4: update_entity instead of settle window."""
        self._stale = True
        try:
            await self.hass.services.async_call(
                "homeassistant", "update_entity",
                {"entity_id": self.config[CONF_METER_ENTITY]}, blocking=True,
                timeout=self.config.get(CONF_SETTLE_TIMEOUT, DEFAULT_SETTLE_TIMEOUT),
            )
            self._stale = False
        except Exception as err:  # noqa: BLE001 — timeout means stale value is fine (~0.007 kWh)
            _LOGGER.warning("meter refresh failed, using last known value (stale): %s", err)
        await self._finalize(incomplete=False)

    def _read_meter_wh(self) -> int:
        state: State | None = self.hass.states.get(self.config[CONF_METER_ENTITY])
        if state is None or state.state in ("unknown", "unavailable"):
            raise RuntimeError(f"meter entity unavailable: {self.config[CONF_METER_ENTITY]}")
        return energy_kwh_to_wh(
            float(state.state), state.attributes.get("unit_of_measurement", "kWh")
        )

    async def _finalize(self, incomplete: bool) -> None:
        meter_end_wh = self._read_meter_wh()
        session = self.machine.on_meter_end(meter_end_wh)
        self.outbox.clear_active_session()

        duration = time.time() - datetime.fromisoformat(session.started_at).timestamp()
        payload = {
            K_SESSION_ID: session.session_id,
            "evse_id": session.evse_id,
            K_METER_SERIAL: session.meter_serial,
            K_STARTED_AT: session.started_at,
            K_ENDED_AT: utc_now_iso(),
            K_METER_START_WH: session.meter_start_wh,
            K_METER_END_WH: meter_end_wh,
            K_KWH: session_kwh(session.meter_start_wh, meter_end_wh),
            K_DURATION_S: int(duration),
        }
        if self._stale:
            payload[K_STALE] = True
        if incomplete:
            payload[K_INCOMPLETE] = True

        if meter_end_wh <= session.meter_start_wh:
            # 0-kWh filter: never push, always a diagnostic event (never silent).
            _LOGGER.warning("0-kWh session dropped (not pushed): %s", payload)
            return

        self.last_payload = payload
        await self.push_now(payload)

    async def push_now(self, payload: dict[str, Any]) -> PushResult:
        """Single push; retryable failures go to the outbox (same session_id)."""
        result = await push_session(
            self.config["url"], payload,
            self.config.get("auth_header"), self.config.get("auth_token"),
            self.config.get("timeout", 10),
        )
        if not result.delivered and result.retryable:
            self.outbox.enqueue(payload)
        return result

    async def async_retry_pending(self) -> None:
        for item in self.outbox.pop_ready(time.time()):
            result = await self.push_now(item["payload"])
            if not result.delivered and result.retryable:
                self.outbox.requeue(item)

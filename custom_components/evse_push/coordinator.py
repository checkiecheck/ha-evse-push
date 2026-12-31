"""Coordinator: wires the pure state machine to HA state events (sectie 8.2).

Flow: PLUGGED -> CHARGING opens and persists the session; unplug triggers
homeassistant.update_entity on the meter, then CLOSING -> meter_end closes.
Payload wordt gerenderd uit de configureerbare Jinja-template (zoals de
ESP32-webhookoplossing met {{placeholders}}).

Stroomuitval/boot (besluit ronde 5): als de meter (nog) geen waarde heeft,
blijft de sessie in CLOSING en wordt gereetryd zodra de meter een state
krijgt, of na een timer-fallback met stale: true.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import UTC, datetime
from typing import Any

from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.template import Template

from .const import (
    CONF_EVSE_CHARGE_ENTITY,
    CONF_EVSE_ID,
    CONF_EVSE_STATE_ENTITY,
    CONF_METER_ENTITY,
    CONF_METER_SERIAL,
    CONF_SETTLE_TIMEOUT,
    CONF_TEMPLATE,
    DEFAULT_SETTLE_TIMEOUT,
    DEFAULT_TEMPLATE,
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

METER_RETRY_S = 30  # fallback-timer als de meter stil blijft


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
        self._retry_timer = None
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
                _LOGGER.warning("open session after restart with plug disconnected: closing incomplete")
                await self._finalize(incomplete=True)
        entities = [
            self.config[CONF_EVSE_STATE_ENTITY],
            self.config[CONF_EVSE_CHARGE_ENTITY],
            self.config[CONF_METER_ENTITY],
        ]
        self._unsubscribe.append(
            async_track_state_change_event(self.hass, entities, self._on_state)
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
                await self._on_plug_connected()
            elif value == PLUG_DISCONNECTED:
                await self._on_plug_disconnected()
        elif entity_id == self.config[CONF_EVSE_CHARGE_ENTITY]:
            if value == STATEID_CHARGING:
                self._on_charging()
        elif entity_id == self.config[CONF_METER_ENTITY]:
            # Meter kwam beschikbaar (bv. na stroomuitval/MQTT-herstel):
            # een open CLOSING-sessie nu afronden.
            if self.machine.state.value == "closing" and self._meter_available():
                self._cancel_retry_timer()
                await self._finalize(incomplete=False)

    # -- transitions ----------------------------------------------------
    async def _on_plug_connected(self) -> None:
        if self.machine.state.value != "idle":
            return
        started_at = utc_now_iso()
        evse_id = self.config.get(CONF_EVSE_ID) or self.config[CONF_EVSE_STATE_ENTITY]
        meter_start_wh = self._read_meter_wh()
        if meter_start_wh is None:
            _LOGGER.warning("meter unavailable at plug-in; session start deferred until meter is available")
            return
        self.machine.on_plug_connected(
            Session(
                session_id=make_session_id(evse_id, started_at),
                started_at=started_at,
                meter_start_wh=meter_start_wh,
                evse_id=evse_id,
                meter_serial=self.config.get(CONF_METER_SERIAL, ""),
            )
        )
        # Persist at start: the single mandatory persist moment.
        await self.outbox.open_session({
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
            await self.outbox.clear_active_session()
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

    def _meter_available(self) -> bool:
        value = self._state_value(self.config[CONF_METER_ENTITY])
        return value is not None and value not in ("unknown", "unavailable")

    def _read_meter_wh(self) -> int | None:
        """None als de meter (nog) geen bruikbare waarde heeft — geen exceptie."""
        if not self._meter_available():
            return None
        state: State = self.hass.states.get(self.config[CONF_METER_ENTITY])
        return energy_kwh_to_wh(
            float(state.state), state.attributes.get("unit_of_measurement", "kWh")
        )

    def _render_payload(
        self, session: Session, meter_end_wh: int, incomplete: bool
    ) -> dict[str, Any] | None:
        """Render de configureerbare Jinja-template met placeholders naar JSON."""
        duration = time.time() - datetime.fromisoformat(session.started_at).timestamp()
        variables = {
            "session_id": session.session_id,
            "evse_id": session.evse_id,
            "meter_serial": session.meter_serial,
            "started_at": session.started_at,
            "ended_at": utc_now_iso(),
            "meter_start_wh": session.meter_start_wh,
            "meter_end_wh": meter_end_wh,
            "kwh": session_kwh(session.meter_start_wh, meter_end_wh),
            "duration_s": int(duration),
            "stale": self._stale,
            "incomplete": incomplete,
        }
        template_str = self.config.get(CONF_TEMPLATE) or DEFAULT_TEMPLATE
        rendered = ""
        try:
            rendered = Template(template_str, self.hass).async_render(variables)
            return json.loads(str(rendered))
        except (ValueError, json.JSONDecodeError) as err:
            _LOGGER.error("payload template render failed (invalid JSON?): %s | rendered: %s", err, rendered)
            return None

    async def _finalize(self, incomplete: bool) -> None:
        meter_end_wh = self._read_meter_wh()
        if meter_end_wh is None:
            # Besluit ronde 5: wacht tot de meter weer een waarde geeft.
            _LOGGER.warning(
                "meter unavailable, session stays in CLOSING and retries on meter update (max stale fallback %ss)",
                METER_RETRY_S,
            )
            self._schedule_meter_retry()
            return
        self._cancel_retry_timer()
        session = self.machine.on_meter_end(meter_end_wh)
        await self.outbox.clear_active_session()

        if meter_end_wh <= session.meter_start_wh:
            # 0-kWh filter: never push, always a diagnostic event (never silent).
            _LOGGER.warning(
                "0-kWh session dropped (not pushed): %s-%s",
                session.meter_start_wh, meter_end_wh,
            )
            return

        payload = self._render_payload(session, meter_end_wh, incomplete)
        if payload is None:
            return
        self.last_payload = payload
        await self.push_now(payload)

    @callback
    def _schedule_meter_retry(self) -> None:
        """Fallback-timer: na METER_RETRY_S opnieuw proberen (stale)."""
        self._cancel_retry_timer()

        async def _retry(_now) -> None:
            self._retry_timer = None
            if self.machine.state.value == "closing":
                self._stale = True
                await self._finalize(incomplete=False)

        self._retry_timer = async_call_later(self.hass, METER_RETRY_S, _retry)

    @callback
    def _cancel_retry_timer(self) -> None:
        if self._retry_timer is not None:
            self._retry_timer()
            self._retry_timer = None

    def make_fake_payload(self) -> dict[str, Any] | None:
        """Fictieve payload voor test_webhook zonder echte sessie (sectie 8.5)."""
        started_ts = datetime.now(UTC).timestamp() - 3600
        started_at = datetime.fromtimestamp(started_ts, UTC).isoformat()
        evse_id = self.config.get(CONF_EVSE_ID) or self.config[CONF_EVSE_STATE_ENTITY]
        meter_start_wh = self._read_meter_wh() or 0
        meter_end_wh = meter_start_wh + 3500  # 3.5 kWh fictief
        variables = {
            "session_id": "test-" + make_session_id(evse_id, started_at),
            "evse_id": evse_id,
            "meter_serial": self.config.get(CONF_METER_SERIAL, ""),
            "started_at": started_at,
            "ended_at": utc_now_iso(),
            "meter_start_wh": meter_start_wh,
            "meter_end_wh": meter_end_wh,
            "kwh": 3.5,
            "duration_s": 3600,
            "stale": False,
            "incomplete": False,
        }
        template_str = self.config.get(CONF_TEMPLATE) or DEFAULT_TEMPLATE
        rendered = ""
        try:
            rendered = Template(template_str, self.hass).async_render(variables)
            return json.loads(str(rendered))
        except (ValueError, json.JSONDecodeError) as err:
            _LOGGER.error("fake payload render failed: %s | rendered: %s", err, rendered)
            return None

    async def push_now(self, payload: dict[str, Any]) -> PushResult:
        """Single push; retryable failures go to the outbox (same session_id)."""
        result = await push_session(
            self.config["url"], payload,
            self.config.get("auth_header"), self.config.get("auth_token"),
            self.config.get("timeout", 10),
        )
        if not result.delivered and result.retryable:
            await self.outbox.enqueue(payload)
        return result

    async def async_retry_pending(self) -> None:
        for item in await self.outbox.pop_ready(time.time()):
            result = await self.push_now(item["payload"])
            if not result.delivered and result.retryable:
                await self.outbox.requeue(item)

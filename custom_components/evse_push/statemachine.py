"""Pure session state machine — no Home Assistant imports (L1-testable).

States:
  IDLE      no plug
  PLUGGED   plug connected, not yet charging
  CHARGING  StateID == C (pauzes B<->C blijven binnen CHARGING)
  CLOSING   plug disconnected, waiting for forced meter refresh

Session end is definitive: only `EV Plug State -> Disconnected` closes a
session (stekker, niet stroom). Solar/bruto pauzes never close it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class State(str, Enum):
    IDLE = "idle"
    PLUGGED = "plugged"
    CHARGING = "charging"
    CLOSING = "closing"


@dataclass
class Session:
    session_id: str
    started_at: str          # ISO-8601 UTC
    meter_start_wh: int
    evse_id: str
    meter_serial: str
    meter_start_at: str | None = None
    session: dict[str, Any] = field(default_factory=dict)


class InvalidTransition(ValueError):
    pass


def energy_kwh_to_wh(value: float, unit: str) -> int:
    """Convert a meter reading to cumulative Wh. Raises on unknown units."""
    unit = unit.strip().lower()
    if unit in ("wh",):
        return int(round(value))
    if unit in ("kwh", "kw h"):
        return int(round(value * 1000))
    raise ValueError(f"unsupported energy unit: {unit}")


def session_kwh(meter_start_wh: int, meter_end_wh: int) -> float:
    """kWh delivered in a session, 3-decimal rounding contract."""
    return round((meter_end_wh - meter_start_wh) / 1000.0, 3)


def is_valid_session(meter_start_wh: int, meter_end_wh: int) -> bool:
    """0-kWh filter plus negative-delta alarm (config error, never push)."""
    return meter_end_wh > meter_start_wh


def is_plausible(meter_start_wh: int, meter_end_wh: int, max_kw: float, duration_s: float) -> bool:
    """Guard against implausible jumps (should not happen with MID, alarm path)."""
    if duration_s <= 0:
        return False
    max_wh = max_kw * 1000.0 * (duration_s / 3600.0)
    return (meter_end_wh - meter_start_wh) <= max_wh * 1.2


class SessionMachine:
    """Tracks one EVSE + one meter. Transitions are explicit and total."""

    def __init__(self) -> None:
        self.state = State.IDLE
        self.current: Session | None = None

    # -- transitions ---------------------------------------------------
    def on_plug_connected(self, session: Session) -> None:
        if self.state is not State.IDLE:
            raise InvalidTransition(f"plug_connected from {self.state}")
        self.current = session
        self.state = State.PLUGGED

    def on_charging(self) -> None:
        if self.state not in (State.PLUGGED, State.CHARGING):
            raise InvalidTransition(f"charging from {self.state}")
        self.state = State.CHARGING

    def on_plug_disconnected_from_plugged(self) -> Session:
        """Plug pulled without any energy: drop session silently (log event)."""
        if self.state is not State.PLUGGED:
            raise InvalidTransition(f"drop from {self.state}")
        session = self.current
        self.current = None
        self.state = State.IDLE
        assert session is not None
        return session

    def on_plug_disconnected(self) -> Session:
        """Charging session ended: enter CLOSING, return open session."""
        if self.state is not State.CHARGING:
            raise InvalidTransition(f"close from {self.state}")
        self.state = State.CLOSING
        session = self.current
        assert session is not None
        return session

    def on_meter_end(self, meter_end_wh: int) -> Session:
        """Forced meter refresh delivered a value; finalize."""
        if self.state is not State.CLOSING:
            raise InvalidTransition(f"meter_end from {self.state}")
        session = self.current
        self.current = None
        self.state = State.IDLE
        assert session is not None
        session.session["meter_end_wh"] = meter_end_wh
        return session

    def resume(self, open_session: Session, plug_connected: bool, charging: bool) -> State:
        """Restart recovery from outbox (besluit ronde 4/section 8.3)."""
        if self.current is not None:
            raise InvalidTransition("resume with open current session")
        self.current = open_session
        if plug_connected and charging:
            self.state = State.CHARGING
        elif plug_connected:
            self.state = State.PLUGGED
        else:
            # Plug already gone: session must close as incomplete by caller.
            self.state = State.CLOSING
        return self.state

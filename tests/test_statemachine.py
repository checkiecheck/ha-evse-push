"""L1 unit tests for the pure state machine — no HA imports needed."""

import pytest

from custom_components.evse_push.statemachine import (
    State,
    Session,
    SessionMachine,
    InvalidTransition,
    energy_kwh_to_wh,
    is_plausible,
    is_valid_session,
    session_kwh,
)


def make_session(meter_start_wh=264_840):
    return Session(
        session_id="abc123",
        started_at="2026-12-18T11:00:00+00:00",
        meter_start_wh=meter_start_wh,
        evse_id="SmartEVSE-v3",
        meter_serial="5c2faf460590",
    )


class TestConversions:
    def test_kwh_to_wh(self):
        assert energy_kwh_to_wh(264.84, "kWh") == 264840

    def test_wh_passthrough(self):
        assert energy_kwh_to_wh(264840, "Wh") == 264840

    def test_unknown_unit_raises(self):
        with pytest.raises(ValueError):
            energy_kwh_to_wh(1.0, "MWh")


class TestSessionMath:
    def test_kwh_three_decimals(self):
        assert session_kwh(264_840, 265_905) == 1.065

    def test_zero_kwh_invalid(self):
        assert not is_valid_session(100, 100)

    def test_negative_delta_invalid(self):
        assert not is_valid_session(200, 100)

    def test_plausibility_guard(self):
        assert is_plausible(0, 5000, 5.0, 3600)
        assert not is_plausible(0, 12_000, 5.0, 3600)
        assert not is_plausible(0, 100, 5.0, 0)


class TestMachine:
    def test_happy_path(self):
        m = SessionMachine()
        m.on_plug_connected(make_session())
        assert m.state is State.PLUGGED
        m.on_charging()
        assert m.state is State.CHARGING
        # pauze B <-> C blijft binnen CHARGING
        m.on_charging()
        assert m.state is State.CHARGING
        open_session = m.on_plug_disconnected()
        assert m.state is State.CLOSING
        assert open_session.session_id == "abc123"
        closed = m.on_meter_end(265_905)
        assert closed.session["meter_end_wh"] == 265_905
        assert m.state is State.IDLE

    def test_plug_without_energy_dropped(self):
        m = SessionMachine()
        m.on_plug_connected(make_session())
        dropped = m.on_plug_disconnected_from_plugged()
        assert dropped.session_id == "abc123"
        assert m.state is State.IDLE
        assert m.current is None

    def test_charging_without_plug_invalid(self):
        m = SessionMachine()
        with pytest.raises(InvalidTransition):
            m.on_charging()

    def test_disconnect_from_idle_invalid(self):
        m = SessionMachine()
        with pytest.raises(InvalidTransition):
            m.on_plug_disconnected()

    def test_meter_end_only_in_closing(self):
        m = SessionMachine()
        m.on_plug_connected(make_session())
        with pytest.raises(InvalidTransition):
            m.on_meter_end(100)

    def test_resume_charging(self):
        m = SessionMachine()
        state = m.resume(make_session(), plug_connected=True, charging=True)
        assert state is State.CHARGING

    def test_resume_plug_gone_closing(self):
        m = SessionMachine()
        state = m.resume(make_session(), plug_connected=False, charging=False)
        assert state is State.CLOSING

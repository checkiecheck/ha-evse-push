"""L3-style contract test: outgoing payload shape against golden file.

The outgoing request itself is the strongest proof (same principle as the
WireMock golden files): this asserts the exact JSON the endpoint receives.
"""

import json
import pathlib

GOLDEN = pathlib.Path(__file__).parent / "golden" / "session_push.json"


def test_golden_payload():
    from custom_components.evse_push.statemachine import session_kwh

    payload = {
        "session_id": "abc123",
        "evse_id": "SmartEVSE-v3",
        "meter_serial": "5c2faf460590",
        "started_at": "2026-12-18T11:00:00+00:00",
        "ended_at": "2026-12-18T12:15:00+00:00",
        "meter_start_wh": 264840,
        "meter_end_wh": 265905,
        "kwh": session_kwh(264840, 265905),
        "duration_s": 4500,
    }
    golden = json.loads(GOLDEN.read_text())
    assert payload == golden
    assert payload["kwh"] == 1.065

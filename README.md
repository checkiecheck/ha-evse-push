# ha-evse-push

Home Assistant custom integration die EV-laadsessies met MID-meterstanden naar
een configureerbaar webhook-endpoint pusht, conform het sessiecontract:

- **Alleen pushen bij definitief sessie-einde**: `EV Plug State → Disconnected`
  (stekker, niet stroom). Pauzes (StateID B↔C, zon-overschot) vallen binnen
  de sessie.
- **Idempotent**: uniek `session_id` per sessie; endpoint antwoordt 201 (nieuw)
  / 200 (al bekend). Retry gebruikt altijd dezelfde `session_id`.
- **Cumulatieve MID-standen**: `meter_start_wh` / `meter_end_wh` (Wh, int) plus
  `kwh` (3 decimalen). Meter is configureerbaar als entity (bv. HomeWizard
  HWE-KWH1, `state_class: total_increasing`, `device_class: energy`).
- **0-kWh-filter**: sessies zonder energie worden gedropt mét diagnostic-event,
  nooit silent.
- **Geen settle-window**: bij unplug wordt `homeassistant.update_entity` op de
  meter geforceerd; bij timeout telt de laatst bekende waarde met `stale: true`
  (fout ≤ ~0,007 kWh).
- **Durable outbox**: sessie wordt gepersisteerd bij start (het enige verplichte
  persist-moment); HA-restart herstelt open sessies (`incomplete: true` als de
  stekker al weg was).

## Setup (config flow)

1. Endpoint: URL, auth-header + token, timeout, retries.
2. EVSE-entities: `EV Plug State` en `StateID` (SmartEVSE v3 via MQTT).
3. Meter-entity: cumulatieve import-stand (auto-detectie op
   `device_class: energy` + `state_class: total_increasing`).
4. Meta: `evse_id` en `meter_serial` (auto uit device-info, fallback handmatig).

## Dev-loop

```bash
# L1 unit tests (geen HA nodig)
pip install -r requirements_test.txt
pytest tests/test_statemachine.py -v

# Alle tests
pytest tests/ -v

# Eén scenario reproduceren
pytest tests/test_statemachine.py::TestMachine::test_happy_path -v
```

## Payload

Zie `tests/golden/session_push.json` voor de exacte contractvorm. Optionele
velden: `stale` (bool), `incomplete` (bool), `meter_start_at`/`meter_end_at`,
`duration_s`.

Respons: 201 = nieuw, 200 = al bekend, 4xx = geen retry (structureel),
5xx/timeout = retry met exponentieel schema (1m, 5m, 15m).

## Status

Slice 1 (state machine + push + 0-kWh-filter) en de durable outbox zijn
uitgewerkt; L1-tests + payload-golden-file aanwezig. Volgende slices:
config flow-verfijning met auto-detectie, L2 restart-hersteltests, services.

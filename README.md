# ha-evse-push

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/hacs/integration)
[![Version](https://img.shields.io/github/v/release/checkiecheck/ha-evse-push)](https://github.com/checkiecheck/ha-evse-push/releases)
[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=checkiecheck&repository=ha-evse-push&category=integration)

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

## Installatie (HACS)

Klik op de HACS-button bovenaan deze pagina, of voeg handmatig toe als custom
repository: `https://github.com/checkiecheck/ha-evse-push` (categorie:
integration). Daarna "EVSE Push" installeren en Home Assistant herstarten.

## Setup (config flow)

1. Endpoint: URL, auth-header + token, timeout.
2. EVSE-entities: `EV Plug State` en `StateID` (SmartEVSE v3 via MQTT).
3. Meter-entity: cumulatieve import-stand (`device_class: energy`,
   `state_class: total_increasing`).
4. Meta: `evse_id` en `meter_serial` (auto uit device-info, fallback handmatig).

## Services

- `evse_push.test_webhook` — laatste sessie pushen, `dry_run: true` rendert alleen.
- `evse_push.resend_session` — wachtrij handmatig retryen (zelfde session_id).
- `evse_push.mark_delivered` — wachtrij afvinken na endpoint-onderhoud.

## Dev-loop

```bash
pip install -r requirements_test.txt
pytest tests/ -v                              # alle tests (CI doet dit ook)
pytest tests/test_statemachine.py -v          # alleen L1, geen HA nodig
pytest tests/test_statemachine.py::TestMachine::test_happy_path -v   # één scenario
```

Elke falende test is met één `pytest -k` lokaal te reproduceren.

## Payload

Zie `tests/golden/session_push.json` voor de exacte contractvorm. Optionele
velden: `stale` (bool), `incomplete` (bool), `duration_s`.

Endpoint-respons: 201 = nieuw, 200 = al bekend, 4xx = geen retry (structureel),
5xx/timeout = retry met exponentieel schema (1m, 5m, 15m).

## Status

Slice 1 + 2 gedekt: state machine, coordinator, durable outbox, pusher,
config flow, services, diagnostics, L1-tests + golden payload, CI. Open:
auto-detectie/ranking in config flow, L2 restart-hersteltests met
pytest-homeassistant-custom-component, multi-EVSE (hoofd/sub).

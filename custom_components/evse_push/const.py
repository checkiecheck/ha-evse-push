"""Constants for the EVSE Push integration."""

DOMAIN = "evse_push"

# Config fields
CONF_URL = "url"
CONF_AUTH_HEADER = "auth_header"
CONF_AUTH_TOKEN = "auth_token"
CONF_TIMEOUT = "timeout"
CONF_RETRIES = "retries"
CONF_EVSE_STATE_ENTITY = "evse_state_entity"      # EV Plug State (Connected/Disconnected)
CONF_EVSE_CHARGE_ENTITY = "evse_charge_entity"   # StateID (A..F, IEC 61851)
CONF_METER_ENTITY = "meter_entity"
CONF_METER_SERIAL = "meter_serial"
CONF_EVSE_ID = "evse_id"
CONF_TEMPLATE = "payload_template"
CONF_SETTLE_TIMEOUT = "settle_timeout"

DEFAULT_TIMEOUT = 10
DEFAULT_RETRIES = 3
DEFAULT_SETTLE_TIMEOUT = 5.0

# Default payload template (Jinja, placeholders zoals in de ESP32-webhookoplossing)
DEFAULT_TEMPLATE = """{
  "session_id": "{{ session_id }}",
  "evse_id": "{{ evse_id }}",
  "meter_serial": "{{ meter_serial }}",
  "started_at": "{{ started_at }}",
  "ended_at": "{{ ended_at }}",
  "meter_start_wh": {{ meter_start_wh }},
  "meter_end_wh": {{ meter_end_wh }},
  "kwh": {{ kwh }},
  "duration_s": {{ duration_s }}{% if stale %},
  "stale": true{% endif %}{% if incomplete %},
  "incomplete": true{% endif %}
}"""

# Payload keys
K_SESSION_ID = "session_id"
K_EVSE_ID = "evse_id"
K_METER_SERIAL = "meter_serial"
K_STARTED_AT = "started_at"
K_ENDED_AT = "ended_at"
K_METER_START_WH = "meter_start_wh"
K_METER_END_WH = "meter_end_wh"
K_KWH = "kwh"
K_DURATION_S = "duration_s"
K_STALE = "stale"
K_INCOMPLETE = "incomplete"

# EVSE states
PLUG_CONNECTED = "Connected"
PLUG_DISCONNECTED = "Disconnected"
STATEID_CHARGING = "C"
STATEID_PAUSED = "B"

# Retry schedule (seconds), exponential
RETRY_SCHEDULE = [60, 300, 900]

STORAGE_KEY = "evse_push"
STORAGE_VERSION = 1

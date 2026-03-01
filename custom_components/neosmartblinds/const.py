"""Constants for NeoSmartBlinds integration."""

DOMAIN = "neosmartblinds"

# ─── Config keys ────────────────────────────────────────────────────────────
CONF_HUB_ID = "hub_id"
CONF_PROTOCOL = "protocol"
CONF_BLIND_CODE = "blind_code"
CONF_CLOSE_TIME = "close_time"
CONF_MOTOR_CODE = "motor_code"
CONF_RAIL = "rail"
CONF_PERCENT_SUPPORT = "percent_support"
CONF_RETRIES = "retries"
CONF_BLINDS = "blinds"
CONF_SCENES = "scenes"
CONF_SCENE_ID = "scene_id"
CONF_SCENE_NAME = "scene_name"
CONF_CONTROL_MODE = "control_mode"
CONF_START_POSITION = "start_position"

# OAuth / cloud
CONF_ACCESS_TOKEN = "access_token"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_TOKEN_EXPIRY = "token_expiry"
CONF_CLIENT_ID = "client_id"
CONF_ACCOUNT_ID = "account_id"

# ─── Defaults ────────────────────────────────────────────────────────────────
DEFAULT_PROTOCOL = "tcp"
DEFAULT_PORT_TCP = 8839
DEFAULT_PORT_HTTP = 8838
DEFAULT_RETRIES = 3
DEFAULT_CLOSE_TIME = 30
DEFAULT_RAIL = 1
DEFAULT_PERCENT_SUPPORT = 0
DEFAULT_START_POSITION = 50

# ─── Control modes ───────────────────────────────────────────────────────────
CONTROL_MODE_LOCAL = "local"
CONTROL_MODE_CLOUD = "cloud"

PROTOCOL_TCP = "tcp"
PROTOCOL_HTTP = "http"

# ─── Platforms ───────────────────────────────────────────────────────────────
PLATFORMS = ["cover", "button"]

# ─── Services ────────────────────────────────────────────────────────────────
SERVICE_ACTIVATE_SCENE = "activate_scene"
SERVICE_SEND_COMMAND = "send_command"

ATTR_SCENE_ID = "scene_id"
ATTR_COMMAND = "command"
ATTR_BLIND_CODE = "blind_code"

# ─── Cloud API ───────────────────────────────────────────────────────────────
# NeoSmartBlinds cloud – these endpoints are based on observed traffic from
# the official app.  When OAuth 2.1 is publicly released by NeoSmartBlinds,
# update CLOUD_TOKEN_URL and CLOUD_AUTH_URL with the official values.
CLOUD_BASE_URL = "https://api.neosmartblinds.com"
CLOUD_TOKEN_URL = f"{CLOUD_BASE_URL}/oauth2/token"
CLOUD_AUTH_URL = f"{CLOUD_BASE_URL}/oauth2/authorize"
CLOUD_API_URL = f"{CLOUD_BASE_URL}/v1"

# OAuth 2.1 PKCE constants
OAUTH_REDIRECT_URI = "https://my.home-assistant.io/redirect/oauth"
# The NeoSmartBlinds app client_id (update when officially published):
OAUTH_CLIENT_ID = "neosmartblinds-homeassistant"

# Token refresh safety margin (seconds before expiry to refresh)
TOKEN_REFRESH_MARGIN = 300

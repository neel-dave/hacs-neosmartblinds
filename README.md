# NeoSmartBlinds — Home Assistant Integration (Local + Cloud OAuth 2.1)

A robust Home Assistant integration supporting **two control modes** in one integration:

| Mode | Transport | Auth | Internet required? | Latency |
|------|-----------|------|--------------------|---------|
| **Local** | TCP (port 8839) or HTTP | Hub ID | ❌ No | ~50–200ms |
| **Cloud** | HTTPS REST | OAuth 2.1 PKCE | ✅ Yes | ~300–800ms |

**Choose Local for day-to-day use.** Use Cloud mode for remote access or as a future-proof fallback when NeoSmartBlinds enforces OAuth 2.1 restrictions.

---

## Installation

### HACS (Recommended)

1. HACS → Integrations → ⋮ → **Custom repositories**
2. Add this repo URL, category = **Integration**
3. Install **NeoSmartBlinds (Local + Cloud OAuth 2.1)**
4. Restart Home Assistant

### Manual

Copy `custom_components/neosmartblinds/` into your HA `config/custom_components/` and restart.

---

## Setup

**Settings → Devices & Services → Add Integration → NeoSmartBlinds**

### Step 1 — Choose mode

- **Local Hub** — direct connection to your hub on the LAN (fastest, no internet)
- **Cloud** — OAuth 2.1 login via the NeoSmartBlinds website (auto-discovers everything)

---

### Local Mode Setup

You need:
- Hub's **static IP** (set via DHCP reservation in your router)
- **Hub ID** — 24-character string from the app (Menu → Controllers → your hub)
- **Blind codes** for each blind (`ID1.ID2-CH`, e.g. `021.230-04`)

**Protocol recommendation:** Use **TCP** (port 8839). It's a direct socket, faster and more reliable than HTTP.

**Add blinds** one at a time in the setup wizard. You can also add scenes by providing the scene name and scene ID from the app.

---

### Cloud Mode Setup (OAuth 2.1)

1. Select **Cloud** mode
2. You'll be redirected to the NeoSmartBlinds website to sign in and authorise Home Assistant
3. After approval, the integration automatically discovers your controllers, blinds and scenes — no manual configuration needed
4. **Tokens are automatically refreshed** before expiry and persisted in your HA config

> ⚠️ **Note on OAuth 2.1 endpoint URLs:** NeoSmartBlinds has indicated they will implement OAuth 2.1 but have not yet published official API documentation. The `CLOUD_TOKEN_URL`, `CLOUD_AUTH_URL`, and `OAUTH_CLIENT_ID` in `const.py` are placeholders. Once NeoSmartBlinds publishes their OAuth credentials, update those three constants — no other code changes are needed.

---

## Entities created

### Local mode (per blind you configure)

| Entity | Type | Description |
|--------|------|-------------|
| `cover.blind_name` | Cover | Open / Close / Stop / Position / Tilt |
| `button.blind_name_favourite_1` | Button | Move to Favourite position 1 |
| `button.blind_name_favourite_2` | Button | Move to Favourite position 2 |

For each scene you add:

| `button.scene_name` | Button | Activate this scene |

### Cloud mode (auto-discovered)

| Entity | Type | Description |
|--------|------|-------------|
| `cover.blind_name` | Cover | Open / Close / Stop / Set position (polled from cloud) |
| `button.blind_name_favourite_1` | Button | Fav 1 (motors that support it) |
| `button.blind_name_favourite_2` | Button | Fav 2 (motors that support it) |
| `button.scene_name` | Button | Each scene discovered from cloud |

---

## Services

### `neosmartblinds.activate_scene`

Works in both modes. In cloud mode this triggers the scene via the API.

```yaml
service: neosmartblinds.activate_scene
data:
  scene_id: "0001"
```

### `neosmartblinds.send_command`

**Local mode only.** Send any raw command directly to a blind.

```yaml
service: neosmartblinds.send_command
data:
  blind_code: "021.230-04"
  command: "gp"
```

**Command reference:**

| Command | Action |
|---------|--------|
| `up` | Open |
| `dn` | Close |
| `sp` | Stop |
| `gp` | Favourite 1 |
| `g2` | Favourite 2 |
| `mu` | Micro-up (tilt) |
| `md` | Micro-down (tilt) |
| `u2` | Bottom rail up (TDBU blinds) |
| `d2` | Bottom rail down (TDBU blinds) |
| `pd050` | Move to 50% position |

---

## Position control (`percent_support`, local mode only)

| Value | Behaviour |
|-------|-----------|
| `0` | No position. Use slider position `50` = Fav1, `51` = Fav2 |
| `1` | Hub sends `pdXXX` command; HA reports estimated position |
| `2` | Emulated — HA sends Up/Down then Stop after `close_time` × position% seconds |

---

## Top-Down/Bottom-Up (TDBU) blinds

Set `rail: 2` for the bottom rail blind. The tilt controls then send `u2`/`d2` instead of `mu`/`md`.

---

## Reliability tips

1. **Use TCP** — it bypasses HTTP overhead; commands reach the hub in one round-trip
2. **Set retries to 3–5** — each failed command is automatically retried with a small increasing delay
3. **Static IP** — DHCP reservations prevent the hub from changing its address
4. **Strong WiFi** for the hub — place it centrally, or use a wired connection if possible
5. **Avoid rapid commands** — the hub has limited throughput; use `parent_group` in yaml if you need to batch-control many blinds

---

## Updating for production OAuth 2.1

When NeoSmartBlinds officially releases their OAuth 2.1 credentials:

1. Open `custom_components/neosmartblinds/const.py`
2. Update these three lines:
   ```python
   CLOUD_TOKEN_URL = "https://auth.neosmartblinds.com/oauth2/token"   # real URL
   CLOUD_AUTH_URL  = "https://auth.neosmartblinds.com/oauth2/authorize" # real URL
   OAUTH_CLIENT_ID = "your-issued-client-id"                            # real client_id
   ```
3. Restart Home Assistant — existing cloud entries will re-authenticate automatically on next token refresh

---

## Architecture

```
neosmartblinds/
├── __init__.py         # Integration setup, token refresh, services
├── cloud_api.py        # OAuth 2.1 PKCE token management + cloud REST API
├── neo_hub.py          # Local TCP/HTTP hub communication with retry
├── config_flow.py      # UI config flow (local & cloud paths)
├── cover.py            # Cover entities (local: NeoLocalBlindCover,
│                       #                cloud: NeoCloudBlindCover)
├── button.py           # Scene & Fav buttons (local & cloud variants)
├── const.py            # All constants (update OAuth URLs here)
├── manifest.json
├── services.yaml
└── strings.json / translations/en.json
```

---

## Credits

- Original integration by [4n0nD3v3l0p3r](https://github.com/4n0nD3v3l0p3r/Home_Assistant_NeoSmartBlinds)
- Extended by [mtgeekman](https://github.com/mtgeekman/Home_Assistant_NeoSmartBlinds) and [MrToast99](https://github.com/MrToast99/neosmartblinds_ha)
- This version adds OAuth 2.1 PKCE cloud support, dual-mode architecture, reliable TCP retry, and UI config flow

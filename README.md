# Walt Disney World — Ride Wait Time Tracker

Self-hosted Walt Disney World ride wait-time dashboard, SQLite historical & weather tracker, and ntfy alert engine built with FastAPI and Carbon Design System.

## Quick Start (Docker Compose)

```bash
docker compose up -d --build
```

Open `http://localhost:8765` (or whatever port you set via `APP_PORT`).

---

## Recording All Rides in Watched Parks (`RECORD_ALL_PARK_RIDES`)

By default, wait-time history is only recorded to SQLite for rides currently in your **Tracked Rides** list.

Because the poller uses the park `/live` endpoints, you can enable **whole-park background recording** so every attraction across **all 4 Walt Disney World parks** (Magic Kingdom, EPCOT, Hollywood Studios, and Animal Kingdom) is polled and logged automatically—even for parks where you don't currently have a tracked ride. When you add a new ride mid-trip, its daily, 7-day, and 30-day charts are immediately populated instead of starting blank.

### How to Enable It

**Option 1 — In Portainer (Environment variables):**
1. Open your stack in Portainer → **Environment variables**.
2. Add:
   - Name: `RECORD_ALL_PARK_RIDES`
   - Value: `true`
3. Click **Update the stack** / **Pull and redeploy**.

**Option 2 — In `docker-compose.yml` or a `.env` file:**
Add to `.env` alongside `docker-compose.yml`:
```env
RECORD_ALL_PARK_RIDES=true
```
Or pass it directly when starting:
```bash
RECORD_ALL_PARK_RIDES=true docker compose up -d
```

**Option 3 — Running locally with `uvicorn`:**
```bash
RECORD_ALL_PARK_RIDES=true DATA_DIR=./data uvicorn app:app --host 0.0.0.0 --port 8000
```

> **Storage note:** SQLite runs in WAL mode with indefinite history retention (no automatic pruning). Logging all attractions across all 4 WDW parks at 1-minute intervals adds roughly ~18–25 MB per day (including indexes).

---

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `APP_PORT` | `8765` | Host port mapped to container port `8000` (Docker Compose) |
| `DATA_DIR` | `/app/data` | Directory storing `state.json` and `history.db` |
| `POLL_INTERVAL_SECONDS` | `60` | Seconds between live park polls |
| `WEATHER_INTERVAL_SECONDS` | `900` | Seconds between Open-Meteo WDW weather snapshots |
| `COOLDOWN_MINUTES` | `45` | Default minutes before re-alerting on the same ride |
| `NTFY_SERVER` | `https://ntfy.sh` | Default ntfy server URL |
| `NTFY_TOPIC` | *(empty)* | Default ntfy topic |
| `RECORD_ALL_PARK_RIDES` | `false` | Set `true` to record wait history for every attraction in watched parks |
| `APP_PASSWORD` | *(empty)* | Set a trip passcode to require login for all pages & APIs (30-day `HttpOnly` session cookie + 5-attempt/5-min rate limit). Leave empty to disable auth. |
| `COOKIE_SECURE` | `auto` | `auto` (sets `Secure` when behind HTTPS / `X-Forwarded-Proto: https`), `true`, or `false` |
| `ALLOW_PRIVATE_NTFY` | `false` | Set `true` only if you self-host ntfy on a private LAN IP (blocked by default for SSRF protection) |

---

## Exposing Publicly (Passcode Security)

Before exposing the tracker through a reverse proxy (Nginx Proxy Manager, Traefik, Caddy, or Cloudflare Tunnel):

1. Set **`APP_PASSWORD`** in Portainer's **Environment variables** (or `.env`) to a strong trip passcode and redeploy.
2. All pages and `/api/*` endpoints (including `/api/events`, `/api/state`, `/api/rides`, `/api/settings`) will require signing in at `/login`, storing a signed 30-day `HttpOnly` session cookie.
3. Rotating `APP_PASSWORD` automatically invalidates all previously issued session cookies. Failed logins are rate-limited to 5 attempts per 5 minutes per IP, and private/loopback `ntfyServer` URLs are blocked to prevent SSRF.

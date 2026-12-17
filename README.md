# Walt Disney World — Ride Wait Time Tracker (v2.0)

Self-hosted Walt Disney World ride wait-time dashboard, SQLite historical analytics & weather tracker, ntfy alert engine, and installable PWA built with FastAPI and Carbon Design System.

## What's New in v2.0

- **Real-Time Updates via SSE (`/api/events`)**: Instant push updates to all open browsers/phones as soon as each park poll completes, with synced countdowns and guarded offline fallback.
- **"Good Deal?" Context on Live Cards**: Inline today sparklines, recent 15–30 min trend arrows (`↓ 15m` / `↑ 10m`), and historical hour comparison badges (*"30% shorter than usual for 2 PM"*).
- **Park Pulse Tab**: Browse live wait times across all 4 WDW parks, see park average wait, current walk-ons (`≤ 15 min`), and currently `DOWN` rides, and add any attraction with 1 tap.
- **Trip Profiles / Park-Day Presets**: Save and switch sets of tracked rides + alert rules in one click (e.g., *Magic Kingdom Day*, *EPCOT Evening*).
- **"I'm In Line!" Queue Timer & Trip Recap**: Tap *I'm in line* when entering a queue and *Boarded!* when you load to log actual vs. posted wait times and view a daily/trip savings recap.
- **Showtimes, Parades & Fireworks Strip**: Collapsible bar displaying today's upcoming showtimes across watched parks.
- **Upgraded History & Analytics**:
  - **Date picker** across the full 90-day archive (with date-accurate stored operating hours)
  - **Typical Day overlay** (30-day or same-weekday average curve)
  - **Shaded `DOWN` (red) and `Rain / Storm` (blue) bands** + **Uptime % & outage count**
  - **Best Time to Ride Heatmap** (7-day × hour-of-day grid)
  - **CSV & JSON Export** for a single ride or all trip data
- **Alerts Feed Tab & QR Family Sharing**: Dedicated alert delivery log tab, cryptographically secure random ntfy topic generator, and scannable `ntfy://` QR code in Settings.
- **True PWA & In-Park UX**: Installable web app (`manifest.json` + service worker + offline last-known wait caching), tactile `−5` / `+5` threshold steppers, in-place card updates (no focus loss), Toast + Undo on ride removal, theme-matched charts, and read-only **Kiosk Mode** (`/?mode=kiosk`).
- **SQLite Performance & Hot Backup**: Covering indexes, `busy_timeout=5000`, and one-click consistent `.zip` backup (`/api/backup`) of `history.db` + `state.json`.
- **Vendored & Pinned Assets**: `@carbon/styles@1.118.0` and `@carbon/charts@1.27.27` are pinned and vendored into the Docker image for offline / park Wi-Fi resilience.

---

## Quick Start (Docker Compose)

```bash
docker compose up -d --build
```

Open `http://localhost:8765` (or `http://localhost:8765/?mode=kiosk` for full-screen Kiosk Mode).

---

## Recording All Rides in Watched Parks (`RECORD_ALL_PARK_RIDES`)

By default, the tracker only writes wait-time history to SQLite for rides currently in your **Tracked Rides** list.

Because the background poller already fetches the entire park's `/live` payload every minute, you can turn on **whole-park background recording** so every attraction in your watched parks is logged automatically. When you add a new ride mid-trip, its daily, 7-day, 30-day, and heatmap charts are populated immediately instead of starting blank.

### How to Enable It

**Option 1 — In `docker-compose.yml`:**

Edit `docker-compose.yml` and set `RECORD_ALL_PARK_RIDES=true`:

```yaml
    environment:
      - TZ=America/New_York
      - POLL_INTERVAL_SECONDS=60
      - COOLDOWN_MINUTES=45
      - NTFY_SERVER=https://ntfy.sh
      - RECORD_ALL_PARK_RIDES=true
```

Then recreate the container:

```bash
docker compose up -d
```

**Option 2 — Via a `.env` file or shell environment variable:**

```bash
RECORD_ALL_PARK_RIDES=true docker compose up -d
```

Or add to a `.env` file alongside `docker-compose.yml`:

```env
RECORD_ALL_PARK_RIDES=true
```

**Option 3 — Running locally with `uvicorn`:**

```bash
RECORD_ALL_PARK_RIDES=true DATA_DIR=./data uvicorn app:app --host 0.0.0.0 --port 8000
```

> **Storage note:** SQLite runs in WAL mode with a rolling 90-day retention window (`RETENTION_DAYS = 90`). Logging all attractions in watched parks adds roughly ~4–5 MB per day and stays fast with the covering indexes included in v2.0.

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

---

## Kiosk Mode & Backup

- **Kiosk Mode**: Visit `/?mode=kiosk` for a full-screen, read-only, large-format wait board suited for hotel iPads or wall displays.
- **Backup**: Visit Settings → **Download Backup (.zip)** or `GET /api/backup` to download a WAL-consistent snapshot of `history.db` and `state.json`.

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

Because the poller already fetches the entire `/live` payload for every watched park, you can enable **whole-park background recording** so every attraction in your watched parks is logged automatically. When you add a new ride mid-trip, its daily, 7-day, and 30-day charts are immediately populated instead of starting blank.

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

> **Storage note:** SQLite runs in WAL mode with a rolling 90-day retention window (`RETENTION_DAYS = 90`). Logging all attractions in watched parks adds roughly ~4–5 MB per day.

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

# Walt Disney World — Ride Wait Time Tracker

A self-hosted, single-container Walt Disney World ride wait-time dashboard, 90-day history & weather correlation tracker, and `ntfy` push-notification alerter built with **FastAPI**, **SQLite**, **IBM Carbon Design System**, and **Carbon Charts**.

---

## Features

### Live Tracker
- **All 4 Walt Disney World Parks:** Track any attraction from **EPCOT**, **Magic Kingdom**, **Animal Kingdom**, and **Hollywood Studios** via the [ThemeParks.wiki](https://www.themeparks.wiki) API.
- **Batched 60-Second Polling:** Polls `/v1/entity/{parkId}/live` once per active park every minute (keeping API usage minimal) and displays standby waits, Lightning Lane / Return Time status, Single Rider waits, and `OPERATING` / `DOWN` / `CLOSED` / `REFURBISHMENT` tags.
- **Per-Ride Wait Alerts:** Arm notifications per ride in **5-minute increments** (`5–300 min`) with configurable cooldowns to prevent spam.
- **Back-Online Alerts:** Automatically notifies you whenever a tracked ride transitions from `DOWN` to `OPERATING`, regardless of its wait time.

### History & Weather Correlation
- **Zero Extra Ride API Calls:** Records 1-minute snapshots into SQLite (`/app/data/history.db`) from the same background poll, strictly during park open hours (`Early Entry`, `Operating`, and `Extended Evening`), with automatic **90-day rolling retention**.
- **24-Hour Open-Hours & Weather Chart (`ComboChart`):** Plots Today or Yesterday's wait times alongside **15-minute** Walt Disney World weather from [Open-Meteo](https://open-meteo.com/) (temperature in °F and rain/storm periods), plus a **Weather Impact Summary** (*Avg Wait Dry*, *Avg Wait Rain/Storm*, *Temp Range*, and *DOWN During Rain*).
- **Last 7 Days:** Grouped bar chart of **Morning** (open–12 PM), **Afternoon** (12–5 PM), and **Evening** (5 PM–close) averages with weekday labels.
- **Last 30 Days:** Daily average wait time bar chart across open hours.

### Notifications & Themes (Settings Tab)
- **Trip-Scoped `ntfy` Alerts:** Configure any `ntfy` topic (with a one-click **Random** topic generator for sharing with a specific trip group), custom `ntfy` server URL, cooldown period, and a **Send test notification** button.
- **Global Pause Toggle:** Pause or resume all trip notifications between trips without losing any individual ride thresholds.
- **Themes & Mobile Mode:** Auto-switches light/dark mode (`prefers-color-scheme`) with 7 selectable desktop themes (*Classic Carbon*, *Park-Hopper Editorial*, *Taylor Swift × Disney*, *Grogu*, *Kawaii Disney*, *EPCOT: Future Blueprint*, *EPCOT: Monorail Coral*) and an **In-Park Pocket** mobile layout.

---

## Quick Start (Docker / Portainer)

### Option 1: Portainer Stack (Recommended)
1. In Portainer, go to **Stacks → Add stack** and select **Repository**.
2. Set:
   - **Repository URL:** `https://github.com/mzman88/Disney_RidesWaitTimeApp`
   - **Repository reference:** `refs/heads/main` (or `refs/heads/v2.0`)
   - **Compose path:** `docker-compose.yml`
3. Click **Deploy the stack**, then open `http://<docker-host-ip>:8765`.

### Option 2: Docker Compose CLI
```bash
git clone https://github.com/mzman88/Disney_RidesWaitTimeApp.git
cd Disney_RidesWaitTimeApp
docker compose up -d --build
```
Open `http://localhost:8765`.

### Option 3: Local Python (Development)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
DATA_DIR=./data uvicorn app:app --host 127.0.0.1 --port 8765
```

---

## Configuration (Environment Variables)

All settings can be configured in the UI (persisted in `/app/data/state.json`), and defaults can be overridden via environment variables in `docker-compose.yml`:

| Variable | Default | Description |
| --- | --- | --- |
| `APP_PORT` | `8765` | Host port mapped to container port `8000` |
| `TZ` | `America/New_York` | Container timezone |
| `DATA_DIR` | `/app/data` | Directory for `state.json` and `history.db` |
| `POLL_INTERVAL_SECONDS` | `60` | Live ride-data polling interval (seconds) |
| `WEATHER_INTERVAL_SECONDS` | `900` | Open-Meteo weather polling interval (seconds, open hours only) |
| `COOLDOWN_MINUTES` | `45` | Default minutes between repeat threshold alerts per ride |
| `NTFY_SERVER` | `https://ntfy.sh` | Default `ntfy` server URL |
| `NTFY_TOPIC` | `""` | Optional default `ntfy` topic |

---

## Project Structure

```text
.
├── app.py               # FastAPI server, background pollers, and ntfy alert engine
├── history_db.py        # SQLite schema, 90-day pruning, and weather/wait queries
├── index.html           # Carbon UI, Carbon Charts, and theme system
├── Dockerfile           # Python 3.12-slim container image
├── docker-compose.yml   # Portainer / Docker Compose stack definition
└── requirements.txt     # Python dependencies (fastapi, uvicorn, httpx)
```

---

## API Endpoints

- `GET /` — Serves the web dashboard
- `GET /api/state` — Current settings, tracked rides, and latest live data
- `PUT /api/settings` — Update `ntfy` and notification settings
- `POST /api/test-alert` — Send a test `ntfy` notification
- `GET /api/parks/{park_id}/rides` — List attractions for a WDW park
- `POST /api/rides` — Add a ride to the tracker
- `PATCH /api/rides/{ride_id}` — Update a ride's alert toggle or 5-min threshold
- `DELETE /api/rides/{ride_id}` — Remove a ride from the tracker
- `POST /api/refresh` — Trigger an immediate poll
- `GET /api/history/{ride_id}?day=today|yesterday` — Daily, 7-day, 30-day, and weather correlation data

---

## Attribution

- Live theme park wait times, ride statuses, and operating hours: **Powered by [ThemeParks.wiki](https://www.themeparks.wiki)**
- Weather data: **[Open-Meteo](https://open-meteo.com/)**

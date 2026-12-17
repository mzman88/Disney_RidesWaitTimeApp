import asyncio
import csv
import io
import json
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from history_db import (
    PARK_TZ,
    any_ride_open,
    cancel_queue_timer,
    clear_alert_log,
    create_backup_zip_bytes,
    delete_ride_log,
    finish_queue_timer,
    get_active_timers,
    get_live_ride_insights,
    get_ride_logs_summary,
    init_db,
    prune_old_history,
    query_alert_log,
    query_export_rows,
    query_ride_history,
    query_ride_logs,
    record_alert_log,
    record_samples,
    record_weather,
    start_queue_timer,
)

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
VENDOR_DIR = STATIC_DIR / "vendor"

API_BASE = "https://api.themeparks.wiki/v1/entity"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
WDW_LAT = 28.3852
WDW_LON = -81.5639
WEATHER_INTERVAL_SECONDS = int(os.getenv("WEATHER_INTERVAL_SECONDS", "900"))
DATA_DIR = Path(os.getenv("DATA_DIR", "/app/data"))
STATE_FILE = DATA_DIR / "state.json"
HISTORY_DB = DATA_DIR / "history.db"
POLL_INTERVAL_SECONDS = int(os.getenv("POLL_INTERVAL_SECONDS", "60"))
RECORD_ALL_PARK_RIDES = os.getenv("RECORD_ALL_PARK_RIDES", "false").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)

CARBON_STYLES_VERSION = "1.118.0"
CARBON_CHARTS_VERSION = "1.27.27"

VENDOR_ASSETS: dict[str, tuple[str, str]] = {
    "carbon-styles.min.css": (
        f"https://cdn.jsdelivr.net/npm/@carbon/styles@{CARBON_STYLES_VERSION}/css/styles.min.css",
        "text/css",
    ),
    "carbon-charts.min.css": (
        f"https://cdn.jsdelivr.net/npm/@carbon/charts@{CARBON_CHARTS_VERSION}/dist/styles.min.css",
        "text/css",
    ),
    "carbon-charts.umd.js": (
        f"https://cdn.jsdelivr.net/npm/@carbon/charts@{CARBON_CHARTS_VERSION}/dist/umd/bundle.umd.js",
        "application/javascript",
    ),
}

PARKS = {
    "47f90d2c-e191-4239-a466-5892ef59a88b": "EPCOT",
    "75ea578a-adc8-4116-a54d-dccb60765ef9": "Magic Kingdom",
    "1c84a229-8862-4648-9c71-378ddd2c7693": "Animal Kingdom",
    "288747d1-8b4f-4a64-867e-ea7c9b27bad8": "Hollywood Studios",
}

DEFAULT_STATE: dict[str, Any] = {
    "settings": {
        "notificationsEnabled": True,
        "ntfyServer": os.getenv("NTFY_SERVER", "https://ntfy.sh"),
        "ntfyTopic": os.getenv("NTFY_TOPIC", ""),
        "cooldownMinutes": int(os.getenv("COOLDOWN_MINUTES", "45")),
    },
    "trackedRides": [
        {
            "id": "e3549451-b284-453d-9c31-e3b1207abd79",
            "name": "Guardians of the Galaxy: Cosmic Rewind",
            "parkId": "47f90d2c-e191-4239-a466-5892ef59a88b",
            "alertEnabled": False,
            "thresholdMinutes": 45,
            "lastAlertedAt": None,
            "wasBelowThreshold": False,
            "lastStatus": None,
        }
    ],
    "profiles": [],
}


class SettingsUpdate(BaseModel):
    notificationsEnabled: bool = True
    ntfyServer: str = Field(default="https://ntfy.sh", max_length=200)
    ntfyTopic: str = Field(default="", max_length=120)
    cooldownMinutes: int = Field(default=45, ge=1, le=1440)


class RideCreate(BaseModel):
    id: str
    name: str
    parkId: str
    alertEnabled: bool = False
    thresholdMinutes: int = Field(default=45, ge=1, le=300)


class RideUpdate(BaseModel):
    alertEnabled: bool | None = None
    thresholdMinutes: int | None = Field(default=None, ge=1, le=300)


class ProfileRide(BaseModel):
    id: str
    name: str
    parkId: str
    alertEnabled: bool = False
    thresholdMinutes: int = Field(default=45, ge=1, le=300)


class ProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    rides: list[ProfileRide] | None = None


class ProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    useCurrentRides: bool = False
    rides: list[ProfileRide] | None = None


state_lock = asyncio.Lock()
poll_lock = asyncio.Lock()
http_client: httpx.AsyncClient | None = None
park_rides_cache: dict[str, list[dict[str, Any]]] = {}
live_data_by_id: dict[str, dict[str, Any]] = {}
live_park_by_id: dict[str, str] = {}
live_insights_by_id: dict[str, dict[str, Any]] = {}
shows_by_park: dict[str, list[dict[str, Any]]] = {}
last_poll_at: str | None = None
last_poll_error: str | None = None
last_history_recorded_at: datetime | None = None
last_weather_recorded_at: datetime | None = None
last_pruned_at: datetime | None = None
app_state: dict[str, Any] = {}
sse_subscribers: set[asyncio.Queue[str]] = set()


def load_state() -> dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if STATE_FILE.exists():
        try:
            with STATE_FILE.open("r", encoding="utf-8") as f:
                loaded = json.load(f)
            settings = {**DEFAULT_STATE["settings"], **loaded.get("settings", {})}
            rides = loaded.get("trackedRides", DEFAULT_STATE["trackedRides"])
            profiles = loaded.get("profiles", [])
            if not isinstance(profiles, list):
                profiles = []
            return {"settings": settings, "trackedRides": rides, "profiles": profiles}
        except Exception:
            pass
    return json.loads(json.dumps(DEFAULT_STATE))


def _write_state_text(serialized: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp_file = STATE_FILE.with_suffix(".tmp")
    tmp_file.write_text(serialized, encoding="utf-8")
    tmp_file.replace(STATE_FILE)


def save_state() -> None:
    _write_state_text(json.dumps(app_state, indent=2))


async def save_state_async() -> None:
    serialized = json.dumps(app_state, indent=2)
    await asyncio.to_thread(_write_state_text, serialized)


def get_http_client() -> httpx.AsyncClient:
    if http_client is None:
        raise RuntimeError("HTTP client is not initialized")
    return http_client


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _extract_park_shows(park_id: str, live_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract SHOW entities with today's showtimes from a park's live payload."""
    park_name = PARKS.get(park_id, "Walt Disney World")
    shows: list[dict[str, Any]] = []
    for item in live_items:
        if item.get("entityType") != "SHOW":
            continue
        raw_showtimes = item.get("showtimes") or []
        if not raw_showtimes:
            continue
        times: list[dict[str, Any]] = []
        for st in raw_showtimes:
            start = st.get("startTime")
            if not start:
                continue
            times.append(
                {
                    "startTime": start,
                    "endTime": st.get("endTime"),
                    "type": st.get("type") or "Performance Time",
                }
            )
        if not times:
            continue
        times.sort(key=lambda t: t["startTime"])
        shows.append(
            {
                "id": item.get("id"),
                "name": item.get("name") or "Show",
                "parkId": park_id,
                "parkName": park_name,
                "status": item.get("status") or "OPERATING",
                "showtimes": times,
            }
        )
    shows.sort(key=lambda s: (s["showtimes"][0]["startTime"], s["name"]))
    return shows


def _collect_watched_shows(watched_parks: set[str]) -> list[dict[str, Any]]:
    now_local = datetime.now(PARK_TZ)
    upcoming: list[dict[str, Any]] = []
    for park_id in sorted(watched_parks):
        for show in shows_by_park.get(park_id, []):
            future_times = []
            for st in show["showtimes"]:
                try:
                    dt = datetime.fromisoformat(st["startTime"])
                    if dt >= now_local.replace(second=0, microsecond=0):
                        future_times.append(st)
                except ValueError:
                    continue
            upcoming.append(
                {
                    **show,
                    "upcomingShowtimes": future_times,
                    "nextShowtime": future_times[0]["startTime"] if future_times else None,
                }
            )
    # Sort upcoming shows first by next showtime, then finished shows at end
    upcoming.sort(
        key=lambda s: (
            0 if s["nextShowtime"] else 1,
            s["nextShowtime"] or "9999",
            s["name"],
        )
    )
    return upcoming


async def send_ntfy_notification(
    server: str,
    topic: str,
    title: str,
    message: str,
    tags: str = "roller_coaster",
    priority: int = 3,
) -> None:
    clean_server = server.strip().rstrip("/") or "https://ntfy.sh"
    clean_topic = topic.strip().lstrip("/")
    if not clean_topic:
        raise ValueError("ntfy topic is empty")

    payload = {
        "topic": clean_topic,
        "title": title,
        "message": message,
        "tags": [t.strip() for t in tags.split(",") if t.strip()],
        "priority": priority,
    }
    resp = await get_http_client().post(clean_server, json=payload, timeout=10.0)
    resp.raise_for_status()


def cooldown_elapsed(last_alerted_iso: str | None, cooldown_minutes: int) -> bool:
    if not last_alerted_iso:
        return True
    try:
        last_dt = datetime.fromisoformat(last_alerted_iso)
        elapsed = (datetime.now(timezone.utc) - last_dt).total_seconds()
        return elapsed >= cooldown_minutes * 60
    except Exception:
        return True


def collect_pending_alerts() -> tuple[list[dict[str, Any]], bool]:
    """Evaluate tracked rides against live data under state_lock; return pending alerts and whether state changed."""
    settings = app_state["settings"]
    notifications_enabled = bool(settings.get("notificationsEnabled", True))
    topic = (settings.get("ntfyTopic") or "").strip()
    server = (settings.get("ntfyServer") or "https://ntfy.sh").strip()
    cooldown_minutes = int(settings.get("cooldownMinutes", 45))

    state_changed = False
    notifications_to_send: list[dict[str, Any]] = []

    for ride in app_state["trackedRides"]:
        live = live_data_by_id.get(ride["id"])
        if not live:
            continue

        status = live.get("status")
        wait_time = live.get("queue", {}).get("STANDBY", {}).get("waitTime")
        park_name = PARKS.get(ride["parkId"], "Walt Disney World")
        ride_name = live.get("name") or ride["name"]

        prev_status = ride.get("lastStatus")
        if isinstance(status, str) and status != prev_status:
            if (
                notifications_enabled
                and prev_status == "DOWN"
                and status == "OPERATING"
                and topic
            ):
                wait_note = (
                    f" (current wait: {int(wait_time)} min)"
                    if isinstance(wait_time, (int, float))
                    else ""
                )
                notifications_to_send.append(
                    {
                        "ride": None,
                        "rideId": ride["id"],
                        "rideName": ride_name,
                        "parkName": park_name,
                        "alertType": "back_online",
                        "server": server,
                        "topic": topic,
                        "title": f"{ride_name} is back online!",
                        "body": f"{ride_name} at {park_name} is now OPERATING{wait_note}.",
                        "tags": "white_check_mark,roller_coaster",
                    }
                )
            ride["lastStatus"] = status
            state_changed = True

        is_operating = status == "OPERATING" and isinstance(wait_time, (int, float))
        threshold = int(ride.get("thresholdMinutes", 45))

        if not is_operating:
            if ride.get("wasBelowThreshold"):
                ride["wasBelowThreshold"] = False
                state_changed = True
            continue

        is_below = wait_time <= threshold
        was_below = bool(ride.get("wasBelowThreshold", False))

        if not is_below:
            if was_below:
                ride["wasBelowThreshold"] = False
                state_changed = True
            continue

        # Ride is operating and at or below threshold
        if notifications_enabled and ride.get("alertEnabled") and topic:
            if (not was_below) or cooldown_elapsed(ride.get("lastAlertedAt"), cooldown_minutes):
                title = f"{ride_name}: {int(wait_time)} min wait"
                body = (
                    f"{ride_name} at {park_name} is now {int(wait_time)} min "
                    f"(target ≤ {threshold} min)."
                )
                notifications_to_send.append(
                    {
                        "ride": ride,
                        "rideId": ride["id"],
                        "rideName": ride_name,
                        "parkName": park_name,
                        "alertType": "threshold",
                        "server": server,
                        "topic": topic,
                        "title": title,
                        "body": body,
                        "tags": "roller_coaster",
                    }
                )

        if not was_below:
            ride["wasBelowThreshold"] = True
            state_changed = True

    return notifications_to_send, state_changed


async def dispatch_alerts(
    notifications_to_send: list[dict[str, Any]],
    state_changed: bool,
) -> None:
    """Send pending ntfy notifications outside state_lock, log results to SQLite, and persist state."""
    if notifications_to_send:
        results = await asyncio.gather(
            *[
                send_ntfy_notification(
                    item["server"],
                    item["topic"],
                    item["title"],
                    item["body"],
                    tags=item["tags"],
                )
                for item in notifications_to_send
            ],
            return_exceptions=True,
        )
        now_utc = datetime.now(timezone.utc)
        now_iso = now_utc.isoformat()
        async with state_lock:
            for item, result in zip(notifications_to_send, results):
                if isinstance(result, Exception):
                    print(f"[ntfy] Failed to send alert: {result}")
                    await asyncio.to_thread(
                        record_alert_log,
                        HISTORY_DB,
                        ride_id=item["rideId"],
                        ride_name=item["rideName"],
                        park_name=item["parkName"],
                        alert_type=item["alertType"],
                        title=item["title"],
                        message=item["body"],
                        status="failed",
                        error=str(result),
                        created_at_utc=now_utc,
                    )
                else:
                    if item["ride"] is not None:
                        item["ride"]["lastAlertedAt"] = now_iso
                        state_changed = True
                    await asyncio.to_thread(
                        record_alert_log,
                        HISTORY_DB,
                        ride_id=item["rideId"],
                        ride_name=item["rideName"],
                        park_name=item["parkName"],
                        alert_type=item["alertType"],
                        title=item["title"],
                        message=item["body"],
                        status="sent",
                        error=None,
                        created_at_utc=now_utc,
                    )
            if state_changed:
                await save_state_async()
    elif state_changed:
        async with state_lock:
            await save_state_async()


def classify_weather_code(code: int | None, precip_in: float | None) -> tuple[str, bool]:
    has_precip = isinstance(precip_in, (int, float)) and precip_in > 0
    if code is not None:
        if code >= 95:
            return "Storm", True
        if (51 <= code <= 67) or (80 <= code <= 82):
            return "Rain", True
        if code in (71, 73, 75, 77, 85, 86):
            return "Ice / Snow", True
    if has_precip:
        return "Rain", True
    if code is not None and code >= 2:
        return "Cloudy", False
    return "Clear", False


async def fetch_and_record_weather(now_utc: datetime) -> None:
    try:
        params = {
            "latitude": WDW_LAT,
            "longitude": WDW_LON,
            "current": "temperature_2m,precipitation,weather_code",
            "temperature_unit": "fahrenheit",
            "precipitation_unit": "inch",
            "timezone": "America/New_York",
        }
        resp = await get_http_client().get(OPEN_METEO_URL, params=params, timeout=10.0)
        resp.raise_for_status()
        current = resp.json().get("current") or {}

        temp_f = current.get("temperature_2m")
        precip_in = current.get("precipitation")
        weather_code = current.get("weather_code")
        condition, is_rain = classify_weather_code(weather_code, precip_in)
        await asyncio.to_thread(
            record_weather,
            HISTORY_DB,
            temp_f=temp_f,
            precip_in=precip_in,
            weather_code=weather_code,
            condition=condition,
            is_rain=is_rain,
            recorded_at_utc=now_utc,
        )
    except Exception as exc:
        print(f"[weather] Failed to fetch Open-Meteo weather: {exc}")


async def _fetch_single_park_live(park_id: str) -> tuple[str, list[dict[str, Any]]]:
    client = get_http_client()
    resp = await client.get(f"{API_BASE}/{park_id}/live")
    resp.raise_for_status()
    payload = resp.json()
    return park_id, payload.get("liveData", [])


async def refresh_live_insights(now_utc: datetime | None = None) -> None:
    global live_insights_by_id
    async with state_lock:
        rides_snapshot = list(app_state["trackedRides"])
        live_snapshot = dict(live_data_by_id)
    try:
        insights = await asyncio.to_thread(
            get_live_ride_insights, HISTORY_DB, rides_snapshot, live_snapshot, now_utc
        )
        live_insights_by_id = insights
    except Exception as exc:
        print(f"[insights] Failed to compute ride insights: {exc}")


async def build_state_payload() -> dict[str, Any]:
    async with state_lock:
        tracked = list(app_state["trackedRides"])
        settings = dict(app_state["settings"])
        profiles = list(app_state.get("profiles", []))
        watched_parks = {r["parkId"] for r in tracked}

        rides_with_live = []
        for ride in tracked:
            rides_with_live.append(
                {
                    **ride,
                    "parkName": PARKS.get(ride["parkId"], "Walt Disney World"),
                    "live": live_data_by_id.get(ride["id"]),
                    "insights": live_insights_by_id.get(ride["id"]),
                }
            )

    active_timers, ride_logs_summary = await asyncio.gather(
        asyncio.to_thread(get_active_timers, HISTORY_DB),
        asyncio.to_thread(get_ride_logs_summary, HISTORY_DB),
    )

    shows = _collect_watched_shows(watched_parks)

    return {
        "settings": settings,
        "trackedRides": rides_with_live,
        "profiles": profiles,
        "activeTimers": active_timers,
        "rideLogsSummary": ride_logs_summary,
        "shows": shows,
        "recordAllParkRides": RECORD_ALL_PARK_RIDES,
        "lastPollAt": last_poll_at,
        "lastPollError": last_poll_error,
        "pollIntervalSeconds": POLL_INTERVAL_SECONDS,
        "serverNow": utc_now_iso(),
    }


async def broadcast_sse(event_name: str = "state") -> None:
    if not sse_subscribers:
        return
    try:
        payload = await build_state_payload()
        frame = f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"
    except Exception as exc:
        print(f"[sse] Failed to build broadcast payload: {exc}")
        return

    dead: list[asyncio.Queue[str]] = []
    for queue in list(sse_subscribers):
        try:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait(frame)
        except Exception:
            dead.append(queue)
    for q in dead:
        sse_subscribers.discard(q)


async def poll_all_parks() -> None:
    global last_poll_at, last_poll_error, last_history_recorded_at, last_pruned_at, last_weather_recorded_at

    async with poll_lock:
        async with state_lock:
            unique_parks = sorted({r["parkId"] for r in app_state["trackedRides"]})

        if not unique_parks:
            last_poll_at = utc_now_iso()
            last_poll_error = None
            await broadcast_sse("state")
            return

        results = await asyncio.gather(
            *[_fetch_single_park_live(park_id) for park_id in unique_parks],
            return_exceptions=True,
        )

        succeeded_parks = 0
        park_errors: list[str] = []

        for park_id, result in zip(unique_parks, results):
            if isinstance(result, Exception):
                park_name = PARKS.get(park_id, park_id)
                park_errors.append(f"{park_name}: {result}")
                continue
            _, live_items = result
            succeeded_parks += 1
            for item in live_items:
                item_id = item.get("id")
                if item_id:
                    live_data_by_id[item_id] = item
                    live_park_by_id[item_id] = park_id
            shows_by_park[park_id] = _extract_park_shows(park_id, live_items)

        if succeeded_parks == 0:
            last_poll_error = "; ".join(park_errors) or "All park polls failed"
            await broadcast_sse("state")
            return

        last_poll_at = utc_now_iso()
        last_poll_error = "; ".join(park_errors) if park_errors else None

        now_utc = datetime.now(timezone.utc)
        async with state_lock:
            notifications_to_send, state_changed = collect_pending_alerts()
            rides_snapshot = list(app_state["trackedRides"])
            live_snapshot = dict(live_data_by_id)
            park_map_snapshot = dict(live_park_by_id)

        await dispatch_alerts(notifications_to_send, state_changed)

        if (
            last_history_recorded_at is None
            or (now_utc - last_history_recorded_at).total_seconds() >= 55
        ):
            await asyncio.to_thread(
                record_samples,
                HISTORY_DB,
                rides_snapshot,
                live_snapshot,
                now_utc,
                RECORD_ALL_PARK_RIDES,
                park_map_snapshot,
            )
            last_history_recorded_at = now_utc

        if (
            last_pruned_at is None
            or (now_utc - last_pruned_at).total_seconds() >= 3600
        ):
            await asyncio.to_thread(prune_old_history, HISTORY_DB)
            last_pruned_at = now_utc

        is_open = any_ride_open(
            rides_snapshot,
            live_snapshot,
            now_utc,
            check_all_live=RECORD_ALL_PARK_RIDES,
        )
        if is_open and (
            last_weather_recorded_at is None
            or (now_utc - last_weather_recorded_at).total_seconds() >= WEATHER_INTERVAL_SECONDS
        ):
            await fetch_and_record_weather(now_utc)
            last_weather_recorded_at = now_utc

        await refresh_live_insights(now_utc)
        await broadcast_sse("state")


async def background_poller() -> None:
    while True:
        await poll_all_parks()
        await asyncio.sleep(POLL_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global app_state, http_client, last_pruned_at
    app_state = load_state()
    save_state()
    init_db(HISTORY_DB)
    prune_old_history(HISTORY_DB)
    last_pruned_at = datetime.now(timezone.utc)
    http_client = httpx.AsyncClient(timeout=15.0)
    task = asyncio.create_task(background_poller())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        if http_client is not None:
            await http_client.aclose()
            http_client = None


class SelectiveGZipMiddleware:
    """Apply GZip compression while bypassing SSE streams and already-compressed ZIP backups."""

    def __init__(self, app_asgi: Any, minimum_size: int = 1000) -> None:
        self.app_asgi = app_asgi
        self.gzip_app = GZipMiddleware(app_asgi, minimum_size=minimum_size)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") == "http":
            path = scope.get("path", "")
            if path == "/api/events" or path == "/api/backup":
                await self.app_asgi(scope, receive, send)
                return
        await self.gzip_app(scope, receive, send)


app = FastAPI(title="WDW Ride Wait Time Tracker", version="2.0.0", lifespan=lifespan)
app.add_middleware(SelectiveGZipMiddleware, minimum_size=1000)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
async def serve_index() -> FileResponse:
    return FileResponse(BASE_DIR / "index.html")


@app.get("/manifest.json")
async def serve_manifest() -> FileResponse:
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")


@app.get("/sw.js")
async def serve_sw() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "sw.js",
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )


@app.get("/vendor/{asset_name}")
async def serve_vendor_asset(asset_name: str) -> Response:
    spec = VENDOR_ASSETS.get(asset_name)
    if not spec:
        raise HTTPException(status_code=404, detail="Unknown vendor asset")
    cdn_url, media_type = spec
    local_file = VENDOR_DIR / asset_name
    if local_file.exists():
        return FileResponse(
            local_file,
            media_type=media_type,
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )
    return RedirectResponse(url=cdn_url, status_code=302)


@app.get("/api/state")
async def get_state() -> dict[str, Any]:
    return await build_state_payload()


@app.get("/api/events")
async def sse_events(request: Request) -> StreamingResponse:
    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=4)
    sse_subscribers.add(queue)

    async def event_stream():
        try:
            initial = await build_state_payload()
            yield f"event: state\ndata: {json.dumps(initial)}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    frame = await asyncio.wait_for(queue.get(), timeout=25.0)
                    yield frame
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            sse_subscribers.discard(queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.put("/api/settings")
async def update_settings(payload: SettingsUpdate) -> dict[str, Any]:
    async with state_lock:
        app_state["settings"] = {
            "notificationsEnabled": payload.notificationsEnabled,
            "ntfyServer": payload.ntfyServer.strip() or "https://ntfy.sh",
            "ntfyTopic": payload.ntfyTopic.strip(),
            "cooldownMinutes": payload.cooldownMinutes,
        }
        await save_state_async()
        settings = dict(app_state["settings"])
    await broadcast_sse("state")
    return {"settings": settings}


@app.post("/api/test-alert")
async def send_test_alert() -> dict[str, str]:
    async with state_lock:
        server = app_state["settings"].get("ntfyServer", "https://ntfy.sh")
        topic = (app_state["settings"].get("ntfyTopic") or "").strip()

    if not topic:
        raise HTTPException(status_code=400, detail="Please enter an ntfy topic first.")

    title = "WDW Wait Tracker Test"
    message = "Notifications are working for this trip!"
    try:
        await send_ntfy_notification(
            server=server,
            topic=topic,
            title=title,
            message=message,
            tags="white_check_mark,roller_coaster",
        )
        await asyncio.to_thread(
            record_alert_log,
            HISTORY_DB,
            ride_id=None,
            ride_name="Test Notification",
            park_name="Walt Disney World",
            alert_type="test",
            title=title,
            message=message,
            status="sent",
            error=None,
        )
        await broadcast_sse("state")
    except Exception as exc:
        await asyncio.to_thread(
            record_alert_log,
            HISTORY_DB,
            ride_id=None,
            ride_name="Test Notification",
            park_name="Walt Disney World",
            alert_type="test",
            title=title,
            message=message,
            status="failed",
            error=str(exc),
        )
        await broadcast_sse("state")
        raise HTTPException(status_code=502, detail=f"Failed to send ntfy alert: {exc}")

    return {"status": "sent"}


@app.get("/api/parks/{park_id}/rides")
async def get_park_rides(park_id: str) -> dict[str, Any]:
    if park_id not in PARKS:
        raise HTTPException(status_code=404, detail="Unknown park ID")

    if park_id not in park_rides_cache:
        resp = await get_http_client().get(f"{API_BASE}/{park_id}/children")
        resp.raise_for_status()
        data = resp.json()
        rides = [
            {"id": item["id"], "name": item["name"], "parkId": park_id}
            for item in data.get("children", [])
            if item.get("entityType") == "ATTRACTION"
        ]
        rides.sort(key=lambda r: r["name"])
        park_rides_cache[park_id] = rides

    return {"parkId": park_id, "parkName": PARKS[park_id], "rides": park_rides_cache[park_id]}


@app.get("/api/parks/{park_id}/pulse")
async def get_park_pulse(park_id: str) -> dict[str, Any]:
    if park_id not in PARKS:
        raise HTTPException(status_code=404, detail="Unknown park ID")

    # Use already-polled live data for this park, or fetch live on demand if not yet cached
    park_items = [
        item
        for rid, item in live_data_by_id.items()
        if live_park_by_id.get(rid) == park_id
    ]
    if not park_items:
        try:
            _, live_items = await _fetch_single_park_live(park_id)
            for item in live_items:
                item_id = item.get("id")
                if item_id:
                    live_data_by_id[item_id] = item
                    live_park_by_id[item_id] = park_id
            shows_by_park[park_id] = _extract_park_shows(park_id, live_items)
            park_items = live_items
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Failed to load park live data: {exc}")

    async with state_lock:
        tracked_ids = {r["id"] for r in app_state["trackedRides"]}

    attractions: list[dict[str, Any]] = []
    waits: list[int] = []
    operating_count = 0
    down_count = 0
    closed_count = 0

    for item in park_items:
        if item.get("entityType") != "ATTRACTION":
            continue
        status = item.get("status") or "UNKNOWN"
        wait_raw = item.get("queue", {}).get("STANDBY", {}).get("waitTime")
        wait_min = int(wait_raw) if isinstance(wait_raw, (int, float)) else None
        if status == "OPERATING":
            operating_count += 1
            if wait_min is not None:
                waits.append(wait_min)
        elif status == "DOWN":
            down_count += 1
        else:
            closed_count += 1

        attractions.append(
            {
                "id": item.get("id"),
                "name": item.get("name") or "Attraction",
                "parkId": park_id,
                "parkName": PARKS[park_id],
                "status": status,
                "waitMinutes": wait_min,
                "singleRiderWait": item.get("queue", {}).get("SINGLE_RIDER", {}).get("waitTime"),
                "tracked": item.get("id") in tracked_ids,
                "lastUpdated": item.get("lastUpdated"),
            }
        )

    walk_ons = sorted(
        [a for a in attractions if a["status"] == "OPERATING" and a["waitMinutes"] is not None and a["waitMinutes"] <= 15],
        key=lambda a: (a["waitMinutes"], a["name"]),
    )
    down_rides = sorted(
        [a for a in attractions if a["status"] == "DOWN"],
        key=lambda a: a["name"],
    )
    attractions.sort(
        key=lambda a: (
            0 if a["status"] == "OPERATING" and a["waitMinutes"] is not None else (1 if a["status"] == "OPERATING" else (2 if a["status"] == "DOWN" else 3)),
            a["waitMinutes"] if a["waitMinutes"] is not None else 9999,
            a["name"],
        )
    )

    avg_wait = round(sum(waits) / len(waits), 1) if waits else None
    return {
        "parkId": park_id,
        "parkName": PARKS[park_id],
        "avgWait": avg_wait,
        "operatingCount": operating_count,
        "downCount": down_count,
        "closedCount": closed_count,
        "walkOns": walk_ons,
        "downRides": down_rides,
        "allRides": attractions,
        "shows": _collect_watched_shows({park_id}),
        "lastPollAt": last_poll_at,
    }


@app.get("/api/shows")
async def get_shows(park_id: str | None = None) -> dict[str, Any]:
    if park_id:
        if park_id not in PARKS:
            raise HTTPException(status_code=404, detail="Unknown park ID")
        if park_id not in shows_by_park:
            try:
                _, live_items = await _fetch_single_park_live(park_id)
                shows_by_park[park_id] = _extract_park_shows(park_id, live_items)
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"Failed to load shows: {exc}")
        return {"shows": _collect_watched_shows({park_id})}

    async with state_lock:
        watched_parks = {r["parkId"] for r in app_state["trackedRides"]}
    return {"shows": _collect_watched_shows(watched_parks)}


@app.post("/api/rides")
async def add_ride(payload: RideCreate) -> dict[str, Any]:
    if payload.parkId not in PARKS:
        raise HTTPException(status_code=400, detail="Unsupported park ID")

    snapped = max(5, min(300, round(payload.thresholdMinutes / 5) * 5))
    new_ride = {
        "id": payload.id,
        "name": payload.name,
        "parkId": payload.parkId,
        "alertEnabled": payload.alertEnabled,
        "thresholdMinutes": snapped,
        "lastAlertedAt": None,
        "wasBelowThreshold": False,
        "lastStatus": None,
    }

    async with state_lock:
        if any(r["id"] == payload.id for r in app_state["trackedRides"]):
            raise HTTPException(status_code=409, detail="Ride is already tracked")

        app_state["trackedRides"].append(new_ride)
        await save_state_async()

    if payload.id not in live_data_by_id:
        await poll_all_parks()
    else:
        async with state_lock:
            live_snapshot = dict(live_data_by_id)
        if payload.id in live_snapshot:
            await asyncio.to_thread(record_samples, HISTORY_DB, [new_ride], live_snapshot)
        await refresh_live_insights()
        await broadcast_sse("state")
    return await build_state_payload()


@app.patch("/api/rides/{ride_id}")
async def update_ride(ride_id: str, payload: RideUpdate) -> dict[str, Any]:
    updated_ride = None
    async with state_lock:
        for ride in app_state["trackedRides"]:
            if ride["id"] == ride_id:
                if payload.alertEnabled is not None:
                    ride["alertEnabled"] = payload.alertEnabled
                if payload.thresholdMinutes is not None:
                    snapped = max(5, min(300, round(payload.thresholdMinutes / 5) * 5))
                    ride["thresholdMinutes"] = snapped
                    ride["wasBelowThreshold"] = False
                await save_state_async()
                updated_ride = dict(ride)
                break
    if updated_ride is None:
        raise HTTPException(status_code=404, detail="Tracked ride not found")
    await broadcast_sse("state")
    return {"ride": updated_ride}


@app.delete("/api/rides/{ride_id}")
async def delete_ride(ride_id: str) -> dict[str, Any]:
    async with state_lock:
        before = len(app_state["trackedRides"])
        app_state["trackedRides"] = [r for r in app_state["trackedRides"] if r["id"] != ride_id]
        if len(app_state["trackedRides"]) == before:
            raise HTTPException(status_code=404, detail="Tracked ride not found")
        await save_state_async()
    await broadcast_sse("state")
    return await build_state_payload()


# ---------------------------------------------------------------------------
# Trip Profiles / Park-Day Presets
# ---------------------------------------------------------------------------

def _snapshot_profile_rides(rides: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "id": r["id"],
            "name": r["name"],
            "parkId": r["parkId"],
            "alertEnabled": bool(r.get("alertEnabled", False)),
            "thresholdMinutes": int(r.get("thresholdMinutes", 45)),
        }
        for r in rides
    ]


@app.get("/api/profiles")
async def list_profiles() -> dict[str, Any]:
    async with state_lock:
        return {"profiles": list(app_state.get("profiles", []))}


@app.post("/api/profiles")
async def create_profile(payload: ProfileCreate) -> dict[str, Any]:
    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Profile name is required")

    async with state_lock:
        if payload.rides is not None:
            rides_list = [r.model_dump() for r in payload.rides]
        else:
            rides_list = _snapshot_profile_rides(app_state["trackedRides"])

        profile = {
            "id": f"prof-{secrets.token_hex(4)}",
            "name": clean_name,
            "rides": rides_list,
            "updatedAt": utc_now_iso(),
        }
        app_state.setdefault("profiles", []).append(profile)
        await save_state_async()

    await broadcast_sse("state")
    return {"profile": profile, "state": await build_state_payload()}


@app.put("/api/profiles/{profile_id}")
async def update_profile(profile_id: str, payload: ProfileUpdate) -> dict[str, Any]:
    updated = None
    async with state_lock:
        for prof in app_state.get("profiles", []):
            if prof["id"] == profile_id:
                if payload.name is not None and payload.name.strip():
                    prof["name"] = payload.name.strip()
                if payload.useCurrentRides:
                    prof["rides"] = _snapshot_profile_rides(app_state["trackedRides"])
                elif payload.rides is not None:
                    prof["rides"] = [r.model_dump() for r in payload.rides]
                prof["updatedAt"] = utc_now_iso()
                updated = dict(prof)
                await save_state_async()
                break
    if updated is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    await broadcast_sse("state")
    return {"profile": updated, "state": await build_state_payload()}


@app.post("/api/profiles/{profile_id}/apply")
async def apply_profile(profile_id: str) -> dict[str, Any]:
    needs_poll = False
    async with state_lock:
        prof = next(
            (p for p in app_state.get("profiles", []) if p["id"] == profile_id),
            None,
        )
        if not prof:
            raise HTTPException(status_code=404, detail="Profile not found")

        existing_by_id = {r["id"]: r for r in app_state["trackedRides"]}
        new_tracked: list[dict[str, Any]] = []
        for pr in prof.get("rides", []):
            prev = existing_by_id.get(pr["id"]) or {}
            new_tracked.append(
                {
                    "id": pr["id"],
                    "name": pr["name"],
                    "parkId": pr["parkId"],
                    "alertEnabled": bool(pr.get("alertEnabled", False)),
                    "thresholdMinutes": max(5, min(300, round(int(pr.get("thresholdMinutes", 45)) / 5) * 5)),
                    "lastAlertedAt": prev.get("lastAlertedAt"),
                    "wasBelowThreshold": False,
                    "lastStatus": prev.get("lastStatus"),
                }
            )
            if pr["id"] not in live_data_by_id:
                needs_poll = True

        app_state["trackedRides"] = new_tracked
        await save_state_async()

    if needs_poll:
        await poll_all_parks()
    else:
        await refresh_live_insights()
        await broadcast_sse("state")
    return await build_state_payload()


@app.delete("/api/profiles/{profile_id}")
async def delete_profile(profile_id: str) -> dict[str, Any]:
    async with state_lock:
        profiles = app_state.get("profiles", [])
        before = len(profiles)
        app_state["profiles"] = [p for p in profiles if p["id"] != profile_id]
        if len(app_state["profiles"]) == before:
            raise HTTPException(status_code=404, detail="Profile not found")
        await save_state_async()
    await broadcast_sse("state")
    return await build_state_payload()


# ---------------------------------------------------------------------------
# Alerts Feed / Log
# ---------------------------------------------------------------------------

@app.get("/api/alerts")
async def get_alerts(limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
    alerts = await asyncio.to_thread(query_alert_log, HISTORY_DB, limit)
    return {"alerts": alerts}


@app.delete("/api/alerts")
async def clear_alerts() -> dict[str, Any]:
    deleted = await asyncio.to_thread(clear_alert_log, HISTORY_DB)
    await broadcast_sse("state")
    return {"deleted": deleted}


# ---------------------------------------------------------------------------
# "I'm In Line!" Queue Timers & Trip Recap Logs
# ---------------------------------------------------------------------------

@app.post("/api/timers/{ride_id}/start")
async def start_timer(ride_id: str) -> dict[str, Any]:
    async with state_lock:
        ride = next((r for r in app_state["trackedRides"] if r["id"] == ride_id), None)
        live = live_data_by_id.get(ride_id) or {}
        if not ride and not live:
            raise HTTPException(status_code=404, detail="Ride not found")
        ride_name = live.get("name") or (ride["name"] if ride else "Attraction")
        park_id = (ride["parkId"] if ride else live_park_by_id.get(ride_id)) or ""
        park_name = PARKS.get(park_id, "Walt Disney World")
        wait_raw = live.get("queue", {}).get("STANDBY", {}).get("waitTime")
        posted_wait = int(wait_raw) if isinstance(wait_raw, (int, float)) else None

    timer = await asyncio.to_thread(
        start_queue_timer,
        HISTORY_DB,
        ride_id=ride_id,
        ride_name=ride_name,
        park_id=park_id,
        park_name=park_name,
        posted_wait_minutes=posted_wait,
    )
    await broadcast_sse("state")
    return {"timer": timer, "state": await build_state_payload()}


@app.post("/api/timers/{ride_id}/finish")
async def finish_timer(ride_id: str) -> dict[str, Any]:
    log_entry = await asyncio.to_thread(finish_queue_timer, HISTORY_DB, ride_id)
    if not log_entry:
        raise HTTPException(status_code=404, detail="No active timer for this ride")
    await broadcast_sse("state")
    return {"log": log_entry, "state": await build_state_payload()}


@app.post("/api/timers/{ride_id}/cancel")
async def cancel_timer(ride_id: str) -> dict[str, Any]:
    cancelled = await asyncio.to_thread(cancel_queue_timer, HISTORY_DB, ride_id)
    if not cancelled:
        raise HTTPException(status_code=404, detail="No active timer for this ride")
    await broadcast_sse("state")
    return {"cancelled": True, "state": await build_state_payload()}


@app.get("/api/ride-logs")
async def list_ride_logs() -> dict[str, Any]:
    summary = await asyncio.to_thread(get_ride_logs_summary, HISTORY_DB)
    logs = await asyncio.to_thread(query_ride_logs, HISTORY_DB, 200)
    return {"summary": summary, "logs": logs}


@app.delete("/api/ride-logs/{log_id}")
async def remove_ride_log(log_id: int) -> dict[str, Any]:
    deleted = await asyncio.to_thread(delete_ride_log, HISTORY_DB, log_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Ride log not found")
    await broadcast_sse("state")
    return {"deleted": True, "state": await build_state_payload()}


# ---------------------------------------------------------------------------
# Refresh, History, Export & Backup
# ---------------------------------------------------------------------------

@app.post("/api/refresh")
async def refresh_now() -> dict[str, Any]:
    await poll_all_parks()
    return await build_state_payload()


@app.get("/api/history/{ride_id}")
async def get_ride_history(
    ride_id: str,
    day: str = Query(default="today", pattern="^(today|yesterday)$"),
    date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
) -> dict[str, Any]:
    async with state_lock:
        ride = next((r for r in app_state["trackedRides"] if r["id"] == ride_id), None)
        live = live_data_by_id.get(ride_id) or {}
        if not ride and not live:
            raise HTTPException(status_code=404, detail="Ride not found")
        ride_name = live.get("name") or (ride["name"] if ride else ride_id)
        park_id = (ride["parkId"] if ride else live_park_by_id.get(ride_id)) or ""

    history = await asyncio.to_thread(
        query_ride_history,
        HISTORY_DB,
        ride_id,
        day=day,
        target_date_override=date,
        poll_interval_seconds=POLL_INTERVAL_SECONDS,
        weather_interval_seconds=WEATHER_INTERVAL_SECONDS,
    )
    history["rideName"] = ride_name
    history["parkName"] = PARKS.get(park_id, "Walt Disney World")

    # Use date-specific stored operatingHours; only fall back to live operatingHours for today
    stored_hours = history.pop("storedOperatingHours", None)
    if stored_hours is not None:
        history["operatingHours"] = stored_hours
    elif history.get("isToday"):
        history["operatingHours"] = live.get("operatingHours") or []
    else:
        history["operatingHours"] = []

    return history


@app.get("/api/export")
async def export_history(
    format: str = Query(default="csv", pattern="^(csv|json)$"),
    scope: str = Query(default="ride", pattern="^(ride|all)$"),
    ride_id: str | None = None,
) -> Response:
    if scope == "ride" and not ride_id:
        raise HTTPException(status_code=400, detail="ride_id is required when scope=ride")

    async with state_lock:
        ride_name_map = {r["id"]: r["name"] for r in app_state["trackedRides"]}
        for rid, item in live_data_by_id.items():
            if item.get("name"):
                ride_name_map[rid] = item["name"]

    rows = await asyncio.to_thread(
        query_export_rows,
        HISTORY_DB,
        ride_id if scope == "ride" else None,
        ride_name_map,
        PARKS,
    )

    stamp = datetime.now(PARK_TZ).strftime("%Y%m%d")
    slug = "all-rides"
    if scope == "ride" and ride_id:
        raw_name = ride_name_map.get(ride_id, ride_id)
        slug = "".join(c.lower() if c.isalnum() else "-" for c in raw_name).strip("-")[:40] or "ride"

    if format == "json":
        body = json.dumps({"exportedAt": utc_now_iso(), "count": len(rows), "rows": rows}, indent=2)
        return Response(
            content=body,
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="wdw-history-{slug}-{stamp}.json"'},
        )

    fieldnames = [
        "recorded_at",
        "local_date",
        "local_hour",
        "park_name",
        "ride_name",
        "status",
        "wait_minutes",
        "operating_type",
        "temp_f",
        "precip_in",
        "weather_condition",
        "is_rain",
        "ride_id",
        "park_id",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)

    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="wdw-history-{slug}-{stamp}.csv"'},
    )


@app.get("/api/backup")
async def download_backup() -> Response:
    async with state_lock:
        await save_state_async()
    zip_bytes = await asyncio.to_thread(create_backup_zip_bytes, HISTORY_DB, STATE_FILE)
    stamp = datetime.now(PARK_TZ).strftime("%Y%m%d-%H%M")
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="wdw-tracker-backup-{stamp}.zip"'},
    )

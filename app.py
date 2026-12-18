import asyncio
import json
import os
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
    any_ride_open,
    init_db,
    prune_old_history,
    query_ride_history,
    record_samples,
    record_weather,
)

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
VENDOR_DIR = STATIC_DIR / "vendor"

API_BASE = "https://api.themeparks.wiki/v1/entity"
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


state_lock = asyncio.Lock()
poll_lock = asyncio.Lock()
http_client: httpx.AsyncClient | None = None
park_rides_cache: dict[str, list[dict[str, Any]]] = {}
live_data_by_id: dict[str, dict[str, Any]] = {}
live_park_by_id: dict[str, str] = {}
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
            return {"settings": settings, "trackedRides": rides}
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


def collect_pending_alerts() -> tuple[
    list[tuple[dict[str, Any] | None, str, str, str, str, str]], bool
]:
    """Evaluate tracked rides against live data under state_lock; return pending alerts and whether state changed."""
    settings = app_state["settings"]
    notifications_enabled = bool(settings.get("notificationsEnabled", True))
    topic = (settings.get("ntfyTopic") or "").strip()
    server = (settings.get("ntfyServer") or "https://ntfy.sh").strip()
    cooldown_minutes = int(settings.get("cooldownMinutes", 45))

    state_changed = False
    notifications_to_send: list[tuple[dict[str, Any] | None, str, str, str, str, str]] = []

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
                    (
                        None,
                        server,
                        topic,
                        f"{ride_name} is back online!",
                        f"{ride_name} at {park_name} is now OPERATING{wait_note}.",
                        "white_check_mark,roller_coaster",
                    )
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
                    (ride, server, topic, title, body, "roller_coaster")
                )

        if not was_below:
            ride["wasBelowThreshold"] = True
            state_changed = True

    return notifications_to_send, state_changed


async def dispatch_alerts(
    notifications_to_send: list[tuple[dict[str, Any] | None, str, str, str, str, str]],
    state_changed: bool,
) -> None:
    """Send pending ntfy notifications outside state_lock, then persist any state updates."""
    if notifications_to_send:
        results = await asyncio.gather(
            *[
                send_ntfy_notification(server_url, topic_name, title, body, tags=tags)
                for _, server_url, topic_name, title, body, tags in notifications_to_send
            ],
            return_exceptions=True,
        )
        now_iso = utc_now_iso()
        async with state_lock:
            for (alerted_ride, *_), result in zip(notifications_to_send, results):
                if isinstance(result, Exception):
                    print(f"[ntfy] Failed to send alert: {result}")
                elif alerted_ride is not None:
                    alerted_ride["lastAlertedAt"] = now_iso
                    state_changed = True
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


async def build_state_payload() -> dict[str, Any]:
    async with state_lock:
        rides_with_live = []
        for ride in app_state["trackedRides"]:
            rides_with_live.append(
                {
                    **ride,
                    "parkName": PARKS.get(ride["parkId"], "Walt Disney World"),
                    "live": live_data_by_id.get(ride["id"]),
                }
            )
        return {
            "settings": dict(app_state["settings"]),
            "trackedRides": rides_with_live,
            "recordAllParkRides": RECORD_ALL_PARK_RIDES,
            "lastPollAt": last_poll_at,
            "lastPollError": last_poll_error,
            "pollIntervalSeconds": POLL_INTERVAL_SECONDS,
        }


async def broadcast_sse() -> None:
    if not sse_subscribers:
        return
    try:
        payload = await build_state_payload()
        frame = f"event: state\ndata: {json.dumps(payload)}\n\n"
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


async def _fetch_park_live(park_id: str) -> list[dict[str, Any]]:
    resp = await get_http_client().get(f"{API_BASE}/{park_id}/live")
    resp.raise_for_status()
    return resp.json().get("liveData", [])


async def poll_all_parks() -> None:
    global last_poll_at, last_poll_error, last_history_recorded_at, last_pruned_at, last_weather_recorded_at

    async with poll_lock:
        async with state_lock:
            unique_parks = sorted({r["parkId"] for r in app_state["trackedRides"]})

        if not unique_parks:
            last_poll_at = utc_now_iso()
            last_poll_error = None
            await broadcast_sse()
            return

        try:
            results = await asyncio.gather(
                *[_fetch_park_live(park_id) for park_id in unique_parks],
                return_exceptions=True,
            )

            succeeded_parks = 0
            park_errors: list[str] = []
            for park_id, result in zip(unique_parks, results):
                if isinstance(result, Exception):
                    park_name = PARKS.get(park_id, park_id)
                    park_errors.append(f"{park_name}: {result}")
                    continue
                succeeded_parks += 1
                for item in result:
                    item_id = item.get("id")
                    if item_id:
                        live_data_by_id[item_id] = item
                        live_park_by_id[item_id] = park_id

            if succeeded_parks == 0:
                last_poll_error = "; ".join(park_errors) or "All park polls failed"
                await broadcast_sse()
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

            await broadcast_sse()
        except Exception as exc:
            last_poll_error = str(exc)
            await broadcast_sse()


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
    """Apply GZip compression while bypassing SSE streams so events flush immediately."""

    def __init__(self, app: Any, minimum_size: int = 1000) -> None:
        self.app = app
        self.gzip_app = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") == "http" and scope.get("path") == "/api/events":
            await self.app(scope, receive, send)
            return
        await self.gzip_app(scope, receive, send)


app = FastAPI(title="WDW Ride Wait Time Tracker", lifespan=lifespan)
app.add_middleware(SelectiveGZipMiddleware, minimum_size=1000)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
async def serve_index() -> FileResponse:
    return FileResponse(BASE_DIR / "index.html")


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
        idle_ticks = 0
        try:
            initial = await build_state_payload()
            yield f"event: state\ndata: {json.dumps(initial)}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    frame = await asyncio.wait_for(queue.get(), timeout=5.0)
                    idle_ticks = 0
                    if await request.is_disconnected():
                        break
                    yield frame
                except asyncio.TimeoutError:
                    idle_ticks += 1
                    if idle_ticks >= 3:
                        idle_ticks = 0
                        yield ": keepalive\n\n"
        except (asyncio.CancelledError, ConnectionResetError, BrokenPipeError):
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
    await broadcast_sse()
    return {"settings": settings}


@app.post("/api/test-alert")
async def send_test_alert() -> dict[str, str]:
    async with state_lock:
        server = app_state["settings"].get("ntfyServer", "https://ntfy.sh")
        topic = (app_state["settings"].get("ntfyTopic") or "").strip()

    if not topic:
        raise HTTPException(status_code=400, detail="Please enter an ntfy topic first.")

    try:
        await send_ntfy_notification(
            server=server,
            topic=topic,
            title="WDW Wait Tracker Test",
            message="Notifications are working for this trip!",
            tags="white_check_mark,roller_coaster",
        )
    except Exception as exc:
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


@app.post("/api/rides")
async def add_ride(payload: RideCreate) -> dict[str, Any]:
    if payload.parkId not in PARKS:
        raise HTTPException(status_code=400, detail="Unsupported park ID")

    new_ride = {
        "id": payload.id,
        "name": payload.name,
        "parkId": payload.parkId,
        "alertEnabled": payload.alertEnabled,
        "thresholdMinutes": payload.thresholdMinutes,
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
        await broadcast_sse()
    return await get_state()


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
    await broadcast_sse()
    return {"ride": updated_ride}


@app.delete("/api/rides/{ride_id}")
async def delete_ride(ride_id: str) -> dict[str, Any]:
    async with state_lock:
        before = len(app_state["trackedRides"])
        app_state["trackedRides"] = [r for r in app_state["trackedRides"] if r["id"] != ride_id]
        if len(app_state["trackedRides"]) == before:
            raise HTTPException(status_code=404, detail="Tracked ride not found")
        await save_state_async()
    await broadcast_sse()
    return await get_state()


@app.post("/api/refresh")
async def refresh_now() -> dict[str, Any]:
    await poll_all_parks()
    return await get_state()


@app.get("/api/history/{ride_id}")
async def get_ride_history(
    ride_id: str,
    day: str = Query(default="today", pattern="^(today|yesterday)$"),
) -> dict[str, Any]:
    async with state_lock:
        ride = next((r for r in app_state["trackedRides"] if r["id"] == ride_id), None)
        if not ride:
            raise HTTPException(status_code=404, detail="Tracked ride not found")
        live = live_data_by_id.get(ride_id) or {}

    history = await asyncio.to_thread(
        query_ride_history,
        HISTORY_DB,
        ride_id,
        day=day,
        poll_interval_seconds=POLL_INTERVAL_SECONDS,
    )
    history["rideName"] = live.get("name") or ride["name"]
    history["parkName"] = PARKS.get(ride["parkId"], "Walt Disney World")
    stored_hours = history.pop("storedOperatingHours", None)
    if stored_hours is not None:
        history["operatingHours"] = stored_hours
    elif day == "today":
        history["operatingHours"] = live.get("operatingHours") or []
    else:
        history["operatingHours"] = []
    return history

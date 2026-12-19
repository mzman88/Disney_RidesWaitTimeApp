import asyncio
import csv
import hashlib
import hmac
import io
import ipaddress
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from history_db import (
    PARK_TZ,
    any_ride_open,
    cancel_queue_timer,
    create_backup_zip_bytes,
    delete_ride_log,
    detect_operating_type,
    finish_queue_timer,
    get_active_timers,
    get_ride_logs_summary,
    init_db,
    prune_old_history,
    query_export_rows,
    query_ride_history,
    query_ride_logs,
    record_samples,
    record_weather,
    start_queue_timer,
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
SESSION_SECRET_FILE = DATA_DIR / ".session_secret"
POLL_INTERVAL_SECONDS = int(os.getenv("POLL_INTERVAL_SECONDS", "60"))
RECORD_ALL_PARK_RIDES = os.getenv("RECORD_ALL_PARK_RIDES", "false").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
APP_PASSWORD = os.getenv("APP_PASSWORD", "").strip()
COOKIE_SECURE_MODE = os.getenv("COOKIE_SECURE", "auto").strip().lower()
ALLOW_PRIVATE_NTFY = os.getenv("ALLOW_PRIVATE_NTFY", "false").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
SESSION_COOKIE_NAME = "wdw_session"
SESSION_MAX_AGE_SECONDS = 30 * 24 * 60 * 60
LOGIN_RATE_LIMIT_MAX = 5
LOGIN_RATE_LIMIT_WINDOW_SECONDS = 300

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


class LoginPayload(BaseModel):
    password: str = Field(min_length=1, max_length=200)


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
session_secret_key: bytes = b""
login_failures_by_ip: dict[str, list[float]] = {}


def load_or_create_session_secret() -> bytes:
    env_secret = os.getenv("SESSION_SECRET", "").strip()
    if env_secret:
        base_secret = env_secret.encode("utf-8")
    else:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if SESSION_SECRET_FILE.exists():
            raw = SESSION_SECRET_FILE.read_text(encoding="utf-8").strip()
            if raw:
                base_secret = raw.encode("utf-8")
            else:
                raw = secrets.token_hex(32)
                SESSION_SECRET_FILE.write_text(raw, encoding="utf-8")
                base_secret = raw.encode("utf-8")
        else:
            raw = secrets.token_hex(32)
            SESSION_SECRET_FILE.write_text(raw, encoding="utf-8")
            try:
                os.chmod(SESSION_SECRET_FILE, 0o600)
            except OSError:
                pass
            base_secret = raw.encode("utf-8")
    # Bind signing key to current APP_PASSWORD so rotating APP_PASSWORD invalidates old cookies
    return hashlib.sha256(base_secret + b":" + APP_PASSWORD.encode("utf-8")).digest()


def create_session_token() -> str:
    exp = int(time.time()) + SESSION_MAX_AGE_SECONDS
    nonce = secrets.token_hex(16)
    payload = f"{exp}.{nonce}".encode("utf-8")
    sig = hmac.new(session_secret_key, payload, hashlib.sha256).hexdigest()
    return f"{exp}.{nonce}.{sig}"


def verify_session_token(token: str | None) -> bool:
    if not APP_PASSWORD:
        return True
    if not token or not session_secret_key:
        return False
    parts = token.split(".")
    if len(parts) != 3:
        return False
    exp_str, nonce, sig = parts
    try:
        exp = int(exp_str)
    except ValueError:
        return False
    if exp < int(time.time()) or len(nonce) < 16:
        return False
    expected = hmac.new(
        session_secret_key, f"{exp_str}.{nonce}".encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(sig, expected)


def _extract_cookie_from_scope(scope: dict[str, Any], name: str) -> str | None:
    for raw_k, raw_v in scope.get("headers") or []:
        if raw_k.lower() == b"cookie":
            cookie_str = raw_v.decode("latin-1", errors="ignore")
            for pair in cookie_str.split(";"):
                if "=" in pair:
                    k, v = pair.split("=", 1)
                    if k.strip() == name:
                        return v.strip()
    return None


def _get_client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _is_https_request(request: Request) -> bool:
    if COOKIE_SECURE_MODE == "true":
        return True
    if COOKIE_SECURE_MODE == "false":
        return False
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return proto == "https" or request.url.scheme == "https"


def _check_login_rate_limit(client_ip: str) -> int | None:
    """Return retry-after seconds if client_ip is rate-limited, else None."""
    now = time.monotonic()
    cutoff = now - LOGIN_RATE_LIMIT_WINDOW_SECONDS
    recent = [t for t in login_failures_by_ip.get(client_ip, []) if t >= cutoff]
    if recent:
        login_failures_by_ip[client_ip] = recent
    else:
        login_failures_by_ip.pop(client_ip, None)
    if len(recent) >= LOGIN_RATE_LIMIT_MAX:
        retry_after = int(max(1, LOGIN_RATE_LIMIT_WINDOW_SECONDS - (now - recent[0])))
        return retry_after
    return None


def _record_login_failure(client_ip: str) -> None:
    now = time.monotonic()
    cutoff = now - LOGIN_RATE_LIMIT_WINDOW_SECONDS
    recent = [t for t in login_failures_by_ip.get(client_ip, []) if t >= cutoff]
    recent.append(now)
    login_failures_by_ip[client_ip] = recent


def validate_ntfy_server(server: str) -> str:
    clean = (server or "").strip().rstrip("/") or "https://ntfy.sh"
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("ntfy server must be a valid http:// or https:// URL")
    host = parsed.hostname.lower()
    if not ALLOW_PRIVATE_NTFY:
        if host in ("localhost", "localhost.localdomain"):
            raise ValueError("Private/local ntfy server URLs are blocked")
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise ValueError("Private/local ntfy server IPs are blocked")
        except ValueError as exc:
            if "blocked" in str(exc):
                raise
    return clean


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
    clean_server = validate_ntfy_server(server)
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


WALK_ON_THRESHOLD_MINUTES = 15


def build_walk_ons_snapshot(
    live_map: dict[str, dict[str, Any]],
    park_map: dict[str, str],
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Return current walk-on rides (<= 15 min) strictly during park open hours."""
    now_local = (now_utc or datetime.now(timezone.utc)).astimezone(PARK_TZ)

    items_by_park: dict[str, list[dict[str, Any]]] = {pid: [] for pid in PARKS}
    for rid, item in live_map.items():
        if item.get("entityType") != "ATTRACTION":
            continue
        pid = park_map.get(rid) or item.get("parkId")
        if pid in items_by_park:
            items_by_park[pid].append(item)

    parks_status: dict[str, dict[str, Any]] = {}
    walk_on_rides: list[dict[str, Any]] = []

    for pid, park_name in PARKS.items():
        park_items = items_by_park[pid]
        has_data = len(park_items) > 0
        if not has_data:
            parks_status[pid] = {
                "parkId": pid,
                "parkName": park_name,
                "hasData": False,
                "isOpen": False,
            }
            continue

        any_with_hours = any(bool(it.get("operatingHours")) for it in park_items)
        if any_with_hours:
            park_is_open = any(
                bool(it.get("operatingHours")) and detect_operating_type(it, now_local) is not None
                for it in park_items
            )
        else:
            park_is_open = any(
                it.get("status") == "OPERATING"
                and isinstance(((it.get("queue") or {}).get("STANDBY") or {}).get("waitTime"), (int, float))
                for it in park_items
            )

        parks_status[pid] = {
            "parkId": pid,
            "parkName": park_name,
            "hasData": True,
            "isOpen": park_is_open,
        }

        if not park_is_open:
            continue

        for item in park_items:
            if item.get("status") != "OPERATING":
                continue
            if detect_operating_type(item, now_local) is None:
                continue
            queues = item.get("queue") or {}
            standby_q = queues.get("STANDBY") or {}
            single_q = queues.get("SINGLE_RIDER") or {}
            wait_raw = standby_q.get("waitTime")
            if not isinstance(wait_raw, (int, float)):
                continue
            wait_min = int(wait_raw)
            if 0 <= wait_min <= WALK_ON_THRESHOLD_MINUTES:
                walk_on_rides.append(
                    {
                        "id": item.get("id"),
                        "name": item.get("name") or "Attraction",
                        "parkId": pid,
                        "parkName": park_name,
                        "waitMinutes": wait_min,
                        "singleRiderWait": single_q.get("waitTime"),
                        "lastUpdated": item.get("lastUpdated"),
                    }
                )

    walk_on_rides.sort(key=lambda r: (r["waitMinutes"], r["parkName"], r["name"]))
    return {
        "thresholdMinutes": WALK_ON_THRESHOLD_MINUTES,
        "parks": parks_status,
        "rides": walk_on_rides,
    }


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
        settings = dict(app_state["settings"])
        live_snapshot = dict(live_data_by_id)
        park_map_snapshot = dict(live_park_by_id)

    active_timers, ride_logs_summary = await asyncio.gather(
        asyncio.to_thread(get_active_timers, HISTORY_DB),
        asyncio.to_thread(get_ride_logs_summary, HISTORY_DB),
    )

    walk_ons = build_walk_ons_snapshot(live_snapshot, park_map_snapshot)

    return {
        "settings": settings,
        "trackedRides": rides_with_live,
        "activeTimers": active_timers,
        "rideLogsSummary": ride_logs_summary,
        "walkOns": walk_ons,
        "recordAllParkRides": RECORD_ALL_PARK_RIDES,
        "authEnabled": bool(APP_PASSWORD),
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
            unique_parks = (
                sorted(PARKS.keys())
                if RECORD_ALL_PARK_RIDES
                else sorted({r["parkId"] for r in app_state["trackedRides"]})
            )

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
    global app_state, http_client, last_pruned_at, session_secret_key
    app_state = load_state()
    save_state()
    session_secret_key = load_or_create_session_secret()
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


PUBLIC_PATH_EXACT = {"/login", "/api/login", "/api/logout", "/api/auth/status"}
PUBLIC_PATH_PREFIXES = ("/static/", "/vendor/")


class AuthAndSecurityHeadersMiddleware:
    """Enforce passcode session auth when APP_PASSWORD is set and attach security headers."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")

        async def send_with_headers(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers") or [])
                headers.extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"x-frame-options", b"DENY"),
                        (b"referrer-policy", b"same-origin"),
                    ]
                )
                message = {**message, "headers": headers}
            await send(message)

        if APP_PASSWORD and path not in PUBLIC_PATH_EXACT and not path.startswith(PUBLIC_PATH_PREFIXES):
            token = _extract_cookie_from_scope(scope, SESSION_COOKIE_NAME)
            if not verify_session_token(token):
                if path.startswith("/api/"):
                    resp = JSONResponse({"detail": "Authentication required"}, status_code=401)
                else:
                    resp = RedirectResponse(url="/login", status_code=302)
                await resp(scope, receive, send_with_headers)
                return

        await self.app(scope, receive, send_with_headers)


class SelectiveGZipMiddleware:
    """Apply GZip compression while bypassing SSE streams so events flush immediately."""

    def __init__(self, app: Any, minimum_size: int = 1000) -> None:
        self.app = app
        self.gzip_app = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") == "http" and scope.get("path") in ("/api/events", "/api/backup"):
            await self.app(scope, receive, send)
            return
        await self.gzip_app(scope, receive, send)


app = FastAPI(title="WDW Ride Wait Time Tracker", lifespan=lifespan)
app.add_middleware(SelectiveGZipMiddleware, minimum_size=1000)
app.add_middleware(AuthAndSecurityHeadersMiddleware)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/login")
async def serve_login(request: Request) -> Response:
    if not APP_PASSWORD or verify_session_token(request.cookies.get(SESSION_COOKIE_NAME)):
        return RedirectResponse(url="/", status_code=302)
    return FileResponse(STATIC_DIR / "login.html")


@app.get("/api/auth/status")
async def auth_status(request: Request) -> dict[str, bool]:
    if not APP_PASSWORD:
        return {"authEnabled": False, "authenticated": True}
    return {
        "authEnabled": True,
        "authenticated": verify_session_token(request.cookies.get(SESSION_COOKIE_NAME)),
    }


@app.post("/api/login")
async def login(payload: LoginPayload, request: Request, response: Response) -> dict[str, str]:
    if not APP_PASSWORD:
        return {"status": "ok"}

    client_ip = _get_client_ip(request)
    retry_after = _check_login_rate_limit(client_ip)
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed attempts. Try again in {retry_after} seconds.",
        )

    if not hmac.compare_digest(payload.password, APP_PASSWORD):
        _record_login_failure(client_ip)
        raise HTTPException(status_code=401, detail="Invalid passcode.")

    login_failures_by_ip.pop(client_ip, None)
    token = create_session_token()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
    )
    return {"status": "ok"}


@app.post("/api/logout")
async def logout(response: Response) -> dict[str, str]:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"status": "ok"}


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
    try:
        clean_server = validate_ntfy_server(payload.ntfyServer)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    async with state_lock:
        app_state["settings"] = {
            "notificationsEnabled": payload.notificationsEnabled,
            "ntfyServer": clean_server,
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


@app.get("/api/walk-ons")
async def get_walk_ons(park_id: str | None = None) -> dict[str, Any]:
    """Return walk-ons (<= 15 min), fetching live data on demand for any uncached park."""
    target_parks = [park_id] if park_id else sorted(PARKS.keys())
    for pid in target_parks:
        if pid not in PARKS:
            raise HTTPException(status_code=404, detail="Unknown park ID")

    missing_parks = [
        pid
        for pid in target_parks
        if not any(live_park_by_id.get(rid) == pid for rid in live_data_by_id)
    ]
    if missing_parks:
        results = await asyncio.gather(
            *[_fetch_park_live(pid) for pid in missing_parks],
            return_exceptions=True,
        )
        for pid, res in zip(missing_parks, results):
            if isinstance(res, Exception):
                continue
            for item in res:
                item_id = item.get("id")
                if item_id:
                    live_data_by_id[item_id] = item
                    live_park_by_id[item_id] = pid

    async with state_lock:
        live_snapshot = dict(live_data_by_id)
        park_map_snapshot = dict(live_park_by_id)

    return build_walk_ons_snapshot(live_snapshot, park_map_snapshot)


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
    date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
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
        target_date_override=date,
        poll_interval_seconds=POLL_INTERVAL_SECONDS,
    )
    history["rideName"] = live.get("name") or ride["name"]
    history["parkName"] = PARKS.get(ride["parkId"], "Walt Disney World")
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
        standby_q = (live.get("queue") or {}).get("STANDBY") or {}
        wait_raw = standby_q.get("waitTime")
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
    await broadcast_sse()
    return {"timer": timer, "state": await build_state_payload()}


@app.post("/api/timers/{ride_id}/finish")
async def finish_timer(ride_id: str) -> dict[str, Any]:
    log_entry = await asyncio.to_thread(finish_queue_timer, HISTORY_DB, ride_id)
    if not log_entry:
        raise HTTPException(status_code=404, detail="No active timer for this ride")
    await broadcast_sse()
    return {"log": log_entry, "state": await build_state_payload()}


@app.post("/api/timers/{ride_id}/cancel")
async def cancel_timer(ride_id: str) -> dict[str, Any]:
    cancelled = await asyncio.to_thread(cancel_queue_timer, HISTORY_DB, ride_id)
    if not cancelled:
        raise HTTPException(status_code=404, detail="No active timer for this ride")
    await broadcast_sse()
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
    await broadcast_sse()
    return {"deleted": True, "state": await build_state_payload()}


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

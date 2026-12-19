#!/usr/bin/env python3
"""One-time historical backfill for the WDW Ride Wait Time Tracker.

Fetches up to 30 days of historical wait-time events from the ThemeParks.wiki API
(Free API key tier) plus matching historical weather from Open-Meteo, resamples
state-change events onto regular intervals compatible with history_db.py, and
inserts them into SQLite without duplicating existing dates.

Usage:
    THEMEPARKS_API_KEY=tpw_... python3 backfill.py --data-dir ./data

Inside Docker:
    docker compose exec -e THEMEPARKS_API_KEY=tpw_... wdw-wait-tracker python backfill.py
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, time as dt_time, timedelta, timezone
from pathlib import Path
from typing import Any

from history_db import PARK_TZ, init_db

API_BASE = "https://api.themeparks.wiki/v1/entity"
OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
WDW_LAT = 28.3852
WDW_LON = -81.5639
USER_AGENT = "WDW-WaitTracker-Backfill/1.0"

PARKS: dict[str, str] = {
    "47f90d2c-e191-4239-a466-5892ef59a88b": "EPCOT",
    "75ea578a-adc8-4116-a54d-dccb60765ef9": "Magic Kingdom",
    "1c84a229-8862-4648-9c71-378ddd2c7693": "Animal Kingdom",
    "288747d1-8b4f-4a64-867e-ea7c9b27bad8": "Hollywood Studios",
}

ACTIVE_STATUSES = {"OPERATING", "DOWN"}


def classify_weather_code(code: int | None, precip_in: float | None) -> tuple[str, bool]:
    """Match app.py's WMO weather classification exactly."""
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


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _extract_wait_minutes(event: dict[str, Any]) -> int | None:
    queue = event.get("queue")
    if not isinstance(queue, dict):
        return None
    standby = queue.get("STANDBY")
    if not isinstance(standby, dict):
        return None
    wait_raw = standby.get("waitTime")
    if isinstance(wait_raw, (int, float)):
        return int(wait_raw)
    return None


def _http_get_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    max_retries: int = 3,
) -> tuple[int, dict[str, Any]]:
    req_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        req_headers.update(headers)

    for attempt in range(max_retries + 1):
        req = urllib.request.Request(url, headers=req_headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                return resp.status, body
        except urllib.error.HTTPError as exc:
            raw_body = exc.read().decode("utf-8", errors="replace")
            try:
                err_json = json.loads(raw_body) if raw_body else {}
            except json.JSONDecodeError:
                err_json = {"message": raw_body}

            if exc.code == 429 and attempt < max_retries:
                retry_after = err_json.get("retryAfter")
                if not isinstance(retry_after, (int, float)):
                    hdr = exc.headers.get("Retry-After")
                    retry_after = float(hdr) if hdr and hdr.isdigit() else 60.0
                sleep_s = min(max(float(retry_after), 2.0), 300.0)
                print(
                    f"  [429] Rate limited; sleeping {sleep_s:.0f}s before retry "
                    f"({attempt + 1}/{max_retries})...",
                    flush=True,
                )
                time.sleep(sleep_s)
                continue

            if exc.code >= 500 and attempt < max_retries:
                sleep_s = 2.0 * (attempt + 1)
                print(
                    f"  [{exc.code}] Server error; retrying in {sleep_s:.0f}s...",
                    flush=True,
                )
                time.sleep(sleep_s)
                continue

            return exc.code, err_json
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt < max_retries:
                sleep_s = 2.0 * (attempt + 1)
                print(
                    f"  [NET] {exc}; retrying in {sleep_s:.0f}s...",
                    flush=True,
                )
                time.sleep(sleep_s)
                continue
            raise

    return 500, {"message": "Exhausted retries"}


def _resample_entity_day(
    entity: dict[str, Any],
    park_id: str,
    target_day: date,
    step_minutes: int,
    cutoff_utc: datetime,
) -> list[tuple[Any, ...]]:
    """Expand ThemeParks.wiki state-change events for one ride-day into regular ticks.

    Emits rows only while status is OPERATING or DOWN, matching how the live
    poller records open-hours samples in wait_history.
    """
    ride_id = entity.get("id")
    if not ride_id:
        return []

    day_start_local = datetime.combine(target_day, dt_time(0, 0), tzinfo=PARK_TZ)
    day_end_local = datetime.combine(target_day + timedelta(days=1), dt_time(0, 0), tzinfo=PARK_TZ)
    day_start_utc = day_start_local.astimezone(timezone.utc)
    day_end_utc = min(day_end_local.astimezone(timezone.utc), cutoff_utc)
    if day_end_utc <= day_start_utc:
        return []

    # Build chronological list of (timestamp_utc, status, wait_minutes)
    timeline: list[tuple[datetime, str, int | None]] = []

    opening = entity.get("opening")
    if isinstance(opening, dict) and opening.get("status"):
        open_ts = _parse_iso_utc(opening.get("time")) or day_start_utc
        timeline.append(
            (
                min(open_ts, day_start_utc),
                str(opening.get("status")),
                _extract_wait_minutes(opening),
            )
        )

    for ev in entity.get("history") or []:
        if not isinstance(ev, dict):
            continue
        ts = _parse_iso_utc(ev.get("time"))
        if ts is None:
            continue
        status = str(ev.get("status") or "UNKNOWN")
        wait_min = _extract_wait_minutes(ev)
        timeline.append((ts, status, wait_min))

    if not timeline:
        return []

    timeline.sort(key=lambda item: item[0])

    # Check quickly if the ride was ever OPERATING or DOWN during the day
    if not any(st in ACTIVE_STATUSES for _, st, _ in timeline):
        return []

    step = timedelta(minutes=step_minutes)
    tick_utc = day_start_utc
    ev_idx = 0
    current_status: str | None = None
    current_wait: int | None = None
    rows: list[tuple[Any, ...]] = []
    local_date_str = target_day.isoformat()

    while tick_utc < day_end_utc:
        while ev_idx < len(timeline) and timeline[ev_idx][0] <= tick_utc:
            _, current_status, current_wait = timeline[ev_idx]
            ev_idx += 1

        if current_status in ACTIVE_STATUSES:
            tick_local = tick_utc.astimezone(PARK_TZ)
            rows.append(
                (
                    ride_id,
                    park_id,
                    tick_utc.isoformat(),
                    local_date_str,
                    tick_local.hour,
                    current_status,
                    current_wait if current_status == "OPERATING" else None,
                    "Operating",
                )
            )
        tick_utc += step

    return rows


def _existing_ride_dates(conn: sqlite3.Connection, park_id: str) -> set[tuple[str, str]]:
    cur = conn.execute(
        """
        SELECT DISTINCT ride_id, local_date
        FROM wait_history
        WHERE park_id = ?
        """,
        (park_id,),
    )
    return {(row[0], row[1]) for row in cur.fetchall()}


def _existing_weather_dates(conn: sqlite3.Connection) -> set[str]:
    cur = conn.execute("SELECT DISTINCT local_date FROM weather_history")
    return {row[0] for row in cur.fetchall()}


def _load_tracked_ride_ids(state_file: Path) -> set[str]:
    if not state_file.exists():
        return set()
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        return {
            r["id"]
            for r in data.get("trackedRides", [])
            if isinstance(r, dict) and r.get("id")
        }
    except Exception:
        return set()


def backfill_parks(
    db_path: Path,
    api_key: str,
    park_ids: list[str],
    days: int,
    step_minutes: int,
    include_today: bool,
    tracked_only_ids: set[str] | None,
    force: bool,
    dry_run: bool,
    delay_seconds: float,
) -> tuple[date, date]:
    now_utc = datetime.now(timezone.utc)
    today_local = now_utc.astimezone(PARK_TZ).date()
    end_day = today_local if include_today else (today_local - timedelta(days=1))
    # ThemeParks.wiki counts the rolling history window inclusive of today
    # (e.g., 30 days on 2026-12-19 allows 2026-11-20 through 2026-12-19).
    start_day = today_local - timedelta(days=max(days - 1, 0))
    if start_day > end_day:
        start_day = end_day

    target_days = [
        start_day + timedelta(days=offset)
        for offset in range((end_day - start_day).days + 1)
    ]

    headers = {"X-API-Key": api_key} if api_key else {}
    total_inserted = 0
    total_requests = 0

    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA synchronous=NORMAL")

    try:
        for park_id in park_ids:
            park_name = PARKS.get(park_id, park_id)
            existing = set() if force else _existing_ride_dates(conn, park_id)
            print(
                f"\n=== {park_name} ({len(target_days)} days: {start_day} -> {end_day}) ===",
                flush=True,
            )

            for day_obj in target_days:
                day_str = day_obj.isoformat()
                url = f"{API_BASE}/{park_id}/history?date={day_str}"
                status_code, payload = _http_get_json(url, headers=headers)
                total_requests += 1

                if status_code == 403:
                    earliest = (
                        payload.get("earliestAllowedDate")
                        or payload.get("earliestDate")
                        or payload.get("earliest")
                        or ""
                    )
                    msg = payload.get("message") or payload.get("error") or "History window exceeded"
                    print(
                        f"  {day_str}: [403] {msg}"
                        + (f" (earliest allowed: {earliest})" if earliest else ""),
                        flush=True,
                    )
                    continue

                if status_code != 200:
                    print(
                        f"  {day_str}: [HTTP {status_code}] {payload.get('message') or payload}",
                        flush=True,
                    )
                    continue

                entities = payload.get("entities") or []
                day_rows: list[tuple[Any, ...]] = []
                rides_added = 0
                rides_skipped = 0

                for entity in entities:
                    if not isinstance(entity, dict):
                        continue
                    if entity.get("entityType") != "ATTRACTION":
                        continue
                    rid = entity.get("id")
                    if not rid:
                        continue
                    if tracked_only_ids is not None and rid not in tracked_only_ids:
                        continue
                    if not force and (rid, day_str) in existing:
                        rides_skipped += 1
                        continue

                    rows = _resample_entity_day(
                        entity=entity,
                        park_id=park_id,
                        target_day=day_obj,
                        step_minutes=step_minutes,
                        cutoff_utc=now_utc,
                    )
                    if rows:
                        day_rows.extend(rows)
                        rides_added += 1

                if day_rows and not dry_run:
                    if force:
                        ride_ids_in_batch = sorted({r[0] for r in day_rows})
                        placeholders = ",".join("?" for _ in ride_ids_in_batch)
                        conn.execute(
                            f"DELETE FROM wait_history WHERE local_date = ? AND ride_id IN ({placeholders})",
                            [day_str, *ride_ids_in_batch],
                        )
                    conn.executemany(
                        """
                        INSERT INTO wait_history (
                            ride_id, park_id, recorded_at, local_date, local_hour,
                            status, wait_minutes, operating_type
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        day_rows,
                    )
                    conn.commit()

                total_inserted += len(day_rows)
                action = "would insert" if dry_run else "inserted"
                print(
                    f"  {day_str}: {action} {len(day_rows):>5} rows "
                    f"({rides_added} rides, {rides_skipped} skipped)",
                    flush=True,
                )

                if delay_seconds > 0:
                    time.sleep(delay_seconds)
    finally:
        conn.close()

    print(
        f"\nWait history done: {total_requests} API requests, "
        f"{total_inserted:,} rows {'simulated' if dry_run else 'inserted'}.",
        flush=True,
    )
    return start_day, end_day


def backfill_weather(
    db_path: Path,
    start_day: date,
    end_day: date,
    force: bool,
    dry_run: bool,
) -> None:
    """Backfill hourly historical WDW weather from Open-Meteo's free archive API."""
    # Open-Meteo archive lags by ~2 days for finalized ERA5 data; cap end_day at yesterday
    yesterday = datetime.now(timezone.utc).astimezone(PARK_TZ).date() - timedelta(days=1)
    weather_end = min(end_day, yesterday)
    if weather_end < start_day:
        print("\nWeather backfill skipped: no past dates in range.", flush=True)
        return

    print(
        f"\n=== Open-Meteo Weather Archive ({start_day} -> {weather_end}) ===",
        flush=True,
    )
    query = urllib.parse.urlencode(
        {
            "latitude": WDW_LAT,
            "longitude": WDW_LON,
            "start_date": start_day.isoformat(),
            "end_date": weather_end.isoformat(),
            "hourly": "temperature_2m,precipitation,weather_code",
            "temperature_unit": "fahrenheit",
            "precipitation_unit": "inch",
            "timezone": "America/New_York",
        }
    )
    status_code, payload = _http_get_json(f"{OPEN_METEO_ARCHIVE_URL}?{query}")
    if status_code != 200:
        print(f"  [HTTP {status_code}] Weather archive fetch failed: {payload}", flush=True)
        return

    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    temps = hourly.get("temperature_2m") or []
    precips = hourly.get("precipitation") or []
    codes = hourly.get("weather_code") or []

    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA synchronous=NORMAL")

    try:
        existing_dates = set() if force else _existing_weather_dates(conn)
        rows: list[tuple[Any, ...]] = []
        dates_to_replace: set[str] = set()

        for idx, time_str in enumerate(times):
            try:
                local_dt = datetime.fromisoformat(time_str).replace(tzinfo=PARK_TZ)
            except ValueError:
                continue
            local_date_str = local_dt.date().isoformat()
            if not force and local_date_str in existing_dates:
                continue

            temp_f = temps[idx] if idx < len(temps) else None
            precip_in = precips[idx] if idx < len(precips) else None
            code = codes[idx] if idx < len(codes) else None
            if temp_f is None and code is None:
                continue

            code_int = int(code) if isinstance(code, (int, float)) else None
            condition, is_rain = classify_weather_code(code_int, precip_in)
            temp_val = float(temp_f) if isinstance(temp_f, (int, float)) else None
            precip_val = float(precip_in) if isinstance(precip_in, (int, float)) else None
            # Emit 15-minute snapshots per hour to match app.py's WEATHER_INTERVAL_SECONDS=900
            # and ensure full coverage within history_db.py's ±20 min weather correlation window.
            for minute_offset in (0, 15, 30, 45):
                snap_dt = local_dt + timedelta(minutes=minute_offset)
                rows.append(
                    (
                        snap_dt.astimezone(timezone.utc).isoformat(),
                        local_date_str,
                        temp_val,
                        precip_val,
                        code_int,
                        condition,
                        1 if is_rain else 0,
                    )
                )
            dates_to_replace.add(local_date_str)

        if rows and not dry_run:
            if force and dates_to_replace:
                placeholders = ",".join("?" for _ in dates_to_replace)
                conn.execute(
                    f"DELETE FROM weather_history WHERE local_date IN ({placeholders})",
                    sorted(dates_to_replace),
                )
            conn.executemany(
                """
                INSERT INTO weather_history (
                    recorded_at, local_date, temp_f, precip_in, weather_code, condition, is_rain
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()

        action = "would insert" if dry_run else "inserted"
        print(
            f"  Weather: {action} {len(rows):,} weather snapshots across {len(dates_to_replace)} days.",
            flush=True,
        )
    finally:
        conn.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="One-time historical backfill for WDW Ride Wait Time Tracker."
    )
    parser.add_argument(
        "--api-key",
        default=os.getenv("THEMEPARKS_API_KEY", "").strip(),
        help="ThemeParks.wiki API key (defaults to THEMEPARKS_API_KEY env var).",
    )
    parser.add_argument(
        "--data-dir",
        default=os.getenv("DATA_DIR", "/app/data"),
        help="Directory containing history.db and state.json (default: DATA_DIR or /app/data).",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=30,
        help="Number of past park-local days to backfill (default: 30 for Free API key).",
    )
    parser.add_argument(
        "--step-minutes",
        type=int,
        default=2,
        help="Resampling interval in minutes (default: 2; stays within history_db's 180s duration cap).",
    )
    parser.add_argument(
        "--include-today",
        action="store_true",
        help="Also backfill today's elapsed hours (default: ends at yesterday to avoid colliding with live polling).",
    )
    parser.add_argument(
        "--tracked-only",
        action="store_true",
        help="Only backfill rides listed in state.json instead of all attractions across all 4 WDW parks.",
    )
    parser.add_argument(
        "--parks",
        nargs="+",
        choices=["epcot", "mk", "ak", "hs"],
        default=["epcot", "mk", "ak", "hs"],
        help="Subset of WDW parks to backfill (default: all four).",
    )
    parser.add_argument(
        "--skip-weather",
        action="store_true",
        help="Skip Open-Meteo historical weather backfill.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace existing rows for backfilled dates instead of skipping them.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch and count rows without writing to SQLite.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.25,
        help="Delay in seconds between ThemeParks.wiki requests (default: 0.25).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if not args.api_key:
        print(
            "Warning: No THEMEPARKS_API_KEY provided. Anonymous access is limited to 7 days and 60 req/hr.",
            file=sys.stderr,
        )

    if args.step_minutes < 1 or args.step_minutes > 60:
        print("Error: --step-minutes must be between 1 and 60.", file=sys.stderr)
        return 2

    park_slug_map = {
        "epcot": "47f90d2c-e191-4239-a466-5892ef59a88b",
        "mk": "75ea578a-adc8-4116-a54d-dccb60765ef9",
        "ak": "1c84a229-8862-4648-9c71-378ddd2c7693",
        "hs": "288747d1-8b4f-4a64-867e-ea7c9b27bad8",
    }
    park_ids = [park_slug_map[slug] for slug in args.parks]

    data_dir = Path(args.data_dir)
    db_path = data_dir / "history.db"
    state_file = data_dir / "state.json"

    if not args.dry_run:
        init_db(db_path)

    tracked_only_ids: set[str] | None = None
    if args.tracked_only:
        tracked_only_ids = _load_tracked_ride_ids(state_file)
        if not tracked_only_ids:
            print(
                f"Error: --tracked-only was set, but no tracked rides were found in {state_file}.",
                file=sys.stderr,
            )
            return 1
        print(f"Filtering to {len(tracked_only_ids)} tracked ride(s) from {state_file}.")

    print(
        f"Starting backfill -> {db_path} "
        f"(days={args.days}, step={args.step_minutes}m, dry_run={args.dry_run})",
        flush=True,
    )

    start_day, end_day = backfill_parks(
        db_path=db_path,
        api_key=args.api_key,
        park_ids=park_ids,
        days=args.days,
        step_minutes=args.step_minutes,
        include_today=args.include_today,
        tracked_only_ids=tracked_only_ids,
        force=args.force,
        dry_run=args.dry_run,
        delay_seconds=args.delay,
    )

    if not args.skip_weather:
        backfill_weather(
            db_path=db_path,
            start_day=start_day,
            end_day=end_day,
            force=args.force,
            dry_run=args.dry_run,
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

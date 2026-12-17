import bisect
import io
import json
import sqlite3
import tempfile
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

PARK_TZ = ZoneInfo("America/New_York")
RETENTION_DAYS = 90
WEEKDAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _connect(db_path: Path, row_factory: Any = None) -> sqlite3.Connection:
    """Open a SQLite connection configured for WAL-friendly concurrency."""
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA synchronous=NORMAL")
    if row_factory is not None:
        conn.row_factory = row_factory
    return conn


def init_db(db_path: Path) -> None:
    """Create tables and indexes if they do not exist."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with _connect(db_path) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS wait_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ride_id TEXT NOT NULL,
                park_id TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                local_date TEXT NOT NULL,
                local_hour INTEGER NOT NULL,
                status TEXT NOT NULL,
                wait_minutes INTEGER,
                operating_type TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_wait_history_ride_date
                ON wait_history (ride_id, local_date)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_wait_history_recorded_at
                ON wait_history (recorded_at)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_wait_history_covering
                ON wait_history (ride_id, local_date, status, operating_type, wait_minutes)
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_wait_history_ride_hour
                ON wait_history (ride_id, local_hour, local_date)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS weather_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recorded_at TEXT NOT NULL,
                local_date TEXT NOT NULL,
                temp_f REAL,
                precip_in REAL,
                weather_code INTEGER,
                condition TEXT NOT NULL,
                is_rain INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_weather_history_date
                ON weather_history (local_date, recorded_at)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS operating_hours_history (
                ride_id TEXT NOT NULL,
                local_date TEXT NOT NULL,
                hours_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (ride_id, local_date)
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_operating_hours_date
                ON operating_hours_history (local_date)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alert_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                local_date TEXT NOT NULL,
                ride_id TEXT,
                ride_name TEXT NOT NULL,
                park_name TEXT NOT NULL,
                alert_type TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                status TEXT NOT NULL,
                error TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_alert_log_created_at
                ON alert_log (created_at DESC)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS queue_timers (
                ride_id TEXT PRIMARY KEY,
                ride_name TEXT NOT NULL,
                park_id TEXT NOT NULL,
                park_name TEXT NOT NULL,
                started_at TEXT NOT NULL,
                posted_wait_minutes INTEGER
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ride_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ride_id TEXT NOT NULL,
                ride_name TEXT NOT NULL,
                park_id TEXT NOT NULL,
                park_name TEXT NOT NULL,
                local_date TEXT NOT NULL,
                started_at TEXT NOT NULL,
                boarded_at TEXT NOT NULL,
                posted_wait_minutes INTEGER,
                actual_wait_minutes REAL NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_ride_logs_date
                ON ride_logs (local_date DESC, boarded_at DESC)
            """
        )
        conn.commit()


def detect_operating_type(
    live_item: dict[str, Any], now_local: datetime
) -> str | None:
    """Return the matching operatingHours type for now_local, or None if closed."""
    windows = live_item.get("operatingHours") or []
    if not windows:
        return "Operating" if live_item.get("status") == "OPERATING" else None

    for window in windows:
        start_raw = window.get("startTime")
        end_raw = window.get("endTime")
        if not start_raw or not end_raw:
            continue
        try:
            start_dt = datetime.fromisoformat(start_raw)
            end_dt = datetime.fromisoformat(end_raw)
            if start_dt <= now_local <= end_dt:
                return window.get("type") or "Operating"
        except ValueError:
            continue
    return None


def any_ride_open(
    tracked_rides: list[dict[str, Any]],
    live_data_by_id: dict[str, dict[str, Any]],
    now_utc: datetime | None = None,
    check_all_live: bool = False,
) -> bool:
    """Return True if at least one relevant ride is currently within park open hours."""
    now_local = (now_utc or datetime.now(timezone.utc)).astimezone(PARK_TZ)
    if check_all_live:
        for live in live_data_by_id.values():
            if live.get("entityType") == "ATTRACTION" and detect_operating_type(live, now_local) is not None:
                return True
    for ride in tracked_rides:
        live = live_data_by_id.get(ride["id"])
        if live and detect_operating_type(live, now_local) is not None:
            return True
    return False


def record_samples(
    db_path: Path,
    tracked_rides: list[dict[str, Any]],
    live_data_by_id: dict[str, dict[str, Any]],
    recorded_at_utc: datetime | None = None,
    record_all_park_rides: bool = False,
    live_park_by_id: dict[str, str] | None = None,
) -> None:
    """Insert one snapshot row per ride (tracked or all park attractions) and store daily operating hours."""
    now_utc = recorded_at_utc or datetime.now(timezone.utc)
    now_local = now_utc.astimezone(PARK_TZ)
    recorded_at_iso = now_utc.isoformat()
    local_date = now_local.date().isoformat()
    local_hour = now_local.hour

    candidates: list[tuple[str, str, dict[str, Any]]] = []
    seen_ids: set[str] = set()

    for ride in tracked_rides:
        rid = ride["id"]
        live = live_data_by_id.get(rid)
        if live:
            candidates.append((rid, ride["parkId"], live))
            seen_ids.add(rid)

    if record_all_park_rides:
        park_map = live_park_by_id or {}
        for rid, live in live_data_by_id.items():
            if rid in seen_ids:
                continue
            if live.get("entityType") != "ATTRACTION":
                continue
            park_id = park_map.get(rid) or live.get("parkId") or ""
            if not park_id:
                continue
            candidates.append((rid, park_id, live))
            seen_ids.add(rid)

    if not candidates:
        return

    rows: list[tuple[Any, ...]] = []
    hours_rows: list[tuple[str, str, str, str]] = []

    for rid, park_id, live in candidates:
        op_hours = live.get("operatingHours")
        if isinstance(op_hours, list) and op_hours:
            hours_rows.append((rid, local_date, json.dumps(op_hours), recorded_at_iso))

        status = live.get("status") or "UNKNOWN"
        standby_q = (live.get("queue") or {}).get("STANDBY") or {}
        wait_raw = standby_q.get("waitTime")
        wait_minutes = int(wait_raw) if isinstance(wait_raw, (int, float)) else None
        operating_type = detect_operating_type(live, now_local)
        if operating_type is None:
            continue

        rows.append(
            (
                rid,
                park_id,
                recorded_at_iso,
                local_date,
                local_hour,
                status,
                wait_minutes,
                operating_type,
            )
        )

    if not rows and not hours_rows:
        return

    with _connect(db_path) as conn:
        if rows:
            conn.executemany(
                """
                INSERT INTO wait_history (
                    ride_id, park_id, recorded_at, local_date, local_hour,
                    status, wait_minutes, operating_type
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        if hours_rows:
            conn.executemany(
                """
                INSERT INTO operating_hours_history (ride_id, local_date, hours_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(ride_id, local_date) DO UPDATE SET
                    hours_json = excluded.hours_json,
                    updated_at = excluded.updated_at
                """,
                hours_rows,
            )
        conn.commit()


def record_weather(
    db_path: Path,
    temp_f: float | None,
    precip_in: float | None,
    weather_code: int | None,
    condition: str,
    is_rain: bool,
    recorded_at_utc: datetime | None = None,
) -> None:
    """Insert a 15-minute weather snapshot into weather_history."""
    now_utc = recorded_at_utc or datetime.now(timezone.utc)
    now_local = now_utc.astimezone(PARK_TZ)
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO weather_history (
                recorded_at, local_date, temp_f, precip_in, weather_code, condition, is_rain
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_utc.isoformat(),
                now_local.date().isoformat(),
                temp_f,
                precip_in,
                weather_code,
                condition,
                1 if is_rain else 0,
            ),
        )
        conn.commit()


def prune_old_history(db_path: Path, days: int = RETENTION_DAYS) -> int:
    """Delete wait, weather, operating hours, and alert log rows older than `days` days."""
    cutoff_dt = datetime.now(timezone.utc) - timedelta(days=days)
    cutoff_iso = cutoff_dt.isoformat()
    cutoff_date = cutoff_dt.astimezone(PARK_TZ).date().isoformat()
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM wait_history WHERE recorded_at < ?", (cutoff_iso,))
        conn.execute("DELETE FROM weather_history WHERE recorded_at < ?", (cutoff_iso,))
        conn.execute("DELETE FROM operating_hours_history WHERE local_date < ?", (cutoff_date,))
        conn.execute("DELETE FROM alert_log WHERE created_at < ?", (cutoff_iso,))
        conn.commit()
        return cur.rowcount


def _parse_row_timestamps(day_all_rows: list[Any]) -> list[tuple[Any, float]]:
    parsed: list[tuple[Any, float]] = []
    for row in day_all_rows:
        try:
            ts = datetime.fromisoformat(row["recorded_at"]).timestamp()
            parsed.append((row, ts))
        except (ValueError, TypeError):
            continue
    return parsed


def _sample_duration_seconds(
    parsed_rows: list[tuple[Any, float]],
    idx: int,
    poll_interval_seconds: int = 60,
) -> float:
    """Estimate represented duration (seconds) for sample idx using actual timestamp delta."""
    max_step = float(max(poll_interval_seconds * 2, 180))
    default_step = float(max(poll_interval_seconds, 1))
    if idx + 1 < len(parsed_rows):
        delta = parsed_rows[idx + 1][1] - parsed_rows[idx][1]
        if delta > 0:
            return min(delta, max_step)
        return 0.0
    return default_step


def compute_down_spans_and_uptime(
    day_all_rows: list[Any],
    poll_interval_seconds: int = 60,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Extract contiguous DOWN intervals and uptime statistics using actual timestamp deltas."""
    parsed = _parse_row_timestamps(day_all_rows)
    if not parsed:
        return [], {
            "uptimePercent": None,
            "outageCount": 0,
            "downMinutes": 0.0,
            "operatingMinutes": 0.0,
        }

    max_gap = float(max(poll_interval_seconds * 3, 300))
    operating_sec = 0.0
    down_sec = 0.0
    down_spans: list[dict[str, Any]] = []

    current_start_iso: str | None = None
    current_start_ts: float | None = None
    current_end_ts: float | None = None

    def flush_span() -> None:
        nonlocal current_start_iso, current_start_ts, current_end_ts
        if current_start_iso is not None and current_start_ts is not None and current_end_ts is not None:
            end_iso = datetime.fromtimestamp(current_end_ts, tz=timezone.utc).isoformat()
            dur_min = round(max(0.0, current_end_ts - current_start_ts) / 60.0, 1)
            down_spans.append(
                {
                    "start": current_start_iso,
                    "end": end_iso,
                    "durationMinutes": dur_min,
                }
            )
        current_start_iso = None
        current_start_ts = None
        current_end_ts = None

    for idx, (row, ts) in enumerate(parsed):
        dur = _sample_duration_seconds(parsed, idx, poll_interval_seconds)
        status = row["status"]
        if status == "OPERATING":
            operating_sec += dur
            flush_span()
        elif status == "DOWN":
            down_sec += dur
            if current_start_ts is None:
                current_start_iso = row["recorded_at"]
                current_start_ts = ts
                current_end_ts = ts + dur
            elif current_end_ts is not None and (ts - current_end_ts) <= max_gap:
                current_end_ts = ts + dur
            else:
                flush_span()
                current_start_iso = row["recorded_at"]
                current_start_ts = ts
                current_end_ts = ts + dur
        else:
            flush_span()

    flush_span()

    total_tracked = operating_sec + down_sec
    uptime_pct = round((operating_sec / total_tracked) * 100.0, 1) if total_tracked > 0 else None

    return down_spans, {
        "uptimePercent": uptime_pct,
        "outageCount": len(down_spans),
        "downMinutes": round(down_sec / 60.0, 1),
        "operatingMinutes": round(operating_sec / 60.0, 1),
    }


def compute_rain_spans(
    weather_series: list[dict[str, Any]],
    weather_interval_seconds: int = 900,
) -> list[dict[str, Any]]:
    """Merge contiguous rain/storm weather snapshots into shaded time bands."""
    if not weather_series:
        return []

    parsed: list[tuple[dict[str, Any], float]] = []
    for w in weather_series:
        try:
            parsed.append((w, datetime.fromisoformat(w["time"]).timestamp()))
        except (ValueError, TypeError):
            continue

    spans: list[dict[str, Any]] = []
    max_gap = float(max(weather_interval_seconds * 2, 1800))
    cur_start_ts: float | None = None
    cur_end_ts: float | None = None
    cur_condition: str = "Rain"

    def flush() -> None:
        nonlocal cur_start_ts, cur_end_ts, cur_condition
        if cur_start_ts is not None and cur_end_ts is not None:
            spans.append(
                {
                    "start": datetime.fromtimestamp(cur_start_ts, tz=timezone.utc).isoformat(),
                    "end": datetime.fromtimestamp(cur_end_ts, tz=timezone.utc).isoformat(),
                    "condition": cur_condition,
                }
            )
        cur_start_ts = None
        cur_end_ts = None
        cur_condition = "Rain"

    for idx, (w, ts) in enumerate(parsed):
        if w.get("isRain"):
            step = float(weather_interval_seconds)
            if idx + 1 < len(parsed):
                delta = parsed[idx + 1][1] - ts
                if 0 < delta <= max_gap:
                    step = delta
            if cur_start_ts is None:
                cur_start_ts = ts
                cur_end_ts = ts + step
                cur_condition = w.get("condition") or "Rain"
            elif cur_end_ts is not None and (ts - cur_end_ts) <= max_gap:
                cur_end_ts = ts + step
                if w.get("condition") == "Storm":
                    cur_condition = "Storm"
            else:
                flush()
                cur_start_ts = ts
                cur_end_ts = ts + step
                cur_condition = w.get("condition") or "Rain"
        else:
            flush()

    flush()
    return spans


def compute_weather_summary(
    day_all_rows: list[Any],
    weather_series: list[dict[str, Any]],
    poll_interval_seconds: int = 60,
) -> dict[str, Any]:
    """Correlate open-hours wait/down samples with nearest weather snapshot (±20 min) using timestamp deltas."""
    temps = [w["tempF"] for w in weather_series if isinstance(w.get("tempF"), (int, float))]
    rain_samples = sum(1 for w in weather_series if w.get("isRain"))

    if not weather_series or not day_all_rows:
        return {
            "avgWaitDry": None,
            "avgWaitRain": None,
            "tempMin": round(min(temps), 1) if temps else None,
            "tempMax": round(max(temps), 1) if temps else None,
            "downDuringRainMinutes": 0.0,
            "rainSamples": rain_samples,
        }

    weather_ts: list[tuple[float, bool]] = []
    for w in weather_series:
        try:
            ts = datetime.fromisoformat(w["time"]).timestamp()
            weather_ts.append((ts, bool(w["isRain"])))
        except (ValueError, TypeError):
            continue

    if not weather_ts:
        return {
            "avgWaitDry": None,
            "avgWaitRain": None,
            "tempMin": round(min(temps), 1) if temps else None,
            "tempMax": round(max(temps), 1) if temps else None,
            "downDuringRainMinutes": 0.0,
            "rainSamples": rain_samples,
        }

    ts_keys = [item[0] for item in weather_ts]
    parsed_rows = _parse_row_timestamps(day_all_rows)
    dry_waits: list[int] = []
    rain_waits: list[int] = []
    down_during_rain_sec = 0.0

    for idx, (row, sample_ts) in enumerate(parsed_rows):
        pos = bisect.bisect_left(ts_keys, sample_ts)
        best_idx = None
        best_diff = 20 * 60 + 1
        for candidate in (pos - 1, pos):
            if 0 <= candidate < len(ts_keys):
                diff = abs(ts_keys[candidate] - sample_ts)
                if diff < best_diff:
                    best_diff = diff
                    best_idx = candidate

        if best_idx is None:
            continue

        is_rain = weather_ts[best_idx][1]
        status = row["status"]
        wait = row["wait_minutes"]
        if status == "OPERATING" and isinstance(wait, (int, float)):
            if is_rain:
                rain_waits.append(int(wait))
            else:
                dry_waits.append(int(wait))
        elif status == "DOWN" and is_rain:
            down_during_rain_sec += _sample_duration_seconds(
                parsed_rows, idx, poll_interval_seconds
            )

    return {
        "avgWaitDry": round(sum(dry_waits) / len(dry_waits), 1) if dry_waits else None,
        "avgWaitRain": round(sum(rain_waits) / len(rain_waits), 1) if rain_waits else None,
        "tempMin": round(min(temps), 1) if temps else None,
        "tempMax": round(max(temps), 1) if temps else None,
        "downDuringRainMinutes": round(down_during_rain_sec / 60.0, 1),
        "rainSamples": rain_samples,
    }


def _format_hour_label(hour_24: int) -> str:
    suffix = "AM" if hour_24 < 12 else "PM"
    hour_12 = hour_24 % 12
    if hour_12 == 0:
        hour_12 = 12
    return f"{hour_12} {suffix}"


def _downsample_points(points: list[int], max_points: int = 36) -> list[int]:
    if len(points) <= max_points:
        return points
    step = (len(points) - 1) / (max_points - 1)
    return [points[round(i * step)] for i in range(max_points)]


def get_live_ride_insights(
    db_path: Path,
    tracked_rides: list[dict[str, Any]],
    live_data_by_id: dict[str, dict[str, Any]],
    now_utc: datetime | None = None,
) -> dict[str, dict[str, Any]]:
    """Compute sparkline, 15-30m trend delta, and typical-for-this-hour comparison for tracked rides."""
    if not tracked_rides:
        return {}

    now_dt = now_utc or datetime.now(timezone.utc)
    now_local = now_dt.astimezone(PARK_TZ)
    today_date = now_local.date().isoformat()
    current_hour = now_local.hour
    hour_label = _format_hour_label(current_hour)
    now_ts = now_dt.timestamp()

    ride_ids = [r["id"] for r in tracked_rides]
    placeholders = ",".join("?" for _ in ride_ids)

    today_by_ride: dict[str, list[tuple[float, int]]] = defaultdict(list)
    typical_by_ride: dict[str, tuple[float, int]] = {}

    with _connect(db_path, row_factory=sqlite3.Row) as conn:
        today_rows = conn.execute(
            f"""
            SELECT ride_id, recorded_at, wait_minutes
            FROM wait_history
            WHERE ride_id IN ({placeholders})
              AND local_date = ?
              AND status = 'OPERATING'
              AND wait_minutes IS NOT NULL
              AND operating_type IS NOT NULL
            ORDER BY recorded_at ASC
            """,
            (*ride_ids, today_date),
        ).fetchall()

        for row in today_rows:
            try:
                ts = datetime.fromisoformat(row["recorded_at"]).timestamp()
                today_by_ride[row["ride_id"]].append((ts, int(row["wait_minutes"])))
            except (ValueError, TypeError):
                continue

        # Typical wait for this local hour from prior days in the 90-day archive
        typical_rows = conn.execute(
            f"""
            SELECT ride_id, AVG(wait_minutes) AS avg_wait, COUNT(DISTINCT local_date) AS days_count
            FROM wait_history
            WHERE ride_id IN ({placeholders})
              AND local_hour = ?
              AND local_date < ?
              AND status = 'OPERATING'
              AND wait_minutes IS NOT NULL
              AND operating_type IS NOT NULL
            GROUP BY ride_id
            """,
            (*ride_ids, current_hour, today_date),
        ).fetchall()

        for row in typical_rows:
            if row["avg_wait"] is not None and row["days_count"] >= 2:
                typical_by_ride[row["ride_id"]] = (float(row["avg_wait"]), int(row["days_count"]))

    insights: dict[str, dict[str, Any]] = {}
    for ride in tracked_rides:
        rid = ride["id"]
        live = live_data_by_id.get(rid) or {}
        status = live.get("status")
        standby_q = (live.get("queue") or {}).get("STANDBY") or {}
        current_wait = standby_q.get("waitTime")
        is_operating = status == "OPERATING" and isinstance(current_wait, (int, float))

        today_pts = today_by_ride.get(rid, [])
        sparkline = _downsample_points([w for _, w in today_pts], max_points=36)

        # Trend over last 15-30 min (target 20 min ago, accept 10-45 min window)
        trend_delta: int | None = None
        trend_direction: str | None = None
        trend_window_min: int | None = None
        if is_operating and today_pts:
            target_ts = now_ts - 20 * 60
            best_pt: tuple[float, int] | None = None
            best_dist = float("inf")
            for ts, wait_val in today_pts:
                age_sec = now_ts - ts
                if 10 * 60 <= age_sec <= 45 * 60:
                    dist = abs(ts - target_ts)
                    if dist < best_dist:
                        best_dist = dist
                        best_pt = (ts, wait_val)
            if best_pt is not None:
                trend_delta = int(current_wait) - best_pt[1]
                trend_window_min = max(1, round((now_ts - best_pt[0]) / 60.0))
                if trend_delta <= -5:
                    trend_direction = "down"
                elif trend_delta >= 5:
                    trend_direction = "up"
                else:
                    trend_direction = "flat"

        typical_wait: float | None = None
        typical_days: int = 0
        pct_vs_typical: int | None = None
        good_deal = False
        if rid in typical_by_ride:
            avg_w, days_cnt = typical_by_ride[rid]
            typical_wait = round(avg_w, 1)
            typical_days = days_cnt
            if is_operating and avg_w >= 5:
                pct_vs_typical = round(((float(current_wait) - avg_w) / avg_w) * 100)
                good_deal = pct_vs_typical <= -15

        insights[rid] = {
            "sparkline": sparkline,
            "trendDelta": trend_delta,
            "trendDirection": trend_direction,
            "trendWindowMinutes": trend_window_min,
            "typicalHourWait": typical_wait,
            "typicalDays": typical_days,
            "pctVsTypical": pct_vs_typical,
            "hourLabel": hour_label,
            "goodDeal": good_deal,
        }

    return insights


def _build_typical_curve(
    conn: sqlite3.Connection,
    ride_id: str,
    target_date_str: str,
    month_start: str,
) -> tuple[list[dict[str, Any]], str]:
    """Build a 30-minute bucketed typical wait curve mapped onto target_date's timestamps."""
    try:
        target_dt = datetime.strptime(target_date_str, "%Y-%m-%d").date()
    except ValueError:
        return [], "30-Day Typical"

    rows = conn.execute(
        """
        SELECT recorded_at, wait_minutes, local_date
        FROM wait_history
        WHERE ride_id = ?
          AND local_date >= ?
          AND local_date != ?
          AND status = 'OPERATING'
          AND wait_minutes IS NOT NULL
          AND operating_type IS NOT NULL
        """,
        (ride_id, month_start, target_date_str),
    ).fetchall()

    if not rows:
        return [], "30-Day Typical"

    target_weekday = target_dt.weekday()
    same_weekday_buckets: dict[int, list[int]] = defaultdict(list)
    all_buckets: dict[int, list[int]] = defaultdict(list)
    same_weekday_dates: set[str] = set()

    for row in rows:
        try:
            dt_local = datetime.fromisoformat(row["recorded_at"]).astimezone(PARK_TZ)
        except (ValueError, TypeError):
            continue
        bucket = dt_local.hour * 2 + (1 if dt_local.minute >= 30 else 0)
        wait_val = int(row["wait_minutes"])
        all_buckets[bucket].append(wait_val)
        if dt_local.weekday() == target_weekday:
            same_weekday_buckets[bucket].append(wait_val)
            same_weekday_dates.add(row["local_date"])

    use_same_weekday = len(same_weekday_dates) >= 2 and len(same_weekday_buckets) >= 4
    chosen = same_weekday_buckets if use_same_weekday else all_buckets
    label = f"Typical {WEEKDAY_NAMES[target_weekday]}" if use_same_weekday else "30-Day Typical"

    curve: list[dict[str, Any]] = []
    for bucket in sorted(chosen.keys()):
        vals = chosen[bucket]
        if not vals:
            continue
        hour = bucket // 2
        minute = 30 if bucket % 2 == 1 else 0
        dt_local = datetime(
            target_dt.year, target_dt.month, target_dt.day, hour, minute, tzinfo=PARK_TZ
        )
        curve.append(
            {
                "time": dt_local.astimezone(timezone.utc).isoformat(),
                "waitMinutes": round(sum(vals) / len(vals), 1),
                "samples": len(vals),
            }
        )
    return curve, label


def _build_heatmap(conn: sqlite3.Connection, ride_id: str) -> dict[str, Any]:
    """Build a 7-day x hour-of-day average wait heatmap from the 90-day archive."""
    rows = conn.execute(
        """
        SELECT local_date, local_hour, wait_minutes
        FROM wait_history
        WHERE ride_id = ?
          AND status = 'OPERATING'
          AND wait_minutes IS NOT NULL
          AND operating_type IS NOT NULL
        """,
        (ride_id,),
    ).fetchall()

    if not rows:
        return {"days": WEEKDAY_NAMES, "hours": [], "cells": [], "bestWindows": []}

    cell_vals: dict[tuple[int, int], list[int]] = defaultdict(list)
    observed_hours: set[int] = set()
    date_weekday_cache: dict[str, int] = {}

    for row in rows:
        d_str = row["local_date"]
        wd = date_weekday_cache.get(d_str)
        if wd is None:
            try:
                wd = datetime.strptime(d_str, "%Y-%m-%d").weekday()
                date_weekday_cache[d_str] = wd
            except ValueError:
                continue
        hr = int(row["local_hour"])
        observed_hours.add(hr)
        cell_vals[(wd, hr)].append(int(row["wait_minutes"]))

    if not observed_hours:
        return {"days": WEEKDAY_NAMES, "hours": [], "cells": [], "bestWindows": []}

    min_h = min(observed_hours)
    max_h = max(observed_hours)
    hours = list(range(min_h, max_h + 1))

    cells: list[dict[str, Any]] = []
    for wd in range(7):
        for hr in hours:
            vals = cell_vals.get((wd, hr))
            if vals:
                cells.append(
                    {
                        "weekdayIndex": wd,
                        "weekday": WEEKDAY_NAMES[wd],
                        "hour": hr,
                        "hourLabel": _format_hour_label(hr),
                        "avgWait": round(sum(vals) / len(vals), 1),
                        "samples": len(vals),
                    }
                )

    ranked = sorted(
        [c for c in cells if c["samples"] >= 2],
        key=lambda c: (c["avgWait"], -c["samples"]),
    )
    if not ranked:
        ranked = sorted(cells, key=lambda c: c["avgWait"])

    best_windows = [
        {
            "weekday": c["weekday"],
            "hourLabel": c["hourLabel"],
            "avgWait": c["avgWait"],
        }
        for c in ranked[:3]
    ]

    return {
        "days": WEEKDAY_NAMES,
        "hours": [{"hour": h, "label": _format_hour_label(h)} for h in hours],
        "cells": cells,
        "bestWindows": best_windows,
    }


def query_ride_history(
    db_path: Path,
    ride_id: str,
    day: str = "today",
    target_date_override: str | None = None,
    poll_interval_seconds: int = 60,
    weather_interval_seconds: int = 900,
) -> dict[str, Any]:
    """Return daily open-hours series, downtime/rain spans, typical overlay, heatmap, 7d & 30d averages."""
    now_local = datetime.now(PARK_TZ)
    today_str = now_local.date().isoformat()
    if target_date_override:
        target_date = target_date_override
        resolved_day = "today" if target_date == today_str else (
            "yesterday"
            if target_date == (now_local.date() - timedelta(days=1)).isoformat()
            else "custom"
        )
    else:
        resolved_day = day
        target_date = (
            (now_local.date() - timedelta(days=1)).isoformat()
            if day == "yesterday"
            else today_str
        )

    week_start = (now_local.date() - timedelta(days=6)).isoformat()
    month_start = (now_local.date() - timedelta(days=29)).isoformat()

    with _connect(db_path, row_factory=sqlite3.Row) as conn:
        # 1. Single day open-hours samples (both OPERATING and DOWN)
        day_all_rows = conn.execute(
            """
            SELECT recorded_at, status, wait_minutes, operating_type
            FROM wait_history
            WHERE ride_id = ?
              AND local_date = ?
              AND operating_type IS NOT NULL
            ORDER BY recorded_at ASC
            """,
            (ride_id, target_date),
        ).fetchall()

        daily_series = [
            {
                "time": row["recorded_at"],
                "waitMinutes": row["wait_minutes"],
                "operatingType": row["operating_type"],
            }
            for row in day_all_rows
            if row["status"] == "OPERATING" and row["wait_minutes"] is not None
        ]

        # Stored operating hours specifically for target_date
        op_row = conn.execute(
            """
            SELECT hours_json FROM operating_hours_history
            WHERE ride_id = ? AND local_date = ?
            """,
            (ride_id, target_date),
        ).fetchone()
        stored_operating_hours: list[dict[str, Any]] | None = None
        if op_row and op_row["hours_json"]:
            try:
                parsed_hours = json.loads(op_row["hours_json"])
                if isinstance(parsed_hours, list):
                    stored_operating_hours = parsed_hours
            except json.JSONDecodeError:
                stored_operating_hours = None

        # Available dates in archive for this ride
        avail_rows = conn.execute(
            """
            SELECT DISTINCT local_date
            FROM wait_history
            WHERE ride_id = ?
              AND operating_type IS NOT NULL
            ORDER BY local_date DESC
            """,
            (ride_id,),
        ).fetchall()
        available_dates = [r["local_date"] for r in avail_rows]

        # 2. Last 7 days: Morning (<12), Afternoon (12-16), Evening (>=17)
        weekly_rows = conn.execute(
            """
            SELECT
                local_date,
                CASE
                    WHEN local_hour < 12 THEN 'Morning'
                    WHEN local_hour < 17 THEN 'Afternoon'
                    ELSE 'Evening'
                END AS period,
                ROUND(AVG(wait_minutes), 1) AS avg_wait
            FROM wait_history
            WHERE ride_id = ?
              AND local_date >= ?
              AND status = 'OPERATING'
              AND wait_minutes IS NOT NULL
              AND operating_type IS NOT NULL
            GROUP BY local_date, period
            ORDER BY local_date ASC
            """,
            (ride_id, week_start),
        ).fetchall()

        weekly_averages = [
            {
                "date": row["local_date"],
                "period": row["period"],
                "avgWait": row["avg_wait"],
            }
            for row in weekly_rows
        ]

        # 3. Last 30 days: Daily average
        monthly_rows = conn.execute(
            """
            SELECT
                local_date,
                ROUND(AVG(wait_minutes), 1) AS avg_wait,
                COUNT(*) AS samples
            FROM wait_history
            WHERE ride_id = ?
              AND local_date >= ?
              AND status = 'OPERATING'
              AND wait_minutes IS NOT NULL
              AND operating_type IS NOT NULL
            GROUP BY local_date
            ORDER BY local_date ASC
            """,
            (ride_id, month_start),
        ).fetchall()

        monthly_averages = [
            {
                "date": row["local_date"],
                "avgWait": row["avg_wait"],
                "samples": row["samples"],
            }
            for row in monthly_rows
        ]

        # 4. Weather series for target_date, aligned to this ride's open-hours window
        if day_all_rows:
            open_start = day_all_rows[0]["recorded_at"]
            open_end = day_all_rows[-1]["recorded_at"]
            weather_rows = conn.execute(
                """
                SELECT recorded_at, temp_f, precip_in, weather_code, condition, is_rain
                FROM weather_history
                WHERE local_date = ?
                  AND recorded_at >= ?
                  AND recorded_at <= ?
                ORDER BY recorded_at ASC
                """,
                (target_date, open_start, open_end),
            ).fetchall()
        else:
            weather_rows = []

        weather_series = [
            {
                "time": row["recorded_at"],
                "tempF": row["temp_f"],
                "precipIn": row["precip_in"],
                "weatherCode": row["weather_code"],
                "condition": row["condition"],
                "isRain": bool(row["is_rain"]),
            }
            for row in weather_rows
        ]

        # 5. Typical day curve & 7x24 heatmap
        typical_curve, typical_label = _build_typical_curve(
            conn, ride_id, target_date, month_start
        )
        heatmap = _build_heatmap(conn, ride_id)

    weather_summary = compute_weather_summary(
        day_all_rows, weather_series, poll_interval_seconds=poll_interval_seconds
    )
    down_spans, uptime_stats = compute_down_spans_and_uptime(
        day_all_rows, poll_interval_seconds=poll_interval_seconds
    )
    rain_spans = compute_rain_spans(
        weather_series, weather_interval_seconds=weather_interval_seconds
    )

    return {
        "rideId": ride_id,
        "day": resolved_day,
        "targetDate": target_date,
        "isToday": target_date == today_str,
        "availableDates": available_dates,
        "storedOperatingHours": stored_operating_hours,
        "dailySeries": daily_series,
        "downSpans": down_spans,
        "rainSpans": rain_spans,
        "uptimeStats": uptime_stats,
        "typicalCurve": typical_curve,
        "typicalCurveLabel": typical_label,
        "heatmap": heatmap,
        "weeklyAverages": weekly_averages,
        "monthlyAverages": monthly_averages,
        "weatherSeries": weather_series,
        "weatherSummary": weather_summary,
    }


# ---------------------------------------------------------------------------
# Alert Log
# ---------------------------------------------------------------------------

def record_alert_log(
    db_path: Path,
    *,
    ride_id: str | None,
    ride_name: str,
    park_name: str,
    alert_type: str,
    title: str,
    message: str,
    status: str,
    error: str | None = None,
    created_at_utc: datetime | None = None,
) -> None:
    now_utc = created_at_utc or datetime.now(timezone.utc)
    now_local = now_utc.astimezone(PARK_TZ)
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO alert_log (
                created_at, local_date, ride_id, ride_name, park_name,
                alert_type, title, message, status, error
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_utc.isoformat(),
                now_local.date().isoformat(),
                ride_id,
                ride_name,
                park_name,
                alert_type,
                title,
                message,
                status,
                error,
            ),
        )
        conn.commit()


def query_alert_log(db_path: Path, limit: int = 100) -> list[dict[str, Any]]:
    with _connect(db_path, row_factory=sqlite3.Row) as conn:
        rows = conn.execute(
            """
            SELECT id, created_at, local_date, ride_id, ride_name, park_name,
                   alert_type, title, message, status, error
            FROM alert_log
            ORDER BY id DESC
            LIMIT ?
            """,
            (max(1, min(limit, 500)),),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "createdAt": r["created_at"],
            "localDate": r["local_date"],
            "rideId": r["ride_id"],
            "rideName": r["ride_name"],
            "parkName": r["park_name"],
            "alertType": r["alert_type"],
            "title": r["title"],
            "message": r["message"],
            "status": r["status"],
            "error": r["error"],
        }
        for r in rows
    ]


def clear_alert_log(db_path: Path) -> int:
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM alert_log")
        conn.commit()
        return cur.rowcount


# ---------------------------------------------------------------------------
# Queue Timers ("I'm In Line!") & Ride Logs (Trip Recap)
# ---------------------------------------------------------------------------

def start_queue_timer(
    db_path: Path,
    *,
    ride_id: str,
    ride_name: str,
    park_id: str,
    park_name: str,
    posted_wait_minutes: int | None,
    started_at_utc: datetime | None = None,
) -> dict[str, Any]:
    now_iso = (started_at_utc or datetime.now(timezone.utc)).isoformat()
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO queue_timers (
                ride_id, ride_name, park_id, park_name, started_at, posted_wait_minutes
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(ride_id) DO UPDATE SET
                ride_name = excluded.ride_name,
                park_id = excluded.park_id,
                park_name = excluded.park_name,
                started_at = excluded.started_at,
                posted_wait_minutes = excluded.posted_wait_minutes
            """,
            (ride_id, ride_name, park_id, park_name, now_iso, posted_wait_minutes),
        )
        conn.commit()
    return {
        "rideId": ride_id,
        "rideName": ride_name,
        "parkId": park_id,
        "parkName": park_name,
        "startedAt": now_iso,
        "postedWaitMinutes": posted_wait_minutes,
    }


def get_active_timers(db_path: Path) -> list[dict[str, Any]]:
    with _connect(db_path, row_factory=sqlite3.Row) as conn:
        rows = conn.execute(
            """
            SELECT ride_id, ride_name, park_id, park_name, started_at, posted_wait_minutes
            FROM queue_timers
            ORDER BY started_at ASC
            """
        ).fetchall()
    return [
        {
            "rideId": r["ride_id"],
            "rideName": r["ride_name"],
            "parkId": r["park_id"],
            "parkName": r["park_name"],
            "startedAt": r["started_at"],
            "postedWaitMinutes": r["posted_wait_minutes"],
        }
        for r in rows
    ]


def cancel_queue_timer(db_path: Path, ride_id: str) -> bool:
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM queue_timers WHERE ride_id = ?", (ride_id,))
        conn.commit()
        return cur.rowcount > 0


def finish_queue_timer(
    db_path: Path,
    ride_id: str,
    boarded_at_utc: datetime | None = None,
) -> dict[str, Any] | None:
    now_utc = boarded_at_utc or datetime.now(timezone.utc)
    now_local = now_utc.astimezone(PARK_TZ)
    with _connect(db_path, row_factory=sqlite3.Row) as conn:
        timer = conn.execute(
            """
            SELECT ride_id, ride_name, park_id, park_name, started_at, posted_wait_minutes
            FROM queue_timers
            WHERE ride_id = ?
            """,
            (ride_id,),
        ).fetchone()
        if not timer:
            return None

        started_dt = datetime.fromisoformat(timer["started_at"])
        actual_min = round(max(0.1, (now_utc - started_dt).total_seconds() / 60.0), 1)
        cur = conn.execute(
            """
            INSERT INTO ride_logs (
                ride_id, ride_name, park_id, park_name, local_date,
                started_at, boarded_at, posted_wait_minutes, actual_wait_minutes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                timer["ride_id"],
                timer["ride_name"],
                timer["park_id"],
                timer["park_name"],
                now_local.date().isoformat(),
                timer["started_at"],
                now_utc.isoformat(),
                timer["posted_wait_minutes"],
                actual_min,
            ),
        )
        conn.execute("DELETE FROM queue_timers WHERE ride_id = ?", (ride_id,))
        conn.commit()
        return {
            "id": cur.lastrowid,
            "rideId": timer["ride_id"],
            "rideName": timer["ride_name"],
            "parkId": timer["park_id"],
            "parkName": timer["park_name"],
            "localDate": now_local.date().isoformat(),
            "startedAt": timer["started_at"],
            "boardedAt": now_utc.isoformat(),
            "postedWaitMinutes": timer["posted_wait_minutes"],
            "actualWaitMinutes": actual_min,
        }


def query_ride_logs(db_path: Path, limit: int = 100) -> list[dict[str, Any]]:
    with _connect(db_path, row_factory=sqlite3.Row) as conn:
        rows = conn.execute(
            """
            SELECT id, ride_id, ride_name, park_id, park_name, local_date,
                   started_at, boarded_at, posted_wait_minutes, actual_wait_minutes
            FROM ride_logs
            ORDER BY id DESC
            LIMIT ?
            """,
            (max(1, min(limit, 500)),),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "rideId": r["ride_id"],
            "rideName": r["ride_name"],
            "parkId": r["park_id"],
            "parkName": r["park_name"],
            "localDate": r["local_date"],
            "startedAt": r["started_at"],
            "boardedAt": r["boarded_at"],
            "postedWaitMinutes": r["posted_wait_minutes"],
            "actualWaitMinutes": r["actual_wait_minutes"],
        }
        for r in rows
    ]


def get_ride_logs_summary(db_path: Path, now_utc: datetime | None = None) -> dict[str, Any]:
    today_str = (now_utc or datetime.now(timezone.utc)).astimezone(PARK_TZ).date().isoformat()
    logs = query_ride_logs(db_path, limit=200)

    def summarize(items: list[dict[str, Any]]) -> dict[str, Any]:
        total_posted = sum(
            i["postedWaitMinutes"] for i in items if isinstance(i.get("postedWaitMinutes"), (int, float))
        )
        total_actual = round(sum(float(i["actualWaitMinutes"]) for i in items), 1)
        comparable = [
            i for i in items if isinstance(i.get("postedWaitMinutes"), (int, float))
        ]
        saved_min = round(
            sum(float(i["postedWaitMinutes"]) - float(i["actualWaitMinutes"]) for i in comparable),
            1,
        )
        return {
            "count": len(items),
            "totalPostedMinutes": round(total_posted, 1),
            "totalActualMinutes": total_actual,
            "savedMinutes": saved_min,
        }

    today_logs = [i for i in logs if i["localDate"] == today_str]
    return {
        "todayDate": today_str,
        "today": summarize(today_logs),
        "allTime": summarize(logs),
        "recentLogs": logs[:25],
    }


def delete_ride_log(db_path: Path, log_id: int) -> bool:
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM ride_logs WHERE id = ?", (log_id,))
        conn.commit()
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Export (CSV / JSON) & Safe Hot Backup (.zip)
# ---------------------------------------------------------------------------

def query_export_rows(
    db_path: Path,
    ride_id: str | None = None,
    ride_name_map: dict[str, str] | None = None,
    park_name_map: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Export wait history joined with nearest weather snapshot (±20 min)."""
    ride_names = ride_name_map or {}
    park_names = park_name_map or {}

    with _connect(db_path, row_factory=sqlite3.Row) as conn:
        if ride_id:
            wait_rows = conn.execute(
                """
                SELECT ride_id, park_id, recorded_at, local_date, local_hour,
                       status, wait_minutes, operating_type
                FROM wait_history
                WHERE ride_id = ?
                ORDER BY recorded_at ASC
                """,
                (ride_id,),
            ).fetchall()
        else:
            wait_rows = conn.execute(
                """
                SELECT ride_id, park_id, recorded_at, local_date, local_hour,
                       status, wait_minutes, operating_type
                FROM wait_history
                ORDER BY recorded_at ASC
                """
            ).fetchall()

        weather_rows = conn.execute(
            """
            SELECT recorded_at, temp_f, precip_in, condition, is_rain
            FROM weather_history
            ORDER BY recorded_at ASC
            """
        ).fetchall()

    weather_parsed: list[tuple[float, Any]] = []
    for w in weather_rows:
        try:
            weather_parsed.append((datetime.fromisoformat(w["recorded_at"]).timestamp(), w))
        except (ValueError, TypeError):
            continue
    weather_keys = [item[0] for item in weather_parsed]

    exported: list[dict[str, Any]] = []
    for row in wait_rows:
        matched_w = None
        if weather_keys:
            try:
                ts = datetime.fromisoformat(row["recorded_at"]).timestamp()
                pos = bisect.bisect_left(weather_keys, ts)
                best_diff = 20 * 60 + 1
                for cand in (pos - 1, pos):
                    if 0 <= cand < len(weather_keys):
                        diff = abs(weather_keys[cand] - ts)
                        if diff < best_diff:
                            best_diff = diff
                            matched_w = weather_parsed[cand][1]
            except (ValueError, TypeError):
                matched_w = None

        rid = row["ride_id"]
        pid = row["park_id"]
        exported.append(
            {
                "recorded_at": row["recorded_at"],
                "local_date": row["local_date"],
                "local_hour": row["local_hour"],
                "park_id": pid,
                "park_name": park_names.get(pid, pid),
                "ride_id": rid,
                "ride_name": ride_names.get(rid, rid),
                "status": row["status"],
                "wait_minutes": row["wait_minutes"],
                "operating_type": row["operating_type"],
                "temp_f": matched_w["temp_f"] if matched_w else None,
                "precip_in": matched_w["precip_in"] if matched_w else None,
                "weather_condition": matched_w["condition"] if matched_w else None,
                "is_rain": bool(matched_w["is_rain"]) if matched_w else None,
            }
        )
    return exported


def create_backup_zip_bytes(db_path: Path, state_file: Path) -> bytes:
    """Create a WAL-consistent hot backup of history.db plus state.json as an in-memory ZIP."""
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp_dir:
        backup_db_path = Path(tmp_dir) / "history.db"
        if db_path.exists():
            src = _connect(db_path)
            dst = sqlite3.connect(backup_db_path)
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()

        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            if backup_db_path.exists():
                zf.write(backup_db_path, arcname="history.db")
            if state_file.exists():
                zf.write(state_file, arcname="state.json")

    return buf.getvalue()

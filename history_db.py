import bisect
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

PARK_TZ = ZoneInfo("America/New_York")
RETENTION_DAYS = 90


def init_db(db_path: Path) -> None:
    """Create the wait_history table and indexes if they do not exist."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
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
) -> bool:
    """Return True if at least one tracked ride is currently within park open hours."""
    now_local = (now_utc or datetime.now(timezone.utc)).astimezone(PARK_TZ)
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
) -> None:
    """Insert one snapshot row per tracked ride using the latest live data."""
    if not tracked_rides:
        return

    now_utc = recorded_at_utc or datetime.now(timezone.utc)
    now_local = now_utc.astimezone(PARK_TZ)
    recorded_at_iso = now_utc.isoformat()
    local_date = now_local.date().isoformat()
    local_hour = now_local.hour

    rows: list[tuple[Any, ...]] = []
    for ride in tracked_rides:
        live = live_data_by_id.get(ride["id"])
        if not live:
            continue

        status = live.get("status") or "UNKNOWN"
        wait_raw = live.get("queue", {}).get("STANDBY", {}).get("waitTime")
        wait_minutes = int(wait_raw) if isinstance(wait_raw, (int, float)) else None
        operating_type = detect_operating_type(live, now_local)
        if operating_type is None:
            continue

        rows.append(
            (
                ride["id"],
                ride["parkId"],
                recorded_at_iso,
                local_date,
                local_hour,
                status,
                wait_minutes,
                operating_type,
            )
        )

    if not rows:
        return

    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO wait_history (
                ride_id, park_id, recorded_at, local_date, local_hour,
                status, wait_minutes, operating_type
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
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
    with sqlite3.connect(db_path) as conn:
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
    """Delete wait and weather history rows older than `days` days."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with sqlite3.connect(db_path) as conn:
        cur = conn.execute("DELETE FROM wait_history WHERE recorded_at < ?", (cutoff,))
        conn.execute("DELETE FROM weather_history WHERE recorded_at < ?", (cutoff,))
        conn.commit()
        return cur.rowcount


def query_ride_history(
    db_path: Path, ride_id: str, day: str = "today"
) -> dict[str, Any]:
    """Return daily open-hours series, 7-day period averages, and 30-day daily averages."""
    now_local = datetime.now(PARK_TZ)
    target_date = (
        (now_local.date() - timedelta(days=1)).isoformat()
        if day == "yesterday"
        else now_local.date().isoformat()
    )
    week_start = (now_local.date() - timedelta(days=6)).isoformat()
    month_start = (now_local.date() - timedelta(days=29)).isoformat()

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row

        # 1. Single day full open-hours series (only OPERATING samples during open hours)
        daily_rows = conn.execute(
            """
            SELECT recorded_at, wait_minutes, operating_type
            FROM wait_history
            WHERE ride_id = ?
              AND local_date = ?
              AND status = 'OPERATING'
              AND wait_minutes IS NOT NULL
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
            for row in daily_rows
        ]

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

        # Also fetch all open-hours samples (including DOWN) for target_date to compute weather correlation
        day_all_rows = conn.execute(
            """
            SELECT recorded_at, status, wait_minutes
            FROM wait_history
            WHERE ride_id = ?
              AND local_date = ?
              AND operating_type IS NOT NULL
            ORDER BY recorded_at ASC
            """,
            (ride_id, target_date),
        ).fetchall()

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

    weather_summary = compute_weather_summary(day_all_rows, weather_series)

    return {
        "rideId": ride_id,
        "day": day,
        "targetDate": target_date,
        "dailySeries": daily_series,
        "weeklyAverages": weekly_averages,
        "monthlyAverages": monthly_averages,
        "weatherSeries": weather_series,
        "weatherSummary": weather_summary,
    }


def compute_weather_summary(
    day_all_rows: list[Any], weather_series: list[dict[str, Any]]
) -> dict[str, Any]:
    """Correlate open-hours wait/down samples with nearest weather snapshot (±20 min)."""
    temps = [w["tempF"] for w in weather_series if isinstance(w.get("tempF"), (int, float))]
    rain_samples = sum(1 for w in weather_series if w.get("isRain"))

    if not weather_series or not day_all_rows:
        return {
            "avgWaitDry": None,
            "avgWaitRain": None,
            "tempMin": round(min(temps), 1) if temps else None,
            "tempMax": round(max(temps), 1) if temps else None,
            "downDuringRainMinutes": 0,
            "rainSamples": rain_samples,
        }

    weather_ts: list[tuple[float, bool]] = []
    for w in weather_series:
        try:
            ts = datetime.fromisoformat(w["time"]).timestamp()
            weather_ts.append((ts, bool(w["isRain"])))
        except ValueError:
            continue

    if not weather_ts:
        return {
            "avgWaitDry": None,
            "avgWaitRain": None,
            "tempMin": round(min(temps), 1) if temps else None,
            "tempMax": round(max(temps), 1) if temps else None,
            "downDuringRainMinutes": 0,
            "rainSamples": rain_samples,
        }

    ts_keys = [item[0] for item in weather_ts]
    dry_waits: list[int] = []
    rain_waits: list[int] = []
    down_during_rain = 0

    for row in day_all_rows:
        try:
            sample_ts = datetime.fromisoformat(row["recorded_at"]).timestamp()
        except ValueError:
            continue

        idx = bisect.bisect_left(ts_keys, sample_ts)
        best_idx = None
        best_diff = 20 * 60 + 1
        for candidate in (idx - 1, idx):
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
            down_during_rain += 1

    return {
        "avgWaitDry": round(sum(dry_waits) / len(dry_waits), 1) if dry_waits else None,
        "avgWaitRain": round(sum(rain_waits) / len(rain_waits), 1) if rain_waits else None,
        "tempMin": round(min(temps), 1) if temps else None,
        "tempMax": round(max(temps), 1) if temps else None,
        "downDuringRainMinutes": down_during_rain,
        "rainSamples": rain_samples,
    }

"""Top-nav counters shown on every page (REQ-020).

`nav_counts()` returns the figures the base template renders in the top nav:
review/unknown queue sizes, unnamed segments, today's PlantNet quota usage,
and whether an ingest is currently active. All counters are zero on an empty
DB.
"""

from __future__ import annotations

import datetime
import json
import sqlite3
from pathlib import Path

# How many frames the nav photo strip shows.
_STRIP_FRAMES = 20

# Job statuses that mean an ingest is in progress - while any job is in one of
# these, editor writes are unsafe (a run rewrites mentions/candidates/
# observations) so the editor pages show a "wait" banner. (render/compile
# statuses were dropped 2026-05-17 with the render pipeline.)
_ACTIVE_JOB_STATUSES = (
    "queued", "transcribing", "parsing", "validating", "resolving",
    "locating", "writing",
)


def nav_counts(
    conn: sqlite3.Connection, plantnet_daily_limit: int = 500
) -> dict[str, int]:
    """Compute the top-nav counters from current DB state.

    - review:   observations awaiting visual review (status needs_review)
    - unknown:  observations with no identity yet (status needs_id)
    - segments: location_segments not yet assigned a named location
    - quota:    PlantNet requests made today (UTC)
    - ingest_active: count of jobs currently running a pipeline (drives the
      editor "wait" banner)
    """

    def scalar(sql: str, params: tuple = ()) -> int:
        return conn.execute(sql, params).fetchone()[0]

    today = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d")
    quota_row = conn.execute(
        "SELECT requests_made FROM plantnet_quota WHERE date_utc = ?", (today,)
    ).fetchone()
    quota_used = quota_row[0] if quota_row else 0

    # PlantNet daily-quota warning level - the app has no quota page; instead
    # a banner appears once usage crosses half / 80% / the full limit.
    frac = quota_used / plantnet_daily_limit if plantnet_daily_limit else 0
    if frac >= 1.0:
        quota_level = "full"
    elif frac >= 0.8:
        quota_level = "high"
    elif frac >= 0.5:
        quota_level = "half"
    else:
        quota_level = ""

    return {
        "review": scalar(
            "SELECT COUNT(*) FROM plant_observations WHERE status = 'needs_review'"
        ),
        "unknown": scalar(
            "SELECT COUNT(*) FROM plant_observations WHERE status = 'needs_id'"
        ),
        "segments": scalar(
            "SELECT COUNT(*) FROM location_segments WHERE location_id IS NULL"
        ),
        "quota": quota_used,
        "quota_limit": plantnet_daily_limit,
        "quota_level": quota_level,
        "ingest_active": scalar(
            "SELECT COUNT(*) FROM jobs WHERE status IN "
            f"({','.join('?' * len(_ACTIVE_JOB_STATUSES))})",
            _ACTIVE_JOB_STATUSES,
        ),
    }


def nav_strip_frames(conn: sqlite3.Connection, cache_root: Path) -> list[str]:
    """`/frames/{run_id}/{ts_ms}` URLs for the nav photo strip (T-53).

    Cached frames of confident (`auto_confirm`) observations - one per plant
    (so no plant repeats) and round-robined across runs (so the strip spreads
    over videos, not draining the newest). Only frames already extracted to
    the cache are returned, so the strip never shows a broken image; it does
    not extract on demand. Cheap enough for every page - one indexed query.

    A plant's chosen thumbnail observation (T-60, the "shuffle photos"
    button) is preferred when its frame is already cached, so reshuffling
    visibly reaches the strip too.
    """
    rows = conn.execute(
        "SELECT id, run_id, timestamp_s, plant_id FROM plant_observations "
        "WHERE status = 'auto_confirm' AND timestamp_s IS NOT NULL "
        "ORDER BY run_id DESC, id DESC"
    ).fetchall()
    # The chosen thumbnail observation per plant, if any (T-60).
    chosen = {
        r["id"]: r["thumbnail_observation_id"]
        for r in conn.execute(
            "SELECT id, thumbnail_observation_id FROM plants "
            "WHERE thumbnail_observation_id IS NOT NULL"
        ).fetchall()
    }

    def is_cached(run_id: int, ts_ms: int) -> bool:
        return (cache_root / str(run_id) / "glance"
                / f"frame_{ts_ms:07d}.jpg").exists()

    # One cached frame per plant. A plant's chosen thumbnail observation wins
    # when its frame is cached, so "shuffle photos" reaches the strip; else
    # the most recent cached frame (rows are newest-first).
    per_plant: dict[int, tuple[int, int]] = {}   # plant_id -> (run_id, ts_ms)
    for r in rows:
        ts_ms = int(r["timestamp_s"] * 1000)
        if not is_cached(r["run_id"], ts_ms):
            continue
        plant = r["plant_id"]
        is_chosen = r["id"] == chosen.get(plant)
        if plant not in per_plant or is_chosen:
            per_plant[plant] = (r["run_id"], ts_ms)

    # Use the persisted shuffle order when present (written by shuffle_all_thumbnails),
    # so the strip changes visibly after a shuffle rather than always showing
    # the same plants in run_id DESC order.
    order_row = conn.execute(
        "SELECT value FROM app_settings WHERE key = 'nav_strip_plant_order'"
    ).fetchone()
    if order_row and order_row["value"]:
        saved_order: list[int] = json.loads(order_row["value"])
        ordered_items = [(pid, per_plant[pid]) for pid in saved_order if pid in per_plant]
        # Any plants not in the saved order (added after last shuffle) go at the end.
        saved_set = set(saved_order)
        ordered_items += [(pid, ref) for pid, ref in per_plant.items() if pid not in saved_set]
    else:
        ordered_items = list(per_plant.items())

    urls: list[str] = []
    for pid, (run_id, ts_ms) in ordered_items:
        if len(urls) >= _STRIP_FRAMES:
            break
        urls.append(f"/frames/{run_id}/{ts_ms}")
    return urls

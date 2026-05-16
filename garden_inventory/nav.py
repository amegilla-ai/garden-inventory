"""Top-nav counters shown on every page (REQ-020).

`nav_counts()` returns the seven figures the base template renders in the top
nav: review/unknown queue sizes, unnamed segments, render count, and today's
PlantNet quota usage. All counters are zero on an empty DB.
"""

from __future__ import annotations

import datetime
import sqlite3


def nav_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Compute the top-nav counters from current DB state.

    - review:   observations awaiting visual review (status needs_review)
    - unknown:  observations with no identity yet (status needs_id)
    - segments: location_segments not yet assigned a named location
    - renders:  total render outputs
    - quota:    PlantNet requests made today (UTC)
    """

    def scalar(sql: str, params: tuple = ()) -> int:
        return conn.execute(sql, params).fetchone()[0]

    today = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d")
    quota_row = conn.execute(
        "SELECT requests_made FROM plantnet_quota WHERE date_utc = ?", (today,)
    ).fetchone()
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
        "renders": scalar("SELECT COUNT(*) FROM renders"),
        "quota": quota_row[0] if quota_row else 0,
    }

"""Top-nav counters shown on every page (REQ-020).

`nav_counts()` returns the figures the base template renders in the top nav:
review/unknown queue sizes, unnamed segments, today's PlantNet quota usage,
and whether an ingest is currently active. All counters are zero on an empty
DB.
"""

from __future__ import annotations

import datetime
import sqlite3

# Job statuses that mean an ingest is in progress - while any job is in one of
# these, editor writes are unsafe (a run rewrites mentions/candidates/
# observations) so the editor pages show a "wait" banner. (render/compile
# statuses were dropped 2026-05-17 with the render pipeline.)
_ACTIVE_JOB_STATUSES = (
    "queued", "transcribing", "parsing", "validating", "resolving",
    "locating", "writing",
)


def nav_counts(conn: sqlite3.Connection) -> dict[str, int]:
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
        "quota": quota_row[0] if quota_row else 0,
        "ingest_active": scalar(
            "SELECT COUNT(*) FROM jobs WHERE status IN "
            f"({','.join('?' * len(_ACTIVE_JOB_STATUSES))})",
            _ACTIVE_JOB_STATUSES,
        ),
    }

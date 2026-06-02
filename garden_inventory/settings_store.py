"""Per-installation values backed by the `app_settings` table (T-63, REQ-051).

Replaces the env vars `GARDEN_AREA_SQM` and `PLANTNET_API_KEY`. Every call
site that needs one of these values reads it through here; the env vars
are no longer the source of truth.

A one-shot `bootstrap_from_env(conn)` runs on app startup. For each
known setting, if the row is missing it copies any env value present into
the table - so an existing dev `.env` is not lost when the migration
lands. After bootstrap, the env is never read again.
"""

from __future__ import annotations

import datetime as _dt
import os
import sqlite3

# The two keys we currently store. Order matters only for stability in tests.
_KEYS = ("garden_area_sqm", "plantnet_api_key")

# The env vars the one-shot bootstrap looks at the first time each key is
# missing from app_settings.
_ENV_FOR_KEY = {
    "garden_area_sqm": "GARDEN_AREA_SQM",
    "plantnet_api_key": "PLANTNET_API_KEY",
}


def _get_raw(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute(
        "SELECT value FROM app_settings WHERE key = ?", (key,)
    ).fetchone()
    return row["value"] if row else None


def set_setting(conn: sqlite3.Connection, key: str, value: str | None) -> None:
    """Upsert a setting. Empty string clears the value (stored as NULL) so
    callers don't have to special-case 'clear vs set'."""
    now = _dt.datetime.now().isoformat(timespec="seconds")
    stored = value if value else None
    conn.execute(
        "INSERT INTO app_settings(key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
        "updated_at = excluded.updated_at",
        (key, stored, now),
    )
    conn.commit()


def get_garden_area_sqm(conn: sqlite3.Connection) -> float:
    """Cultivated area in square metres. 0.0 when unset (the value the
    biodiversity helpers treat as 'no area'). Bad input is also 0.0."""
    raw = _get_raw(conn, "garden_area_sqm")
    if not raw:
        return 0.0
    try:
        return float(raw)
    except ValueError:
        return 0.0


def get_plantnet_api_key(conn: sqlite3.Connection) -> str | None:
    """The PlantNet API key, or None if unset. Callers should treat None as
    'PlantNet disabled' (manual-add hides the Identify button, etc.)."""
    raw = _get_raw(conn, "plantnet_api_key")
    return raw or None


def bootstrap_from_env(conn: sqlite3.Connection) -> None:
    """Seed any missing setting from its legacy env var.

    Runs once on app startup. Only writes when a key has no row yet, so
    user edits through /settings always win over an env value the next
    time around. After this runs the env is never consulted again.
    """
    for key in _KEYS:
        existing = conn.execute(
            "SELECT 1 FROM app_settings WHERE key = ?", (key,)
        ).fetchone()
        if existing is not None:
            continue
        env_name = _ENV_FOR_KEY.get(key)
        if env_name is None:
            continue
        env_value = os.environ.get(env_name)
        if env_value is None or env_value == "":
            continue
        set_setting(conn, key, env_value)

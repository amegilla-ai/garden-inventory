"""Representative-frame selection for plant and zone thumbnails (T-60, T-61).

A thumbnail is one observation's video frame *or* a user-pinned photo of
that observation (REQ-049). Each plant has, in priority order:

1. A pinned user photo (`observation_photos.is_pinned_for_plant=1`) - serves
   from `/observation-photos/{id}`.
2. The `thumbnail_observation_id` chosen by the shuffle/pick UI - the video
   frame for that observation, served from `/frames/{run}/{ts_ms}`.
3. The default - the most recent framed live observation.

The picker returns absolute URLs (not bare `run/ts_ms` refs) so a pinned
photo and a video-frame crop can share the same value.

Zones do not have user-uploaded photos in v1 - REQ-049 is per-observation,
and zones do not own observations directly. Zones use only steps 2-3.
"""

from __future__ import annotations

import json
import random

# A live observation that has a usable frame timestamp.
_FRAMED = (
    "o.status != 'superseded' "
    "AND COALESCE(pl.timestamp_s, o.timestamp_s) IS NOT NULL"
)
_FRAME_REF = (
    "o.run_id || '/' || "
    "CAST(ROUND(COALESCE(pl.timestamp_s, o.timestamp_s) * 1000) AS INTEGER)"
)


def _frame_url(ref: str | None) -> str | None:
    return f"/frames/{ref}" if ref else None


def _ref_by_observation(conn, obs_id: int) -> str | None:
    """The frame_ref for one observation id, or None if it is not framed."""
    row = conn.execute(
        f"SELECT {_FRAME_REF} AS ref FROM plant_observations o "
        "LEFT JOIN placements pl ON pl.mention_id = o.mention_id "
        f"WHERE o.id = ? AND {_FRAMED}",
        (obs_id,),
    ).fetchone()
    return row["ref"] if row else None


def plant_frame_refs(conn) -> dict[int, str]:
    """`{plant_id: snapshot_url}` for every plant with a usable snapshot.

    Priority: a pinned user photo overrides; otherwise the chosen video-frame
    thumbnail; otherwise the most recent framed observation. Values are
    absolute URLs - `/observation-photos/{id}` or `/frames/{run}/{ts_ms}`.
    """
    refs: dict[int, str] = {}
    # Default: most recent framed observation per plant.
    for r in conn.execute(
        f"""
        SELECT o.plant_id, {_FRAME_REF} AS ref
        FROM plant_observations o
        LEFT JOIN placements pl ON pl.mention_id = o.mention_id
        WHERE {_FRAMED}
        ORDER BY o.created_at DESC, o.id DESC
        """
    ).fetchall():
        refs.setdefault(r["plant_id"], _frame_url(r["ref"]))
    # Override with the chosen thumbnail where one is set and still framed.
    for r in conn.execute(
        "SELECT id, thumbnail_observation_id FROM plants "
        "WHERE thumbnail_observation_id IS NOT NULL"
    ).fetchall():
        chosen = _ref_by_observation(conn, r["thumbnail_observation_id"])
        if chosen is not None:
            refs[r["id"]] = _frame_url(chosen)
    # Top priority: a pinned user photo (REQ-049).
    for r in conn.execute(
        "SELECT o.plant_id, op.id AS photo_id "
        "FROM observation_photos op "
        "JOIN plant_observations o ON o.id = op.observation_id "
        "WHERE op.is_pinned_for_plant = 1 AND o.plant_id IS NOT NULL"
    ).fetchall():
        refs[r["plant_id"]] = f"/observation-photos/{r['photo_id']}"
    return refs


def zone_frame_refs(conn) -> dict[int, str]:
    """`{location_id: snapshot_url}` for every zone with a framed observation.

    The chosen thumbnail observation when set and still valid, else the most
    recent framed observation in the zone. Zones have no user-uploaded photo
    layer in v1.
    """
    refs: dict[int, str] = {}
    for r in conn.execute(
        f"""
        SELECT o.location_id, {_FRAME_REF} AS ref
        FROM plant_observations o
        LEFT JOIN placements pl ON pl.mention_id = o.mention_id
        WHERE {_FRAMED} AND o.location_id IS NOT NULL
        ORDER BY o.created_at DESC, o.id DESC
        """
    ).fetchall():
        refs.setdefault(r["location_id"], _frame_url(r["ref"]))
    for r in conn.execute(
        "SELECT id, thumbnail_observation_id FROM locations "
        "WHERE thumbnail_observation_id IS NOT NULL"
    ).fetchall():
        chosen = _ref_by_observation(conn, r["thumbnail_observation_id"])
        if chosen is not None:
            refs[r["id"]] = _frame_url(chosen)
    return refs


def _framed_observations(conn, column: str, owner_id: int) -> list[int]:
    """Live, framed observation ids for one plant (column 'plant_id') or zone
    (column 'location_id')."""
    return [
        r["id"]
        for r in conn.execute(
            f"SELECT o.id FROM plant_observations o "
            "LEFT JOIN placements pl ON pl.mention_id = o.mention_id "
            f"WHERE o.{column} = ? AND {_FRAMED}",
            (owner_id,),
        ).fetchall()
    ]


def shuffle_plant_thumbnail(conn, plant_id: int) -> bool:
    """Pick a random framed observation of `plant_id` as its thumbnail.

    Returns True if a choice was made. A different observation from the
    current one is preferred so the button visibly changes the photo; with
    only one framed observation that one is kept.
    """
    obs = _framed_observations(conn, "plant_id", plant_id)
    if not obs:
        return False
    current = conn.execute(
        "SELECT thumbnail_observation_id FROM plants WHERE id = ?",
        (plant_id,),
    ).fetchone()
    pool = [o for o in obs if o != (current and current[0])] or obs
    conn.execute(
        "UPDATE plants SET thumbnail_observation_id = ? WHERE id = ?",
        (random.choice(pool), plant_id),
    )
    return True


def shuffle_zone_thumbnail(conn, location_id: int) -> bool:
    """Pick a random framed observation in `location_id` as its thumbnail."""
    obs = _framed_observations(conn, "location_id", location_id)
    if not obs:
        return False
    current = conn.execute(
        "SELECT thumbnail_observation_id FROM locations WHERE id = ?",
        (location_id,),
    ).fetchone()
    pool = [o for o in obs if o != (current and current[0])] or obs
    conn.execute(
        "UPDATE locations SET thumbnail_observation_id = ? WHERE id = ?",
        (random.choice(pool), location_id),
    )
    return True


def shuffle_all_thumbnails(conn) -> None:
    """Reshuffle every plant's and zone's thumbnail and randomise the nav strip order."""
    plant_ids = [r["id"] for r in conn.execute("SELECT id FROM plants").fetchall()]
    for pid in plant_ids:
        shuffle_plant_thumbnail(conn, pid)
    for r in conn.execute("SELECT id FROM locations").fetchall():
        shuffle_zone_thumbnail(conn, r["id"])
    # Persist a new random plant order so the nav strip changes on shuffle.
    random.shuffle(plant_ids)
    now = __import__("datetime").datetime.now().isoformat(timespec="seconds")
    conn.execute(
        "INSERT INTO app_settings(key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
        "updated_at = excluded.updated_at",
        ("nav_strip_plant_order", json.dumps(plant_ids), now),
    )
    conn.commit()

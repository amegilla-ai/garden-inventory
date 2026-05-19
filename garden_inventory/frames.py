"""Representative-frame selection for plant and zone thumbnails (T-60).

A thumbnail is one observation's video frame. Each plant and each zone has a
*default* pick - its most recent framed live observation - and an optional
*chosen* pick saved by the "shuffle photo" button. The chosen observation
wins when it is set and still a live, framed observation; otherwise the
default stands.

`frame_ref` is `"{run_id}/{ts_ms}"`, ready for the `GET /frames/...` route;
the frame timestamp prefers the placement timestamp (a nudged frame) over the
observation's own.
"""

from __future__ import annotations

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
    """`{plant_id: frame_ref}` for every plant with a framed observation -
    the chosen thumbnail observation when set and still valid, else the most
    recent framed observation."""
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
        refs.setdefault(r["plant_id"], r["ref"])
    # Override with the chosen thumbnail where one is set and still framed.
    for r in conn.execute(
        "SELECT id, thumbnail_observation_id FROM plants "
        "WHERE thumbnail_observation_id IS NOT NULL"
    ).fetchall():
        chosen = _ref_by_observation(conn, r["thumbnail_observation_id"])
        if chosen is not None:
            refs[r["id"]] = chosen
    return refs


def zone_frame_refs(conn) -> dict[int, str]:
    """`{location_id: frame_ref}` for every zone with a framed observation -
    the chosen thumbnail observation when set and still valid, else the most
    recent framed observation in the zone."""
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
        refs.setdefault(r["location_id"], r["ref"])
    for r in conn.execute(
        "SELECT id, thumbnail_observation_id FROM locations "
        "WHERE thumbnail_observation_id IS NOT NULL"
    ).fetchall():
        chosen = _ref_by_observation(conn, r["thumbnail_observation_id"])
        if chosen is not None:
            refs[r["id"]] = chosen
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
    """Reshuffle every plant's and zone's thumbnail in one pass."""
    for r in conn.execute("SELECT id FROM plants").fetchall():
        shuffle_plant_thumbnail(conn, r["id"])
    for r in conn.execute("SELECT id FROM locations").fetchall():
        shuffle_zone_thumbnail(conn, r["id"])

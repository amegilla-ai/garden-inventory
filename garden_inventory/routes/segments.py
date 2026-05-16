"""Segments-to-name editor view (REQ-007, REQ-013).

An unnamed segment is a `location_segments` row with `location_id = NULL` -
the span before the speaker named any zone (see design 5.3). This view lists
them and lets the user name each one.

Naming a segment: get-or-create the `locations` row (exact normalised match,
no fuzzy logic), set the segment's `location_id`, re-attribute every
observation tied to a mention in that segment, then recompute that location's
inventory and presence.
"""

from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.server import render
from garden_inventory.stages.inventory import recompute_inventory
from garden_inventory.stages.parse import _get_or_create_location

router = APIRouter()


@router.get("/segments", response_class=HTMLResponse, name="segments")
def segments(request: Request) -> HTMLResponse:
    """List unnamed segments: video, timestamp span, plant-mention count."""
    conn = connect(get_settings().db_path)
    try:
        rows = conn.execute(
            """
            SELECT s.id, s.run_id, s.start_s, s.end_s,
                   v.filename AS video_filename,
                   (SELECT COUNT(*) FROM mentions m WHERE m.segment_id = s.id)
                       AS plant_count
            FROM location_segments s
            JOIN runs r ON r.id = s.run_id
            LEFT JOIN videos v ON v.id = r.video_id
            WHERE s.location_id IS NULL
            ORDER BY s.run_id, s.ordinal
            """
        ).fetchall()
        locations = conn.execute(
            "SELECT name FROM locations ORDER BY name"
        ).fetchall()
    finally:
        conn.close()
    return render(
        request, "segments.html",
        segments=rows, location_names=[r["name"] for r in locations],
    )


@router.post("/segments/{segment_id}/name", name="segment_name")
async def segment_name(
    segment_id: int, location_name: str = Form(...)
) -> RedirectResponse:
    """Name an unnamed segment and cascade the new location to its observations.

    Re-attributes every observation whose mention sits in this segment, then
    recomputes the location so the dashboard counters and inventory update.
    """
    name = location_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="location name is required")

    conn = connect(get_settings().db_path)
    try:
        seg = conn.execute(
            "SELECT id, location_id FROM location_segments WHERE id = ?",
            (segment_id,),
        ).fetchone()
        if seg is None:
            raise HTTPException(status_code=404, detail=f"no segment {segment_id}")
        if seg["location_id"] is not None:
            raise HTTPException(
                status_code=409, detail="segment is already named"
            )

        location_id = _get_or_create_location(conn, name)
        conn.execute(
            "UPDATE location_segments SET location_id = ? WHERE id = ?",
            (location_id, segment_id),
        )
        # Re-attribute observations: their location_id was copied from the
        # segment at write time and is NULL until the segment is named.
        conn.execute(
            """
            UPDATE plant_observations SET location_id = ?
            WHERE mention_id IN (
                SELECT id FROM mentions WHERE segment_id = ?
            )
            """,
            (location_id, segment_id),
        )
        conn.commit()

        settings = get_settings()
        recompute_inventory(
            conn, [location_id],
            settings.not_visible_days, settings.possibly_gone_days,
        )
        conn.commit()
    finally:
        conn.close()
    return RedirectResponse(url="/segments", status_code=303)

"""Collection scorecard route (REQ-042).

Scores the garden against the benchmarks botanical institutions use for living
collections - family breadth, pure-species share, and threatened taxa. The
dashboard shows a summary of this; `/scorecard` is the full page with the
benchmark table and explanation.

Reuses the dashboard's `_inventory_rows` for the live inventory; the scoring
is `biodiversity.scorecard`.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from garden_inventory import biodiversity, reports
from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.frames import plant_frame_refs
from garden_inventory.routes.dashboard import _inventory_rows
from garden_inventory.server import render

router = APIRouter()


@router.get("/scorecard", response_class=HTMLResponse, name="scorecard")
def scorecard(
    request: Request,
    visible_only: bool = False,
    min_conf: float = 0.0,
) -> HTMLResponse:
    """The collection scored against institutional benchmarks."""
    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        rows = _inventory_rows(conn, visible_only=visible_only, min_conf=min_conf)
        from garden_inventory.settings_store import get_garden_area_sqm
        garden_area_sqm = get_garden_area_sqm(conn)
    finally:
        conn.close()

    score = biodiversity.scorecard(rows, min_conf, garden_area_sqm)
    return render(
        request, "scorecard.html",
        score=score,
        visible_only=visible_only,
        min_conf=min_conf,
    )


@router.get("/scorecard/threatened", response_class=HTMLResponse,
            name="threatened_list")
def threatened_list(request: Request) -> HTMLResponse:
    """The plants behind the Threatened Taxa benchmark (REQ-042).

    One row per plant whose IUCN Red List category is a threatened class,
    most-threatened first. Linked from the scorecard's Threatened Taxa figure.

    Restricted to the live inventory - the same collection the scorecard
    summary counts. A plant with a threatened status but no current inventory
    presence (all its observations deleted / re-attributed) is not part of the
    collection and would otherwise make this list disagree with the dashboard.
    """
    conn = connect(get_settings().db_path)
    try:
        rows = _inventory_rows(conn, visible_only=False, min_conf=0.0)
        frame_refs = plant_frame_refs(conn)
    finally:
        conn.close()

    plants = reports.threatened_plants(rows)
    for p in plants:
        # The list template keys the thumbnail and detail link on `id`.
        p["id"] = p["plant_id"]
        p["frame_ref"] = frame_refs.get(p["plant_id"])
    return render(request, "threatened_list.html", plants=plants)

"""Collection scorecard route (REQ-042).

Scores the garden against the benchmarks botanical institutions use for living
collections - taxa-to-plant ratio, family breadth, pure-species share, and
threatened taxa. The dashboard shows a summary of this; `/scorecard` is the
full page with the benchmark table and explanation.

Reuses the dashboard's `_inventory_rows` for the live inventory; the scoring
is `biodiversity.scorecard`.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from garden_inventory import biodiversity
from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.models import Plant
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
    conn = connect(get_settings().db_path)
    try:
        rows = _inventory_rows(conn, visible_only=visible_only, min_conf=min_conf)
    finally:
        conn.close()

    score = biodiversity.scorecard(rows, min_conf)
    return render(
        request, "scorecard.html",
        score=score,
        visible_only=visible_only,
        min_conf=min_conf,
    )


# IUCN categories the Threatened Taxa benchmark counts (mirrors biodiversity).
_THREATENED = ("NT", "VU", "EN", "CR", "EW", "EX")

# Human-readable IUCN category names for the threatened-taxa list.
_IUCN_LABEL = {
    "NT": "Near Threatened", "VU": "Vulnerable", "EN": "Endangered",
    "CR": "Critically Endangered", "EW": "Extinct in the Wild",
    "EX": "Extinct",
}


@router.get("/scorecard/threatened", response_class=HTMLResponse,
            name="threatened_list")
def threatened_list(request: Request) -> HTMLResponse:
    """The plants behind the Threatened Taxa benchmark (REQ-042).

    One row per plant whose IUCN Red List category is a threatened class,
    most-threatened first. Linked from the scorecard's Threatened Taxa figure.

    Restricted to plants present in `inventory_state` - the same live
    collection the scorecard summary counts. A plant row with a threatened
    status but no current inventory presence (e.g. all its observations were
    deleted or re-attributed) is not part of the collection and would
    otherwise make this list disagree with the dashboard's count.
    """
    conn = connect(get_settings().db_path)
    try:
        rows = conn.execute(
            "SELECT DISTINCT p.id, p.genus, p.species, p.cultivar, "
            "p.common_name, p.iucn_category, "
            # A representative frame: the plant's most recent framed live
            # observation, as "{run_id}/{ts_ms}" for the /frames route.
            "(SELECT o.run_id || '/' || "
            "        CAST(ROUND(COALESCE(pl.timestamp_s, o.timestamp_s) "
            "                   * 1000) AS INTEGER) "
            "   FROM plant_observations o "
            "   LEFT JOIN placements pl ON pl.mention_id = o.mention_id "
            "   WHERE o.plant_id = p.id AND o.status != 'superseded' "
            "     AND COALESCE(pl.timestamp_s, o.timestamp_s) IS NOT NULL "
            "   ORDER BY o.created_at DESC, o.id DESC LIMIT 1) AS frame_ref "
            "FROM plants p JOIN inventory_state i ON i.plant_id = p.id "
            f"WHERE p.iucn_category IN ({','.join('?' * len(_THREATENED))})",
            _THREATENED,
        ).fetchall()
    finally:
        conn.close()

    # Order most-threatened first.
    severity = {c: i for i, c in enumerate(reversed(_THREATENED))}
    plants = sorted(
        (
            {
                "id": r["id"],
                "display_name": Plant(
                    genus=r["genus"], species=r["species"],
                    cultivar=r["cultivar"],
                ).display_name,
                "common_name": r["common_name"],
                "category": r["iucn_category"],
                "category_label": _IUCN_LABEL.get(
                    r["iucn_category"], r["iucn_category"]),
                "frame_ref": r["frame_ref"],
            }
            for r in rows
        ),
        key=lambda p: severity.get(p["category"], 0),
    )
    return render(request, "threatened_list.html", plants=plants)

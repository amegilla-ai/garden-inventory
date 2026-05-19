"""Native-regions drill-down page (T-53).

`GET /diversity/regions` lists the 9 TDWG Level-1 botanical continents - the
ones the collection draws from with their plants, the ones it does not as
"not represented". It is the one diversity view a flat plant table cannot
give (it shows continents with zero plants); genera / species / cultivars /
families are covered by the sortable `/plants` table instead.

Reuses the dashboard's `_inventory_rows` for the live inventory.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.routes.dashboard import _inventory_rows
from garden_inventory.server import render
from garden_inventory.taxonomy import _TDWG_LEVEL1

router = APIRouter()


def _plant_frames(conn) -> dict[int, str]:
    """A representative frame per plant, as `{plant_id: "run/ts_ms"}` for the
    /frames route - the plant's most recent framed live observation."""
    frames: dict[int, str] = {}
    for r in conn.execute(
        """
        SELECT o.plant_id,
               o.run_id || '/' ||
               CAST(ROUND(COALESCE(pl.timestamp_s, o.timestamp_s) * 1000)
                    AS INTEGER) AS frame_ref
        FROM plant_observations o
        LEFT JOIN placements pl ON pl.mention_id = o.mention_id
        WHERE o.status != 'superseded'
          AND COALESCE(pl.timestamp_s, o.timestamp_s) IS NOT NULL
        ORDER BY o.created_at DESC, o.id DESC
        """
    ).fetchall():
        frames.setdefault(r["plant_id"], r["frame_ref"])
    return frames


@router.get("/diversity/regions", response_class=HTMLResponse,
            name="diversity_regions")
def diversity_regions(request: Request) -> HTMLResponse:
    """The 9 botanical continents, the plants from each, and which are absent."""
    conn = connect(get_settings().db_path)
    try:
        rows = _inventory_rows(conn, visible_only=False, min_conf=0.0)
        plant_frames = _plant_frames(conn)
    finally:
        conn.close()

    # Group plants by native region; dedup on plant_id so a plant in several
    # locations counts once per region.
    groups: dict[str, dict[int, dict]] = {}
    for r in rows:
        r["frame_ref"] = plant_frames.get(r["plant_id"])
        for region in r["native_regions"] or []:
            groups.setdefault(region, {})[r["plant_id"]] = r

    members = [
        {
            "label": region,
            "plants": sorted(plants.values(), key=lambda p: p["display_name"]),
            "missing": False,
        }
        for region, plants in sorted(groups.items())
    ]
    # Fold in the continents the collection does not reach.
    for code in sorted(_TDWG_LEVEL1):
        if code not in groups:
            members.append({"label": code, "plants": [], "missing": True})

    return render(
        request, "diversity_detail.html",
        title="Native regions", members=members, dimension="regions",
    )

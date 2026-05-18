"""Metric drill-down pages (T-53).

`GET /diversity/{dimension}` lists the members behind a dashboard metric and
the plants in each - the page you reach by clicking a count tile or a
curatorial card. One route covers every set-valued dimension; density is a
ratio with no member list and is not linked here.

Reuses the dashboard's `_inventory_rows` for the live inventory.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.routes.dashboard import _inventory_rows
from garden_inventory.server import render
from garden_inventory.taxonomy import _TDWG_LEVEL1

router = APIRouter()

# Each dimension: the page title, and a key_fn mapping an inventory row to its
# group label(s). A row contributes a plant to every label its key_fn yields -
# native_regions is multi-valued, the rest yield one label.
_DIMENSIONS: dict[str, dict] = {
    "genera": {
        "title": "Genera",
        "blurb": "Every genus in the collection and the plants in each.",
        "keys": lambda r: [r["genus"]] if r["genus"] else [],
    },
    "species": {
        "title": "Species",
        "blurb": "Every distinct species in the collection.",
        "keys": lambda r: (
            [f'{r["genus"]} {r["species"]}'] if r["genus"] and r["species"]
            else [f'{r["genus"]} sp.'] if r["genus"] else []
        ),
    },
    "cultivars": {
        "title": "Cultivars",
        "blurb": "Named cultivars and selections in the collection.",
        "keys": lambda r: [r["cultivar"]] if r["cultivar"] else [],
    },
    "families": {
        "title": "Families",
        "blurb": "Botanical families, and the plants in each.",
        "keys": lambda r: [r["family"]] if r["family"] else [],
    },
    "regions": {
        "title": "Native regions",
        "blurb": "Native regions, and the plants from each.",
        "keys": lambda r: r["native_regions"] or [],
    },
}


@router.get("/diversity/{dimension}", response_class=HTMLResponse,
            name="diversity_detail")
def diversity_detail(request: Request, dimension: str) -> HTMLResponse:
    """List the members of one diversity dimension and their plants."""
    dim = _DIMENSIONS.get(dimension)
    if dim is None:
        raise HTTPException(status_code=404, detail=f"no dimension {dimension}")

    conn = connect(get_settings().db_path)
    try:
        rows = _inventory_rows(conn, visible_only=False, min_conf=0.0)
    finally:
        conn.close()

    # Group plants by label. One plant may appear in several locations; key
    # the dedup on plant_id so a plant is counted once per group.
    groups: dict[str, dict[int, dict]] = {}
    for r in rows:
        for label in dim["keys"](r):
            groups.setdefault(label, {})[r["plant_id"]] = r

    members = []
    for label, plants in sorted(groups.items()):
        rows_in = list(plants.values())
        # Distinct genera / species - the meaningful "how many kinds", vs the
        # raw plant-row count (the resolver can split one plant into rows at
        # different ID levels, so a row count overstates the group).
        genera = {p["genus"] for p in rows_in if p["genus"]}
        species = {(p["genus"], p["species"]) for p in rows_in if p["genus"]}
        members.append({
            "label": label,
            "plants": sorted(rows_in, key=lambda p: p["display_name"]),
            "genera": len(genera),
            "species": len(species),
            "missing": False,
        })

    # Regions has a fixed set of 9 botanical continents - fold in the ones the
    # collection does not reach as empty "not represented" members.
    if dimension == "regions":
        held = set(groups)
        for code in sorted(_TDWG_LEVEL1):
            if code not in held:
                members.append({"label": code, "plants": [], "missing": True})

    return render(
        request, "diversity_detail.html",
        title=dim["title"], blurb=dim["blurb"], members=members,
        dimension=dimension,
    )

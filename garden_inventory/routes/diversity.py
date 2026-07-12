"""Diversity drill-down pages (T-53, T-79).

`GET /diversity/regions` lists the 9 TDWG Level-1 botanical continents - the
ones the collection draws from with their plants, the ones it does not as
"not represented". It is the one diversity view a flat plant table cannot
give (it shows continents with zero plants); genera / species / cultivars /
families are covered by the sortable `/plants` table instead.

`GET /diversity/monotypic` lists the held plants whose genus is monotypic
worldwide - one accepted species, per POWO's `genus_species_count` (REQ-062).

`GET /diversity/taxonomy` shows the collection's taxonomic shape in one page:
families by plant count, the genera held deepest (2+ species), and the
monotypic genera (REQ-063).

All reuse the dashboard's `_inventory_rows` for the live inventory.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from garden_inventory import reports
from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.frames import plant_frame_refs
from garden_inventory.routes.dashboard import _inventory_rows
from garden_inventory.server import render

router = APIRouter()


@router.get("/diversity/regions", response_class=HTMLResponse,
            name="diversity_regions")
def diversity_regions(request: Request) -> HTMLResponse:
    """The 9 botanical continents, the plants from each, and which are absent."""
    conn = connect(get_settings().db_path)
    try:
        rows = _inventory_rows(conn, visible_only=False, min_conf=0.0)
        plant_frames = plant_frame_refs(conn)
    finally:
        conn.close()

    for r in rows:
        r["frame_ref"] = plant_frames.get(r["plant_id"])
    members = reports.region_groups(rows)

    return render(
        request, "diversity_detail.html",
        title="Native regions", members=members, dimension="regions",
    )


@router.get("/diversity/monotypic", response_class=HTMLResponse,
            name="diversity_monotypic")
def diversity_monotypic(request: Request) -> HTMLResponse:
    """Plants whose genus is monotypic worldwide - one accepted species (REQ-062)."""
    conn = connect(get_settings().db_path)
    try:
        rows = _inventory_rows(conn, visible_only=False, min_conf=0.0)
        plant_frames = plant_frame_refs(conn)
    finally:
        conn.close()

    # One flat list of the monotypic-genus plants, deduped on plant_id (a plant
    # in several zones appears once), sorted by name. No per-genus grouping -
    # the genus is a column, not a heading (a one-species-per-genus list is
    # mostly single-plant genera, so headings were nearly all redundant).
    seen: set[int] = set()
    plants: list[dict] = []
    for r in rows:
        if r["genus_species_count"] != 1 or r["plant_id"] in seen:
            continue
        seen.add(r["plant_id"])
        r["frame_ref"] = plant_frames.get(r["plant_id"])
        plants.append(r)
    plants.sort(key=lambda p: (p["genus"], p["display_name"]))
    n_genera = len({p["genus"] for p in plants})

    return render(
        request, "monotypic_detail.html",
        title="Monotypic genera", plants=plants, n_genera=n_genera,
    )


@router.get("/diversity/taxonomy", response_class=HTMLResponse,
            name="diversity_taxonomy")
def diversity_taxonomy(request: Request) -> HTMLResponse:
    """The collection's taxonomic shape: families, deepest genera, monotypic (REQ-063)."""
    conn = connect(get_settings().db_path)
    try:
        rows = _inventory_rows(conn, visible_only=False, min_conf=0.0)
        plant_frames = plant_frame_refs(conn)
    finally:
        conn.close()

    breakdown = reports.taxonomy_breakdown(rows)
    for p in breakdown["monotypic_plants"]:
        p["frame_ref"] = plant_frames.get(p["plant_id"])

    return render(
        request, "taxonomy_breakdown.html",
        held_orders=breakdown["held_orders"],
        gap_orders=breakdown["gap_orders"],
        n_families_held=breakdown["n_families_held"],
        deep_genera=breakdown["deep_genera"],
        monotypic_plants=breakdown["monotypic_plants"],
        n_monotypic_genera=breakdown["n_monotypic_genera"],
    )

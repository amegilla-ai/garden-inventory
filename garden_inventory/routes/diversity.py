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

import functools
import json
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.frames import plant_frame_refs
from garden_inventory.routes.dashboard import _inventory_rows
from garden_inventory.server import render
from garden_inventory.taxonomy import _TDWG_LEVEL1

router = APIRouter()

_APG_ORDERS_PATH = Path(__file__).resolve().parent.parent / "data" / "apg_orders.json"


@functools.lru_cache(maxsize=1)
def _apg_orders() -> list[dict]:
    """The APG IV order -> family reference, loaded once (REQ-063)."""
    return json.loads(_APG_ORDERS_PATH.read_text())["orders"]


def _order_coverage(family_counts: dict[str, int]) -> tuple[list[dict], list[dict]]:
    """Group the reference families by order, shaded by plants held.

    Returns (held_orders, gap_orders): orders the collection reaches (at least
    one family with plants), each with its families and per-family held count
    and bar percentage; and orders it holds nothing in (the gaps). A family in
    the inventory but not in the reference is folded into an "Other" order so
    it is never silently dropped.
    """
    known = {fam for o in _apg_orders() for fam in o["families"]}
    max_held = max(family_counts.values(), default=1) or 1

    held_orders: list[dict] = []
    gap_orders: list[dict] = []
    for o in _apg_orders():
        fams = [
            {
                "label": fam,
                "count": family_counts.get(fam, 0),
                "pct": round(100 * family_counts.get(fam, 0) / max_held),
            }
            for fam in o["families"]
        ]
        order_held = sum(f["count"] for f in fams)
        entry = {
            "name": o["name"],
            "clade": o["clade"],
            "families": fams,
            "held": order_held,
            "n_held_families": sum(1 for f in fams if f["count"]),
        }
        (held_orders if order_held else gap_orders).append(entry)

    # Any held family the reference does not know about - keep it visible.
    extra = sorted(f for f in family_counts if f not in known)
    if extra:
        held_orders.append({
            "name": "Other / unplaced",
            "clade": "",
            "families": [
                {"label": fam, "count": family_counts[fam],
                 "pct": round(100 * family_counts[fam] / max_held)}
                for fam in extra
            ],
            "held": sum(family_counts[f] for f in extra),
            "n_held_families": len(extra),
        })

    held_orders.sort(key=lambda e: (-e["held"], e["name"]))
    return held_orders, gap_orders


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

    families: dict[str, set[int]] = {}
    genus_species: dict[str, set[str]] = {}
    monotypic: dict[int, dict] = {}

    for r in rows:
        if r["family"]:
            families.setdefault(r["family"], set()).add(r["plant_id"])
        genus = r["genus"]
        if genus and genus != "Unidentified" and r["species"]:
            genus_species.setdefault(genus, set()).add(r["species"])
        if r["genus_species_count"] == 1 and r["plant_id"] not in monotypic:
            r["frame_ref"] = plant_frames.get(r["plant_id"])
            monotypic[r["plant_id"]] = r

    # Family coverage by APG IV order (REQ-063): group families under their
    # order, shade by plants held, and separate the orders the collection
    # reaches from the orders it holds nothing in (the gaps).
    family_counts = {fam: len(ids) for fam, ids in families.items()}
    held_orders, gap_orders = _order_coverage(family_counts)
    # Deepest genera: 2+ species held, by species count desc then name.
    deep_genera = [
        {"label": genus, "species": sorted(species)}
        for genus, species in sorted(
            genus_species.items(), key=lambda kv: (-len(kv[1]), kv[0])
        )
        if len(species) >= 2
    ]
    # Monotypic genera as a flat list, sorted by genus then name (same shape as
    # the standalone page).
    monotypic_plants = sorted(
        monotypic.values(), key=lambda p: (p["genus"], p["display_name"])
    )
    n_monotypic_genera = len({p["genus"] for p in monotypic_plants})

    return render(
        request, "taxonomy_breakdown.html",
        held_orders=held_orders,
        gap_orders=gap_orders,
        n_families_held=len(family_counts),
        deep_genera=deep_genera,
        monotypic_plants=monotypic_plants,
        n_monotypic_genera=n_monotypic_genera,
    )

"""Printable report and CSV export (REQ-045, REQ-062, T-79, T-80)."""

from __future__ import annotations

import csv
import io
from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, StreamingResponse

from garden_inventory import biodiversity
from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.frames import plant_frame_refs, zone_frame_refs
from garden_inventory.models import Plant
from garden_inventory.routes.dashboard import _inventory_rows
from garden_inventory.routes.diversity import _order_coverage
from garden_inventory.server import render
from garden_inventory.settings_store import get_garden_area_sqm

router = APIRouter()

_THREATENED = ("NT", "VU", "EN", "CR", "EW", "EX")
_IUCN_LABEL = {
    "NT": "Near Threatened", "VU": "Vulnerable", "EN": "Endangered",
    "CR": "Critically Endangered", "EW": "Extinct in the Wild",
    "EX": "Extinct",
}


@router.get("/report", response_class=HTMLResponse, name="report")
def report(request: Request) -> HTMLResponse:
    """Printable collection report: count tiles, taxonomic breakdown, threatened taxa."""
    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        rows = _inventory_rows(conn, visible_only=False, min_conf=0.0)
        garden_area_sqm = get_garden_area_sqm(conn)
        frame_refs = plant_frame_refs(conn)
        zone_frames = zone_frame_refs(conn)

        # Threatened taxa (same query as scorecard/threatened)
        severity = {c: i for i, c in enumerate(reversed(_THREATENED))}
        threatened_rows = conn.execute(
            "SELECT DISTINCT p.id, p.genus, p.species, p.cultivar, "
            "p.common_name, p.iucn_category "
            "FROM plants p JOIN inventory_state i ON i.plant_id = p.id "
            f"WHERE p.iucn_category IN ({','.join('?' * len(_THREATENED))})",
            _THREATENED,
        ).fetchall()
    finally:
        conn.close()

    # Count tiles
    div = biodiversity.metrics(rows, 0.0, garden_area_sqm)
    score = biodiversity.scorecard(rows, 0.0, garden_area_sqm)
    kept = rows
    total_genera = len({r["genus"] for r in kept if r["genus"]})
    total_species = div["species"]
    total_plants = sum((r["count"] or 1) for r in kept)
    total_cultivars = len({r["display_name"] for r in kept if r["cultivar"]})
    total_zones = len({r["location_id"] for r in kept})

    # Zone summary table
    zones: dict[int, dict] = {}
    for row in rows:
        zone = zones.setdefault(
            row["location_id"],
            {"id": row["location_id"], "name": row["location_name"], "rows": []},
        )
        zone["rows"].append(row)
    for zone in zones.values():
        zone["counts"] = biodiversity.zone_counts(zone["rows"], 0.0)
        zone["frame_ref"] = zone_frames.get(zone["id"])
    zone_list = sorted(zones.values(), key=lambda x: x["name"])

    # Taxonomic breakdown (same logic as diversity_taxonomy)
    families: dict[str, set[int]] = {}
    genus_species: dict[str, set[str]] = {}
    monotypic: dict[int, dict] = {}
    for r in rows:
        if r["family"]:
            families.setdefault(r["family"], set()).add(r["plant_id"])
        genus = r["genus"]
        if genus and genus != "Unidentified" and r["species"]:
            genus_species.setdefault(genus, set()).add(r["species"])
        if r.get("genus_species_count") == 1 and r["plant_id"] not in monotypic:
            r["frame_ref"] = frame_refs.get(r["plant_id"])
            monotypic[r["plant_id"]] = r

    family_counts = {fam: len(ids) for fam, ids in families.items()}
    held_orders, gap_orders = _order_coverage(family_counts)
    deep_genera = [
        {"label": genus, "species": sorted(species)}
        for genus, species in sorted(
            genus_species.items(), key=lambda kv: (-len(kv[1]), kv[0])
        )
        if len(species) >= 2
    ]

    # Threatened taxa list
    threatened = sorted(
        (
            {
                "id": r["id"],
                "display_name": Plant(
                    genus=r["genus"], species=r["species"],
                    cultivar=r["cultivar"],
                ).display_name,
                "common_name": r["common_name"],
                "category": r["iucn_category"],
                "category_label": _IUCN_LABEL.get(r["iucn_category"], r["iucn_category"]),
                "frame_ref": frame_refs.get(r["id"]),
            }
            for r in threatened_rows
        ),
        key=lambda p: severity.get(p["category"], 0),
    )

    return render(
        request, "report.html",
        report_date=date.today(),
        div=div,
        score=score,
        total_genera=total_genera,
        total_species=total_species,
        total_plants=total_plants,
        total_cultivars=total_cultivars,
        total_zones=total_zones,
        zones=zone_list,
        held_orders=held_orders,
        gap_orders=gap_orders,
        n_families_held=len(family_counts),
        deep_genera=deep_genera,
        threatened=threatened,
    )


@router.get("/export/plants.csv", name="export_plants_csv")
def export_plants_csv() -> StreamingResponse:
    """Download all live-inventory plants as a CSV (REQ-062, T-80)."""
    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        rows = conn.execute(
            """
            SELECT p.genus, p.species, p.cultivar, p.common_name, p.family,
                   (SELECT COALESCE(SUM(i.count), 0) FROM inventory_state i
                     WHERE i.plant_id = p.id) AS inv_count,
                   (SELECT COUNT(*) FROM plant_observations o
                     WHERE o.plant_id = p.id AND o.status != 'superseded')
                     AS obs_count
            FROM plants p
            """
        ).fetchall()
    finally:
        conn.close()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["genus", "species", "cultivar", "common_name", "family",
                     "inv_count", "obs_count"])
    for r in rows:
        if r["obs_count"] == 0:
            continue
        writer.writerow([
            r["genus"] or "", r["species"] or "", r["cultivar"] or "",
            r["common_name"] or "", r["family"] or "",
            r["inv_count"], r["obs_count"],
        ])

    filename = f"plants-{date.today()}.csv"
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

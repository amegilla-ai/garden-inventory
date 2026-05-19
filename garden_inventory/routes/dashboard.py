"""Dashboard route (REQ-012).

The dashboard summarises the live inventory: total genera/species/cultivars/
plants, the curatorial diversity metrics (Taxonomic Breadth, Geographical
Span, Anthropogenic Density), per-location panels, the three attention
counters, and the active-jobs widget.

The curatorial metrics replace the old Shannon/Simpson indices - this garden
is a cultivated collection, not a wild ecosystem, and is measured the way
botanical institutions measure collections (journal 2026-05-17).

Data source is `inventory_state` (the current-inventory table) joined to
`plants` for the taxon, family, and native regions, and `plant_presence` for
the presence chip. Filters arrive as query params and re-run the same query.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from garden_inventory import biodiversity
from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.models import Plant
from garden_inventory.server import render

router = APIRouter()

# Jobs in these statuses are still active; the widget links to them.
_ACTIVE_JOB_STATUSES = (
    "queued", "transcribing", "parsing", "validating", "resolving",
    "locating", "writing",
)

def _inventory_rows(conn, *, visible_only: bool, min_conf: float) -> list[dict]:
    """Live inventory observations as dicts, one per location+plant.

    Each row carries the taxon fields the curatorial metrics need (genus,
    species, family, native_regions) plus the presence, location, and the
    name fields the dashboard renders.
    """
    sql = """
        SELECT i.location_id, l.name AS location_name,
               i.plant_id, i.count, i.confidence,
               p.genus, p.species, p.cultivar, p.common_name,
               p.family, p.native_regions, p.iucn_category,
               pp.presence, pp.removed_on
        FROM inventory_state i
        JOIN plants p ON p.id = i.plant_id
        JOIN locations l ON l.id = i.location_id
        LEFT JOIN plant_presence pp
               ON pp.plant_id = i.plant_id AND pp.location_id = i.location_id
    """
    rows = []
    for r in conn.execute(sql).fetchall():
        conf = r["confidence"]
        if conf is not None and conf < min_conf:
            continue
        if visible_only and r["presence"] not in (None, "visible"):
            continue
        plant = Plant(
            genus=r["genus"], species=r["species"],
            cultivar=r["cultivar"], common_name=r["common_name"],
        )
        rows.append({
            "location_id": r["location_id"],
            "location_name": r["location_name"],
            "plant_id": r["plant_id"],
            "count": r["count"],
            # biodiversity reads identification_confidence for the filter.
            "identification_confidence": conf,
            "genus": r["genus"],
            "species": r["species"],
            "cultivar": r["cultivar"],
            "family": r["family"],
            "native_regions": json.loads(r["native_regions"])
                              if r["native_regions"] else [],
            "iucn_category": r["iucn_category"],
            "display_name": plant.display_name,
            "common_name": r["common_name"],
            "presence": r["presence"] or "visible",
        })
    return rows


def _attention_counts(conn) -> dict[str, int]:
    """Segments-to-name, to-review, to-identify - across the whole inventory."""

    def scalar(sql: str) -> int:
        return conn.execute(sql).fetchone()[0]

    return {
        "segments": scalar(
            "SELECT COUNT(*) FROM location_segments WHERE location_id IS NULL"
        ),
        "review": scalar(
            "SELECT COUNT(*) FROM plant_observations WHERE status = 'needs_review'"
        ),
        "unknown": scalar(
            "SELECT COUNT(*) FROM plant_observations WHERE status = 'needs_id'"
        ),
    }


def _zone_frames(conn) -> dict[int, str]:
    """A representative frame per zone, as `{location_id: "run/ts_ms"}` for the
    /frames route - the zone's most recent framed live observation. The
    placement timestamp (a nudged frame) wins over the observation's own."""
    frames: dict[int, str] = {}
    for r in conn.execute(
        """
        SELECT o.location_id,
               o.run_id || '/' ||
               CAST(ROUND(COALESCE(pl.timestamp_s, o.timestamp_s) * 1000)
                    AS INTEGER) AS frame_ref,
               o.created_at, o.id
        FROM plant_observations o
        LEFT JOIN placements pl ON pl.mention_id = o.mention_id
        WHERE o.status != 'superseded' AND o.location_id IS NOT NULL
          AND COALESCE(pl.timestamp_s, o.timestamp_s) IS NOT NULL
        ORDER BY o.created_at DESC, o.id DESC
        """
    ).fetchall():
        # First row per location wins (query is newest-first).
        frames.setdefault(r["location_id"], r["frame_ref"])
    return frames


@router.get("/", response_class=HTMLResponse, name="dashboard")
def dashboard(
    request: Request,
    visible_only: bool = False,
    min_conf: float = 0.0,
) -> HTMLResponse:
    """Inventory summary: count tiles, curatorial metrics, the zone table."""
    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        rows = _inventory_rows(conn, visible_only=visible_only, min_conf=min_conf)
        attention = _attention_counts(conn)
        active_jobs = conn.execute(
            "SELECT id, job_type, status, message FROM jobs "
            f"WHERE status IN ({','.join('?' * len(_ACTIVE_JOB_STATUSES))}) "
            "ORDER BY created_at DESC",
            _ACTIVE_JOB_STATUSES,
        ).fetchall()
        zone_frames = _zone_frames(conn)
    finally:
        conn.close()

    # Curatorial diversity metrics for the whole property.
    div = biodiversity.metrics(rows, min_conf, settings.garden_area_sqm)

    # Plain count tiles - the taxonomic richness.
    kept = [r for r in rows if (r["identification_confidence"] is None
                                or r["identification_confidence"] >= min_conf)]
    total_genera = len({r["genus"] for r in kept if r["genus"]})
    total_species = div["species"]
    total_plants = sum((r["count"] or 1) for r in kept)
    # Cultivars: distinct plants that actually have a non-empty cultivar.
    total_cultivars = len({r["display_name"] for r in kept if r["cultivar"]})
    has_cultivars = total_cultivars > 0

    # Collection scorecard - the dashboard shows a summary, /scorecard the full page.
    score = biodiversity.scorecard(rows, min_conf)

    # Zone summary table: one row per location, with its per-zone breakdown.
    zones: dict[int, dict] = {}
    for row in rows:
        zone = zones.setdefault(
            row["location_id"],
            {"id": row["location_id"], "name": row["location_name"], "rows": []},
        )
        zone["rows"].append(row)
    for zone in zones.values():
        zone["counts"] = biodiversity.zone_counts(zone["rows"], min_conf)
        zone["frame_ref"] = zone_frames.get(zone["id"])
    zone_list = sorted(zones.values(), key=lambda x: x["name"])

    return render(
        request, "dashboard.html",
        total_genera=total_genera,
        total_species=total_species,
        total_cultivars=total_cultivars,
        has_cultivars=has_cultivars,
        total_plants=total_plants,
        total_zones=len(zone_list),
        div=div,
        score=score,
        zones=zone_list,
        attention=attention,
        active_jobs=active_jobs,
        visible_only=visible_only,
        min_conf=min_conf,
    )

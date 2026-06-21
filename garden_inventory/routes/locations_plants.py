"""Location and plant detail pages (REQ-012).

- GET /locations          - all locations with per-location diversity
- GET /locations/{id}     - one location's plant table
- GET /plants/{id}        - one plant: taxonomy, per-location summary, every
                            observation chronologically, presence, merge
                            history; prev/next walk alphabetically by
                            display_name.

Reads `inventory_state` for current counts, `plant_observations` for the
chronological history and notes, `plant_presence` for presence, `plant_merges`
for merge history.
"""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from garden_inventory import biodiversity
from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.frames import plant_frame_refs
from garden_inventory.models import Plant
from garden_inventory.server import render
from garden_inventory.stages.inventory import recompute_inventory
from garden_inventory.stages.parse import normalise_location_name

router = APIRouter()

# Sort keys for the zone-page plant table, exposed as clickable column headers.
# `count` sorts descending, the rest ascending.
_PLANT_SORTS: dict[str, callable] = {
    "name": lambda r: r["display_name"].lower(),
    "common": lambda r: (r["common_name"] or "").lower(),
    "family": lambda r: (r.get("family") or "").lower(),
    "count": lambda r: (r["count"] if r["count"] is not None else -1),
}


def _plant(row) -> Plant:
    # `family` is only on some of the queries that feed this; include it when
    # the row carries it (the plant detail / location queries do).
    family = row["family"] if "family" in row.keys() else None
    return Plant(
        genus=row["genus"], species=row["species"],
        cultivar=row["cultivar"], common_name=row["common_name"],
        family=family,
    )


def _location_rows(conn, location_id: int) -> list[dict]:
    """Live inventory rows for one location, with the taxon fields the
    biodiversity helpers and the plant table need.

    The `notes` field is the most recent observation's notes for that
    plant+location - inventory_state itself carries no notes.
    """
    frame_refs = plant_frame_refs(conn)
    rows = []
    for r in conn.execute(
        """
        SELECT i.plant_id, i.count, i.confidence,
               p.genus, p.species, p.cultivar, p.common_name, p.family,
               pp.presence,
               (SELECT o.notes FROM plant_observations o
                 WHERE o.plant_id = i.plant_id AND o.location_id = i.location_id
                   AND o.notes IS NOT NULL
                 ORDER BY o.created_at DESC, o.id DESC LIMIT 1) AS notes
        FROM inventory_state i
        JOIN plants p ON p.id = i.plant_id
        LEFT JOIN plant_presence pp
               ON pp.plant_id = i.plant_id AND pp.location_id = i.location_id
        WHERE i.location_id = ?
        """,
        (location_id,),
    ).fetchall():
        plant = _plant(r)
        rows.append({
            "plant_id": r["plant_id"],
            "count": r["count"],
            "identification_confidence": r["confidence"],
            "genus": r["genus"], "species": r["species"], "cultivar": r["cultivar"],
            "family": r["family"],
            "display_name": plant.display_name,
            "common_name": r["common_name"],
            "presence": r["presence"] or "visible",
            "notes": r["notes"],
            "frame_ref": frame_refs.get(r["plant_id"]),
        })
    return sorted(rows, key=lambda x: x["display_name"])


@router.get("/locations", response_class=HTMLResponse, name="location_list")
def location_list(request: Request) -> HTMLResponse:
    """All locations with their per-location plant and species counts."""
    conn = connect(get_settings().db_path)
    try:
        locs = []
        for loc in conn.execute(
            "SELECT id, name FROM locations ORDER BY name"
        ).fetchall():
            rows = _location_rows(conn, loc["id"])
            locs.append({
                "id": loc["id"], "name": loc["name"],
                "counts": biodiversity.zone_counts(rows),
            })
    finally:
        conn.close()
    return render(request, "location_list.html", locations=locs)


@router.get("/locations/{location_id}", response_class=HTMLResponse,
            name="location_detail")
def location_detail(
    request: Request, location_id: int, sort: str = "name"
) -> HTMLResponse:
    """One location's plant table plus its per-zone breakdown."""
    if sort not in _PLANT_SORTS:
        sort = "name"
    conn = connect(get_settings().db_path)
    try:
        loc = conn.execute(
            "SELECT id, name FROM locations WHERE id = ?", (location_id,)
        ).fetchone()
        if loc is None:
            raise HTTPException(status_code=404, detail=f"no location {location_id}")
        rows = _location_rows(conn, location_id)
    finally:
        conn.close()
    rows.sort(key=_PLANT_SORTS[sort], reverse=(sort == "count"))
    return render(
        request, "location_detail.html",
        location=loc, rows=rows, sort=sort,
        counts=biodiversity.zone_counts(rows),
    )


def _collapse_repeats(obs: list) -> list:
    """Drop full-survey repeats from a zone's observation list.

    A repeat is a `full_survey` re-count of a plant an earlier run already
    recorded in the zone. When a plant has any full-survey observation, keep
    only its most recent one (by run `completed_at`) and drop the rest.
    `add_or_update` observations are additive - each is a distinct individual -
    so a plant with only `add_or_update` observations keeps all of them.

    Input order is preserved for the kept rows.
    """
    by_plant: dict[int, list] = {}
    for o in obs:
        by_plant.setdefault(o["plant_id"], []).append(o)

    keep_ids: set[int] = set()
    for group in by_plant.values():
        if any(o["run_mode"] == "full_survey" for o in group):
            latest = max(group, key=lambda o: (o["completed_at"] or "", o["id"]))
            keep_ids.add(latest["id"])
        else:
            keep_ids.update(o["id"] for o in group)
    return [o for o in obs if o["id"] in keep_ids]


@router.get("/locations/{location_id}/walk", response_class=HTMLResponse,
            name="zone_walk")
def zone_walk(
    request: Request, location_id: int, i: int = 0
) -> HTMLResponse:
    """Step through a zone's observations one at a time (T-59).

    A review flip-through, in video-time order, of the zone's live
    observations - confirmed, needs-review, unknown alike. `i` is the 0-based
    index; the card links to `/mentions/{id}` for actual editing.

    Repeats are collapsed: when a `full_survey` run re-counts a plant an
    earlier run already recorded in this zone, the plant appears once, via its
    most recent observation. `add_or_update` observations are additive (each a
    distinct individual) and are kept.
    """
    conn = connect(get_settings().db_path)
    try:
        loc = conn.execute(
            "SELECT id, name FROM locations WHERE id = ?", (location_id,)
        ).fetchone()
        if loc is None:
            raise HTTPException(status_code=404, detail=f"no location {location_id}")
        obs = conn.execute(
            """
            SELECT o.id, o.mention_id, o.run_id, o.timestamp_s, o.count,
                   o.status, p.id AS plant_id, p.genus, p.species, p.cultivar,
                   p.common_name, p.family, r.mode AS run_mode, r.completed_at,
                   pl.timestamp_s AS frame_timestamp_s
            FROM plant_observations o
            JOIN plants p ON p.id = o.plant_id
            JOIN runs r ON r.id = o.run_id
            LEFT JOIN placements pl ON pl.mention_id = o.mention_id
            WHERE o.location_id = ? AND o.status != 'superseded'
            -- Walk in video order: each run's observations in sequence by
            -- timestamp, runs ordered by when they were recorded.
            ORDER BY r.completed_at, o.run_id,
                     o.timestamp_s IS NULL, o.timestamp_s, o.id
            """,
            (location_id,),
        ).fetchall()
    finally:
        conn.close()

    obs = _collapse_repeats(obs)

    total = len(obs)
    if total == 0:
        return render(request, "zone_walk.html",
                      location=loc, current=None, index=0, total=0, walk=[])
    i = max(0, min(i, total - 1))

    # The full walk list - one entry per observation, for the jump-to list
    # below the card. `index` marks which is in the card.
    walk = [
        {
            "index": n,
            "display_name": _plant(o).display_name,
            "status": o["status"],
        }
        for n, o in enumerate(obs)
    ]
    r = obs[i]
    plant = _plant(r)
    # The displayed frame follows the placement timestamp once a nudge (T-27c)
    # has moved it; otherwise the observation's own timestamp.
    frame_ts = (r["frame_timestamp_s"]
                if r["frame_timestamp_s"] is not None else r["timestamp_s"])
    ts_ms = int(round(frame_ts * 1000)) if frame_ts is not None else None
    # A pinned user photo for this plant becomes the walk image, in line with
    # the plant snapshot rule (REQ-049 / T-61). Falls back to the video frame.
    conn2 = connect(get_settings().db_path)
    try:
        from garden_inventory.routes.observation_photos import (
            pinned_photo_for_plant,
        )
        pinned = (
            pinned_photo_for_plant(conn2, r["plant_id"])
            if r["plant_id"] is not None else None
        )
    finally:
        conn2.close()
    if pinned is not None:
        snapshot_url = pinned["url"]
    elif ts_ms is not None:
        snapshot_url = f"/frames/{r['run_id']}/{ts_ms}"
    else:
        snapshot_url = None
    current = {
        "obs_id": r["id"],
        "mention_id": r["mention_id"],
        "run_id": r["run_id"],
        "timestamp_s": frame_ts,
        "ts_ms": ts_ms,
        "snapshot_url": snapshot_url,
        "snapshot_is_pinned": pinned is not None,
        "count": r["count"],
        "status": r["status"],
        "plant_id": r["plant_id"],
        "display_name": plant.display_name,
        "common_name": r["common_name"],
        "family": r["family"],
        "genus": r["genus"],
        "species": r["species"],
        "cultivar": r["cultivar"],
    }
    return render(
        request, "zone_walk.html",
        location=loc, current=current, index=i, total=total, walk=walk,
    )


@router.post("/locations/{location_id}/rename", name="location_rename")
async def location_rename(
    location_id: int, name: str = Form(...)
) -> RedirectResponse:
    """Rename a zone (T-25, REQ-007/013/030).

    Stores the new name title-cased for display and normalised (the parse
    pipeline's dedup key). Observations, segments, and inventory follow
    automatically - they reference `locations.id`, which does not change.

    Blocks on collision: if the normalised name matches another zone, returns
    409. Rename is a pure rename, not a zone merge (zone merge is not built).
    """
    new_name = (name or "").strip()
    if not new_name:
        raise HTTPException(status_code=422, detail="zone name is required")
    norm = normalise_location_name(new_name)

    conn = connect(get_settings().db_path)
    try:
        if conn.execute(
            "SELECT id FROM locations WHERE id = ?", (location_id,)
        ).fetchone() is None:
            raise HTTPException(status_code=404, detail=f"no location {location_id}")
        clash = conn.execute(
            "SELECT name FROM locations WHERE id != ? AND normalised_name = ?",
            (location_id, norm),
        ).fetchone()
        if clash is not None:
            raise HTTPException(
                status_code=409,
                detail=f"A zone called \"{clash['name']}\" already exists. "
                       f"Rename does not merge zones.",
            )
        conn.execute(
            "UPDATE locations SET name = ?, normalised_name = ? WHERE id = ?",
            (new_name.title(), norm, location_id),
        )
        conn.commit()
    finally:
        conn.close()
    return RedirectResponse(f"/locations/{location_id}", status_code=303)


def _plant_neighbours(
    conn, plant_id: int, location_id: int | None = None
) -> tuple[int | None, int | None]:
    """Prev/next plant ids in display_name order.

    When `location_id` is given, the walk is scoped to the plants in that
    location's current inventory - so prev/next steps through one location's
    plants. Otherwise it walks every plant. display_name is computed, not a
    column, so the ordering is done in Python.
    """
    if location_id is not None:
        rows = conn.execute(
            "SELECT p.id, p.genus, p.species, p.cultivar, p.common_name "
            "FROM plants p "
            "JOIN inventory_state i ON i.plant_id = p.id "
            "WHERE i.location_id = ?",
            (location_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, genus, species, cultivar, common_name FROM plants"
        ).fetchall()
    plants = [
        {"id": r["id"], "display_name": _plant(r).display_name} for r in rows
    ]
    plants.sort(key=lambda x: x["display_name"])
    ids = [p["id"] for p in plants]
    if plant_id not in ids:
        return None, None
    i = ids.index(plant_id)
    return (ids[i - 1] if i > 0 else None,
            ids[i + 1] if i < len(ids) - 1 else None)


# Sort keys for the all-plants table. count/obs sort descending, names up.
_PLANT_LIST_SORTS: dict[str, callable] = {
    "name": lambda p: p["display_name"].lower(),
    "common": lambda p: (p["common_name"] or "").lower(),
    "family": lambda p: (p["family"] or "").lower(),
    "genus": lambda p: (p["genus"] or "").lower(),
    "species": lambda p: (p["species"] or "").lower(),
    "count": lambda p: p["inv_count"],
    "obs": lambda p: p["obs_count"],
}


# A column's natural first direction - counts lead with the biggest.
_PLANT_LIST_DEFAULT_DESC = {"count", "obs"}


@router.get("/plants", response_class=HTMLResponse, name="plant_list")
def plant_list(
    request: Request, sort: str = "name", dir: str = "", family: str = "",
    genus: str = ""
) -> HTMLResponse:
    """Every plant with at least one observation: inventory + observation count.

    `inv_count` is the summed `inventory_state` count (individuals across all
    zones); `obs_count` is how many live observations recorded it. Plants with
    no live observations are excluded (T-56). Sortable on every column, each
    column reversible (T-58); `dir` is `asc`/`desc`, default per column. An
    optional `family` narrows the list to one botanical family (the
    taxonomy-page coverage cells link here, REQ-063). An optional `genus`
    narrows to one genus (the taxonomy-page deepest-genera table links here).
    """
    if sort not in _PLANT_LIST_SORTS:
        sort = "name"
    if dir not in ("asc", "desc"):
        dir = "desc" if sort in _PLANT_LIST_DEFAULT_DESC else "asc"
    family = family.strip()
    genus = genus.strip()
    conn = connect(get_settings().db_path)
    try:
        frame_refs = plant_frame_refs(conn)
        plants = []
        for r in conn.execute(
            """
            SELECT p.id, p.genus, p.species, p.cultivar, p.common_name, p.family,
                   (SELECT COUNT(*) FROM plant_observations o
                     WHERE o.plant_id = p.id AND o.status != 'superseded')
                     AS obs_count,
                   (SELECT COALESCE(SUM(i.count), 0) FROM inventory_state i
                     WHERE i.plant_id = p.id) AS inv_count
            FROM plants p
            """
        ).fetchall():
            if r["obs_count"] == 0:
                continue
            if family and (r["family"] or "").lower() != family.lower():
                continue
            if genus and (r["genus"] or "").lower() != genus.lower():
                continue
            plants.append({
                "id": r["id"],
                "display_name": _plant(r).display_name,
                "genus": r["genus"],
                "species": r["species"],
                "common_name": r["common_name"],
                "family": r["family"],
                "obs_count": r["obs_count"],
                "inv_count": r["inv_count"],
                "frame_ref": frame_refs.get(r["id"]),
            })
    finally:
        conn.close()
    plants.sort(key=_PLANT_LIST_SORTS[sort], reverse=(dir == "desc"))
    return render(request, "plant_list.html", plants=plants, sort=sort,
                  dir=dir, family=family, genus=genus)


@router.get("/search", response_class=HTMLResponse, name="search")
def search(request: Request, q: str = "") -> HTMLResponse:
    """Find plants by genus, species, cultivar, common name, or a note (T-22f).

    Case-insensitive substring match. A note hit is on any observation's
    `notes`; the plant detail page shows the note in context.
    """
    query = q.strip()
    results: list[dict] = []
    if query:
        like = f"%{query}%"
        conn = connect(get_settings().db_path)
        try:
            rows = conn.execute(
                """
                SELECT DISTINCT p.id, p.genus, p.species, p.cultivar,
                       p.common_name, p.family
                FROM plants p
                LEFT JOIN plant_observations o ON o.plant_id = p.id
                WHERE p.genus LIKE ? COLLATE NOCASE
                   OR p.species LIKE ? COLLATE NOCASE
                   OR p.cultivar LIKE ? COLLATE NOCASE
                   OR p.common_name LIKE ? COLLATE NOCASE
                   OR o.notes LIKE ? COLLATE NOCASE
                """,
                (like, like, like, like, like),
            ).fetchall()
        finally:
            conn.close()
        results = [
            {
                "id": r["id"],
                "display_name": _plant(r).display_name,
                "common_name": r["common_name"],
                "family": r["family"],
            }
            for r in rows
        ]
        results.sort(key=lambda p: p["display_name"].lower())
    return render(request, "search.html", query=query, results=results)


@router.get("/plants/{plant_id}", response_class=HTMLResponse, name="plant_detail")
def plant_detail(
    request: Request, plant_id: int, location: int | None = None
) -> HTMLResponse:
    """One plant across all locations: taxonomy, observations, history.

    `?location=<id>` scopes the prev/next chevrons to that location's plants
    instead of walking every plant alphabetically.
    """
    conn = connect(get_settings().db_path)
    try:
        prow = conn.execute(
            "SELECT id, genus, species, cultivar, common_name, family, "
            "iucn_category, notes "
            "FROM plants WHERE id = ?",
            (plant_id,),
        ).fetchone()
        if prow is None:
            raise HTTPException(status_code=404, detail=f"no plant {plant_id}")
        plant = _plant(prow)

        # Per-location current summary.
        summary = conn.execute(
            """
            SELECT l.id AS location_id, l.name AS location_name,
                   i.count, i.confidence, pp.presence
            FROM inventory_state i
            JOIN locations l ON l.id = i.location_id
            LEFT JOIN plant_presence pp
                   ON pp.plant_id = i.plant_id AND pp.location_id = i.location_id
            WHERE i.plant_id = ?
            ORDER BY l.name
            """,
            (plant_id,),
        ).fetchall()

        # Every observation, chronological (oldest first). `mention_id` lets
        # each row link to the mention detail page - the frame + bbox +
        # candidate evidence behind that observation.
        # timestamp_s is the frame timestamp - a nudged placement (T-27c)
        # overrides the observation's own via COALESCE.
        observations = conn.execute(
            """
            SELECT o.id, o.mention_id, o.run_id, o.count,
                   COALESCE(pl.timestamp_s, o.timestamp_s) AS timestamp_s,
                   o.status, o.notes, o.identification_confidence,
                   o.created_at, o.location_id, l.name AS location_name,
                   r.mode AS run_mode
            FROM plant_observations o
            LEFT JOIN locations l ON l.id = o.location_id
            LEFT JOIN runs r ON r.id = o.run_id
            LEFT JOIN placements pl ON pl.mention_id = o.mention_id
            WHERE o.plant_id = ? AND o.status != 'superseded'
            ORDER BY o.created_at, o.id
            """,
            (plant_id,),
        ).fetchall()

        # Merge history: rows where this plant survived a merge.
        merges = conn.execute(
            "SELECT merged_id, created_at, reversed_at "
            "FROM plant_merges WHERE surviving_id = ? ORDER BY created_at",
            (plant_id,),
        ).fetchall()

        prev_id, next_id = _plant_neighbours(conn, plant_id, location)
        location_name = None
        if location is not None:
            loc_row = conn.execute(
                "SELECT name FROM locations WHERE id = ?", (location,)
            ).fetchone()
            location_name = loc_row["name"] if loc_row else None

        # All existing zones, for the per-observation "move to zone" picker.
        all_locations = conn.execute(
            "SELECT id, name FROM locations ORDER BY name"
        ).fetchall()

        # Every other plant, for the bulk re-attribute target dropdown. The
        # current plant is excluded - re-attributing to itself is a no-op.
        other_plants = [
            {"id": r["id"], "display_name": _plant(r).display_name}
            for r in conn.execute(
                "SELECT id, genus, species, cultivar, common_name FROM plants "
                "WHERE id != ? ORDER BY genus, species, cultivar",
                (plant_id,),
            ).fetchall()
        ]

        # User-uploaded photos across every observation of this plant
        # (REQ-049, T-61). Merged with video-frame thumbnails in the template.
        from garden_inventory.routes.observation_photos import photos_for_plant
        user_photos = photos_for_plant(conn, plant_id)
    finally:
        conn.close()

    return render(
        request, "plant_detail.html",
        plant=prow, display_name=plant.display_name,
        summary=summary, observations=observations,
        merges=merges,
        all_locations=all_locations,
        other_plants=other_plants,
        user_photos=user_photos,
        prev_id=prev_id, next_id=next_id,
        location_id=location, location_name=location_name,
    )


def _clean(value: str | None) -> str | None:
    """Trim a form field; empty string -> None (a nullable taxon level)."""
    value = (value or "").strip()
    return value or None


_IUCN_OVERRIDE_VALUES = frozenset(
    {"LC", "NT", "VU", "EN", "CR", "EW", "EX", "DD", "NE"}
)


@router.post("/plants/{plant_id}/edit", name="plant_edit")
async def plant_edit(
    plant_id: int,
    genus: str = Form(...),
    species: str | None = Form(default=None),
    cultivar: str | None = Form(default=None),
    common_name: str | None = Form(default=None),
    family: str | None = Form(default=None),
    iucn_category: str | None = Form(default=None),
    notes: str | None = Form(default=None),
    redirect_to: str | None = Form(default=None),
) -> RedirectResponse:
    """Edit a plant's identity and notes in place (T-24, REQ-013).

    Edits the `plants` row directly - genus / species / cultivar / common_name,
    the botanical `family`, and the free-text `notes`. Use this to add detail
    the resolver did not capture (a species onto a genus-only ID, a cultivar
    name, a family GBIF could not match, provenance notes). It does NOT
    re-point observations - the plant keeps its identity, the identity is just
    corrected. To move an observation to a *different* plant, use re-attribute
    (`/observations/{id}/reattribute`).

    `family` is normally set by taxonomy enrichment (GBIF genus lookup); a
    value set here is a manual override. Enrichment only fills `family` when
    it is unset, so a hand-set family is not overwritten.

    `iucn_category` is normally set by GBIF's IUCN mirror, but GBIF lags the
    real Red List - a species the IUCN classifies as threatened can come back
    as NOT_EVALUATED via GBIF and so cache as no category. A value set here
    overrides the lookup (same blank-or-empty-means-unset rule). The blank
    choice clears the override AND the cached empty, so the next enrichment
    re-queries.

    Editing the genus/species/cultivar triple onto one that already exists is
    the merge case (the triple is UNIQUE) - that returns a clear error
    pointing at merge rather than crashing.

    `redirect_to` lets the caller return to the mention detail page; default
    is the plant detail page.
    """
    genus = (genus or "").strip()
    if not genus:
        raise HTTPException(status_code=422, detail="genus is required")

    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        row = conn.execute(
            "SELECT id FROM plants WHERE id = ?", (plant_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"no plant {plant_id}")

        new_species = _clean(species)
        new_cultivar = _clean(cultivar)
        # A different plant already holding this exact triple -> merge case.
        clash = conn.execute(
            "SELECT id FROM plants WHERE id != ? AND genus = ? "
            "AND COALESCE(species,'') = COALESCE(?,'') "
            "AND COALESCE(cultivar,'') = COALESCE(?,'')",
            (plant_id, genus, new_species, new_cultivar),
        ).fetchone()
        if clash is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"A plant with that genus/species/cultivar already exists "
                    f"(plant {clash['id']}). Merge the two plants instead of "
                    f"editing this one onto the same identity."
                ),
            )

        new_iucn = (iucn_category or "").strip().upper() or None
        if new_iucn is not None and new_iucn not in _IUCN_OVERRIDE_VALUES:
            raise HTTPException(
                status_code=422,
                detail=f"unknown IUCN category {new_iucn!r}",
            )

        try:
            conn.execute(
                "UPDATE plants SET genus = ?, species = ?, cultivar = ?, "
                "common_name = ?, family = ?, iucn_category = ?, notes = ? "
                "WHERE id = ?",
                (genus, new_species, new_cultivar, _clean(common_name),
                 _clean(family), new_iucn, _clean(notes), plant_id),
            )
            if new_iucn is None:
                # Clear the cached empty so the next enrichment re-queries
                # this binomial. Without this, the SET-to-NULL above would be
                # overwritten with '' again on the very next enrich_plant call.
                conn.execute(
                    "DELETE FROM lookup_cache WHERE channel = 'iucn' AND "
                    "query = ?",
                    (f"{genus} {new_species}".lower(),),
                )
            conn.commit()
        except sqlite3.IntegrityError as e:  # the UNIQUE triple, belt-and-braces
            raise HTTPException(
                status_code=409,
                detail="That genus/species/cultivar is already in use - "
                       "merge the plants instead.",
            ) from e
    finally:
        conn.close()

    target = redirect_to or f"/plants/{plant_id}"
    return RedirectResponse(target, status_code=303)


@router.post("/observations/{obs_id}/move-zone", name="observation_move_zone")
async def observation_move_zone(
    obs_id: int,
    location_id: int = Form(...),
    redirect_to: str | None = Form(default=None),
) -> RedirectResponse:
    """Move one observation to a different existing zone (REQ-007, REQ-013).

    The locate stage assigns an observation's zone from the segment it sits
    in; if that was wrong, this re-points just this one observation to a
    location the user picks from the existing zones. The old and new
    locations are both recomputed so the dashboard counts move correctly.

    Only the observation's `location_id` changes - the segment, the mention,
    and every other observation are untouched. To move a whole segment's
    worth of plants, that is a separate (future) action.
    """
    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        obs = conn.execute(
            "SELECT id, plant_id, location_id FROM plant_observations "
            "WHERE id = ?",
            (obs_id,),
        ).fetchone()
        if obs is None:
            raise HTTPException(status_code=404, detail=f"no observation {obs_id}")

        target = conn.execute(
            "SELECT id FROM locations WHERE id = ?", (location_id,)
        ).fetchone()
        if target is None:
            raise HTTPException(
                status_code=404, detail=f"no location {location_id}")

        old_location_id = obs["location_id"]
        conn.execute(
            "UPDATE plant_observations SET location_id = ? WHERE id = ?",
            (location_id, obs_id),
        )
        conn.commit()

        # Recompute both zones - the count leaves the old, joins the new.
        affected = {location_id}
        if old_location_id is not None:
            affected.add(old_location_id)
        recompute_inventory(
            conn, sorted(affected),
            settings.not_visible_days, settings.possibly_gone_days,
        )
        conn.commit()
        plant_id = obs["plant_id"]
    finally:
        conn.close()

    # Default back to the plant page; the mention editor passes its own URL.
    return RedirectResponse(redirect_to or f"/plants/{plant_id}",
                            status_code=303)

"""Three-tier review UX (REQ-037).

- tier 1 `/glance`  - `auto_confirm` observations, skim list, one-click demote
- tier 2 `/review`  - `needs_review` observations, candidate cards
- tier 3 `/unknown` - `needs_id` observations, same cards plus "still unknown"
- `/mentions/{id}` - the per-mention detail / evidence audit page (T-22c)

Review and unknown share one card builder (`_queue_cards`): each card carries
the cached frame, the spoken text, location, timestamp, and the mention's top
resolver candidate with a count of the rest. Cards link to the mention detail
page carrying `?from=` so that page knows which queue to return to.

The frame thumbnails are served by `GET /frames/{run_id}/{ts_ms}` - the locate
stage caches a frame per timestamped mention; this route serves that cache and
extracts the frame on demand if it is missing.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote_plus

import httpx
from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from garden_inventory.config import get_settings
from garden_inventory.corrections import record_correction
from garden_inventory.db import connect
from garden_inventory.models import Plant
from garden_inventory.server import render
from garden_inventory.stages.inventory import get_or_create_plant, recompute_inventory
from garden_inventory.taxonomy import enrich_plant
from pipeline.plantnet.run import extract_frame_at

router = APIRouter()


def _get_or_create_enriched(conn, genus, species, cultivar, common_name):
    """get_or_create_plant, then fill family / native regions / IUCN on a
    newly created plant - the enrichment write_inventory does at ingest.

    Editor actions that create a plant (pick-candidate, re-attribute) would
    otherwise leave it with no family until the next ingest. Best-effort: a
    network failure must not fail the editor action.
    """
    plant_id = get_or_create_plant(conn, genus, species, cultivar, common_name)
    try:
        with httpx.Client() as client:
            enrich_plant(conn, client, plant_id)
    except Exception:  # noqa: BLE001 - enrichment is non-critical
        pass
    return plant_id

_SORTS = {
    "location": "l.name, o.timestamp_s",
    "time": "o.timestamp_s, l.name",
}


@router.get("/glance", response_class=HTMLResponse, name="glance")
def glance(request: Request, sort: str = "location") -> HTMLResponse:
    """Skim list of auto_confirm observations, sortable by location or time."""
    order = _SORTS.get(sort, _SORTS["location"])
    conn = connect(get_settings().db_path)
    try:
        rows = []
        # The frame timestamp follows the placement once a nudge (T-27c) has
        # moved it; COALESCE falls back to the observation's own timestamp.
        for r in conn.execute(
            f"""
            SELECT o.id, o.run_id, o.mention_id, o.plant_id,
                   COALESCE(pl.timestamp_s, o.timestamp_s) AS timestamp_s,
                   o.count, o.identification_confidence,
                   p.genus, p.species, p.cultivar, p.common_name,
                   l.name AS location_name
            FROM plant_observations o
            JOIN plants p ON p.id = o.plant_id
            LEFT JOIN locations l ON l.id = o.location_id
            LEFT JOIN placements pl ON pl.mention_id = o.mention_id
            WHERE o.status = 'auto_confirm'
            ORDER BY {order}
            """
        ).fetchall():
            plant = Plant(
                genus=r["genus"], species=r["species"],
                cultivar=r["cultivar"], common_name=r["common_name"],
            )
            rows.append({
                "id": r["id"],
                "run_id": r["run_id"],
                "mention_id": r["mention_id"],
                "plant_id": r["plant_id"],
                "timestamp_s": r["timestamp_s"],
                "count": r["count"],
                "confidence": r["identification_confidence"],
                "display_name": plant.display_name,
                "common_name": r["common_name"],
                "location_name": r["location_name"],
            })
    finally:
        conn.close()
    return render(request, "glance.html", rows=rows, sort=sort)


@router.post("/observations/{obs_id}/looks-wrong", name="looks_wrong")
async def looks_wrong(obs_id: int) -> RedirectResponse:
    """Demote an auto_confirm observation to needs_review (REQ-037)."""
    conn = connect(get_settings().db_path)
    try:
        obs = conn.execute(
            "SELECT status FROM plant_observations WHERE id = ?", (obs_id,)
        ).fetchone()
        if obs is None:
            raise HTTPException(status_code=404, detail=f"no observation {obs_id}")
        if obs["status"] != "auto_confirm":
            raise HTTPException(
                status_code=409,
                detail="only an auto_confirm observation can be demoted here",
            )
        conn.execute(
            "UPDATE plant_observations SET status = 'needs_review' WHERE id = ?",
            (obs_id,),
        )
        conn.commit()
    finally:
        conn.close()
    return RedirectResponse(url="/glance", status_code=303)


@router.post("/observations/{obs_id}/pick-candidate", name="pick_candidate")
async def pick_candidate(
    request: Request,
    obs_id: int,
    candidate_id: int = Form(...),
    from_queue: str | None = Form(default=None, alias="from"),
    redirect_to: str | None = Form(default=None),
) -> RedirectResponse:
    """Confirm an observation's identity by picking one of its mention's
    candidates (T-27, REQ-013/030/037/040).

    The picked candidate becomes ordinal 1 of its mention; the observation
    re-points at that identity, `identification_confidence` takes the
    candidate's score, and status flips to `auto_confirm`. Picking a
    non-original-top candidate records a correction event so the resolver
    learns the user's mapping (REQ-040). Inventory is recomputed for the
    affected location. Redirects to the next mention in the queue context, or
    back to the queue when there is none.
    """
    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        obs = conn.execute(
            "SELECT id, run_id, mention_id, location_id FROM plant_observations "
            "WHERE id = ?",
            (obs_id,),
        ).fetchone()
        if obs is None:
            raise HTTPException(status_code=404, detail=f"no observation {obs_id}")
        if obs["mention_id"] is None:
            raise HTTPException(
                status_code=409,
                detail="manual-add observation has no candidates to pick from",
            )

        chosen = conn.execute(
            "SELECT id, mention_id, ordinal, genus, species, cultivar, "
            "common_name, score FROM candidates WHERE id = ?",
            (candidate_id,),
        ).fetchone()
        if chosen is None:
            raise HTTPException(
                status_code=404, detail=f"no candidate {candidate_id}")
        if chosen["mention_id"] != obs["mention_id"]:
            raise HTTPException(
                status_code=409,
                detail="candidate does not belong to this observation's mention",
            )

        # Capture the queue order before the pick removes this mention from it,
        # so auto-advance can land on the mention that followed it.
        pre_pick_queue = _queue_mention_ids(conn, from_queue) if from_queue else []

        was_top = chosen["ordinal"] == 1
        if not was_top:
            # Swap the chosen candidate with the current ordinal-1 row. The
            # UNIQUE(mention_id, ordinal) index forbids two rows briefly
            # sharing an ordinal, so move the old top to a temp ordinal first.
            top = conn.execute(
                "SELECT id FROM candidates WHERE mention_id = ? AND ordinal = 1",
                (obs["mention_id"],),
            ).fetchone()
            conn.execute(
                "UPDATE candidates SET ordinal = -1 WHERE id = ?", (top["id"],)
            )
            conn.execute(
                "UPDATE candidates SET ordinal = 1 WHERE id = ?", (chosen["id"],)
            )
            conn.execute(
                "UPDATE candidates SET ordinal = ? WHERE id = ?",
                (chosen["ordinal"], top["id"]),
            )
            # The resolver-set status lives on the (old) top candidate; move it
            # to the new top so candidates.status stays on ordinal 1.
            conn.execute(
                "UPDATE candidates SET status = NULL WHERE id = ?", (top["id"],)
            )

        plant_id = _get_or_create_enriched(
            conn, chosen["genus"], chosen["species"], chosen["cultivar"],
            chosen["common_name"],
        )
        conn.execute(
            "UPDATE plant_observations SET plant_id = ?, "
            "identification_confidence = ?, status = 'auto_confirm' WHERE id = ?",
            (plant_id, chosen["score"], obs_id),
        )
        conn.execute(
            "UPDATE candidates SET status = 'auto_confirm' "
            "WHERE mention_id = ? AND ordinal = 1",
            (obs["mention_id"],),
        )

        # Record a correction event only when the user overrode the resolver's
        # top pick (REQ-040). Picking the already-top candidate is a
        # confirmation, not a correction - nothing to learn.
        if not was_top:
            m = conn.execute(
                "SELECT forms FROM mentions WHERE id = ?", (obs["mention_id"],)
            ).fetchone()
            forms = json.loads(m["forms"]) if m and m["forms"] else {}
            record_correction(
                conn, forms, chosen["genus"], chosen["species"],
                chosen["cultivar"],
            )

        if obs["location_id"] is not None:
            recompute_inventory(
                conn, [obs["location_id"]],
                settings.not_visible_days, settings.possibly_gone_days,
            )
        conn.commit()

        next_id = _next_after_pick(
            conn, from_queue, obs["mention_id"], pre_pick_queue
        )
    finally:
        conn.close()

    # An explicit return target (the walk, say) wins over queue auto-advance.
    if redirect_to:
        return RedirectResponse(url=redirect_to, status_code=303)
    if next_id is not None:
        url = f"/mentions/{next_id}"
        if from_queue:
            url += f"?from={from_queue}"
    else:
        url = f"/{from_queue}" if from_queue in _QUEUE_STATUS else "/review"
    return RedirectResponse(url=url, status_code=303)


@router.post("/observations/{obs_id}/mark-unknown", name="mark_unknown")
async def mark_unknown(
    obs_id: int,
    from_queue: str | None = Form(default=None, alias="from"),
    redirect_to: str | None = Form(default=None),
) -> RedirectResponse:
    """Mark an observation as genuinely unidentified (T-27b, REQ-037).

    Re-points the observation at the `Unidentified` sentinel plant and sets
    `status='needs_id'` - the honest state when no candidate is right and a
    redraw did not help. Recomputes the location's inventory (the sentinel is
    excluded from the curatorial metrics but still counts as an individual)
    and auto-advances to the next mention in the queue.
    """
    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        obs = conn.execute(
            "SELECT id, mention_id, location_id FROM plant_observations "
            "WHERE id = ?",
            (obs_id,),
        ).fetchone()
        if obs is None:
            raise HTTPException(status_code=404, detail=f"no observation {obs_id}")

        pre_queue = _queue_mention_ids(conn, from_queue) if from_queue else []

        # The Unidentified sentinel plant - a genus-only row shared by every
        # unidentified observation (resolver's UNIDENTIFIED_GENUS).
        unknown_id = get_or_create_plant(conn, "Unidentified", None, None)
        conn.execute(
            "UPDATE plant_observations SET plant_id = ?, status = 'needs_id', "
            "identification_confidence = 0.0 WHERE id = ?",
            (unknown_id, obs_id),
        )
        if obs["location_id"] is not None:
            recompute_inventory(
                conn, [obs["location_id"]],
                settings.not_visible_days, settings.possibly_gone_days,
            )
        conn.commit()
        next_id = _next_after_pick(
            conn, from_queue, obs["mention_id"], pre_queue
        )
    finally:
        conn.close()

    if redirect_to:
        return RedirectResponse(url=redirect_to, status_code=303)
    if next_id is not None:
        url = f"/mentions/{next_id}"
        if from_queue:
            url += f"?from={from_queue}"
    else:
        url = f"/{from_queue}" if from_queue in _QUEUE_STATUS else "/unknown"
    return RedirectResponse(url=url, status_code=303)


@router.post("/observations/{obs_id}/pick-plantnet", name="pick_plantnet")
async def pick_plantnet(
    obs_id: int,
    plantnet_id: int = Form(...),
    from_queue: str | None = Form(default=None, alias="from"),
    redirect_to: str | None = Form(default=None),
) -> RedirectResponse:
    """Confirm an observation's identity from a PlantNet candidate (T-27a).

    After a bbox redraw, the fresh PlantNet results are the evidence the user
    wants to act on. The resolver `candidates` table is not re-ranked (journal
    2026-05-18), so this lets the user pick a PlantNet candidate directly: the
    observation re-points at that identity (`auto_confirm`), the location
    recomputes. Records a correction event so the resolver learns the mapping.
    """
    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        obs = conn.execute(
            "SELECT id, mention_id, location_id FROM plant_observations "
            "WHERE id = ?",
            (obs_id,),
        ).fetchone()
        if obs is None:
            raise HTTPException(status_code=404, detail=f"no observation {obs_id}")
        pn = conn.execute(
            "SELECT latin_name FROM plantnet_candidates WHERE id = ?",
            (plantnet_id,),
        ).fetchone()
        if pn is None or not pn["latin_name"]:
            raise HTTPException(
                status_code=404, detail=f"no PlantNet candidate {plantnet_id}")

        # PlantNet latin name -> genus/species. A one-token name is genus-only.
        parts = pn["latin_name"].strip().split()
        genus = parts[0]
        species = parts[1] if len(parts) > 1 else None

        plant_id = _get_or_create_enriched(conn, genus, species, None, None)
        conn.execute(
            "UPDATE plant_observations SET plant_id = ?, status = 'auto_confirm', "
            "identification_confidence = 1.0 WHERE id = ?",
            (plant_id, obs_id),
        )
        if obs["mention_id"] is not None:
            m = conn.execute(
                "SELECT forms FROM mentions WHERE id = ?", (obs["mention_id"],)
            ).fetchone()
            forms = json.loads(m["forms"]) if m and m["forms"] else {}
            record_correction(conn, forms, genus, species, None)
        if obs["location_id"] is not None:
            recompute_inventory(
                conn, [obs["location_id"]],
                settings.not_visible_days, settings.possibly_gone_days,
            )
        conn.commit()
    finally:
        conn.close()
    if redirect_to:
        return RedirectResponse(url=redirect_to, status_code=303)
    url = f"/mentions/{obs['mention_id']}" if obs["mention_id"] else "/"
    if from_queue and obs["mention_id"]:
        url += f"?from={from_queue}"
    return RedirectResponse(url=url, status_code=303)


def _next_after_pick(
    conn, from_queue: str | None, picked_mention_id: int,
    pre_pick_queue: list[int],
) -> int | None:
    """The mention to auto-advance to after a pick (T-27 / T-22d).

    The picked mention has left the queue (it is now `auto_confirm`). Walk the
    pre-pick order from just after the picked mention and return the first id
    still in the queue. Returns None when nothing follows - the queue is empty
    or the picked mention was last."""
    if not from_queue or picked_mention_id not in pre_pick_queue:
        return None
    remaining = set(_queue_mention_ids(conn, from_queue))
    start = pre_pick_queue.index(picked_mention_id) + 1
    for mid in pre_pick_queue[start:]:
        if mid in remaining:
            return mid
    return None


def _parse_confidence(raw: str | None, field: str) -> float | None:
    """Parse an optional 0..1 confidence form field. Empty -> None (cleared).
    Rejects non-numeric or out-of-range values with a 422."""
    if raw is None or raw.strip() == "":
        return None
    try:
        value = float(raw)
    except ValueError as e:
        raise HTTPException(
            status_code=422, detail=f"{field} must be a number") from e
    if not 0.0 <= value <= 1.0:
        raise HTTPException(
            status_code=422, detail=f"{field} must be between 0 and 1")
    return value


@router.post("/observations/{obs_id}/edit", name="edit_observation")
async def edit_observation(
    obs_id: int,
    count: int = Form(...),
    extraction_confidence: str | None = Form(default=None),
    identification_confidence: str | None = Form(default=None),
    timestamp_s: str | None = Form(default=None),
    notes: str | None = Form(default=None),
    redirect_to: str | None = Form(default=None),
) -> RedirectResponse:
    """Edit an observation's own fields (T-23, REQ-013/018/030).

    Count, both confidences, timestamp, and notes. The two confidences are
    independent. Inventory is recomputed synchronously - a count change moves
    `inventory_state`. Presence/dormant is not edited here (see journal
    2026-05-16); that is a per-(plant, location) concern, not an observation
    field. Redirects back to the mention detail page.
    """
    if count < 0:
        raise HTTPException(status_code=422, detail="count cannot be negative")
    ext_conf = _parse_confidence(extraction_confidence, "extraction_confidence")
    id_conf = _parse_confidence(identification_confidence,
                                "identification_confidence")
    ts = None
    if timestamp_s is not None and timestamp_s.strip() != "":
        try:
            ts = float(timestamp_s)
        except ValueError as e:
            raise HTTPException(
                status_code=422, detail="timestamp_s must be a number") from e
    notes_value = notes.strip() if notes and notes.strip() else None
    if notes_value is not None and len(notes_value) > 4000:
        raise HTTPException(status_code=422, detail="notes capped at 4000 chars")

    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        obs = conn.execute(
            "SELECT id, mention_id, location_id FROM plant_observations "
            "WHERE id = ?",
            (obs_id,),
        ).fetchone()
        if obs is None:
            raise HTTPException(status_code=404, detail=f"no observation {obs_id}")
        conn.execute(
            "UPDATE plant_observations SET count = ?, extraction_confidence = ?, "
            "identification_confidence = ?, timestamp_s = ?, notes = ? "
            "WHERE id = ?",
            (count, ext_conf, id_conf, ts, notes_value, obs_id),
        )
        if obs["location_id"] is not None:
            recompute_inventory(
                conn, [obs["location_id"]],
                settings.not_visible_days, settings.possibly_gone_days,
            )
        conn.commit()
        mention_id = obs["mention_id"]
    finally:
        conn.close()

    if redirect_to:
        return RedirectResponse(url=redirect_to, status_code=303)
    if mention_id is not None:
        return RedirectResponse(url=f"/mentions/{mention_id}", status_code=303)
    return RedirectResponse(url="/", status_code=303)


@router.post("/observations/{obs_id}/delete", name="delete_observation")
async def delete_observation(
    obs_id: int,
    redirect_to: str | None = Form(default=None),
) -> RedirectResponse:
    """Delete an observation by marking it `superseded` (T-23, REQ-013/030).

    Soft delete: `recompute_inventory` excludes `superseded` rows, so the
    observation leaves the inventory but its mention/frame/PlantNet history is
    kept for the audit trail. Inventory is recomputed for the location.

    `redirect_to` lets the caller return to the page the delete was triggered
    from (e.g. the plant detail page); default is the dashboard.
    """
    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        obs = conn.execute(
            "SELECT id, location_id FROM plant_observations WHERE id = ?",
            (obs_id,),
        ).fetchone()
        if obs is None:
            raise HTTPException(status_code=404, detail=f"no observation {obs_id}")
        conn.execute(
            "UPDATE plant_observations SET status = 'superseded' WHERE id = ?",
            (obs_id,),
        )
        if obs["location_id"] is not None:
            recompute_inventory(
                conn, [obs["location_id"]],
                settings.not_visible_days, settings.possibly_gone_days,
            )
        conn.commit()
    finally:
        conn.close()
    return RedirectResponse(url=redirect_to or "/", status_code=303)


@router.post("/observations/{obs_id}/reattribute", name="reattribute")
async def reattribute(
    obs_id: int,
    plant_id: str | None = Form(default=None),
    genus: str | None = Form(default=None),
    species: str | None = Form(default=None),
    cultivar: str | None = Form(default=None),
    common_name: str | None = Form(default=None),
    redirect_to: str | None = Form(default=None),
) -> RedirectResponse:
    """Re-attribute an observation to a different plant (T-23a, REQ-013/030/040).

    The escape hatch for when no resolver candidate is right. The body is
    EITHER an existing `plant_id` OR a new identity (`genus` required, the rest
    optional) to look up or create a `plants` row for. The observation keeps
    its mention, timestamp, location, and transcript/frame/PlantNet history -
    only `plant_id` and `identification_confidence` change, and status is set
    to `auto_confirm` (the user has confirmed). A correction event is recorded
    so the resolver learns the mapping (REQ-040); a manual-add observation has
    no spoken form, so nothing is learned from it.
    """
    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        obs = conn.execute(
            "SELECT id, mention_id, location_id FROM plant_observations "
            "WHERE id = ?",
            (obs_id,),
        ).fetchone()
        if obs is None:
            raise HTTPException(status_code=404, detail=f"no observation {obs_id}")

        # An explicit plant_id picks an existing plant; otherwise the free-text
        # identity fields look up or create one.
        if plant_id is not None and plant_id.strip() != "":
            try:
                target_plant_id = int(plant_id)
            except ValueError as e:
                raise HTTPException(
                    status_code=422, detail="plant_id must be an integer") from e
            chosen = conn.execute(
                "SELECT genus, species, cultivar FROM plants WHERE id = ?",
                (target_plant_id,),
            ).fetchone()
            if chosen is None:
                raise HTTPException(
                    status_code=404, detail=f"no plant {target_plant_id}")
            new_genus = chosen["genus"]
            new_species = chosen["species"]
            new_cultivar = chosen["cultivar"]
        else:
            new_genus = (genus or "").strip()
            if not new_genus:
                raise HTTPException(
                    status_code=422,
                    detail="provide an existing plant_id or a new identity "
                           "with at least a genus",
                )
            new_species = (species or "").strip() or None
            new_cultivar = (cultivar or "").strip() or None
            target_plant_id = _get_or_create_enriched(
                conn, new_genus, new_species, new_cultivar,
                (common_name or "").strip() or None,
            )

        conn.execute(
            "UPDATE plant_observations SET plant_id = ?, "
            "identification_confidence = 1.0, status = 'auto_confirm' "
            "WHERE id = ?",
            (target_plant_id, obs_id),
        )

        # Record a correction event when there is a spoken form to learn from.
        # A manual-add observation has no mention, so nothing is recorded.
        if obs["mention_id"] is not None:
            m = conn.execute(
                "SELECT forms FROM mentions WHERE id = ?", (obs["mention_id"],)
            ).fetchone()
            forms = json.loads(m["forms"]) if m and m["forms"] else {}
            record_correction(conn, forms, new_genus, new_species, new_cultivar)

        if obs["location_id"] is not None:
            recompute_inventory(
                conn, [obs["location_id"]],
                settings.not_visible_days, settings.possibly_gone_days,
            )
        conn.commit()
        mention_id = obs["mention_id"]
    finally:
        conn.close()

    if redirect_to:
        return RedirectResponse(url=redirect_to, status_code=303)
    if mention_id is not None:
        return RedirectResponse(url=f"/mentions/{mention_id}", status_code=303)
    return RedirectResponse(url="/", status_code=303)


@router.post("/observations/bulk-reattribute", name="bulk_reattribute")
async def bulk_reattribute(
    obs_ids: list[int] = Form(...),  # noqa: B008
    plant_id: str | None = Form(default=None),
    genus: str | None = Form(default=None),
    species: str | None = Form(default=None),
    cultivar: str | None = Form(default=None),
    common_name: str | None = Form(default=None),
    redirect_to: str | None = Form(default=None),
) -> RedirectResponse:
    """Re-attribute several observations to one identity at once (T-43, REQ-043).

    The bulk form of single re-attribute (`POST /observations/{id}/reattribute`):
    for when the resolver mislabelled several observations the same way. The
    body is a list of `obs_ids` plus EITHER an existing `plant_id` OR a new
    identity (`genus` required). Each ticked observation is re-pointed to the
    target plant, `identification_confidence` set to 1.0 and status to
    `auto_confirm`; a correction event is recorded per observation that has a
    mention. Inventory is recomputed once over every affected location. No
    `plants` rows are folded or deleted - that is merge (T-24).
    """
    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        # Resolve the target identity once - same logic as single re-attribute.
        if plant_id is not None and plant_id.strip() != "":
            try:
                target_plant_id = int(plant_id)
            except ValueError as e:
                raise HTTPException(
                    status_code=422, detail="plant_id must be an integer") from e
            chosen = conn.execute(
                "SELECT genus, species, cultivar FROM plants WHERE id = ?",
                (target_plant_id,),
            ).fetchone()
            if chosen is None:
                raise HTTPException(
                    status_code=404, detail=f"no plant {target_plant_id}")
            new_genus = chosen["genus"]
            new_species = chosen["species"]
            new_cultivar = chosen["cultivar"]
        else:
            new_genus = (genus or "").strip()
            if not new_genus:
                raise HTTPException(
                    status_code=422,
                    detail="provide an existing plant_id or a new identity "
                           "with at least a genus",
                )
            new_species = (species or "").strip() or None
            new_cultivar = (cultivar or "").strip() or None
            target_plant_id = _get_or_create_enriched(
                conn, new_genus, new_species, new_cultivar,
                (common_name or "").strip() or None,
            )

        affected_locations: set[int] = set()
        for obs_id in obs_ids:
            obs = conn.execute(
                "SELECT id, mention_id, location_id FROM plant_observations "
                "WHERE id = ?",
                (obs_id,),
            ).fetchone()
            if obs is None:
                raise HTTPException(
                    status_code=404, detail=f"no observation {obs_id}")
            conn.execute(
                "UPDATE plant_observations SET plant_id = ?, "
                "identification_confidence = 1.0, status = 'auto_confirm' "
                "WHERE id = ?",
                (target_plant_id, obs_id),
            )
            if obs["mention_id"] is not None:
                m = conn.execute(
                    "SELECT forms FROM mentions WHERE id = ?",
                    (obs["mention_id"],),
                ).fetchone()
                forms = json.loads(m["forms"]) if m and m["forms"] else {}
                record_correction(
                    conn, forms, new_genus, new_species, new_cultivar)
            if obs["location_id"] is not None:
                affected_locations.add(obs["location_id"])

        if affected_locations:
            recompute_inventory(
                conn, list(affected_locations),
                settings.not_visible_days, settings.possibly_gone_days,
            )
        conn.commit()
    finally:
        conn.close()

    return RedirectResponse(url=redirect_to or "/", status_code=303)


def _queue_cards(conn, status: str) -> list[dict]:
    """Cards for the review/unknown queues: every observation in `status`,
    each with its mention's top resolver candidate and the count of the rest.

    The candidate identity comes from `candidates` keyed by the observation's
    `mention_id`; ordinal 1 is the top candidate.
    """
    cards = []
    # COALESCE: a nudged placement timestamp (T-27c) overrides the
    # observation's own; otherwise the observation timestamp stands.
    for o in conn.execute(
        """
        SELECT o.id, o.run_id, o.mention_id,
               COALESCE(pl.timestamp_s, o.timestamp_s) AS timestamp_s,
               o.count, o.identification_confidence,
               m.spoken_text,
               l.name AS location_name
        FROM plant_observations o
        LEFT JOIN mentions m ON m.id = o.mention_id
        LEFT JOIN locations l ON l.id = o.location_id
        LEFT JOIN placements pl ON pl.mention_id = o.mention_id
        WHERE o.status = ?
        ORDER BY l.name, o.timestamp_s, o.id
        """,
        (status,),
    ).fetchall():
        top = None
        remaining = 0
        if o["mention_id"] is not None:
            cand_rows = conn.execute(
                "SELECT ordinal, genus, species, cultivar, common_name, score "
                "FROM candidates WHERE mention_id = ? ORDER BY ordinal",
                (o["mention_id"],),
            ).fetchall()
            if cand_rows:
                c = cand_rows[0]
                top = {
                    "display_name": Plant(
                        genus=c["genus"], species=c["species"],
                        cultivar=c["cultivar"], common_name=c["common_name"],
                    ).display_name,
                    "score": c["score"],
                }
                remaining = len(cand_rows) - 1
        cards.append({
            "id": o["id"],
            "run_id": o["run_id"],
            "mention_id": o["mention_id"],
            "timestamp_s": o["timestamp_s"],
            "count": o["count"],
            "spoken_text": o["spoken_text"],
            "location_name": o["location_name"],
            "top_candidate": top,
            "remaining_candidates": remaining,
        })
    return cards


@router.get("/review", response_class=HTMLResponse, name="review")
def review(request: Request) -> HTMLResponse:
    """Tier 2: the needs_review queue (REQ-037)."""
    conn = connect(get_settings().db_path)
    try:
        cards = _queue_cards(conn, "needs_review")
    finally:
        conn.close()
    return render(request, "review.html", cards=cards)


@router.get("/unknown", response_class=HTMLResponse, name="unknown")
def unknown(request: Request) -> HTMLResponse:
    """Tier 3: the needs_id queue (REQ-037)."""
    conn = connect(get_settings().db_path)
    try:
        cards = _queue_cards(conn, "needs_id")
    finally:
        conn.close()
    return render(request, "unknown.html", cards=cards)


def _video_path_for_run(conn, run_id: int) -> Path | None:
    """The video file for a run, located under VIDEOS_DIR.

    The `videos` table stores `filename` and `sha256` but no path. Web uploads
    store the file as `<sha256>.<ext>`; CLI ingests keep the original filename.
    Try the stored filename first, then fall back to the sha256 glob, so a run
    ingested either way resolves.
    """
    row = conn.execute(
        "SELECT v.sha256, v.filename FROM runs r JOIN videos v ON v.id = r.video_id "
        "WHERE r.id = ?",
        (run_id,),
    ).fetchone()
    if row is None:
        return None
    videos_dir = Path(get_settings().videos_dir)
    by_name = videos_dir / row["filename"]
    if by_name.is_file():
        return by_name
    matches = sorted(videos_dir.glob(f"{row['sha256']}.*"))
    return matches[0] if matches else None


@router.get("/frames/{run_id}/{ts_ms}", name="frame")
def frame(run_id: int, ts_ms: int) -> FileResponse:
    """Serve the cached video frame for a run at `ts_ms` milliseconds.

    The locate stage caches frames at `data/frames/<run_id>/locate/`; this
    route serves that cache and extracts the frame on demand if it is absent.
    """
    settings = get_settings()
    cache = (
        Path(settings.output_dir).parent / "data" / "frames"
        / str(run_id) / "glance"
    )
    out = cache / f"frame_{ts_ms:07d}.jpg"
    if not out.exists():
        conn = connect(settings.db_path)
        try:
            video = _video_path_for_run(conn, run_id)
        finally:
            conn.close()
        if video is None or not video.exists():
            raise HTTPException(status_code=404, detail="video not available")
        extract_frame_at(video, ts_ms / 1000.0, out)
    return FileResponse(out, media_type="image/jpeg")


# --- T-27a: redraw bounding box + re-run PlantNet (REQ-005/013/030/037) ---


def _observation_placement(conn, obs_id: int) -> dict | None:
    """The observation, its mention, run, frame timestamp, and current bbox -
    everything the redraw page and handler need. None if the observation or
    its placement is missing.

    Timestamp resolution order: a nudged placement timestamp > the mention's
    spoken time > the observation's own timestamp. The last fallback is what
    lets a manual-added observation use its synthetic photo timestamp (set by
    manual-add when a photo was uploaded), so the redraw page works on photos
    that were not part of an ingest run.
    """
    row = conn.execute(
        "SELECT o.id, o.mention_id, o.run_id, o.timestamp_s AS obs_ts, "
        "pl.timestamp_s AS pl_ts, "
        "pl.bbox_x, pl.bbox_y, pl.bbox_w, pl.bbox_h, "
        "m.video_ts_s "
        "FROM plant_observations o "
        "LEFT JOIN placements pl ON pl.mention_id = o.mention_id "
        "LEFT JOIN mentions m ON m.id = o.mention_id "
        "WHERE o.id = ?",
        (obs_id,),
    ).fetchone()
    if row is None or row["mention_id"] is None:
        return None
    ts = (row["pl_ts"] if row["pl_ts"] is not None
          else row["video_ts_s"] if row["video_ts_s"] is not None
          else row["obs_ts"])
    if ts is None:
        return None
    has_box = all(row[c] is not None
                  for c in ("bbox_x", "bbox_y", "bbox_w", "bbox_h"))
    return {
        "obs_id": row["id"],
        "mention_id": row["mention_id"],
        "run_id": row["run_id"],
        "timestamp_s": ts,
        "bbox": (row["bbox_x"], row["bbox_y"], row["bbox_w"], row["bbox_h"])
                if has_box else None,
    }


@router.get("/observations/{obs_id}/placement", response_class=HTMLResponse,
            name="redraw_placement")
def redraw_placement(
    request: Request, obs_id: int,
    return_to: str | None = Query(default=None),
) -> HTMLResponse:
    """The redraw page: the observation's frame with its current bounding box,
    for the user to drag a new box (T-27a).

    `return_to` (a walk URL) is threaded through so the redraw page and its
    two steps keep the "back to the walk" context.
    """
    conn = connect(get_settings().db_path)
    try:
        pl = _observation_placement(conn, obs_id)
    finally:
        conn.close()
    if pl is None:
        raise HTTPException(
            status_code=404,
            detail="observation has no frame to redraw a box on",
        )
    return render(
        request, "redraw_bbox.html",
        obs_id=obs_id, mention_id=pl["mention_id"], run_id=pl["run_id"],
        ts_ms=int(round(pl["timestamp_s"] * 1000)), bbox=pl["bbox"],
        return_to=return_to,
    )


@router.post("/observations/{obs_id}/save-bbox", name="save_bbox")
async def save_bbox(
    obs_id: int,
    bbox_x: float = Form(...),
    bbox_y: float = Form(...),
    bbox_w: float = Form(...),
    bbox_h: float = Form(...),
    return_to: str | None = Form(default=None),
) -> RedirectResponse:
    """Save a hand-drawn bounding box (step 1 of the redraw flow, T-27a).

    Writes the new box (`source='manual'`) onto the observation's placement,
    inserting a placement row if there is not one yet (a manually-added
    observation may have none). No PlantNet call and no quota use - that is
    the separate `redraw-bbox` step. Returns to the redraw page.
    """
    box = (bbox_x, bbox_y, bbox_w, bbox_h)
    if not all(0.0 <= v <= 1.0 for v in box) or bbox_w <= 0 or bbox_h <= 0:
        raise HTTPException(status_code=422, detail="bbox must be normalised 0..1")

    conn = connect(get_settings().db_path)
    try:
        obs = conn.execute(
            "SELECT id, mention_id, timestamp_s FROM plant_observations "
            "WHERE id = ?",
            (obs_id,),
        ).fetchone()
        if obs is None:
            raise HTTPException(status_code=404, detail=f"no observation {obs_id}")
        if obs["mention_id"] is None:
            raise HTTPException(
                status_code=409,
                detail="this observation has no frame to draw a box on")
        existing = conn.execute(
            "SELECT 1 FROM placements WHERE mention_id = ?",
            (obs["mention_id"],),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE placements SET bbox_x = ?, bbox_y = ?, bbox_w = ?, "
                "bbox_h = ?, source = 'manual', updated_at = datetime('now') "
                "WHERE mention_id = ?",
                (*box, obs["mention_id"]),
            )
        else:
            conn.execute(
                "INSERT INTO placements(mention_id, observation_id, "
                "timestamp_s, bbox_x, bbox_y, bbox_w, bbox_h, source, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'manual', "
                "datetime('now'))",
                (obs["mention_id"], obs_id, obs["timestamp_s"], *box),
            )
        conn.commit()
    finally:
        conn.close()
    # Stay on the redraw page (step 2 still to do), keeping the walk context.
    url = f"/observations/{obs_id}/placement"
    if return_to:
        url += f"?return_to={quote_plus(return_to)}"
    return RedirectResponse(url, status_code=303)


@router.post("/observations/{obs_id}/redraw-bbox", name="redraw_bbox")
async def redraw_bbox(
    obs_id: int,
    return_to: str | None = Form(default=None),
) -> RedirectResponse:
    """Re-run PlantNet on the observation's current crop box (step 2, T-27a).

    Uses the box already saved on the `placements` row (see `save-bbox`),
    supersedes the mention's existing `plantnet_candidates`, crops the frame
    to that box, calls PlantNet, and inserts the fresh candidates
    (`bbox_source='manual_redraw'`). The user then picks one on the mention
    page; the redraw does not re-run the resolver (see journal 2026-05-18).
    """
    from garden_inventory.stages.validate import (
        _persist_candidates,
        _record_quota_use,
        crop_to_bbox,
        quota_remaining,
    )
    from pipeline.plantnet.run import extract_frame_at, identify

    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        pl = _observation_placement(conn, obs_id)
        if pl is None:
            raise HTTPException(status_code=404, detail=f"no observation {obs_id}")
        if pl["bbox"] is None:
            raise HTTPException(
                status_code=409,
                detail="draw and save a crop box before re-running PlantNet.",
            )
        if quota_remaining(conn, settings.plantnet_daily_limit) < 1:
            raise HTTPException(
                status_code=409,
                detail="PlantNet daily quota is used up - try again tomorrow.",
            )

        box = pl["bbox"]
        # Crop the frame to the saved box and re-identify. The frame is
        # usually already on disk (extracted at ingest, or written by
        # manual-add). Fall back to extracting from the source video only
        # when the cached frame is missing - manual-add observations have no
        # source video, and that is fine: their photo IS the cached frame.
        cache = (Path(settings.output_dir).parent / "data" / "frames"
                 / str(pl["run_id"]) / "glance")
        ts_ms = int(round(pl["timestamp_s"] * 1000))
        frame = cache / f"frame_{ts_ms:07d}.jpg"
        if not frame.exists():
            video = _video_path_for_run(conn, pl["run_id"])
            if video is None or not video.exists():
                raise HTTPException(
                    status_code=404,
                    detail="frame not cached and no source video available",
                )
            extract_frame_at(video, pl["timestamp_s"], frame)
        crop = cache / f"redraw_{obs_id}_{ts_ms:07d}.jpg"
        crop_to_bbox(frame, box, crop)
        from garden_inventory.settings_store import get_plantnet_api_key
        api_key = get_plantnet_api_key(conn)
        if api_key is None:
            raise HTTPException(
                status_code=409,
                detail="PlantNet is not configured - set a key on Settings.",
            )
        response, _elapsed, _remaining = identify(crop, api_key, organs="auto")
        _record_quota_use(conn, 1)

        # Supersede the mention's old candidates, write the fresh ones.
        conn.execute(
            "UPDATE plantnet_candidates SET superseded_at = datetime('now') "
            "WHERE mention_id = ? AND superseded_at IS NULL",
            (pl["mention_id"],),
        )
        _persist_candidates(conn, pl["mention_id"], response)
        conn.execute(
            "UPDATE plantnet_candidates SET bbox_source = 'manual_redraw' "
            "WHERE mention_id = ? AND superseded_at IS NULL",
            (pl["mention_id"],),
        )
        conn.commit()
    finally:
        conn.close()
    # Back to the mention page - the new PlantNet candidates are there to
    # pick; carry the walk context so "back to the walk" survives.
    url = f"/mentions/{pl['mention_id']}"
    if return_to:
        url += f"?return_to={quote_plus(return_to)}"
    return RedirectResponse(url, status_code=303)


# --- T-27c: nudge a mention's frame (REQ-013/030/037) ---


@router.post("/observations/{obs_id}/nudge-frame", name="nudge_frame")
async def nudge_frame(
    obs_id: int,
    timestamp_s: float = Form(...),
    return_to: str | None = Form(default=None),
) -> RedirectResponse:
    """Move the placement's frame timestamp to `timestamp_s` (T-27c).

    Corrects *which frame* the mention shows when the camera reached the plant
    a moment after it was named. Only `placements.timestamp_s` changes - the
    bbox and `source` are left alone, and `mentions.video_ts_s` (the spoken
    time) is not touched. No PlantNet re-run - this is a frame fix, not an
    identity change.

    Saving a frame is an intermediate tweak: it returns to the mention page
    (not the walk), but carries any `return_to` through so the "back to the
    walk" link survives.
    """
    if timestamp_s < 0:
        raise HTTPException(status_code=422, detail="timestamp_s must be >= 0")
    conn = connect(get_settings().db_path)
    try:
        pl = _observation_placement(conn, obs_id)
        if pl is None:
            raise HTTPException(status_code=404, detail=f"no observation {obs_id}")
        conn.execute(
            "UPDATE placements SET timestamp_s = ?, "
            "updated_at = datetime('now') WHERE mention_id = ?",
            (timestamp_s, pl["mention_id"]),
        )
        conn.commit()
        mention_id = pl["mention_id"]
    finally:
        conn.close()
    url = f"/mentions/{mention_id}"
    if return_to:
        url += f"?return_to={quote_plus(return_to)}"
    return RedirectResponse(url, status_code=303)


# --- T-22c: mention detail page (REQ-037, REQ-005, REQ-013) ---

# Which observation statuses each queue context holds, for prev/next nav.
_QUEUE_STATUS = {
    "glance": "auto_confirm",
    "review": "needs_review",
    "unknown": "needs_id",
}


def _queue_mention_ids(conn, from_queue: str) -> list[int]:
    """Ordered mention ids for a queue context, for prev/next on the detail
    page. Same ordering as the queue list (location, then timestamp)."""
    status = _QUEUE_STATUS.get(from_queue)
    if status is None:
        return []
    rows = conn.execute(
        """
        SELECT o.mention_id
        FROM plant_observations o
        LEFT JOIN locations l ON l.id = o.location_id
        WHERE o.status = ? AND o.mention_id IS NOT NULL
        ORDER BY l.name, o.timestamp_s, o.id
        """,
        (status,),
    ).fetchall()
    return [r["mention_id"] for r in rows]


def _candidate_view(conn, mention_id: int) -> list[dict]:
    """The mention's ranked candidates with parsed slots and channel evidence."""
    out = []
    for c in conn.execute(
        "SELECT id, ordinal, genus, species, cultivar, common_name, score, "
        "slots_hit, channel_evidence, status "
        "FROM candidates WHERE mention_id = ? ORDER BY ordinal",
        (mention_id,),
    ).fetchall():
        plant = Plant(genus=c["genus"], species=c["species"],
                      cultivar=c["cultivar"], common_name=c["common_name"])
        out.append({
            "id": c["id"],
            "ordinal": c["ordinal"],
            "genus": c["genus"],
            "species": c["species"],
            "display_name": plant.display_name,
            "common_name": c["common_name"],
            "score": c["score"],
            "status": c["status"],
            "slots_hit": json.loads(c["slots_hit"]) if c["slots_hit"] else {},
            "channel_evidence": (
                json.loads(c["channel_evidence"]) if c["channel_evidence"] else {}
            ),
        })
    return out


@router.get("/mentions/{mention_id}", response_class=HTMLResponse,
            name="mention_detail")
def mention_detail(
    request: Request,
    mention_id: int,
    from_queue: str | None = Query(default=None, alias="from"),
    return_to: str | None = Query(default=None),
) -> HTMLResponse:
    """Per-mention evidence audit: frame + bbox, candidates, parse output,
    discourse anchor, raw artefacts. The `?from=` query param sets the
    prev/next nav context and the back link (`from` is a Python keyword, so
    the argument is `from_queue` with an alias)."""
    conn = connect(get_settings().db_path)
    try:
        m = conn.execute(
            "SELECT id, run_id, segment_id, spoken_text, forms, reference, "
            "count, hedging_text, notes, extraction_confidence, video_ts_s, "
            "reconsider_raw FROM mentions WHERE id = ?",
            (mention_id,),
        ).fetchone()
        if m is None:
            raise HTTPException(status_code=404, detail=f"no mention {mention_id}")

        candidates = _candidate_view(conn, mention_id)

        # The observation for this mention, if write_inventory created one.
        # Pick-candidate and the edit form act on the observation; its current
        # field values populate the edit form.
        obs_row = conn.execute(
            "SELECT id, plant_id, status, count, extraction_confidence, "
            "identification_confidence, timestamp_s, notes, location_id "
            "FROM plant_observations WHERE mention_id = ?",
            (mention_id,),
        ).fetchone()

        # User-uploaded photos attached to this observation (REQ-049, T-61).
        from garden_inventory.routes.observation_photos import (
            photos_for_observation,
        )
        obs_photos = (
            photos_for_observation(conn, obs_row["id"]) if obs_row else []
        )

        # The plant behind this observation - shown read-only on the page;
        # editing the plant happens on the plant page.
        plant = None
        if obs_row is not None and obs_row["plant_id"] is not None:
            plant = conn.execute(
                "SELECT id, genus, species, cultivar, common_name, family, "
                "notes FROM plants WHERE id = ?",
                (obs_row["plant_id"],),
            ).fetchone()

        placement = conn.execute(
            "SELECT timestamp_s, bbox_x, bbox_y, bbox_w, bbox_h, "
            "vlm_confidence, source FROM placements WHERE mention_id = ?",
            (mention_id,),
        ).fetchone()

        # Transcript context: the segment this mention sits in.
        segment = None
        if m["segment_id"] is not None:
            segment = conn.execute(
                "SELECT s.start_s, s.end_s, l.name AS location_name "
                "FROM location_segments s "
                "LEFT JOIN locations l ON l.id = s.location_id "
                "WHERE s.id = ?",
                (m["segment_id"],),
            ).fetchone()

        # Discourse cluster this mention belongs to, if any.
        cluster = None
        for dc in conn.execute(
            "SELECT id, anchor_genus, anchor_species, anchor_strength, "
            "member_mention_ids FROM discourse_clusters WHERE run_id = ?",
            (m["run_id"],),
        ).fetchall():
            members = json.loads(dc["member_mention_ids"])
            if mention_id in members:
                cluster = {
                    "id": dc["id"],
                    "anchor": " ".join(
                        x for x in (dc["anchor_genus"], dc["anchor_species"])
                        if x
                    ) or "(unresolved)",
                    "strength": dc["anchor_strength"],
                    "member_count": len(members),
                }
                break

        # PlantNet raw responses for the raw-artefacts section. Each row gets
        # external reference links: GBIF (exact taxon page, keyed on the
        # gbif.id PlantNet returns in raw_response) and Wikipedia (article by
        # the latin name, best-effort).
        plantnet_raw = []
        plantnet_redrawn = False  # any current candidate from a manual redraw?
        for p in conn.execute(
            "SELECT id, rank, latin_name, common_name, score, raw_response, "
            "bbox_source "
            "FROM plantnet_candidates "
            "WHERE mention_id = ? AND superseded_at IS NULL ORDER BY rank",
            (mention_id,),
        ).fetchall():
            if p["bbox_source"] == "manual_redraw":
                plantnet_redrawn = True
            gbif_id = None
            if p["raw_response"]:
                try:
                    gbif_id = json.loads(p["raw_response"]).get("gbif", {}).get("id")
                except (json.JSONDecodeError, AttributeError):
                    gbif_id = None
            plantnet_raw.append({
                "id": p["id"],
                "rank": p["rank"],
                "latin_name": p["latin_name"],
                "common_name": p["common_name"],
                "score": p["score"],
                "raw_response": p["raw_response"],
                "gbif_url": f"https://www.gbif.org/species/{gbif_id}"
                            if gbif_id else None,
                # Wikipedia *search*, not a guessed article URL - a plant is
                # often under a common name or a synonym, so a direct article
                # link would 404. Search always lands somewhere useful.
                "wiki_url": (
                    "https://en.wikipedia.org/w/index.php?search="
                    + quote_plus(p["latin_name"].strip())
                ) if p["latin_name"] else None,
            })

        # Every resolver candidate gets GBIF + Wikipedia links so the reviewer
        # can always look the name up - especially when the resolver and
        # PlantNet disagree, which is exactly when an external check matters.
        # A candidate that matches a PlantNet result (keyed on "genus species",
        # case-insensitive) gets the exact GBIF taxon link from PlantNet's
        # stored gbif id; otherwise it gets a GBIF name-search link.
        plantnet_by_name = {
            (p["latin_name"] or "").strip().lower(): p
            for p in plantnet_raw if p["latin_name"]
        }
        for cand in candidates:
            genus = (cand.get("genus") or "").strip()
            if not genus:
                continue
            name = f"{genus} {cand['species']}".strip() if cand.get("species") \
                else genus
            match = plantnet_by_name.get(name.lower())
            if match and match["gbif_url"]:
                cand["gbif_url"] = match["gbif_url"]
            else:
                cand["gbif_url"] = (
                    "https://www.gbif.org/species/search?q="
                    + quote_plus(name)
                )
            cand["wiki_url"] = (
                "https://en.wikipedia.org/w/index.php?search="
                + quote_plus(name)
            )

        # Existing plants for the re-attribute picker (T-23a). Small list -
        # the whole inventory fits in a <select>, no search endpoint needed.
        plant_options = [
            {"id": p["id"],
             "label": Plant(genus=p["genus"], species=p["species"],
                            cultivar=p["cultivar"],
                            common_name=p["common_name"]).display_name}
            for p in conn.execute(
                "SELECT id, genus, species, cultivar, common_name FROM plants "
                "ORDER BY genus, species, cultivar"
            ).fetchall()
        ]

        # Existing zones for the move-zone picker - re-points this one
        # observation if the locate stage put it in the wrong zone.
        zone_options = [
            {"id": z["id"], "name": z["name"]}
            for z in conn.execute(
                "SELECT id, name FROM locations ORDER BY name"
            ).fetchall()
        ]

        # Prev/next within the queue context.
        prev_id = next_id = None
        position = None
        if from_queue:
            ids = _queue_mention_ids(conn, from_queue)
            if mention_id in ids:
                i = ids.index(mention_id)
                position = (i + 1, len(ids))
                if i > 0:
                    prev_id = ids[i - 1]
                if i < len(ids) - 1:
                    next_id = ids[i + 1]
    finally:
        conn.close()

    bbox = None
    if placement and placement["bbox_x"] is not None:
        bbox = {
            "x": placement["bbox_x"], "y": placement["bbox_y"],
            "w": placement["bbox_w"], "h": placement["bbox_h"],
            "source": placement["source"],
        }

    # The displayed frame: the placement's timestamp once set (a nudge moves
    # it off the spoken time), else the mention's spoken time, else the
    # observation's own timestamp - a photo-upload manual-add has no
    # placement and no spoken time but stores its photo at the observation's
    # synthetic timestamp.
    frame_ts_s = None
    if placement and placement["timestamp_s"] is not None:
        frame_ts_s = placement["timestamp_s"]
    elif m["video_ts_s"] is not None:
        frame_ts_s = m["video_ts_s"]
    elif obs_row is not None and obs_row["timestamp_s"] is not None:
        frame_ts_s = obs_row["timestamp_s"]
    ts_ms = int(round(frame_ts_s * 1000)) if frame_ts_s is not None else None

    return render(
        request, "mention_detail.html",
        m=m,
        forms=json.loads(m["forms"]) if m["forms"] else {},
        reference=json.loads(m["reference"]) if m["reference"] else {},
        candidates=candidates,
        obs_id=obs_row["id"] if obs_row else None,
        obs_status=obs_row["status"] if obs_row else None,
        observation=obs_row,
        plant=plant,
        plant_options=plant_options,
        zone_options=zone_options,
        bbox=bbox,
        ts_ms=ts_ms,
        frame_ts_s=frame_ts_s,
        segment=segment,
        cluster=cluster,
        plantnet_raw=plantnet_raw,
        plantnet_redrawn=plantnet_redrawn,
        obs_photos=obs_photos,
        from_queue=from_queue,
        return_to=return_to,
        prev_id=prev_id, next_id=next_id, position=position,
    )

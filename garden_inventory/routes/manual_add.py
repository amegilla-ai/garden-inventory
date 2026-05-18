"""Manual add - record a plant the ingest pipeline missed (T-29).

Flow: upload a photo of the missed plant, PlantNet identifies it, the user
confirms an identity (a PlantNet candidate or a typed one), and the
observation is created - in a chosen zone, on a shared "Manual additions"
sentinel run (the schema requires every observation to belong to a run).

The photo upload + PlantNet identify is the first slice; the spec's
video-position picker is deferred (see journal 2026-05-18).
"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.routes.review import _get_or_create_enriched
from garden_inventory.server import render
from garden_inventory.stages.inventory import recompute_inventory

router = APIRouter()

_SENTINEL_VIDEO = "__manual__"


def _uploads_dir() -> Path:
    d = Path(get_settings().output_dir).parent / "data" / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _manual_run_id(conn) -> int:
    """The shared 'Manual additions' run, created once on demand.

    Every observation needs a run (runs.video_id and observation.run_id are
    both NOT NULL); a hand-added plant has no real video, so one sentinel
    video + run carry them all.
    """
    row = conn.execute(
        "SELECT r.id FROM runs r JOIN videos v ON v.id = r.video_id "
        "WHERE v.sha256 = ?",
        (_SENTINEL_VIDEO,),
    ).fetchone()
    if row:
        return row["id"]
    vid = conn.execute(
        "INSERT INTO videos(sha256, filename) VALUES (?, 'manual additions')",
        (_SENTINEL_VIDEO,),
    ).lastrowid
    return conn.execute(
        "INSERT INTO runs(video_id, mode, status, started_at) "
        "VALUES (?, 'add_or_update', 'live', datetime('now'))",
        (vid,),
    ).lastrowid


def _zones(conn) -> list[dict]:
    return [
        {"id": r["id"], "name": r["name"]}
        for r in conn.execute(
            "SELECT id, name FROM locations ORDER BY name"
        ).fetchall()
    ]


@router.get("/manual-add", response_class=HTMLResponse, name="manual_add_form")
def manual_add_form(request: Request) -> HTMLResponse:
    """The manual-add form: pick a zone, upload a photo, give a name."""
    conn = connect(get_settings().db_path)
    try:
        zones = _zones(conn)
    finally:
        conn.close()
    return render(request, "manual_add.html", zones=zones, candidates=None,
                  photo_token=None)


@router.post("/manual-add/identify", response_class=HTMLResponse,
             name="manual_add_identify")
async def manual_add_identify(
    request: Request, photo: UploadFile
) -> HTMLResponse:
    """Save the uploaded photo and PlantNet-identify it; re-render the form
    with the candidates so the user can pick an identity."""
    settings = get_settings()
    suffix = Path(photo.filename or "photo.jpg").suffix or ".jpg"
    token = uuid.uuid4().hex
    staged = _uploads_dir() / f"staged_{token}{suffix}"
    with staged.open("wb") as out:
        shutil.copyfileobj(photo.file, out)

    from pipeline.plantnet.run import identify, summarise

    candidates = []
    error = None
    try:
        response, _elapsed, _remaining = identify(
            staged, settings.plantnet_api_key, organs="auto"
        )
        candidates = summarise(response)
    except Exception:  # noqa: BLE001 - identify is best-effort here
        error = ("PlantNet could not identify the photo - type the name "
                 "below instead.")

    conn = connect(settings.db_path)
    try:
        zones = _zones(conn)
    finally:
        conn.close()
    return render(request, "manual_add.html", zones=zones,
                  candidates=candidates, photo_token=token + suffix,
                  identify_error=error)


@router.post("/manual-add", name="manual_add")
async def manual_add(
    location_id: int = Form(...),
    genus: str = Form(...),
    species: str | None = Form(default=None),
    cultivar: str | None = Form(default=None),
    common_name: str | None = Form(default=None),
    count: int = Form(default=1),
    photo_token: str | None = Form(default=None),
) -> RedirectResponse:
    """Create the manual observation - in `location_id`, on the sentinel run,
    `source='manual'`, `status='auto_confirm'`. Moves the staged photo to its
    permanent name and recomputes the zone."""
    genus = (genus or "").strip()
    if not genus:
        raise HTTPException(status_code=422, detail="genus is required")
    if count < 1:
        raise HTTPException(status_code=422, detail="count must be at least 1")

    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        if conn.execute(
            "SELECT 1 FROM locations WHERE id = ?", (location_id,)
        ).fetchone() is None:
            raise HTTPException(status_code=404,
                                detail=f"no location {location_id}")
        run_id = _manual_run_id(conn)
        plant_id = _get_or_create_enriched(
            conn, genus,
            (species or "").strip() or None,
            (cultivar or "").strip() or None,
            (common_name or "").strip() or None,
        )
        cur = conn.execute(
            "INSERT INTO plant_observations(run_id, plant_id, location_id, "
            "count, source, status, identification_confidence, created_at) "
            "VALUES (?, ?, ?, ?, 'manual', 'auto_confirm', 1.0, "
            "datetime('now'))",
            (run_id, plant_id, location_id, count),
        )
        obs_id = cur.lastrowid

        # If a photo was uploaded, make it the observation's frame: give the
        # observation a synthetic timestamp (the obs id, so it is unique on
        # the sentinel run) and save the photo where GET /frames/{run}/{ts_ms}
        # serves from. Every thumbnail then resolves to the photo - no
        # template change, and no video extraction is attempted (the file is
        # already there).
        staged = _uploads_dir() / f"staged_{photo_token}" if photo_token else None
        if staged is not None and staged.is_file():
            ts_ms = obs_id * 1000
            conn.execute(
                "UPDATE plant_observations SET timestamp_s = ? WHERE id = ?",
                (ts_ms / 1000.0, obs_id),
            )
            frame_dir = (Path(settings.output_dir).parent / "data" / "frames"
                         / str(run_id) / "glance")
            frame_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(staged),
                        str(frame_dir / f"frame_{ts_ms:07d}.jpg"))
            # Keep a copy under uploads/ keyed on the observation too.
            shutil.copyfile(str(frame_dir / f"frame_{ts_ms:07d}.jpg"),
                            str(_uploads_dir() / f"obs_{obs_id}.jpg"))

        recompute_inventory(
            conn, [location_id],
            settings.not_visible_days, settings.possibly_gone_days,
        )
        conn.commit()
    finally:
        conn.close()

    return RedirectResponse(f"/plants/{plant_id}", status_code=303)

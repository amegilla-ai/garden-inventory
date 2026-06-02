"""Manual add - record a plant the ingest pipeline missed (T-29).

Flow: upload a photo of the missed plant, PlantNet identifies it, the user
confirms an identity (a PlantNet candidate or a typed one), and the
observation is created - in a chosen zone, on a shared "Manual additions"
sentinel run (the schema requires every observation to belong to a run).

The photo upload + PlantNet identify is the first slice; the spec's
video-position picker is deferred (see journal 2026-05-18).
"""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.routes.review import _get_or_create_enriched
from garden_inventory.server import render
from garden_inventory.stages.inventory import (
    get_or_create_plant,
    recompute_inventory,
)

router = APIRouter()

_SENTINEL_VIDEO = "__manual__"


def _uploads_dir() -> Path:
    d = Path(get_settings().output_dir).parent / "data" / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


@router.get("/manual-add/staged/{token}", name="manual_add_staged")
def manual_add_staged(token: str) -> FileResponse:
    """Serve a just-uploaded manual-add photo so the form can show it.

    `token` is the `photo_token` (a hex id + suffix); the staged file lives
    at `data/uploads/staged_{token}`. The token is rejected if it contains a
    path separator, so it cannot escape the uploads directory.
    """
    path = _uploads_dir() / f"staged_{_safe_token(token)}"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="no staged photo")
    return FileResponse(path, media_type="image/jpeg")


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


def _plant_options(conn) -> list[dict]:
    """Existing plants for the manual-add picker - genus/species/cultivar/
    common name, so the user can attach to a plant already in the garden
    instead of typing a fresh identity."""
    from garden_inventory.models import Plant

    return [
        {"id": r["id"],
         "label": Plant(genus=r["genus"], species=r["species"],
                        cultivar=r["cultivar"],
                        common_name=r["common_name"]).display_name}
        for r in conn.execute(
            "SELECT id, genus, species, cultivar, common_name FROM plants "
            "ORDER BY genus, species, cultivar"
        ).fetchall()
    ]


def _neighbour(conn, obs_id: int) -> dict | None:
    """The run, zone, and frame timestamp of an existing observation, to
    anchor a "add a plant near here" form (T-29a). None if not found or it
    has no usable timestamp.

    The frame timestamp prefers the placement (a nudged frame) over the
    observation's own, matching how frames are shown elsewhere.
    """
    row = conn.execute(
        "SELECT o.run_id, o.location_id, "
        "COALESCE(pl.timestamp_s, o.timestamp_s) AS ts "
        "FROM plant_observations o "
        "LEFT JOIN placements pl ON pl.mention_id = o.mention_id "
        "WHERE o.id = ?",
        (obs_id,),
    ).fetchone()
    if row is None or row["ts"] is None or row["location_id"] is None:
        return None
    return {"run_id": row["run_id"], "location_id": row["location_id"],
            "timestamp_s": row["ts"]}


@router.get("/manual-add", response_class=HTMLResponse, name="manual_add_form")
def manual_add_form(
    request: Request, near_obs: int | None = None
) -> HTMLResponse:
    """The manual-add form.

    Plain mode: pick a zone, upload a photo, give a name. With `?near_obs={id}`
    the form is anchored to an existing observation (T-29a) - its run, zone,
    and a video frame the user can nudge - so the new plant lands in the right
    video next to a plant already recorded.
    """
    conn = connect(get_settings().db_path)
    try:
        zones = _zones(conn)
        plants = _plant_options(conn)
        near = _neighbour(conn, near_obs) if near_obs is not None else None
    finally:
        conn.close()
    if near_obs is not None and near is None:
        raise HTTPException(
            status_code=404,
            detail=f"observation {near_obs} has no video frame to anchor to",
        )
    return render(request, "manual_add.html", zones=zones, candidates=None,
                  photo_token=None, near=near, plants=plants)


def _safe_token(token: str) -> str:
    """Reject a photo_token that could escape the uploads directory."""
    if "/" in token or "\\" in token or ".." in token:
        raise HTTPException(status_code=400, detail="bad photo token")
    return token


def _bbox_path(token: str) -> Path:
    """The sidecar JSON next to a staged photo, holding its saved bbox (T-62).

    Lives next to the staged file so a single token covers both. Removed
    when the staged file is finalised.
    """
    return _uploads_dir() / f"staged_{_safe_token(token)}.bbox.json"


def _read_bbox(token: str) -> tuple[float, float, float, float] | None:
    """The saved bbox for a staged photo, or None if none was saved.

    Returns the four normalised floats `(x, y, w, h)`.
    """
    path = _bbox_path(token)
    if not path.is_file():
        return None
    try:
        d = json.loads(path.read_text())
        return (float(d["x"]), float(d["y"]), float(d["w"]), float(d["h"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


@router.post("/manual-add/upload", response_class=HTMLResponse,
             name="manual_add_upload")
async def manual_add_upload(
    request: Request, photo: UploadFile
) -> HTMLResponse:
    """Step 1: stage the uploaded photo and re-render the form showing it.

    No PlantNet call - the user can then run PlantNet on the photo, or skip
    it and type the name. The staged file is keyed by `photo_token`. The
    upload is downscaled to the shared cap (1600 px long edge, JPEG q85)
    so phone photos do not sit at 3-8 MB on disk; see
    garden_inventory.image_resize.
    """
    from garden_inventory.image_resize import resize_and_save

    raw = await photo.read()
    if not raw:
        raise HTTPException(status_code=400, detail="empty upload")
    token = uuid.uuid4().hex + ".jpg"
    staged = _uploads_dir() / f"staged_{token}"
    try:
        resize_and_save(raw, staged)
    except Exception as e:
        raise HTTPException(
            status_code=400, detail=f"could not read image: {e}",
        ) from e

    conn = connect(get_settings().db_path)
    try:
        zones = _zones(conn)
        plants = _plant_options(conn)
    finally:
        conn.close()
    return render(request, "manual_add.html", zones=zones, candidates=None,
                  photo_token=token, near=None, plants=plants,
                  bbox=None)


@router.get("/manual-add/staged/{token}/bbox",
            response_class=HTMLResponse, name="manual_add_bbox")
def manual_add_bbox_page(request: Request, token: str) -> HTMLResponse:
    """Render the bbox-draw page against the staged photo (T-62, REQ-050).

    Reuses the same drag-rectangle canvas as the ingest redraw flow; the
    image source is the staged photo, not a video frame. A previously-saved
    box is restored so the user can adjust it.
    """
    safe = _safe_token(token)
    if not (_uploads_dir() / f"staged_{safe}").is_file():
        raise HTTPException(status_code=404, detail="no staged photo")
    bbox = _read_bbox(safe)
    return render(
        request, "manual_add_bbox.html",
        photo_token=safe, bbox=bbox,
    )


@router.post("/manual-add/staged/{token}/save-bbox",
             name="manual_add_save_bbox")
async def manual_add_save_bbox(
    token: str,
    bbox_x: float = Form(...),
    bbox_y: float = Form(...),
    bbox_w: float = Form(...),
    bbox_h: float = Form(...),
) -> RedirectResponse:
    """Persist a bbox drawn on the staged photo (T-62).

    Validated as four normalised floats with non-zero width and height -
    matches the validation on `/observations/{id}/save-bbox`. The bbox
    lives in a sidecar JSON next to the staged file; it is read at Identify
    time (to crop the photo) and at finalise time (to write a placements
    row).
    """
    box = (bbox_x, bbox_y, bbox_w, bbox_h)
    if not all(0.0 <= v <= 1.0 for v in box) or bbox_w <= 0 or bbox_h <= 0:
        raise HTTPException(status_code=422, detail="bbox out of range")
    safe = _safe_token(token)
    if not (_uploads_dir() / f"staged_{safe}").is_file():
        raise HTTPException(status_code=404, detail="no staged photo")
    _bbox_path(safe).write_text(
        json.dumps({"x": bbox_x, "y": bbox_y, "w": bbox_w, "h": bbox_h})
    )
    return RedirectResponse(
        url=f"/manual-add/staged/{safe}/bbox", status_code=303,
    )


@router.post("/manual-add/identify", response_class=HTMLResponse,
             name="manual_add_identify")
async def manual_add_identify(
    request: Request, photo_token: str = Form(...)
) -> HTMLResponse:
    """Step 2: PlantNet-identify an already-uploaded photo (by `photo_token`)
    and re-render the form with the candidates to pick from.

    When a bbox has been saved for the staged photo (T-62, REQ-050), the
    photo is cropped to the bbox before being sent to PlantNet so the
    candidates are scored against the user's chosen plant, not the whole
    photo's background.
    """
    settings = get_settings()
    safe = _safe_token(photo_token)
    staged = _uploads_dir() / f"staged_{safe}"
    if not staged.is_file():
        raise HTTPException(status_code=404, detail="no staged photo")

    from pipeline.plantnet.run import identify, summarise

    # If a bbox has been saved, crop the staged photo into a sibling file and
    # identify against that. Otherwise identify the whole photo.
    bbox = _read_bbox(safe)
    target = staged
    crop_path: Path | None = None
    if bbox is not None:
        try:
            from PIL import Image
            with Image.open(staged) as img:
                w, h = img.size
                left = int(bbox[0] * w)
                top = int(bbox[1] * h)
                right = int((bbox[0] + bbox[2]) * w)
                bottom = int((bbox[1] + bbox[3]) * h)
                # Guard against zero-size crops from bad input.
                if right > left and bottom > top:
                    crop_path = _uploads_dir() / f"staged_{safe}.crop.jpg"
                    img.crop((left, top, right, bottom)).convert("RGB").save(
                        crop_path, format="JPEG", quality=90,
                    )
                    target = crop_path
        except Exception:  # noqa: BLE001 - fall back to whole photo
            target = staged

    # PlantNet key comes from the DB (T-63); when unset Identify is unavailable.
    conn = connect(settings.db_path)
    try:
        from garden_inventory.settings_store import get_plantnet_api_key
        api_key = get_plantnet_api_key(conn)
    finally:
        conn.close()

    candidates = []
    error = None
    if api_key is None:
        error = ("PlantNet is not configured - set a PlantNet API key on "
                 "Settings, or type the name below instead.")
    else:
        try:
            response, _elapsed, _remaining = identify(
                target, api_key, organs="auto"
            )
            candidates = summarise(response)
        except Exception:  # noqa: BLE001 - identify is best-effort here
            error = ("PlantNet could not identify the photo - type the name "
                     "below instead.")
    if crop_path is not None and crop_path.is_file():
        crop_path.unlink()

    conn = connect(settings.db_path)
    try:
        zones = _zones(conn)
        plants = _plant_options(conn)
    finally:
        conn.close()
    return render(request, "manual_add.html", zones=zones,
                  candidates=candidates, photo_token=photo_token,
                  identify_error=error, near=None, plants=plants,
                  bbox=bbox)


@router.post("/manual-add", name="manual_add")
async def manual_add(
    location_id: int = Form(...),
    plant_id: int | None = Form(default=None),
    genus: str | None = Form(default=None),
    species: str | None = Form(default=None),
    cultivar: str | None = Form(default=None),
    common_name: str | None = Form(default=None),
    count: int = Form(default=1),
    photo_token: str | None = Form(default=None),
    run_id: int | None = Form(default=None),
    timestamp_s: float | None = Form(default=None),
) -> RedirectResponse:
    """Create the manual observation, `source='manual'`,
    `status='auto_confirm'`.

    Identity is either an existing `plant_id` (picked) or a typed
    genus/species/cultivar/common_name; the picked plant wins if both given.

    Two modes:
    - Plain: on the shared sentinel run; an optional uploaded photo becomes
      the frame.
    - Video-anchored (T-29a): when `run_id` + `timestamp_s` are given, the
      observation sits on that real run at that timestamp, so its frame is
      the video frame and it behaves like a real mention.
    """
    genus = (genus or "").strip()
    # No identity is allowed - it means "unknown", handled below.
    if count < 1:
        raise HTTPException(status_code=422, detail="count must be at least 1")
    if timestamp_s is not None and timestamp_s < 0:
        raise HTTPException(status_code=422,
                            detail="timestamp_s must be >= 0")

    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        if conn.execute(
            "SELECT 1 FROM locations WHERE id = ?", (location_id,)
        ).fetchone() is None:
            raise HTTPException(status_code=404,
                                detail=f"no location {location_id}")
        # Video-anchored add (T-29a): use the given real run and timestamp.
        # Otherwise the shared sentinel run carries the observation.
        video_anchored = run_id is not None and timestamp_s is not None
        if video_anchored:
            if conn.execute(
                "SELECT 1 FROM runs WHERE id = ?", (run_id,)
            ).fetchone() is None:
                raise HTTPException(status_code=404,
                                    detail=f"no run {run_id}")
        else:
            run_id = _manual_run_id(conn)
        # Identity. A picked existing plant wins; a typed name is looked up /
        # created; with neither, the plant is unknown - it points at the
        # Unidentified sentinel and the observation goes to the /unknown
        # queue (needs_id) to be identified later.
        if plant_id is not None:
            if conn.execute(
                "SELECT 1 FROM plants WHERE id = ?", (plant_id,)
            ).fetchone() is None:
                raise HTTPException(status_code=404,
                                    detail=f"no plant {plant_id}")
            status, id_conf = "auto_confirm", 1.0
        elif genus:
            plant_id = _get_or_create_enriched(
                conn, genus,
                (species or "").strip() or None,
                (cultivar or "").strip() or None,
                (common_name or "").strip() or None,
            )
            status, id_conf = "auto_confirm", 1.0
        else:
            plant_id = get_or_create_plant(conn, "Unidentified", None, None)
            status, id_conf = "needs_id", 0.0

        # A synthetic mention so the observation behaves like any other - it
        # links from queue cards to the /mentions editor, where an unknown
        # one can be identified. Manual adds carry no resolver candidates.
        obs_ts = timestamp_s if video_anchored else None
        next_ordinal = (conn.execute(
            "SELECT COALESCE(MAX(ordinal), 0) + 1 FROM mentions WHERE run_id = ?",
            (run_id,),
        ).fetchone()[0])
        mention_id = conn.execute(
            "INSERT INTO mentions(run_id, spoken_text, forms, reference, "
            "contains_identity_claim, video_ts_s, ordinal, created_at) "
            "VALUES (?, '(manually added)', '{}', '{}', 0, ?, ?, "
            "datetime('now'))",
            (run_id, obs_ts, next_ordinal),
        ).lastrowid

        cur = conn.execute(
            "INSERT INTO plant_observations(run_id, mention_id, plant_id, "
            "location_id, count, timestamp_s, source, status, "
            "identification_confidence, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'manual', ?, ?, datetime('now'))",
            (run_id, mention_id, plant_id, location_id, count, obs_ts,
             status, id_conf),
        )
        obs_id = cur.lastrowid

        # Video-anchored adds get a placement row (no bbox yet) so the redraw
        # and frame-nudge tools have a row to act on - the editor expects one
        # placement per mention. A staged bbox (T-62) also triggers a
        # placement, in either mode, so the bbox follows the observation
        # into the editor.
        staged_bbox = _read_bbox(photo_token) if photo_token else None
        if video_anchored or staged_bbox is not None:
            bx, by, bw, bh = staged_bbox if staged_bbox else (None, None, None, None)
            conn.execute(
                "INSERT INTO placements(mention_id, observation_id, "
                "timestamp_s, bbox_x, bbox_y, bbox_w, bbox_h, source, "
                "created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'manual', datetime('now'))",
                (mention_id, obs_id, obs_ts, bx, by, bw, bh),
            )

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
            # Remove the staged bbox sidecar - the bbox now lives on the
            # placement row.
            if photo_token:
                bbox_side = _bbox_path(photo_token)
                if bbox_side.is_file():
                    bbox_side.unlink()

        recompute_inventory(
            conn, [location_id],
            settings.not_visible_days, settings.possibly_gone_days,
        )
        conn.commit()
    finally:
        conn.close()

    return RedirectResponse(f"/plants/{plant_id}", status_code=303)

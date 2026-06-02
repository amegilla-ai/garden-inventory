"""User-uploaded photos attached to plant observations (T-61, REQ-049).

Each photo binds to one `plant_observations` row. The cross-season gallery
on the plant detail page is reconstructed by joining back through
plant_observations on plant_id - the schema has no individual-plant identity
(see journal 2026-05-20).

Routes:
- POST /mentions/{mention_id}/photos   - upload (form posts here from the
                                          mention editor; the observation id
                                          is derived from the mention)
- GET  /observation-photos/{id}        - serve the file
- POST /observation-photos/{id}/pin    - mark this photo as the plant snapshot
                                          (clears any other pin on the plant)
- POST /observation-photos/{id}/delete - delete row + file
"""

from __future__ import annotations

import datetime as _dt
import io
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse, RedirectResponse

from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.image_resize import exif_captured_at, resize_and_save

router = APIRouter()


def _photos_dir() -> Path:
    d = Path(get_settings().output_dir).parent / "data" / "uploads" / "observation_photos"
    d.mkdir(parents=True, exist_ok=True)
    return d


@router.post("/mentions/{mention_id}/photos", name="observation_photo_upload")
async def upload_photo(mention_id: int, photo: UploadFile) -> RedirectResponse:
    """Attach a user photo to the observation behind this mention.

    The uploaded file is downscaled to `_MAX_LONG_EDGE_PX` on the long edge
    and re-encoded as JPEG before being stored - phone photos otherwise sit
    at 3-8 MB each, which is more disk and bandwidth than the gallery needs.
    EXIF capture date is read from the original bytes (Pillow drops EXIF on
    re-encode).
    """
    conn = connect(get_settings().db_path)
    try:
        obs = conn.execute(
            "SELECT id FROM plant_observations WHERE mention_id = ?",
            (mention_id,),
        ).fetchone()
        if obs is None:
            raise HTTPException(
                status_code=404,
                detail=f"no observation for mention {mention_id}",
            )
        observation_id = obs["id"]

        raw = await photo.read()
        if not raw:
            raise HTTPException(status_code=400, detail="empty upload")

        captured_at = exif_captured_at(io.BytesIO(raw))

        filename = f"obs{observation_id}-{uuid.uuid4().hex}.jpg"
        dest = _photos_dir() / filename
        try:
            resize_and_save(raw, dest)
        except Exception as e:
            raise HTTPException(
                status_code=400,
                detail=f"could not read image: {e}",
            ) from e

        uploaded_at = _dt.datetime.now().isoformat(timespec="seconds")
        captured_at = captured_at or uploaded_at

        conn.execute(
            "INSERT INTO observation_photos"
            "(observation_id, file_path, captured_at, uploaded_at) "
            "VALUES (?, ?, ?, ?)",
            (observation_id, filename, captured_at, uploaded_at),
        )
        conn.commit()
    finally:
        conn.close()
    return RedirectResponse(url=f"/mentions/{mention_id}", status_code=303)


@router.get("/observation-photos/{photo_id}", name="observation_photo_file")
def get_photo(photo_id: int) -> FileResponse:
    """Serve a user-uploaded observation photo."""
    conn = connect(get_settings().db_path)
    try:
        row = conn.execute(
            "SELECT file_path FROM observation_photos WHERE id = ?",
            (photo_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise HTTPException(status_code=404, detail="no such photo")
    path = _photos_dir() / row["file_path"]
    if not path.is_file():
        raise HTTPException(status_code=404, detail="file missing")
    return FileResponse(path)


@router.post("/observation-photos/{photo_id}/pin",
             name="observation_photo_pin")
def pin_photo(photo_id: int) -> RedirectResponse:
    """Mark this photo as the snapshot for its plant.

    The single-pin-per-plant invariant: unpin every other photo of the same
    plant in the same transaction.
    """
    conn = connect(get_settings().db_path)
    try:
        row = conn.execute(
            "SELECT op.observation_id, o.plant_id, o.mention_id "
            "FROM observation_photos op "
            "JOIN plant_observations o ON o.id = op.observation_id "
            "WHERE op.id = ?",
            (photo_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="no such photo")
        plant_id = row["plant_id"]
        mention_id = row["mention_id"]

        if plant_id is not None:
            conn.execute(
                "UPDATE observation_photos SET is_pinned_for_plant = 0 "
                "WHERE is_pinned_for_plant = 1 AND observation_id IN "
                "(SELECT id FROM plant_observations WHERE plant_id = ?)",
                (plant_id,),
            )
        conn.execute(
            "UPDATE observation_photos SET is_pinned_for_plant = 1 WHERE id = ?",
            (photo_id,),
        )
        conn.commit()
    finally:
        conn.close()
    target = f"/mentions/{mention_id}" if mention_id else "/"
    return RedirectResponse(url=target, status_code=303)


@router.post("/observation-photos/{photo_id}/unpin",
             name="observation_photo_unpin")
def unpin_photo(photo_id: int) -> RedirectResponse:
    """Clear the snapshot pin on a photo - the plant falls back to its
    video-frame thumbnail."""
    conn = connect(get_settings().db_path)
    try:
        row = conn.execute(
            "SELECT o.mention_id FROM observation_photos op "
            "JOIN plant_observations o ON o.id = op.observation_id "
            "WHERE op.id = ?",
            (photo_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="no such photo")
        conn.execute(
            "UPDATE observation_photos SET is_pinned_for_plant = 0 WHERE id = ?",
            (photo_id,),
        )
        conn.commit()
        mention_id = row["mention_id"]
    finally:
        conn.close()
    target = f"/mentions/{mention_id}" if mention_id else "/"
    return RedirectResponse(url=target, status_code=303)


@router.post("/observation-photos/{photo_id}/delete",
             name="observation_photo_delete")
def delete_photo(photo_id: int) -> RedirectResponse:
    """Delete a user photo row and its file."""
    conn = connect(get_settings().db_path)
    try:
        row = conn.execute(
            "SELECT op.file_path, o.mention_id "
            "FROM observation_photos op "
            "JOIN plant_observations o ON o.id = op.observation_id "
            "WHERE op.id = ?",
            (photo_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="no such photo")
        path = _photos_dir() / row["file_path"]
        conn.execute("DELETE FROM observation_photos WHERE id = ?", (photo_id,))
        conn.commit()
        mention_id = row["mention_id"]
    finally:
        conn.close()
    if path.is_file():
        path.unlink()
    target = f"/mentions/{mention_id}" if mention_id else "/"
    return RedirectResponse(url=target, status_code=303)


def photos_for_observation(conn, observation_id: int) -> list[dict]:
    """User photos for a single observation, newest first."""
    return [
        {
            "id": r["id"],
            "url": f"/observation-photos/{r['id']}",
            "captured_at": r["captured_at"],
            "uploaded_at": r["uploaded_at"],
            "is_pinned": bool(r["is_pinned_for_plant"]),
        }
        for r in conn.execute(
            "SELECT id, captured_at, uploaded_at, is_pinned_for_plant "
            "FROM observation_photos WHERE observation_id = ? "
            "ORDER BY captured_at DESC, id DESC",
            (observation_id,),
        ).fetchall()
    ]


def photos_for_plant(conn, plant_id: int) -> list[dict]:
    """User photos for every observation of a plant, newest first."""
    return [
        {
            "id": r["id"],
            "url": f"/observation-photos/{r['id']}",
            "captured_at": r["captured_at"],
            "uploaded_at": r["uploaded_at"],
            "is_pinned": bool(r["is_pinned_for_plant"]),
            "observation_id": r["observation_id"],
        }
        for r in conn.execute(
            "SELECT op.id, op.observation_id, op.captured_at, "
            "op.uploaded_at, op.is_pinned_for_plant "
            "FROM observation_photos op "
            "JOIN plant_observations o ON o.id = op.observation_id "
            "WHERE o.plant_id = ? "
            "ORDER BY op.captured_at DESC, op.id DESC",
            (plant_id,),
        ).fetchall()
    ]


def pinned_photo_for_plant(conn, plant_id: int) -> dict | None:
    """The pinned snapshot photo for a plant, if any."""
    row = conn.execute(
        "SELECT op.id, op.file_path FROM observation_photos op "
        "JOIN plant_observations o ON o.id = op.observation_id "
        "WHERE o.plant_id = ? AND op.is_pinned_for_plant = 1 LIMIT 1",
        (plant_id,),
    ).fetchone()
    if row is None:
        return None
    return {"id": row["id"], "url": f"/observation-photos/{row['id']}"}

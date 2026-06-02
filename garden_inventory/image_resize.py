"""Shared photo-upload resize used by manual-add and observation photos.

A phone photo lands at 3-8 MB and ~3000-4000 px on the long edge. The app
never needs that resolution - the gallery and PlantNet crop work just as
well at 1600 px. Resizing on upload keeps the uploads directory small and
makes the bbox-draw canvas snappy.

EXIF orientation is applied before save so portrait photos do not display
sideways; EXIF is dropped on the re-encode, so callers that need the
capture date should read it from the original bytes before calling
`resize_and_save`.
"""

from __future__ import annotations

import datetime as _dt
import io
from pathlib import Path

# Long-edge cap and JPEG quality. 1600 px / quality 85 brings a typical
# phone JPEG down to ~300 KB - 1 MB.
MAX_LONG_EDGE_PX = 1600
JPEG_QUALITY = 85


def resize_and_save(raw: bytes, dest: Path) -> None:
    """Downscale to fit MAX_LONG_EDGE_PX if larger, then save as JPEG.

    Always writes JPEG regardless of the source format so the extension and
    encoding stay predictable - callers should pick a `.jpg` destination.
    """
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(raw)) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        w, h = img.size
        long_edge = max(w, h)
        if long_edge > MAX_LONG_EDGE_PX:
            scale = MAX_LONG_EDGE_PX / long_edge
            img = img.resize(
                (int(w * scale), int(h * scale)),
                Image.Resampling.LANCZOS,
            )
        img.save(dest, format="JPEG", quality=JPEG_QUALITY, optimize=True)


def exif_captured_at(source) -> str | None:
    """Read EXIF DateTimeOriginal from `source` (path or file-like).

    Returns an ISO-8601 string, or None for non-image files, missing tags,
    or malformed timestamps. Read this *before* `resize_and_save`, because
    the re-encode drops EXIF.
    """
    try:
        from PIL import ExifTags, Image
    except ImportError:
        return None
    try:
        with Image.open(source) as img:
            exif = img.getexif()
    except Exception:
        return None
    if not exif:
        return None
    tag_id = next(
        (k for k, v in ExifTags.TAGS.items() if v == "DateTimeOriginal"), None
    )
    raw = exif.get(tag_id) if tag_id else None
    if not raw:
        return None
    try:
        return _dt.datetime.strptime(raw, "%Y:%m:%d %H:%M:%S").isoformat()
    except (ValueError, TypeError):
        return None

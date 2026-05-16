"""Validate stage - PlantNet half (REQ-005, REQ-006).

For each timestamped mention: extract 3 frames around `video_ts_s`, pick the
sharpest by Laplacian variance, POST it to PlantNet, and persist the candidate
list to `plantnet_candidates` (rank-1 marked `is_selected=1` provisionally; the
resolver may demote it). Quota is tracked per UTC day in `plantnet_quota`;
mentions that would exceed the daily limit are written to `plantnet_queue` for
the worker to drain later.

The PlantNet HTTP call and response summarising reuse `pipeline/plantnet/run.py`.
Frame sharpness selection is new app-stage logic. GBIF + Wikipedia validation
is the other half of this stage (T-08a).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import httpx
import numpy as np
from PIL import Image

from pipeline.plantnet.run import extract_frame_at, identify, summarise
from pipeline.resolve import gbif_match, wikipedia_lookup

# Frames sampled around the mention timestamp, in seconds. The frame with the
# highest Laplacian variance (sharpest) is the one sent to PlantNet.
FRAME_OFFSETS_S = (-0.4, 0.0, 0.4)


def laplacian_variance(image_path: str | Path) -> float:
    """Sharpness score: variance of the Laplacian of the grayscale image.

    A blurred frame has a low-variance Laplacian; a crisp one, high. Used to
    pick the least motion-blurred frame of the sampled set.
    """
    gray = np.asarray(Image.open(image_path).convert("L"), dtype=np.float64)
    # 3x3 discrete Laplacian kernel applied via shifted-array sums (no scipy).
    lap = (
        -4.0 * gray[1:-1, 1:-1]
        + gray[:-2, 1:-1]
        + gray[2:, 1:-1]
        + gray[1:-1, :-2]
        + gray[1:-1, 2:]
    )
    return float(lap.var())


def pick_sharpest_frame(
    video: str | Path, ts: float, frames_dir: Path
) -> Path:
    """Extract frames around `ts` and return the sharpest one's path."""
    frames_dir.mkdir(parents=True, exist_ok=True)
    candidates: list[Path] = []
    for offset in FRAME_OFFSETS_S:
        frame_ts = max(0.0, ts + offset)
        out = frames_dir / f"t{int(round(frame_ts * 1000)):07d}.jpg"
        extract_frame_at(Path(video), frame_ts, out)
        candidates.append(out)
    return max(candidates, key=laplacian_variance)


def crop_to_bbox(
    frame: str | Path, bbox: tuple[float, float, float, float], out: Path
) -> Path:
    """Crop `frame` to a normalised 0..1 (x, y, w, h) bbox; write to `out`.

    PlantNet has no region-of-interest option, so the crop happens here before
    upload (T-09b). The bbox is the VLM's per-mention box from the locate stage,
    isolating the plant the speaker named from others in the same frame. Pixel
    bounds are clamped to the image so a slightly out-of-range box still crops.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    img = Image.open(frame)
    w, h = img.size
    x, y, bw, bh = bbox
    left = max(0, min(w - 1, round(x * w)))
    top = max(0, min(h - 1, round(y * h)))
    right = max(left + 1, min(w, round((x + bw) * w)))
    bottom = max(top + 1, min(h, round((y + bh) * h)))
    img.crop((left, top, right, bottom)).save(out)
    return out


def filter_to_top_fraction(candidates: list[dict], fraction: float = 0.6) -> list[dict]:
    """Keep candidates whose score is >= `fraction` * the top score.

    `summarise()` already tags each with `kept_at_60pct`; this recomputes so the
    fraction is explicit and the function is independently testable.
    """
    if not candidates:
        return []
    threshold = fraction * candidates[0]["score"]
    return [c for c in candidates if c["score"] >= threshold]


def _today_utc() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def quota_remaining(conn: sqlite3.Connection, daily_limit: int) -> int:
    """PlantNet requests still available today."""
    row = conn.execute(
        "SELECT requests_made FROM plantnet_quota WHERE date_utc = ?", (_today_utc(),)
    ).fetchone()
    used = row[0] if row else 0
    return max(0, daily_limit - used)


def _record_quota_use(conn: sqlite3.Connection, n: int) -> None:
    """Increment today's request count by `n` (creating the row if needed)."""
    conn.execute(
        "INSERT INTO plantnet_quota(date_utc, requests_made) VALUES (?, ?) "
        "ON CONFLICT(date_utc) DO UPDATE SET requests_made = requests_made + ?",
        (_today_utc(), n, n),
    )


def _persist_candidates(
    conn: sqlite3.Connection, mention_id: int, response: dict
) -> None:
    """Write `plantnet_candidates` rows from a PlantNet response.

    The top 60%-of-best candidates are kept; rank-1 gets `is_selected=1`.
    Each row stores the full raw PlantNet result (`raw_response`) for the
    editor's read-only evidence panel. The review-tier thumbnail is the frame
    from the user's own video (served by GET /frames/...), not a PlantNet
    reference image, so no image URL is stored here.

    `bbox_source` is `'original'`: these are ingest-time calls. The column
    distinguishes ingest calls from editor redraw re-runs (`'manual_redraw'`,
    T-27a), not crop from full-frame - whether the crop was used is implicit in
    the mention's `placements.source`.
    """
    raw_results = response.get("results", [])
    kept = filter_to_top_fraction(summarise(response))
    for c in kept:
        # summarise() keys candidates by rank = (index + 1) over results[:5].
        raw = raw_results[c["rank"] - 1] if c["rank"] - 1 < len(raw_results) else {}
        conn.execute(
            "INSERT INTO plantnet_candidates(mention_id, rank, latin_name, "
            "common_name, score, raw_response, bbox_source, is_selected) "
            "VALUES (?, ?, ?, ?, ?, ?, 'original', ?)",
            (
                mention_id,
                c["rank"],
                c["scientific_name"],
                c["common_name"],
                c["score"],
                json.dumps(raw),
                1 if c["rank"] == 1 else 0,
            ),
        )


def _mention_placement(
    conn: sqlite3.Connection, mention_id: int
) -> tuple[float, tuple[float, float, float, float] | None]:
    """The mention's placement as (frame_ts, bbox).

    `frame_ts` is the placement's timestamp - the frame the locate stage's
    burst chose, which is what PlantNet should crop. `bbox` is the normalised
    (x, y, w, h), or None for a fallback placement (PlantNet sends the full
    frame). Returns (None, None) when the mention has no placement at all.
    """
    row = conn.execute(
        "SELECT timestamp_s, bbox_x, bbox_y, bbox_w, bbox_h "
        "FROM placements WHERE mention_id = ?",
        (mention_id,),
    ).fetchone()
    if row is None:
        return (None, None)
    bbox = None
    if all(row[c] is not None for c in ("bbox_x", "bbox_y", "bbox_w", "bbox_h")):
        bbox = (row["bbox_x"], row["bbox_y"], row["bbox_w"], row["bbox_h"])
    return (row["timestamp_s"], bbox)


def run_plantnet(
    conn: sqlite3.Connection,
    run_id: int,
    video_path: str | Path,
    api_key: str,
    daily_limit: int,
    frames_dir: Path,
) -> dict:
    """PlantNet-identify every timestamped mention of a run.

    Mentions already carrying `plantnet_candidates` rows are skipped (cache).
    Mentions that would exceed today's quota are written to `plantnet_queue`
    instead of being called. Returns a summary dict.
    """
    mentions = conn.execute(
        "SELECT id, video_ts_s FROM mentions "
        "WHERE run_id = ? AND video_ts_s IS NOT NULL ORDER BY ordinal",
        (run_id,),
    ).fetchall()

    # Each pending mention carries (id, frame_ts, bbox). frame_ts is the
    # locate burst's chosen frame - PlantNet extracts and crops THAT frame, so
    # it sees the plant the speaker named, not whatever was at the raw mention
    # timestamp. A fallback placement (bbox None) sends the full frame; a
    # mention with no placement at all falls back to its own video_ts_s.
    pending: list[tuple[int, float, tuple | None]] = []
    cached = 0
    for m in mentions:
        already = conn.execute(
            "SELECT 1 FROM plantnet_candidates WHERE mention_id = ? "
            "AND superseded_at IS NULL LIMIT 1",
            (m["id"],),
        ).fetchone()
        if already:
            cached += 1
            continue
        frame_ts, bbox = _mention_placement(conn, m["id"])
        if frame_ts is None:
            frame_ts = m["video_ts_s"]
        pending.append((m["id"], frame_ts, bbox))

    budget = quota_remaining(conn, daily_limit)
    to_call = pending[:budget]
    to_queue = pending[budget:]

    identified = 0
    for mention_id, frame_ts, bbox in to_call:
        frame = pick_sharpest_frame(video_path, frame_ts, frames_dir)
        # Identify the VLM bbox crop, not the whole frame (T-09b): a greenhouse
        # frame holds many plants and PlantNet identifies the most prominent.
        if bbox is not None:
            crop = frames_dir / f"crop_t{int(round(frame_ts * 1000)):07d}.jpg"
            image = crop_to_bbox(frame, bbox, crop)
        else:
            image = frame
        response, _elapsed, _remaining = identify(image, api_key, organs="auto")
        _persist_candidates(conn, mention_id, response)
        _record_quota_use(conn, 1)
        identified += 1

    for mention_id, frame_ts, _bbox in to_queue:
        frame = pick_sharpest_frame(video_path, frame_ts, frames_dir)
        conn.execute(
            "INSERT INTO plantnet_queue(mention_id, frame_path, queued_at) "
            "VALUES (?, ?, datetime('now'))",
            (mention_id, str(frame)),
        )

    return {
        "identified": identified,
        "queued": len(to_queue),
        "cached_skipped": cached,
        "timestamped_mentions": len(mentions),
    }


# ---------- GBIF + Wikipedia validation (T-08a) ----------
#
# These build the text-slot evidence channels. Both are backed by `lookup_cache`
# (PK channel + query), which survives across runs - the resolver wrapper
# (T-08c) reads cached results rather than re-fetching. A missing API return is
# tolerated: the error is swallowed and an empty result cached so a flaky lookup
# is not retried every run. Results are NOT written to `candidates` here; the
# resolve stage folds them into `channel_evidence`.


def _cache_get(conn: sqlite3.Connection, channel: str, query: str) -> dict | None:
    """Return a cached lookup response, or None on a cache miss."""
    row = conn.execute(
        "SELECT response FROM lookup_cache WHERE channel = ? AND query = ?",
        (channel, query),
    ).fetchone()
    return json.loads(row[0]) if row else None


def _cache_put(conn: sqlite3.Connection, channel: str, query: str, response: dict) -> None:
    """Store a lookup response. Idempotent - re-storing the same key overwrites."""
    conn.execute(
        "INSERT INTO lookup_cache(channel, query, response, fetched_at) "
        "VALUES (?, ?, ?, datetime('now')) "
        "ON CONFLICT(channel, query) DO UPDATE SET "
        "response = excluded.response, fetched_at = excluded.fetched_at",
        (channel, query, json.dumps(response)),
    )


def cached_gbif(conn: sqlite3.Connection, client: httpx.Client, name: str) -> dict:
    """GBIF species match for `name`, cached in `lookup_cache`."""
    query = name.strip().lower()
    hit = _cache_get(conn, "gbif", query)
    if hit is not None:
        return hit
    try:
        result = gbif_match(client, name)
    except httpx.HTTPError:
        result = {}  # tolerate a missing return; cache the empty so we don't retry
    _cache_put(conn, "gbif", query, result)
    return result


def cached_wikipedia(conn: sqlite3.Connection, client: httpx.Client, name: str) -> dict:
    """Wikipedia page lookup for `name`, cached in `lookup_cache`."""
    query = name.strip().lower()
    hit = _cache_get(conn, "wikipedia", query)
    if hit is not None:
        return hit
    try:
        result = wikipedia_lookup(client, name)
    except httpx.HTTPError:
        result = {}
    _cache_put(conn, "wikipedia", query, result)
    return result


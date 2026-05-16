"""Locate stage (REQ-008): VLM positional labelling.

For each timestamped mention, extract the frame at `video_ts_s`, ask the VLM
where the named plant is, and write a `placements` row. A returned box gives
`source='vlm'`; a null result gives `source='fallback'` (render uses
bottom-third placement). `write_inventory` later back-fills `observation_id`.

The VLM call and the Gemma box-coordinate conversion are ported from the E-02
experiment (journal: "E-02 closed - VLM positional labelling viable with
Gemma 4"). Gemma 4 is multimodal; the llama-server serves it when launched with
`--mmproj` (scripts/launch-llm.sh).
"""

from __future__ import annotations

import base64
import json
import sqlite3
from pathlib import Path

import httpx

from pipeline.plantnet.run import extract_frame_at

LOCATE_PROMPT = Path(__file__).resolve().parent.parent.parent / "pipeline" / "prompts" / "locate.md"


def gemma_box_to_xywh(box: list[float]) -> list[float] | None:
    """Convert a Gemma `box_2d` to normalised [x, y, w, h] in 0..1.

    Gemma's canonical vision output (ai.google.dev/gemma/docs/capabilities/vision)
    is `box_2d` = [y1, x1, y2, x2], corner-corner, integers 0..1000 normalised
    against image height/width. This descales (when values look 0..1000) and
    reorders to xywh.

    Only the canonical corner-corner form is accepted. A four-tuple that is not
    a valid corner-corner box (y2<=y1, x2<=x1, or out of range) returns None -
    the stage then writes a `fallback` placement rather than guessing. There is
    no "legacy xywh" path: a 0..1 xywh box and a 0..1 corner-corner box are
    indistinguishable, so guessing would silently corrupt coordinates.
    """
    if not box or len(box) != 4:
        return None
    vals = [float(v) for v in box]
    mx = max(abs(v) for v in vals)

    if mx > 1.5:
        scale = 1000.0 if mx <= 1100 else mx
        vals = [v / scale for v in vals]

    y1, x1, y2, x2 = vals
    if (0.0 <= y1 < y2 <= 1.0 + 1e-6
            and 0.0 <= x1 < x2 <= 1.0 + 1e-6):
        return [x1, y1, x2 - x1, y2 - y1]
    return None


def _build_hints(forms: dict, notes: str | None) -> dict[str, str]:
    """Prompt hints from a mention's forms. The VLM gets the speaker's wording,
    not a resolved identity - resolution is the resolver's job, not locate's."""
    latin = forms.get("binomial_phrase") or forms.get("single_token_phrase") or ""
    common = forms.get("common_name_phrase") or ""
    return {
        "LATIN_HINT": latin or "(none)",
        "COMMON_HINT": common or "(none)",
        "NOTES_HINT": (notes or "(none)").strip() or "(none)",
    }


def call_vlm(
    image_path: str | Path, hints: dict[str, str], base_url: str, model: str
) -> tuple[dict | None, str]:
    """POST a frame + the locate prompt to the VLM. Returns (parsed_json, raw)."""
    prompt = LOCATE_PROMPT.read_text()
    for key, value in hints.items():
        prompt = prompt.replace("{" + key + "}", value)

    img_b64 = base64.b64encode(Path(image_path).read_bytes()).decode("ascii")
    payload = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url",
                 "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}},
            ],
        }],
        "temperature": 0.0,
        "max_tokens": 256,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    with httpx.Client(timeout=300) as client:
        r = client.post(f"{base_url.rstrip('/')}/chat/completions", json=payload)
        r.raise_for_status()
    msg = r.json()["choices"][0]["message"]
    raw = msg.get("content") or msg.get("reasoning_content") or ""

    s = raw.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else s
        if s.endswith("```"):
            s = s[: -len("```")]
    start, end = s.find("{"), s.rfind("}")
    if start == -1 or end == -1:
        return None, raw
    try:
        return json.loads(s[start:end + 1]), raw
    except json.JSONDecodeError:
        return None, raw


def _insert_placement(
    conn: sqlite3.Connection,
    mention_id: int,
    ts: float,
    bbox: list[float] | None,
    confidence: float | None,
    vlm_label: str | None = None,
    vlm_match_level: str | None = None,
    vlm_alternatives: list | None = None,
) -> None:
    """Insert one `placements` row. bbox None -> source='fallback'.

    `vlm_label` / `vlm_match_level` / `vlm_alternatives` preserve the VLM's own
    identification output. Capture only - the box/source logic is unchanged.
    """
    source = "vlm" if bbox else "fallback"
    bx, by, bw, bh = (bbox if bbox else (None, None, None, None))
    conn.execute(
        "INSERT INTO placements(mention_id, timestamp_s, bbox_x, bbox_y, bbox_w, "
        "bbox_h, vlm_confidence, vlm_label, vlm_match_level, vlm_alternatives, "
        "source, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))",
        (mention_id, ts, bx, by, bw, bh, confidence, vlm_label, vlm_match_level,
         json.dumps(vlm_alternatives) if vlm_alternatives is not None else None,
         source),
    )


def run_locate(
    conn: sqlite3.Connection,
    run_id: int,
    video_path: str | Path,
    base_url: str,
    model: str,
    frames_dir: Path,
) -> dict:
    """Locate every timestamped mention of a run, writing `placements` rows.

    One frame is extracted at the mention's `video_ts_s` - with `-dtw` word
    timestamps that moment is on the plant the speaker named (journal
    2026-05-16). A VLM call that errors or returns no box yields a `fallback`
    placement - locate never blocks the pipeline on a VLM failure.
    """
    frames_dir.mkdir(parents=True, exist_ok=True)
    mentions = conn.execute(
        "SELECT id, video_ts_s, forms, notes FROM mentions "
        "WHERE run_id = ? AND video_ts_s IS NOT NULL ORDER BY ordinal",
        (run_id,),
    ).fetchall()

    located = 0
    fallback = 0
    for m in mentions:
        ts = m["video_ts_s"]
        frame = frames_dir / f"locate_t{int(round(ts * 1000)):07d}.jpg"
        extract_frame_at(Path(video_path), ts, frame)
        hints = _build_hints(json.loads(m["forms"]), m["notes"])

        bbox: list[float] | None = None
        confidence: float | None = None
        label: str | None = None
        match_level: str | None = None
        alternatives: list | None = None
        try:
            parsed, _raw = call_vlm(frame, hints, base_url, model)
        except httpx.HTTPError:
            parsed = None  # VLM unreachable -> fallback placement, no blocking
        if parsed:
            raw_box = parsed.get("box_2d") or parsed.get("bbox")
            if raw_box:
                bbox = gemma_box_to_xywh(raw_box)
            confidence = parsed.get("confidence")
            label = parsed.get("label")
            match_level = parsed.get("match_level")
            alternatives = parsed.get("alternatives")

        _insert_placement(conn, m["id"], ts, bbox, confidence,
                          label, match_level, alternatives)
        if bbox:
            located += 1
        else:
            fallback += 1

    return {
        "timestamped_mentions": len(mentions),
        "located": located,
        "fallback": fallback,
    }

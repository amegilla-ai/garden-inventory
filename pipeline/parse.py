#!/usr/bin/env python3
"""Parse stage: extract plant mentions from a whisper transcript.

Promoted from experiments/E-09..E-12 on 2026-05-14. See specs/journal.md for
the decision trail. Architecture summary:

ADDITIVE schema (not classificatory):
  Mentions have independent `forms` slots - binomial_phrase, single_token_phrase,
  common_name_phrase, cultivar_phrase - each populated when the speaker uses
  that linguistic form. The same surface string may populate multiple slots
  when it functions as multiple forms. There is no `level` field.

Orthogonal metadata:
  `reference.is_deictic` / `reference.attach_to_previous` mark discourse
  continuation. `contains_identity_claim` flags whether the speaker named
  anything. A deictic reference may still contain a fresh identifier -
  identifier forms are not suppressed.

Timestamp alignment:
  Mentions are emitted in transcript order; ts is recovered by forward-cursor
  substring search over the segment-level indexed transcript (the same text
  the LLM saw). The LLM never emits timestamps.

Verbatim storage:
  All `forms` values are the speaker's exact wording. Downstream consumers
  (resolve, lookups, discourse clustering) each apply their own
  task-specific normalisation.

Usage:
  python parse.py --e01 <transcript-run-dir> --out <pipeline-parse-run-dir>
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import click
import httpx
from pydantic import BaseModel, Field, ValidationError

HERE = Path(__file__).parent
PROMPT_PATH = HERE / "prompts" / "parse.md"


class Forms(BaseModel):
    binomial_phrase: str | None = None
    single_token_phrase: str | None = None
    common_name_phrase: str | None = None
    cultivar_phrase: str | None = None


class Reference(BaseModel):
    is_deictic: bool = False
    attach_to_previous: bool = False


class SideContext(BaseModel):
    hedging_text: str | None = None
    count: int | None = None


class Mention(BaseModel):
    id: str
    spoken_text: str
    forms: Forms
    reference: Reference
    side_context: SideContext
    contains_identity_claim: bool
    confidence: float | None = None
    ts: float | None = None
    alignment: str | None = None


class LocationEvent(BaseModel):
    id: str
    spoken_text: str
    name: str
    hedging_text: str | None = None
    ts: float | None = None
    alignment: str | None = None


class ParseResult(BaseModel):
    mentions: list[Mention] = Field(default_factory=list)
    locations: list[LocationEvent] = Field(default_factory=list)


def build_prompt(transcript_text: str) -> str:
    template = PROMPT_PATH.read_text()
    return template.replace("{transcript}", transcript_text)


def _segment_char_starts(
    seg_text: str, seg_start: float, seg_end: float, words: list[dict]
) -> list[float]:
    """Per-character audio times for one segment's text.

    Each character is assigned the start time of the word it belongs to. The
    segment's `words` are matched against `seg_text` left-to-right; characters
    from a word's match position up to the next word's inherit that word's
    time. Characters before the first matched word (or any word that cannot be
    located) fall back to linear interpolation across the segment.

    Word timing is what makes a mention's frame accurate: a 15-second segment
    listing several plants cannot be split by character position, but each
    plant's word carries its real spoken time (journal 2026-05-16).
    """
    n = len(seg_text)
    per_char = (seg_end - seg_start) / max(1, n)
    # Interpolated baseline - used for any char no word covers.
    char_starts = [seg_start + k * per_char for k in range(n)]

    haystack = seg_text.lower()
    cursor = 0
    # (char_index, time) for the first char of each located word.
    anchors: list[tuple[int, float]] = []
    for w in words:
        wt = (w.get("text") or "").strip().lower()
        if not wt:
            continue
        idx = haystack.find(wt, cursor)
        if idx < 0:
            continue  # word not found forward of cursor - skip, keep cursor
        anchors.append((idx, float(w.get("start") or seg_start)))
        cursor = idx + len(wt)

    # Each char from an anchor up to the next anchor gets that anchor's time.
    for a, (start_idx, t) in enumerate(anchors):
        end_idx = anchors[a + 1][0] if a + 1 < len(anchors) else n
        for k in range(start_idx, end_idx):
            char_starts[k] = t
    return char_starts


def build_indexed_transcript(transcript_doc: dict) -> tuple[str, list[float]]:
    """Concatenate segment-level text into the prose the LLM reads, and build
    a parallel per-character time map. char_starts[i] is the audio start time
    of character i in the returned text.

    The returned text is byte-identical to what transcript_to_text returns -
    it is the LLM-facing prose and must not change. char_starts is derived
    from the transcript's word-level timings (REQ-035): each character takes
    the audio time of the word it sits in. A transcript with no `words` falls
    back to per-segment character interpolation.
    """
    segs = transcript_doc.get("segments") or []
    all_words = transcript_doc.get("words") or []
    text_parts: list[str] = []
    char_starts: list[float] = []
    if not segs:
        # Last-resort fallback for transcripts without segment-level structure.
        for w in all_words:
            t = w.get("text", "").strip()
            if not t:
                continue
            start = float(w.get("start") or 0.0)
            for ch in t:
                text_parts.append(ch)
                char_starts.append(start)
            text_parts.append(" ")
            char_starts.append(start)
        return ("".join(text_parts).strip(), char_starts[:len(text_parts)])

    for i, seg in enumerate(segs):
        seg_text = (seg.get("text") or "").strip()
        if not seg_text:
            continue
        seg_start = float(seg.get("start") or 0.0)
        seg_end = float(seg.get("end") or seg_start)
        # Words whose start falls within this segment's [start, end] window.
        seg_words = [
            w for w in all_words
            if seg_start - 0.05 <= float(w.get("start") or 0.0) <= seg_end + 0.05
        ]
        seg_char_starts = _segment_char_starts(
            seg_text, seg_start, seg_end, seg_words
        )
        text_parts.extend(seg_text)
        char_starts.extend(seg_char_starts)
        # Join consecutive segments with a single space; the boundary inherits
        # the just-ending segment's end time.
        if i < len(segs) - 1:
            text_parts.append(" ")
            char_starts.append(seg_end)

    text = "".join(text_parts)
    # Strip trailing whitespace (matches the old transcript_to_text behaviour)
    # while keeping char_starts aligned.
    stripped = text.rstrip()
    return stripped, char_starts[:len(stripped)]


def _plant_word(mention: dict) -> str | None:
    """The verbatim phrase the speaker used to name the plant, from the
    mention's `forms`. The longest populated identifier slot is chosen - it is
    the most distinctive substring to anchor a timestamp on. None when the
    mention has no identifier (deictic / descriptor-only)."""
    forms = mention.get("forms") or {}
    candidates = [
        forms.get(slot) for slot in (
            "binomial_phrase", "single_token_phrase",
            "common_name_phrase", "cultivar_phrase",
        )
        if forms.get(slot)
    ]
    if not candidates:
        return None
    return max(candidates, key=len)


def _anchor_in_span(
    indexed_text: str, char_starts: list[float],
    span_start: int, span_end: int, mention: dict,
) -> float:
    """Timestamp for a mention whose spoken phrase occupies
    indexed_text[span_start:span_end].

    The phrase often opens with filler ("um three ...", "a wa ...") - so the
    timestamp anchors to the PLANT WORD within the phrase, not its first
    character. Without this, "um three collectress here" times to the "um",
    seconds before the plant is on camera (journal 2026-05-16). Falls back to
    the phrase start when there is no identifiable plant word or it is not a
    substring of the matched span.
    """
    word = _plant_word(mention)
    if word:
        j = indexed_text.lower().find(word.lower(), span_start, span_end)
        if j >= 0:
            return char_starts[j]
    return char_starts[span_start]


def assign_ts_forward(
    mention: dict,
    indexed_text: str,
    char_starts: list[float],
    cursor: int,
) -> tuple[float | None, str, int]:
    """Find mention.spoken_text in indexed_text starting at cursor.

    Returns (ts_seconds_or_None, alignment_method, new_cursor).

    The timestamp is the audio time of the plant word inside the matched
    phrase (see `_anchor_in_span`), not the phrase's first character.

    Methods:
      - 'forward'     : forward substring match (cursor onward) succeeded.
      - 'fallback'    : forward match failed; search from start of transcript.
                        Used when the LLM emitted a mention out of source order
                        (rare; the parse prompt asks for chronological mentions
                        but Gemma occasionally regroups).
      - 'fail'        : spoken_text not present anywhere in the transcript.
                        Indicates the LLM paraphrased or invented text; ts
                        cannot be recovered.

    The cursor only advances on a forward (or fallback) match; on 'fail' it
    stays put so the next mention's search isn't penalised.
    """
    spoken = (mention.get("spoken_text") or "").strip()
    if not spoken:
        return None, "fail", cursor

    haystack = indexed_text.lower()
    needle = spoken.lower()

    i = haystack.find(needle, cursor)
    if i >= 0:
        ts = _anchor_in_span(indexed_text, char_starts, i, i + len(needle), mention)
        return ts, "forward", i + len(needle)

    # Fallback: search from start (LLM emitted out of source order).
    i = haystack.find(needle, 0)
    if i >= 0:
        ts = _anchor_in_span(indexed_text, char_starts, i, i + len(needle), mention)
        return ts, "fallback", i + len(needle)

    return None, "fail", cursor


# Kept for compatibility - external callers may import transcript_to_text.
def transcript_to_text(transcript_doc: dict) -> str:
    text, _ = build_indexed_transcript(transcript_doc)
    return text


def build_response_schema() -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["mentions", "locations"],
        "properties": {
            "mentions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "spoken_text", "forms", "reference",
                                 "side_context", "contains_identity_claim",
                                 "confidence"],
                    "properties": {
                        "id": {"type": "string"},
                        "spoken_text": {"type": "string"},
                        "forms": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["binomial_phrase", "single_token_phrase",
                                         "common_name_phrase", "cultivar_phrase"],
                            "properties": {
                                "binomial_phrase": {"type": ["string", "null"]},
                                "single_token_phrase": {"type": ["string", "null"]},
                                "common_name_phrase": {"type": ["string", "null"]},
                                "cultivar_phrase": {"type": ["string", "null"]},
                            },
                        },
                        "reference": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["is_deictic", "attach_to_previous"],
                            "properties": {
                                "is_deictic": {"type": "boolean"},
                                "attach_to_previous": {"type": "boolean"},
                            },
                        },
                        "side_context": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["hedging_text", "count"],
                            "properties": {
                                "hedging_text": {"type": ["string", "null"]},
                                "count": {"type": ["integer", "null"]},
                            },
                        },
                        "contains_identity_claim": {"type": "boolean"},
                        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    },
                },
            },
            "locations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "spoken_text", "name", "hedging_text"],
                    "properties": {
                        "id": {"type": "string"},
                        "spoken_text": {"type": "string"},
                        "name": {"type": "string"},
                        "hedging_text": {"type": ["string", "null"]},
                    },
                },
            },
        },
    }


def call_llm(base_url: str, model: str, prompt: str) -> dict:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "parse_result", "strict": True,
                            "schema": build_response_schema()},
        },
        "chat_template_kwargs": {"enable_thinking": False},
    }
    t0 = time.monotonic()
    r = httpx.post(f"{base_url}/chat/completions", json=payload, timeout=300)
    r.raise_for_status()
    j = r.json()
    j["_elapsed_s"] = time.monotonic() - t0
    return j


def extract_content(llm_response: dict) -> str:
    msg = llm_response["choices"][0]["message"]
    content = msg.get("content") or ""
    if not content:
        content = msg.get("reasoning_content") or ""
    return content


def align_result(result: ParseResult, transcript_doc: dict) -> tuple[int, int]:
    """Fill `ts` / `alignment` on every mention and location event in `result`,
    in place, via forward-cursor matching over the segment-level transcript.

    Mentions and location events each get their own cursor: they are
    independent streams (a location cue and a plant mention may straddle).
    Returns (mentions_aligned, locations_aligned).
    """
    indexed_text, char_starts = build_indexed_transcript(transcript_doc)

    cursor = 0
    n_aligned = 0
    for m in result.mentions:
        ts, method, cursor = assign_ts_forward(
            m.model_dump(), indexed_text, char_starts, cursor
        )
        m.ts = ts
        m.alignment = method
        if ts is not None:
            n_aligned += 1

    loc_cursor = 0
    n_loc_aligned = 0
    for loc in result.locations:
        ts, method, loc_cursor = assign_ts_forward(
            {"spoken_text": loc.spoken_text}, indexed_text, char_starts, loc_cursor
        )
        loc.ts = ts
        loc.alignment = method
        if ts is not None:
            n_loc_aligned += 1

    return n_aligned, n_loc_aligned


def run(transcript_doc: dict, model: str, base_url: str) -> tuple[ParseResult, dict]:
    """Parse a transcript: prompt -> LLM -> validate -> forward-cursor align.

    Pure of file I/O so the app layer can call it directly (REQ-003, REQ-035).
    Returns (validated + aligned ParseResult, raw LLM response for audit).
    Raises ValueError on empty content; pydantic ValidationError on schema fail.
    """
    transcript_text = transcript_to_text(transcript_doc)
    prompt = build_prompt(transcript_text)
    llm_response = call_llm(base_url, model, prompt)

    raw = extract_content(llm_response)
    if not raw:
        raise ValueError("LLM returned empty content (and empty reasoning_content)")

    result = ParseResult.model_validate(json.loads(raw))
    align_result(result, transcript_doc)
    return result, llm_response


@click.command()
@click.option(
    "--e01", "e01_path", required=True,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
)
@click.option("--out", "out_dir", required=True, type=click.Path(file_okay=False, path_type=Path))
@click.option("--model", default="google/gemma-4-26B-A4B-it")
@click.option("--base-url", default="http://127.0.0.1:8000/v1")
def main(e01_path: Path, out_dir: Path, model: str, base_url: str) -> None:
    e01_path = e01_path.resolve()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    transcript_doc = json.loads((e01_path / "transcript.json").read_text())
    transcript_text = transcript_to_text(transcript_doc)
    prompt = build_prompt(transcript_text)
    (out_dir / "01_parse_prompt.md").write_text(prompt)

    click.echo(
        f"Calling {model} at {base_url} with parse prompt ({len(prompt)} chars)...", err=True
    )
    llm_response = call_llm(base_url, model, prompt)
    (out_dir / "01_parse_response.json").write_text(json.dumps(llm_response, indent=2))

    raw = extract_content(llm_response)
    if not raw:
        raise SystemExit("LLM returned empty content (and empty reasoning_content)")

    try:
        parsed_json = json.loads(raw)
    except json.JSONDecodeError as e:
        (out_dir / "02_parse_error.txt").write_text(f"JSON decode failed: {e}\n\n{raw}")
        raise SystemExit(
            "LLM response was not valid JSON; see 02_parse_error.txt"
        ) from e

    try:
        result = ParseResult.model_validate(parsed_json)
    except ValidationError as e:
        (out_dir / "02_parse_error.txt").write_text(
            f"Schema validation failed:\n{e}\n\nRaw:\n{json.dumps(parsed_json, indent=2)}"
        )
        raise SystemExit(
            "schema validation failed; see 02_parse_error.txt"
        ) from e

    n_aligned, n_loc_aligned = align_result(result, transcript_doc)

    (out_dir / "02_mentions.json").write_text(result.model_dump_json(indent=2))
    (out_dir / "source_e01_path").write_text(str(e01_path))
    click.echo(f"\nAligned ts for {n_aligned}/{len(result.mentions)} mentions", err=True)
    click.echo(f"Aligned ts for {n_loc_aligned}/{len(result.locations)} location events", err=True)

    click.echo(f"\nParsed {len(result.mentions)} mention(s):", err=True)
    for m in result.mentions:
        forms = []
        if m.forms.binomial_phrase:
            forms.append(f"bn={m.forms.binomial_phrase!r}")
        if m.forms.single_token_phrase:
            forms.append(f"st={m.forms.single_token_phrase!r}")
        if m.forms.common_name_phrase:
            forms.append(f"cn={m.forms.common_name_phrase!r}")
        if m.forms.cultivar_phrase:
            forms.append(f"cv={m.forms.cultivar_phrase!r}")
        flags = []
        if m.reference.is_deictic:
            flags.append("deictic")
        if m.reference.attach_to_previous:
            flags.append("attach")
        if not m.contains_identity_claim:
            flags.append("no-id")
        tag = " ".join(forms + (["[" + ",".join(flags) + "]"] if flags else []))
        click.echo(f"  {m.id}  {m.spoken_text[:70]}  | {tag}", err=True)
    click.echo(f"\nWrote: {out_dir}", err=True)


if __name__ == "__main__":
    main()

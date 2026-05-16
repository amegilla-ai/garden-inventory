#!/usr/bin/env python3
"""E-01: transcribe a garden video (and, legacy, a combined LLM extract).

CURRENT PIPELINE USAGE:
  This script's ONLY canonical output going forward is `transcript.json`.
  The downstream parse stage is E-05 (parse.py), which consumes that
  transcript. The LLM extraction step in this file is LEGACY - kept for
  the historical comparison runs - but its `llm_extracted_aligned.json`
  output is NOT consumed by the current resolver chain.
  Run with `--transcript-only` for the canonical use.

Pipeline:
  1. Transcribe video with whisper.cpp's whisper-cli (no Python whisper dep)
  2. (legacy) Build prompt from prompt.md + transcript
  3. (legacy) POST to local OpenAI-compatible LLM endpoint
  4. (legacy) Validate JSON shape
  5. (legacy) Save raw outputs and print a scoring template

Usage:
  python run.py inputs/walk.mp4 --transcript-only      # canonical
  # legacy combined:
  python run.py inputs/walk.mp4 --model gemma-4-26b-a4b --base-url http://127.0.0.1:8060/v1
  python run.py --transcript path/to/transcript.json   # skip whisper

Requires:
  - whisper.cpp built at ~/whisper.cpp (binary: build/bin/whisper-cli)
  - a GGML model under ~/whisper.cpp/models/ (default: ggml-large-v3-turbo.bin)
  - ffmpeg on PATH
  - Python deps: pydantic, httpx, click
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import click
import httpx
from pydantic import BaseModel, ValidationError

HERE = Path(__file__).parent
PROMPT_PATH = HERE / "prompt.md"
OUTPUTS = HERE / "outputs"

WHISPER_CLI = Path(os.environ.get("WHISPER_CLI", Path.home() / "whisper.cpp/build/bin/whisper-cli"))
WHISPER_MODEL_DIR = Path(os.environ.get("WHISPER_MODEL_DIR", Path.home() / "whisper.cpp/models"))
DEFAULT_WHISPER_MODEL = "ggml-large-v3-turbo.bin"


def whisper_model_name(model_filename: str) -> str:
    """Map the configured GGML model filename to a whisper-timestamped /
    openai-whisper model name.

    `ggml-large-v3-turbo.bin` -> `large-v3`. whisper-timestamped loads the
    openai-whisper checkpoint, not the GGML file; `turbo` is dropped (the
    openai checkpoint family is `large-v3`).
    """
    stem = model_filename
    if stem.startswith("ggml-"):
        stem = stem[len("ggml-"):]
    stem = stem.rsplit(".", 1)[0]            # drop .bin
    return stem.replace("-turbo", "")        # large-v3-turbo -> large-v3


# Max characters in a rebuilt segment before a forced break. Keeps the
# LLM-facing transcript in readable sentence-sized chunks.
_SEGMENT_CHAR_CAP = 250


def _group_words_to_segments(words: list[dict]) -> list[dict]:
    """Rebuild sentence-sized segments from the -ml 1 word stream.

    whisper `-ml 1` emits one word per segment - the accurate per-word
    timeline, but unreadable as a transcript. The LLM prompt wants prose, so
    words are accumulated into a segment until a sentence-ending word
    (`.`/`?`/`!`) or the character cap. Each segment's `start`/`end` spans its
    words. The per-word `words` list is kept separately for pause detection.
    """
    segments: list[dict] = []
    buf: list[dict] = []

    def flush() -> None:
        if not buf:
            return
        text = "".join(w["text"] for w in buf).strip()
        segments.append({
            "start": buf[0]["start"],
            "end": buf[-1]["end"],
            "text": text,
        })
        buf.clear()

    for w in words:
        buf.append(w)
        cur_len = sum(len(x["text"]) for x in buf)
        ends_sentence = w["text"].rstrip().endswith((".", "?", "!"))
        if ends_sentence or cur_len >= _SEGMENT_CHAR_CAP:
            flush()
    flush()
    return segments


class Mention(BaseModel):
    ts: float | None = None        # filled by post-process alignment (see assign_ts)
    spoken_text: str
    genus: str
    species: str | None = None
    cultivar: str | None = None
    common_name: str | None = None
    count: int | None = None
    confidence: float
    hedging_text: str | None = None
    notes: str = ""
    alignment: str | None = None   # filled by assign_ts: how ts was recovered


class LocationSegment(BaseModel):
    start_s: float
    end_s: float
    name: str | None

    def __init__(self, **data):
        super().__init__(**data)
        if self.end_s <= self.start_s:
            raise ValueError(
                f"location segment has non-positive duration: {self.start_s} >= {self.end_s}"
            )


class ExtractionResult(BaseModel):
    mentions: list[Mention]
    locations: list[LocationSegment]


def _ffmpeg_to_wav(video: Path, wav: Path) -> None:
    """Extract mono 16kHz wav from a video file."""
    wav.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", str(wav)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def transcribe(video: Path, model_filename: str) -> dict:
    """Transcribe a video with whisper-timestamped (E-14).

    whisper-timestamped runs openai-whisper and refines word timestamps with
    DTW on the model's attention weights. E-14 found it puts 11/12 mention
    frames on the right plant - accurate enough to drive frame extraction,
    where whisper.cpp's word offsets drifted ~1s.

    `condition_on_previous_text=False`: do NOT feed prior text back as context.
    Otherwise Whisper sees a repeated utterance ("I'm not sure what that is"
    twice) as a repetition loop and drops the duplicate - losing a real
    mention. This is the equivalent of whisper.cpp's old `-mc 0`.

    `detect_disfluencies=True` keeps hesitations rather than cleaning them; it
    emits `[*]` marker tokens which are stripped here - the real-word gaps
    carry the pause information.

    Returns: segments (sentence-sized, for the LLM prompt) + words (per-word
    timeline, for parse's alignment and pause detection).
    """
    import torch
    import whisper_timestamped as wt

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model_name = whisper_model_name(model_filename)
    click.echo(
        f"Transcribing {video.name} with whisper-timestamped "
        f"({model_name}, {device})...", err=True)

    audio = wt.load_audio(str(video))
    model = wt.load_model(model_name, device=device)

    t0 = time.monotonic()
    result = wt.transcribe(
        model, audio, language="en",
        condition_on_previous_text=False,
        detect_disfluencies=True,
    )
    elapsed = time.monotonic() - t0

    # Per-word timeline. Drop the [*] disfluency markers - the gaps between the
    # real words are the pause signal.
    words = []
    for seg in result.get("segments", []):
        for w in seg.get("words", []):
            text = w.get("text") or ""
            if text.strip() == "[*]":
                continue
            words.append({
                # keep a leading space for joining into prose
                "text": text if text.startswith(" ") else " " + text,
                "start": float(w["start"]),
                "end": float(w["end"]),
            })

    segments = _group_words_to_segments(words)
    duration_s = segments[-1]["end"] if segments else 0.0

    return {
        "video": str(video),
        "duration_s": duration_s,
        "language": "en",
        "transcribe_elapsed_s": elapsed,
        "engine": "whisper-timestamped",
        "model": model_name,
        "segments": segments,
        "words": words,
    }


def render_transcript_for_prompt(transcript: dict) -> str:
    """Plain prose - no timestamps. The LLM parses meaning;
    the post-processor (assign_ts) recovers timing from spoken_text."""
    words = transcript.get("words") or []
    if words:
        return " ".join(w["text"].strip() for w in words).strip()
    # legacy fallback
    return " ".join(seg["text"] for seg in transcript.get("segments", [])).strip()


def _normalise_for_match(s: str) -> list[str]:
    """Lowercase, strip punctuation, split into tokens."""
    import re
    s = s.lower()
    s = re.sub(r"[^\w\s]", " ", s)
    return [t for t in s.split() if t]


def assign_ts(mention: dict, words: list[dict]) -> tuple[float | None, str]:
    """Map a mention back to a timestamp using its spoken_text + the word list.

    Returns (ts_seconds_or_None, alignment_method).
    Method values: 'spoken_text+plant', 'spoken_text', 'plant_only', 'genus_only', 'fail'.
    """
    if not words:
        return None, "fail"

    norm_words = [
        _normalise_for_match(w["text"])[0] if _normalise_for_match(w["text"]) else ""
        for w in words
    ]

    # 1. Try to match spoken_text as a contiguous run, then find the plant name inside
    target = mention.get("spoken_text") or ""
    target_tokens = _normalise_for_match(target)

    plant_tokens: list[str] = []
    for field in ("genus", "common_name", "cultivar"):
        v = mention.get(field)
        if v:
            plant_tokens.extend(_normalise_for_match(v))

    def find_window(seq: list[str], pattern: list[str]) -> int:
        """Return the start index where pattern matches contiguously, or -1."""
        if not pattern or len(pattern) > len(seq):
            return -1
        for i in range(len(seq) - len(pattern) + 1):
            if seq[i:i + len(pattern)] == pattern:
                return i
        return -1

    if target_tokens:
        idx = find_window(norm_words, target_tokens)
        if idx >= 0:
            # search for any plant token inside the window
            window = norm_words[idx:idx + len(target_tokens)]
            for ptok in plant_tokens:
                if ptok in window:
                    plant_pos = idx + window.index(ptok)
                    return words[plant_pos]["start"], "spoken_text+plant"
            return words[idx]["start"], "spoken_text"

    # 2. Find the longest plant token anywhere in the transcript
    if plant_tokens:
        longest = max(plant_tokens, key=len)
        for i, w in enumerate(norm_words):
            if w == longest:
                return words[i]["start"], "plant_only"
        # 3. Try genus alone (more lenient phonetic - first 5 chars)
        if plant_tokens:
            stem = plant_tokens[0][:5]
            for i, w in enumerate(norm_words):
                if w.startswith(stem):
                    return words[i]["start"], "genus_only"

    return None, "fail"


def build_prompt(transcript: dict) -> str:
    prompt = PROMPT_PATH.read_text()
    return prompt.replace("{TRANSCRIPT}", render_transcript_for_prompt(transcript))


def build_response_schema() -> dict:
    """JSON schema for the extraction output.

    Every field on a mention is REQUIRED to be present. Optional fields use
    nullable types instead of being absent. This forces the model to consider
    each field for each mention, instead of silently skipping them.
    """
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
                    "required": [
                        "spoken_text", "genus", "species", "cultivar",
                        "common_name", "count", "confidence", "hedging_text", "notes",
                    ],
                    "properties": {
                        "spoken_text": {"type": "string"},
                        "genus": {"type": "string"},
                        "species": {"type": ["string", "null"]},
                        "cultivar": {"type": ["string", "null"]},
                        "common_name": {"type": ["string", "null"]},
                        "count": {"type": ["integer", "null"]},
                        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                        "hedging_text": {"type": ["string", "null"]},
                        "notes": {"type": "string"},
                    },
                },
            },
            "locations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["start_s", "end_s", "name"],
                    "properties": {
                        "start_s": {"type": "number", "minimum": 0},
                        "end_s": {"type": "number", "exclusiveMinimum": 0},
                        "name": {"type": ["string", "null"]},
                    },
                },
            },
        },
    }


def call_llm(
    prompt: str, base_url: str, model: str, force_json: bool = True
) -> tuple[str, float, dict]:
    """Call the chat-completions endpoint. Returns (text, elapsed, full_response).

    Handles reasoning-tuned models (Gemma 4, Magistral) that route output to
    `reasoning_content` instead of `content` - falls back when content is empty.

    If force_json=True, sends a json_schema response_format so llama.cpp constrains
    decoding to a valid JSON object matching our schema. Falls back to json_object
    mode on servers that don't support json_schema.
    """
    url = f"{base_url.rstrip('/')}/chat/completions"
    payload: dict = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "max_tokens": 8192,
        # try to suppress thinking for models that honour this flag
        "chat_template_kwargs": {"enable_thinking": False},
    }
    if force_json:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "extraction_result",
                "strict": True,
                "schema": build_response_schema(),
            },
        }

    t0 = time.monotonic()
    with httpx.Client(timeout=600) as client:
        r = client.post(url, json=payload)
        if r.status_code == 400 and force_json:
            # server may not support json_schema; retry with simpler json_object mode
            payload["response_format"] = {"type": "json_object"}
            r = client.post(url, json=payload)
        r.raise_for_status()
    elapsed = time.monotonic() - t0
    data = r.json()
    msg = data["choices"][0]["message"]
    text = msg.get("content") or msg.get("reasoning_content") or ""
    return text, elapsed, data


def extract_json(raw: str) -> str:
    """Strip leading prose / markdown fences and return just the JSON object."""
    s = raw.strip()
    if s.startswith("```"):
        # strip ```json or ``` opening
        s = s.split("\n", 1)[1] if "\n" in s else s
        if s.endswith("```"):
            s = s[: -len("```")]
    # find first '{' and last '}'
    start = s.find("{")
    end = s.rfind("}")
    if start == -1 or end == -1:
        return s
    return s[start : end + 1]


def score_report(
    transcript: dict, result: ExtractionResult | None, raw: str, errors: list[str]
) -> str:
    lines = []
    lines.append("# E-01 score report")
    lines.append("")
    lines.append(f"Video: {transcript['video']}")
    lines.append(f"Duration: {transcript['duration_s']:.1f}s")
    lines.append(f"Whisper segments: {len(transcript['segments'])}")
    lines.append("")
    lines.append("## JSON validity")
    if errors:
        lines.append("FAILED")
        for e in errors:
            lines.append(f"  - {e}")
    else:
        lines.append("OK")
    lines.append("")
    if result:
        lines.append(f"## Mentions returned: {len(result.mentions)}")
        for m in result.mentions:
            taxonomy = m.genus
            if m.species:
                taxonomy += f" {m.species}"
            if m.cultivar:
                taxonomy += f" '{m.cultivar}'"
            count_str = str(m.count) if m.count is not None else "null"
            hedge = f' hedge="{m.hedging_text}"' if m.hedging_text else ""
            notes = f' notes="{m.notes}"' if m.notes else ""
            ts_str = f"{m.ts:6.2f}" if m.ts is not None else "  -  "
            align = f" align={m.alignment}" if m.alignment else ""
            lines.append(
                f"  [{ts_str}] {taxonomy} ({m.common_name}) "
                f"count={count_str} conf={m.confidence:.2f}{align}{hedge}{notes}"
            )
        lines.append("")
        lines.append(f"## Location segments: {len(result.locations)}")
        for loc in result.locations:
            name = loc.name or "(unnamed)"
            lines.append(f"  [{loc.start_s:6.2f}-{loc.end_s:6.2f}] {name}")
    return "\n".join(lines)


@click.command()
@click.argument("video", type=click.Path(exists=True, path_type=Path), required=False)
@click.option(
    "--transcript", type=click.Path(exists=True, path_type=Path),
    help="Reuse an existing transcript JSON",
)
@click.option("--whisper-model", default=DEFAULT_WHISPER_MODEL,
              help="GGML model filename under ~/whisper.cpp/models/ (e.g. ggml-large-v3-turbo.bin)")
@click.option("--base-url", default="http://127.0.0.1:8060/v1", help="OpenAI-compatible endpoint")
@click.option("--model", default="gemma-4-26b-a4b", help="model name reported by the server")
@click.option("--transcript-only", is_flag=True, help="Stop after transcription")
def main(
    video: Path | None,
    transcript: Path | None,
    whisper_model: str,
    base_url: str,
    model: str,
    transcript_only: bool,
):
    if not video and not transcript:
        click.echo("Pass a video path or --transcript path/to/transcript.json", err=True)
        sys.exit(2)

    run_dir = OUTPUTS / datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    click.echo(f"Run dir: {run_dir}", err=True)

    if transcript:
        transcript_data = json.loads(transcript.read_text())
    else:
        transcript_data = transcribe(video, whisper_model)
        (run_dir / "transcript.json").write_text(json.dumps(transcript_data, indent=2))

    if transcript_only:
        click.echo(str(run_dir / "transcript.json"))
        return

    prompt = build_prompt(transcript_data)
    (run_dir / "prompt.txt").write_text(prompt)

    click.echo(f"Calling {model} at {base_url}...", err=True)
    try:
        raw, llm_elapsed, full_response = call_llm(prompt, base_url, model)
    except httpx.HTTPError as e:
        click.echo(f"LLM call failed: {e}", err=True)
        sys.exit(1)

    (run_dir / "llm_raw.txt").write_text(raw)
    (run_dir / "llm_full_response.json").write_text(json.dumps(full_response, indent=2))
    click.echo(f"LLM elapsed: {llm_elapsed:.1f}s", err=True)
    if not raw:
        click.echo(
            "Warning: empty content. Check llm_full_response.json - the model may "
            "be returning into reasoning_content with thinking-mode on. Consider "
            "disabling thinking on the server side.",
            err=True,
        )

    extracted = extract_json(raw)
    (run_dir / "llm_extracted.json").write_text(extracted)

    errors: list[str] = []
    result: ExtractionResult | None = None
    try:
        parsed = json.loads(extracted)
    except json.JSONDecodeError as e:
        errors.append(f"JSON parse: {e}")
    else:
        try:
            result = ExtractionResult.model_validate(parsed)
        except ValidationError as e:
            errors.append(f"Schema validation: {e}")

    # Recover ts for each mention from the word-level transcript
    if result is not None:
        words = transcript_data.get("words") or []
        for m in result.mentions:
            ts, method = assign_ts(m.model_dump(), words)
            m.ts = ts
            m.alignment = method

        # Collapse near-duplicate mentions caused by whisper repetition loops
        # or LLM over-emission. Same (genus, species, cultivar) within DEDUP_S
        # seconds is treated as one mention; the first is kept.
        # See journal 2026-05-12 "whisper repetition loops".
        DEDUP_S = 2.0
        kept: list[Mention] = []
        dropped = 0
        for m in result.mentions:
            key = (m.genus, m.species, m.cultivar)
            duplicate = False
            for k in kept:
                if (k.genus, k.species, k.cultivar) != key:
                    continue
                if m.ts is None or k.ts is None:
                    # Both unaligned with same key: collapse.
                    # One aligned + one unaligned: keep both (different observations).
                    if m.ts is None and k.ts is None:
                        duplicate = True
                        break
                    continue
                if abs(m.ts - k.ts) <= DEDUP_S:
                    duplicate = True
                    break
            if duplicate:
                dropped += 1
            else:
                kept.append(m)
        if dropped:
            click.echo(f"Dedup: collapsed {dropped} near-duplicate mention(s)", err=True)
        result.mentions = kept

        # Persist the aligned result back to disk
        (run_dir / "llm_extracted_aligned.json").write_text(
            result.model_dump_json(indent=2)
        )

    report = score_report(transcript_data, result, raw, errors)
    (run_dir / "score.md").write_text(report)
    click.echo(report)


if __name__ == "__main__":
    main()

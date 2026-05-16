#!/usr/bin/env python3
"""E-03: PlantNet identification on real garden plants.

Two modes:

1. **From E-01 output** (primary - matches production pipeline):
   --from-e01 path/to/E-01/outputs/<timestamp>
   Extracts one frame per plant mention at its timestamp, sends to PlantNet.

2. **From video** (zero-shot, even-spaced):
   <video> --frames N

3. **From photos** (original ad-hoc mode):
   <photo1> <photo2> ...

For each image, records:
  - Top-5 candidates with scientific names, common names, scores
  - Which candidates pass the 60% threshold filter
  - Speaker's stated species if available (from E-01)
  - Whether PlantNet's top match matches the speaker's species

Usage:
  export PLANTNET_API_KEY=...

  # Best: line up against an E-01 run
  python run.py --from-e01 ../E-01/outputs/20260511-220025

  # Or even-spaced frames from a video
  python run.py inputs/walk.mp4 --frames 10

  # Or your own photos
  python run.py inputs/leaf-*.jpg --organs leaf
"""
from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import click
import httpx

HERE = Path(__file__).parent
OUTPUTS = HERE / "outputs"
ENDPOINT = "https://my-api.plantnet.org/v2/identify/all"


def _resolve_video(transcript_path: Path) -> Path | None:
    """Find the source video referenced by a transcript.json (relative paths
    are resolved against the experiments dir)."""
    try:
        t = json.loads(transcript_path.read_text())
    except (json.JSONDecodeError, OSError):
        return None
    v = t.get("video")
    if not v:
        return None
    p = Path(v)
    if not p.is_absolute():
        p = HERE.parent / v
    return p if p.exists() else None


def load_e01_mentions(e01_dir: Path) -> tuple[list[dict], Path | None]:
    """LEGACY: read mentions from E-01's combined extract output. The
    canonical pipeline since the parse/resolve split reads mentions from an
    E-05 parse dir via load_parse_mentions instead. Kept for backwards
    compatibility with --from-e01."""
    aligned = e01_dir / "llm_extracted_aligned.json"
    extracted = e01_dir / "llm_extracted.json"
    if aligned.exists():
        source = aligned
    elif extracted.exists():
        source = extracted
    else:
        raise SystemExit(f"E-01 run has no extracted JSON: {e01_dir}")
    data = json.loads(source.read_text())
    mentions = data.get("mentions", [])
    video_path = _resolve_video(e01_dir / "transcript.json")
    return mentions, video_path


def load_parse_mentions(parse_dir: Path) -> tuple[list[dict], Path | None]:
    """Read mentions + source video from an E-05 parse run dir.

    Inputs:
      <parse_dir>/02_mentions.json   - the canonical mention list (with ts)
      <parse_dir>/source_e01_path    - written by parse.py, the E-01 dir
                                        whose transcript was the source.

    Each mention is expected to have `ts` already filled by assign_ts.
    """
    mentions_file = parse_dir / "02_mentions.json"
    if not mentions_file.exists():
        raise SystemExit(f"E-05 parse dir has no 02_mentions.json: {parse_dir}")
    data = json.loads(mentions_file.read_text())
    mentions = data.get("mentions", [])

    # Find the linked E-01 transcript to recover the video path.
    src_marker = parse_dir / "source_e01_path"
    video_path: Path | None = None
    if src_marker.exists():
        e01_dir = Path(src_marker.read_text().strip())
        video_path = _resolve_video(e01_dir / "transcript.json")
    return mentions, video_path


def extract_frame_at(video: Path, ts: float, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-ss", f"{ts:.3f}", "-i", str(video),
         "-frames:v", "1", "-q:v", "2", str(out_path)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def extract_frames_evenly(video: Path, n: int, out_dir: Path) -> list[tuple[Path, float]]:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(video)],
        capture_output=True, text=True, check=True,
    )
    duration = float(probe.stdout.strip())
    step = duration / (n + 1)
    out_dir.mkdir(parents=True, exist_ok=True)
    frames: list[tuple[Path, float]] = []
    for i in range(1, n + 1):
        ts = step * i
        out = out_dir / f"frame_{i:02d}_t{int(ts):04d}.jpg"
        extract_frame_at(video, ts, out)
        frames.append((out, ts))
    return frames


def format_speaker_label(mention: dict) -> str:
    """Pull the speaker's plant label from a mention.

    Supports four shapes:
      - E-09 parse format: mention.forms.{binomial_phrase,
        single_token_phrase, common_name_phrase, cultivar_phrase}
      - E-08 parse format: mention.assertion.{binomial_spoken,
        single_taxon_token_spoken, raw_taxon_token, cultivar_spoken,
        common_name_spoken}
      - E-05 parse format: mention.assertion.{genus_spoken, species_spoken,
        cultivar_spoken, common_name_spoken}
      - legacy E-01 format: mention.{genus, species, cultivar, common_name}
    """
    forms = mention.get("forms") or {}
    a = mention.get("assertion") or {}

    binomial = (forms.get("binomial_phrase")
                or a.get("binomial_spoken") or "")
    single_token = (forms.get("single_token_phrase")
                    or a.get("single_taxon_token_spoken")
                    or a.get("raw_taxon_token") or "")
    genus = a.get("genus_spoken") or mention.get("genus") or ""
    species = a.get("species_spoken") or mention.get("species") or ""
    cultivar = (forms.get("cultivar_phrase")
                or a.get("cultivar_spoken") or mention.get("cultivar") or "")
    common = (forms.get("common_name_phrase")
              or a.get("common_name_spoken") or mention.get("common_name") or "")

    if binomial:
        s = binomial
    elif single_token and not (genus or species):
        s = single_token
    else:
        parts = [genus]
        if species:
            parts.append(species)
        s = " ".join(p for p in parts if p)
    if cultivar:
        s = f"{s} '{cultivar}'" if s else f"'{cultivar}'"
    # Fall back to common name when no Latin words were spoken
    if not s and common:
        s = common
    return s


def identify(photo: Path, api_key: str, organs: str | None) -> tuple[dict, float, int | None]:
    data = {"organs": [organs]} if organs else {}
    files = {"images": (photo.name, photo.read_bytes(), "image/jpeg")}
    params = {"api-key": api_key}
    t0 = time.monotonic()
    with httpx.Client(timeout=120) as client:
        r = client.post(ENDPOINT, params=params, data=data, files=files)
        r.raise_for_status()
    elapsed = time.monotonic() - t0
    payload = r.json()
    remaining = payload.get("remainingIdentificationRequests")
    return payload, elapsed, remaining


def summarise(response: dict) -> list[dict]:
    results = response.get("results", [])[:5]
    if not results:
        return []
    top_score = results[0].get("score", 0.0)
    threshold = 0.6 * top_score
    out = []
    for i, c in enumerate(results, start=1):
        species = c.get("species", {})
        sci = species.get("scientificNameWithoutAuthor", "?")
        commons = species.get("commonNames", []) or []
        common = commons[0] if commons else ""
        score = c.get("score", 0.0)
        out.append({
            "rank": i,
            "scientific_name": sci,
            "common_name": common,
            "score": score,
            "kept_at_60pct": score >= threshold,
        })
    return out


def normalised(s: str) -> str:
    return (s or "").strip().lower().replace("'", "")


def speaker_match(speaker_label: str, plantnet_sci: str) -> str:
    """Does PlantNet's scientific name match the speaker's stated species?

    Returns 'genus' / 'species' / 'none'.
    """
    if not speaker_label or not plantnet_sci:
        return "none"
    s = normalised(speaker_label).split()
    p = normalised(plantnet_sci).split()
    if not s or not p:
        return "none"
    if len(s) >= 2 and len(p) >= 2 and s[0] == p[0] and s[1] == p[1]:
        return "species"
    if s[0] == p[0]:
        return "genus"
    return "none"


@click.command()
@click.argument("inputs", type=click.Path(exists=True, path_type=Path), nargs=-1)
@click.option("--from-parse", "from_parse", type=click.Path(exists=True, path_type=Path),
              help="Canonical input: E-05 parse output dir containing 02_mentions.json")
@click.option("--from-e01", type=click.Path(exists=True, path_type=Path),
              help="LEGACY: read mentions from an E-01 combined-extract dir. Prefer --from-parse.")
@click.option("--video", type=click.Path(exists=True, path_type=Path),
              help="Override the video used when --from-parse / --from-e01 is set")
@click.option("--frames", "n_frames", default=10,
              help="Even-spaced frames when given a raw video and no parse/E-01 dir")
@click.option("--organs", default=None,
              type=click.Choice(["leaf", "flower", "fruit", "bark", "habit", "auto"]),
              help="Optional organ hint to send to PlantNet")
@click.option("--api-key", default=lambda: os.environ.get("PLANTNET_API_KEY"))
def main(
    inputs: tuple[Path, ...],
    from_parse: Path | None,
    from_e01: Path | None,
    video: Path | None,
    n_frames: int,
    organs: str | None,
    api_key: str | None,
):
    if not api_key:
        click.echo("Set PLANTNET_API_KEY env var or pass --api-key", err=True)
        sys.exit(2)

    run_dir = OUTPUTS / datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    click.echo(f"Run dir: {run_dir}", err=True)

    work: list[tuple[Path, str, str | None]] = []  # (image_path, label_for_display, speaker_label)

    if from_parse or from_e01:
        if from_parse:
            mentions, video_from_source = load_parse_mentions(from_parse)
            source_label = "e05_parse_run"
            source_path = from_parse
        else:
            mentions, video_from_source = load_e01_mentions(from_e01)
            source_label = "e01_run (legacy)"
            source_path = from_e01

        source_video = video or video_from_source
        if not source_video:
            click.echo("Could not locate source video; pass --video", err=True)
            sys.exit(2)
        click.echo(f"Source: {source_label} = {source_path}", err=True)
        click.echo(f"Source video: {source_video}", err=True)
        click.echo(f"Mentions: {len(mentions)}", err=True)
        (run_dir / "source.json").write_text(json.dumps({
            "source_label": source_label,
            "source_path": str(source_path),
            "video": str(source_video),
            "mention_count": len(mentions),
        }, indent=2))
        frames_subdir = run_dir / "frames"
        for i, m in enumerate(mentions):
            ts = m.get("ts")
            if ts is None:
                continue
            speaker_label = format_speaker_label(m) or m.get("common_name") or ""
            frame_path = frames_subdir / f"frame_{i:02d}_t{int(ts):04d}.jpg"
            extract_frame_at(source_video, float(ts), frame_path)
            display = f"@{ts:.1f}s {speaker_label or '(unknown)'}"
            work.append((frame_path, display, speaker_label or None))
    elif (inputs and len(inputs) == 1 and inputs[0].is_file()
          and inputs[0].suffix.lower() in {".mp4", ".mov", ".mkv"}):
        # Even-spaced frames from a video
        frames_subdir = run_dir / "frames"
        for fp, ts in extract_frames_evenly(inputs[0], n_frames, frames_subdir):
            work.append((fp, f"@{ts:.1f}s", None))
    elif inputs:
        for p in inputs:
            work.append((p, p.name, None))
    else:
        click.echo("Pass --from-e01, a video, or photo paths", err=True)
        sys.exit(2)

    csv_path = run_dir / "scores.csv"
    with open(csv_path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "image", "context", "speaker_says", "rank",
            "scientific_name", "common_name", "score",
            "kept_at_60pct", "match_to_speaker", "latency_s", "quota_remaining",
        ])

        for image, context, speaker_label in work:
            click.echo(f"  {image.name}  ({context})...", err=True)
            try:
                response, elapsed, remaining = identify(image, api_key, organs)
            except httpx.HTTPStatusError as e:
                code = e.response.status_code
                msg = e.response.text[:200] if e.response else str(e)
                click.echo(f"    HTTP {code}: {msg}", err=True)
                writer.writerow([image.name, context, speaker_label or "", "",
                                 "ERROR", "", "", "", "", "", ""])
                continue
            except httpx.HTTPError as e:
                click.echo(f"    ERROR: {e}", err=True)
                writer.writerow([image.name, context, speaker_label or "", "",
                                 "ERROR", "", "", "", "", "", ""])
                continue

            (run_dir / f"{image.stem}.json").write_text(json.dumps(response, indent=2))
            candidates = summarise(response)
            if not candidates:
                writer.writerow([image.name, context, speaker_label or "", "",
                                 "(no candidates)", "", "", "", "",
                                 f"{elapsed:.2f}", remaining or ""])
                continue
            for c in candidates:
                match = speaker_match(speaker_label or "", c["scientific_name"])
                writer.writerow([
                    image.name,
                    context,
                    speaker_label or "",
                    c["rank"],
                    c["scientific_name"],
                    c["common_name"],
                    f"{c['score']:.4f}",
                    "yes" if c["kept_at_60pct"] else "no",
                    match,
                    f"{elapsed:.2f}",
                    remaining if remaining is not None else "",
                ])
            if remaining is not None:
                click.echo(f"    quota remaining: {remaining}", err=True)

    click.echo("", err=True)
    click.echo(f"Scores CSV: {csv_path}", err=True)


if __name__ == "__main__":
    main()

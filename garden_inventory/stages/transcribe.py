"""Transcribe stage (REQ-002, REQ-010).

Thin wrapper around the transcriber in `pipeline/transcribe/run.py`, which uses
whisper-timestamped (openai-whisper + DTW-on-attention word timestamps) -
chosen in experiment E-14 for word-timing accuracy. It runs in PyTorch and
uses the GPU when available.

Output is a transcript dict with `segments` (sentence-sized, for the LLM
prompt) and `words` (the per-word timeline). Stored in `runs.transcript_json`.
"""

from __future__ import annotations

from pathlib import Path

from pipeline.transcribe.run import transcribe as _whisper_transcribe


def transcribe(video: str | Path, model: str = "ggml-large-v3-turbo.bin") -> dict:
    """Transcribe a video. `model` is mapped to a whisper-timestamped model
    name by `pipeline.transcribe.run.whisper_model_name`."""
    return _whisper_transcribe(Path(video), model)

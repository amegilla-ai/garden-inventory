"""Configuration loader. All env vars per REQ-016.

The three resolver score thresholds are also pushed into `pipeline.resolve` as
module constants via `apply_resolver_knobs()`, so the resolver and the app read
the same values. Reconsider gates and PLANTNET_FLOOR are code-only calibration
in pipeline/resolve.py and are deliberately not configurable (see journal
2026-05-15).
"""

from __future__ import annotations

import os
from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # LLM (text-only)
    llm_base_url: str = "http://127.0.0.1:8060/v1"
    llm_model: str = "gemma-4-26B-A4B-it-UD-Q4_K_XL.gguf"

    # VLM (multimodal). Empty -> falls back to the LLM values below.
    vlm_base_url: str = ""
    vlm_model: str = ""

    # External services
    plantnet_api_key: str = ""
    # Contact string for the Wikipedia API User-Agent (their policy asks for
    # one). A URL or email; keep personal addresses out of committed code.
    wikipedia_contact: str = "https://github.com/garden-inventory"

    # Transcription (whisper.cpp). whisper_model is a GGML filename under
    # whisper_model_dir. Empty whisper_cli / whisper_model_dir let the pipeline
    # transcriber fall back to its own ~/whisper.cpp defaults.
    whisper_model: str = "ggml-large-v3-turbo.bin"
    whisper_cli: str = ""
    whisper_model_dir: str = ""

    # Total garden area in square metres, for the Anthropogenic Density metric
    # (REQ-012). 0.0 = unset; the dashboard then shows density as unavailable.
    garden_area_sqm: float = 0.0

    # Paths
    db_path: str = "data/garden.db"
    videos_dir: str = "videos"
    output_dir: str = "plant-labels"

    # Presence thresholds (days)
    not_visible_days: int = 90
    possibly_gone_days: int = 365

    # Render
    overlay_stats: bool = True
    label_fade_in_s: float = 0.5
    label_hold_s: float = 3.0
    label_fade_out_s: float = 0.5

    # PlantNet quota
    plantnet_daily_limit: int = 500

    # Dashboard filter only (not status routing)
    review_threshold: float = 0.7

    # Resolver scoring knobs (queue routing)
    auto_confirm_score_multi: float = 0.80
    auto_confirm_score_solo: float = 0.90
    review_floor: float = 0.30

    @model_validator(mode="after")
    def _default_vlm_to_llm(self) -> Settings:
        if not self.vlm_base_url:
            self.vlm_base_url = self.llm_base_url
        if not self.vlm_model:
            self.vlm_model = self.llm_model
        return self


def apply_resolver_knobs(settings: Settings) -> None:
    """Push the three score thresholds into pipeline.resolve module constants."""
    import pipeline.resolve as resolve

    resolve.AUTO_CONFIRM_SCORE_MULTI = settings.auto_confirm_score_multi
    resolve.AUTO_CONFIRM_SCORE_SOLO = settings.auto_confirm_score_solo
    resolve.REVIEW_FLOOR = settings.review_floor


def export_pipeline_env(settings: Settings) -> None:
    """Publish settings the pipeline modules read from os.environ at import time.

    pipeline/transcribe/run.py reads WHISPER_CLI / WHISPER_MODEL_DIR; pipeline/
    resolve.py reads WIKIPEDIA_CONTACT. Setting them here lets config drive
    those modules without changing their signatures. Empty whisper paths are
    left unset so the transcriber keeps its own ~/whisper.cpp defaults.

    Call this before importing pipeline.resolve for WIKIPEDIA_CONTACT to take
    effect (WIKI_UA is built at that module's import time).
    """
    if settings.whisper_cli:
        os.environ["WHISPER_CLI"] = settings.whisper_cli
    if settings.whisper_model_dir:
        os.environ["WHISPER_MODEL_DIR"] = settings.whisper_model_dir
    os.environ["WIKIPEDIA_CONTACT"] = settings.wikipedia_contact


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    export_pipeline_env(settings)
    apply_resolver_knobs(settings)
    return settings

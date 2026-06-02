"""Ingest pipeline orchestrator (REQ-001, REQ-020).

`run_ingest` chains the six ingest stages in order:

    transcribe -> parse -> locate -> validate -> resolve -> write_inventory

locate runs before validate so PlantNet identifies the VLM bounding-box crop
for each mention rather than the whole frame (T-09b).

Each stage updates `jobs.status` / `stage_progress` / `message` so the web app
can show progress. A stage failure rolls back every row written for the run,
marks the run and job `failed` with the stage name, and re-raises - the worker
catches it. No render step; ingest ends after write_inventory (REQ-001).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from garden_inventory.config import Settings
from garden_inventory.stages import hash as hash_stage
from garden_inventory.stages.inventory import recompute_inventory, write_inventory
from garden_inventory.stages.locate import run_locate
from garden_inventory.stages.parse import parse_and_persist
from garden_inventory.stages.resolve import resolve_and_persist
from garden_inventory.stages.transcribe import transcribe
from garden_inventory.stages.validate import run_plantnet

# Ordered (jobs.status value, human message) for each ingest stage.
# locate runs before validate so PlantNet identifies the per-mention bbox crop
# (T-09b). locate and validate are independent; resolve consumes both.
_STAGES = [
    ("transcribing", "Extracting audio and transcribing"),
    ("parsing", "Parsing plant mentions and locations"),
    ("locating", "Locating plants in frame"),
    ("validating", "Identifying plants (PlantNet, GBIF, Wikipedia)"),
    ("resolving", "Resolving candidate identities"),
    ("writing", "Writing inventory"),
]


# status value of each ordered stage, for deriving stage-step progress.
_STAGE_STATUSES = [s[0] for s in _STAGES]


def _stage_progress(status: str) -> float:
    """Fraction done when a stage with this status starts.

    The six pipeline stages run in order; a stage starting means every stage
    before it finished. So `transcribing` start -> 0/6, `parsing` -> 1/6, ...,
    `writing` -> 5/6. The progress bar steps once per completed stage.
    """
    if status in _STAGE_STATUSES:
        return _STAGE_STATUSES.index(status) / len(_STAGE_STATUSES)
    return 0.0


def _set_status(
    conn: sqlite3.Connection, job_id: int, status: str, message: str,
    progress: float | None = None,
) -> None:
    """Update the job's status/message/progress. When `progress` is None it is
    derived from the stage's position in the pipeline (stage-step progress),
    and the message is suffixed with "(step N of 6)" so the bar is legible."""
    if progress is None:
        progress = _stage_progress(status)
        if status in _STAGE_STATUSES:
            step = _STAGE_STATUSES.index(status) + 1
            message = f"{message} (step {step} of {len(_STAGE_STATUSES)})"
    conn.execute(
        "UPDATE jobs SET status = ?, message = ?, stage_progress = ?, "
        "updated_at = datetime('now') WHERE id = ?",
        (status, message, progress, job_id),
    )
    conn.commit()


# ---------- Checkpointing ----------
#
# Each stage's output is a checkpoint. On failure only the FAILED stage's
# partial writes are rolled back; completed stages are kept so a retry resumes
# without re-running them (REQ-020). This matters most for `validating` -
# re-running it would re-spend PlantNet daily quota.
#
# Stage completion is derived from data presence - no extra column. A stage is
# "done" when its output rows exist for the run.

_MENTION_SCOPED = (  # tables whose rows hang off mentions.run_id
    ("placements", "mention_id IN (SELECT id FROM mentions WHERE run_id = ?)"),
    ("candidates", "mention_id IN (SELECT id FROM mentions WHERE run_id = ?)"),
    ("plantnet_candidates", "mention_id IN (SELECT id FROM mentions WHERE run_id = ?)"),
    ("plantnet_queue", "mention_id IN (SELECT id FROM mentions WHERE run_id = ?)"),
)


def _count(conn: sqlite3.Connection, sql: str, run_id: int) -> int:
    return conn.execute(sql, (run_id,)).fetchone()[0]


def _stage_done(conn: sqlite3.Connection, run_id: int, stage: str) -> bool:
    """True when `stage`'s output already exists for the run."""
    if stage == "transcribing":
        row = conn.execute(
            "SELECT transcript_json FROM runs WHERE id = ?", (run_id,)
        ).fetchone()
        return bool(row and row[0])
    if stage == "parsing":
        return _count(conn, "SELECT count(*) FROM mentions WHERE run_id = ?", run_id) > 0
    if stage == "validating":
        return _count(
            conn,
            "SELECT count(*) FROM plantnet_candidates "
            "WHERE mention_id IN (SELECT id FROM mentions WHERE run_id = ?)",
            run_id,
        ) > 0
    if stage == "resolving":
        return _count(
            conn,
            "SELECT count(*) FROM candidates "
            "WHERE mention_id IN (SELECT id FROM mentions WHERE run_id = ?)",
            run_id,
        ) > 0
    if stage == "locating":
        return _count(
            conn,
            "SELECT count(*) FROM placements "
            "WHERE mention_id IN (SELECT id FROM mentions WHERE run_id = ?)",
            run_id,
        ) > 0
    if stage == "writing":
        return _count(
            conn, "SELECT count(*) FROM plant_observations WHERE run_id = ?", run_id
        ) > 0
    return False


def _rollback_stage(conn: sqlite3.Connection, run_id: int, stage: str) -> None:
    """Delete only the failed stage's writes, so completed stages survive for a
    retry. FK-safe within each stage."""
    if stage == "transcribing":
        conn.execute("UPDATE runs SET transcript_json = NULL WHERE id = ?", (run_id,))
    elif stage == "parsing":
        # parse rows feed everything downstream - clear the lot under mentions.
        for table, col in _MENTION_SCOPED:
            conn.execute(f"DELETE FROM {table} WHERE {col}", (run_id,))
        conn.execute("DELETE FROM plant_observations WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM discourse_clusters WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM location_events WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM mentions WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM location_segments WHERE run_id = ?", (run_id,))
    elif stage == "validating":
        conn.execute(
            "DELETE FROM plantnet_candidates "
            "WHERE mention_id IN (SELECT id FROM mentions WHERE run_id = ?)",
            (run_id,),
        )
        conn.execute(
            "DELETE FROM plantnet_queue "
            "WHERE mention_id IN (SELECT id FROM mentions WHERE run_id = ?)",
            (run_id,),
        )
    elif stage == "resolving":
        conn.execute(
            "DELETE FROM candidates "
            "WHERE mention_id IN (SELECT id FROM mentions WHERE run_id = ?)",
            (run_id,),
        )
        conn.execute("DELETE FROM discourse_clusters WHERE run_id = ?", (run_id,))
        conn.execute(
            "UPDATE mentions SET reconsider_raw = NULL WHERE run_id = ?", (run_id,)
        )
    elif stage == "locating":
        conn.execute(
            "DELETE FROM placements "
            "WHERE mention_id IN (SELECT id FROM mentions WHERE run_id = ?)",
            (run_id,),
        )
    elif stage == "writing":
        conn.execute(
            "UPDATE placements SET observation_id = NULL "
            "WHERE observation_id IN (SELECT id FROM plant_observations WHERE run_id = ?)",
            (run_id,),
        )
        conn.execute("DELETE FROM plant_observations WHERE run_id = ?", (run_id,))
    conn.commit()


def _ensure_run(conn: sqlite3.Connection, job: sqlite3.Row, video_id: int) -> int:
    """Return the job's run_id, creating the `runs` row if the job has none."""
    if job["run_id"] is not None:
        conn.execute(
            "UPDATE runs SET status = 'in_progress', started_at = datetime('now') "
            "WHERE id = ?",
            (job["run_id"],),
        )
        return job["run_id"]
    cur = conn.execute(
        "INSERT INTO runs(video_id, mode, status, started_at) "
        "VALUES (?, ?, 'in_progress', datetime('now'))",
        (video_id, job["mode"] or "add_or_update"),
    )
    run_id = cur.lastrowid
    conn.execute("UPDATE jobs SET run_id = ? WHERE id = ?", (run_id, job["id"]))
    conn.commit()
    return run_id


def run_ingest(conn: sqlite3.Connection, job_id: int, settings: Settings) -> dict:
    """Run the full ingest pipeline for an ingest job. Returns a summary dict.

    Raises on stage failure after rolling back and marking the run/job failed.
    """
    job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job is None:
        raise ValueError(f"no job {job_id}")
    if job["job_type"] != "ingest":
        raise ValueError(f"job {job_id} is {job['job_type']}, not ingest")

    # Hashing, the videos row, and the run row happen before the per-stage
    # try/except. A failure here (e.g. a missing video file) leaves no run to
    # roll back, but the job must still be marked failed - otherwise the
    # worker re-picks the still-queued job and spins.
    try:
        video_path = Path(job["video_path"])
        sha = hash_stage.sha256_file(video_path)
        row = conn.execute(
            "SELECT id FROM videos WHERE sha256 = ?", (sha,)
        ).fetchone()
        if row:
            video_id = row[0]
        else:
            cur = conn.execute(
                "INSERT INTO videos(sha256, filename, imported_at) "
                "VALUES (?, ?, datetime('now'))",
                (sha, video_path.name),
            )
            video_id = cur.lastrowid
        conn.commit()
        run_id = _ensure_run(conn, job, video_id)
    except Exception as e:
        conn.execute(
            "UPDATE jobs SET status = 'failed', error = ?, "
            "message = ?, updated_at = datetime('now') WHERE id = ?",
            (f"setup: {e}", "Failed before transcribe", job_id),
        )
        conn.commit()
        raise
    frames_dir = Path(settings.output_dir).parent / "data" / "frames" / str(run_id)
    resolve_out = frames_dir / "resolve"

    current_stage = "transcribing"
    try:
        # 1. transcribe - skip if a transcript is already checkpointed.
        current_stage = "transcribing"
        if _stage_done(conn, run_id, "transcribing"):
            transcript = _load_json(conn, run_id)
        else:
            _set_status(conn, job_id, "transcribing", _STAGES[0][1])
            transcript = transcribe(video_path, settings.whisper_model)
            conn.execute(
                "UPDATE runs SET transcript_json = ? WHERE id = ?",
                (_json(transcript), run_id),
            )
            conn.commit()

        # 2. parse
        current_stage = "parsing"
        if not _stage_done(conn, run_id, "parsing"):
            _set_status(conn, job_id, "parsing", _STAGES[1][1])
            parse_and_persist(conn, run_id, transcript,
                              settings.llm_model, settings.llm_base_url)
            conn.commit()

        # 3. locate - VLM bbox per mention, written to placements. Runs before
        # validate so PlantNet can identify the bbox crop (T-09b).
        current_stage = "locating"
        if not _stage_done(conn, run_id, "locating"):
            _set_status(conn, job_id, "locating", _STAGES[2][1])
            run_locate(conn, run_id, video_path, settings.vlm_base_url,
                       settings.vlm_model, frames_dir / "locate")
            conn.commit()

        # 4. validate - PlantNet identifies the per-mention bbox crop (from the
        # locate stage), written to plantnet_candidates. The resolve stage reads
        # that table back.
        current_stage = "validating"
        from garden_inventory.settings_store import get_plantnet_api_key
        plantnet_api_key = get_plantnet_api_key(conn)
        if plantnet_api_key and not _stage_done(conn, run_id, "validating"):
            _set_status(conn, job_id, "validating", _STAGES[3][1])
            run_plantnet(conn, run_id, video_path, plantnet_api_key,
                         settings.plantnet_daily_limit, frames_dir / "plantnet")
            conn.commit()

        # 5. resolve
        current_stage = "resolving"
        if not _stage_done(conn, run_id, "resolving"):
            _set_status(conn, job_id, "resolving", _STAGES[4][1])
            resolve_and_persist(conn, run_id, resolve_out,
                                settings.llm_model, settings.llm_base_url)
            conn.commit()

        # 6. write_inventory
        current_stage = "writing"
        if not _stage_done(conn, run_id, "writing"):
            _set_status(conn, job_id, "writing", _STAGES[5][1])
            write_inventory(conn, run_id)
        # The run must be 'live' before recompute_inventory - it rebuilds
        # inventory_state from live runs only.
        conn.execute(
            "UPDATE runs SET status = 'live', completed_at = datetime('now') "
            "WHERE id = ?",
            (run_id,),
        )
        location_ids = [
            r[0] for r in conn.execute(
                "SELECT DISTINCT location_id FROM plant_observations "
                "WHERE run_id = ? AND location_id IS NOT NULL",
                (run_id,),
            ).fetchall()
        ]
        recompute_inventory(conn, location_ids,
                            settings.not_visible_days, settings.possibly_gone_days)
        _enrich_taxonomy(conn)
        _set_status(conn, job_id, "done", "Ingest complete", progress=1.0)
        conn.execute(
            "UPDATE jobs SET completed_at = datetime('now') WHERE id = ?", (job_id,)
        )
        conn.commit()

    except Exception as e:
        # Roll back only the failed stage - completed stages stay checkpointed
        # so a retry resumes from here (REQ-020).
        _rollback_stage(conn, run_id, current_stage)
        conn.execute("UPDATE runs SET status = 'failed' WHERE id = ?", (run_id,))
        conn.execute(
            "UPDATE jobs SET status = 'failed', error = ?, "
            "message = ?, updated_at = datetime('now') WHERE id = ?",
            (f"{current_stage}: {e}", f"Failed at {current_stage}", job_id),
        )
        conn.commit()
        raise

    return {"run_id": run_id, "video_id": video_id}


def rerun_resolve(
    conn: sqlite3.Connection, run_id: int, settings: Settings
) -> dict:
    """Re-run only the resolve + write_inventory stages of an existing run.

    The transcribe / parse / locate / validate outputs are kept - this reuses
    the run's stored mentions, placements, plantnet_candidates, and lookup
    cache. Use it to apply a resolver-only change (e.g. a new candidate field)
    without a full re-ingest: no GPU transcription, no LLM parse, no VLM, no
    PlantNet API calls.

    WARNING: this overwrites `candidates` and `plant_observations` for the run.
    Any manual editor edits (pick-candidate, re-attribute, observation edits)
    on this run are lost. Intended for a run with no manual edits.

    Returns a summary dict.
    """
    run = conn.execute("SELECT id FROM runs WHERE id = ?", (run_id,)).fetchone()
    if run is None:
        raise ValueError(f"no run {run_id}")
    if not _stage_done(conn, run_id, "parsing"):
        raise ValueError(f"run {run_id} has no parsed mentions to re-resolve")

    frames_dir = Path(settings.output_dir).parent / "data" / "frames" / str(run_id)
    resolve_out = frames_dir / "resolve"

    # Clear the resolve + write outputs, then rebuild them. _rollback_stage
    # holds the per-stage delete logic, but it was written for the ingest
    # retry path - on a COMPLETED run `plantnet_candidates.observation_id` is
    # back-filled and would block the plant_observations delete with a FK
    # error, so null it (and the placement link) explicitly first.
    conn.execute(
        "UPDATE plantnet_candidates SET observation_id = NULL "
        "WHERE observation_id IN "
        "(SELECT id FROM plant_observations WHERE run_id = ?)",
        (run_id,),
    )
    _rollback_stage(conn, run_id, "writing")
    _rollback_stage(conn, run_id, "resolving")
    conn.commit()

    resolve_and_persist(conn, run_id, resolve_out,
                        settings.llm_model, settings.llm_base_url)
    conn.commit()
    write_inventory(conn, run_id)
    conn.execute(
        "UPDATE runs SET status = 'live', completed_at = datetime('now') "
        "WHERE id = ?",
        (run_id,),
    )
    location_ids = [
        r[0] for r in conn.execute(
            "SELECT DISTINCT location_id FROM plant_observations "
            "WHERE run_id = ? AND location_id IS NOT NULL",
            (run_id,),
        ).fetchall()
    ]
    recompute_inventory(conn, location_ids,
                        settings.not_visible_days, settings.possibly_gone_days)
    _enrich_taxonomy(conn)
    conn.commit()
    return {"run_id": run_id, "locations": len(location_ids)}


def _enrich_taxonomy(conn) -> None:
    """Fill family, native_regions, and IUCN status on plants missing them.

    Network-bound (GBIF + POWO) but fully cached, so a re-run is free. A
    network failure must not fail the ingest - the metrics just stay partial
    (REQ-012, REQ-042).
    """
    from garden_inventory.taxonomy import enrich_all

    try:
        enrich_all(conn)
    except Exception:
        pass


def _json(obj) -> str:
    import json
    return json.dumps(obj)


def _load_json(conn: sqlite3.Connection, run_id: int) -> dict:
    """Read the checkpointed transcript back from `runs.transcript_json`."""
    import json
    row = conn.execute(
        "SELECT transcript_json FROM runs WHERE id = ?", (run_id,)
    ).fetchone()
    return json.loads(row[0])

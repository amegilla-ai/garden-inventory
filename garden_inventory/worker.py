"""Background worker (REQ-020).

A single worker drains the `jobs` queue sequentially. Started in-process by
`garden serve` (T-15) or standalone via `garden worker`. The DGX Spark cannot
parallelise ingests anyway - LLM, VLM, and whisper all compete for the GPU - so
one worker keeps the design small.

  - `recover_crashed_jobs` - on startup, any job left mid-stage by a crash is
    marked failed (its run keeps its checkpointed stages for retry).
  - `process_next_job` - claim and run the oldest queued job.
  - `retry_job` - re-queue a failed job; the orchestrator's checkpointing
    skips the stages that already completed on the same run.
  - `worker_loop` - the async poll loop for `garden serve` / `garden worker`.
"""

from __future__ import annotations

import asyncio
import sqlite3

from garden_inventory.config import Settings, get_settings
from garden_inventory.db import connect
from garden_inventory.stages.orchestrator import run_ingest

# Statuses a job is in while a stage is running - if the worker finds one of
# these at startup, the previous worker died mid-job.
_IN_FLIGHT = (
    "transcribing", "parsing", "validating", "resolving", "locating", "writing",
    "rendering", "compiling",
)


def recover_crashed_jobs(conn: sqlite3.Connection) -> int:
    """Mark any job left in an in-flight status as failed (REQ-020 crash
    recovery). Returns the number recovered. The run's checkpointed stages are
    left intact so a retry resumes from where the crash hit."""
    placeholders = ",".join("?" * len(_IN_FLIGHT))
    in_flight = conn.execute(
        f"SELECT id, status FROM jobs WHERE status IN ({placeholders})",
        _IN_FLIGHT,
    ).fetchall()
    for job in in_flight:
        conn.execute(
            "UPDATE jobs SET status = 'failed', "
            "error = ?, message = 'worker restarted mid-stage', "
            "updated_at = datetime('now') WHERE id = ?",
            (f"{job['status']}: worker restarted mid-stage", job["id"]),
        )
        # The run is no longer in progress; mark it failed too.
        conn.execute(
            "UPDATE runs SET status = 'failed' WHERE id = "
            "(SELECT run_id FROM jobs WHERE id = ?) AND status = 'in_progress'",
            (job["id"],),
        )
    conn.commit()
    return len(in_flight)


def pick_next_queued_job(conn: sqlite3.Connection) -> int | None:
    """The id of the oldest queued job, or None if the queue is empty."""
    row = conn.execute(
        "SELECT id FROM jobs WHERE status = 'queued' "
        "ORDER BY created_at, id LIMIT 1"
    ).fetchone()
    return row[0] if row else None


def process_job(conn: sqlite3.Connection, job_id: int, settings: Settings) -> None:
    """Dispatch one job by type. Ingest runs the full pipeline; render/compile
    land in Phase 3. The orchestrator marks the job done or failed itself."""
    job = conn.execute(
        "SELECT job_type FROM jobs WHERE id = ?", (job_id,)
    ).fetchone()
    if job is None:
        return
    if job["job_type"] == "ingest":
        try:
            run_ingest(conn, job_id, settings)
        except Exception:
            # run_ingest already marked the job + run failed and rolled back
            # the failed stage. Swallow so the loop keeps draining the queue.
            pass
    # render / compile dispatch: Phase 3 (T-31).


def process_next_job(conn: sqlite3.Connection, settings: Settings) -> bool:
    """Run the next queued job if there is one. Returns True if a job ran."""
    job_id = pick_next_queued_job(conn)
    if job_id is None:
        return False
    process_job(conn, job_id, settings)
    return True


def retry_job(conn: sqlite3.Connection, failed_job_id: int) -> int:
    """Re-queue a failed job: create a new `jobs` row on the SAME `run_id`.

    The orchestrator's checkpointing (stage_done checks) skips stages that
    already completed on that run, so the retry resumes from the failed stage
    without re-running transcribe / parse / PlantNet (REQ-020). Returns the new
    job id.
    """
    old = conn.execute(
        "SELECT run_id, video_path, job_type, mode, render_opts, compile_opts "
        "FROM jobs WHERE id = ?",
        (failed_job_id,),
    ).fetchone()
    if old is None:
        raise ValueError(f"no job {failed_job_id}")
    cur = conn.execute(
        "INSERT INTO jobs(run_id, video_path, job_type, mode, render_opts, "
        "compile_opts, status, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, 'queued', datetime('now'))",
        (old["run_id"], old["video_path"], old["job_type"], old["mode"],
         old["render_opts"], old["compile_opts"]),
    )
    conn.commit()
    return cur.lastrowid


async def worker_loop(
    settings: Settings | None = None, poll_seconds: float = 2.0
) -> None:
    """Poll the job queue forever. Recovers crashed jobs once at startup, then
    runs queued jobs one at a time. Cancellation (asyncio) stops it cleanly."""
    settings = settings or get_settings()
    conn = connect(settings.db_path)
    try:
        recover_crashed_jobs(conn)
        while True:
            ran = process_next_job(conn, settings)
            # Always yield: sleep when idle, but even after running a job give
            # the event loop a turn so a stuck-queued job cannot spin the loop
            # synchronously and starve HTTP handlers (see journal 2026-05-15).
            await asyncio.sleep(poll_seconds if not ran else 0)
    finally:
        conn.close()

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
import threading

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


def process_next_job(settings: Settings) -> bool:
    """Run the next queued job if there is one. Returns True if a job ran.

    Opens its own DB connection rather than sharing one - `worker_loop` runs
    this in a background thread (so the ingest pipeline does not block the web
    server's event loop), and a SQLite connection must not be shared across
    threads.
    """
    conn = connect(settings.db_path)
    try:
        job_id = pick_next_queued_job(conn)
        if job_id is None:
            return False
        process_job(conn, job_id, settings)
        return True
    finally:
        conn.close()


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


def run_worker(
    stop: threading.Event, settings: Settings, poll_seconds: float = 2.0
) -> None:
    """The worker poll loop - runs on a dedicated thread, blocking.

    Recovers crashed jobs once, then drains the queue until `stop` is set.
    `stop` is checked between jobs: an idle worker exits within `poll_seconds`,
    and an in-progress ingest finishes before the loop sees the flag and exits
    (the pipeline itself is not interruptible mid-stage - that is intentional,
    a half-written run would need crash recovery).
    """
    conn = connect(settings.db_path)
    try:
        recover_crashed_jobs(conn)
    finally:
        conn.close()

    while not stop.is_set():
        ran = process_next_job(settings)
        # Interruptible wait: stop.wait() returns at once when stop is set, so
        # an idle worker shuts down promptly instead of sleeping out the poll.
        if not ran:
            stop.wait(poll_seconds)


async def worker_loop(
    settings: Settings | None = None, poll_seconds: float = 2.0
) -> None:
    """Async entry point for the worker (used by `garden serve` and
    `garden worker`).

    The poll loop runs on a dedicated daemon thread, not in the asyncio event
    loop - the ingest pipeline is minutes of blocking work (whisper, LLM, VLM,
    PlantNet) and would otherwise freeze the web server (journal 2026-05-17).

    On cancellation (Ctrl-C / shutdown) this sets the thread's stop event and
    waits for it: an idle worker stops in ~`poll_seconds`, an in-progress
    ingest finishes first. The thread is a daemon, so even a wedged worker
    cannot block interpreter exit - the process can always terminate.
    """
    settings = settings or get_settings()
    stop = threading.Event()
    thread = threading.Thread(
        target=run_worker, args=(stop, settings, poll_seconds),
        name="garden-worker", daemon=True,
    )
    thread.start()
    try:
        # Idle until cancelled; the worker runs on its own thread.
        while thread.is_alive():
            await asyncio.sleep(poll_seconds)
    finally:
        stop.set()
        # Join off the event loop so shutdown itself does not block it.
        await asyncio.to_thread(thread.join)

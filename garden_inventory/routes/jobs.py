"""Upload + ingest job routes (REQ-001, REQ-006, REQ-020).

Flow: GET /upload (form) -> POST /upload (hash the file, run the PlantNet
pre-flight estimate, show a confirmation page) -> POST /jobs (create the
queued ingest job, redirect to its detail page).

The pre-flight estimate is a rough figure shown before queueing: the video
has not been parsed yet, so PlantNet calls are estimated from video duration
times a plants-per-minute heuristic, not from real mentions (REQ-006).

T-18 adds the job list, the job detail page with its live SSE progress
stream and post-ingest attention panel, plus retry and cancel (REQ-020).
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse

from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.server import render
from garden_inventory.stages.hash import sha256_file
from garden_inventory.stages.validate import quota_remaining
from garden_inventory.worker import retry_job

# A job in one of these statuses has finished; the SSE stream stops after it.
_TERMINAL = {"done", "failed"}

router = APIRouter()

# Pre-flight heuristic: a garden walkthrough names roughly this many plants per
# minute, and the validate stage makes one PlantNet call per timestamped
# mention. This is an upload-time estimate only - the real count comes from the
# parse stage. Not an env knob; it tunes a UI figure, not pipeline behaviour.
PLANTS_PER_MINUTE = 4.0

_VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi"}


def _video_duration_s(path: Path) -> float | None:
    """Video duration in seconds via ffprobe, or None if it cannot be read."""
    try:
        out = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True, text=True, timeout=30, check=True,
        )
        return float(out.stdout.strip())
    except (subprocess.SubprocessError, ValueError):
        return None


def _estimate_plantnet_calls(duration_s: float | None) -> int:
    """Rough PlantNet-call estimate from duration and the plants/minute heuristic."""
    if not duration_s:
        return 0
    return round(duration_s / 60.0 * PLANTS_PER_MINUTE)


def _ingested_video_paths(conn) -> set[str]:
    """Video paths already referenced by an ingest job (any status)."""
    rows = conn.execute(
        "SELECT DISTINCT video_path FROM jobs "
        "WHERE job_type = 'ingest' AND video_path IS NOT NULL"
    ).fetchall()
    return {r[0] for r in rows}


@router.get("/upload", response_class=HTMLResponse, name="upload_form")
def upload_form(request: Request) -> HTMLResponse:
    """Upload form: tab 1 device upload, tab 2 pick from the videos folder."""
    settings = get_settings()
    videos_dir = Path(settings.videos_dir)
    conn = connect(settings.db_path)
    try:
        ingested = _ingested_video_paths(conn)
    finally:
        conn.close()

    folder_files = []
    if videos_dir.is_dir():
        for p in sorted(videos_dir.iterdir()):
            if p.suffix.lower() in _VIDEO_SUFFIXES:
                resolved = str(p.resolve())
                folder_files.append(
                    {"path": resolved, "name": p.name,
                     "ingested": resolved in ingested}
                )
    return render(request, "upload.html", folder_files=folder_files)


@router.post("/upload", response_class=HTMLResponse, name="upload_submit")
async def upload_submit(
    request: Request,
    source: str = Form(...),
    file: UploadFile | None = None,
    existing_path: str = Form(""),
) -> HTMLResponse:
    """Hash the chosen video, run the pre-flight estimate, show confirmation.

    `source` is "device" (multipart upload) or "folder" (a path already in
    VIDEOS_DIR). Uploaded files are stored at videos/<sha256><ext>; the sha256
    dedups re-uploads of the same content.
    """
    settings = get_settings()
    videos_dir = Path(settings.videos_dir)
    videos_dir.mkdir(parents=True, exist_ok=True)

    if source == "folder":
        video_path = Path(existing_path).resolve()
        if not video_path.is_file():
            return render(
                request, "upload.html", folder_files=[],
                error=f"File not found: {existing_path}",
            )
        sha = sha256_file(video_path)
    else:
        if file is None or not file.filename:
            return render(
                request, "upload.html", folder_files=[],
                error="No file was uploaded.",
            )
        suffix = Path(file.filename).suffix.lower() or ".mp4"
        tmp = videos_dir / f".upload-{file.filename}"
        with open(tmp, "wb") as out:
            shutil.copyfileobj(file.file, out)
        sha = sha256_file(tmp)
        video_path = videos_dir / f"{sha}{suffix}"
        if video_path.exists():
            tmp.unlink()  # identical content already stored
        else:
            tmp.rename(video_path)

    duration_s = _video_duration_s(video_path)
    estimated_calls = _estimate_plantnet_calls(duration_s)

    conn = connect(settings.db_path)
    try:
        remaining = quota_remaining(conn, settings.plantnet_daily_limit)
        # Has this exact video already been ingested? Re-ingesting the same
        # file double-counts its plants - warn before a second ingest.
        prior = conn.execute(
            "SELECT r.id FROM runs r JOIN videos v ON v.id = r.video_id "
            "WHERE v.sha256 = ? AND r.status = 'live' ORDER BY r.id LIMIT 1",
            (sha,),
        ).fetchone()
        already_run = prior["id"] if prior else None
    finally:
        conn.close()

    return render(
        request, "upload_confirm.html",
        video_path=str(video_path),
        sha=sha,
        duration_s=duration_s,
        estimated_calls=estimated_calls,
        quota_remaining=remaining,
        over_budget=estimated_calls > remaining,
        already_run=already_run,
    )


@router.post("/jobs", name="create_job")
async def create_job(
    video_path: str = Form(...),
    mode: str = Form("add_or_update"),
) -> RedirectResponse:
    """Create a queued ingest job and redirect to its detail page."""
    settings = get_settings()
    conn = connect(settings.db_path)
    try:
        cur = conn.execute(
            "INSERT INTO jobs(job_type, video_path, mode, status, created_at) "
            "VALUES ('ingest', ?, ?, 'queued', datetime('now'))",
            (str(Path(video_path).resolve()), mode),
        )
        conn.commit()
        job_id = cur.lastrowid
    finally:
        conn.close()
    return RedirectResponse(url=f"/jobs/{job_id}", status_code=303)


# --- T-18: job list, detail, SSE, retry, cancel (REQ-020) ---


def _attention_counts(conn, run_id: int) -> dict[str, int]:
    """The post-ingest attention counters for one run.

    - segments: location_segments on this run with no named location yet
    - needs_review / needs_id: observations the resolver routed to a queue

    There is no count-conflict counter: under latest-run-wins (REQ-011) a
    differing count is not a conflict, so `count_conflicts` is never written.
    """
    def scalar(sql: str) -> int:
        return conn.execute(sql, (run_id,)).fetchone()[0]

    return {
        "segments": scalar(
            "SELECT COUNT(*) FROM location_segments "
            "WHERE run_id = ? AND location_id IS NULL"
        ),
        "needs_review": scalar(
            "SELECT COUNT(*) FROM plant_observations "
            "WHERE run_id = ? AND status = 'needs_review'"
        ),
        "needs_id": scalar(
            "SELECT COUNT(*) FROM plant_observations "
            "WHERE run_id = ? AND status = 'needs_id'"
        ),
    }


def _run_zones(conn, run_id: int | None) -> list[dict]:
    """The named zones a run touched - id + name, for the job label (T-57).

    Empty for a run with no resolved named segments (e.g. still in progress).
    """
    if run_id is None:
        return []
    return [
        {"id": r["id"], "name": r["name"]}
        for r in conn.execute(
            "SELECT DISTINCT l.id, l.name FROM location_segments s "
            "JOIN locations l ON l.id = s.location_id "
            "WHERE s.run_id = ? ORDER BY l.name",
            (run_id,),
        ).fetchall()
    ]


@router.get("/jobs", response_class=HTMLResponse, name="job_list")
def job_list(request: Request) -> HTMLResponse:
    """All jobs, newest first, with status badges and the zones each covered."""
    conn = connect(get_settings().db_path)
    try:
        rows = conn.execute(
            "SELECT id, job_type, status, message, video_path, run_id, "
            "created_at FROM jobs ORDER BY created_at DESC, id DESC"
        ).fetchall()
        jobs = [
            {**dict(r), "zones": _run_zones(conn, r["run_id"])} for r in rows
        ]
    finally:
        conn.close()
    return render(request, "job_list.html", jobs=jobs)


@router.get("/jobs/{job_id}", response_class=HTMLResponse, name="job_detail")
def job_detail(request: Request, job_id: int) -> HTMLResponse:
    """Job progress; for a done ingest job, the attention panel and CTAs."""
    conn = connect(get_settings().db_path)
    try:
        job = conn.execute(
            "SELECT id, job_type, status, message, stage_progress, error, "
            "run_id, video_path, mode, created_at, completed_at "
            "FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail=f"no job {job_id}")
        attention = None
        if job["job_type"] == "ingest" and job["status"] == "done" and job["run_id"]:
            attention = _attention_counts(conn, job["run_id"])
        zones = _run_zones(conn, job["run_id"])
    finally:
        conn.close()
    return render(
        request, "job_detail.html",
        job=job, attention=attention, zones=zones,
        attention_total=sum(attention.values()) if attention else 0,
    )


@router.get("/runs/{run_id}/transcript", response_class=HTMLResponse,
            name="run_transcript")
def run_transcript(request: Request, run_id: int) -> HTMLResponse:
    """Read-only view of a run's transcript (T-47, REQ-046).

    Renders the timestamped segments from `runs.transcript_json` (the
    whisper-timestamped output). The transcript is a locked audit field
    (REQ-013) - this page never edits it. A run that has no transcript yet
    (a failed or early-stage job) renders an explanatory message.
    """
    conn = connect(get_settings().db_path)
    try:
        run = conn.execute(
            "SELECT id, transcript_json FROM runs WHERE id = ?", (run_id,)
        ).fetchone()
        if run is None:
            raise HTTPException(status_code=404, detail=f"no run {run_id}")
        segments = []
        if run["transcript_json"]:
            data = json.loads(run["transcript_json"])
            segments = data.get("segments", []) if isinstance(data, dict) else []
    finally:
        conn.close()
    return render(
        request, "transcript.html", run_id=run_id, segments=segments,
    )


@router.get("/jobs/{job_id}/events", name="job_events")
async def job_events(job_id: int) -> StreamingResponse:
    """Server-sent events: one message per status change until the job ends.

    The worker writes status / message / stage_progress to the `jobs` row as
    it runs; this stream polls that row and forwards each change. The browser
    reloads the page when it sees a terminal status.
    """

    async def event_stream():
        last = None
        while True:
            conn = connect(get_settings().db_path)
            try:
                row = conn.execute(
                    "SELECT status, message, stage_progress FROM jobs "
                    "WHERE id = ?",
                    (job_id,),
                ).fetchone()
            finally:
                conn.close()
            if row is None:
                return
            payload = {
                "status": row["status"],
                "message": row["message"],
                "progress": row["stage_progress"],
            }
            if payload != last:
                yield f"data: {json.dumps(payload)}\n\n"
                last = payload
            if row["status"] in _TERMINAL:
                return
            await asyncio.sleep(1.0)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.post("/jobs/{job_id}/retry", name="job_retry")
async def job_retry(job_id: int) -> RedirectResponse:
    """Re-queue a failed job on the same run; redirect to the new job."""
    conn = connect(get_settings().db_path)
    try:
        job = conn.execute(
            "SELECT status FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail=f"no job {job_id}")
        if job["status"] != "failed":
            raise HTTPException(
                status_code=409, detail="only a failed job can be retried"
            )
        new_id = retry_job(conn, job_id)
        conn.commit()
    finally:
        conn.close()
    return RedirectResponse(url=f"/jobs/{new_id}", status_code=303)


@router.post("/jobs/{job_id}/cancel", name="job_cancel")
async def job_cancel(job_id: int) -> RedirectResponse:
    """Remove a still-queued job from the queue. Only queued jobs can cancel -
    a job already running is left for the worker to finish or fail."""
    conn = connect(get_settings().db_path)
    try:
        job = conn.execute(
            "SELECT status FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail=f"no job {job_id}")
        if job["status"] != "queued":
            raise HTTPException(
                status_code=409, detail="only a queued job can be cancelled"
            )
        conn.execute(
            "UPDATE jobs SET status = 'failed', message = 'cancelled', "
            "updated_at = datetime('now') WHERE id = ?",
            (job_id,),
        )
        conn.commit()
    finally:
        conn.close()
    return RedirectResponse(url="/jobs", status_code=303)

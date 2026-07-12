"""FastAPI app factory (REQ-001, REQ-012, REQ-020).

`create_app()` builds the app and runs the background worker in-process: the
worker loop is launched as an asyncio task on startup and cancelled on
shutdown via the lifespan handler. uvicorn turns SIGTERM into lifespan
shutdown, so a `garden serve` process stops the worker cleanly.

T-16 adds the web scaffolding: Jinja2 templates, a static dir, a base layout
with the top-nav counters, and the dashboard route. Editor and job routes are
added from T-17 onward in `routes/`.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.nav import nav_counts, nav_strip_frames
from garden_inventory.story_md import render as render_story_md
from garden_inventory.worker import worker_loop

_PKG_DIR = Path(__file__).parent
_TEMPLATES = Jinja2Templates(directory=str(_PKG_DIR / "templates"))
_TEMPLATES.env.filters["story_md"] = render_story_md


def _asset_version() -> int:
    """style.css mtime, appended to its URL as a cache-buster so an edited
    stylesheet is re-fetched without a manual hard-refresh."""
    try:
        return int((_PKG_DIR / "static" / "style.css").stat().st_mtime)
    except OSError:
        return 0


@contextlib.asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Start the worker task; cancel and await it on shutdown.

    `worker_loop` runs the worker on a daemon thread and, when cancelled,
    sets its stop event and joins it. An idle worker exits in ~2s; if an
    ingest is in progress shutdown waits for it to finish (the pipeline is
    not interruptible mid-stage). The worker thread is a daemon, so the
    process can still exit even if the join is slow.
    """
    # Load .env so bootstrap_from_env can see PLANTNET_API_KEY / GARDEN_AREA_SQM
    # on a fresh install. `garden serve` is not launched through a shell that
    # exports the .env, so without this the bootstrap below seeds nothing.
    from dotenv import load_dotenv
    load_dotenv(_PKG_DIR.parent / ".env")

    # One-shot: seed app_settings rows from any legacy env vars on first run
    # after migration 0009 (T-63 / REQ-051). After this, /settings is the only
    # path that writes them.
    from garden_inventory.settings_store import bootstrap_from_env
    conn = connect(get_settings().db_path)
    try:
        bootstrap_from_env(conn)
    finally:
        conn.close()

    task = asyncio.create_task(worker_loop())
    app.state.worker_task = task
    try:
        yield
    finally:
        print("Shutting down - stopping the worker "
              "(waits for an in-progress ingest to finish)...", flush=True)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def render(request: Request, template: str, **context) -> HTMLResponse:
    """Render a template with the top-nav counters injected (REQ-020).

    Every page needs `nav` for the top-nav badges; computing it here keeps
    route handlers from each re-querying the counters.
    """
    settings = get_settings()
    cache_root = Path(settings.output_dir).parent / "data" / "frames"
    conn = connect(settings.db_path)
    try:
        nav = nav_counts(conn, settings.plantnet_daily_limit)
        strip = nav_strip_frames(conn, cache_root)
    finally:
        conn.close()
    return _TEMPLATES.TemplateResponse(
        request, template,
        {"nav": nav, "nav_strip": strip,
         "asset_version": _asset_version(), **context},
    )


def create_app() -> FastAPI:
    """Build the FastAPI app with the worker lifecycle and web scaffolding."""
    app = FastAPI(title="garden-inventory", lifespan=_lifespan)
    app.mount(
        "/static",
        StaticFiles(directory=str(_PKG_DIR / "static")),
        name="static",
    )

    # Imported here, not at module top: the route modules import `render` from
    # this module, so importing them at top level would be circular.
    from garden_inventory.routes import dashboard as dashboard_routes
    from garden_inventory.routes import diversity as diversity_routes
    from garden_inventory.routes import jobs as jobs_routes
    from garden_inventory.routes import locations_plants as locations_plants_routes
    from garden_inventory.routes import manual_add as manual_add_routes
    from garden_inventory.routes import observation_photos as observation_photos_routes
    from garden_inventory.routes import review as review_routes
    from garden_inventory.routes import scorecard as scorecard_routes
    from garden_inventory.routes import segments as segments_routes
    from garden_inventory.routes import report as report_routes
    from garden_inventory.routes import settings as settings_routes

    app.include_router(dashboard_routes.router)
    app.include_router(scorecard_routes.router)
    app.include_router(diversity_routes.router)
    app.include_router(jobs_routes.router)
    app.include_router(locations_plants_routes.router)
    app.include_router(segments_routes.router)
    app.include_router(review_routes.router)
    app.include_router(manual_add_routes.router)
    app.include_router(observation_photos_routes.router)
    app.include_router(report_routes.router)
    app.include_router(settings_routes.router)

    @app.get("/healthz")
    def healthz() -> dict:
        """DB connection status (REQ-020). 200 with ok=True when the DB opens."""
        settings = get_settings()
        try:
            conn = connect(settings.db_path)
            conn.execute("SELECT 1")
            conn.close()
            return {"ok": True, "db": settings.db_path}
        except Exception as e:  # noqa: BLE001 - report any DB failure as not-ok
            return {"ok": False, "error": str(e)}

    return app

"""garden CLI entry points (REQ-001).

`garden ingest` runs the full ingest pipeline synchronously - the scripting /
power-user path. `garden serve` / `garden worker` start the background worker
(T-15). `init-db` creates or migrates the database.
"""

from pathlib import Path

import click


@click.group()
def cli() -> None:
    """garden-inventory command line."""


@cli.command("init-db")
def init_db() -> None:
    """Create or migrate the SQLite database."""
    from garden_inventory.config import get_settings
    from garden_inventory.db import migrate

    settings = get_settings()
    applied = migrate(settings.db_path)
    if applied:
        click.echo(f"Applied migrations: {applied} -> {settings.db_path}")
    else:
        click.echo(f"Database up to date: {settings.db_path}")


@cli.command()
@click.argument("video", type=click.Path(exists=True))
@click.option("--mode", type=click.Choice(["add_or_update", "full_survey"]),
              default="add_or_update", help="Ingest mode (REQ-011).")
@click.option("--yes", is_flag=True, help="Skip the pre-flight confirmation.")
def ingest(video: str, mode: str, yes: bool) -> None:
    """Ingest a garden video end-to-end."""
    from garden_inventory.config import get_settings
    from garden_inventory.db import connect, migrate
    from garden_inventory.stages.orchestrator import run_ingest

    settings = get_settings()
    migrate(settings.db_path)

    if not yes:
        click.echo(f"Ingest {video} in {mode} mode. This calls the LLM, "
                   "PlantNet, and the VLM.")
        click.confirm("Proceed?", abort=True)

    conn = connect(settings.db_path)
    try:
        conn.execute(
            "INSERT INTO jobs(job_type, video_path, mode, status, created_at) "
            "VALUES ('ingest', ?, ?, 'queued', datetime('now'))",
            (str(Path(video).resolve()), mode),
        )
        conn.commit()
        job_id = conn.execute(
            "SELECT id FROM jobs ORDER BY id DESC LIMIT 1"
        ).fetchone()[0]
        click.echo(f"Queued ingest job {job_id}; running...")
        result = run_ingest(conn, job_id, settings)
        click.echo(f"Done. Run {result['run_id']} is live.")
    except Exception as e:
        raise click.ClickException(f"Ingest failed: {e}") from e
    finally:
        conn.close()


@cli.command()
@click.argument("run_id", type=int, default=1)
@click.option("--yes", is_flag=True, help="Skip the confirmation.")
def reresolve(run_id: int, yes: bool) -> None:
    """Re-run only resolve + write_inventory on an existing run.

    Reuses the run's stored transcript / mentions / placements / PlantNet
    candidates - no re-transcribe, no LLM parse, no VLM, no PlantNet calls.
    Use it to apply a resolver-only change without a full re-ingest.

    Overwrites the run's candidates and observations - any manual editor
    edits on the run are lost.
    """
    from garden_inventory.config import get_settings
    from garden_inventory.db import connect, migrate
    from garden_inventory.stages.orchestrator import rerun_resolve

    settings = get_settings()
    migrate(settings.db_path)

    if not yes:
        click.echo(f"Re-resolve run {run_id}. This overwrites its candidates "
                   "and observations - manual editor edits on the run are lost.")
        click.confirm("Proceed?", abort=True)

    conn = connect(settings.db_path)
    try:
        result = rerun_resolve(conn, run_id, settings)
        click.echo(f"Re-resolved run {result['run_id']} "
                   f"({result['locations']} location(s)).")
    except Exception as e:
        raise click.ClickException(f"Re-resolve failed: {e}") from e
    finally:
        conn.close()


@cli.command()
@click.option("--host", default="0.0.0.0", help="Bind address (0.0.0.0 for Tailscale).")
@click.option("--port", default=8000, type=int)
def serve(host: str, port: int) -> None:
    """Run the web app; the background worker runs in the same process."""
    import uvicorn

    from garden_inventory.config import get_settings
    from garden_inventory.db import migrate

    migrate(get_settings().db_path)
    uvicorn.run("garden_inventory.server:create_app", host=host, port=port,
                factory=True)


@cli.command("export-viewer")
@click.option("--out", "out", default="output/viewer",
              help="Output folder for the viewer bundle.")
@click.option("--name", default="Garden", help="Garden name shown in the viewer.")
@click.option("--icon", "icon", default=None,
              type=click.Path(exists=True, dir_okay=False),
              help="Image (PNG/JPG) to use as the phone home-screen icon. "
                   "Centre-cropped to a square. Defaults to a botanical glyph.")
def export_viewer_cmd(out: str, name: str, icon: str | None) -> None:
    """Export an offline phone viewer (REQ-048) - a static, installable PWA.

    Pure read of the database and image caches; never writes the DB or runs the
    pipeline. Open the folder on a phone, Add to Home Screen, browse offline.
    """
    from garden_inventory.export_viewer import export_viewer

    try:
        result = export_viewer(
            Path(out), garden_name=name,
            icon_source=Path(icon) if icon else None,
        )
    except FileNotFoundError as e:
        raise click.ClickException(str(e)) from e
    click.echo(
        f"Viewer written to {result['out_dir']} "
        f"({result['plants']} plants, {result['images']} with images)."
    )


@cli.command()
def worker() -> None:
    """Run the background worker standalone (no web app)."""
    import asyncio

    from garden_inventory.config import get_settings
    from garden_inventory.db import migrate
    from garden_inventory.worker import worker_loop

    migrate(get_settings().db_path)
    click.echo("Worker started; draining the job queue. Ctrl-C to stop.")
    try:
        asyncio.run(worker_loop())
    except KeyboardInterrupt:
        click.echo("Worker stopped.")


if __name__ == "__main__":
    cli()

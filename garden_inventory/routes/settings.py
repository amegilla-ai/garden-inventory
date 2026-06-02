"""The Settings page (T-63, REQ-051).

Two per-installation values - the cultivated garden area (for the species-
density scorecard row) and the PlantNet API key - edited via a single form
on /settings. Both are stored in the `app_settings` table and read through
garden_inventory.settings_store.
"""

from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from garden_inventory.config import get_settings
from garden_inventory.db import connect
from garden_inventory.server import render
from garden_inventory.settings_store import (
    get_garden_area_sqm,
    get_plantnet_api_key,
    set_setting,
)

router = APIRouter()


@router.get("/settings", response_class=HTMLResponse, name="settings")
def settings_page(request: Request) -> HTMLResponse:
    """Render the form with the current values."""
    conn = connect(get_settings().db_path)
    try:
        area = get_garden_area_sqm(conn)
        key = get_plantnet_api_key(conn)
    finally:
        conn.close()
    return render(
        request, "settings.html",
        garden_area_sqm=area if area > 0 else None,
        plantnet_api_key=key,
    )


@router.post("/settings", name="settings_save")
async def settings_save(
    garden_area_sqm: str = Form(default=""),
    plantnet_api_key: str = Form(default=""),
) -> RedirectResponse:
    """Save both values. Empty input clears the value."""
    conn = connect(get_settings().db_path)
    try:
        set_setting(conn, "garden_area_sqm", garden_area_sqm.strip())
        set_setting(conn, "plantnet_api_key", plantnet_api_key.strip())
    finally:
        conn.close()
    return RedirectResponse(url="/settings", status_code=303)

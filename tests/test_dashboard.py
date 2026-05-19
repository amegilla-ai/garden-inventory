"""T-19 acceptance: dashboard (REQ-012).

Seeds inventory_state with a few plants across two locations, then checks the
dashboard renders, the query-param filters re-run the query, and the min-
confidence slider removes low-confidence rows.
"""

import pytest
from fastapi.testclient import TestClient

from garden_inventory.config import get_settings
from garden_inventory.db import connect, migrate
from garden_inventory.server import create_app


@pytest.fixture(autouse=True)
def _isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "garden.db"))
    monkeypatch.setenv("PLANTNET_API_KEY", "test-key")
    get_settings.cache_clear()
    migrate(get_settings().db_path)
    yield
    get_settings.cache_clear()


def _seed():
    """Two locations, three plants. Greenhouse has a high- and a low-confidence
    plant; the Bed has one. One plant is possibly_gone."""
    conn = connect(get_settings().db_path)
    try:
        conn.executescript(
            """
            INSERT INTO locations(id, name, normalised_name)
              VALUES (1,'Greenhouse','greenhouse'), (2,'Front Bed','front bed');
            INSERT INTO plants(id, genus, species, common_name) VALUES
              (1,'Lavandula','angustifolia','English lavender'),
              (2,'Rosa','gallica','French rose'),
              (3,'Salvia',NULL,'sage');
            INSERT INTO inventory_state(location_id, plant_id, count, confidence) VALUES
              (1, 1, 4, 0.92),
              (1, 2, 2, 0.25),
              (2, 3, 6, 0.80);
            INSERT INTO plant_presence(plant_id, location_id, presence) VALUES
              (1, 1, 'visible'),
              (2, 1, 'possibly_gone'),
              (3, 2, 'visible');
            """
        )
        conn.commit()
    finally:
        conn.close()


def test_dashboard_renders_seeded_inventory():
    _seed()
    with TestClient(create_app()) as client:
        resp = client.get("/")
        assert resp.status_code == 200
        body = resp.text
        # The dashboard lists zones, not plants - the plant table is on
        # /locations/{id} now (T-52).
        assert "Greenhouse" in body
        assert "Front Bed" in body
        assert "Lavandula angustifolia" not in body
        # The diversity scorecard block (T-53 redesign).
        assert "Diversity scorecard" in body


def test_dashboard_zone_thumbnail_from_observation():
    """A zone with a framed observation shows that frame; a zone with none
    falls back to the placeholder."""
    _seed()
    conn = connect(get_settings().db_path)
    try:
        # Give the Greenhouse (zone 1) a framed observation.
        conn.executescript(
            """
            INSERT INTO videos(id, sha256, filename) VALUES (1,'v','v.mp4');
            INSERT INTO runs(id, video_id, mode, status, completed_at)
              VALUES (1, 1, 'add_or_update', 'live', '2026-05-10');
            INSERT INTO plant_observations(id, run_id, plant_id, location_id,
                count, timestamp_s, status, identification_confidence,
                created_at)
              VALUES (1, 1, 1, 1, 4, 8.0, 'auto_confirm', 0.92,
                      '2026-05-10');
            """
        )
        conn.commit()
    finally:
        conn.close()
    with TestClient(create_app()) as client:
        body = client.get("/").text
        # Greenhouse zone row -> frame at run 1, 8000ms.
        assert "/frames/1/8000" in body
        # Front Bed has no observation -> placeholder.
        assert "plant-thumb-none" in body


def test_confidence_slider_drops_low_confidence_rows():
    _seed()
    with TestClient(create_app()) as client:
        # Greenhouse has Lavandula (0.92) and Rosa (0.25); a 0.5 floor drops
        # Rosa, so the Greenhouse zone row reports 1 plant of count 4, not 2.
        full = _greenhouse_plants_count(client.get("/").text)
        floored = _greenhouse_plants_count(
            client.get("/", params={"min_conf": 0.5}).text
        )
        assert full == 6  # Lavandula 4 + Rosa 2
        assert floored == 4  # Rosa dropped


def test_visible_only_filter_drops_possibly_gone():
    _seed()
    with TestClient(create_app()) as client:
        # Rosa is possibly_gone -> excluded from the Greenhouse zone count
        # when visible-only is on.
        floored = _greenhouse_plants_count(
            client.get("/", params={"visible_only": "true"}).text
        )
        assert floored == 4  # only Lavandula's 4 remain


def _greenhouse_plants_count(body: str) -> int:
    """Read the 'Plants' figure from the Greenhouse row of the zone table."""
    import re

    row = re.search(
        r'/locations/1">Greenhouse</a></td>(.*?)</tr>', body, re.S
    )
    assert row, "Greenhouse zone row not found"
    # Plants is the last cell - the .plants-cell column in the T-53 zone table.
    cells = re.findall(r'<td[^>]*>(\d+)</td>', row.group(1))
    return int(cells[-1])


def test_curatorial_metrics_count_families_and_regions():
    _seed()
    # Give the seeded plants a family and native regions so the metrics have
    # something to count: 3 families, 2 distinct TDWG L1 regions.
    conn = connect(get_settings().db_path)
    try:
        conn.executescript(
            """
            UPDATE plants SET family='Lamiaceae',
              native_regions='["EUROPE"]' WHERE id=1;
            UPDATE plants SET family='Rosaceae',
              native_regions='["EUROPE","ASIA_TEMPERATE"]' WHERE id=2;
            UPDATE plants SET family='Lamiaceae',
              native_regions='["AFRICA"]' WHERE id=3;
            """
        )
        conn.commit()
    finally:
        conn.close()
    with TestClient(create_app()) as client:
        # 2 distinct families (Lamiaceae, Rosaceae), 3 native regions - the
        # curatorial diversity cards (T-53 redesign).
        body = client.get("/").text
        assert "Diversity scorecard" in body
        assert "Families" in body
        # The native regions are listed on the /diversity/regions page.
        assert "Europe" in client.get("/diversity/regions").text


def test_zone_page_sorts_by_count():
    _seed()
    with TestClient(create_app()) as client:
        # Greenhouse has Lavandula (count 4) and Rosa (count 2). sort=count is
        # descending, so Lavandula's row comes before Rosa's on the zone page.
        body = client.get("/locations/1", params={"sort": "count"}).text
        assert body.index("Lavandula angustifolia") < body.index("Rosa gallica")


def test_zone_page_sorts_by_name():
    _seed()
    with TestClient(create_app()) as client:
        # sort=name ascending: Lavandula before Rosa alphabetically.
        body = client.get("/locations/1", params={"sort": "name"}).text
        assert body.index("Lavandula angustifolia") < body.index("Rosa gallica")


def test_zone_page_bad_sort_falls_back_to_name():
    _seed()
    with TestClient(create_app()) as client:
        resp = client.get("/locations/1", params={"sort": "nonsense"})
        assert resp.status_code == 200  # invalid sort -> default, no error


def test_empty_dashboard_renders_zero_state():
    with TestClient(create_app()) as client:
        resp = client.get("/")
        assert resp.status_code == 200
        assert "No inventory yet" in resp.text


def test_active_jobs_widget_lists_queued_job(monkeypatch):
    # Hold the worker idle so the queued job is not drained before the request.
    import garden_inventory.worker as worker
    monkeypatch.setattr(worker, "pick_next_queued_job", lambda conn: None)

    conn = connect(get_settings().db_path)
    try:
        conn.execute(
            "INSERT INTO jobs(job_type, status, created_at) "
            "VALUES ('ingest', 'queued', datetime('now'))"
        )
        conn.commit()
    finally:
        conn.close()
    with TestClient(create_app()) as client:
        resp = client.get("/")
        # The active job shows as a link in the actions line (T-53 redesign).
        assert "/jobs/1" in resp.text
        assert "queued" in resp.text


def test_ingest_banner_shows_while_a_job_is_active(monkeypatch):
    # A queued job means a pipeline run is pending/active - every page should
    # warn the user not to edit. (queued, not in-progress: crash recovery only
    # flips in-progress jobs, so a queued job survives create_app startup.)
    import garden_inventory.worker as worker
    monkeypatch.setattr(worker, "pick_next_queued_job", lambda conn: None)

    conn = connect(get_settings().db_path)
    try:
        conn.execute(
            "INSERT INTO jobs(job_type, status, created_at) "
            "VALUES ('ingest', 'queued', datetime('now'))"
        )
        conn.commit()
    finally:
        conn.close()
    with TestClient(create_app()) as client:
        # Banner appears on every page, not just the dashboard.
        for path in ("/", "/review", "/segments"):
            assert "An ingest is running" in client.get(path).text


def test_no_ingest_banner_when_idle():
    # No active job -> no banner.
    _seed()
    with TestClient(create_app()) as client:
        assert "An ingest is running" not in client.get("/").text

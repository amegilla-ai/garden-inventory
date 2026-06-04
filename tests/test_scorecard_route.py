"""T-acceptance: the /scorecard page and the dashboard summary (REQ-042)."""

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
    """One location, four plants: a threatened conifer, a pure species, and
    two cultivars - enough to exercise every benchmark."""
    conn = connect(get_settings().db_path)
    try:
        conn.executescript(
            """
            INSERT INTO locations(id, name, normalised_name)
              VALUES (1,'Greenhouse','greenhouse');
            INSERT INTO plants(id, genus, species, cultivar, family,
                               native_regions, iucn_category) VALUES
              (1,'Wollemia','nobilis',NULL,'Araucariaceae',
                 '["AUSTRALASIA"]','CR'),
              (2,'Ginkgo','biloba',NULL,'Ginkgoaceae',
                 '["ASIA_TEMPERATE"]','EN'),
              (3,'Acer','palmatum','Bloodgood','Sapindaceae','[]','LC'),
              (4,'Rosa','gallica','Versicolor','Rosaceae','[]','');
            INSERT INTO inventory_state(location_id, plant_id, count, confidence)
              VALUES (1,1,1,0.9),(1,2,1,0.9),(1,3,1,0.9),(1,4,1,0.9);
            """
        )
        conn.commit()
    finally:
        conn.close()


def test_scorecard_page_renders():
    _seed()
    with TestClient(create_app()) as client:
        resp = client.get("/scorecard")
        assert resp.status_code == 200
        body = resp.text
        assert "Collection scorecard" in body
        # The benchmark rows present (taxa-to-plant ratio was removed).
        for label in ("Phylogenetic families",
                      "Pure species share", "Threatened taxa"):
            assert label in body


def test_scorecard_counts_threatened():
    _seed()
    with TestClient(create_app()) as client:
        body = client.get("/scorecard").text
        # Wollemia (CR) + Ginkgo (EN) are threatened; Acer (LC) and Rosa ('')
        # are not. Two threatened taxa.
        assert "Threatened taxa" in body
        # 2 pure species (Wollemia, Ginkgo) of 4 plants -> 50%.
        assert "50%" in body


def test_dashboard_shows_scorecard_summary():
    _seed()
    with TestClient(create_app()) as client:
        body = client.get("/").text
        assert "Diversity scorecard" in body
        assert "/scorecard" in body  # link to the full page


def test_scorecard_empty_inventory():
    with TestClient(create_app()) as client:
        resp = client.get("/scorecard")
        assert resp.status_code == 200  # no plants -> no crash


def test_threatened_list_shows_threatened_plants():
    _seed()  # Wollemia CR + Ginkgo EN are threatened; Acer LC, Rosa '' are not
    with TestClient(create_app()) as client:
        body = client.get("/scorecard/threatened").text
        assert "Wollemia nobilis" in body
        assert "Ginkgo biloba" in body
        assert "Acer palmatum" not in body  # LC is not threatened
        # Most-threatened first: Wollemia (CR) before Ginkgo (EN).
        assert body.index("Wollemia nobilis") < body.index("Ginkgo biloba")


def test_threatened_list_shows_thumbnail_for_framed_plant():
    """A threatened plant with a framed observation shows that frame; one
    without falls back to the placeholder."""
    _seed()
    conn = connect(get_settings().db_path)
    try:
        conn.executescript(
            """
            INSERT INTO videos(id, sha256, filename) VALUES (1,'v','v.mp4');
            INSERT INTO runs(id, video_id, mode, status, completed_at)
              VALUES (1, 1, 'add_or_update', 'live', '2026-05-10');
            INSERT INTO plant_observations(id, run_id, plant_id, location_id,
                count, timestamp_s, status, identification_confidence,
                created_at)
              VALUES (1, 1, 1, 1, 1, 9.0, 'auto_confirm', 0.9, '2026-05-10');
            """
        )
        conn.commit()
    finally:
        conn.close()
    with TestClient(create_app()) as client:
        body = client.get("/scorecard/threatened").text
        # Wollemia (plant 1) -> frame at run 1, 9000ms.
        assert "/frames/1/9000" in body
        # Ginkgo (plant 2) has no observation -> placeholder.
        assert "plant-thumb-none" in body


def test_scorecard_threatened_value_links_to_list():
    _seed()
    with TestClient(create_app()) as client:
        assert "/scorecard/threatened" in client.get("/scorecard").text


def test_threatened_list_empty():
    with TestClient(create_app()) as client:
        resp = client.get("/scorecard/threatened")
        assert resp.status_code == 200
        assert "No plants" in resp.text

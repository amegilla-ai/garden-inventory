"""T-29 acceptance: manually add a plant the ingest pipeline missed
(REQ-013, REQ-030).

The built flow is photo-upload + PlantNet identify + confirm + create. These
tests cover `POST /manual-add` directly (it takes a confirmed identity and
does no network call); the `/manual-add/identify` PlantNet step is not
exercised here as it needs a live API.
"""

import pytest
from fastapi.testclient import TestClient

from garden_inventory.config import get_settings
from garden_inventory.db import connect, migrate
from garden_inventory.server import create_app


@pytest.fixture(autouse=True)
def _isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "garden.db"))
    monkeypatch.setenv("VIDEOS_DIR", str(tmp_path / "videos"))
    # OUTPUT_DIR's parent holds data/uploads - isolate it so a test writing a
    # staged photo does not touch the real uploads directory.
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out" / "plant-labels"))
    monkeypatch.setenv("PLANTNET_API_KEY", "test-key")
    get_settings.cache_clear()
    migrate(get_settings().db_path)
    yield
    get_settings.cache_clear()


def _seed():
    """One zone for the manual add to land in."""
    conn = connect(get_settings().db_path)
    try:
        conn.execute(
            "INSERT INTO locations(id, name, normalised_name) "
            "VALUES (1,'Greenhouse','greenhouse')"
        )
        conn.commit()
    finally:
        conn.close()


def _q(sql, params=()):
    conn = connect(get_settings().db_path)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def test_manual_add_creates_observation_in_zone():
    _seed()
    with TestClient(create_app()) as client:
        r = client.post(
            "/manual-add",
            data={"location_id": 1, "genus": "Acer", "species": "palmatum"},
            follow_redirects=False,
        )
        assert r.status_code == 303

    obs = _q("SELECT location_id, source, status, mention_id, count "
             "FROM plant_observations")
    assert len(obs) == 1
    assert obs[0]["location_id"] == 1
    assert obs[0]["source"] == "manual"
    assert obs[0]["status"] == "auto_confirm"
    # A synthetic mention links the observation to the editor.
    assert obs[0]["mention_id"] is not None
    assert obs[0]["count"] == 1
    m = _q("SELECT spoken_text FROM mentions WHERE id = ?",
           (obs[0]["mention_id"],))
    assert m[0]["spoken_text"] == "(manually added)"

    plant = _q("SELECT id FROM plants WHERE genus='Acer' AND species='palmatum'")
    assert len(plant) == 1


def test_manual_add_lands_on_sentinel_run():
    _seed()
    with TestClient(create_app()) as client:
        client.post("/manual-add",
                    data={"location_id": 1, "genus": "Acer"},
                    follow_redirects=False)
    # The observation is attached to the shared "Manual additions" run, whose
    # video carries the __manual__ sentinel hash.
    rows = _q(
        "SELECT v.sha256 FROM plant_observations o "
        "JOIN runs r ON r.id = o.run_id "
        "JOIN videos v ON v.id = r.video_id"
    )
    assert len(rows) == 1
    assert rows[0]["sha256"] == "__manual__"


def test_manual_add_reuses_one_sentinel_run():
    _seed()
    with TestClient(create_app()) as client:
        client.post("/manual-add", data={"location_id": 1, "genus": "Acer"},
                    follow_redirects=False)
        client.post("/manual-add", data={"location_id": 1, "genus": "Ficus"},
                    follow_redirects=False)
    # Two adds, still a single sentinel run and video.
    assert _q("SELECT count(*) n FROM runs")[0]["n"] == 1
    assert _q("SELECT count(*) n FROM videos")[0]["n"] == 1
    assert _q("SELECT count(*) n FROM plant_observations")[0]["n"] == 2


def test_manual_add_recomputes_inventory():
    _seed()
    with TestClient(create_app()) as client:
        client.post("/manual-add",
                    data={"location_id": 1, "genus": "Acer",
                          "species": "palmatum"},
                    follow_redirects=False)
    plant = _q("SELECT id FROM plants WHERE genus='Acer'")[0]["id"]
    inv = _q("SELECT count(*) n FROM inventory_state WHERE plant_id=?", (plant,))
    assert inv[0]["n"] == 1


def test_manual_add_blank_genus_is_an_unknown():
    """A blank genus with no plant pick is not an error - it is an unknown
    plant, recorded as needs_id."""
    _seed()
    with TestClient(create_app()) as client:
        r = client.post("/manual-add",
                        data={"location_id": 1, "genus": "  "},
                        follow_redirects=False)
        assert r.status_code == 303
    assert _q("SELECT status FROM plant_observations")[0]["status"] \
        == "needs_id"


def test_manual_add_rejects_zero_count():
    _seed()
    with TestClient(create_app()) as client:
        r = client.post("/manual-add",
                        data={"location_id": 1, "genus": "Acer", "count": 0},
                        follow_redirects=False)
        assert r.status_code == 422


def test_manual_add_no_identity_creates_unknown_in_needs_id():
    """Adding with no plant_id and no genus = an unknown plant: it points at
    the Unidentified sentinel and lands in the /unknown queue (needs_id)."""
    _seed()
    with TestClient(create_app()) as client:
        r = client.post("/manual-add", data={"location_id": 1},
                        follow_redirects=False)
        assert r.status_code == 303
    obs = _q("SELECT o.status, o.mention_id, p.genus "
             "FROM plant_observations o JOIN plants p ON p.id = o.plant_id")
    assert len(obs) == 1
    assert obs[0]["status"] == "needs_id"
    assert obs[0]["genus"] == "Unidentified"
    assert obs[0]["mention_id"] is not None


def _seed_run():
    """Seed a real run + video so a video-anchored manual-add has somewhere
    to attach (location 1 already exists from _seed)."""
    conn = connect(get_settings().db_path)
    try:
        conn.executescript(
            """
            INSERT INTO videos(id, sha256, filename) VALUES (1,'vid','v.mp4');
            INSERT INTO runs(id, video_id, mode, status, completed_at)
              VALUES (1, 1, 'add_or_update', 'live', '2026-05-10');
            """
        )
        conn.commit()
    finally:
        conn.close()


def test_manual_add_video_anchored_creates_placement():
    """A video-anchored add (run_id + timestamp_s) gets a placement row, so
    the redraw and nudge tools have something to act on."""
    _seed()
    _seed_run()
    with TestClient(create_app()) as client:
        r = client.post(
            "/manual-add",
            data={"location_id": 1, "genus": "Acer", "run_id": 1,
                  "timestamp_s": 42.0},
            follow_redirects=False,
        )
        assert r.status_code == 303
    obs = _q("SELECT id, mention_id, run_id, timestamp_s "
             "FROM plant_observations")[0]
    assert obs["run_id"] == 1
    assert obs["timestamp_s"] == 42.0
    pl = _q("SELECT timestamp_s, source FROM placements WHERE mention_id = ?",
            (obs["mention_id"],))
    assert len(pl) == 1
    assert pl[0]["timestamp_s"] == 42.0
    assert pl[0]["source"] == "manual"


def test_save_bbox_inserts_placement_when_missing():
    """save-bbox on an observation with no placement row inserts one rather
    than silently doing nothing."""
    _seed()
    _seed_run()
    with TestClient(create_app()) as client:
        # A plain add (no run/timestamp) - it gets a mention but no placement.
        client.post("/manual-add", data={"location_id": 1, "genus": "Acer"},
                    follow_redirects=False)
        obs_id = _q("SELECT id FROM plant_observations")[0]["id"]
        assert _q("SELECT count(*) n FROM placements")[0]["n"] == 0
        r = client.post(
            f"/observations/{obs_id}/save-bbox",
            data={"bbox_x": 0.1, "bbox_y": 0.2, "bbox_w": 0.3, "bbox_h": 0.4},
            follow_redirects=False,
        )
        assert r.status_code == 303
    pl = _q("SELECT bbox_x, bbox_y, bbox_w, bbox_h, source FROM placements")
    assert len(pl) == 1
    assert (pl[0]["bbox_x"], pl[0]["bbox_y"]) == (0.1, 0.2)
    assert pl[0]["source"] == "manual"


def test_manual_add_pick_existing_plant():
    """Posting plant_id attaches the observation to that plant, no new row."""
    _seed()
    conn = connect(get_settings().db_path)
    try:
        conn.execute("INSERT INTO plants(id, genus, species) "
                     "VALUES (7, 'Salvia', 'officinalis')")
        conn.commit()
    finally:
        conn.close()
    before = _q("SELECT count(*) n FROM plants")[0]["n"]
    with TestClient(create_app()) as client:
        r = client.post("/manual-add",
                        data={"location_id": 1, "plant_id": 7},
                        follow_redirects=False)
        assert r.status_code == 303
    assert _q("SELECT count(*) n FROM plants")[0]["n"] == before
    obs = _q("SELECT plant_id, status FROM plant_observations")
    assert obs[0]["plant_id"] == 7
    assert obs[0]["status"] == "auto_confirm"


def test_manual_add_unknown_location_404():
    _seed()
    with TestClient(create_app()) as client:
        r = client.post("/manual-add",
                        data={"location_id": 999, "genus": "Acer"},
                        follow_redirects=False)
        assert r.status_code == 404


def test_manual_add_staged_photo_served():
    """A staged upload is served back so the form can show the photo."""
    from garden_inventory.routes.manual_add import _uploads_dir
    staged = _uploads_dir() / "staged_abc123.jpg"
    staged.write_bytes(b"\xff\xd8\xff fake jpeg")
    with TestClient(create_app()) as client:
        ok = client.get("/manual-add/staged/abc123.jpg")
        assert ok.status_code == 200
        assert ok.headers["content-type"] == "image/jpeg"
        # An unknown token 404s rather than erroring.
        assert client.get("/manual-add/staged/nope.jpg").status_code == 404


def test_manual_add_upload_stages_photo_without_plantnet():
    """Step 1: uploading a photo stages it and shows it back, no PlantNet
    call - the form re-renders with the photo and no candidates."""
    import io as _io

    from PIL import Image as _Image
    buf = _io.BytesIO()
    _Image.new("RGB", (32, 32), (50, 80, 50)).save(buf, format="JPEG")
    real_jpeg = buf.getvalue()

    _seed()
    with TestClient(create_app()) as client:
        r = client.post(
            "/manual-add/upload",
            files={"photo": ("p.jpg", real_jpeg, "image/jpeg")},
        )
        assert r.status_code == 200
        body = r.text
        # The staged photo is shown; a "Run PlantNet" step is offered.
        assert "/manual-add/staged/" in body
        assert "Run PlantNet" in body


def test_manual_add_identify_rejects_unknown_token():
    _seed()
    with TestClient(create_app()) as client:
        r = client.post("/manual-add/identify",
                        data={"photo_token": "missing.jpg"},
                        follow_redirects=False)
        assert r.status_code == 404

"""T-20 acceptance: location and plant detail pages (REQ-012).

Seeds plants, observations with long notes, a merge, and two locations, then
checks the location table renders, notes truncate to ~80 chars, prev/next
walk alphabetically by display_name, and merge history shows.
"""

import pytest
from fastapi.testclient import TestClient

from garden_inventory.config import get_settings
from garden_inventory.db import connect, migrate
from garden_inventory.server import create_app

# 200-char note; the template truncates to ~80.
_LONG_NOTE = "Lavender doing well " * 10


@pytest.fixture(autouse=True)
def _isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "garden.db"))
    monkeypatch.setenv("PLANTNET_API_KEY", "test-key")
    get_settings.cache_clear()
    migrate(get_settings().db_path)
    yield
    get_settings.cache_clear()


def _seed():
    conn = connect(get_settings().db_path)
    try:
        conn.executescript(
            f"""
            INSERT INTO locations(id, name, normalised_name)
              VALUES (1,'Greenhouse','greenhouse'), (2,'Front Bed','front bed');
            INSERT INTO videos(id, sha256, filename) VALUES (1,'abc','v.mp4');
            INSERT INTO runs(id, video_id, mode, status)
              VALUES (1, 1, 'add_or_update', 'live');
            -- Plants chosen so display_name order is Lavandula < Rosa < Salvia.
            INSERT INTO plants(id, genus, species, common_name) VALUES
              (1,'Lavandula','angustifolia','English lavender'),
              (2,'Rosa','gallica','French rose'),
              (3,'Salvia',NULL,'sage');
            INSERT INTO inventory_state(location_id, plant_id, count, confidence) VALUES
              (1, 1, 4, 0.92),
              (2, 3, 6, 0.80);
            INSERT INTO plant_presence(plant_id, location_id, presence) VALUES
              (1, 1, 'visible'), (3, 2, 'visible');
            INSERT INTO mentions(id, run_id, spoken_text, forms, reference,
                contains_identity_claim, extraction_confidence, video_ts_s,
                ordinal)
              VALUES (1, 1, 'a lavender', '{{}}', '{{}}', 1, 0.9, 12.0, 1);
            INSERT INTO plant_observations(
                id, run_id, mention_id, plant_id, location_id, count,
                timestamp_s, status, identification_confidence, notes,
                created_at)
              VALUES
              (1, 1, 1, 1, 1, 4, 12.0, 'auto_confirm', 0.92,
               '{_LONG_NOTE}', '2026-05-10'),
              (2, 1, NULL, 3, 2, 6, NULL, 'auto_confirm', 0.80, NULL,
               '2026-05-10');
            INSERT INTO plant_merges(surviving_id, merged_id, created_at)
              VALUES (1, 2, '2026-05-12');
            """
        )
        conn.commit()
    finally:
        conn.close()


def test_location_list_renders_with_diversity():
    _seed()
    with TestClient(create_app()) as client:
        resp = client.get("/locations")
        assert resp.status_code == 200
        assert "Greenhouse" in resp.text
        assert "Front Bed" in resp.text


def test_location_detail_shows_plant_rows_and_truncated_notes():
    _seed()
    with TestClient(create_app()) as client:
        resp = client.get("/locations/1")
        assert resp.status_code == 200
        body = resp.text
        assert "Lavandula angustifolia" in body
        # The 200-char note is truncated; the full text is in the title attr,
        # the visible text is shortened with an ellipsis.
        assert _LONG_NOTE not in body.split("<span title=")[0]
        assert "..." in body


def test_location_detail_shows_plant_thumbnails():
    # The zone table carries a frame thumbnail per plant.
    _seed()
    with TestClient(create_app()) as client:
        body = client.get("/locations/1").text
        # Plant 1's observation in zone 1 is run 1, ts 12.0s -> frame URL.
        assert "/frames/1/12000" in body


def test_location_detail_404_for_missing_location():
    with TestClient(create_app()) as client:
        assert client.get("/locations/999").status_code == 404


def test_plant_detail_shows_observations_and_merge_history():
    _seed()
    with TestClient(create_app()) as client:
        resp = client.get("/plants/1")
        assert resp.status_code == 200
        body = resp.text
        assert "Lavandula angustifolia" in body
        assert "Observations" in body
        assert "Merge history" in body
        assert "plant #2" in body  # merged_id


def test_plant_list_shows_thumbnail_for_framed_plants():
    # A plant whose observation has a timestamp gets a frame thumbnail;
    # one without falls back to the placeholder.
    _seed()
    with TestClient(create_app()) as client:
        body = client.get("/plants").text
        # Plant 1 (obs 1, run 1, ts 12.0s) -> frame at 12000ms.
        assert "/frames/1/12000" in body
        # Plant 3 (obs 2) has no timestamp -> placeholder, not a frame img.
        assert "plant-thumb-none" in body


def test_plant_list_hides_plants_with_no_observations():
    # The all-plants list shows only plants with at least one live
    # observation; plants with none are dropped (T-56).
    _seed()
    conn = connect(get_settings().db_path)
    try:
        # Supersede plant 1's only observation -> it now has 0 live obs.
        conn.execute(
            "UPDATE plant_observations SET status = 'superseded' WHERE id = 1"
        )
        conn.commit()
    finally:
        conn.close()
    with TestClient(create_app()) as client:
        body = client.get("/plants").text
        # Plant 1 has no live observations -> hidden.
        assert "Lavandula angustifolia" not in body
        # The table shows both the inventory count and observation count.
        assert "Count" in body
        assert "Observations" in body


def test_plant_detail_hides_superseded_observations():
    # A soft-deleted (superseded) observation is dropped from the audit trail
    # leaves the DB but no longer shows on the plant page.
    _seed()
    conn = connect(get_settings().db_path)
    try:
        conn.execute(
            "UPDATE plant_observations SET status = 'superseded' WHERE id = 1"
        )
        conn.commit()
    finally:
        conn.close()
    with TestClient(create_app()) as client:
        body = client.get("/plants/1").text
        assert "No observations." in body
        assert 'action="/observations/1/delete"' not in body


def test_plant_detail_prev_next_walk_alphabetically():
    _seed()
    # Order by display_name: 1 Lavandula, 2 Rosa, 3 Salvia.
    with TestClient(create_app()) as client:
        rosa = client.get("/plants/2").text
        assert 'href="/plants/1"' in rosa  # prev -> Lavandula
        assert 'href="/plants/3"' in rosa  # next -> Salvia

        lavandula = client.get("/plants/1").text
        assert "Prev" not in lavandula  # first plant: no prev
        assert 'href="/plants/2"' in lavandula  # next -> Rosa


def test_plant_detail_observations_link_to_mention_evidence():
    _seed()
    with TestClient(create_app()) as client:
        body = client.get("/plants/1").text
        # Observation 1 has mention 1 and a timestamp - it gets a frame
        # thumbnail and an evidence link to the mention detail page.
        assert "/mentions/1" in body
        assert 'class="thumb"' in body
        assert "/frames/1/12000" in body  # ts 12.0s -> 12000 ms


def test_plant_detail_404_for_missing_plant():
    with TestClient(create_app()) as client:
        assert client.get("/plants/999").status_code == 404


def _seed_two_in_one_location():
    """Greenhouse holds plants 1 (Lavandula) and 2 (Rosa); Front Bed holds
    plant 3 (Salvia). Lets prev/next be tested scoped to one location."""
    conn = connect(get_settings().db_path)
    try:
        conn.executescript(
            """
            INSERT INTO locations(id, name, normalised_name)
              VALUES (1,'Greenhouse','greenhouse'), (2,'Front Bed','front bed');
            INSERT INTO plants(id, genus, species) VALUES
              (1,'Lavandula','angustifolia'),
              (2,'Rosa','gallica'),
              (3,'Salvia','officinalis');
            INSERT INTO inventory_state(location_id, plant_id, count) VALUES
              (1, 1, 4), (1, 2, 2), (2, 3, 6);
            """
        )
        conn.commit()
    finally:
        conn.close()


def test_plant_nav_scoped_to_location_walks_only_that_location():
    _seed_two_in_one_location()
    with TestClient(create_app()) as client:
        # Lavandula in the Greenhouse: next is Rosa (also Greenhouse), not
        # Salvia. The ?location= on the nav link confirms the scope.
        body = client.get("/plants/1?location=1").text
        assert 'href="/plants/2?location=1"' in body  # next within Greenhouse
        assert "Prev" not in body  # Lavandula is first in the location

        # Rosa is last in the Greenhouse - no next, prev is Lavandula.
        rosa = client.get("/plants/2?location=1").text
        assert 'href="/plants/1?location=1"' in rosa
        assert 'href="/plants/3' not in rosa  # Salvia is a different location


def test_plant_nav_unscoped_still_walks_all_plants():
    _seed_two_in_one_location()
    with TestClient(create_app()) as client:
        # No ?location -> global alphabetical: Rosa's next is Salvia.
        body = client.get("/plants/2").text
        assert "walking" not in body
        assert 'href="/plants/3"' in body


# ---------- edit plant identity (T-24, REQ-013) ----------

def test_plant_edit_adds_species_and_notes():
    _seed()
    with TestClient(create_app()) as client:
        # Plant 3 is Salvia (genus only). Add a species and a note.
        resp = client.post(
            "/plants/3/edit",
            data={"genus": "Salvia", "species": "officinalis",
                  "cultivar": "", "common_name": "sage",
                  "notes": "Cutting from the back fence, 2024."},
            follow_redirects=False,
        )
        assert resp.status_code == 303
    conn = connect(get_settings().db_path)
    try:
        row = conn.execute(
            "SELECT species, notes FROM plants WHERE id = 3"
        ).fetchone()
        assert row["species"] == "officinalis"
        assert "back fence" in row["notes"]
    finally:
        conn.close()


def test_plant_edit_form_on_detail_page():
    _seed()
    with TestClient(create_app()) as client:
        body = client.get("/plants/3").text
        assert 'action="/plants/3/edit"' in body
        assert "Edit identity" in body


def test_plant_edit_collision_returns_409():
    _seed()
    with TestClient(create_app()) as client:
        # Editing Salvia (3) onto Rosa gallica's exact triple collides.
        resp = client.post(
            "/plants/3/edit",
            data={"genus": "Rosa", "species": "gallica", "cultivar": "",
                  "common_name": "", "notes": ""},
            follow_redirects=False,
        )
        assert resp.status_code == 409
        assert "merge" in resp.text.lower()
    # The plant is unchanged after the rejected edit.
    conn = connect(get_settings().db_path)
    try:
        assert conn.execute(
            "SELECT genus FROM plants WHERE id = 3"
        ).fetchone()["genus"] == "Salvia"
    finally:
        conn.close()


def test_plant_edit_iucn_override_sets_category():
    """A manual IUCN code lands on the plant row and shows on the detail page,
    so the scorecard's threatened-list picks it up even when GBIF says NE."""
    _seed()
    with TestClient(create_app()) as client:
        resp = client.post(
            "/plants/3/edit",
            data={"genus": "Salvia", "species": "officinalis", "cultivar": "",
                  "common_name": "sage", "iucn_category": "EN", "notes": ""},
            follow_redirects=False,
        )
        assert resp.status_code == 303
        body = client.get("/plants/3").text
        assert "<dt>IUCN</dt><dd>EN</dd>" in body
    conn = connect(get_settings().db_path)
    try:
        assert conn.execute(
            "SELECT iucn_category FROM plants WHERE id = 3"
        ).fetchone()["iucn_category"] == "EN"
    finally:
        conn.close()


def test_plant_edit_iucn_blank_clears_and_busts_cache():
    """Clearing the override sets the column NULL AND drops the cached empty,
    so the next enrich_plant call re-queries GBIF instead of seeing '' and
    re-writing '' over the NULL."""
    _seed()
    conn = connect(get_settings().db_path)
    try:
        conn.execute(
            "UPDATE plants SET species = 'officinalis', "
            "iucn_category = 'EN' WHERE id = 3"
        )
        conn.execute(
            "INSERT INTO lookup_cache(channel, query, response, fetched_at) "
            "VALUES ('iucn', 'salvia officinalis', "
            "'{\"category\": \"\"}', datetime('now'))"
        )
        conn.commit()
    finally:
        conn.close()
    with TestClient(create_app()) as client:
        resp = client.post(
            "/plants/3/edit",
            data={"genus": "Salvia", "species": "officinalis", "cultivar": "",
                  "common_name": "sage", "iucn_category": "", "notes": ""},
            follow_redirects=False,
        )
        assert resp.status_code == 303
    conn = connect(get_settings().db_path)
    try:
        assert conn.execute(
            "SELECT iucn_category FROM plants WHERE id = 3"
        ).fetchone()["iucn_category"] is None
        assert conn.execute(
            "SELECT 1 FROM lookup_cache WHERE channel='iucn' AND "
            "query='salvia officinalis'"
        ).fetchone() is None
    finally:
        conn.close()


def test_plant_edit_iucn_unknown_code_rejected():
    _seed()
    with TestClient(create_app()) as client:
        resp = client.post(
            "/plants/3/edit",
            data={"genus": "Salvia", "species": "officinalis", "cultivar": "",
                  "common_name": "", "iucn_category": "XX", "notes": ""},
            follow_redirects=False,
        )
        assert resp.status_code == 422


def test_plant_edit_missing_genus_rejected():
    _seed()
    with TestClient(create_app()) as client:
        resp = client.post(
            "/plants/3/edit",
            data={"genus": "", "species": "x", "cultivar": "",
                  "common_name": "", "notes": ""},
            follow_redirects=False,
        )
        assert resp.status_code == 422


# ---------- move an observation to a different zone (REQ-007, REQ-013) ----------

def test_observation_move_zone_repoints_and_recomputes():
    _seed()  # observation 1 is plant 1 in location 1 (Greenhouse)
    with TestClient(create_app()) as client:
        resp = client.post(
            "/observations/1/move-zone",
            data={"location_id": 2},  # Front Bed
            follow_redirects=False,
        )
        assert resp.status_code == 303
    conn = connect(get_settings().db_path)
    try:
        # The observation now points at location 2.
        assert conn.execute(
            "SELECT location_id FROM plant_observations WHERE id = 1"
        ).fetchone()["location_id"] == 2
        # inventory_state followed: plant 1 is now counted in location 2,
        # not location 1.
        in_old = conn.execute(
            "SELECT COUNT(*) FROM inventory_state "
            "WHERE plant_id = 1 AND location_id = 1"
        ).fetchone()[0]
        in_new = conn.execute(
            "SELECT COUNT(*) FROM inventory_state "
            "WHERE plant_id = 1 AND location_id = 2"
        ).fetchone()[0]
        assert in_old == 0 and in_new == 1
    finally:
        conn.close()


def test_observation_move_zone_form_on_plant_page():
    _seed()
    with TestClient(create_app()) as client:
        body = client.get("/plants/1").text
        assert 'action="/observations/1/move-zone"' in body


def test_observation_move_zone_unknown_location_404():
    _seed()
    with TestClient(create_app()) as client:
        resp = client.post(
            "/observations/1/move-zone",
            data={"location_id": 999},
            follow_redirects=False,
        )
        assert resp.status_code == 404


def _seed_walk_repeats():
    """Greenhouse zone with three observations:
    - obs 1: Lavandula, recorded by an early full_survey run (run 1)
    - obs 2: Lavandula again, a later full_survey re-count (run 2) - a repeat
    - obs 3: Rosa, an add_or_update observation (run 3)
    The walk should show two cards: the latest Lavandula (obs 2) and Rosa.
    """
    conn = connect(get_settings().db_path)
    try:
        conn.executescript(
            """
            INSERT INTO locations(id, name, normalised_name)
              VALUES (1,'Greenhouse','greenhouse');
            INSERT INTO videos(id, sha256, filename) VALUES
              (1,'a','a.mp4'), (2,'b','b.mp4'), (3,'c','c.mp4');
            INSERT INTO runs(id, video_id, mode, status, completed_at) VALUES
              (1, 1, 'full_survey',  'live', '2026-05-01'),
              (2, 2, 'full_survey',  'live', '2026-05-10'),
              (3, 3, 'add_or_update','live', '2026-05-05');
            INSERT INTO plants(id, genus, species, common_name) VALUES
              (1,'Lavandula','angustifolia','English lavender'),
              (2,'Rosa','gallica','French rose');
            INSERT INTO plant_observations(
                id, run_id, mention_id, plant_id, location_id, count,
                timestamp_s, status, identification_confidence, created_at)
              VALUES
              (1, 1, NULL, 1, 1, 3, 10.0, 'auto_confirm', 0.9, '2026-05-01'),
              (2, 2, NULL, 1, 1, 4, 15.0, 'auto_confirm', 0.9, '2026-05-10'),
              (3, 3, NULL, 2, 1, 1, 20.0, 'auto_confirm', 0.9, '2026-05-05');
            """
        )
        conn.commit()
    finally:
        conn.close()


def test_zone_walk_collapses_full_survey_repeat():
    _seed_walk_repeats()
    with TestClient(create_app()) as client:
        resp = client.get("/locations/1/walk")
        assert resp.status_code == 200
        # Two plants, not three observations: the repeat is collapsed.
        assert "1 of 2" in resp.text or "of 2" in resp.text


def test_zone_walk_repeat_keeps_latest_observation():
    _seed_walk_repeats()
    with TestClient(create_app()) as client:
        # The walk is ordered by run (completed_at): run 1 (05-01),
        # run 3 (05-05), run 2 (05-10). The Lavandula repeat collapses to
        # obs 2 (run 2); kept order is obs 3 (Rosa, run 3) then obs 2.
        # Card index 1 is the kept Lavandula - its frame is the run-2 frame,
        # never the dropped run-1 one.
        body = client.get("/locations/1/walk?i=1").text
        assert "lavender" in body.lower()
        assert "/frames/2/15000" in body       # kept: the later observation
        assert "/frames/1/10000" not in body   # dropped: the earlier repeat


def test_zone_walk_keeps_additive_observations():
    """Two add_or_update observations of the same plant are distinct
    individuals - both stay in the walk."""
    conn = connect(get_settings().db_path)
    try:
        conn.executescript(
            """
            INSERT INTO locations(id, name, normalised_name)
              VALUES (1,'Greenhouse','greenhouse');
            INSERT INTO videos(id, sha256, filename) VALUES
              (1,'a','a.mp4'), (2,'b','b.mp4');
            INSERT INTO runs(id, video_id, mode, status, completed_at) VALUES
              (1, 1, 'add_or_update','live', '2026-05-01'),
              (2, 2, 'add_or_update','live', '2026-05-10');
            INSERT INTO plants(id, genus, species, common_name) VALUES
              (1,'Lavandula','angustifolia','English lavender');
            INSERT INTO plant_observations(
                id, run_id, mention_id, plant_id, location_id, count,
                timestamp_s, status, identification_confidence, created_at)
              VALUES
              (1, 1, NULL, 1, 1, 1, 10.0, 'auto_confirm', 0.9, '2026-05-01'),
              (2, 2, NULL, 1, 1, 1, 12.0, 'auto_confirm', 0.9, '2026-05-10');
            """
        )
        conn.commit()
    finally:
        conn.close()
    with TestClient(create_app()) as client:
        resp = client.get("/locations/1/walk")
        assert resp.status_code == 200
        assert "of 2" in resp.text  # both additive observations kept


def test_shuffle_all_photos_chooses_thumbnails():
    """The single global shuffle picks a framed observation as each plant's
    and zone's thumbnail."""
    _seed()
    conn = connect(get_settings().db_path)
    try:
        # Plant 1 (obs 1, ts 12.0) is framed. Add a second framed obs so the
        # shuffle has a choice.
        conn.execute(
            "INSERT INTO plant_observations(id, run_id, plant_id, "
            "location_id, count, timestamp_s, status, "
            "identification_confidence, created_at) "
            "VALUES (50, 1, 1, 1, 1, 99.0, 'auto_confirm', 0.9, '2026-05-11')"
        )
        conn.commit()
    finally:
        conn.close()
    with TestClient(create_app()) as client:
        r = client.post("/shuffle-photos", follow_redirects=False)
        assert r.status_code == 303
    conn = connect(get_settings().db_path)
    try:
        plant = conn.execute(
            "SELECT thumbnail_observation_id FROM plants WHERE id = 1"
        ).fetchone()[0]
        zone = conn.execute(
            "SELECT thumbnail_observation_id FROM locations WHERE id = 1"
        ).fetchone()[0]
    finally:
        conn.close()
    assert plant in (1, 50)   # a framed observation of plant 1
    assert zone in (1, 50)    # a framed observation in zone 1

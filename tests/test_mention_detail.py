"""T-22c acceptance: mention detail page (REQ-037, REQ-005, REQ-013).

Seeds a needs_review mention with text + image candidates, a placement with a
bbox, and a discourse cluster, then checks the detail page renders every
section and the queue-context prev/next nav.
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
    monkeypatch.setenv("PLANTNET_API_KEY", "test-key")
    get_settings.cache_clear()
    migrate(get_settings().db_path)
    yield
    get_settings.cache_clear()


def _seed():
    conn = connect(get_settings().db_path)
    try:
        conn.executescript(
            """
            INSERT INTO videos(id, sha256, filename) VALUES (1,'abc','v.mp4');
            INSERT INTO runs(id, video_id, mode, status)
              VALUES (1, 1, 'add_or_update', 'live');
            INSERT INTO locations(id, name, normalised_name)
              VALUES (1,'Greenhouse','greenhouse');
            INSERT INTO location_segments(id, run_id, start_s, end_s, ordinal,
                                          location_id)
              VALUES (1, 1, 0, 60, 0, 1);
            INSERT INTO mentions(id, run_id, segment_id, spoken_text, forms,
                reference, contains_identity_claim, count, hedging_text,
                extraction_confidence, video_ts_s, ordinal, reconsider_raw)
              VALUES
              (1, 1, 1, 'a geranium',
               '{"common_name_phrase": "geranium"}',
               '{"is_deictic": false, "attach_to_previous": false}',
               1, 1, NULL, 0.7, 20.0, 1,
               '{"decision": "keep_null", "reason": "weak"}'),
              (2, 1, 1, 'a pomegranate', '{}', '{}', 1, 1, NULL, 0.9, 40.0, 2,
               NULL);
            INSERT INTO candidates(mention_id, ordinal, genus, species,
                                   score, slots_hit, channel_evidence, status)
              VALUES
              (1, 1, 'Pelargonium', NULL, 0.82,
               '{"text": false, "image": true, "garden_context": false}',
               '{"plantnet": 0.82}', 'needs_review'),
              (1, 2, 'Geranium', NULL, 0.75,
               '{"text": true, "image": false, "garden_context": false}',
               '{"llm_extract": 0.7, "wikipedia_p225": 1.0}', NULL),
              (2, 1, 'Punica', 'granatum', 0.95,
               '{"text": true, "image": false, "garden_context": false}',
               '{"llm_extract": 0.9}', 'needs_review');
            INSERT INTO placements(mention_id, timestamp_s, bbox_x, bbox_y,
                                   bbox_w, bbox_h, vlm_confidence, source)
              VALUES (1, 20.0, 0.5, 0.13, 0.19, 0.62, 0.9, 'vlm');
            INSERT INTO discourse_clusters(run_id, anchor_genus, anchor_species,
                anchor_cultivar, member_mention_ids, normalised_forms,
                phonetic_codes, anchor_strength)
              VALUES (1, 'Pelargonium', NULL, NULL, '[1]', '["geranium"]',
                      '["JRNM"]', 'tentative');
            INSERT INTO plants(id, genus, species) VALUES
              (1,'Pelargonium',NULL), (2,'Punica','granatum');
            INSERT INTO plant_observations(id, run_id, mention_id, plant_id,
                location_id, count, timestamp_s, status,
                identification_confidence, created_at)
              VALUES
              (1, 1, 1, 1, 1, 1, 20.0, 'needs_review', 0.82,
               datetime('now')),
              (2, 1, 2, 2, 1, 1, 40.0, 'needs_review', 0.95,
               datetime('now'));
            """
        )
        conn.commit()
    finally:
        conn.close()


def test_mention_detail_renders_all_sections():
    _seed()
    with TestClient(create_app()) as client:
        resp = client.get("/mentions/1")
        assert resp.status_code == 200
        body = resp.text
        assert "a geranium" in body
        assert "Resolver candidates" in body
        assert "Pelargonium" in body and "Geranium" in body
        assert "Parse output" in body
        # The segment span is folded into the Parse output section now.
        assert "Discourse anchor" in body


def test_mention_detail_renders_bbox_overlay():
    _seed()
    with TestClient(create_app()) as client:
        body = client.get("/mentions/1").text
        # bbox 0.5/0.13/0.19/0.62 -> percentages in the overlay style.
        assert 'class="bbox"' in body
        assert "left:50.0%" in body or "left:50%" in body


def test_mention_detail_shows_per_channel_evidence():
    _seed()
    with TestClient(create_app()) as client:
        body = client.get("/mentions/1").text
        # Candidate #2 (Geranium) carries llm_extract + wikipedia_p225.
        assert "wikipedia_p225" in body
        assert "plantnet" in body


def test_mention_detail_reconsider_raw_collapsible():
    _seed()
    with TestClient(create_app()) as client:
        # mention 1 has reconsider_raw, mention 2 does not.
        assert "reconsider LLM output" in client.get("/mentions/1").text
        assert "reconsider LLM output" not in client.get("/mentions/2").text


def test_mention_detail_prev_next_within_review_queue():
    _seed()
    with TestClient(create_app()) as client:
        # Both observations are needs_review; queue order is by timestamp.
        body = client.get("/mentions/1?from=review").text
        assert 'href="/mentions/2?from=review"' in body  # next
        assert "1 of 2" in body
        body2 = client.get("/mentions/2?from=review").text
        assert 'href="/mentions/1?from=review"' in body2  # prev


def test_mention_detail_without_queue_context_renders():
    # Reached from a plant page (no ?from): renders, no prev/next, no back link.
    _seed()
    with TestClient(create_app()) as client:
        body = client.get("/mentions/1").text
        assert "a geranium" in body
        assert "Resolver candidates" in body
        assert "back to" not in body  # no queue back-link without ?from


def test_mention_detail_plantnet_links_to_gbif_and_wikipedia():
    # A PlantNet raw response carries gbif.id; the raw-artefacts section links
    # to the exact GBIF taxon page and a Wikipedia search.
    _seed()
    conn = connect(get_settings().db_path)
    try:
        conn.execute(
            "INSERT INTO plantnet_candidates(mention_id, rank, latin_name, "
            "score, raw_response) VALUES (1, 1, 'Platycerium bifurcatum', "
            "0.6, ?)",
            ('{"score": 0.6, "species": {"scientificNameWithoutAuthor": '
             '"Platycerium bifurcatum"}, "gbif": {"id": "7126767"}}',),
        )
        conn.commit()
    finally:
        conn.close()
    with TestClient(create_app()) as client:
        body = client.get("/mentions/1").text
        assert "https://www.gbif.org/species/7126767" in body
        assert "en.wikipedia.org/w/index.php?search=Platycerium" in body


def test_mention_detail_plantnet_wikipedia_link_without_gbif_id():
    # A PlantNet *raw* row with no gbif id gets a Wikipedia link but no exact
    # GBIF taxon link in the raw-responses section.
    _seed()
    conn = connect(get_settings().db_path)
    try:
        conn.execute(
            "INSERT INTO plantnet_candidates(mention_id, rank, latin_name, "
            "score, raw_response) VALUES (1, 1, 'Rhipsalis baccifera', "
            "0.3, ?)",
            ('{"score": 0.3, "species": {"scientificNameWithoutAuthor": '
             '"Rhipsalis baccifera"}}',),
        )
        conn.commit()
    finally:
        conn.close()
    with TestClient(create_app()) as client:
        body = client.get("/mentions/1").text
        # Wikipedia is linked as a search (a direct article URL would 404
        # for a plant filed under a synonym or common name).
        assert "en.wikipedia.org/w/index.php?search=Rhipsalis" in body
        # The raw-responses section has no exact GBIF taxon link (no gbif id).
        raw = body.split("PlantNet raw responses")[1]
        assert "gbif.org/species/" not in raw


def test_candidate_gets_links_when_it_matches_a_plantnet_candidate():
    # A resolver candidate whose "genus species" matches a PlantNet candidate
    # gets the GBIF + Wikipedia links (the PlantNet row carries the gbif id).
    # Mention 2's candidate is Punica granatum.
    _seed()
    conn = connect(get_settings().db_path)
    try:
        conn.execute(
            "INSERT INTO plantnet_candidates(mention_id, rank, latin_name, "
            "score, raw_response) VALUES (2, 1, 'Punica granatum', 0.7, ?)",
            ('{"score": 0.7, "gbif": {"id": "5420900"}}',),
        )
        conn.commit()
    finally:
        conn.close()
    with TestClient(create_app()) as client:
        body = client.get("/mentions/2").text
        # The resolver candidate Punica granatum carries the exact GBIF taxon
        # link (from PlantNet's gbif id) and a Wikipedia search link.
        assert "https://www.gbif.org/species/5420900" in body
        assert "en.wikipedia.org/w/index.php?search=Punica" in body


def test_candidate_without_plantnet_match_gets_search_links():
    # A resolver candidate that matches no PlantNet result still gets links -
    # a GBIF name-search and a Wikipedia search - so the reviewer can always
    # look it up. Mention 1's candidates do not match the PlantNet row below.
    _seed()
    conn = connect(get_settings().db_path)
    try:
        conn.execute(
            "INSERT INTO plantnet_candidates(mention_id, rank, latin_name, "
            "score, raw_response) VALUES (1, 1, 'Platycerium bifurcatum', "
            "0.6, ?)",
            ('{"gbif": {"id": "7126767"}}',),
        )
        conn.commit()
    finally:
        conn.close()
    with TestClient(create_app()) as client:
        head = client.get("/mentions/1").text.split("PlantNet raw responses")[0]
        # The unmatched candidates carry a GBIF name-search link.
        assert "gbif.org/species/search?q=" in head


def test_mention_detail_404_for_missing_mention():
    with TestClient(create_app()) as client:
        assert client.get("/mentions/999").status_code == 404


def _add_second_zone():
    """The seed has one zone; the move-zone picker needs a target."""
    conn = connect(get_settings().db_path)
    try:
        conn.execute(
            "INSERT INTO locations(id, name, normalised_name) "
            "VALUES (2,'Front Bed','front bed')"
        )
        conn.commit()
    finally:
        conn.close()


def test_mention_detail_shows_move_zone_picker():
    _seed()
    _add_second_zone()
    with TestClient(create_app()) as client:
        body = client.get("/mentions/1").text
        assert "/observations/1/move-zone" in body
        # Both zones are options; the current one (Greenhouse) is selected.
        assert "Front Bed" in body
        assert "Greenhouse" in body


def test_mention_detail_move_zone_repoints_and_returns_to_mention():
    _seed()
    _add_second_zone()
    with TestClient(create_app()) as client:
        resp = client.post(
            "/observations/1/move-zone",
            data={"location_id": 2, "redirect_to": "/mentions/1"},
            follow_redirects=False,
        )
        assert resp.status_code == 303
        assert resp.headers["location"] == "/mentions/1"

    conn = connect(get_settings().db_path)
    try:
        loc = conn.execute(
            "SELECT location_id FROM plant_observations WHERE id = 1"
        ).fetchone()["location_id"]
    finally:
        conn.close()
    assert loc == 2


def test_mention_detail_shows_frame_nudge_slider():
    _seed()
    with TestClient(create_app()) as client:
        body = client.get("/mentions/1").text
        assert 'id="nudge-slider"' in body
        assert "/observations/1/nudge-frame" in body
        # Slider spans +/-5s of the placement's 20.0s frame time.
        assert 'min="15.0"' in body
        assert 'max="25.0"' in body


def test_nudge_frame_updates_placement_timestamp_only():
    _seed()
    with TestClient(create_app()) as client:
        resp = client.post(
            "/observations/1/nudge-frame",
            data={"timestamp_s": 21.5},
            follow_redirects=False,
        )
        assert resp.status_code == 303
        assert resp.headers["location"] == "/mentions/1"

    conn = connect(get_settings().db_path)
    try:
        pl = conn.execute(
            "SELECT timestamp_s FROM placements WHERE mention_id = 1"
        ).fetchone()["timestamp_s"]
        # The spoken time on the mention is left untouched.
        vts = conn.execute(
            "SELECT video_ts_s FROM mentions WHERE id = 1"
        ).fetchone()["video_ts_s"]
    finally:
        conn.close()
    assert pl == 21.5
    assert vts == 20.0


def test_nudge_frame_shown_frame_follows_placement():
    _seed()
    with TestClient(create_app()) as client:
        client.post("/observations/1/nudge-frame",
                    data={"timestamp_s": 21.5}, follow_redirects=False)
        body = client.get("/mentions/1").text
    # After the nudge the frame image is served at the new placement time.
    assert "/frames/1/21500" in body


def test_nudge_frame_rejects_negative_timestamp():
    _seed()
    with TestClient(create_app()) as client:
        resp = client.post("/observations/1/nudge-frame",
                            data={"timestamp_s": -1.0},
                            follow_redirects=False)
        assert resp.status_code == 422


def test_nudge_frame_404_for_unknown_observation():
    _seed()
    with TestClient(create_app()) as client:
        resp = client.post("/observations/999/nudge-frame",
                            data={"timestamp_s": 5.0},
                            follow_redirects=False)
        assert resp.status_code == 404


def test_mention_detail_return_to_shows_back_to_walk_link():
    _seed()
    with TestClient(create_app()) as client:
        body = client.get(
            "/mentions/1?return_to=/locations/1/walk?i=3").text
        assert "back to the walk" in body
        # Every edit form carries the return URL as redirect_to.
        assert 'name="redirect_to" value="/locations/1/walk?i=3"' in body


def test_edit_with_return_to_redirects_back_to_walk():
    _seed()
    walk = "/locations/1/walk?i=3"
    with TestClient(create_app()) as client:
        resp = client.post(
            "/observations/1/edit",
            data={"count": 2, "redirect_to": walk},
            follow_redirects=False,
        )
        assert resp.status_code == 303
        assert resp.headers["location"] == walk


def test_redraw_page_carries_return_to():
    _seed()
    with TestClient(create_app()) as client:
        body = client.get(
            "/observations/1/placement?return_to=/locations/1/walk?i=3").text
        # The redraw page threads the walk URL into its forms and back link.
        assert 'name="return_to" value="/locations/1/walk?i=3"' in body


def test_save_bbox_keeps_return_to_in_redirect():
    _seed()
    with TestClient(create_app()) as client:
        resp = client.post(
            "/observations/1/save-bbox",
            data={"bbox_x": 0.1, "bbox_y": 0.2, "bbox_w": 0.3, "bbox_h": 0.4,
                  "return_to": "/locations/1/walk?i=3"},
            follow_redirects=False,
        )
        assert resp.status_code == 303
        loc = resp.headers["location"]
        # Returns to the redraw page, walk context preserved.
        assert loc.startswith("/observations/1/placement")
        assert "return_to" in loc


def test_nudge_frame_with_return_to_stays_on_mention_page():
    """Saving a frame is an intermediate tweak - it returns to the mention
    page (carrying return_to), not jumping back to the walk."""
    _seed()
    with TestClient(create_app()) as client:
        resp = client.post(
            "/observations/1/nudge-frame",
            data={"timestamp_s": 21.5,
                  "return_to": "/locations/1/walk?i=3"},
            follow_redirects=False,
        )
        assert resp.status_code == 303
        loc = resp.headers["location"]
        assert loc.startswith("/mentions/1")      # stayed on the obs page
        assert "return_to" in loc                 # walk context preserved
        assert "/locations/1/walk" not in loc.split("?")[0]  # did not jump


def test_pick_candidate_with_return_to_redirects_back_to_walk():
    _seed()
    walk = "/locations/1/walk?i=3"
    with TestClient(create_app()) as client:
        # Mention 1's candidate 2 (Geranium) - picking it returns to the walk
        # rather than auto-advancing through a queue.
        cand = connect(get_settings().db_path).execute(
            "SELECT id FROM candidates WHERE mention_id=1 AND ordinal=2"
        ).fetchone()["id"]
        resp = client.post(
            "/observations/1/pick-candidate",
            data={"candidate_id": cand, "redirect_to": walk},
            follow_redirects=False,
        )
        assert resp.status_code == 303
        assert resp.headers["location"] == walk

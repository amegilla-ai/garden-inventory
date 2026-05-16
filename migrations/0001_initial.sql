-- garden-inventory initial schema (T-03)
-- Tables in dependency order. Time conventions: *_s = REAL video seconds,
-- *_at = TEXT ISO 8601 wall-clock. See specs/design.md section 3.

PRAGMA foreign_keys = ON;

-- ---------- Core ----------

CREATE TABLE videos (
    id          INTEGER PRIMARY KEY,
    sha256      TEXT UNIQUE NOT NULL,
    filename    TEXT NOT NULL,
    duration_s  REAL,
    fps         REAL,
    imported_at TEXT
);

CREATE TABLE runs (
    id              INTEGER PRIMARY KEY,
    video_id        INTEGER NOT NULL REFERENCES videos(id),
    mode            TEXT CHECK (mode IN ('add_or_update','full_survey')),
    status          TEXT CHECK (status IN ('live','superseded','failed','in_progress')),
    started_at      TEXT,
    completed_at    TEXT,
    ingest_version  TEXT,
    transcript_json TEXT,
    notes           TEXT
);
CREATE INDEX idx_runs_video_status ON runs(video_id, status);
CREATE INDEX idx_runs_started ON runs(started_at DESC);

CREATE TABLE locations (
    id              INTEGER PRIMARY KEY,
    name            TEXT NOT NULL,
    normalised_name TEXT UNIQUE NOT NULL,
    created_at      TEXT
);

CREATE TABLE location_segments (
    id          INTEGER PRIMARY KEY,
    run_id      INTEGER NOT NULL REFERENCES runs(id),
    start_s     REAL,
    end_s       REAL,
    ordinal     INTEGER,
    location_id INTEGER REFERENCES locations(id)
);
CREATE INDEX idx_segments_run ON location_segments(run_id);

-- ---------- Parse outputs ----------

CREATE TABLE mentions (
    id                      INTEGER PRIMARY KEY,
    run_id                  INTEGER NOT NULL REFERENCES runs(id),
    segment_id              INTEGER REFERENCES location_segments(id),
    spoken_text             TEXT NOT NULL,
    forms                   TEXT NOT NULL,
    count                   INTEGER,
    hedging_text            TEXT,
    notes                   TEXT,
    reference               TEXT NOT NULL,
    contains_identity_claim INTEGER NOT NULL,
    extraction_confidence   REAL CHECK (extraction_confidence BETWEEN 0 AND 1),
    video_ts_s              REAL,
    ordinal                 INTEGER NOT NULL,
    reconsider_raw          TEXT,
    created_at              TEXT
);
CREATE INDEX idx_mentions_run ON mentions(run_id);
CREATE INDEX idx_mentions_segment ON mentions(segment_id);

CREATE TABLE location_events (
    id            INTEGER PRIMARY KEY,
    run_id        INTEGER NOT NULL REFERENCES runs(id),
    segment_id    INTEGER REFERENCES location_segments(id),
    spoken_text   TEXT NOT NULL,   -- verbatim phrase where the speaker named a zone
    name          TEXT,            -- verbatim zone name; NULL only for a future manual flow
    hedging_text  TEXT,            -- uncertainty phrase about the location, if any
    kind          TEXT CHECK (kind IN ('movement_cue','name_only','both')),
    video_ts_s    REAL,            -- aligned timestamp; segment boundaries derive from this
    ordinal       INTEGER NOT NULL,
    created_at    TEXT
);
CREATE INDEX idx_location_events_run ON location_events(run_id);

-- ---------- Plants ----------

CREATE TABLE plants (
    id          INTEGER PRIMARY KEY,
    genus       TEXT NOT NULL,
    species     TEXT,
    cultivar    TEXT,
    common_name TEXT,
    created_at  TEXT
);
-- COALESCE so NULL species/cultivar participate in uniqueness as a distinct value.
CREATE UNIQUE INDEX idx_plants_triple
    ON plants(genus, COALESCE(species,''), COALESCE(cultivar,''));

-- ---------- Resolver outputs ----------

CREATE TABLE candidates (
    id               INTEGER PRIMARY KEY,
    mention_id       INTEGER NOT NULL REFERENCES mentions(id),
    ordinal          INTEGER NOT NULL,
    genus            TEXT NOT NULL,
    species          TEXT,
    cultivar         TEXT,
    common_name      TEXT,
    score            REAL NOT NULL,
    slots_hit        TEXT NOT NULL,
    channel_evidence TEXT NOT NULL,
    status           TEXT CHECK (status IN ('auto_confirm','needs_review','needs_id')),
    created_at       TEXT,
    UNIQUE (mention_id, ordinal)
);

CREATE TABLE discourse_clusters (
    id                 INTEGER PRIMARY KEY,
    run_id             INTEGER NOT NULL REFERENCES runs(id),
    anchor_genus       TEXT,
    anchor_species     TEXT,
    anchor_cultivar    TEXT,
    member_mention_ids TEXT NOT NULL,
    normalised_forms   TEXT NOT NULL,
    phonetic_codes     TEXT NOT NULL,
    anchor_strength    TEXT NOT NULL
                         CHECK (anchor_strength IN ('tentative','supported','stable','canonical')),
    created_at         TEXT,
    updated_at         TEXT
);
CREATE INDEX idx_discourse_run ON discourse_clusters(run_id);

CREATE TABLE known_corrections (
    id                INTEGER PRIMARY KEY,
    spoken_normalised TEXT NOT NULL,
    phonetic_code     TEXT NOT NULL,
    chosen_genus      TEXT NOT NULL,
    chosen_species    TEXT,
    chosen_cultivar   TEXT,
    count             INTEGER NOT NULL DEFAULT 1,
    first_seen_at     TEXT NOT NULL,
    last_used_at      TEXT NOT NULL
);
-- COALESCE in a UNIQUE constraint is rejected by SQLite; use a unique index.
CREATE UNIQUE INDEX idx_known_corrections_key ON known_corrections(
    spoken_normalised, phonetic_code, chosen_genus,
    COALESCE(chosen_species,''), COALESCE(chosen_cultivar,''));

-- ---------- External lookups ----------

CREATE TABLE lookup_cache (
    channel    TEXT NOT NULL CHECK (channel IN ('gbif','wikipedia')),
    query      TEXT NOT NULL,
    response   TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (channel, query)
);

-- ---------- Observations ----------

CREATE TABLE plant_observations (
    id                        INTEGER PRIMARY KEY,
    run_id                    INTEGER NOT NULL REFERENCES runs(id),
    mention_id                INTEGER REFERENCES mentions(id),
    plant_id                  INTEGER REFERENCES plants(id),
    location_id               INTEGER REFERENCES locations(id),
    count                     INTEGER NOT NULL,
    timestamp_s               REAL,
    source                    TEXT CHECK (source IN ('transcript','plantnet','manual')),
    status                    TEXT CHECK (status IN (
                                  'auto_confirm','needs_review','needs_id',
                                  'not_seen_this_run','superseded')),
    extraction_confidence     REAL CHECK (extraction_confidence BETWEEN 0 AND 1),
    identification_confidence REAL CHECK (identification_confidence BETWEEN 0 AND 1),
    hedging_text              TEXT,
    notes                     TEXT,
    created_at                TEXT
);
CREATE INDEX idx_obs_location_plant ON plant_observations(location_id, plant_id);
CREATE INDEX idx_obs_run ON plant_observations(run_id);
CREATE INDEX idx_obs_status ON plant_observations(status);
CREATE INDEX idx_obs_mention ON plant_observations(mention_id);

-- ---------- PlantNet ----------

CREATE TABLE plantnet_candidates (
    id             INTEGER PRIMARY KEY,
    observation_id INTEGER REFERENCES plant_observations(id),
    mention_id     INTEGER REFERENCES mentions(id),
    rank           INTEGER,
    latin_name     TEXT,
    common_name    TEXT,
    score          REAL,
    -- No thumbnail column: the review-tier thumbnail is the frame from the
    -- user's own video (served by GET /frames/...), not a PlantNet reference
    -- image. raw_response keeps the full API payload for the audit panel.
    raw_response   TEXT,
    bbox_source    TEXT CHECK (bbox_source IN ('original','manual_redraw')) DEFAULT 'original',
    is_selected    INTEGER,
    superseded_at  TEXT
);
CREATE INDEX idx_plantnet_obs ON plantnet_candidates(observation_id);
CREATE INDEX idx_plantnet_mention ON plantnet_candidates(mention_id);

CREATE TABLE plantnet_quota (
    date_utc      TEXT PRIMARY KEY,
    requests_made INTEGER DEFAULT 0
);

CREATE TABLE plantnet_queue (
    id             INTEGER PRIMARY KEY,
    mention_id     INTEGER REFERENCES mentions(id),           -- set for ingest-time overflow
    observation_id INTEGER REFERENCES plant_observations(id), -- set for editor-redraw overflow
    frame_path     TEXT,
    queued_at      TEXT,
    processed_at   TEXT
);

-- ---------- Inventory layer ----------

CREATE TABLE plant_presence (
    plant_id          INTEGER NOT NULL REFERENCES plants(id),
    location_id       INTEGER NOT NULL REFERENCES locations(id),
    first_seen        TEXT,
    last_seen         TEXT,
    last_seen_run_id  INTEGER REFERENCES runs(id),
    presence          TEXT CHECK (presence IN (
                          'visible','not_visible_this_season','possibly_gone',
                          'dormant','archived')),
    is_dormant_tagged  INTEGER DEFAULT 0,
    is_archived_tagged INTEGER DEFAULT 0,
    removed_on         TEXT,
    PRIMARY KEY (plant_id, location_id)
);

CREATE TABLE inventory_state (
    location_id     INTEGER NOT NULL REFERENCES locations(id),
    plant_id        INTEGER NOT NULL REFERENCES plants(id),
    count           INTEGER,
    confidence      REAL,
    source_run_id   INTEGER REFERENCES runs(id),
    manual_override INTEGER DEFAULT 0,
    PRIMARY KEY (location_id, plant_id)
);

CREATE TABLE count_conflicts (
    id             INTEGER PRIMARY KEY,
    location_id    INTEGER REFERENCES locations(id),
    plant_id       INTEGER REFERENCES plants(id),
    existing_count INTEGER,
    new_count      INTEGER,
    new_run_id     INTEGER REFERENCES runs(id),
    created_at     TEXT,
    resolved_at    TEXT,
    resolution     TEXT CHECK (resolution IN ('keep_existing','accept_new','custom')),
    custom_count   INTEGER
);

CREATE TABLE plant_merges (
    id              INTEGER PRIMARY KEY,
    surviving_id    INTEGER NOT NULL REFERENCES plants(id),
    merged_id       INTEGER NOT NULL REFERENCES plants(id),
    merged_snapshot TEXT,
    created_at      TEXT,
    reversed_at     TEXT
);

-- ---------- Render layer ----------

CREATE TABLE placements (
    id             INTEGER PRIMARY KEY,
    -- The locate stage runs on mentions (observations do not exist yet), so it
    -- writes mention_id. write_inventory back-fills observation_id once the
    -- observation for that mention is created. One mention -> one placement.
    mention_id     INTEGER UNIQUE REFERENCES mentions(id),
    observation_id INTEGER UNIQUE REFERENCES plant_observations(id),
    timestamp_s    REAL,
    bbox_x         REAL,
    bbox_y         REAL,
    bbox_w         REAL,
    bbox_h         REAL,
    vlm_confidence REAL,
    source         TEXT CHECK (source IN ('vlm','fallback','manual')),
    created_at     TEXT,
    updated_at     TEXT
);

CREATE TABLE renders (
    id            INTEGER PRIMARY KEY,
    run_id        INTEGER NOT NULL REFERENCES runs(id),
    output_path   TEXT,
    overlay_stats TEXT,
    label_style   TEXT,
    created_at    TEXT
);

CREATE TABLE render_labels (
    id             INTEGER PRIMARY KEY,
    render_id      INTEGER NOT NULL REFERENCES renders(id),
    observation_id INTEGER REFERENCES plant_observations(id),
    ordinal        INTEGER,
    timestamp_s    REAL,
    bbox_x         REAL,
    bbox_y         REAL,
    bbox_w         REAL,
    bbox_h         REAL,
    display_name   TEXT,
    common_name    TEXT,
    location_name  TEXT
);
CREATE INDEX idx_render_labels_render ON render_labels(render_id);

CREATE TABLE compilations (
    id          INTEGER PRIMARY KEY,
    output_path TEXT NOT NULL,
    created_at  TEXT,
    notes       TEXT
);

CREATE TABLE compilation_items (
    id             INTEGER PRIMARY KEY,
    compilation_id INTEGER NOT NULL REFERENCES compilations(id),
    render_id      INTEGER NOT NULL REFERENCES renders(id),
    ordinal        INTEGER NOT NULL,
    UNIQUE (compilation_id, ordinal)
);

-- ---------- Jobs ----------

CREATE TABLE jobs (
    id             INTEGER PRIMARY KEY,
    run_id         INTEGER REFERENCES runs(id),
    video_path     TEXT,
    job_type       TEXT CHECK (job_type IN ('ingest','render','compile')),
    mode           TEXT CHECK (mode IN ('add_or_update','full_survey')),
    render_opts    TEXT,
    compile_opts   TEXT,
    -- One status per pipeline stage. Ingest: transcribing -> parsing ->
    -- locating -> validating -> resolving -> writing -> done. locate runs
    -- before validate so PlantNet identifies the bbox crop (T-09b).
    -- render/compile jobs use rendering/compiling.
    status         TEXT CHECK (status IN (
                       'queued',
                       'transcribing','parsing','locating','validating',
                       'resolving','writing',
                       'rendering','compiling',
                       'done','failed')),
    stage_progress REAL,
    message        TEXT,
    error          TEXT,
    created_at     TEXT,
    updated_at     TEXT,
    started_at     TEXT,
    completed_at   TEXT
);
CREATE INDEX idx_jobs_status_created ON jobs(status, created_at);
CREATE INDEX idx_jobs_run ON jobs(run_id);
CREATE INDEX idx_jobs_type_status ON jobs(job_type, status);

-- ---------- Views ----------

CREATE VIEW known_genera AS
    SELECT DISTINCT p.genus
    FROM plants p
    JOIN plant_observations o ON o.plant_id = p.id
    WHERE o.status != 'superseded';

-- ---------- Full-text search ----------
-- FTS5 over observation notes and mention spoken_text. Kept in sync by triggers.

CREATE VIRTUAL TABLE search_fts USING fts5(
    kind UNINDEXED,     -- 'observation' | 'mention'
    ref_id UNINDEXED,   -- plant_observations.id or mentions.id
    body
);

CREATE TRIGGER obs_fts_insert AFTER INSERT ON plant_observations
WHEN NEW.notes IS NOT NULL BEGIN
    INSERT INTO search_fts(kind, ref_id, body) VALUES ('observation', NEW.id, NEW.notes);
END;
CREATE TRIGGER obs_fts_update AFTER UPDATE OF notes ON plant_observations BEGIN
    DELETE FROM search_fts WHERE kind = 'observation' AND ref_id = OLD.id;
    INSERT INTO search_fts(kind, ref_id, body)
        SELECT 'observation', NEW.id, NEW.notes WHERE NEW.notes IS NOT NULL;
END;
CREATE TRIGGER obs_fts_delete AFTER DELETE ON plant_observations BEGIN
    DELETE FROM search_fts WHERE kind = 'observation' AND ref_id = OLD.id;
END;

CREATE TRIGGER mention_fts_insert AFTER INSERT ON mentions
WHEN NEW.spoken_text IS NOT NULL BEGIN
    INSERT INTO search_fts(kind, ref_id, body) VALUES ('mention', NEW.id, NEW.spoken_text);
END;
CREATE TRIGGER mention_fts_delete AFTER DELETE ON mentions BEGIN
    DELETE FROM search_fts WHERE kind = 'mention' AND ref_id = OLD.id;
END;

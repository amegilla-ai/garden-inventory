# garden-inventory - Design

> Status: APPROVED - amended as the build proceeds; see specs/journal.md for changes
> Derived from `requirements.md`; last updated 2026-05-15
> Every section references the REQ-### it satisfies.

---

## 1. High-level architecture

Two categories of write (render + compile were dropped 2026-05-17 - see below):

1. **Pipeline 1 - ingest & label** (background, async): produces inventory data, no video
2. **User updates** (synchronous HTTP): refine any field in the editor

~~Pipeline 2 - render~~ and ~~Pipeline 3 - compile~~ were **DROPPED 2026-05-17**: the user no longer wants the annotated-video output. Sections 2b and 2c below, and the `renders` / `render_labels` / `compilations` / `compilation_items` tables, are retained for history but are not built and the tables are dropped in migration 0006. The `placements` table and the `locating` stage stay - they serve PlantNet re-identification, not label rendering.

```
Phone --upload--> +-------------------------+
                  |  garden serve           |       +-----------------+
                  |  (FastAPI + worker)     |       | jobs worker     |
   editor POSTs ->|                         |------>|  - ingest       |
   (sync writes,  |  - upload + queue       |       +--------+--------+
    recompute)    |  - dashboard / editor   |                |
                  |  - SSE progress         |                v
                  +------------+------------+     data/garden.db (SQLite)
                               |                             ^
                               v                             |
                        videos/      garden ingest / worker (CLI)

External services:
  - PlantNet API (HTTPS)
  - Local LLM via OpenAI-compatible HTTP (LLM_BASE_URL)
  - Local VLM via OpenAI-compatible HTTP (VLM_BASE_URL, may equal LLM)
```

The web app is the primary interface (REQ-001, REQ-012, REQ-013, REQ-020). It serves the UI and runs a background worker that consumes the job queue. The CLI (`garden ingest`, `garden worker`) is the scripting/debug path. Both share one Python package and one SQLite database. Ingest is the only job type; render and compile were dropped.

---

## 2. Pipelines (REQ-001, REQ-020, REQ-029)

Two pipelines, both run by the same background worker, distinguished by `jobs.job_type`.

### 2a. Pipeline 1 - ingest & label

Produces inventory data. Linear, non-blocking sequence. If a stage fails, the job and run are marked `failed` with the stage name and no inventory writes happen.

```
job status    stage                       input                              output                                       REQ
------------- --------------------------- ---------------------------------- ------------------------------------------- ------
queued                                    (job picked up by worker)
transcribing  hash + transcribe           video path                         sha256, duration, segments                  002,010
parsing       parse (LLM)                 transcript + segment index         mentions[] + location_events[],             003,004,035
                                                                              aligned to segments by forward cursor
locating      locate_in_frame (VLM)       mentions + video                   placements[{ts, bbox|null}]                 008
validating    plantnet + gbif + wiki      mentions + video + placements      per-mention evidence channels               005,006,032
                                                                              (PlantNet on the bbox crop; cached
                                                                              via lookup_cache)
resolving     resolve (LLM reconsider +   mentions + evidence + garden       candidates[] with score, slots_hit,         033,034,036,039,040
              garden context)              context                            channel_evidence; status per top
writing       write_inventory             everything                         DB rows                                     009,010,011,017,018,030
done                                      (job complete, no video produced)
```

Determinism note: the `parse` stage is deterministic for a given transcript - the LLM returns byte-identical JSON across runs given fixed inputs. The `validating` and `resolving` stages are non-deterministic: PlantNet, Wikipedia, and the reconsider LLM all vary run-to-run (5pp top-1 swings have been observed in evaluation). This is expected; the candidate-and-status model absorbs the variation by routing borderline cases to the review queue (REQ-037).

Segments where the LLM heard a name are linked to (or create) `locations` rows from the `location_events` stream during `parse` (exact normalised string match - no fuzzy logic, no suggested list). Segments with no spoken name keep `location_id = NULL` and surface in the dashboard's "segments to name" counter (REQ-007, REQ-012).

### 2b. Pipeline 2 - render (user-triggered)  [DROPPED 2026-05-17 - retained for history]

Produces the annotated mp4. Reads current DB state at start.

```
job status   stage      input                                            output                                       REQ
------------ ---------- ----------------------------------------------- ------------------------------------------ ------
queued                  (render job created from web UI or CLI)
rendering    render     run_id, current observations, placements,       plant-labels/<stem>-<render-id>.mp4         008,019,029
                        location names, overlay options
done                    (job complete; renders row inserted)
```

The render stage is a pure function of (source video, placements from ingest, current observations/locations at job start, overlay options). It does not call the LLM, VLM, or PlantNet. Multiple render jobs can coexist for one run; each writes a distinct output file referenced by a `renders` row.

### 2c. Pipeline 3 - compile (user-triggered)  [DROPPED 2026-05-17 - retained for history]

Stitches existing rendered mp4s into one combined mp4. Reads no DB state beyond the `renders` rows it's concatenating.

```
job status   stage      input                                  output                                              REQ
------------ ---------- ------------------------------------- -------------------------------------------------- ------
queued                  (compile job created from web UI or CLI)
compiling    concat     ordered list of render_ids            plant-labels/<name>-compilation.mp4 +              031
                        + output_name                          compilations row + compilation_items rows
done                    (job complete)
```

Implementation:
1. Resolve render_ids -> output_path list (in `ordinal` order)
2. Pre-check codec/resolution/framerate/audio consistency. Mismatch -> fail fast with which render and which attribute mismatched
3. Write a temp `concat.txt` listing the inputs
4. `ffmpeg -f concat -safe 0 -i concat.txt -c copy <output>`
5. Insert `compilations` row + one `compilation_items` row per input

No re-encoding, no label drawing, no DB changes beyond the two new rows. Near-instantaneous.

### 2d. User updates (synchronous, not a pipeline)

Editor POST routes run inline. Each handler updates the affected rows in one DB transaction and calls `recompute_inventory(affected_location_ids)` (and `recompute_presence(...)` where relevant) before returning. Not a job, not in the queue. See section 6 for routes.

Each stage of either pipeline writes its raw output to the `runs` row's JSON columns before returning, so a `failed` retry can resume from a later stage by reusing prior outputs.

---

## 3. Data model (REQ-009)

SQLite. Schema versioned with sequential SQL files in `migrations/`. Initial schema below.

### Time conventions

Two time domains, never mixed:

- **`*_s` columns** (e.g. `start_s`, `end_s`, `timestamp_s`, `duration_s`) - REAL, seconds from the start of the source video. Used by all pipeline stages and ffmpeg.
- **`*_at` columns** (e.g. `created_at`, `updated_at`, `started_at`, `imported_at`) - TEXT, ISO 8601 wall-clock (`YYYY-MM-DD HH:MM:SS.SSS`). Stored as TEXT per the [SQLite datetime convention](https://www.sqlite.org/lang_datefunc.html); sorts and compares correctly.

### Segment alignment

`location_segments` and `plant_observations` share the per-video seconds domain. An observation belongs to a segment when `start_s <= timestamp_s < end_s` (half-open interval). The pipeline computes this once at write time and denormalises `location_id` onto `plant_observations` for query speed; the segment table remains the source of truth.

### videos
```
id              INTEGER PK
sha256          TEXT UNIQUE NOT NULL
filename        TEXT NOT NULL
duration_s      REAL
fps             REAL
imported_at     TEXT (ISO8601)
```

### runs (REQ-010)
```
id              INTEGER PK
video_id        INTEGER FK -> videos.id
mode            TEXT CHECK (mode IN ('add_or_update','full_survey'))
status          TEXT CHECK (status IN ('live','superseded','failed','in_progress'))
started_at      TEXT
completed_at    TEXT
ingest_version  TEXT          -- code version for reproducibility
transcript_json TEXT          -- raw transcript (audit, read-only per REQ-013)
notes           TEXT
```
Index: (video_id, status), (started_at desc).

### locations
```
id              INTEGER PK
name            TEXT NOT NULL                 -- display form, e.g. "Greenhouse"
normalised_name TEXT UNIQUE NOT NULL          -- lowercase trim, e.g. "greenhouse" - used for dedup
created_at      TEXT
```
Not seeded. Rows are created by the pipeline (when the LLM hears a name) or by the user (rename / manual add). Lookup by normalised name only - no fuzzy matching.

### location_segments (REQ-004, REQ-007)
```
id              INTEGER PK
run_id          INTEGER FK -> runs.id
start_s         REAL
end_s           REAL
ordinal         INTEGER       -- 1-based position in the video, for placeholder labels
location_id     INTEGER FK -> locations.id NULL  -- populated if LLM heard a name; else NULL until edited
```
Placeholder display when `location_id IS NULL`: `Location {ordinal} @ {MM:SS of start_s}`.

### mentions (REQ-003, REQ-035)
```
id                       INTEGER PK
run_id                   INTEGER FK -> runs.id
segment_id               INTEGER FK -> location_segments.id NULL  -- forward-cursor alignment; NULL when alignment failed
spoken_text              TEXT NOT NULL
forms                    TEXT NOT NULL    -- JSON: {binomial_phrase, single_token_phrase, common_name_phrase, cultivar_phrase}
count                    INTEGER NULL
hedging_text             TEXT NULL
notes                    TEXT NULL
reference                TEXT NOT NULL    -- JSON: {is_deictic, attach_to_previous}
contains_identity_claim  INTEGER NOT NULL -- 0/1
extraction_confidence    REAL CHECK (extraction_confidence BETWEEN 0 AND 1)
video_ts_s               REAL NULL
ordinal                  INTEGER NOT NULL -- order within run, drives discourse memory
created_at               TEXT
```
One row per parse mention. The resolver reads this table and writes `candidates`. The LLM never emits timestamps; `video_ts_s` is derived from the aligned segment (REQ-035).

### location_events (REQ-004)
```
id              INTEGER PK
run_id          INTEGER FK -> runs.id
segment_id      INTEGER FK -> location_segments.id NULL
spoken_text     TEXT NOT NULL    -- verbatim phrase where the speaker named a zone
name            TEXT NULL        -- verbatim zone name; the parser always sets it,
                                 -- NULL is reserved for a future manual-segment flow
hedging_text    TEXT NULL        -- uncertainty phrase about the location, if any
kind            TEXT CHECK (kind IN ('movement_cue','name_only','both'))
video_ts_s      REAL NULL        -- aligned timestamp; location_segments boundaries derive from this
ordinal         INTEGER NOT NULL
created_at      TEXT
```
Columns mirror the parse-stage `LocationEvent` (`spoken_text`, `name`, `hedging_text`, aligned `video_ts_s`). The parser only emits an event when the speaker names a zone, so `kind` is `name_only` in practice; `movement_cue` is reserved (see section 5.3).

### candidates (REQ-033, REQ-034)
```
id                INTEGER PK
mention_id        INTEGER FK -> mentions.id
ordinal           INTEGER NOT NULL  -- 1 = top by score within the mention
genus             TEXT NOT NULL
species           TEXT NULL
cultivar          TEXT NULL
common_name       TEXT NULL
score             REAL NOT NULL     -- weighted-evidence + multi-slot bonus
slots_hit         TEXT NOT NULL     -- JSON: {"text":bool,"image":bool,"garden_context":bool}
channel_evidence  TEXT NOT NULL     -- JSON: {"llm_extract":0.85,"plantnet":0.42, ...}
status            TEXT NULL CHECK (status IN ('auto_confirm','needs_review','needs_id'))
                                    -- populated on the top (ordinal=1) row only
created_at        TEXT
```
UNIQUE (mention_id, ordinal). Multiple candidates per mention; only the top one carries a `status`. The top candidate is denormalised onto `plant_observations.plant_id` for query speed.

### discourse_clusters (REQ-036)
```
id                INTEGER PK
run_id            INTEGER FK -> runs.id
anchor_genus      TEXT NULL
anchor_species    TEXT NULL
anchor_cultivar   TEXT NULL
member_mention_ids TEXT NOT NULL   -- JSON array of mention.id
normalised_forms  TEXT NOT NULL    -- JSON array of glue-stripped surface forms
phonetic_codes    TEXT NOT NULL    -- JSON array of Double Metaphone codes
anchor_strength   TEXT NOT NULL CHECK (anchor_strength IN ('tentative','supported','stable','canonical'))
created_at        TEXT
updated_at        TEXT
```
Per-run, rebuilt on resolve. `supported` and above are surfaced to downstream mentions as one channel of the garden-context slot.

### known_corrections (REQ-040)
```
id                INTEGER PK
spoken_normalised TEXT NOT NULL     -- glue-stripped lowercase surface form
phonetic_code     TEXT NOT NULL     -- Double Metaphone, same algorithm as discourse
chosen_genus      TEXT NOT NULL
chosen_species    TEXT NULL
chosen_cultivar   TEXT NULL
count             INTEGER NOT NULL DEFAULT 1
first_seen_at     TEXT NOT NULL
last_used_at      TEXT NOT NULL
UNIQUE (spoken_normalised, phonetic_code, chosen_genus, chosen_species, chosen_cultivar)
```
Cross-run memory of user corrections. Written whenever the user picks a non-top candidate, types a different name, or accepts a PlantNet result after redrawing the bbox. Read by the resolver as the `known_corrections` channel in the garden-context slot.

### known_genera (view, REQ-039)
```sql
CREATE VIEW known_genera AS
  SELECT DISTINCT p.genus
  FROM plants p
  JOIN plant_observations o ON o.plant_id = p.id
  WHERE o.status != 'superseded';
```
A view, not a table. Whatever the user has approved into their garden inventory shows up here. Read by the resolver as the `known_genera` channel in the garden-context slot.

### lookup_cache (REQ-032)
```
channel    TEXT NOT NULL CHECK (channel IN ('gbif','wikipedia'))
query      TEXT NOT NULL
response   TEXT NOT NULL    -- JSON
fetched_at TEXT NOT NULL
PRIMARY KEY (channel, query)
```
Survives across runs. Resolver short-circuits to cached responses. No TTL in v1; manual invalidation by deleting rows.

### plants
```
id              INTEGER PK
genus           TEXT NOT NULL
species         TEXT          -- NULL when only genus is known
cultivar        TEXT          -- NULL when no cultivar identified
common_name     TEXT
created_at      TEXT
UNIQUE (genus, species, cultivar)  -- treat NULL as distinct value via COALESCE
```

Derived display values (computed in queries / models):
- `rank`: `cultivar` if cultivar not null, else `species` if species not null, else `genus`
- `display_name`:
  - cultivar known: `Genus species 'Cultivar'` (or `Genus 'Cultivar'` if species null)
  - species known: `Genus species`
  - genus only: `Genus sp.`

Merge logic (REQ-013) collapses duplicate `plants` rows by user choice (e.g. `Tulipa sp.` merging into `Tulipa gesneriana 'Apeldoorn'`), re-pointing all `plant_observations.plant_id` FKs to the surviving row. The merge is recorded in a `plant_merges` audit table so it can be reversed.

### plant_observations (REQ-009, REQ-011, REQ-017, REQ-018, REQ-033, REQ-037)
```
id                        INTEGER PK
run_id                    INTEGER FK -> runs.id
mention_id                INTEGER FK -> mentions.id NULL    -- NULL for manual-add observations
plant_id                  INTEGER FK -> plants.id           -- top candidate, denormalised from candidates
location_id               INTEGER FK -> locations.id
count                     INTEGER NOT NULL
timestamp_s               REAL          -- in the source video
source                    TEXT CHECK (source IN ('transcript','plantnet','manual'))
status                    TEXT CHECK (status IN (
                              'auto_confirm','needs_review','needs_id',
                              'not_seen_this_run','superseded'))
extraction_confidence     REAL CHECK (extraction_confidence BETWEEN 0 AND 1)
identification_confidence REAL CHECK (identification_confidence BETWEEN 0 AND 1)
hedging_text              TEXT          -- raw spoken phrase that drove extraction_confidence
notes                     TEXT          -- free-form, max 4000 chars, nullable
created_at                TEXT
```
Index: (location_id, plant_id), (run_id), (status), (mention_id). FTS index on `notes` (and join to `plants.common_name` / display) for search.

`status` is set by the resolver from the top candidate (REQ-033) and is the field that routes observations into the three-tier editor UX (REQ-037). `not_seen_this_run` and `superseded` are inventory-layer states applied by `recompute_inventory` (REQ-011), orthogonal to the resolver statuses.

### plantnet_candidates (REQ-005, REQ-013)
```
id              INTEGER PK
observation_id  INTEGER FK -> plant_observations.id
mention_id      INTEGER FK -> mentions.id NULL  -- populated when resolver wrote it; NULL for manual-only flows
rank            INTEGER       -- 1 = top
latin_name      TEXT
common_name     TEXT
score           REAL
raw_response    TEXT          -- full API response for that candidate (read-only)
bbox_source     TEXT CHECK (bbox_source IN ('original','manual_redraw')) DEFAULT 'original'
is_selected     INTEGER       -- 0/1, exactly one per observation among non-superseded rows
superseded_at   TEXT NULL     -- set when a redraw replaces this candidate set
```
Editor bbox-redraws (REQ-005, REQ-013) do not delete history: they insert a new set of rows with `bbox_source='manual_redraw'` and stamp the prior set's `superseded_at`. The "active" candidate list is `WHERE superseded_at IS NULL`.

### plantnet_quota (REQ-006)
```
date_utc        TEXT PK       -- YYYY-MM-DD
requests_made   INTEGER DEFAULT 0
```

### plantnet_queue (REQ-006)
```
id              INTEGER PK
mention_id      INTEGER FK -> mentions.id NULL            -- set for ingest-time quota overflow
observation_id  INTEGER FK -> plant_observations.id NULL  -- set for editor-redraw quota overflow
frame_path      TEXT
queued_at       TEXT
processed_at    TEXT NULL
```
Ingest-time PlantNet runs per mention (observations do not exist yet), so an
ingest overflow row carries `mention_id`. Editor bbox-redraws (REQ-005) act on
an existing observation, so those carry `observation_id`. Exactly one is set.

### plant_presence (REQ-017, REQ-041)
Derived view, recomputed on every ingest and on demand:
```
plant_id, location_id, first_seen, last_seen, last_seen_run_id,
presence ENUM('visible','not_visible_this_season','possibly_gone','dormant','archived')
is_dormant_tagged BOOLEAN     -- user flag, sticky; presence stays at 'dormant'
is_archived_tagged BOOLEAN    -- user flag, sticky; presence stays at 'archived'
removed_on TEXT NULL          -- user-supplied date for archived; null otherwise
```
Materialised as a real table for query speed; updated by a single function `recompute_presence(location_ids=None)`. User-tagged states (`dormant`, `archived`) are sticky: `recompute_presence` leaves them alone unless a new positive observation triggers an un-archive prompt (REQ-041).

### inventory_state (REQ-010, REQ-011)
Materialised view of "current truth" per (location, plant):
```
location_id, plant_id, count, confidence, source_run_id, manual_override BOOLEAN
```
Rebuilt by `recompute_inventory(location_ids)` whenever:
- A run is added, superseded, or deleted
- A manual edit is made
- Mode-specific merge logic runs (see section 5)

This is the single source of truth the dashboard reads from. The DB is normalised; this is a denormalised cache.

### count_conflicts (REQ-011 add_or_update, REQ-013)  [table retained, never written]

The table exists in migration 0001 but no code path writes it. The original
add-or-update design raised a conflict row when a re-ingest reported a
different count for the same plant. That was superseded: `add_or_update` now
*sums* counts and `full_survey` *replaces* them, so a differing count is an
expected outcome, not a conflict to resolve. The `/conflicts/{id}/resolve`
route was dropped with it.
```
id              INTEGER PK
location_id     INTEGER FK
plant_id        INTEGER FK
existing_count  INTEGER
new_count       INTEGER
new_run_id      INTEGER FK -> runs.id
created_at      TEXT
resolved_at     TEXT NULL
resolution      TEXT CHECK (resolution IN ('keep_existing','accept_new','custom'))
custom_count    INTEGER NULL
```

### placements (REQ-008, REQ-013)
```
id              INTEGER PK
mention_id      INTEGER FK -> mentions.id UNIQUE          -- written by the locate stage
observation_id  INTEGER FK -> plant_observations.id UNIQUE -- back-filled by write_inventory
timestamp_s     REAL              -- denormalised for fast render queries
bbox_x          REAL NULL         -- 0..1 normalised, top-left origin
bbox_y          REAL NULL
bbox_w          REAL NULL
bbox_h          REAL NULL
vlm_confidence  REAL NULL         -- VLM's reported confidence for the bbox
vlm_label       TEXT NULL         -- VLM's own name for the boxed plant
vlm_match_level TEXT NULL         -- species|common|prominent|none - how the box
                                  -- was chosen; 'prominent' = no match to the
                                  -- named plant, the VLM boxed the most
                                  -- prominent plant instead
vlm_alternatives TEXT NULL        -- JSON list of other plausible identifications
source          TEXT CHECK (source IN ('vlm','fallback','manual'))
                                  -- vlm = computed during locating stage
                                  -- fallback = bbox null, render uses bottom-third
                                  -- manual = user dragged in editor
created_at      TEXT
updated_at      TEXT
```
`vlm_label` / `vlm_match_level` / `vlm_alternatives` preserve the VLM's own
identification output (capture only - no stage or resolver behaviour depends on
them). They make a prominent-fallback box distinguishable from a real match.
One row per mention. The `locating` stage runs on mentions (observations do not
exist until `write_inventory`), so it writes `mention_id`; `write_inventory`
then back-fills `observation_id`. Editable by the user in the editor (drag the
label, or revert to fallback).

### renders (REQ-008, REQ-019, REQ-029)  [DROPPED - table removed in migration 0006]
```
id              INTEGER PK
run_id          INTEGER FK
output_path     TEXT
overlay_stats   TEXT          -- {fields, position, scope} - settings, not labels
label_style     TEXT          -- {fade_s, font, label_text_format} - settings
created_at      TEXT
```

Per-render label data is captured in `render_labels` (next table), normalised rather than as a JSON blob.

### render_labels (REQ-008, REQ-029)  [DROPPED - table removed in migration 0006]
```
id              INTEGER PK
render_id       INTEGER FK -> renders.id
observation_id  INTEGER FK -> plant_observations.id NULL  -- null if observation later deleted
ordinal         INTEGER       -- order within the render
timestamp_s     REAL          -- frozen at render time
bbox_x, bbox_y, bbox_w, bbox_h  REAL NULL  -- frozen at render time
display_name    TEXT          -- frozen label text as drawn
common_name     TEXT          -- frozen label text as drawn
location_name   TEXT          -- frozen location name as drawn (placeholder if unnamed at render time)
```
One row per drawn label per render. Written by the render stage as it builds the filter graph. Makes old renders fully describable via SQL even after the inventory is edited.

### plant_merges (REQ-013)
```
id              INTEGER PK
surviving_id    INTEGER FK -> plants.id
merged_id       INTEGER FK -> plants.id   -- the row that was deleted
merged_snapshot TEXT          -- JSON snapshot of merged_id row pre-delete (for reverse)
created_at      TEXT
reversed_at     TEXT NULL
```

### jobs (REQ-020, REQ-029, REQ-031)
```
id              INTEGER PK
run_id          INTEGER FK -> runs.id NULL  -- set once run row exists (ingest); required for render; null for compile
video_path      TEXT                        -- ingest only; absolute or relative to VIDEOS_DIR
job_type        TEXT CHECK (job_type IN ('ingest','render','compile'))
mode            TEXT CHECK (mode IN ('add_or_update','full_survey')) NULL  -- ingest only; see REQ-011
render_opts     TEXT          -- JSON for render: overlay stats, label style, fade duration
compile_opts    TEXT          -- JSON for compile: {render_ids:[...], output_name}
status          TEXT CHECK (status IN (
                  'queued',
                  'transcribing','parsing','locating','validating','resolving','writing',
                  'rendering','compiling',
                  'done','failed'))
                  -- one status per pipeline stage; ingest runs them in order
stage_progress  REAL          -- 0..1 for current stage
message         TEXT          -- human-readable current stage detail
error           TEXT          -- populated if status='failed'
created_at      TEXT
updated_at      TEXT
started_at      TEXT NULL
completed_at    TEXT NULL
```
Index: (status, created_at), (run_id), (job_type, status).

Render/compile were dropped (2026-05-17). Migration 0006 removed the
render-only *tables* but left this table's render-era columns and CHECK
values in place - `render`/`compile` in `job_type`, `render_opts`,
`compile_opts`, and the `rendering`/`compiling` statuses are dead schema. In
practice every job is `job_type='ingest'`.

### compilations (REQ-031)  [DROPPED - table removed in migration 0006]
```
id              INTEGER PK
output_path     TEXT NOT NULL
created_at      TEXT
notes           TEXT
```

### compilation_items (REQ-031)  [DROPPED - table removed in migration 0006]
```
id              INTEGER PK
compilation_id  INTEGER FK -> compilations.id
render_id       INTEGER FK -> renders.id
ordinal         INTEGER NOT NULL    -- order in the concatenated output
UNIQUE (compilation_id, ordinal)
```

---

## 4. Inventory computation (REQ-010, REQ-011)

State is always derivable from `{live runs ordered by completed_at} + {manual edits}`.

`write_inventory` (stage 6 of ingest, §5.8) has already turned each run's resolved mentions into `plant_observations` rows - one observation per timestamped mention, each with its own count. `recompute_inventory` consumes those observation rows; it does not read mentions. Algorithm:

```python
def recompute_inventory(location_ids):
    for loc in location_ids:
        clear inventory_state for loc
        clear unresolved count_conflicts for loc
        for run in live_runs_touching(loc) ordered by completed_at:
            # Sum this run's observation counts per plant. A walkthrough
            # enumerates groups ("three Callitris" ... "five more"); each
            # mention is its own observation and they add up. A null
            # observation count counts as 1.
            run_totals = sum(coalesce(obs.count, 1)) group by obs.plant_id
                         over this run's non-superseded observations in loc
            if run.mode == 'full_survey':
                mark prior-seen-but-not-in-run plants as 'not_seen_this_run'
                replace inventory_state[loc] entirely with run_totals
            else:  # add_or_update
                for (plant_id, total) in run_totals:
                    # Additive: ADD the run's total to any earlier run's
                    # total for this (plant, loc). Each add_or_update run is
                    # a partial survey - a separate video of a different part
                    # of the zone. Re-surveying the same plants is full_survey,
                    # not add_or_update (see REQ-011).
                    inventory_state[loc][plant_id] += total
                # plants from earlier runs not in this run are left alone
        apply manual edits for loc (overwrite count/species/etc.)
    recompute_presence(location_ids)
```

`add_or_update` **sums** a `(plant, location)` total across runs (changed 2026-05-17 - it previously replaced, "latest run wins"; that silently discarded counts when several videos each surveyed a different part of one zone). `recompute_inventory` does not write `count_conflicts` rows. The table is retained, empty, in case a later feature needs a user-reconciliation prompt; the unresolved-rows clear above keeps recompute idempotent regardless.

Why a materialised state table rather than computing on every dashboard read: with multiple runs and seasonal data the joins get expensive on phone-over-Tailscale. A recompute is cheap (typically <1s for a small garden) and only runs on mutation.

When a run is superseded (REQ-010), `recompute_inventory` runs for every location that run touched.

---

## 5. Stage details

### 5.1 hash + transcribe (REQ-002)

- Transcriber: **whisper-timestamped** (openai-whisper plus DTW on the model's cross-attention weights for accurate per-word timestamps). Chosen in experiment E-14 - whisper.cpp's word offsets drift ~1s over a long file and misplace mention frames; whisper-timestamped put 11/12 mention frames on the right plant. Runs in PyTorch, uses the GPU when available (no CTranslate2, so no ARM64/Blackwell wheel problem). The app stage wraps `pipeline/transcribe/run.py`.
- Model from `WHISPER_MODEL` (default `ggml-large-v3-turbo.bin`); `whisper_model_name()` maps it to the openai checkpoint name (`large-v3`).
- Decoding: `condition_on_previous_text=False` - otherwise a repeated utterance ("I'm not sure what that is" twice) is suppressed as a repetition loop and a real mention is lost. `detect_disfluencies=True` keeps hesitations; the `[*]` marker tokens it emits are stripped - the gaps between the real words carry the pause signal.
- Output: `segments` (sentence-sized, rebuilt from the word stream, for the LLM prompt) plus the per-word `words` list with start/end times (for parse's frame alignment and pause detection).
- Stored as JSON in `runs.transcript_json`.

### 5.2 parse (REQ-003, REQ-004, REQ-035)

Single LLM call. OpenAI-compatible chat completion against `LLM_BASE_URL`.

The LLM is given an indexed segment-level transcript and returns two streams: `mentions` and `location_events`. It does **not** identify plants (that is the resolver's job) and it does **not** emit timestamps (alignment is post-processed).

Mentions follow the additive `forms` schema:

```
{
  spoken_text,
  forms: {
    binomial_phrase, single_token_phrase,
    common_name_phrase, cultivar_phrase
  },              // multiple may be true
  count,          // per the count rubric (REQ-003), null when vague/referential/bare
  hedging_text,   // raw phrase that drove extraction_confidence
  notes,
  reference: { is_deictic, attach_to_previous },
  contains_identity_claim,                            // false for descriptor-only utterances
  extraction_confidence,                              // hedging-based
  segment_hint                                        // the segment text/index the LLM observed
}
```

Location events:

```
{
  spoken_text,    // verbatim phrase where the speaker named a zone
  name,           // verbatim zone name
  hedging_text,   // uncertainty phrase about the location, or null
  segment_hint
}
```

The parser emits a location event only when the speaker explicitly names a zone (see section 5.3); `kind` is `name_only` in practice.

Prompts are version-controlled at `pipeline/prompts/parse.md`. The legacy single-stage prompt at `prompts/extract.md` is retained for reference only and is not used in production.

After the LLM call, `pipeline/parse.py` walks a forward cursor over the indexed transcript and binds each mention / event to the segment whose text contains its `spoken_text` (REQ-035). The cursor never rewinds within a run. Mentions whose spoken text cannot be located forward of the cursor are retained with `segment_id = NULL` and a parse warning; they still flow into the resolver but lose any timestamp-derived placement.

The timestamp itself comes from the transcript's word-level timings. `build_indexed_transcript` builds a parallel per-character time map by walking the `words` list - each character inherits the audio start time of the word it belongs to. The forward cursor returns the time of the character where the match begins, so `video_ts_s` is the moment the matched phrase was actually spoken. (A no-`words` transcript falls back to per-segment character interpolation, but a `-dtw` whisper run always provides `words`.)

Output is validated with Pydantic. On parse failure, the LLM is retried once with a stricter "fix this JSON" prompt. If still failing, the run is marked `failed`.

The parse stage is deterministic for a given transcript and prompt (verified: byte-identical mentions JSON across repeated runs of E-12).

### 5.3 link_locations (REQ-004, REQ-007)

Runs inline as part of the parse stage's persistence step. No worker pause, no user prompt. Reads from the `location_events` stream emitted by parse.

The promoted parse prompt emits a `location_event` only when the speaker
explicitly names a zone ("Movement without a zone name is NOT an event") - so
every event carries a name. Segments are built from the event timestamps:

1. Events are taken in `ordinal` order; each event's aligned `ts` starts a
   `location_segments` row that runs until the next event's `ts` (or video
   end). The segment's `location_id` is resolved from the event name: normalise
   (lowercase trim, strip leading articles like "the"), look up `locations` by
   `normalised_name`, link if found, else create a `locations` row with
   `name = name.title()` and link.
2. The **first** named event's segment starts at `0.0`, not at its own `ts` -
   the opening span before the speaker names anything folds into the first
   zone (the camera has not moved yet). A span between two named zones already
   belongs to the earlier zone, since each segment runs from its event to the
   *next* event. So with at least one named zone there is no unnamed segment
   at all (changed 2026-05-17 - leading and between-zone unnamed gaps were
   noise in the "Segments to name" queue, not genuine unlabelled areas).
3. Only when the speaker never names a zone is there an unnamed segment: the
   whole run becomes one `location_segments` row with `location_id = NULL`,
   shown as `Location N @ MM:SS` in the editor's "Segments to name" view
   (T-21).

The `kind='movement_cue'` enum value on `location_events` is unused by the
current parser - it does not emit nameless events; retained for a possible
future manual-segment flow.

No suggested list, no fuzzy matching. Two strings differ -> two locations. The user merges them in the editor if they meant the same place. Same merge mechanism as plant merges (REQ-013).

### 5.4 validate (REQ-005, REQ-006, REQ-032)

Builds per-mention evidence channels in parallel. Three callouts per mention; all results cached via `lookup_cache` (GBIF/Wikipedia) or `plantnet_candidates` (PlantNet).

Validate runs *after* locate (section 5.6), so the per-mention `placements` bbox is available - PlantNet identifies the bbox crop, not the whole frame.

For each mention with a video timestamp:
1. **PlantNet (image slot)** - extract 3 frames around `video_ts_s` via `ffmpeg`, pick the sharpest by Laplacian variance. Crop that frame to the mention's `placements` bbox (a greenhouse frame holds many plants and PlantNet identifies the most prominent; the VLM bbox isolates the plant the speaker named). A mention with only a `fallback` placement (null bbox) sends the full frame - locate never blocks, so a missing box degrades gracefully. POST the crop to `https://my-api.plantnet.org/v2/identify/all?api-key=...` with image + `organs=auto`. Filter results to top 60% by confidence (keep candidates whose score >= 0.6 * top_score). Parse `scientificName` into `genus`/`species`. Insert `plantnet_candidates` rows; the top one is marked `is_selected=1` provisionally (the resolver may demote it later).
2. **GBIF (text slot)** - for each `forms` slot the LLM populated (binomial, single-token, common-name, cultivar), query `https://api.gbif.org/v1/species/match`. Store match status, GBIF confidence, and canonical name in `lookup_cache`.
3. **Wikipedia (text slot)** - page lookup for the same surface forms. Store hit/no-hit, page title, and any infobox-derived binomial in `lookup_cache`.

All three run for every timestamped mention regardless of `contains_identity_claim` - the validate stage is signal-gathering, not gating.

Rate limit (REQ-006):
- Before stage runs, count timestamped mentions, check `plantnet_quota` for today.
- If `requests_made + needed > 500`, write excess to `plantnet_queue`, log a warning.
- Editor-triggered bbox-redraw re-runs (REQ-005) count against the same quota and queue.
- The worker drains the queue first on next invocation.
- Quota row is incremented per actual API call (handles partial-day quota use).

### 5.4a garden context: discourse memory + known-genera + known-corrections (REQ-036, REQ-039, REQ-040)

The garden-context slot has three channels. All are gathered before scoring.

**Discourse memory (within-run, REQ-036)**

Built incrementally as the resolver walks mentions in `ordinal` order. Lives in `pipeline/discourse.py`.

Normalisation: strip leading/trailing glue tokens ("the", "a", "those", "another", filler words). The resulting surface form is what feeds the phonetic clusterer.

Clustering: Double Metaphone on the normalised form. Mentions whose phonetic code matches an existing cluster's codes are added as members. New codes start a new cluster.

Anchor strength is recomputed after each membership change:
- `tentative` - one member, any confidence.
- `supported` - any resolved member at `identification_confidence >= 0.7`.
- `stable` - 2+ members agreeing on identity with at least one at `>= 0.7`, OR 3+ members at any `>= 0.5`.
- `canonical` - `stable` plus structured-DB confirmation (GBIF or Wikipedia agrees with the cluster identity).

The resolver consumes anchors at strength `supported` and above for downstream mentions. Anchor identity feeds the candidate list via the `discourse` channel of the garden-context slot. Deictic mentions (`reference.is_deictic = true`) preferentially inherit from the most recent stable anchor.

The relaxed `supported` rule (any resolved member at >= 0.7, not requiring a structured-DB match) was the result of a feedback iteration during E-12: stricter rules left too many follow-up mentions without an anchor. See journal (2026-05-14).

**Known-genera membership (cross-run, REQ-039)**

Source: `known_genera` view. The resolver checks each candidate's genus against the set. Hits add a small contribution to the candidate's garden-context slot. Membership is binary; there is no "more confirmed = bigger boost". A genus is either in the user's garden or not.

This is a tiebreaker, not a promoter. It cannot lift a candidate above the speaker's specificity ceiling. If two candidates score equally on text and image evidence and one's genus is known to the garden, the known one wins the tie.

**Known-corrections memory (cross-run, REQ-040)**

Source: `known_corrections` table. The resolver looks up each mention by `(spoken_normalised, phonetic_code)`. Matches contribute to the garden-context slot proportionally to `count`:
- 1 correction: small contribution (hint).
- 2 corrections: stronger.
- 3+: strong; the corrected identity becomes the canonical mapping in this user's vocabulary for that surface form.

Correction events are recorded by the editor when the user picks a non-top candidate, types a different name, or accepts a redraw result. Pruning is done in the editor at `/known-corrections`.

A first-time auto-apply of a strong correction still routes the observation through `needs_review` so the user sees that the correction fired and can override.

### 5.5 resolve (REQ-033, REQ-034)

The resolver is the heart of the new pipeline. For each mention, it produces an ordered list of candidate identities and a top-row `status` that routes the observation to one of the three editor tiers.

Lives in `pipeline/resolve.py`. Reads `mentions`, validate-stage outputs (PlantNet candidates + cached GBIF/Wikipedia), the in-flight discourse memory, `known_genera`, and `known_corrections`. Writes `candidates`.

All validate-stage evidence reaches the resolver through the **database**, not through files. The resolve stage wrapper reads `plantnet_candidates` (joined on `mention_id`) and `lookup_cache`, and supplies them to `pipeline/resolve.run()` as in-memory data. `pipeline/resolve.py`'s `e03_dir` file path (`scores.csv` + `frames/`) exists only for the standalone experiment harness; the app layer never uses it. The DB is the single runtime source of truth for every stage handoff.

Candidate sources (channels):
- `llm_extract` - the original parse-stage identity claim, if any.
- `llm_reconsider` - a second LLM pass that revisits the mention with all collected evidence (see below).
- `peel_and_validate` - tokens peeled off the spoken text and individually validated against GBIF (e.g. "Acer palmatum Bloodgood" peeled to {Acer, palmatum, Bloodgood}).
- `wikipedia` - top page hit and any infobox-derived binomial.
- `gbif_fuzzy` - GBIF fuzzy match results.
- `plantnet` - top PlantNet candidates above floor.
- `discourse` - identity inherited from a supported/stable/canonical anchor in the current run.
- `known_genera` - candidate's genus is present in the user's live inventory (REQ-039).
- `known_corrections` - the mention's surface form matches a recorded user correction (REQ-040).

Slot map:
- `text` slot (correlated, share the LLM's parse): `llm_extract`, `llm_reconsider`, `peel_and_validate`, `wikipedia`, `gbif_fuzzy`.
- `image` slot (independent of the LLM): `plantnet`.
- `garden_context` slot (partially independent, captures what the user has already told the system): `discourse` (within-run), `known_genera` (cross-run), `known_corrections` (cross-run).

Scoring (per candidate identity):
1. Sum weighted channel evidence within each slot. Weights are uniform within slot in v1 (tuneable). Each channel contributes its native score (PlantNet score, GBIF confidence, Wikipedia 0/1, LLM extraction_confidence, etc.).
2. Apply multi-slot bonus: `+0.10` for a second slot hit, `+0.05` for a third.
3. Total is the candidate's `score`. Clipped to `[0, 1]`.

Status assignment (top candidate only):
- `auto_confirm` if `score >= AUTO_CONFIRM_SCORE_MULTI` (default 0.80, multi-slot) or `score >= AUTO_CONFIRM_SCORE_SOLO` (default 0.90, single slot), AND no image-text disagreement at genus level.
- `needs_review` if `score >= REVIEW_FLOOR` (default 0.30), or if image-text disagreement exists at any score.
- `needs_id` otherwise.

The image-text disagreement rule is load-bearing: if text channels converge on `Geranium` but PlantNet top is `Pelargonium`, the observation must hit the review queue even when the text-slot score is high. PlantNet is the only signal that does not flow through the LLM's parse decision.

Pure deictic back-reference (`is_deictic` and `attach_to_previous`, no identifier form, no identity claim): the resolver does no identification work for it, but it still emits **one rank-1 candidate** with `status = needs_id` and a null identity. It must not return an empty candidate list - `write_inventory` builds one observation per rank-1 candidate (`JOIN candidates ... ordinal = 1`), so a mention with no candidate row produces no observation and the sighting plus its spoken `count` is lost silently. The empty-identity candidate routes the mention to the unknown queue. (Earlier behaviour returned `[]` here; that was the silent-drop bug - see journal 2026-05-17.)

Reconsider (REQ-034) is a second LLM pass. Whether it fires is decided by
`should_reconsider()` in `pipeline/resolve.py`, gated by three code constants
(`RECONSIDER_SKIP_CONFIDENCE` 0.75, `RECONSIDER_LOW_CONFIDENCE` 0.5,
`RECONSIDER_PLANTNET_STRONG` 0.6). When it fires, the prompt branches on
whether the prior answer had a genus:
- `pipeline/prompts/reconsider.md` - non-null prior (LLM previously named a plant). Confirm / refine / escape decision with burden-of-proof framing.
- `pipeline/prompts/reconsider_null.md` - null prior (LLM emitted no identity). The prompt allows lifting the null only through one of three escalation paths; the thresholds for these live in the prompt text, not in code constants:
  - Path 1 (structured): a GBIF EXACT match or an unambiguous Wikipedia P225 link for the spoken form.
  - Path 2 (visual): PlantNet top-1 >= 0.75 commits genus + species; top-1 >= 0.6 with two of the top-3 sharing a genus commits genus only.
  - Path 3 (discourse): a `stable` or `canonical` anchor in `prior_local_resolutions` matching the mention's surface-form family.
  - If none apply the prompt returns `keep_null`.

Anti-abstention rule in Mode B: global ambiguity is not by itself a reason to return null. The resolver still ranks candidates and assigns a status; uncertainty is the editor's problem, not the resolver's. This rule was restored after an iteration in E-11 where over-abstention was hiding recoverable mentions (see journal).

Reconsider output feeds back into the candidate list as the `llm_reconsider` channel and triggers a re-score.

### 5.6 locate_in_frame (REQ-008, writes to `placements`)

In pipeline order locate runs *before* validate (it is documented after resolve
only because resolve and validate are conceptually paired). The bbox it writes
is what validate crops the PlantNet image to.

Runs on the run's timestamped mentions - observations do not exist until
`write_inventory`. For each mention with a `video_ts_s`:
1. Extract one frame at `video_ts_s`. With `-dtw` word timestamps (§5.1) that moment is when the speaker named the plant; the speaker keeps the camera on the plant while naming it, so the frame shows the named plant.
2. VLM call to `VLM_BASE_URL` with the frame and the `pipeline/prompts/locate.md` prompt. Gemma returns `box_2d` as `[y1,x1,y2,x2]` integers 0..1000 (descaled and reordered to normalised `[x,y,w,h]`), a `label`, a `match_level`, and `alternatives`; a missing box is treated as not-locatable.
3. Insert a `placements` row keyed to `mention_id`. `source='vlm'` if a box was returned, `source='fallback'` if null. The VLM's `label`, `match_level`, `alternatives` are stored in `vlm_label` / `vlm_match_level` / `vlm_alternatives`. `write_inventory` later back-fills `observation_id`.
4. Bbox is rendered as-is at render time; fallback rows get bottom-third placement.

VLM choice is configurable. Gemma 4 is multimodal - the same llama-server serves
LLM and VLM when launched with `--mmproj` (the default `VLM_BASE_URL` /
`VLM_MODEL` fall back to the LLM values). User can later override bbox in the
editor (`source='manual'`).

### 5.7 render (REQ-008, REQ-019, REQ-029) - pipeline 2  [DROPPED 2026-05-17 - retained for history]

The render stage and the `pipeline/render.py` filter-graph code were dropped
with pipeline 2 (see section 1). The description below is kept for history;
no render job type exists and the `renders` / `render_labels` tables were
removed in migration 0006.

Runs as a render job, triggered by the user. Reads:
- Source video by `runs.video_id` -> `videos.sha256` -> file in `VIDEOS_DIR`
- `placements` joined to `plant_observations` joined to `plants` joined to `locations`
- Render options from `jobs.render_opts`

Produces:
- Annotated mp4 at `plant-labels/<stem>-<render-id>.mp4`
- One `renders` row with settings
- One `render_labels` row per drawn label, capturing frozen position + label text

Render uses ffmpeg with `drawtext` filters driven by a generated filter graph:
- For each placement: `drawtext` with `enable=between(t,start,end)`, position derived from bbox (text just below the bbox), alpha animated for fade in/out
- `source='fallback'` placements: pinned to bottom-third
- `OVERLAY_STATS` fields: additional `drawtext` regions, location field shows placeholder text (`Location N @ MM:SS`) for segments where `location_id` is still NULL
- `-an` mutes original audio

Each `drawtext` written corresponds to one `render_labels` row inserted in the same transaction as the mp4 file write completes. Filter graph generation is in `pipeline/render.py`. Tests assert the filter graph's textual content.

### 5.8 write_inventory

Inserts rows transactionally:
1. `runs.status = 'in_progress'` at stage start.
2. Insert `mentions`, `location_events`, `candidates`, `discourse_clusters` rows. Editor-triggered correction events upsert `known_corrections` rows synchronously (not part of ingest writes).
3. Materialise `plant_observations` from mentions + top candidates: `plant_id` = top-candidate's `(genus, species, cultivar)` row (lookup-or-create in `plants`), `status` = top-candidate's resolver status, `identification_confidence` = top-candidate's score, `extraction_confidence` inherited from the mention.
4. `recompute_inventory(touched_location_ids)` and `recompute_presence(...)`.
5. `runs.status = 'live'`, `completed_at = now()`.

Any failure rolls back the transaction; `runs.status = 'failed'` is set on the existing row.

---

## 5a. Background worker (REQ-020)

A single worker consumes the `jobs` table. Started by `garden serve` (in the same process via `asyncio.create_task`) or standalone via `garden worker`.

```python
def run_worker(stop, settings):          # runs on a dedicated daemon thread
    recover_crashed_jobs(...)             # once at startup
    while not stop.is_set():
        # The ingest pipeline is minutes of blocking work (whisper, LLM, VLM,
        # PlantNet). It runs on this worker thread, not the event loop, so the
        # web server keeps serving pages during an ingest (journal 2026-05-17).
        ran = process_next_job(settings)
        if not ran:
            stop.wait(2)                  # interruptible idle poll

async def worker_loop():                  # async entry point for the lifespan
    stop = threading.Event()
    thread = Thread(target=run_worker, args=(stop, settings), daemon=True)
    thread.start()
    try:
        while thread.is_alive():
            await asyncio.sleep(2)
    finally:
        stop.set()
        await asyncio.to_thread(thread.join)
```

`process_next_job` claims the oldest queued job and runs it; it opens its own SQLite connection because a connection must not cross threads. `process_job` wraps `run_ingest` in `except Exception` - a stage failure is recorded on the job/run and the loop keeps draining.

Properties:
- **Single worker** - the queue is sequential. The DGX Spark can't really parallelise multiple ingests anyway (LLM/VLM/Whisper compete for GPU). Keeps the design tiny.
- **Runs off the event loop** - the poll loop runs on a dedicated **daemon thread** (not `asyncio.to_thread`, which is for one-off offloads and cannot be cancelled - see journal Challenges 2026-05-17). `garden serve` keeps serving pages during an ingest. The DB is in WAL mode so the worker thread's writes and request threads' reads do not block each other.
- **Clean shutdown** - on Ctrl-C / shutdown the lifespan sets the thread's stop `Event`. An idle worker exits within one poll interval; an in-progress ingest finishes its current job first (the pipeline is not interruptible mid-stage). The thread is a daemon, so a wedged worker can never block process exit.
- **Crash recovery** - on worker startup, any job not in `queued`, `done`, or `failed` is moved to `failed` with `error = "worker restarted mid-stage"`. The user can retry from the editor.
- **Retry semantics** - retrying a failed job creates a new `jobs` row that references the same `run_id`. Stages that already completed (transcript, mentions, locations) are skipped by reusing the data on the `runs` row.
- **Non-blocking** - no `awaiting_*` states. Jobs go straight from `queued` to `done` (or `failed`). Location naming and observation review happen in the editor at the user's pace.
- **Progress events** - each stage updates `stage_progress` (stage-step: `stage_index / 6`), `message`, `updated_at`. The web app polls or subscribes via SSE on `/jobs/{id}/events`.

---

## 6. Web app (REQ-001, REQ-012, REQ-013, REQ-020)

FastAPI + Jinja2 templates + a small amount of vanilla JS (no SPA, no build step). Tailscale-friendly bind to `0.0.0.0`.

### Routes

The live route set, grouped by area. Render/compile routes were dropped with
those pipelines (2026-05-17). Routes named in earlier drafts but not built -
`/known-genera`, `/known-corrections`, `/conflicts/{id}/resolve`,
`/plants/{id}/archive*`, `/merge`, `/runs`, `/quota`, `/healthz` - are not
listed; the garden-context memory and run history are still backlog (T-23b,
T-34). PlantNet quota is surfaced as a nav banner, not a page.

Ingest + jobs (REQ-001, REQ-020):
```
GET  /upload                    upload form (device tab + videos-folder tab)
POST /upload                    accept the file / folder pick, return the pre-flight confirm page
POST /jobs                      create the ingest job (after the confirm page)
GET  /jobs                      job list with status, stage, progress
GET  /jobs/{id}                 job detail page
GET  /jobs/{id}/events          SSE stream of progress updates
POST /jobs/{id}/retry           retry a failed job (reuses prior stage outputs)
POST /jobs/{id}/cancel          cancel a queued job
GET  /runs/{id}/transcript      the run's transcript view
```

Browse (REQ-012):
```
GET  /                          dashboard - count tiles, scorecard, zone table
GET  /scorecard                 collection scored vs institutional benchmarks
GET  /scorecard/threatened      the threatened plants in the collection
GET  /diversity/regions         the 9 TDWG botanical continents drill-down
GET  /diversity/monotypic       plants in worldwide-monotypic genera (REQ-062)
GET  /diversity/taxonomy        families + deepest genera + monotypic (REQ-063)
GET  /plants                    sortable master plant table
GET  /plants/{id}               plant detail across zones, with a photo gallery
GET  /locations                 zones, with per-zone plant + species counts
GET  /locations/{id}            one zone's plant table
GET  /locations/{id}/walk       step through one zone's observations one at a time
GET  /search                    find plants by name or note
GET  /frames/{run_id}/{ts_ms}   sample frame from the source video at a timestamp
```

Review queues + editor (REQ-013, REQ-037):
```
GET  /glance                    auto_confirm observations, skim view
GET  /review                    needs_review queue
GET  /unknown                   needs_id queue
GET  /mentions/{id}             the mention page - candidates, evidence, edit tools
GET  /observations/{id}/placement   the bbox-redraw tool for one observation
GET  /segments                  unnamed location_segments; name each one (REQ-007)
POST /segments/{id}/name        name a segment; cascades + recompute (REQ-007)
POST /plants/{id}/edit          edit identity (genus/species/cultivar/common/family/notes)
POST /observations/{id}/edit    edit count / timestamp / confidence
POST /observations/{id}/delete  delete an observation
POST /observations/{id}/looks-wrong   demote auto_confirm -> needs_review
POST /observations/{id}/mark-unknown  status -> needs_id
POST /observations/{id}/pick-candidate    pick one of the resolver's candidates
POST /observations/{id}/pick-plantnet     pick one of the PlantNet candidates (after a redraw)
POST /observations/{id}/save-bbox         save a hand-drawn crop box (redraw step 1)
POST /observations/{id}/redraw-bbox       re-run PlantNet on the saved crop box (redraw step 2, REQ-005)
POST /observations/{id}/nudge-frame       move the placement frame timestamp (T-27c; no re-ID)
POST /observations/{id}/reattribute       re-point to a different plant identity
POST /observations/bulk-reattribute       re-point several observations at once
POST /observations/{id}/move-zone         move an observation to a different zone
                                          (form: location_id, optional redirect_to;
                                           offered on the plant page and the
                                           mention editor)
POST /locations/{id}/rename     rename a zone; cascades + recompute
GET  /manual-add                manual-add form (REQ-013); ?near_obs={id} anchors
                                it to a video frame next to an observation (T-29a)
POST /manual-add/upload         stage an uploaded photo and show it back (no PlantNet)
POST /manual-add/identify       PlantNet-identify an already-staged photo (by token)
GET  /manual-add/staged/{token} serve a just-uploaded photo so the form can show it
POST /manual-add                create the manual observation (identity, or a picked
                                plant, or none = an Unidentified needs_id observation)
POST /shuffle-photos                  reshuffle every plant and zone thumbnail (T-60)
```

Thumbnail selection lives in `garden_inventory/frames.py` -
`plant_frame_refs` / `zone_frame_refs` give one representative frame per
plant / zone for the dashboard, `/plants`, the zone page, the diversity
page, and the threatened list. The default is the most recent framed
observation; a `thumbnail_observation_id` saved on `plants` / `locations`
(migration 0007) overrides it when the shuffle button is used.

### Upload + ingest flow

1. `/upload` shows two tabs: "Upload from device" (file picker - phone-friendly) and "From videos folder" (lists files in `VIDEOS_DIR`, badging any already ingested)
2. Submit -> the server hashes the file (or computes the hash for a file already in place), runs the heuristic PlantNet pre-flight estimate, and shows the confirm page: estimated cost, today's quota, a duplicate-video warning if the hash matches an existing run, and the ingest-mode radio (Add or Update / Full Survey)
3. Confirm -> a `jobs` row is created (`status=queued`), the user is redirected to the job list
4. The job detail page shows progress until `done` or `failed`. After `done`, the new observations are in the three review queues.

### Dashboard

- Top tiles: total genera / species / cultivars / plants
- Curatorial diversity metrics (REQ-012, replaces Shannon/Simpson - changed 2026-05-17): **Taxonomic Breadth** (distinct families + genera), **Geographical Span** (distinct TDWG Level-1 native regions), **Anthropogenic Density** (species / `GARDEN_AREA_SQM`). The metrics are computed by `garden_inventory/biodiversity.py` from the inventory rows plus the `plants.family` and per-plant native-region data.
- Family is sourced from GBIF (`species/match` -> `family`), native regions from POWO (taxon distribution `natives`, TDWG L1). Both are fetched once per taxon, cached in `lookup_cache`, and stored on the plant.
- Genus world species count (REQ-062) is sourced from the POWO genus taxon record: count `childNameUsages` of rank `SPECIES` with `taxonomicStatus = Accepted`. Fetched once per genus, cached in `lookup_cache` (channel `powo_genus`), stored on the plant as `genus_species_count`. A count of 1 means the genus is monotypic worldwide; NULL means POWO had no accepted-species data.
- Filter toggles: "currently visible only", min-confidence slider, include-superseded toggle
- Per-location panel: per-zone count (total individuals + distinct species), presence breakdown (visible / not_visible_this_season / possibly_gone / dormant)
- Plant rows display `display_name`, common name, count - sortable; no confidence or presence column (see REQ-012)
- Free-text search box matches across `common_name`, `display_name`, and `notes`
- Recent runs strip with status badges
- "Active jobs" widget showing any non-terminal jobs (link to job detail)

### Editor

All edits go through validated POST routes; a synchronous edit runs
`recompute_inventory` inline so counts stay correct. Locked fields (REQ-013)
render read-only (no input element).

The three-tier review surface (REQ-037) is `/glance`, `/review`, `/unknown` -
`auto_confirm`, `needs_review`, `needs_id` respectively. `/glance` is a skim
with a "Looks wrong" button that demotes a row into `/review`. The review and
unknown cards link to the **mention page** (`/mentions/{id}`), which is the
main editing surface: the sample frame, the resolver's ranked candidates with
per-channel evidence (text / image / garden context), and the edit tools -
pick a candidate, redraw the bbox and re-run PlantNet, pick a PlantNet
candidate, mark unknown, re-attribute, edit identity.

The redraw tool (`/observations/{id}/placement` + `POST .../redraw-bbox`)
re-runs PlantNet on the new crop and writes fresh `plantnet_candidates`; it
does not re-run the resolver. The fresh results show in a pickable "PlantNet
candidates" section on the mention page, which sorts above the resolver's
Candidates list after a redraw.

Manual add (`/manual-add`, REQ-013) records a plant the ingest missed: an
optional photo PlantNet-identifies, then a confirmed identity and zone. The
observation lands on a shared "Manual additions" sentinel run (one sentinel
video, sha256 `__manual__`); an uploaded photo becomes the observation's
frame.

The cross-run garden-context memory (REQ-039, REQ-040) has no editor pages
yet - `/known-genera` and `/known-corrections` are backlog. The memory is
computed and used during ingest; it is just not yet browsable.

### Offline phone viewer export (REQ-048, T-81)

`garden export-viewer [--out PATH]` produces a static, installable offline PWA
copy of the inventory - a folder the user opens on an Android phone and adds to
the home screen, browsable with the Spark powered off. It is a pure read of the
database and the image caches; it never writes `garden.db` and never runs the
pipeline, so the NO RE-INGEST rule does not gate it.

`garden_inventory/export_viewer.py` builds the folder:

```
viewer/
  index.html                app shell
  app.js  app.css           vanilla-JS client (no framework, no CDN)
  data.json                 the frozen inventory snapshot
  manifest.webmanifest      PWA manifest + icons -> "Add to Home Screen"
  sw.js                     service worker, precaches every file for offline
  icons/                    PWA icons
  img/thumb/<plant_id>.webp   320 px list thumbnails
  img/detail/<plant_id>.webp  640 px detail images
```

**Data (`data.json`).** Computed at export time from the same helpers the live
routes use, so the numbers match the dashboard exactly:

- `collection` - the count tiles (genera / species / cultivars / plants / zones).
- `metrics` - `biodiversity.metrics(rows)` (families, genera, regions, species, density).
- `scorecard` - the summary figures from `biodiversity.scorecard(rows)`.
- `zones` - one entry per location: name, `biodiversity.zone_counts` figures, and its plant list (plant id, display name, common name, family, count).
- `plants` - every plant with a live observation (matching `/plants`, T-56): id, display name, genus/species/cultivar, common name, family, IUCN category, per-zone counts, whether an image was emitted.
- `generated_at` - the export timestamp.

Rows come from `routes/dashboard.py:_inventory_rows(conn, visible_only=False,
min_conf=0)`; the plant list from the `/plants` query. No secrets are written -
the PlantNet key is never read; only `garden_area_sqm` (already public on the
dashboard) is used, to compute the density metric.

**Images.** For each plant the snapshot is resolved with
`frames.plant_frame_refs` (pinned user photo > chosen thumbnail > most-recent
framed observation), which yields a `/frames/{run}/{ts_ms}` or
`/observation-photos/{id}` URL. The exporter maps that URL back to a file on
disk (the frame cache under `data/frames/<run>/glance/`, extracting from the
source video if the frame is not cached, mirroring the `GET /frames` route; or
the upload file for a pinned photo) and re-encodes it to two WebP sizes with
Pillow - 320 px thumbnail (`img/thumb/<plant_id>.webp`), 640 px detail
(`img/detail/<plant_id>.webp`). Each zone gets one 640 px banner
(`img/zone/<index>.webp`) from its own `frames.zone_frame_refs` snapshot, keyed
by the zone's position in the sorted list. A plant or zone with no resolvable
source is emitted without an image and the client shows a pressed-leaf SVG
placeholder. On the live dataset (~269 plants, 9 zones) the image bundle is
~20 MB; WebP saves ~20-25% over JPEG at equal quality and every current Android
browser renders it.

**Typography.** The same self-hosted faces as the main app (Fraunces display,
Inter body, DM Mono for data/labels) are copied from `static/fonts/` into
`viewer/fonts/` and referenced by `@font-face`, so the viewer is fully styled
offline with no font CDN. The visual identity is a herbarium-plate treatment -
warm paper ground, foliage + bark accents, a serif display face - deliberately
not the flat single green of an unstyled page. Both light and dark themes are
defined at the token level.

**Reports.** The viewer carries the same analytical views as the web app. A
shared module `garden_inventory/reports.py` holds the pure computations - the
family-coverage-by-order grid (`order_coverage` / `taxonomy_breakdown`), the
deepest genera, the monotypic set, the native-region grouping (`region_groups`),
and the threatened-taxa list (`threatened_plants`). These were lifted out of the
`/diversity/taxonomy`, `/diversity/regions`, `/scorecard/threatened`, and
`/report` routes, which now call the shared module - so the exporter and the web
app produce identical report data from one source of truth. The exporter writes
a `reports` block into `data.json`, and each plant gains `order` (derived from
its family via the APG reference - there is no order column), `native_regions`,
a `monotypic` flag, its `notes` (the plant note), and `obs_notes` (per-sighting
notes with their zone). The viewer shows notes read-only on the plant card.

**Client.** Four tabs - Garden (a specimen-photo strip, count tiles, metrics,
scorecard summary), Zones (each zone as a photo-banner card with its counts and
its plants), Plants (client-side name search -> a detail card with the full
Order->Family->Genus->Species lineage, native-range chips, a monotypic chip,
per-zone counts, and the 640 px image), and Reports (full scorecard table,
threatened taxa, deepest genera, monotypic genera, native regions, families by
order). Read-only: no forms, no POST, no ingest. The specimen strip leads with
threatened taxa then samples the plant list at even strides so it spans A-Z
rather than clustering on one genus. The static assets ship as package data
under `garden_inventory/viewer_assets/` and are copied into the output folder;
the `sw.js` precache list is generated to include `data.json`, the fonts, and
every emitted image.

**Refresh** is manual: re-run `export-viewer` and reload on the phone. There is
no live sync to the Spark - that would defeat the offline goal.

---

## 7. Configuration (REQ-016)

All env vars loaded via `pydantic-settings`. `.env` next to the project root.

**`.env.example` in the repo root is the single source of truth for the
variable list and defaults.** Do not duplicate the list here - it drifts. See
REQ-016 for the canonical description of each variable.

Notes that are not obvious from `.env.example`:

- `VLM_BASE_URL` / `VLM_MODEL` fall back to the `LLM_*` values when unset.
- The three resolver score knobs (`AUTO_CONFIRM_SCORE_MULTI`, `AUTO_CONFIRM_SCORE_SOLO`, `REVIEW_FLOOR`) are the only resolver constants exposed as env vars. The reconsider gates (`RECONSIDER_SKIP_CONFIDENCE`, `RECONSIDER_LOW_CONFIDENCE`, `RECONSIDER_PLANTNET_STRONG`) and `PLANTNET_FLOOR` are code-only calibration in `pipeline/resolve.py` - see REQ-016 and journal 2026-05-15.
- `WHISPER_MODEL` carries a GGML-style filename that `whisper_model_name()` maps to a whisper-timestamped checkpoint (`ggml-large-v3-turbo.bin` -> `large-v3`) - see journal 2026-05-16.

### Launching the model server

The model server is launched separately from this app; the app reaches it via `LLM_BASE_URL` / `LLM_MODEL` (`.env`). Two backends are set up (switched to vLLM as the default 2026-07-12 after a thermal shutdown under llama.cpp - see journal):

**vLLM (current default, port 8000).** Via the spark-vllm-docker recipe:

```bash
~/vllm/spark-vllm-docker/run-recipe.sh gemma4-26b-a4b --solo
```

Serves `google/gemma-4-26B-A4B-it` (FP8 online quant). Vision on vLLM is unverified against a live ingest.

**llama.cpp (fallback, port 8060).** Remove `LLM_BASE_URL` / `LLM_MODEL` from `.env` to fall back. `scripts/launch-llm.sh` wraps:

```bash
~/llama.cpp/build/bin/llama-server \
  -m ~/.cache/huggingface/hub/<model>.gguf \
  --host 127.0.0.1 --port 8060 \
  -c 32768 -np 2 \
  -ngl 99 --jinja -fa on
```

---

## 8. Project layout

```
inventory/
├── README.md
├── STATUS.md
├── CLAUDE.md
├── pyproject.toml             # ruff, pytest, deps
├── .env.example
├── .gitignore                 # videos/, plant-labels/, data/, .env, __pycache__/
├── specs/
│   ├── requirements.md
│   ├── design.md
│   ├── tasks.md
│   └── journal.md
├── docs/
│   ├── glossary.md
│   └── runbook.md
├── migrations/
│   └── 0001_initial.sql
├── pipeline/                  # PRODUCTION parse + resolve (promoted from E-12)
│   ├── parse.py               # LLM parse + forward-cursor alignment
│   ├── resolve.py             # candidate build + slot scoring + reconsider
│   ├── discourse.py           # Double Metaphone clusters + anchor strength
│   ├── test.py                # end-to-end runner: parse + plantnet + resolve + carry + eval
│   ├── RUN.md                 # how to invoke test.py and read its outputs
│   ├── prompts/
│   │   ├── parse.md
│   │   ├── extract.md         # legacy two-job prompt, retained for reference only
│   │   ├── reconsider.md
│   │   └── reconsider_null.md
│   ├── plantnet/run.py
│   ├── transcribe/run.py
│   ├── eval/
│   │   ├── carry_truth.py
│   │   └── eval.py
│   ├── truth/ground_truth.md
│   └── outputs/{parse,resolve}/
├── experiments/               # E-01..E-12 retained for history; not source of truth
├── garden_inventory/          # FastAPI app + worker + inventory layer
│   ├── __init__.py
│   ├── cli.py                 # garden ingest, garden serve, garden worker
│   ├── config.py              # pydantic-settings
│   ├── db.py                  # connection, migrations, low-level ops
│   ├── models.py              # pydantic types passed between stages
│   ├── stages/                # app-layer wrappers around pipeline/
│   │   ├── hash.py
│   │   ├── transcribe.py
│   │   ├── parse.py           # thin wrapper calling pipeline.parse
│   │   ├── validate.py        # plantnet + gbif + wiki
│   │   ├── resolve.py         # thin wrapper calling pipeline.resolve
│   │   ├── locate.py          # VLM call
│   │   ├── inventory.py       # recompute_inventory, recompute_presence
│   │   └── orchestrator.py    # run_ingest(job): stage dispatcher with resume
│   ├── worker.py              # worker daemon thread, crash recovery
│   ├── biodiversity.py        # curatorial metrics + collection scorecard
│   ├── taxonomy.py            # GBIF family/IUCN + POWO native-region enrichment
│   ├── server.py              # FastAPI app factory, starts worker task
│   ├── routes/
│   │   ├── dashboard.py        # /, /search, /frames
│   │   ├── scorecard.py        # /scorecard, /scorecard/threatened
│   │   ├── diversity.py        # /diversity/regions
│   │   ├── locations_plants.py # /plants, /locations, zone walk, plant edit
│   │   ├── review.py           # /glance, /review, /unknown, /mentions, edit tools
│   │   ├── manual_add.py       # /manual-add (+ PlantNet identify)
│   │   ├── segments.py         # /segments
│   │   └── jobs.py             # upload, queue, progress, SSE, transcript
│   └── templates/              # one .html per page + base.html, shared macros
├── tests/
│   ├── conftest.py             # fixture DB, fixture video
│   ├── test_parse_stage.py / test_parse_alignment.py
│   ├── test_resolve_stage.py / test_resolve_run.py
│   ├── test_garden_context.py  # discourse, known-genera, known-corrections
│   ├── test_inventory.py       # recompute, add/full-survey, presence
│   ├── one route test per page (test_glance.py, test_review_queues.py, ...)
│   └── fixtures/
│       └── tiny.mp4            # short test video, public-domain content
└── scripts/
    └── launch-llm.sh / dev-restart.sh
```

The `pipeline/` directory holds the production parse + resolve code (REQ-038), promoted from E-12. The `garden_inventory/stages/` layer is a thin app-side wrapper that calls into `pipeline/` rather than reimplementing it - keeps the resolver iterable in isolation via `pipeline/test.py` while the FastAPI app handles persistence, jobs, and HTTP.

---

## 9. Testing strategy

- **Unit** - each stage tested with hand-built inputs. LLM and PlantNet are mocked at the HTTP boundary.
- **Resolver scoring** - `pipeline/resolve.py` candidate scoring is unit-tested under each slot combination: text-only solo, text-only multi-channel, image-only, text+image agreeing, text+image disagreeing (must always demote to `needs_review`), all-three-slots, etc.
- **Discourse** - anchor strength transitions (`tentative` -> `supported` -> `stable` -> `canonical`); deictic mention inherits identity from the most recent stable anchor; relaxed-supported rule (single member at >= 0.7) holds.
- **Forward-cursor alignment** - deterministic given a fixed transcript + LLM output; cursor does not rewind; mentions whose spoken text is not found forward of the cursor land with `segment_id = NULL`.
- **Integration** - one end-to-end test against a tiny fixture video with mocked LLM/PlantNet/VLM/GBIF/Wikipedia responses; asserts DB rows match expected.
- **Property tests** - `recompute_inventory` invariants: idempotent, order-of-runs respected, no plants in untouched locations changed, manual edits preserved across recomputes.
- **No mocked DB**: tests use a real SQLite file in a tmpdir, with migrations applied. (Mirrors the saved feedback rule from prior projects.)
- **Pipeline eval** - `pipeline/eval/eval.py` against `pipeline/truth/ground_truth.md` is the integration-level regression for resolver quality. Run via `pipeline/test.py --run`. Top-1 accuracy is the headline metric; top-3 is tracked alongside because non-determinism produces 5pp top-1 swings run to run.

---

## 10. Open design questions

Resolved questions from earlier drafts are not kept here - see `journal.md`
for the decision history. Three were render-stage questions made moot when
render was dropped (`drawtext` Unicode handling, render performance, VLM
availability for label placement). The VLM is now live and drives the
`locate_in_frame` stage. The redraw-PlantNet scope is settled: a redraw
re-runs PlantNet on the new crop only and does not re-run the resolver
(section 6, Editor).

Still open:

1. **Channel weights inside the text slot** - currently uniform. Tune
   empirically once there is a larger ground-truth corpus; track per-channel
   hit rate in `pipeline/eval/eval.py` output.
2. **`pipeline/` vs `garden_inventory/stages/` boundary** - the design pins
   the import direction (app -> pipeline). Whether the pipeline modules
   eventually move under `garden_inventory/` once the resolver stabilises is
   an open call; do not break the import direction in the meantime.

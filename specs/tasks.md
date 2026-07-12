# garden-inventory - Tasks

> Status: APPROVED - in progress. Phase 0 + Phase 1 done; see [x] marks.
> Derived from `requirements.md` and `design.md`; last updated 2026-05-15
> Each task references the REQ-### it satisfies and lists its acceptance test.
> Tasks are ordered so the system is runnable as early as possible.

---

## How to use this file

- Work top-to-bottom within a phase. Mark completed tasks with `[x]`.
- A task isn't done until its acceptance test passes.
- If scope changes mid-task, update `requirements.md` and `design.md` first, then `journal.md`.

## Phases

- **Phase 0 - Pipeline** (DONE). The parse + validate + resolve code in `pipeline/`. Listed for context; do not redo.
- **Phase 1 - App scaffolding + ingest persistence**. SQLite schema, config, CLI, worker, FastAPI scaffolding, and thin app-layer wrappers around `pipeline/` that persist parse + resolve output to the DB.
- **Phase 2 - Editor and three-tier review UX**. Dashboard, glance/review/unknown queues, mention detail page with nav and search, all the per-row edit affordances including bbox redraw + PlantNet re-run.
- **Phase 3 - Render + compile pipelines**. DROPPED 2026-05-17 - the rendered-video output is not wanted. T-30..T-33b are obsolete.
- **Phase 4 - Polish and release prep**. README, fixtures, LICENSE, CI, eval regression.

---

## Phase 0 - Pipeline (DONE)

Listed here so future sessions know what is already built and where it lives. All references are `pipeline/*` unless noted.

- [x] **T-P01** - Parse stage with additive `forms` schema and forward-cursor segment alignment. `pipeline/parse.py`, `pipeline/prompts/parse.md`. [REQ-003, REQ-004, REQ-035]
- [x] **T-P02** - Validate stage: PlantNet image identification, GBIF fuzzy match, Wikipedia page lookup, all cached. `pipeline/plantnet/run.py`. [REQ-005, REQ-006, REQ-032]
- [x] **T-P03** - Discourse memory with Double Metaphone clustering and anchor strength rules. `pipeline/discourse.py`. [REQ-036]
- [x] **T-P04** - Resolver with slot scoring, multi-slot bonus, image/text disagreement rule, status assignment. `pipeline/resolve.py`. [REQ-033]
- [x] **T-P05** - Reconsider variants for non-null and null priors with mode precedence. `pipeline/prompts/reconsider.md`, `pipeline/prompts/reconsider_null.md`. [REQ-034]
- [x] **T-P06** - End-to-end runner: parse + plantnet + resolve + carry truth + eval. `pipeline/test.py`, `pipeline/eval/`. [REQ-038]
- [x] **T-P07** - Promotion from `experiments/E-12/` to `pipeline/`. Experiments retained as history. [REQ-038]

---

## Phase 1 - App scaffolding + ingest persistence

### T-01 - Project scaffolding [REQ-014, REQ-015, REQ-016] [x]
- `pyproject.toml` with deps: `fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`, `httpx`, `python-multipart`, `jinja2`, `rich`, `click`, `numpy`, `metaphone`, `pillow`, `whisper-timestamped`, `pytest`, `ruff` (transcription is whisper-timestamped, which pulls in `torch` + `openai-whisper` - see T-05 / journal 2026-05-16)
- Directory layout per design.md section 8, including `pipeline/` at project root and `garden_inventory/stages/` as thin wrappers
- `.gitignore`: `videos/`, `plant-labels/`, `data/`, `.env`, `__pycache__/`, `.venv/`, `*.egg-info/`, `experiments/*/raw/`, `pipeline/outputs/`
- `.env.example` with every env var from REQ-016: standard pipeline vars plus the 3 resolver score knobs (`AUTO_CONFIRM_SCORE_MULTI`, `AUTO_CONFIRM_SCORE_SOLO`, `REVIEW_FLOOR`). Reconsider gates and `PLANTNET_FLOOR` are code-only, not env vars - see REQ-016 / journal 2026-05-15.
- `scripts/launch-llm.sh` - wraps `llama-server` with a pinned model path (default Gemma 4 26B-A4B from `~/.cache/huggingface/hub/`), port 8060
- **Acceptance:** `pip install -e .` works in `~/Projects/.venv`; `import garden_inventory` and `import pipeline.resolve` both succeed; `scripts/launch-llm.sh` starts a llama-server that responds 200 on `GET /v1/models`

### T-02 - Config loader [REQ-016] [x]
- `garden_inventory/config.py` using pydantic-settings
- All env vars from REQ-016 with defaults including the 5 resolver knobs
- `VLM_BASE_URL` / `VLM_MODEL` default to `LLM_BASE_URL` / `LLM_MODEL` when unset
- **Acceptance:** unit test loads from a fake `.env`, asserts defaults applied, asserts resolver knobs flow through to imported `pipeline.resolve` constants

### T-03 - SQLite migrations [REQ-009, REQ-020, REQ-029, REQ-031] [x]
- `migrations/0001_initial.sql` covering:
  - Core: `videos`, `runs`, `jobs` (with `job_type` in ingest/render/compile), `locations` (with `normalised_name`), `location_segments` (with `ordinal`, nullable `location_id`), `plants` (genus/species/cultivar triple, unique on triple)
  - Parse outputs: `mentions` (with `reconsider_raw TEXT NULL`), `location_events`
  - Resolver outputs: `candidates`, `discourse_clusters`
  - External lookups: `lookup_cache`
  - Observations: `plant_observations` with `mention_id`, two confidences (`extraction_confidence`, `identification_confidence`), status enum (`auto_confirm|needs_review|needs_id|not_seen_this_run|superseded`)
  - PlantNet: `plantnet_candidates` with `mention_id`, `bbox_source`, `superseded_at`; `plantnet_quota`, `plantnet_queue`
  - Inventory layer: `count_conflicts`, `plant_presence` (with `archived` state, `is_archived_tagged`, `removed_on`), `inventory_state`, `plant_merges`, `known_corrections`
  - Placement layer: `placements` (bounding boxes; `renders` / `render_labels` / `compilations` / `compilation_items` were also created here but dropped in migration 0006 when the render pipeline was cut - see Phase 3 above)
- FTS5 virtual table on `plant_observations.notes` + `mentions.spoken_text`
- Indexes per design.md section 3
- `db.py` with connection helper and idempotent migration runner
- **Acceptance:** `garden init-db` creates the file with all tables; rerun is a no-op; FTS query returns expected matches; schema dump matches the design

### T-04 - Typed data models [REQ-003, REQ-005, REQ-018, REQ-033, REQ-036] [x]
- `models.py` with pydantic types matching the parse output (additive `forms`, `reference`, `contains_identity_claim`, two confidences) and the resolver output (`Candidate` with slots_hit + channel_evidence, `DiscourseCluster`, `LocationEvent`)
- Helpers: `Plant.display_name`, `Plant.rank`, `forms_label(forms)` for UI display
- **Acceptance:** unit tests for `display_name`: `Tulipa sp.`, `Lavandula angustifolia`, `Acer palmatum 'Bloodgood'`, `Tulipa 'Queen of Night'`; placeholder helper for unnamed segments produces `Location N @ MM:SS`; pydantic round-trips a sample mention with `forms.binomial_phrase=true, forms.cultivar_phrase=true`

### T-05 - Hash + transcribe stage [REQ-001, REQ-002, REQ-010] [x]
- `garden_inventory/stages/hash.py` - sha256
- `garden_inventory/stages/transcribe.py` - thin wrapper around the
  transcriber in `pipeline/transcribe/run.py`. ffmpeg audio extraction and the
  repetition-loop mitigation (`condition_on_previous_text=False`) are inherited
  from there. (The transcriber is whisper-timestamped - chosen in E-14,
  2026-05-16; an earlier faster-whisper wrapper was dropped 2026-05-15. See
  journal.)
- **Acceptance:** integration test transcribes a 5 s fixture, asserts segment count > 0

### T-06 - Parse stage wrapper [REQ-003, REQ-004, REQ-035] [x]
- `garden_inventory/stages/parse.py` - thin wrapper that calls `pipeline.parse.run(transcript, model, base_url)` and writes results to the DB
- Writes `mentions` rows (with `forms`, `reference`, `contains_identity_claim`, `extraction_confidence`, `video_ts_s`, `segment_id`, `ordinal`)
- Writes `location_events` rows
- Creates `location_segments` from the event stream
- **Acceptance:** end-to-end test against a fixture transcript produces byte-identical `mentions` JSON when compared with a direct `pipeline/test.py --run --resolve-only` invocation on the same transcript

### T-07 - Location segment linking [REQ-004, REQ-007] [x]
Location linking runs inline inside the parse stage's persistence step
(design.md 5.3) - it is not a separate module or a second pass. T-06's
`garden_inventory/stages/parse.py` already implements it: `normalise_location_name`
(trim, lowercase, strip a leading article), `_get_or_create_location` (look up
or create a `locations` row by `normalised_name`), and `_build_segments`
(named events -> segments with `location_id`; the leading gap and the
no-events case -> `location_id = NULL`). T-07 is the verification of that
behaviour, not new code.
- **Acceptance:** unit tests in `tests/test_parse_stage.py`:
  - "greenhouse" creates a Greenhouse row
  - Subsequent "the greenhouse" links to the same row
  - "Greenhouse" (case difference) links to the same row
  - Null / no name -> `location_id = NULL` segment (placeholder)

### T-08 - PlantNet stage wrapper [REQ-005, REQ-006] [x]
- `garden_inventory/stages/validate.py` - PlantNet half: frame extraction, sharpness pick, API POST, runs against every timestamped mention
- Writes `plantnet_candidates` rows with `bbox_source='original'`, `mention_id`, `is_selected=1` on top per the floor rule
- Quota tracking (`plantnet_quota`) and queue (`plantnet_queue`)
- **Acceptance:** mocked PlantNet response inserts candidates with `is_selected=1` on top; over-limit case writes to queue; cache hit on second invocation makes no HTTP call

### T-08a - GBIF + Wikipedia validation [REQ-032] [x]
- `garden_inventory/stages/validate.py` - GBIF and Wikipedia halves: per-mention parallel HTTP calls
- Both backed by `lookup_cache` (channel + query is the PK); survives across runs
- Writes results into `candidates.channel_evidence` JSON via the resolver wrapper (T-08c), not directly
- **Acceptance:** unit tests with mocked HTTP show cache hit on second call; missing API returns are tolerated (logged, no exception); a known surface form ("Lavandula angustifolia") matches in both GBIF and Wikipedia fixtures

### T-08b - Add a `run()` entry point to `pipeline/resolve.py` [REQ-033, REQ-034, REQ-036] [x]
Architecture note (corrected 2026-05-15 - see journal): resolve and discourse
are NOT two separate stages. `pipeline/resolve.py` walks mentions in `ordinal`
order; a single `DiscourseMemory` (from `pipeline/discourse.py`) is shared
across the walk and mutated by each `resolve_mention()` call as it commits.
Earlier resolutions become anchors for later phonetically-similar mentions.
The "discourse half / resolver half" split in the earlier task draft did not
exist in the promoted code.

`pipeline/resolve.py` currently exposes only `resolve_mention()` (per-mention,
needs an httpx client + dir paths) and a click `main()`. This task adds a pure
`run()` function so the app layer can call it without going through the CLI:
- `run(mentions, e03_dir, model, base_url) -> list[dict]` - constructs the
  shared `DiscourseMemory`, walks mentions in order building the `nearby`
  window with prior resolutions injected, calls `resolve_mention()` per
  mention, returns the per-mention result dicts plus the discourse dump.
- `main()` is refactored to call `run()` (port-and-trim, like `parse.run()`).
- **Acceptance:** `run()` over a fixture mention stream returns the same
  per-mention results as the equivalent `pipeline/resolve.py` CLI invocation;
  a stream where the speaker says "lavender" three times yields a discourse
  cluster reaching `supported`; a deictic follow-up inherits from the most
  recent stable anchor.

### T-08c - Resolve stage wrapper [REQ-033, REQ-034, REQ-036] [x]
- `garden_inventory/stages/resolve.py` - one stage. Calls `pipeline.resolve.run()`
  (T-08b) over the run's mentions, then persists the output.
- Writes `candidates` rows for top-N (default 3) per mention with `score`,
  `slots_hit`, `channel_evidence`, `ordinal`
- Sets `status` on the top (ordinal=1) candidate per REQ-033
- Writes `discourse_clusters` rows from the discourse dump (`anchor_strength`,
  `member_mention_ids`, `normalised_forms`, `phonetic_codes`)
- Writes the reconsider LLM's literal JSON output to `mentions.reconsider_raw`
  when reconsider fires
- **Acceptance:** end-to-end test against a fixture (transcript + mocked
  PlantNet/GBIF/Wikipedia responses) produces candidate rows and
  discourse_clusters rows matching the equivalent `pipeline.resolve.run()`
  output; image-text disagreement fixture yields `status='needs_review'` on
  the top candidate regardless of score

### T-08d - Garden-context channels: known-genera + known-corrections [REQ-039, REQ-040] [x]
- Extend `pipeline/resolve.py` with two channels in the garden-context slot: `known_genera` (membership check against the `known_genera` view) and `known_corrections` (lookup by `(spoken_normalised, phonetic_code)` against `known_corrections` table)
- Membership and correction-match contributions follow REQ-039/REQ-040 scoring rules: tiebreakers, never promotions above the speaker's specificity ceiling
- Slot rename: the third slot's name changes from `discourse` to `garden_context` everywhere (`pipeline/resolve.py` constants, `slots_hit` JSON keys, eval tooling)
- Editor side: record a `correction_event` whenever the user picks a non-top candidate (T-27), redraws bbox + accepts result (T-27a), or types a different name (T-23). Upsert to `known_corrections` synchronously inside the same handler.
- **Acceptance:**
  - Resolver test: a mention scoring text=Callitris (weak), image=Callistemon (weak), with Callitris in `known_genera` -> Callitris auto_confirms via text + garden_context multi-slot. Callistemon stays solo-slot.
  - Resolver test: a mention scoring text=Geranium, image=Pelargonium, with a `known_corrections` row `(spoken_normalised="geranium", phonetic_code=..., chosen=Pelargonium, count=4)` -> Pelargonium gets the garden-context channel; resolver routes to `needs_review` with Pelargonium top.
  - `known_corrections` row count increments by 1 each time the editor records a correction event for the same surface form + chosen identity.
  - Speaker-ceiling test: single-token mention "brachychiton" with 4 confirmed Brachychiton in `known_genera` -> top candidate is `Brachychiton sp.`, not a specific species (the prior cannot promote).

### T-09 - VLM positional labelling [REQ-008] [x]
- `garden_inventory/stages/locate.py` - per-mention frame extract, POST to `VLM_BASE_URL`, parse Gemma `box_2d`. Runs on mentions, not observations (observations do not exist until write_inventory); writes `placements.mention_id`, write_inventory back-fills `observation_id`.
- Insert one `placements` row per timestamped mention: `source='vlm'` when a box returned, `source='fallback'` when null or the VLM errors (locate never blocks the pipeline).
- `pipeline/prompts/locate.md` holds the prompt (ported from E-02).
- Gemma 4 is the VLM - the same llama-server serves it when launched with `--mmproj` (scripts/launch-llm.sh updated). The earlier "no VLM endpoint / fallback-only" scoping is obsolete (journal 2026-05-15).
- **Acceptance:** mocked VLM response inserts a placement with bbox + `source='vlm'`; null response inserts placement with null bbox + `source='fallback'`; a VLM error yields a fallback, not a crash; `gemma_box_to_xywh` converts the canonical corner-corner box and rejects degenerate input.

### T-09b - PlantNet identifies the VLM bbox crop; reorder locate before validate [REQ-005, REQ-006] [x]
> Added 2026-05-15 after a real ingest showed false-positive reviews. See journal Decisions 2026-05-15 "PlantNet identifies the VLM bbox crop". **This is the next session's first task** - it improves resolution quality directly.
- Reorder the ingest pipeline so `locate` runs before `validate`: transcribe -> parse -> **locate** -> **validate** -> resolve -> write_inventory. locate and validate are independent; resolve consumes both. Update `orchestrator.py`'s `_STAGES` table and the stage sequence in `run_ingest`.
- Update `_stage_done` checkpoint logic for the new order (each stage still checks its own output table; the order of the checks changes).
- `validate.py` `run_plantnet`: for each mention, read its `placements` bbox; crop the extracted frame to that box (Pillow) before `identify()`. When a mention has only a `fallback` placement (null bbox), send the full frame as today - locate never blocks, so a missing box must degrade gracefully.
- Update the `jobs.status` enum order note and design.md 5.4/5.5 stage tables to match the reorder.
- Update affected tests: `test_orchestrator.py` stage-order assertions, `_stub_stages` ordering, `test_validate_plantnet.py` (crop path).
- **Acceptance:** a real or mocked ingest where the bbox isolates the plant - PlantNet receives the crop, not the full frame; a mention with a `vlm` placement sends a cropped image; a `fallback` placement sends the full frame; orchestrator runs locate before validate and both before resolve; the "strawberry plant" class of false-positive review (text says Fragaria, full-frame PlantNet says Rhipsalis from a different plant in shot) no longer occurs because PlantNet sees only the strawberry.

### T-10 - Inventory recompute [REQ-009, REQ-010, REQ-011, REQ-017] [x]
- `garden_inventory/stages/inventory.py` - `recompute_inventory(location_ids)` per design.md section 4
- `recompute_presence(location_ids)` driven by `NOT_VISIBLE_DAYS` / `POSSIBLY_GONE_DAYS`
- Status enum on `plant_observations` includes the resolver-set values (`auto_confirm|needs_review|needs_id`) and the inventory-set values (`not_seen_this_run|superseded`). Resolver and inventory layers do not overwrite each other's states.
- Add-or-Update mode: count differences write to `count_conflicts`; repeated mentions (same count) and unquantified mentions for known plants are presence-refresh only
- Full Survey mode: replace counts; species in covered locations not seen this run flagged `not_seen_this_run`
- User-tagged presence states (`dormant`, `archived`) are sticky: `recompute_presence` does not auto-demote them. Positive observations on an `archived` (plant, location) do not auto-unarchive; they create an un-archive prompt (REQ-041, T-23b).
- **Acceptance:** property tests:
  - Idempotent
  - Untouched locations unchanged
  - Manual edits survive recompute
  - Add-or-Update: matching count -> no conflict, no new observation, `last_seen` refreshed
  - Add-or-Update: unquantified mention for known plant -> no conflict, no new observation, `last_seen` refreshed
  - Add-or-Update: differing count -> conflict row created, inventory unchanged
  - Add-or-Update: new (plant, location) -> observation inserted
  - Full Survey: missing species flagged `not_seen_this_run`
  - Presence transitions correct at the configured thresholds
  - Resolver `needs_review` status is preserved across `recompute_inventory`

### T-11 - Biodiversity calculator [REQ-012] [x]
- **Superseded 2026-05-17.** Shannon H' / Simpson D were removed - they need population evenness, which a one-specimen-per-species collection does not have. `biodiversity.py` now computes the Curatorial Diversity Framework (`metrics()` + `zone_counts()`): Taxonomic Breadth, Geographical Span, Anthropogenic Density. Family is sourced via GBIF and native regions via POWO by the new `garden_inventory/taxonomy.py`. See journal 2026-05-17 and REQ-012.
- (Original: `biodiversity.py` - Shannon H' and Simpson D at species and cultivar granularity, with a confidence-threshold exclusion.)

### T-42 - Collection scorecard [REQ-042] [x]
- `biodiversity.scorecard()` - scores the collection against institutional benchmarks: taxa-to-plant ratio, phylogenetic families, pure-species share, threatened taxa.
- `garden_inventory/taxonomy.py` `iucn_category()` - IUCN Red List status via GBIF (mirrors the Red List; no token). `migrations/0004` adds `plants.iucn_category`.
- `routes/scorecard.py` + `templates/scorecard.html` - the `/scorecard` page with the benchmark table. Dashboard shows a summary block linking to it.
- **Acceptance:** known-input tests on each benchmark (ratio, pure-species share, threatened count, family target); `/scorecard` renders; the dashboard summary appears.

### T-12 - Pipeline 1 orchestrator [REQ-001, REQ-020] [x]
- `garden_inventory/stages/orchestrator.py` - `run_ingest(job)` dispatches stages in the order: transcribe -> parse -> validate (PlantNet + GBIF + Wiki) -> resolve (discourse + candidates + reconsider) -> locate -> write_inventory
- Each stage updates `jobs.status`, `stage_progress`, `message`
- Stage failures roll back the run's transactional writes; mark run + job `failed` with stage name
- No render step; pipeline ends after `write_inventory`
- **Acceptance:** end-to-end test on a fixture video with mocked LLM/VLM/PlantNet/GBIF/Wiki; `inventory_state` rows match expected; no mp4 produced; on injected mid-stage failure the job is marked `failed` with the right stage name and no partial writes remain

### T-13 - CLI entry points [REQ-001] [x]
- `cli.py` using click
- `garden init-db`, `garden ingest <video> [--mode add_or_update|full_survey] [--yes]`, `garden serve`, `garden worker`
- `--yes` skips the pre-flight confirmation
- **Acceptance:** `garden ingest videos/test.mp4 --yes --mode add_or_update` runs end-to-end against mocked services, writes to a tmpdir DB

### T-14 - Job state machine + crash recovery [REQ-020] [x]
- `worker.py` - `worker_loop()`, status transitions, crash recovery (on startup, mark in-flight jobs as failed with stage name)
- Retry: a new `jobs` row referencing the same `run_id` reuses prior persisted stage outputs (transcript, mentions, candidates, plantnet_candidates) by reading from the DB rather than re-running upstream stages
- **Acceptance:** test creates a queued ingest job, worker runs it, status progresses through every stage; kill mid-stage and restart -> marked failed with stage name; retry resumes from the failed stage without re-running earlier ones

### T-15 - Worker started by `garden serve` [REQ-020] [x]
- `server.py` launches `worker_loop()` as `asyncio.create_task`; cancels on shutdown
- `garden worker` runs the loop standalone
- The worker runs on a dedicated **daemon thread** (`run_worker`) with a `threading.Event` stop flag (changed 2026-05-17) so the blocking ingest pipeline does not freeze the web server's event loop and shutdown does not hang; `process_next_job` opens its own DB connection per thread.
- **Acceptance:** `garden serve` picks up a pre-queued job; the web app stays responsive during an ingest; Ctrl-C returns the prompt (immediately when idle, after the current ingest when one is running).

---

## Phase 2 - Web app: editor and three-tier review UX

### T-16 - FastAPI scaffolding [REQ-012, REQ-020] [x]
- App factory, Jinja2 templates, static dir
- Top nav on every page: `Dashboard | Scorecard | Upload | Jobs | Review N | Unknown K | Segments J | Quota` plus global search box (T-22f). (The "Renders" item was removed 2026-05-17 with the render pipeline.)
- Mobile-friendly base layout (system fonts, dark/light auto)
- `/healthz` returns DB connection status
- **Acceptance:** `garden serve` binds 0.0.0.0; `/healthz` 200; top-nav counters render zero when DB is empty

### T-17 - Upload + ingest form [REQ-001, REQ-006] [x]
- `routes/jobs.py` - `GET /upload` with tabs (Upload from device / From videos folder)
- `POST /upload` saves to `videos/<sha256>.<ext>` (or accepts existing path); pre-flight estimate uses "all timestamped mentions" (not just needs_id) per the new validate stage
- Confirmation page with mode selector and pre-flight warnings
- `POST /jobs` creates queued ingest job, redirects to `/jobs/{id}`
- **Acceptance:** uploading a fixture mp4 redirects to the job detail page; `jobs` row exists with `status=queued`, `job_type=ingest`; pre-flight reasonably estimates PlantNet calls from a rough plants-per-minute heuristic

### T-18 - Job list + detail with SSE [REQ-020] [x]
- `GET /jobs` lists all jobs with status badges
- `GET /jobs/{id}` shows progress; for ingest jobs in `done`, renders the **attention panel** with four counters (N segments to name, M needs_review, K needs_id, J conflicts) and two CTAs ("Review and refine data", "Render annotated video")
- The "Render annotated video" CTA shows a dismissable warning when any attention counter is non-zero; never blocks
- `GET /jobs/{id}/events` SSE stream
- `POST /jobs/{id}/retry` enqueues a new job referencing the same run; reuses prior stage outputs
- `POST /jobs/{id}/cancel` removes from queue
- **Acceptance:** end-to-end test creates ingest job, polls SSE, watches status transition through every stage to `done`; attention panel renders correct counters from the resolver-set status

### T-19 - Dashboard [REQ-012] [x]
- `routes/dashboard.py` - summary tiles, both species- and cultivar-level Shannon and Simpson, filter toggles, per-location panels
- Three attention counters: "N segments to name", "M to review", "K to identify"
- Active jobs widget
- Plant rows display `display_name`, common name in parens, count, `identification_confidence`, presence chip, truncated `notes` preview (tap/hover to expand)
- Filters: "currently visible only", min identification_confidence slider, biodiversity granularity (species | cultivar)
- **Acceptance:** seeded DB renders dashboard; filters update via query params; confidence slider removes low-confidence rows; attention counters deep-link to the right queue views (T-22, T-22a, T-22b)

### T-20 - Location and plant pages [REQ-012] [x]
- `GET /locations/{id}` - per-location plant table with `display_name`, common name, count, identification_confidence, presence, notes preview; per-location Shannon and Simpson
- `GET /plants/{id}` - taxonomy (inline-editable), per-location summary, all observations chronologically with status and notes, presence breakdown, merge history, renders history
- Prev/next chevrons on plant detail navigate alphabetically by display_name; keyboard `[` `]`
- **Acceptance:** rendered HTML contains expected plant rows; notes truncated to ~80 chars; prev/next walks alphabetically; merge history shows when a plant was merged from another

### T-21 - Segments-to-name view [REQ-007, REQ-013] [x]
- `GET /segments` lists `location_segments` with `location_id IS NULL`
- Each row: video, timestamp, plant count, inline name input with autocomplete from existing `locations`
- `POST /segments/{id}/name` writes/creates location, cascades, recomputes
- **Acceptance:** name an unnamed segment, observations re-attribute, dashboard counter decreases

### T-22 - Glance pass view [REQ-037] [x]
- `GET /glance` - compact rows of `auto_confirm` observations
- Per-row: thumbnail (cached frame from video), `display_name`, common name, location, timestamp, "Looks wrong" button
- "Looks wrong" demotes status to `needs_review`
- Sortable by location/time
- Mobile-optimised: one row per line, no horizontal scroll
- **Acceptance:** seeded DB renders skimmable list; clicking "Looks wrong" moves the row to `/review`; sorting toggles work

### T-22a - Review queue list [REQ-037] [x]
- `GET /review` - list of `needs_review` observations
- Each list card shows: thumbnail, spoken_text, location, timestamp, top candidate's identity and score, count of remaining candidates
- Clicking a card opens the mention detail page (T-22c) with `?from=review`
- **Acceptance:** list query matches `SELECT WHERE plant_observations.status='needs_review'`; cards link to mention detail with the right context

### T-22b - Unknown queue list [REQ-037] [x]
- `GET /unknown` - list of `needs_id` observations
- Same card layout as review. No inline "mark unknown" action: a `needs_id`
  row is already unknown and stays unknown. The queue is a standing worklist -
  a row leaves it only by being resolved (pick-candidate, re-attribute, or
  delete the observation). It shrinks by identifying, not by acknowledging.
  (Corrected 2026-05-15 - see journal: `mark-unknown` is the demote action
  FROM /review, it has no meaning on a row already in /unknown.)
- Clicking a card opens mention detail with `?from=unknown`
- **Acceptance:** list query matches `SELECT WHERE plant_observations.status='needs_id'`; a row disappears from `/unknown` only after it is identified or deleted

### T-22c - Mention detail page [REQ-037, REQ-005, REQ-013] [x]
- `GET /mentions/{id}` - full audit view of one mention
- Sections:
  - Header: `< prev | m_XX (n of N) | jump to: [_] go | next >`, status chip
  - Video frame with bbox overlay; "Redraw + re-identify" button (T-27a)
  - Transcript context (segment text around `mentions.video_ts_s`)
  - Parse output: `forms`, `reference`, `count`, `hedging_text`, `extraction_confidence`, `notes`
  - Top-3 candidates with per-channel evidence (LLM, GBIF, Wikipedia tile, PlantNet thumbnails, discourse anchor link)
  - Discourse anchor: cluster id, strength, members
  - Raw artefacts (collapsible): `mentions.reconsider_raw`, `plantnet_candidates.raw_response`, `lookup_cache` GBIF + Wikipedia entries
- Manual-add observations get the same page minus the parse + candidates sections
- **Acceptance:** for a `needs_review` mention with text + image + garden-context evidence, every channel's score renders in the right slot; raw artefacts collapsible defaults closed; `reconsider_raw` shows when present, absent section when null

### T-22d - Mention nav: prev/next + jump-to-position [REQ-037]
- Queue context carried via `?from=review|unknown|glance|run|plant&id=...`
- Prev/next walks within that context's ordered set (run ordinal for run-scope, queue order for queue-scope, observation order for plant-scope)
- Jump-to-position: input accepts either a numeric ordinal within the current context, or a literal mention ID (`m_55`)
- Position picker (T-22e) integrates with the same nav
- Picking a candidate auto-advances to next (configurable; default on)
- Keyboard shortcuts: `[` `]` prev/next, `1` `2` `3` pick candidate, `u` mark unknown, `b` redraw
- **Acceptance:** integration test starts at `m_05`, walks prev/next correctly within each queue context; jump-to `m_55` lands directly; out-of-context jumps reject with a clear message

### T-22e - Position picker [REQ-037]
- Sidebar on desktop, collapsible drawer on mobile (default collapsed on mobile, expanded on desktop)
- Lists all mentions in the current queue context: ordinal, timestamp, truncated spoken_text, status chip
- Current mention highlighted
- Click any row to jump
- **Acceptance:** renders all mentions in the run on `?from=run`; renders only review queue on `?from=review`; mobile-default collapsed; expanded state persists across page nav via localStorage

### T-22f - Global name search [REQ-012, REQ-013] [x] 2026-05-18
- `GET /search?q=...` - case-insensitive substring (`LIKE`) over `plants.genus / species / cultivar / common_name` and `plant_observations.notes`; the nav search box posts here. Results are a plant table linking to the plant detail page.
- Built simpler than the original spec: no FTS5, no per-field result grouping, no run-scope toggle - a plain plant-level search. The mention/spoken-text and candidate-field search and the scope toggle are dropped as not needed for v1; reopen if they earn their place.

### T-22g - Known-genera + known-corrections editor pages [REQ-039, REQ-040]
- `GET /known-genera` - read-only sidebar/page listing distinct genera in the live inventory (joined to `plant_observations` non-superseded), with observation counts. Derived from the `known_genera` view; no edit affordance because it is computed.
- `GET /known-corrections` - list of `known_corrections` rows: surface form, chosen identity, count, last_used_at. "Remove correction" button per row.
- `POST /known-corrections/{id}/delete` - removes the row; if the same surface form is seen again it will start counting fresh.
- Both pages reachable from the top nav (small link, not a primary tab) and from a "How is this scored?" affordance on the mention detail page (T-22c) for transparency.
- **Acceptance:** seeded DB with 5 distinct genera in inventory renders `/known-genera` with 5 rows; after deleting a correction the resolver no longer picks up that channel on the next run (verified via the per-mention `channel_evidence` JSON).

### T-23 - Edit observations [REQ-013, REQ-018, REQ-030] [x]
- `POST /observations/{id}/edit` - count, `extraction_confidence`, `identification_confidence`, `timestamp_s`, notes
- `POST /observations/{id}/delete` - mark superseded
- All handlers run `recompute_inventory` synchronously before returning
- Presence/dormant is NOT part of T-23 (corrected 2026-05-16, see journal): presence lives in `plant_presence` keyed by `(plant, location)`, not on the observation. `plant_observations` has no presence column. Dormant tagging, if built, belongs with T-23b (archive) - both are sticky `plant_presence` flags. REQ-017 dropped from this task's reference list for the same reason.
- **Acceptance:** edit notes via form, refresh, see update; recompute triggered; both confidences editable independently

### T-23a - Re-attribute observation to a different plant [REQ-013, REQ-030, REQ-040] [x]
- `POST /observations/{id}/reattribute` - body: either an existing `plant_id` (from an autocomplete pick) OR a new identity `{genus, species?, cultivar?, common_name?}` to look up or create a `plants` row for
- The observation keeps its `mention_id`, `timestamp_s`, `location_id`, transcript/frame/PlantNet history. Only `plant_id` and `identification_confidence` change. Status set to `auto_confirm` (user has confirmed).
- Records a correction event in `known_corrections` (REQ-040) using the mention's normalised spoken form + phonetic code + chosen identity
- Recomputes inventory for the affected location
- Editor surface: a "Change identity" affordance on the mention detail page (T-22c) and on the plant detail page's observation rows (T-20). The affordance opens a small form with autocomplete on existing `plants` rows + a "create new plant" option that takes a free-text genus/species/cultivar/common_name.
- **Acceptance:**
  - Auto_confirm observation pointing at `Brachychiton acerifolius`; re-attribute to a freshly-created `Brachychiton populneus` row. Observation now points at populneus, history (mention, frame, PlantNet candidates) untouched, `known_corrections` row inserted/incremented for the spoken form.
  - Re-attribute to an existing inventory plant: no new `plants` row created; observation re-points.
  - Re-attribute on a manual-add observation (no `mention_id`): same flow, but no correction event recorded (there is no spoken form to learn from).

### T-23b - Archive plants that are gone [REQ-013, REQ-017, REQ-041]
- `POST /plants/{id}/archive` - body: optional `removed_on` (default today). Archives across all locations: sets `plant_presence.presence='archived'`, `is_archived_tagged=1`, `removed_on=<date>` on every row for this plant.
- `POST /plants/{id}/archive/{location_id}` - same as above but scoped to one (plant, location) pair.
- `POST /plants/{id}/unarchive` (and per-location variant) - clears `is_archived_tagged` and `removed_on`; `recompute_presence` reassigns the state from `last_seen`.
- Editor surface: on plant detail page (T-20), an "Archive" button per location row and a global "Archive in all locations" button. Date input defaults to today; user can backdate. On dashboard plant rows, archived (plant, location) pairs render with the `removed_on` date and a muted style.
- Filters (REQ-012, REQ-041):
  - "Currently visible only" -> excludes `archived` and `possibly_gone`
  - "All plants ever recorded" -> includes everything including archived
  - Biodiversity indices: default excludes archived; toggle to include
- Re-ingest behaviour: if a future ingest produces an observation on an archived (plant, location) pair, the worker does NOT auto-unarchive. Instead, it creates a `count_conflicts` row of a new kind: an "un-archive prompt" surfaced in the attention panel. The user confirms whether the plant has come back (un-archives, observation accepted) or denies (observation dropped, archive stands).
- **Acceptance:**
  - Archive `Brachychiton acerifolius` in `Front bed` with `removed_on=2026-04-12`. Dashboard "currently visible" count decreases by 1; plant detail page shows the archive entry with the date. The same plant in `Side path` stays visible.
  - Un-archive the same: state recomputes from `last_seen` (likely `not_visible_this_season` if old). `removed_on` cleared.
  - Re-ingest produces a positive observation on an archived pair: un-archive prompt appears in attention panel, not auto-applied.
  - Biodiversity index excludes archived plants by default; toggle includes them and recomputes.

### T-24 - Edit plants and merge [REQ-013, REQ-030]
- `POST /plants/{id}/edit` - genus, species, cultivar, common_name, notes **[x] 2026-05-17**. Edits the plant row in place; the edit form is on the plant detail page and the mention detail page. A free-text `plants.notes` column was added (migration 0005) for plant-level notes. Editing onto an existing plant's exact triple returns a 409 pointing at merge (not a crash).
- `POST /merge` - snapshot to `plant_merges`, re-point FKs **[ ] not built**
- `POST /merges/{id}/reverse` - restore from snapshot **[ ] not built**
- **Acceptance:** edit done - add a species + cultivar + notes to a genus-only plant, triple-collision returns 409. Merge: still to build - merge `Tulipa sp.` into `Tulipa gesneriana 'Apeldoorn'`; observations re-point; reverse restores.

### T-43 - Bulk re-attribute observations [REQ-043] [x] 2026-05-17
- Reframed from "bulk re-identify across plants" - it is bulk observation re-attribute, not plant-row folding. No merge machinery; does not depend on T-24. See journal Reversed decisions 2026-05-17.
- `POST /observations/bulk-reattribute` - takes a list of `obs_ids` + a target identity (existing `plant_id` or free-text genus/species/cultivar/common_name). Mirrors single re-attribute (`POST /observations/{id}/reattribute`): `get_or_create_plant` once, re-point each ticked observation, set `identification_confidence=1.0` / `status='auto_confirm'`, `record_correction` per observation with a mention, one `recompute_inventory` over the affected locations.
- The plant detail page's observations table gains a checkbox per row and one target-identity input (existing-plant select or free-text).
- **Acceptance:** on a plant with three observations, tick all three, set `Ficus pumila`, apply; the three observations re-point to one `Ficus pumila` plant row; affected locations recompute; the source plant is left with zero live observations and is still reachable via `GET /plants`.

### T-44 - Collapsible zone panels on the dashboard [REQ-012] [OBSOLETE 2026-05-18]
~~Each per-location panel collapses to its header and expands to its plant table.~~ Obsoleted by T-52 - the dashboard's stacked per-location panels are replaced by a single zone summary table, so there are no panels to collapse. See journal Decisions 2026-05-18.

### T-52 - Dashboard zone summary table + zone page parity [REQ-012] [x] 2026-05-18
- Added 2026-05-18. Replaces the dashboard's stacked per-location panels with one zone summary table, and brings the `/locations/{id}` zone page up to parity. See journal Decisions 2026-05-18.
- **`biodiversity.zone_counts`** - extend its return dict from `{total_individuals, species}` to `{families, genera, species, cultivars, plants}`. `families`/`genera`/`species` reuse the existing `_identified` / `_species_key` helpers `metrics` uses; `cultivars` is the distinct-non-empty-`cultivar` count (the REQ-012 cultivars-tile rule); `plants` is the existing summed individual count. No density - `GARDEN_AREA_SQM` is garden-wide, there is no per-zone area. (Both the dashboard table and the zone-page header read this one dict, so they stay consistent.)
- **`dashboard.py`** - each `locations` entry passed to the template needs the location `id` (currently only `name`, `rows`, `counts`) so the template can link to `/locations/{id}`.
- **`dashboard.html`** - remove the stacked `.location-panel` sections (header + per-zone plant table). Render one table: a row per zone, zone name (linked to `/locations/{id}`) on the left, then the five columns families / genera / species / cultivars / plants. The dashboard no longer shows a plant table.
- **Zone page (`/locations/{id}`) header** - `location_detail.html` line 7 currently shows `{{ counts.species }} species, {{ counts.total_individuals }} plants`. Update it to the same five figures as the dashboard table row (families / genera / species / cultivars / plants) - the page reads `zone_counts`, so this is just rendering the extended dict.
- **Zone page plant table - make it sortable.** The plant-table sort that lived on the dashboard moves to the zone page. Move `_PLANT_SORTS` (the `name`/`common`/`count` key-fn map) out of `dashboard.py` to a shared spot both routes can import, or to `locations_plants.py`. `location_detail` gains a `sort` query param (default `name`), sorts `rows` with it, and `location_detail.html` renders the `Plant` / `Notes` etc. column headers as sort links. `count` sorts descending, `name`/`common` ascending - same rule the dashboard used.
- After this, `_PLANT_SORTS` is no longer used by the dashboard route (no plant table there). Confirm no other route depends on it before relocating.
- **Acceptance:** (1) a dashboard with three zones renders a three-row table; each row shows that zone's families / genera / species / cultivars / plants in the same vocabulary as the collection count tiles; each zone name links to its zone page; the figures move with the min-confidence filter; no plant table renders on the dashboard. (2) The `/locations/{id}` header shows the same five figures. (3) The zone page's plant table sorts by name / common / count via clickable headers.
- **Status:** built 2026-05-18 (`zone_counts` extended, dashboard zone table, zone-page header + sortable table). The `_location_rows` family-column omission found post-build is fixed (see journal Challenges 2026-05-18).

### T-53 - Visual redesign: green-forward design system, app-wide [REQ-012, REQ-015] [x] 2026-05-18
- Added 2026-05-18. A full visual redesign - new palette, type, and layout - applied across the whole app, not just the dashboard. Based on the Claude design proposal in `docs/example-dashboard.html`; brief in `docs/design-brief-dashboard.md`. Worked on branch `t53-visual-redesign`. See journal Decisions 2026-05-18.
- Settled decisions: derive a dark palette from the (light-only) mockup ourselves; **drop the mockup's trend deltas** (the app has no historical data); **self-host the fonts** (no Google CDN); restyle the **whole app**; **build the photo hero** from cached plant frames.
- **Stage 1 - foundation.** Self-host Fraunces / DM Mono / Inter under `static/fonts/` with `@font-face`. Rewrite `style.css` design tokens: the green-forward palette (moss/jade/leaf/chartreuse + flower accents) with a **derived dark theme** under `prefers-color-scheme: dark`; type scale; radii; shadows. Restyle the shared chrome in `base.html` - top nav, ingest banner.
- **Stage 2 - dashboard.** Rebuild `dashboard.html` as a Jinja template in the new system: hero + section headers, the inventory "ledger" strip, curatorial cards (icon + explanatory caption, **no deltas**), the zone table, the sidebar (Actions + scorecard). Wire to the existing `dashboard.py` context - no invented numbers.
  - Tiles split into two labelled groups: **Inventory counts** (zones, genera, species, cultivars, plants) and **Curatorial diversity** (families, native regions, density). The old duplicate "genera (breadth)" tile is dropped - Taxonomic Breadth is families-only; genera appears once, in the inventory counts.
  - **Metric drill-downs.** Each count/diversity metric that represents a *set* is clickable to a list page: genera, species, cultivars, families, native regions. One parameterised route `GET /diversity/{dimension}` + one template list the members and the plants behind each. Density is a ratio, not a set - non-clickable. Threatened taxa already has `/scorecard/threatened`; zones already link to the zone table. Pattern follows the existing `/scorecard/threatened` drill-down.
- **Stage 3 - photo hero.** `dashboard.py` selects recent cached plant frames (`data/frames/...`, served via the existing `/frames/{run_id}/{ts_ms}` route); `dashboard.html` renders a photo hero/poster from them. Handle the no-frames case.
- **Stage 4 - the rest of the app.** Restyle every other page against the new system - `/scorecard`, `/plants`, `/locations`, `/locations/{id}`, `/review`, `/unknown`, `/segments`, `/jobs`, `/upload`, mention/plant detail - checked in light + dark. Update any tests that assert removed/renamed markup.
  - **Plant detail imagery.** The plant detail page shows observation frames small. Give it larger imagery - a tiled gallery of the plant's observation frames (one per observation, served via `/frames/{run_id}/{ts_ms}`), with a larger lead image. Same cached-frame source as the stage-3 hero.
  - **Repeat-sighting clarity.** The plant detail observations table does not make clear when an observation is treated as a repeat sighting (presence-refresh, REQ-011) of an earlier one rather than a distinct individual. Mark repeats visibly - a label or grouping - so the user can see which observations the inventory counts as the same plant seen again.
  - **Re-attribute section + buttons.** The plant page's re-attribute section reads confusingly (added 2026-05-18) - reword it so it is clear what re-attributing does. Buttons on the page are inconsistent sizes - normalise them to one button style.
- **Acceptance:** the dashboard renders in the new green design with real data and a photo hero; light and dark themes both work; fonts load from local files with no external request; every page shares the design system; the full test suite passes.

### T-54 - Zone page lists which families are present [REQ-012] [ ] not built
- Added 2026-05-18. The zone page header shows a family *count* ("8 families"); it does not name them. List the family names too, the way the dashboard explainer lists native-region names.
- `biodiversity.zone_counts` already iterates families to count them - have it also return the sorted set of family names (`family_names`), mirroring `metrics`' `region_names`.
- `location_detail.html` renders the names under or beside the header count.
- **Acceptance:** a zone holding Araceae, Bromeliaceae, Moraceae shows those names on the zone page, not just "3 families".

### T-55 - Edit a plant's family [REQ-013] [x] 2026-05-18
- `plants.family` was set automatically by taxonomy enrichment (GBIF genus lookup) only when unset, with no way to correct it by hand. Family is now a visible, sortable zone-page column and drives Taxonomic Breadth + the scorecard family benchmark.
- `family` added to the plant edit form (`plant_detail.html` and `mention_detail.html`) and the `POST /plants/{id}/edit` handler. `_plant()` now carries `family` onto the `Plant` model so the form pre-fills.
- Found while building: the editor plant-creation paths (pick-candidate, re-attribute, bulk re-attribute) never enriched a newly created plant, so a picked PlantNet candidate left the plant with no family until the next ingest. Fixed: a `_get_or_create_enriched` helper in `review.py` runs `enrich_plant` after creating a plant - the same enrichment write_inventory does at ingest, best-effort (a network failure does not fail the editor action). All three call sites use it.

### T-45 - Collection recommendations [REQ-044] [ ] not built
- Planned future feature. Recommendations on `/scorecard` for improving the benchmarks.
- `biodiversity.recommendations(rows)` - gap analysis from inventory data: duplicate species (3+ individuals), genus-only plants, single-plant families. Each names the benchmark it affects.
- `taxonomy.py` - GBIF family-children lookup (`/species/{familyKey}/children`), filtered to GBIF IUCN threatened categories, cached in `lookup_cache` (new channel). Suggests specific threatened species in families the collection already holds, excluding species already present.
- `/scorecard` template gains a recommendations section below the benchmark table; frames suggestions as candidates worth researching, not acquisitions.
- **Acceptance:** a collection with a duplicated species and a genus-only plant surfaces both as gaps; a family held with a threatened sibling species not in the collection surfaces that species as a suggestion.

### T-46 - Printable collection report [REQ-045] [ ] not built
- `GET /report` - read-only page. Sections: count tiles + diversity metrics (reuse `_inventory_rows` + `biodiversity.scorecard/metrics`), taxonomic breakdown (reuse `diversity_taxonomy` query logic), threatened-taxa list (reuse scorecard's threatened query). Dated at the top.
- New route module `garden_inventory/routes/report.py`, registered in `server.py`.
- Print stylesheet in `report.html` (or a `@media print` block in the base CSS): hide nav, hide any edit/action chrome.
- Nav link "Report" in `base.html`.
- No new pip dependencies.
- **Acceptance:** `/report` renders all three sections with today's date; printing or browser print-to-PDF produces a clean page with no nav or editor controls visible.

### T-47 - Transcript view page [REQ-046] [x] 2026-05-17
- `GET /runs/{id}/transcript` - read-only page showing the run's timestamped segments from `runs.transcript_json`.
- "View transcript" link on the job detail page (`/jobs/{id}`) -> the job's `run_id`.
- Read-only (the transcript is a locked audit field, REQ-013); handle a run with no transcript gracefully.
- Optional: each segment links to the mentions within it.
- **Acceptance:** an ingested run's transcript page lists every segment with its start time and text; the job detail page links to it; a run with no transcript shows a clear message, not an error.

### T-48 - Zone count on the dashboard summary [REQ-012] [x] 2026-05-18
- Added 2026-05-18. The dashboard already shows count tiles for genera / species / cultivars / plants; it has no tile for the number of zones, though it renders one panel per zone below.
- A `zones` (or `locations`) count tile in the first `.tiles` section of `dashboard.html`. Count is the number of `locations` rows that have at least one live inventory observation - the same set the per-location panels are built from (`len(locations)` in `dashboard.py`), not a raw `COUNT(*)` over `locations` (which would include zones emptied by edits).
- `dashboard.py` passes the count; `dashboard.html` adds the tile. No route change.
- **Acceptance:** a dashboard with three populated zones shows a "3 zones" tile in the summary row; a zone left with zero live observations is not counted.

### T-49 - Per-zone replace [REQ-011] [DROPPED 2026-05-18]
~~Per-zone add/replace flag on `location_segments`.~~ Considered and dropped - the per-video `add_or_update` / `full_survey` choice already covers the intended one-zone-per-video workflow; the per-zone flag solves only a mixed-zone-in-one-video case that does not arise. See journal Decisions 2026-05-18.

### T-25 - Rename locations [REQ-007, REQ-013, REQ-030] [x] 2026-05-18
- `POST /locations/{id}/rename` - stores the new name title-cased + normalised (reuses `parse.normalise_location_name`, the pipeline's dedup key). Blocks on collision with a 409 - a pure rename, not a zone merge. Observations/segments/inventory follow automatically (they reference `locations.id`, unchanged).
- Inline rename form (a `<details>`) on the zone page, `location_detail.html`.

### T-56 - /plants page: real counts, hide empty plants [REQ-012] [x] 2026-05-18
- `/plants` shows both the inventory count (summed `inventory_state` individuals) and the observation count; plants with 0 live observations are dropped.
- Known consequence: a 0-obs plant is unreachable from the UI. Accepted; a show-all toggle is the fix if orphaned plants become a problem.

### T-57 - Job label shows the zones it covered [REQ-020] [x] 2026-05-18
- `_run_zones` fetches a run's named zones from `location_segments`; the job list and job detail name them with links to `/locations/{id}`. A run with no resolved zones (in progress) shows nothing extra.

### T-58 - /plants table sortable on every column [REQ-012] [x] 2026-05-18
- The all-plants table sorts by plant name, common name, inventory count, or observation count via clickable headers (`sort` query param + `_PLANT_LIST_SORTS`). count/obs descending, names ascending.

### T-59 - Zone walkthrough [REQ-013, REQ-037] [x] 2026-05-18
- `GET /locations/{id}/walk?i=N` - steps through the zone's live observations in video-time order; one card per observation (frame, plant identity, count, status) with Prev/Next and `[`/`]` keys. The card links to `/plants/{id}` and `/mentions/{id}` - the walk is a review flip-through, not a second editor.
- "Walk this zone" link on the zone page.
- Repeats are collapsed (2026-05-19): when a `full_survey` run re-counts a plant an earlier run already recorded in the zone, the walk shows that plant once - via its most recent observation. Earlier observations of the same `(plant, location)` are hidden. `add_or_update` observations are additive (each a distinct individual) and are never collapsed.

### T-60 - Choose / shuffle the thumbnail photo per plant and zone [REQ-012] [x] done 2026-05-19
> Added 2026-05-19. The plant and zone thumbnails default to the most recent
> framed observation; this lets the user pick a different one.
- Migration 0007 adds `plants.thumbnail_observation_id` and
  `locations.thumbnail_observation_id` - nullable FKs to a `plant_observations`
  row. NULL = use the default (most recent framed observation).
- `garden_inventory/frames.py` is the single source for thumbnail selection:
  `plant_frame_refs` / `zone_frame_refs` return `{id: "run/ts_ms"}`, honouring
  the chosen observation when set and still a live framed observation, else
  the default. Replaces the frame-ref subquery that was duplicated across the
  dashboard, /plants, zone, diversity, and threatened-list routes.
- `POST /shuffle-photos` reshuffles every plant's and zone's thumbnail in one
  pass, each to a random framed observation (a different one from the current
  where possible). A single "Shuffle all photos" action on the dashboard
  actions line - no per-page buttons (dropped 2026-05-19 as clutter). The
  reshuffle also reaches the nav photo strip, which prefers a plant's chosen
  thumbnail when that frame is cached.
- A chosen observation that is later superseded or deleted falls back to the
  default - the FK is not enforced-on-delete, the frame helper just skips it.

### T-61 - User photos on observations [REQ-049] [x] done 2026-05-20
> Added 2026-05-20. Attach user-uploaded photos to a plant_observations row;
> pinned user photos win over the video-frame thumbnail for plant snapshots.
- Migration 0008 adds `observation_photos(id, observation_id FK, file_path,
  captured_at, uploaded_at, is_pinned_for_plant)` with an index on
  `observation_id` and a partial unique index ensuring at most one pinned
  photo per plant.
- `POST /mentions/{id}/photos` (multipart) writes the image to
  `data/uploads/observation_photos/` (filename `obs{observation_id}-{epoch}.{ext}`),
  reads EXIF `DateTimeOriginal` via Pillow for `captured_at` (falls back to
  `uploaded_at`), inserts the row. Returns to `/mentions/{id}`.
- `POST /observation-photos/{id}/delete` deletes the row and the file.
- `POST /observation-photos/{id}/pin` sets `is_pinned_for_plant=1` for this
  row and clears it for every other photo of the same plant.
- The mention editor template adds a "Photos" section: upload form, list of
  this observation's user photos with delete + pin actions.
- The plant detail template (`/plants/{id}`) gallery merges user photos
  across all observations of the plant with the existing video-frame crops,
  sorted by date.
- `garden_inventory/frames.py` `plant_frame_refs` checks for a pinned
  user photo first - if found, the plant's snapshot is the photo URL
  (a new `/observation-photos/{id}` static-file route), else the existing
  thumbnail behaviour. Zone, dashboard, scorecard, and regions snapshots
  flow through the same picker.
- **Acceptance:** `tests/test_observation_photos.py` - upload a photo for an
  observation; assert the row exists, the file lands in
  `data/uploads/observation_photos/`, the plant detail gallery query returns
  it, the plant snapshot picker returns it after `pin` and reverts after
  `delete`.

### T-62 - Bounding box on manual-add before PlantNet [REQ-050] [ ] not built
> Added 2026-05-20. Lets the user crop the manual-add photo before Identify,
> so PlantNet gets the same tight-crop input as ingested observations.
- The staged-upload page on `/manual-add` gains a "Draw a box first" link
  next to the existing "Identify with PlantNet" button.
- "Draw a box first" navigates to a redraw page rendered against the staged
  photo (not a video frame). Reuses the canvas JS from
  `redraw_bbox.html`.
- Save persists a `placements` row tied to the manual-add observation's
  mention with `source='manual'` (the existing enum value for hand-drawn
  boxes - see T-27a's save_bbox). The bbox uses normalised coordinates.
- The Identify call crops the staged upload by the bbox (Pillow) before
  sending to `pipeline.plantnet.run.identify`. Manual-add does not persist
  PlantNet candidates to the DB, so no `bbox_source` write is involved.
- An observation added through this path renders its bbox like any other
  observation on the mention editor; the existing
  `/observations/{id}/placement` redraw page works against it.
- **Acceptance:** `tests/test_manual_add_bbox.py` - upload a photo, save a
  bbox, run identify; assert a `placements` row exists for the manual
  mention with `source='manual_redraw'`, assert PlantNet was called with a
  cropped image (mock at the `identify` boundary), assert the mention page
  later shows the bbox.

### T-63 - Settings page [REQ-051] [ ] not built
> Added 2026-05-20. One place to set the garden area and an optional
> PlantNet API key. Replaces the env vars `GARDEN_AREA_SQM` and
> `PLANTNET_API_KEY` with DB-backed values.
- Migration 0009 adds `app_settings(key TEXT PRIMARY KEY, value TEXT,
  updated_at TEXT)`.
- `GET /settings` renders a form with two fields: garden area (number,
  square metres) and PlantNet API key (text, masked by default). Both can
  be empty.
- `POST /settings` upserts both rows; empty input deletes the key.
- A helper `garden_inventory/settings_store.py` reads/writes the table and
  exposes `get_garden_area_sqm()` and `get_plantnet_api_key()` for
  consumers. The dashboard, scorecard, and biodiversity metrics call
  `get_garden_area_sqm()` instead of `settings.garden_area_sqm`. The
  PlantNet call sites call `get_plantnet_api_key()` instead of
  `settings.plantnet_api_key`.
- Both env vars are removed from `garden_inventory/config.py` and
  `.env.example`. A one-shot bootstrap on first run after migration 0009
  reads any existing env value (last chance) and writes it into
  `app_settings`, then logs a note.
- A "Settings" link is added to the top navigation.
- **Acceptance:** `tests/test_settings.py` - POST values via the form,
  read back via the helpers, confirm the scorecard density row picks up
  the new area; empty POST clears the key.

### T-64 - Species density on the scorecard [REQ-052] [ ] not built
> Added 2026-05-20. Brings the density metric back as a scorecard row,
> framed honestly against ex-situ institutional references.
- `biodiversity.scorecard()` appends a row with key `density`, label
  "Species density". Value is `n_species / garden_area_sqm` formatted as
  `"{:.2f} species/m²"` when area is set; `"-"` otherwise.
- `met` is `None` for this row (informational, not scored).
- Institutional reference text: "Kew ~0.04, Edinburgh ~0.05, Cambridge
  ~0.05 species/m² (institutional ex-situ figures). Domestic collections
  run far higher because cultivated area is much smaller."
- When area is unset the row's `note` text invites the user to fill it in
  on `/settings`.
- The scorecard template handles `met = None` neutrally - no green tick,
  no red cross, a muted em-dash or equivalent.
- `garden_area_sqm` flows in via T-63's `settings_store.get_garden_area_sqm()`.
- **Acceptance:** `tests/test_biodiversity.py` gets a new test - set the
  area, build a scorecard, assert the density row's value, format, and
  `met is None`; clear the area and assert the row's value is `"-"`.

### T-79 - Monotypic-genera diversity page [REQ-062] [x] done 2026-06-04
> Added 2026-06-04. A `/diversity/monotypic` view listing the plants whose
> genus is monotypic worldwide (one accepted species), plus a dashboard tile.
- Migration `0010_plant_genus_species_count.sql`: add nullable
  `genus_species_count INTEGER` to `plants`; widen the `lookup_cache.channel`
  CHECK to allow `powo_genus` (same table-rebuild pattern as 0003/0004).
- `taxonomy.py`: `powo_genus_species_count(conn, client, genus)` - POWO genus
  search (`f=genus_f`, first accepted Genus result), fetch the taxon record,
  count `childNameUsages` with `rank == "SPECIES"` and
  `taxonomicStatus == "Accepted"`. Cache per genus in channel `powo_genus`
  (store the integer, and an explicit miss so a re-run does not re-query).
- `enrich_plant`: when `genus_species_count IS NULL`, fill it (mirrors the
  family branch - keyed on genus, set once). `enrich_all`'s `missing` clause
  gains `OR genus_species_count IS NULL`; its summary dict gains a
  `with_genus_count`.
- `routes/diversity.py`: `GET /diversity/monotypic` - reuse `_inventory_rows`,
  keep rows with `genus_species_count == 1`, dedupe per plant, group by genus,
  attach `plant_frame_refs`. Render via `diversity_detail.html` (generalised to
  not assume the 9-region framing) or a sibling template.
- Dashboard: a `# Monotypic` count tile in the diversity block (distinct
  monotypic genera held) linking to `/diversity/monotypic`. Count computed in
  `dashboard()` from the same rows.
- One-off backfill: `enrich_all` against the live DB (column-add + read-only
  POWO lookups; no pipeline re-run, no inventory rewrite) - run on approval.
- **Acceptance:** `tests/test_taxonomy.py` - stub the POWO endpoints, assert
  `powo_genus_species_count` returns 1 for a one-species `childNameUsages`,
  N for many, and caches the result. A route test asserts `/diversity/monotypic`
  lists only plants whose genus has count 1 and excludes NULL-count genera.

### T-80 - Taxonomic breakdown page [REQ-063] [ ] not built
> Added 2026-06-04. One `/diversity/taxonomy` page with three sections -
> families by plant count, deepest genera (multi-species held), monotypic
> genera. Replaces the dashboard Monotypic tile with a Taxonomy tile;
> /diversity/monotypic stays standalone. Pure SQL, no enrichment.
- `routes/diversity.py`: `GET /diversity/taxonomy`. Reuse `_inventory_rows`
  (`visible_only=False, min_conf=0.0`) + `plant_frame_refs`. Build three
  structures from one pass over the rows:
  - family coverage: count distinct plants per family, then `_order_coverage`
    groups them under their APG IV order (bundled `data/apg_orders.json`),
    shading each family cell by count, splitting orders-held from gap-orders,
    and folding unknown families into an "Other / unplaced" card. Rendered as
    `.order-grid` cards (held) + a `.gap-orders` strip (missing), placed last
    on the page. Replaces the earlier flat family list/bar chart.
  - deep genera: genus -> set of species, kept where >= 2 distinct species;
    exclude `Unidentified` and species-less rows; sort by species count desc.
  - monotypic: rows with `genus_species_count == 1`, grouped by genus (reuse
    the same grouping the monotypic route does).
- Template `taxonomy_breakdown.html`: three `<section>`s, each heading with a
  count; families + monotypic use the existing thumb-table layout, deep genera
  list the species held per genus.
- Dashboard: replace the Monotypic tile (`total_monotypic`) with a Taxonomy
  navigation tile (`.stat-nav`) linking to `/diversity/taxonomy` - a link cell
  with an arrow glyph, no number, since the Families tile already shows the
  family count. Drop the now-unused `total_monotypic`. `/diversity/monotypic`
  and its heading are untouched.
- **Acceptance:** a route test seeds plants across families/genera with varied
  species counts and asserts `/diversity/taxonomy` 200s, lists the top family,
  shows a multi-species genus under deepest-genera, lists a count-1 genus under
  monotypic, and that the dashboard links to `/diversity/taxonomy` with the
  family count.

## bonsai-collection (sibling app) - planned 2026-05-20

The bonsai variant is a sibling Python package `bonsai_collection/` in the
same repo as `garden_inventory/`. It reuses `pipeline/` as a shared
substrate; the schema, routes, templates, and prompts diverge. Tasks
below are ordered to build the foundation first (pipeline neutrality,
schema, CRUD) before adding the dependent flows (walkthrough match,
curate UI). All planned, none built.

### T-65 - Pipeline domain-neutrality pass [REQ-053] [ ] not built
> A small audit of `pipeline/` confirming it makes no garden-specific
> assumptions before the bonsai app starts importing it.
- Grep `pipeline/` for symbols that name "zone", "location", "plant", "species" as if they were the only domain. Flag any that bake a garden-shape into the substrate.
- Where a prompt under `pipeline/prompts/` is garden-specific, plan a domain prefix or move it under `garden_inventory/prompts/` and leave `pipeline/` prompt-free except for the generic resolver scaffolding.
- No behaviour change; the deliverable is a short journal note listing what is shared, what is per-domain, and what (if anything) was renamed.
- **Acceptance:** the existing garden tests pass unchanged; the journal entry documents what is now considered "substrate".

### T-66 - bonsai_collection package scaffolding [REQ-053] [ ] not built
> The new package alongside `garden_inventory/`. Lays down the import
> surface, an empty FastAPI app, and a CLI entry point.
- `bonsai_collection/__init__.py`, `bonsai_collection/server.py` (FastAPI app), `bonsai_collection/cli.py` (`bonsai serve`).
- pyproject `entry_points` adds `bonsai = bonsai_collection.cli:main` alongside the existing `garden` entry point.
- A bare-bones template directory and static dir; the green visual system is reused (CSS imported from `garden_inventory/static/style.css` or copied; decide at build time).
- No routes yet beyond `/healthz`.
- **Acceptance:** `pip install -e .` exposes both `garden` and `bonsai` CLIs; `bonsai serve --port 8088` returns 200 on `/healthz`.

### T-67 - Migration: trees + tree_attributes (spine + bag) [REQ-054] [ ] not built
> Migration 0001 of the bonsai DB. Each domain's migrations live under
> the package - `bonsai_collection/migrations/`.
- `trees(id, label, genus, species, cultivar, family, current_pot_id, reference_photo_id, created_at, archived_at)`.
- `tree_attributes(tree_id, key, value, value_type, updated_at, PRIMARY KEY (tree_id, key))`, with `CHECK (value_type IN ('text','number','date','boolean'))`.
- Indexes: `(genus, species)`, `(tree_attributes.key, tree_attributes.value)` to support attribute queries.
- **Acceptance:** running migrations on a fresh DB creates both tables and indexes; insert + read round-trips a typed attribute.

### T-68 - Migration: pots + pot_attributes + repots [REQ-055] [ ] not built
- `pots(id, maker, country, era, mark, dimensions_cm, photo_id, created_at, archived_at)`.
- `pot_attributes(pot_id, key, value, value_type, updated_at, PRIMARY KEY (pot_id, key))`.
- `repots(id, tree_id, pot_id, repotted_at, soil_mix, notes, created_at)`. Index on `tree_id`.
- FKs: `trees.current_pot_id REFERENCES pots(id)`; `repots.tree_id REFERENCES trees(id)`; `repots.pot_id REFERENCES pots(id)`.
- **Acceptance:** schema migration applies; a repot insert correctly updates `trees.current_pot_id` (via the route layer, not a trigger - keep DB logic minimal).

### T-69 - Migration: log_entries + tree_photos + tree_observations [REQ-056/057/058] [ ] not built
- `log_entries(id, tree_id, entry_at, kind, body, photo_id, run_id, mention_id, created_at)`. Indexes on `(tree_id, entry_at DESC)` and `(kind)`.
- `tree_photos(id, tree_id, file_path, captured_at, perspective, source, run_id, is_reference, created_at)`. Index on `tree_id`. Partial index `WHERE is_reference = 1` to enforce single-reference per tree where SQLite allows.
- `tree_observations(id, tree_id, run_id, observation_ts, vlm_match_confidence, plantnet_match_confidence, status, created_at)`. `status` CHECK in `('auto_confirm','needs_review','needs_id')`.
- **Acceptance:** schema applies; a tree can carry many log entries, many photos with exactly one reference, and one tree_observations row per (tree, run).

### T-70 - Tree CRUD with attribute editor [REQ-054] [ ] not built
- `GET /trees`, `POST /trees` (create), `GET /trees/{id}` detail, `POST /trees/{id}/edit` for spine fields.
- Attribute editor under the same detail page: render `tree_attributes` as a key/value table; "Add field" form picks a key, type, value; "Edit" updates the value; "Remove" deletes the row.
- Type-aware input rendering: `text` is `<input type="text">`, `number` is `<input type="number">`, `date` is `<input type="date">`, `boolean` is a checkbox.
- **Acceptance:** create a tree with a label, add three typed attributes, edit one, remove one; the values persist with the right type and a `(key, value)` query finds the tree.

### T-71 - Pot CRUD with repot flow [REQ-055] [ ] not built
- `GET /pots`, `POST /pots` (create), `GET /pots/{id}` detail with the same attribute pattern.
- `POST /trees/{id}/repot` (form: pot_id, repotted_at, soil_mix, notes) writes a `repots` row and updates `trees.current_pot_id`. The route is the single owner of the invariant.
- `GET /trees/{id}/repots` shows the per-tree repot history.
- A pot's detail page lists trees that currently use it and trees that used to.
- **Acceptance:** repot tree A into pot X; `trees.current_pot_id` matches the new pot; a `repots` row exists; pot X's detail page lists tree A as current.

### T-72 - log_categories.json + log entry CRUD [REQ-056] [ ] not built
- `bonsai_collection/log_categories.json` ships with the MVP categories (key + label + examples).
- A small `bonsai_collection/log_categories.py` reads the JSON once at startup and exposes `categories() -> list[dict]` and `keys() -> set[str]`.
- Manual log entry routes: `POST /trees/{id}/log` (kind, body, entry_at, optional photo); `POST /log/{id}/edit` (re-tag, edit body); `POST /log/{id}/delete`.
- The kind dropdown on the form is populated from `log_categories.categories()`.
- The tree detail page renders the log entries newest-first with each entry's kind badge.
- **Acceptance:** add log entries of three different kinds; re-tag one; the kind dropdown shows every key from the JSON; the tree page lists them in date order.

### T-73 - Tree photos + reference image [REQ-057] [ ] not built
- `POST /trees/{id}/photos` (multipart upload). Reuses `garden_inventory.image_resize.resize_and_save` and `exif_captured_at`. New photo's `source` is `upload`.
- `POST /tree-photos/{id}/set-reference` flips `is_reference`, clearing the prior reference for the tree.
- `POST /tree-photos/{id}/delete` removes the row and file; if the deleted photo was the reference, promote the most-recent remaining photo.
- The tree detail gallery sorts by `captured_at`, reference first.
- A photo can carry a `perspective` text the user types (front, back, nebari, ...); the gallery filters by perspective.
- **Acceptance:** upload three photos with three perspectives, promote one to reference, delete the reference, verify the next-newest is promoted automatically.

### T-74 - Bonsai parse prompt with categories [REQ-056] [ ] not built
- `bonsai_collection/prompts/parse.md` - a parse prompt tuned for bonsai walkthroughs. Differs from the garden parse prompt:
  - The unit of extraction is a *tree* (one mention per tree), not a count-of-species.
  - The prompt emits zero-or-more `log_entry` objects per mention, each with a `kind` from the categories JSON plus a `body` and an optional `entry_at_hint` (the LLM's best-effort date - "last week", "in February").
  - The prompt is rendered with the categories' labels + examples injected at startup, so adding a category is a JSON edit, not a prompt edit.
- The bonsai parse stage writes mentions + log entries (kind = LLM choice; `note` when nothing fits); `entry_at` defaults to the run date when no date hint is present.
- **Acceptance:** an `experiments/`-style smoke test on a hand-written transcript: each spoken work-done verb lands as a log entry with the expected `kind`; a "needs a repot next year" intent does NOT create an entry.

### T-75 - Walkthrough mechanic + VLM identity matcher [REQ-058] [ ] not built
> The piece that makes a rewalk meaningful: each spoken tree resolves to
> an existing `trees.id` where possible, not a duplicate row.
- `bonsai_collection/prompts/match.md` - a VLM prompt that compares one bbox crop to a candidate set of reference photos and returns per-candidate scores + a best-match key.
- Resolver stage for bonsai: narrow candidates by genus/species from the spoken hint; cap at e.g. 12; run the VLM matcher; pick the top score if above a floor (env var or a column on `app_settings`), else `needs_review`.
- The bonsai inventory writer creates a `tree_observations` row per resolved mention; links to the matched `trees.id`, or inserts a new `trees` row when no match passes the floor and the mention's identity claim is strong enough to seed a real tree.
- First-walk handling: with no existing trees, every mention seeds a new tree; matcher is skipped.
- **Acceptance:** two runs over a hand-built transcript - run 1 seeds three trees; run 2 mentions the same three (with paraphrased identity) and resolves to the same three `trees.id`; a fourth, genuinely new tree creates a new row.

### T-76 - Per-tree image-selection UI after a walk [REQ-059] [ ] not built
- `GET /walks/{run_id}/curate` renders one card per `tree_observations` row from the run. Matched-tree cards: existing label + reference, a list of every frame bound to that tree this run. New-tree cards: a "name this tree" form (label, genus, species, cultivar) above the same frame list.
- Each frame has a `keep` checkbox (default off) and a `set as reference` toggle.
- `POST /walks/{run_id}/curate` writes `tree_photos` rows for kept frames; promotes the chosen-reference frame (clearing the prior reference); finalises new-tree cards by inserting their `trees` row and re-keying the tree_observations row.
- Curate is reachable from `/walks/{run_id}` until completed; the dashboard surfaces a banner while a curate is outstanding.
- **Acceptance:** after an ingest with one new tree and two matches, curating: ticks two frames per matched tree (one promoted to reference), names the new tree and promotes one frame to its reference. The resulting `tree_photos` rows are correct and the new tree has a real row + reference.

### T-77 - Manual tree add [REQ-061] [ ] not built
> A tree can be created between walks - the common case of bringing a new
> tree home and wanting it in the system before the next walkthrough.
- `GET /trees/new` renders the create form: label (required), genus / species / cultivar / family inputs, photo upload (optional), current_pot picker.
- `POST /trees` inserts one `trees` row. If a photo was uploaded it lands as a `tree_photos` row with `is_reference = 1` and `source = 'upload'`; the upload goes through `garden_inventory.image_resize.resize_and_save`.
- The pot picker is a `<select>` populated from `pots` with a "New pot" link to `/pots/new?return_to=/trees/new`. The return-to honours T-29a's URL-threading pattern.
- Validation: a blank label is rejected (422); the photo is rejected (400) when present but not decodable.
- **Acceptance:** create a tree with label + species + photo + an existing pot; the row exists with `current_pot_id` set; the photo is the tree's reference; the tree detail page renders correctly.

### T-78 - Manual log entries: single + bulk [REQ-060] [ ] not built
> Between-walk work landing as log entries without an ingest.
- Single-tree entry: `GET /trees/{id}/log/new` form (kind, entry_at, body, optional photo); `POST /trees/{id}/log` inserts one row with `run_id = NULL` and `mention_id = NULL`.
- Bulk: `GET /log/bulk` form (multi-tree picker with checkboxes + a search filter, kind, entry_at, body); `POST /log/bulk` inserts N rows with the same fields. Confirmation banner names the count.
- Kind dropdowns on both forms read from `bonsai_collection/log_categories.py` (the same helper T-72 uses), so adding a category in the JSON updates the dropdowns.
- A manual entry renders identically to a parse-driven entry on the tree detail page. Re-tagging uses T-72's `POST /log/{id}/edit`.
- **Acceptance:** create a single-tree `prune` entry with a photo; create a bulk `feed` entry across three trees; all four rows have NULL `run_id` and `mention_id`, the right `kind`, the same `entry_at`, and appear on their trees' detail pages.

### T-79 - Printable collection report page [REQ-045] [ ] not built
> Implements T-46 spec.
- New `garden_inventory/routes/report.py` with `GET /report`.
- Data assembly: call `_inventory_rows(conn, visible_only=True, min_conf=0)` for count tiles + metrics; reuse `diversity_taxonomy` query logic for taxonomic breakdown; run the threatened query from `routes/scorecard.py:64` for threatened list.
- Template `report.html` extending `base.html`. Sections: (1) date + collection headline stats, (2) taxonomic breakdown (deep genera table + family coverage grid), (3) threatened taxa table. Read-only - no edit links, no action buttons.
- `@media print` CSS block on the page (or in `report.html` `<style>`) hiding `.nav`, `.breadcrumb`, any `<button>` and `<a class="action">` elements.
- Register router in `server.py`; add "Report" nav link in `base.html`.
- **Acceptance:** `/report` renders all three sections dated today; browser print preview shows no nav or editor controls.

### T-80 - CSV export of all plants [REQ-062] [ ] not built
- `GET /export/plants.csv` in the same `report.py` module (or a thin `export.py`).
- Query: same as `/plants` route - all plants with at least one non-superseded observation, with `inv_count` and `obs_count`.
- Columns: `genus, species, cultivar, common_name, family, inv_count, obs_count`.
- Return as `StreamingResponse` with `Content-Type: text/csv` and `Content-Disposition: attachment; filename="plants-<YYYY-MM-DD>.csv"`. Use stdlib `csv` - no new deps.
- Link from the `/plants` page ("Download CSV") and from `/report`.
- **Acceptance:** downloading the CSV from a populated database produces a valid CSV; row count matches the `/plants` page; filename includes today's date.

### T-81 - Offline phone viewer export [REQ-048] [ ] not built
> Static export of the inventory as an installable offline PWA. Pure read of
> `garden.db` / `data/frames/` / `data/uploads/` - never writes the DB, never
> runs the pipeline, so the NO RE-INGEST rule does not gate it.
- New `garden_inventory/export_viewer.py`: builds a `viewer/` folder from a DB connection.
  - Data: reuse `routes/dashboard.py:_inventory_rows(conn, visible_only=False, min_conf=0)` for the collection rows; `biodiversity.metrics` / `biodiversity.scorecard` / `biodiversity.zone_counts` for the tiles, metrics, and per-zone counts; the `/plants` query for the plant list (live observations only, T-56). Serialise to `data.json` with top-level keys `collection`, `metrics`, `scorecard`, `zones`, `plants`, `generated_at`.
  - Images: for each plant, resolve the snapshot via `frames.plant_frame_refs`, map the resulting `/frames/{run}/{ts_ms}` or `/observation-photos/{id}` URL back to a source file on disk, and re-encode with Pillow to `img/thumb/<plant_id>.webp` (320 px long edge) and `img/detail/<plant_id>.webp` (640 px). Skip plants with no resolvable source. WebP quality ~72 (thumb) / ~78 (detail).
  - Static assets: `index.html`, `app.js`, `app.css`, `manifest.webmanifest`, `sw.js`, and PWA icons - shipped as package data under `garden_inventory/viewer_assets/`, copied into the output folder. `sw.js` precache list is generated to include `data.json` and every emitted image.
- New CLI command `garden export-viewer [--out PATH]` (default `output/viewer/`) in `cli.py`.
- Client app (vanilla JS, no framework, no CDN): three tabs - Garden (count tiles + the three metrics + scorecard summary), Zones (each zone with counts + its plants), Plants (searchable list -> detail card). Reads `data.json` once, renders client-side. Read-only: no forms, no POST.
- **Acceptance:** running `export-viewer` against a seeded temp DB creates the folder with `index.html`, valid `data.json` carrying the expected keys, `manifest.webmanifest`, and `sw.js`; a plant with a resolvable frame gets both `img/thumb/<id>.webp` and `img/detail/<id>.webp`.

## garden-inventory: Phase 2 (cont.) and later tasks

> The tasks below belong to the garden-inventory app. They are listed after
> the bonsai section because they were added later in chronological order
> than T-65..78; the numbering is global to the repo so it preserves the
> history of when each task was specified.

### T-26 - Edit segment boundaries [REQ-013, REQ-030]
- `POST /segments/{id}/edit` - adjust `start_s` / `end_s`; recomputes mention -> segment alignment for affected mentions
- **Acceptance:** shifting a segment boundary re-attributes mentions that cross it; inventory recomputes for both affected locations

### T-27 - Pick candidate [REQ-013, REQ-030, REQ-037, REQ-040] [x]
- `POST /observations/{id}/pick-candidate` - body: `candidate_id`
- Flips the chosen candidate to ordinal=1 within its mention; updates `plant_observations.plant_id` and `identification_confidence`
- Sets `status='auto_confirm'` on the observation (user has confirmed)
- Recomputes inventory for the affected location
- **If the picked candidate was not the original top**, record a correction event: upsert into `known_corrections` with `(spoken_normalised, phonetic_code, chosen_genus, chosen_species, chosen_cultivar)`, increment count, update `last_used_at` (REQ-040)
- Returns the next mention in the same queue context (T-22d auto-advance)
- **Acceptance:** picking candidate 2 on a `needs_review` mention swaps ordinals, updates observation, status flips to `auto_confirm`, inventory reflects new plant_id; `known_corrections` row inserted/incremented; response includes next-mention link

### T-27a - Redraw bbox + PlantNet re-run [REQ-005, REQ-013, REQ-030, REQ-037] [x] 2026-05-18
- `GET /observations/{id}/placement` - the redraw page: the observation's cached frame with its current bbox; drag a new box (a small pointer-events script, normalised 0..1).
- `POST /observations/{id}/redraw-bbox` - updates `placements` (`source='manual'`, new bbox), supersedes the mention's `plantnet_candidates`, crops the frame to the new box, calls PlantNet, inserts the fresh candidates (`bbox_source='manual_redraw'`). Reuses the validate stage's `crop_to_bbox` / `identify` / `_persist_candidates` / quota helpers. Checks today's quota first.
- **No automatic resolver re-run.** The redraw lands the user back on `/mentions/{id}` with the fresh PlantNet candidates; the user picks one via the existing T-27 pick-candidate flow (which records the correction event and flips the status). See journal Decisions 2026-05-18 - simpler and the user is already there to choose.
- "Redraw box & re-run PlantNet" link added to the mention detail page (replaces the disabled T-27a placeholder).

### T-27b - Mark still unknown [REQ-013, REQ-030, REQ-037] [x] 2026-05-18
- `POST /observations/{id}/mark-unknown` - re-points the observation at the `Unidentified` sentinel plant (resolver's UNIDENTIFIED_GENUS, a real shared genus-only row - not a null plant_id, which would break joins) and sets `status='needs_id'`. Recomputes the location and auto-advances via `_next_after_pick`.
- "None of these - mark still unknown" button below the candidates on the mention page, shown unless the observation is already `needs_id`.

### T-27c - Nudge a mention's frame [REQ-013, REQ-030, REQ-037] [x] done 2026-05-19
> Added 2026-05-16 after E-14. whisper-timestamped puts 11/12 mention frames on the right plant; the remaining miss class is "speaker named the plant before the camera reached it" (the grapevine case - word timed correctly at 305.5s, camera arrives ~307s). The timestamp is not wrong, so a re-transcribe cannot fix it - the user corrects the frame by hand. This is distinct from T-27a (redraw bbox = wrong box on the right frame); T-27c = wrong frame.
- On the mention detail page (T-22c), a frame-nudge slider beside the displayed frame: a range input spanning +/-5s of the current frame time (step 0.25s). Built as a slider rather than the spec's discrete step buttons - one control, drag to any position. Dragging re-points the `<img>` via the existing `GET /frames/{run_id}/{ts_ms}` route (extracts on demand at any millisecond) and arms a "Save this frame" button.
- `POST /observations/{id}/nudge-frame` - body: new `timestamp_s`. Updates `placements.timestamp_s` for the mention; leaves `bbox_*` and `source` unchanged - this corrects *which frame*, not the box.
- A nudged placement keeps `source='vlm'` (or `'manual'` if also redrawn). The mention's `video_ts_s` is the spoken time and is NOT changed - only the placement's frame timestamp. The mention page's displayed frame reads `placements.timestamp_s` when set, falling back to `video_ts_s`.
- **Acceptance:** on the grapevine observation (frame at the mention timestamp shows the previous plant), nudge the frame forward ~1.5s; the displayed frame updates to show the grapevine; the placement's `timestamp_s` is saved; the mention detail page and any later render use the corrected frame; `mentions.video_ts_s` is untouched.

### T-28 - Count conflict resolution [REQ-011, REQ-013, REQ-030] [OBSOLETE]
~~- `POST /conflicts/{id}/resolve` - accept_new | keep_existing | custom~~
~~- `GET /conflicts` list view~~
**Obsolete (2026-05-16, see journal).** REQ-011 changed to latest-run-wins for counts: a differing count between runs is not a conflict, so `recompute_inventory` no longer writes `count_conflicts` rows. There is nothing for a `/conflicts` resolution UI to act on. The `count_conflicts` table is retained empty in the schema (no migration) in case a future feature needs a user-reconciliation prompt. The attention-panel conflict counter was removed (`routes/jobs.py`, `job_detail.html`).

### T-29 - Manual add [REQ-013, REQ-030] [x] done 2026-05-19
> Scoped down 2026-05-19: the optional video-position picker and the extra
> dashboard / mention-list entry points are dropped (journal 2026-05-19). The
> built photo-upload flow is the whole of T-29. The motivating failure mode
> (parser merges or drops a plant) is recovered by adding the plant by hand
> with a photo; pinning it to a video timestamp was never used and is not
> worth the scrub UI.
- The `/manual-add` form (reached from the "Add plant" nav link) takes the
  plant identity (genus / species? / cultivar? / common_name?, or an
  existing-plant pick) and an optional photo.
- `POST /manual-add/identify` - PlantNet-identifies the uploaded photo and
  re-renders the form with the candidates to pick from.
- `POST /manual-add` - new observation with `source='manual'`,
  `status='auto_confirm'`, no `mention_id`, on the shared "Manual additions"
  sentinel run. The uploaded photo becomes the observation's frame.
- Runs `recompute_inventory` for the affected zone.
- **Acceptance:** add a manual observation - it appears in the chosen zone,
  `source='manual'`, and `recompute_inventory` runs. `tests/test_manual_add.py`.

### T-29a - Add a plant from a video frame, anchored to a neighbour [REQ-013, REQ-030]
> Added 2026-05-19. T-29 dropped the free run+scrub video-position picker as
> not worth the UI. This is the narrower form that earns its place: add a
> plant *near an existing observation*. The neighbour fixes the run with no
> ambiguity (each observation belongs to one run), so a plant the parser
> missed can be recovered into the right video without a run picker.
- An "Add a plant seen near here" link on the mention page (T-22c) and the
  zone walk card (T-59). It carries the neighbour observation's `run_id`,
  `location_id`, and `timestamp_s`.
- `GET /manual-add?near_obs={id}` - the manual-add form pre-anchored to that
  neighbour: the neighbour's run, zone, and frame. The frame shows with the
  T-27c +/-5s nudge slider so the user lands on the new plant.
- `POST /manual-add` accepts optional `run_id` + `timestamp_s`. When given,
  the observation gets that real `run_id`, the `timestamp_s`, the zone (the
  passed `location_id`), and a frame extracted at that timestamp - it behaves
  like a real mention. When absent, the existing sentinel-run photo flow is
  unchanged.
- `source='manual'`, `status='auto_confirm'`, no `mention_id`. Runs
  `recompute_inventory`.
- **Acceptance:** from an observation in run R, add a plant near it; the new
  observation has `run_id=R`, a timestamp within the nudge range, the same
  zone, and a viewable frame. `tests/test_manual_add.py`.

---

## Phase 3 - Render + compile pipelines  [DROPPED 2026-05-17]

**T-30, T-31, T-32, T-33, T-33a, T-33b are all OBSOLETE.** The user dropped the rendered/annotated-video output. The render and compile pipelines are not built and will not be. The render-only tables (`renders`, `render_labels`, `compilations`, `compilation_items`) are dropped in migration 0006. The ingest `locating` stage and `placements` bounding boxes are KEPT - they serve PlantNet re-identification (T-27a), not label placement. See journal 2026-05-17 and REQ-008.

### T-34 - Run history + delete [REQ-010]
- `GET /runs` per video; superseded runs visible with toggle
- `POST /runs/{id}/delete` for superseded runs; triggers recompute
- **Acceptance:** delete superseded run; live runs unaffected; inventory recomputes

### T-35 - Quota + queue view [REQ-006]
- `GET /quota` - today's PlantNet usage, queued items
- Distinguishes ingest-triggered calls from editor-triggered redraw re-runs (T-27a)
- **Acceptance:** correct counts from `plantnet_quota` and `plantnet_queue`; editor-triggered calls shown separately

---

## Phase 4 - Polish and release prep

### T-36 - Maintain dev journal as decisions land [process]
- Whenever a decision, challenge, workaround, reversal, or lesson surfaces during implementation, add an entry to `specs/journal.md` in the relevant section
- Newest at the top of each section; dated `YYYY-MM-DD`
- Entries are short (3-6 lines); long discussions belong in PR descriptions or commit bodies
- This is a continuous task, not a single-shot deliverable - no acceptance test

### T-37 - README and docs [REQ-015] [x] done 2026-05-18
- Setup, env vars, workflow (record -> upload -> review/refine), license note
- Document the three-tier review workflow (glance / review / unknown) and the bbox redraw flow
- Document the spoken-cue workflow and ingest modes
- **Acceptance:** a new user can install, configure, and ingest from the README alone
- Done 2026-05-18: README/LICENSE/STATUS/glossary/runbook/design.md all
  refreshed against the built system; the render pipeline was dropped, so the
  workflow no longer ends in a render step. Screenshots not added (deferred).

### T-50 - End-user guide [REQ-015] [x] done 2026-05-18
- Added 2026-05-18. `docs/user-guide.md` - a guide for the gardener using the app, distinct from the developer-facing README (T-37) and the operational runbook.
- Concepts section: what a mention / observation / zone / plant is, why there are three review tiers (glance / review / unknown), what the curatorial diversity metrics and the scorecard mean.
- Task walkthroughs: record a good walkthrough video, upload and choose an ingest mode, work the three review queues, edit a plant's identity, name unnamed segments, read the dashboard and scorecard.
- **Acceptance:** a gardener with no prior context can record, upload, review, and correct a garden inventory using `docs/user-guide.md` alone.
- Built in commit `3ae2356`: concepts plus 11 task walkthroughs, matched to the live routes/templates.

### T-38 - Sample fixture and seed data [REQ-015]
- `tests/fixtures/tiny.mp4` - 5 s public-domain garden video
- A multi-channel-disagreement fixture (e.g. spoken "geranium" with a Pelargonium image) so the review queue is exercised in demos
- `scripts/seed-demo.py` - sample plants, one run, observations with notes; all generic
- **Acceptance:** seeded DB renders sensibly on dashboard; review queue has at least one disagreement card for visual demo

### T-39 - LICENSE [REQ-015] [x] 2026-05-18
- **PolyForm Noncommercial License 1.0.0** - source-available, not open
  source. Free for any noncommercial use; commercial use requires a separate
  license from the copyright holder. The earlier "MIT or Apache-2.0" plan was
  dropped - an OSI open-source licence cannot restrict commercial use, which
  the project owner wants. See journal Decisions 2026-05-18.
- `LICENSE.md` carries the full PolyForm text; README has a License section;
  the bundled fonts keep their own SIL OFL.

### T-40 - CI [REQ-015]
- GitHub Actions: ruff + pytest on push/PR
- **Acceptance:** workflow runs on a sample PR and passes

### T-41 - Resolver eval regression in CI [REQ-038]
- A CI job runs `pipeline/test.py --run --no-e03 --no-eval` (skip PlantNet to avoid quota, skip live eval) against a frozen transcript fixture
- Compares resolve output to expected (within tolerance: top-1 may flap by up to 5pp run-to-run because of LLM non-determinism; track top-3 as the stable metric)
- With the eval harness running, fix the **family-vs-genus ranking** issue diagnosed 2026-05-15 (see journal Challenges): a family-rank candidate from a Wikipedia P225 hit must not outrank a more specific genus-rank candidate that has image support; and a single Wikipedia P225 hit derived from a hedged common-name phrase must not weight 1.0. This is a resolver-scoring change - retune against the full ground truth, not one mention.
- **Acceptance:** CI runs the eval on every PR; regression beyond tolerance fails the build with a diff between expected and actual. Plus a regression check: the "some kind of succulent" mention ranks its genus-rank `Rhipsalis` candidate above the family-rank `Cactaceae` candidate.

---

## Open task-time decisions

1. **T-09 VLM**: requires multimodal endpoint. If not available when T-09 starts, ship the bottom-third fallback only and revisit when the endpoint is up.
2. **T-17 pre-flight**: PlantNet estimate before transcript is coarse. Use file size and a rough plants-per-minute factor; mark estimate as approximate in the UI. Per-mention now means per-mention with timestamp.
3. **T-22c evidence tile layout**: visual design of the per-channel evidence panel left to implementation. Constraint: text + image + garden-context slots must be visually distinguishable so users can see which channel a candidate came from.
4. **T-30 fonts**: ship DejaVu Sans bundled for Unicode common names, or rely on system fonts and accept variability.
5. **T-22c reconsider_raw display**: render as collapsible pretty-printed JSON, or as a parsed view (mode chosen, escalation path taken)? Default to pretty-printed JSON for v1; parse for v2 if it earns its keep.

---

## v2 backlog

Captured here so they are not lost, but explicitly out of scope for v1:

- **Plant summary across locations** - one plant viewed across all its locations with comparison affordances (counts, trends, presence side-by-side). v1 plant detail page (T-20) covers the data; v2 adds the comparison view. Cross-references the journal entry 2026-05-14.
- **Cross-run discourse memory** - anchors persist across runs so a follow-up walk can inherit identity from the prior run's stable anchors. v1 discourse is per-run only.
- **Parsed reconsider audit view** - render `reconsider_raw` as a structured "mode chosen + escalation path + decision" view instead of raw JSON.
- **Tuned text-slot channel weights** - currently uniform; tune empirically once we have a larger ground-truth corpus.
- **Multiple gardens / new property** (REQ-047) - support more than one garden. v1 assumes a single garden: one `db_path`, a global `garden_area_sqm`, no `garden` table, no garden id on any row. Two models, decision deferred to when the task is picked up:
  - *One DB file per garden* - each garden is its own `garden.db`; the app switches which file it opens, with a garden-management screen to create/pick one. Per-garden config (name, area) moves from env vars into a config table inside the DB. Fits the current architecture (one DB already is one garden, implicitly); pairs naturally with the export feature below.
  - *Multi-garden in one DB* - a `gardens` table, every `runs`/`locations`/`plants` row scoped by `garden_id`, a garden picker in the nav. Touches nearly every query and route. Large.
- **Offline phone viewer export** (REQ-048, T-81) - being built 2026-07-12. Decision resolved: the *static export* shape (an installable offline PWA folder), not the ship-the-DB-and-run-the-app shape, because the target is an Android phone with the Spark off. See T-81 for the build steps. Interlocks with REQ-047: one exported viewer = one garden's DB.

## UI tweaks backlog

Small editor polish, not blocking v1 functionality. Captured so they are not lost.

- **Sortable plant lists** - the dashboard, location, and plant-list tables sort by `display_name` only. Add a `?sort=` toggle (name | count | confidence | presence) like `/glance` already has for location/time. Column headers click to sort; the chosen sort carries in the query string.

---

Approve, request reordering, or flag tasks to split/merge. Once approved, the new session starts at T-01.

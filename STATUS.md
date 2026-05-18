# STATUS - garden-inventory

> Status board for "where we are / what's next".

Last updated: 2026-05-17 (editor additions, transcript view, add_or_update count fix)

---

## DO NOT RE-INGEST OR RE-RUN THE PIPELINE

**Hard rule (2026-05-17).** Do not run `garden ingest` or `garden reresolve`
against the live `data/garden.db` - it overwrites the reviewed inventory.
Pipeline-stage code changes (parse, resolve, etc.) therefore only take effect
on a hypothetical future ingest; to apply such a change to existing data,
write a one-off data fix and get explicit approval first. Running `pytest` is
fine - tests use throwaway temp databases.

Known consequence: the segment-folding change (below) is in the parse-stage
code but the live DB still has its 3 old leading unnamed segments, because no
re-ingest will run. They can only be cleared by a direct data fix.

---

## For Claude starting fresh

**The ingest backend and the web app are built and running.** Phase 0 (resolver), Phase 1 (ingest stages), Phase 2 (orchestrator, worker, the web app + editor + three-tier review UX) are all done. **Phase 3 (render + compile) was dropped 2026-05-17** - the rendered-video output is not wanted; the app produces inventory data, not video. **256 tests pass; whole repo is ruff-clean.** The project is a git repo at `github.com/amegilla-ai/garden-inventory` (production code only - tests/experiments/data are gitignored). `main` is at `0fa871c`.

There are no known open bugs blocking work. The live `data/garden.db` holds the user's reviewed inventory across 12 ingest runs - **do not re-ingest** (see the rule at the top of this file).

**Read in this order, do not skip:**

1. This file (STATUS.md) - all of it, especially the NO RE-INGEST rule and the most-recent session blocks below
2. `~/.claude/CLAUDE.md` (global preferences) and `CLAUDE.md` in this directory (project conventions - it also carries the NO RE-INGEST rule)
3. `specs/journal.md` - the **2026-05-17** Decisions and Challenges entries are the live context (curatorial framework, scorecard, segment folding, no-reingestion). 2026-05-16 / 2026-05-15 entries are background.
4. `specs/tasks.md` - the ordered task list; T-43 (bulk re-attribute) `[x]`, T-47 (transcript view) `[x]`, T-24 merge half still not built (low priority - the user decided plant-row merge is not wanted)
5. `specs/requirements.md` and `specs/design.md` section 6 (web app route map) as needed
6. `docs/runbook.md`, `docs/glossary.md`

---

## START HERE: the next session's work

**First task: review the backlog with the user.** `specs/tasks.md` and the
candidate list below have drifted - render tasks are obsolete-but-listed,
T-24 merge is now not-wanted, T-43 was reframed, REQ-047/048 are new. Walk
the user through it and re-prioritise before picking up any work.

No blocking bugs. Candidate work, roughly in priority order:

### 1. Open threads from the last session (2026-05-17 editor session)

- **Per-zone replace - design pass.** `add_or_update` now sums counts across runs (fixed this session); `full_survey` still replaces a *whole run's* zones. The better model is a *per-zone* add/replace choice rather than a whole-run mode - the user agreed this is the long-term fix. Needs a design pass (where the per-zone replace marker lives, REQ-011 rewrite). The upload UI currently presents add vs full-survey; that wording is correct for now.
- **Bug 1 - parse mis-tags "N of whatever those things are".** The parse prompt tags it `attach_to_previous` (a count-fold) when it is really N unidentified plants. The user wants this investigated via an **experiment (E-15)** - parse eval, current prompt vs candidate, before touching `parse.md` (high-risk, no T-41 eval harness). Bug 2 (the resolver no longer silently drops such a mention) is already fixed.
- **Run-9 open finding.** A speaker-disclaimed plant ("something I don't know what that is") resolved to a confident PlantNet ID instead of `needs_id`. Logged in journal Challenges 2026-05-17; resolver-policy call, undecided.
- **The 3 stale unnamed segments in the live DB** - still unfixed; one-off data fix, needs approval (edits the live DB).

### 2. Planned but not built

- **T-44 - collapsible zone panels** on the dashboard (`<details>`/`<summary>`, no route change).
- **T-45 / REQ-044 - collection recommendations** on `/scorecard`; **T-46 / REQ-045 - publishable report card** (depends on T-45).
- **T-24 merge** (`POST /merge` + `/merges/{id}/reverse`) - plant-row folding. The user decided this session it is **not wanted**; the edit half stays built, merge stays unbuilt. T-43 was reframed off it and does not need it.
- **T-23b** archive plants, **T-27a** bbox redraw + PlantNet re-run, **T-27b** mark still unknown, **T-27c** nudge a mention's frame, **T-29** manual add, **T-25** rename locations, **T-26** edit segment boundaries.
- **REQ-047 multiple gardens / REQ-048 export a garden + LLM-less viewer** - v2 backlog, two design options each, decision deferred. See specs/tasks.md v2 backlog.
- **OBSOLETE, not pending:** T-28 (count conflicts), T-30..T-33b (render/compile, dropped).

### 3. Smaller items

- `inventory_state.confidence` should be the winning channel's confidence, not the resolver's blended score (TODO in `inventory.py`).
- The parse prompt never emits spoken `notes` (REQ specifies it; unimplemented).

---

## What is built

**Pipeline (`pipeline/`)** - parse, resolve, discourse, validate/plantnet, locate. Source of truth for parse + resolve. The app layer wraps it.

**App backend (`garden_inventory/`)** - config, db + migration, models, the six ingest stage wrappers, `taxonomy.py` (GBIF/POWO enrichment), `biodiversity.py` (curatorial metrics + scorecard), orchestrator, worker, CLI, FastAPI server.

**Web app (`garden_inventory/routes/` + `templates/`)**:
- `/` dashboard - count tiles, the curatorial diversity metrics, a scorecard summary, per-location panels, attention counters, active jobs, filters
- `/scorecard` - the collection scored against institutional benchmarks; `/scorecard/threatened` lists the threatened plants
- `/upload`, `/jobs`, `/jobs/{id}` (SSE progress with per-stage steps, attention panel, retry/cancel)
- `/locations`, `/locations/{id}`, `/plants/{id}` - plant detail has the identity edit form, per-observation zone re-assignment, observations table, history
- `/segments` - name unnamed location segments
- `/glance`, `/review`, `/unknown` - the three-tier review queues
- `/mentions/{id}` - mention detail with working editor actions: pick-candidate, edit/delete observation, change identity (re-attribute), edit the plant's identity
- `/frames/{run_id}/{ts_ms}` - serves a cached video frame, extracts on demand
- An advisory **ingest banner** shows on every page while a job runs

**Architecture note:** the worker runs on a dedicated **daemon thread** with a `threading.Event` stop flag (`worker.run_worker`); `worker_loop` spawns it and joins it on shutdown. The web app stays responsive during an ingest, and Ctrl-C stops the app cleanly (an in-progress ingest is waited out; an idle worker exits at once). The DB uses **WAL mode** + a busy timeout. All of these were fixes for the app freezing during ingest / the terminal sticking on Ctrl-C (see 2026-05-17 session blocks).

---

## 2026-05-17 (latest) - editor additions, transcript view, add_or_update count fix

A long editor + bug-fix session. `main` is `0fa871c`; 256 tests pass, ruff-clean. Six features plus a UI review:

1. **Transcript view (REQ-046 / T-47).** `GET /runs/{id}/transcript` renders a run's whisper-timestamped segments (`MM:SS` + text); "View transcript" link on the job detail page. New `transcript.html`.
2. **Delete-observation button on the plant detail page.** The existing soft-delete handler gained an optional `redirect_to`. Superseded observations are now **hidden** from the plant detail observations table (the query filters `status != 'superseded'`).
3. **All-plants list (`GET /plants`).** Every `plants` row with its live-observation count, linked from the top nav. The way to reach a plant with zero observations - the dashboard only shows plants with an `inventory_state` row.
4. **Bulk re-attribute observations (REQ-043 / T-43).** `POST /observations/bulk-reattribute` re-points several observations to one identity at once; checkbox column + target-plant dropdown on the plant detail page. **T-43 was reframed** from "bulk plant-row folding via merge" to bulk *observation* re-attribute - it no longer depends on T-24 merge. See journal Reversed decisions 2026-05-17.
5. **Resolver silent-drop fix.** A pure-deictic mention with no identifier ("two of whatever those things are") used to return an empty candidate list, so `write_inventory`'s rank-1 JOIN built no observation and the sighting + its count vanished. The resolver now emits one `needs_id` candidate with an **`Unidentified` sentinel genus** (`pipeline/resolve.py`, `UNIDENTIFIED_GENUS`). The sentinel is excluded from the curatorial diversity metrics and the scorecard (`biodiversity.py`), still counts as an individual. See journal Challenges 2026-05-17.
6. **`add_or_update` sums counts across runs** (REQ-011, reverses the 2026-05-16 "latest run wins" decision). Each `add_or_update` run is an additive partial survey - several short videos each covering a part of one zone. Latest-run-wins was silently *replacing* earlier runs' counts, so a multi-run zone undercounted (a larch seen 1+3 in one video and 3 in another showed 3, not 7). `recompute_inventory`'s `add_or_update` branch now adds. `full_survey` still replaces. **The live `data/garden.db` was recomputed** for the 4 multi-run locations (Greenhouse, Bonsai Bench, Garden Room, Kitchen) - 11 counts corrected, all increases. Upload-page mode wording rewritten to make add vs replace explicit.
7. **GBIF + Wikipedia links** on the mention detail page - per PlantNet candidate (exact GBIF taxon link from the stored `gbif.id`) and on a resolver candidate when it matches a PlantNet candidate.
8. **UI wording review** - transcript back-link, plant_detail intro, upload-mode descriptions, plant_list intro tightened.

Specs updated: REQ-011, REQ-033, REQ-043, REQ-046, REQ-047/048 (new backlog). All need a `garden serve` restart to take effect.

Open threads carried forward: per-zone replace design, Bug 1 (parse mis-tag, wants experiment E-15), the run-9 auto-ID finding. See "next session's work" above.

## 2026-05-17 - render pipeline dropped

The user decided the rendered/annotated-video output is no longer wanted. **Render + compile (Phase 3) are cut.**

- They were spec-only, never coded - so the cut is mostly spec/doc work. REQ-008/019/029/031 marked DROPPED; tasks T-30..T-33b OBSOLETE; design.md sections 2b/2c flagged; journal Decisions entry.
- **Migration 0006** drops the four render-only tables: `renders`, `render_labels`, `compilations`, `compilation_items`.
- Render-aware app code removed: the `renders` nav counter, the render-history section on the plant detail page, the `rendering`/`compiling` job statuses.
- **Kept:** the `locating` stage and the `placements` bounding boxes. They serve **PlantNet re-identification** (redraw a box, re-run PlantNet on the crop - T-27a), which the user explicitly wants. Only render's *use* of placements is gone.
- The app's shape is now: ingest a walk-through -> browse, edit, dashboard, scorecard. No video output.

237 tests pass, ruff clean.

## 2026-05-17 - threaded worker, WAL, dead links, threatened-count, move-zone

1. **Worker runs on a daemon thread (the app no longer freezes during ingest).** The ingest pipeline (whisper, LLM, VLM, PlantNet - minutes of blocking work) ran synchronously in the web server's asyncio event loop, so the app froze for the length of every ingest. The worker now runs on a dedicated **daemon thread** (`worker.run_worker`) with a `threading.Event` stop flag; `process_next_job` opens its own DB connection. The event loop stays free - pages respond during an ingest. (An interim `asyncio.to_thread` version caused the Ctrl-C bug below and was replaced.)
2. **Ctrl-C no longer sticks the terminal.** With the interim `to_thread` worker, Ctrl-C left `garden serve` half-alive holding the terminal - `to_thread` runs on an executor thread that cannot be cancelled, so shutdown blocked on the thread join. The daemon-thread design fixes it: shutdown sets the stop event, an idle worker exits in ~2s, an in-progress ingest is waited out, and the daemon thread can never block process exit. The lifespan prints a "shutting down" line so the wait is not silent.
3. **WAL mode + busy timeout (`db.py`).** `connect()` had no busy timeout, so a page request opening a connection while the worker was mid-write failed instantly with `database is locked`. `connect()` now sets `journal_mode = WAL` (readers never block writers and vice versa) and a 30s busy timeout. The DB grows `garden.db-wal` / `-shm` sidecar files - normal and safe.
4. **Dead `/runs` links removed.** The "Renders" nav item and the "Render annotated video" CTA pointed at `/runs` routes that 404. Removed. (The render pipeline was dropped entirely on 2026-05-17 - see that session block - so these are gone for good, not "until Phase 3".)
5. **Threatened-count fix.** The dashboard scorecard showed 4 threatened taxa, `/scorecard/threatened` listed 5. The list read `plants` directly, the dashboard reads `inventory_state`. Araucaria heterophylla (VU) is a plant row with 0 observations - in the list, not the count. Fixed: `/scorecard/threatened` now joins `inventory_state`. Both show 4.
6. **Move an observation to a different zone.** New `POST /observations/{id}/move-zone` - re-points one observation's `location_id` to a chosen existing location, for when the locate stage assigned the wrong zone. Per-observation zone `<select>` on the plant detail page; old and new locations recomputed. REQ-013.

237 tests pass, ruff clean. **All of these need a `garden serve` restart to take effect** (a running process holds the old code).

## 2026-05-17 (later) - banner, progress, segments, edit-plant

Four UI/behaviour changes:

1. **Per-stage ingest progress.** The job progress bar only ever showed the indeterminate "flashing" animation - the orchestrator wrote `progress=0.0` for every stage. Now each of the 6 stages sets `stage_index / 6` as it starts and the message reads "... (step N of 6)". `orchestrator._stage_progress()` derives it; `_set_status` applies it. Applies to the next ingest only.
2. **Ingest banner.** While any job is in a non-terminal status, every page shows a banner warning not to edit (a run rewrites mentions/candidates/observations; a concurrent edit may be overwritten). `nav_counts()` gained `ingest_active`; the banner is in `base.html`. Advisory, not a hard block. REQ-020.
3. **Segment folding.** `_build_segments` rewritten: the first named zone's segment starts at `0.0` (the opening span folds in), and a between-zone gap already belongs to the earlier zone. With at least one named zone there is now NO unnamed segment - they were noise in the "Segments to name" queue. An unnamed segment only exists when no zone is ever named. REQ-004, design 5.3. **Parse-stage code - the live DB's 3 old unnamed segments are unaffected (no re-ingest); they need a one-off data fix.**
4. **Edit plant identity.** New `POST /plants/{id}/edit` - edit genus/species/cultivar/common_name and a new free-text `plants.notes` field (migration 0005). Edit form on the plant detail page and the mention detail page. Editing onto an existing plant's exact triple returns a 409 pointing at merge. This is T-24's edit half; merge (`POST /merge`) is still unbuilt. REQ-013.

Migration 0005 adds `plants.notes`. 231 tests pass, ruff clean.

## 2026-05-17 - curatorial diversity framework

The dashboard's biodiversity view was Shannon H' / Simpson D. Those indices need population evenness; this garden is a collection (greenhouse + bonsai, one specimen per species) so they were misleading. Replaced with the **Curatorial Diversity Framework**:

1. **Taxonomic Breadth** - distinct families + genera. Family from GBIF `species/match`.
2. **Geographical Span** - distinct TDWG Level-1 native regions (9 botanical continents). Native range from **POWO** (Kew's Plants of the World Online). GBIF distributions and Wikidata were both checked and rejected - neither gives reliable *native* origin. POWO's taxon record splits `natives` from `introduced`.
3. **Anthropogenic Density** - distinct species / `GARDEN_AREA_SQM` (one manual config value).

Changes: new `garden_inventory/taxonomy.py` (GBIF family + POWO native-region lookups, cached in `lookup_cache`); migration `0003` adds `plants.family` + `plants.native_regions` and widens the `lookup_cache.channel` CHECK to allow `powo`; `biodiversity.py` rewritten (`metrics()` + `zone_counts()`, no Shannon/Simpson); `dashboard.py` / `dashboard.html` rewritten (curatorial tiles, new explainer, granularity toggle dropped); `locations_plants.py` + its two templates switched to `zone_counts`; orchestrator runs `_enrich_taxonomy` after ingest and re-resolve. `config.py` gains `garden_area_sqm`. Live `data/garden.db` backfilled: 47/48 plants have a family, 33/48 have native regions (the rest are genus-only or POWO has no distribution). Live dashboard: 29 families, 40 genera, 8 of 9 native regions.

NOTE: POWO has no official public API - the `/api/2/` endpoints are the unofficial ones `pykew` uses. Scoped to the one Span metric, fetched once per taxon and cached forever. GBIF stays the resolver's taxonomy channel (its fuzzy match absorbs whisper misspellings; a POWO exact search would not).

### Collection scorecard (REQ-042)

A second 2026-05-17 change: a `/scorecard` page that scores the collection against the benchmarks botanical institutions use, plus a summary block on the dashboard. Four scored benchmarks, each with a home target and a world-class figure:

1. **Taxa-to-plant ratio** (`plants / species`) - target < 2.0.
2. **Phylogenetic families** - target >= 20.
3. **Pure species share** (% of plants with a species and no cultivar) - target >= 40%.
4. **Threatened taxa** (IUCN category in NT/VU/EN/CR/EW/EX) - target >= 3.

IUCN status comes from **GBIF** (`/species/{key}/iucnRedListCategory` - GBIF mirrors IUCN), not the IUCN API: GBIF needs no token and is already called for family. `biodiversity.scorecard()` computes it; `migrations/0004` adds `plants.iucn_category`. Live DB: 16/48 plants have an IUCN status, 5 threatened (Wollemia CR, Ginkgo EN, Cryptomeria NT, Podocarpus + Araucaria VU). Live scorecard: 3 of 4 targets met (families 29, pure-species 62%, threatened 5 all met; taxa-to-plant ratio 2.69 is above the < 2.0 target).

## Late 2026-05-16 - common names + dashboard

9. **Wikipedia common names** - PlantNet alone left 12/48 plants with no common name. The resolver now also reads **Wikidata property P1843 (taxon common name)** in `wikipedia_lookup()`. NOTE: the Wikidata *entity label* is NOT a common-name source - Wikidata labels plant species by their binomial ("Olea europaea"), so P1843 is the only correct property. The `common_name` flows candidate -> `candidates` table -> `plants`. `get_or_create_plant` now **back-fills** `common_name` onto an existing plant row that lacks one (a re-resolve reuses the plant row, so a name found later would otherwise never land). Coverage: **27/48 plants** now have a common name.
10. **Dashboard (REQ-012)** - added a collapsible "What do Shannon H' and Simpson D mean?" explainer; **fixed the cultivar count** (the tile counted every plant via `cultivar_div.bucket_count`; now counts distinct display names with a non-empty `cultivar`); each location panel header now shows a **per-zone count** (`N plants - M species/cultivars`).
11. The live `data/garden.db` was re-resolved (resolve + write_inventory only, no re-ingest) to apply the common names. **215 tests pass; ruff clean.**

## What this session did (2026-05-16)

1. **T-09b** - PlantNet identifies the VLM bbox crop; locate runs before validate. Migration `0002` added `vlm_label`/`vlm_match_level`/`vlm_alternatives` to `placements`.
2. **T-27 pick-candidate, T-23 edit/delete observation, T-23a re-attribute** - the mention detail page editor actions. New shared module `garden_inventory/corrections.py` (the only writer of `known_corrections`).
3. **Count summing (REQ-011 rewritten)** - within a run, observations of the same `(plant, location)` sum; across runs, latest run wins. `recompute_inventory` no longer writes `count_conflicts`; T-28 marked OBSOLETE.
4. **Transcription change** - two experiments (E-13, E-14) settled that whisper.cpp's word timestamps drift and do not work for frame extraction. The transcribe stage now uses **whisper-timestamped** (`condition_on_previous_text=False`, `detect_disfluencies=True`). E-14 verified 11/12 mention frames land on the right plant. `whisper-timestamped` added to `pyproject.toml`. `experiments/E-13/` and `E-14/` hold the experiment code + RESULTS.md.
5. **Decisions journalled** - pause-based mention splitting was explored and **dropped** (manual-add at a video position is the general recovery instead - T-29 scope extended). New task **T-27c** (frame nudge).
6. **Two bugs fixed** - common names not populated (`_add_candidate` dropped them), and the deictic count-fold (a parse-prompt rule: "eight of those" folds into the named plant's mention). Also: confidence column dropped from the dashboard, dashboard sorting added (name/common/count), presence column dropped from the dashboard, glance->mention-detail link, Upload link added to the top nav.
7. **git** - the project is now its own repo, pushed to `github.com/amegilla-ai/garden-inventory` (`main`). Production code only - tests, experiments, data, .env, the video are all gitignored.
8. The greenhouse video was re-ingested several times; the live `data/garden.db` is the final run (whisper-timestamped, with both bug fixes).

---

## Open bugs / findings

These are genuinely open. Bugs fixed in 2026-05-16/17 sessions (common names not populated, deictic count-loss, the ingest freeze, the threatened-count mismatch, etc.) are described in the dated session blocks above, not here.

- **Parse never extracts spoken notes.** requirements.md specifies a notes slot ("anything else said about the plant" - condition, history). The parse prompt never emits `notes`; `parse.py` writes `notes=NULL`. An unimplemented requirement. Touching the parse prompt is high-risk; verify with the T-41 eval harness. See journal Challenges 2026-05-15. (Note: the editor now has a separate plant-level `notes` field, REQ-013/migration 0005 - that is user-entered, unrelated to this parse gap.)
- **Family-rank candidate can outrank a genus-rank one.** A `Cactaceae` candidate from one Wikipedia P225 hit (0.75) outranked PlantNet's correct `Rhipsalis` (0.039). A resolver-scoring issue; the fix belongs in T-41 (needs the eval harness to retune without flying blind).
- **A VLM prominent-fallback box can send a clearly-named plant to review.** When the VLM cannot find the named plant it boxes the most prominent one (`match_level='prominent'`); PlantNet then confidently IDs that wrong plant and the image-text disagreement rule demotes a correct text resolution. `vlm_match_level` is captured (migration 0002). NOT yet acted on. Open question: should REQ-033 ignore `prominent`-level placements? See journal Challenges 2026-05-16.
- **Resolver mangles "Callitris".** The speaker's "calyterus" / "colectris" (whisper's spelling of the spoken "Callitris") resolved to wrong conifers (Cryptomeria, Araucaria) on the latest run. Resolver accuracy, separate from timing - revisit with T-41.
- **Speaker-leads-camera frame miss.** E-14: 11/12 mention frames correct; the grapevine miss is the speaker naming the plant ~1.5s before panning to it. Not a transcription bug - no transcriber fixes it. The remedy is T-27c (frame nudge) or T-29 (manual add at a video position).
- **Job detail page does not update live - needs a manual refresh** (found 2026-05-18). The SSE machinery exists and reads correct: `GET /jobs/{id}/events` polls the `jobs` row each second and yields a message on change; `job_detail.html` has an `EventSource` that updates `#job-status` / `#job-message` / `#job-progress` and reloads on a terminal status. The orchestrator's `_set_status` commits after every stage write, so a separate connection should see each change in WAL mode. The mechanism looks correct on inspection - the bug needs a live diagnosis. Suspects, in order: (1) SSE response buffered before reaching the browser - a reverse proxy or `StreamingResponse` chunk buffering would hold messages until the stream ends; check whether it reproduces hitting uvicorn directly vs through any proxy; (2) the daemon-thread worker vs the asyncio SSE handler - confirm the SSE generator's `await asyncio.sleep` actually yields and the per-second `connect()` is not itself blocked; (3) browser-side - check the devtools Network tab shows the `events` stream receiving `data:` lines. Not yet investigated beyond reading the code.

---

## Live dataset

`data/garden.db` (default config path, persistent, gitignored) holds the user's reviewed inventory across **12 ingest runs**: 181 observations (169 live, 12 superseded), 122 plants, 114 inventory_state rows, 8 locations (5 with live inventory). Frames in `data/frames/`. Videos in `videos/` (gitignored). (Counts verified against the live DB 2026-05-18.)

**This is real reviewed data - do not re-ingest or re-run the pipeline against it** (see the rule at the top of this file). To browser-test it, just run the app:

```bash
cd ~/Projects/garden-apps/inventory && source ~/Projects/.venv/bin/activate
garden serve --port 8077
```

The LLM server on `:8060` is only needed for an ingest, not for browsing. If a fresh throwaway DB is ever needed for development, point `DB_PATH` at a different file and `garden init-db` it - never rebuild the live `data/garden.db`.

---

## Project shape

```
inventory/
├── pipeline/                  # PRODUCTION transcribe/parse/resolve (Phase 0). Source of truth.
├── experiments/               # E-01..E-14 - history only, NOT read at runtime.
│                              #   E-13/E-14 = the transcription experiments (RESULTS.md each).
├── garden_inventory/          # FastAPI app
│   ├── routes/                # dashboard, scorecard, jobs, locations_plants, segments, review
│   ├── taxonomy.py            # GBIF family/IUCN + POWO native-region enrichment
│   ├── biodiversity.py        # curatorial metrics + collection scorecard
│   ├── corrections.py         # the only writer of known_corrections (T-27/T-23a)
│   ├── nav.py                 # top-nav counters + ingest_active flag
│   ├── templates/             # Jinja2
│   ├── stages/                # the six ingest stage wrappers + orchestrator
│   └── static/style.css
├── migrations/0001..0006   # 0006 drops the render-only tables (render pipeline cut)
├── specs/{requirements,design,tasks,journal}.md
├── docs/{glossary,runbook}.md
└── STATUS.md (this file)
```

---

## Environment

- **Python venv:** `source ~/Projects/.venv/bin/activate` before anything that imports project deps. Python is `python3`.
- **LLM + VLM:** one llama.cpp `llama-server` on `:8060` serving Gemma 4 26B-A4B (multimodal via `--mmproj`). Launch with `scripts/launch-llm.sh`. The user starts the server.
- **Transcription:** `whisper-timestamped` (Python, openai-whisper + DTW). Runs in PyTorch on the GPU. Model `large-v3` (downloaded to `~/.cache`). whisper.cpp is no longer used by the transcribe stage.
- **PlantNet:** `PLANTNET_API_KEY` in `.env` (gitignored, present). Daily limit 500.
- **Hardware:** DGX Spark, 128 GB unified RAM.

---

## Critical rules carried forward

- **The database is the single runtime source of truth for every stage handoff.** The app layer never reads experiment-era files. The 2026-05-15 regression was exactly this rule being violated - do not reintroduce a file-based read path.
- **Never put specific plant names in prompts.** Plant names are the answers; examples create overfit. (Test fixtures may use them - they are not prompts.)
- **LLM never emits timestamps.** Parse aligns mentions to the transcript via a forward-cursor walk after the LLM call; the timestamp is read from whisper-timestamped's per-word timings (anchored to the plant word in the phrase, not the leading filler).
- **Parse layer is verbatim only.** No normalisation, no taxonomic inference. The resolver owns that.
- **Update specs before code.** Spec-driven project. Behaviour change -> requirements/design/tasks first, journal the why.
- **Don't rewrite from scratch when refactoring.** Port-and-trim. The parse prompt especially is high-risk - layered rules average, they don't prioritise.
- **A green test suite does not prove the pipeline is wired together.** Stage tests seed their own DB rows; they are blind to handoff breaks. Run a real end-to-end ingest against ground truth periodically.
- **No time estimates for AI work.** Describe scope by files/call-sites/tests.

## Resolver-era rules

- **Text channels are not independent.** LLM, GBIF, Wikipedia, peel-and-validate, reconsider all flow through one parse decision. PlantNet (image slot) is the only LLM-independent signal. Hence three slots: `text` / `image` / `garden_context`.
- **Image-text disagreement always demotes to `needs_review`** even at a high text score. The user resolves visually. (This is correct; the strawberry false positive was bad *frame* evidence, not a bad rule - T-09b fixes the frame.)
- **Top-1 accuracy is noisy across runs (5pp).** Track top-3 as the stable metric.
- **Three-tier UX:** `auto_confirm` -> `/glance`, `needs_review` -> `/review`, `needs_id` -> `/unknown`.
- **Garden context is a constraint set, not a probability prior.** Tiebreakers, never promotions above the speaker's specificity ceiling.

---

## Open questions / loose ends

- **Channel weights inside the text slot** - uniform in `pipeline/resolve.py`. Tune once T-41 (eval in CI) runs. Known concrete case: a family-rank Wikipedia candidate outranked a genus-rank PlantNet candidate (see journal Challenges 2026-05-15) - fix belongs in T-41.
- **m_17 in ground truth** - one row in `pipeline/truth/ground_truth.md` still unfilled.
- **Pipeline directory location** - `pipeline/` at project root; open whether to move under `garden_inventory/` once the resolver stabilises.
- Repo is not yet `git init`'d as its own repo. `.gitignore` is ready.

---

## v2 backlog (deferred, not lost)

- Plant summary across locations (side-by-side comparison view)
- Cross-run discourse memory (v1 is per-run only)
- Parsed reconsider audit view (structured, not raw JSON)
- Tuned text-slot channel weights

---

## Key recent journal pointers

Read the **2026-05-16** entries in `specs/journal.md`:

- **Decisions** - whisper-timestamped chosen (E-13+E-14); pause-based mention splitting dropped (manual-add instead); count summing / latest-run-wins; T-09b; T-27 pick-candidate; T-23a re-attribute.
- **Challenges** - wrong-plant frames traced to whisper word-timestamp drift; the E-13 metric bug (counted segment edges, scored `-ml 1` trivially - re-scored properly); T-23 presence/dormant scope correction; `recompute_inventory` count_conflicts idempotency bug.
- The 2026-05-15 entries (PlantNet image-slot regression, etc.) remain relevant background.

Lesson worth carrying: an experiment's metric must measure the real thing - E-13's first metric was a proxy a candidate satisfied trivially; E-14 judged on the extracted video frame, which is unambiguous.

# STATUS - garden-inventory

> Where the project is and where to pick up. A current snapshot - the
> decision history lives in `specs/journal.md`, the task list in
> `specs/tasks.md`.

Last updated: 2026-06-04.

---

## DO NOT RE-INGEST OR RE-RUN THE PIPELINE

**Hard rule.** Do not run `garden ingest` or `garden reresolve` against the
live `data/garden.db` - it overwrites the user's reviewed inventory. A change
to a pipeline stage (parse, resolve, ...) therefore only affects hypothetical
*future* ingests; to apply such a change to existing data, write a one-off
data fix and get explicit approval before running it. Running `pytest` is
fine - tests use throwaway temp databases.

Re-ingesting the *same video* also double-counts its plants (an
`add_or_update` run sums). The upload page warns when a video's content hash
matches an already-ingested run.

---

## For someone (or Claude) starting fresh

Read, in order:

1. This file - all of it, especially the NO RE-INGEST rule and the rules at
   the bottom.
2. `~/.claude/CLAUDE.md` (global preferences) and `CLAUDE.md` in this
   directory (project conventions).
3. `specs/journal.md` - the **Decisions** and **Lessons learned** sections,
   newest first.
4. `specs/tasks.md` - the ordered task list.
5. `specs/requirements.md` / `specs/design.md` as the task needs.
6. `docs/user-guide.md`, `docs/runbook.md`, `docs/glossary.md`.

---

## What is built

The app ingests a spoken garden walkthrough into a persistent inventory and
lets you browse, review, and correct it. No video output - the render
pipeline was dropped (journal 2026-05-17).

**Pipeline (`pipeline/`)** - parse, resolve, discourse, validate/PlantNet,
locate. The source of truth for parse + resolve; the app layer wraps it.

**App backend (`garden_inventory/`)** - config, db + migrations, models, the
six ingest stage wrappers, `taxonomy.py` (GBIF/POWO/IUCN enrichment),
`biodiversity.py` (curatorial metrics + scorecard), the orchestrator, a
daemon-thread worker, the CLI, the FastAPI server.

**Web app** (`routes/` + `templates/`, green-forward visual design):

- `/` dashboard - count tiles, the diversity scorecard, the zone table
  (each zone with a photo thumbnail), the actions line (which includes a
  "shuffle all photos" action that reshuffles every plant and zone
  thumbnail in one pass), a masthead strip
- `/scorecard` - the collection scored against institutional benchmarks;
  `/scorecard/threatened` lists the threatened plants with thumbnails
- `/plants` - the sortable master plant table with a photo thumbnail
  column; `/plants/{id}` plant detail with a photo gallery
- `/locations`, `/locations/{id}` (zone page with thumbnails, rename,
  "walk this zone"), `/locations/{id}/walk` - the zone walkthrough; walk
  cards carry a `return_to` so editing an observation lands you back on
  the same card
- `/diversity/regions` - the 9 botanical continents drill-down, with
  thumbnails
- `/upload` (ingest, with a duplicate-video warning), `/jobs`, `/jobs/{id}`
- `/manual-add` - add a plant the pipeline missed: upload a photo (resized
  to 1600 px), optionally draw a box (T-62) so PlantNet identifies the
  crop, then optionally run PlantNet, or attach to an existing plant, or
  add an unknown; `?near_obs={id}` anchors the add to a video frame next
  to an existing observation (T-29a)
- `/glance`, `/review`, `/unknown` - the three review queues
- `/mentions/{id}` - the per-observation editor: a Plant vs Observation
  layout, pick a candidate, redraw the crop box + re-run PlantNet (works
  for manual-add observations too - T-62 made the redraw page use the
  cached frame file directly when there's no source video), nudge the
  frame (T-27c), pick a PlantNet candidate, mark unknown, re-attribute,
  move zone, edit count, upload + pin + delete user photos (T-61)
- `/settings` - per-installation values (T-63): garden area in m² (drives
  the species-density scorecard row, T-64) and the optional PlantNet API
  key. Replaces the env vars `GARDEN_AREA_SQM` and `PLANTNET_API_KEY`
- `/search` - find plants by name or note
- A PlantNet daily-quota warning banner; an ingest-running banner

**Editor tools** - pick-candidate, redraw crop box (T-27a, save and
re-run-PlantNet are separate steps), nudge a mention's frame (T-27c),
mark still unknown (T-27b), re-attribute, bulk re-attribute, manual add
(T-29) incl. video-frame-anchored (T-29a), rename zones, move an
observation's zone, edit a plant's identity and family, reshuffle all
thumbnail photos from the dashboard (T-60), upload user photos to an
observation and pin one as the plant snapshot (T-61), manual-add bbox
draw + crop before PlantNet (T-62), Settings page for `garden_area_sqm`
and `plantnet_api_key` (T-63), species-density row on the scorecard
(T-64).

293 tests pass; the repo is ruff-clean. `main` is on
`github.com/amegilla-ai/garden-inventory`. Licensed PolyForm Noncommercial
1.0.0 (source-available - see `LICENSE.md`).

**Docs** - current as of 2026-05-19: `README.md`, `LICENSE.md`, `STATUS.md`,
`docs/user-guide.md`, `docs/runbook.md`, `docs/glossary.md`, and
`specs/design.md` refreshed against the built system.

---

## What is next

**Session 2026-06-04 (diversity work, committed):**

- **REQ-062 / T-79 - Monotypic-genera view.** New `genus_species_count` on
  `plants` (migration 0010), sourced from POWO; `/diversity/monotypic` lists
  the held plants whose genus is monotypic worldwide. Live DB backfilled
  (one-off, no re-ingest). Data fixes along the way: genus misspellings
  (Lagarostrobos, Sinningia, Sarracenia), deleted a junk `Testus plantus`
  record, fixed the `Poaeceae`->`Poaceae` family typo.
- **REQ-063 / T-80 - Taxonomy breakdown** (`/diversity/taxonomy`): deepest
  genera (2+ species held), monotypic genera, and a family-coverage grid
  grouped by APG IV order (bundled `garden_inventory/data/apg_orders.json`)
  showing held families shaded by count and the orders held nothing in as
  gaps. Held family cells link to `/plants?family=NAME` (new filter on the
  plant list). Dashboard Monotypic tile replaced with a Taxonomy nav tile.
- **REQ-042 - Taxa-to-plant ratio removed** from the scorecard (the metric was
  not adding signal); scored benchmarks now families / pure species /
  threatened + informational density.

Note: `.gitignore` `data/` was anchored to `/data/` this session so the new
`garden_inventory/data/` package dir is committed (was being silently
ignored).

**Pick up here.** Branch `ui-review-and-cleanup` is still the working branch.
One commit (`67cfddc` - T-61 user photos on observations) was made today;
T-62/63/64 work that landed after that commit is **uncommitted** in the
working tree at session end. Restart point tomorrow: review the dirty
tree (`git status`, `git diff`), decide whether to commit T-62/63/64 as
one batch or split, then move to whichever is next on the agenda.

**Uncommitted-tree summary (at end of session 2026-05-20):**

```
new files:
  garden_inventory/image_resize.py
  garden_inventory/routes/settings.py
  garden_inventory/settings_store.py
  garden_inventory/templates/manual_add_bbox.html
  garden_inventory/templates/settings.html
  migrations/0009_app_settings.sql

modified:
  .env.example                 (env vars deprecated)
  CLAUDE.md                    (note about shared specs)
  STATUS.md                    (this file)
  docs/glossary.md             (Anthropogenic Density -> Species density)
  garden_inventory/biodiversity.py  (T-64 density row)
  garden_inventory/config.py        (removed env-var fields)
  garden_inventory/routes/dashboard.py, scorecard.py  (read from settings_store)
  garden_inventory/routes/manual_add.py  (T-62 bbox flow, T-63 key lookup, resize)
  garden_inventory/routes/observation_photos.py  (uses shared image_resize)
  garden_inventory/routes/review.py  (T-63 key lookup, redraw 404 fix)
  garden_inventory/server.py  (routers + bootstrap_from_env)
  garden_inventory/stages/orchestrator.py  (PlantNet key from app_settings)
  garden_inventory/static/style.css  (T-63 settings form, density tile size,
                                       scorecard column removal)
  garden_inventory/templates/base.html  (Settings nav link)
  garden_inventory/templates/manual_add.html  (Draw-a-box-first button)
  garden_inventory/templates/scorecard.html  (dropped World-class column)
  specs/requirements.md, tasks.md, journal.md
                  (REQ-050..052, T-62..64, plus REQ-053..061, T-65..78 spec)
  tests/test_db.py, test_manual_add.py
       (gitignored tree: also test_orchestrator.py, test_manual_add_bbox.py,
        test_settings.py, test_observation_photos.py, test_biodiversity.py)
```

**Today's session (2026-05-20):**

1. **Committed - T-61** user photos on observations (REQ-049). Upload a
   photo to a mention's observation; pin one as the plant snapshot across
   the app. Migration 0008, `garden_inventory/routes/observation_photos.py`,
   shuffle picker reads pinned photo first. Commit `67cfddc`.
2. **Uncommitted - T-62** manual-add bbox before PlantNet (REQ-050).
   Optional "Draw a box first" step on `/manual-add` - the bbox lives in a
   sidecar JSON alongside the staged photo, Identify crops to the bbox
   before sending to PlantNet, the bbox persists onto a `placements` row
   at finalise. Also fixed the redraw flow for manual-add observations
   (`/observations/{id}/placement` now works when there's no source
   video, by using the cached frame file directly).
3. **Uncommitted - T-63** Settings page (REQ-051). New `app_settings` table
   (migration 0009). `garden_area_sqm` and `plantnet_api_key` moved out of
   `.env` entirely; the Settings page (`/settings`, link in top-nav) is
   the only writer. One-shot bootstrap on app startup copies any legacy
   env value into `app_settings` the first time after the migration runs.
4. **Uncommitted - T-64** species density on the scorecard (REQ-052).
   New "Species per m²" row, informational (`met = None`). Institutional
   reference text on the row removed - the institutional comparison was
   misleading because their figures divide all taxa by all grounds
   (including paths/lawns), so a domestic ex-situ collection appears
   denser by an artefact of the geometry. The World-class column on the
   scorecard page was dropped accordingly. Number-tile font size shrunk
   from 1.7rem to 1.3rem; tile labels switched from DM Mono to Inter
   Semibold at 0.7rem for readability.
5. **Shared resize helper** - factored `_resize_and_save` and
   `_exif_captured_at` out of `routes/observation_photos.py` into
   `garden_inventory/image_resize.py`. Manual-add upload now resizes too
   (1600 px long edge, JPEG q85). Both routes use the same helper.
6. **Spec only - REQ-053..061 / T-65..78: bonsai-collection.** A new
   sibling app specced (no code). Individuals-first schema with a
   spine + attribute bag; pots as independent entities with repot
   history; log entries with parsed categories from
   `bonsai_collection/log_categories.json`; multi-photo galleries with
   one chosen reference; VLM identity matching against reference
   photos; per-tree image-selection UI after a walk; manual tree add
   and manual log entries (single + bulk) as first-class flows.
   `pipeline/` becomes the shared substrate between the two apps;
   per-domain prompts live in each package. See journal entry
   2026-05-20 under `### bonsai-collection`.

**Tomorrow's choices:**

- **Commit the dirty tree** - T-62/63/64 plus the shared resize helper.
  Probably one commit per task is cleanest; the resize refactor can ride
  with T-63 or stand alone.
- **Pick up the bonsai work** - T-65 (the pipeline neutrality audit) is
  the natural first step; it's read-only and the deliverable is a short
  journal note. T-66 (`bonsai_collection/` package scaffolding) follows.
- **Or push on the deferred packaging work** - REQ-047 (multi-garden)
  and REQ-048 (LLM-less viewer bundle) are still open. The Settings
  page (T-63) was specced as the first piece of that puzzle; the
  remaining tasks (multi-garden DB layout, viewer mode, PyInstaller
  bundle) are not yet specced.

The notable open items (older garden backlog):

- Editor: **T-26** edit segment boundaries, **T-23b** archive plants,
  **T-22d/e/g**.
- **T-54** zone page lists the family names (small).
- **T-45/46** scorecard recommendations + a publishable report card.
- **T-34** run history + delete.
- Release prep: **T-38** fixtures, **T-40** CI, **T-41** resolver eval in CI.

---

## Open bugs / findings

Genuinely open (fixed bugs are in the journal, not here):

- **Parse never extracts spoken notes.** `requirements.md` specs an
  observation `notes` slot ("anything else said about the plant"); the parse
  prompt never emits it, so `plant_observations.notes` / `mentions.notes` are
  always NULL from ingest. Decided 2026-05-18 to leave them as
  manual-entry-only.
- **Parse mis-tags a count.** "N of whatever those things are" can be tagged
  `attach_to_previous` (a count-fold) when it is really N unidentified plants.
  One parse-prompt rule change; hand-check the next ingest's parse output.
- **Run-9 finding.** A speaker-disclaimed plant ("something I don't know what
  that is") resolved to a confident PlantNet ID instead of `needs_id` - a
  resolver-policy question, undecided.
- **The SSE job page may not update live** without a manual refresh - the
  mechanism reads correct on inspection; needs a live diagnosis.
- **Family-rank can outrank genus-rank**, the resolver mangles "Callitris" -
  resolver-scoring fix; add a targeted unit test for the Callitris case.

---

## Live dataset

`data/garden.db` (default path, persistent, gitignored) holds the user's
reviewed inventory across **23 ingest runs**: ~409 observations (381 live),
~269 plants, 12 zones (8 with live inventory). Frames in `data/frames/`,
videos in `videos/`, photo uploads in `data/uploads/`, DB backups in
`backups/` - all gitignored.

**Real reviewed data - do not re-ingest** (see the rule at the top). To
browse it, run the app:

```bash
cd ~/Projects/garden-apps/inventory && source ~/Projects/.venv/bin/activate
garden serve --port 8077
```

`scripts/dev-restart.sh` restarts a running server cleanly. The LLM server on
`:8060` is only needed for an ingest, not for browsing. For development with a
throwaway DB, point `DB_PATH` at a different file and `garden init-db` it -
never rebuild the live `data/garden.db`.

---

## Project shape

```
inventory/
├── pipeline/         # PRODUCTION transcribe/parse/resolve. Source of truth.
│                     # The shared substrate for both apps - the bonsai
│                     # variant (REQ-053, not built) will import this too.
├── experiments/      # E-01..E-14 - history only, not read at runtime
├── garden_inventory/ # FastAPI app
│   ├── routes/       # dashboard, scorecard, diversity, jobs, locations_plants,
│   │                 #   segments, review, manual_add, observation_photos,
│   │                 #   settings
│   ├── stages/       # the six ingest stage wrappers + orchestrator
│   ├── taxonomy.py   # GBIF family/IUCN + POWO native-region enrichment
│   ├── biodiversity.py  # curatorial metrics + collection scorecard
│   ├── corrections.py   # the only writer of known_corrections
│   ├── nav.py        # top-nav counters + quota / ingest banners
│   ├── frames.py     # plant/zone thumbnail picker (T-60), with pinned-photo
│   │                 #   override (T-61)
│   ├── image_resize.py  # shared photo-upload resize (T-61, T-62 / REQ-049,050)
│   ├── settings_store.py # app_settings reader/writer (T-63 / REQ-051)
│   ├── templates/    # Jinja2
│   └── static/       # style.css + self-hosted fonts/
├── bonsai_collection/ # PLANNED, NOT BUILT - sibling FastAPI app (REQ-053)
├── migrations/0001..0009
├── specs/{requirements,design,tasks,journal}.md   # shared across both apps,
│                                                   # split by `### app-name`
│                                                   # sub-headings inside
├── docs/{user-guide,runbook,glossary}.md
├── scripts/{launch-llm,dev-restart}.sh
└── STATUS.md (this file)
```

---

## Environment

- **Python venv:** `source ~/Projects/.venv/bin/activate` before anything
  that imports project deps. Python is `python3`.
- **LLM + VLM:** one llama.cpp `llama-server` on `:8060` serving Gemma 4
  26B-A4B (multimodal via `--mmproj`). Launch with `scripts/launch-llm.sh`.
  The user starts the server.
- **Transcription:** `whisper-timestamped` (openai-whisper + DTW), GPU,
  model `large-v3`.
- **PlantNet:** `PLANTNET_API_KEY` in `.env`. Daily limit 500; a warning
  banner shows at 50% / 80% / 100%.
- **Hardware:** DGX Spark, 128 GB unified RAM.

---

## Rules carried forward

- **The database is the single runtime source of truth for every stage
  handoff.** The app layer never reads experiment-era files.
- **Update specs before code.** Behaviour change -> requirements / design /
  tasks first, journal the why.
- **Never put specific plant names in prompts.** Plant names are the answers;
  examples create overfit. (Test fixtures may use them.)
- **The LLM never emits timestamps.** Parse aligns mentions to the transcript
  via a forward-cursor walk; the timestamp comes from whisper's per-word
  timings.
- **Parse is verbatim only.** No normalisation, no taxonomic inference - the
  resolver owns that.
- **Don't rewrite from scratch when refactoring.** Port-and-trim. The parse
  prompt especially is high-risk - layered rules average, they don't
  prioritise.
- **A green test suite does not prove the pipeline is wired together.** Stage
  tests seed their own DB rows; run a real end-to-end ingest periodically.
- **No time estimates for AI work.** Describe scope by files / call-sites /
  tests.

## Resolver rules

- **Text channels are correlated; only the image (PlantNet) channel is
  independent.** Three evidence slots: text / image / garden_context.
- **Image-text disagreement always demotes to `needs_review`** even at a high
  text score - the user resolves visually.
- **Top-1 accuracy is noisy across runs (~5pp).** Track top-3 as the stable
  metric.
- **Garden context is a constraint set, not a probability prior** -
  tiebreakers, never promotions above the speaker's specificity ceiling.
- **Three-tier review UX:** `auto_confirm` -> `/glance`, `needs_review` ->
  `/review`, `needs_id` -> `/unknown`.

---

## v2 backlog (deferred, not lost)

- Plant summary across locations (side-by-side comparison view)
- Cross-run discourse memory (v1 is per-run only)
- Tuned text-slot channel weights
- Multiple gardens / export a garden + LLM-less viewer (REQ-047/048)
- **bonsai-collection** sibling app (REQ-053..061 / T-65..78) - planned
  2026-05-20, no code yet. The natural next pickup if you want to start
  on it is T-65 (the pipeline neutrality audit) which is read-only.

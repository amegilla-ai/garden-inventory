# STATUS - garden-inventory

> Where the project is and where to pick up. A current snapshot - the
> decision history lives in `specs/journal.md`, the task list in
> `specs/tasks.md`.

Last updated: 2026-07-12.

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
  column and a genus filter; `/plants/{id}` plant detail with a photo
  gallery
- `/report` - printable collection report (REQ-045 / T-46): count tiles +
  diversity metrics, taxonomic breakdown, and the threatened-taxa list,
  dated at the top, with a `@media print` block that hides nav and editor
  chrome
- `/export/plants.csv` - downloadable CSV, one row per plant (genus,
  species, cultivar, common name, family, inventory count, observation
  count); stdlib `csv`, no new deps (REQ-062)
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

**Offline phone viewer** (`garden export-viewer`, REQ-048 / T-81) - a
static, installable PWA copy of the inventory for browsing on an Android
phone with the Spark powered off. `garden export-viewer [--out PATH]
[--name NAME]` writes a `viewer/` folder (default `output/viewer/`): an
`index.html` + vanilla-JS app, `data.json` snapshot, self-hosted fonts, a
service worker precaching everything, and per-plant + per-zone WebP images
(320 px thumb / 640 px detail, ~20 MB on the live dataset). Four read-only
tabs - Garden (specimen strip, tiles, metrics), Zones (photo-banner cards),
Plants (search -> detail with full Order->Family->Genus->Species lineage,
native-range chips, monotypic chip), and Reports (full scorecard,
threatened taxa, deepest/monotypic genera, native regions, families by
order). Herbarium-plate visual identity (Fraunces/Inter/DM Mono, light +
dark). Pure read of the DB and image caches - never writes the DB or runs
the pipeline. The report numbers come from a shared `reports.py` module the
web routes also use, so they match the web app. Refresh is manual
(re-export + reload on the phone).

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

326 test functions; the repo is ruff-clean. `main` is on
`github.com/amegilla-ai/garden-inventory`. Licensed PolyForm Noncommercial
1.0.0 (source-available - see `LICENSE.md`).

**Docs** - current as of 2026-07-12: `README.md`, `LICENSE.md`, `STATUS.md`,
`docs/user-guide.md`, `docs/runbook.md`, `docs/glossary.md`,
`docs/plant-stories-pipeline.md`, and `specs/design.md` refreshed against the
built system (the offline phone viewer is documented in all of them). The vLLM
serving switch is reflected in the README, user-guide, runbook, and journal.

---

## What is next

**Recently committed (through 2026-07-09, branch `ui-review-and-cleanup`):**

- **Offline phone viewer** (REQ-048 / T-81, 2026-07-12, uncommitted in the
  working tree). New `garden export-viewer` CLI + `garden_inventory/
  export_viewer.py` build a static installable PWA under `output/viewer/`;
  new `garden_inventory/viewer_assets/` (HTML/CSS/JS/manifest/sw + PWA
  icons generated at export) and a shared `garden_inventory/reports.py`
  (report computations lifted out of the diversity / scorecard / report
  routes so the viewer and web app share one source of truth). Four
  read-only tabs incl. a Reports tab mirroring the web reports; per-plant
  order / native regions / monotypic flag. Photos re-encoded to WebP.
  `pyproject.toml` package-data now ships `viewer_assets/` and
  `static/fonts/`. See journal 2026-07-12.
- **Report + CSV export** (commits `0159d9e`, `f202b4b`). `GET /report`
  (REQ-045 / T-46) - printable page combining count tiles + diversity
  metrics, taxonomic breakdown, and the threatened-taxa list, dated, with
  a print stylesheet that hides nav and editor chrome. `GET
  /export/plants.csv` (REQ-062) - one row per plant, stdlib `csv`, no new
  deps. Nav link added; image-shuffle fix and a genus filter on `/plants`
  rode along.
- **Diversity work** (commit `2e746fc`, session 2026-06-04). Monotypic-
  genera view (`/diversity/monotypic`, `genus_species_count` from POWO,
  migration 0010, live DB backfilled), taxonomy breakdown
  (`/diversity/taxonomy` - deepest genera, monotypic genera, APG IV
  family-coverage grid from bundled `apg_orders.json`, held cells link to
  `/plants?family=NAME`), and taxa-to-plant ratio removed from the
  scorecard. Data fixes: genus misspellings, deleted junk `Testus plantus`
  record, `Poaeceae`->`Poaceae` family typo.
- **Settings, manual-add bbox, species density, user photos** (T-61..64,
  REQ-049..052). Settings page (`app_settings` table, `garden_area_sqm`
  and `plantnet_api_key` moved out of `.env`), manual-add draw-a-box
  before PlantNet, species-per-m² scorecard row, user photos pinnable as
  the plant snapshot, shared `image_resize` helper.

**Working tree:** the offline phone viewer (REQ-048 / T-81, listed above) is
uncommitted, along with untracked `scripts/make_highlight_video.py`. Branch
`ui-review-and-cleanup` has not been merged to `main`.

**What is next**

User-requested future actions (2026-07-09):

- **Reduce PDF size for reports.** The `/report` page prints to a large
  PDF; shrink it (image resizing / compression in the print path, or a
  print-specific image variant). Not yet specced.
- **Visual map for selected zones.** A spatial layout view of chosen zones
  (rather than the current table/thumbnail listing). Needs a design pass -
  no location coordinates exist today, and GPS / location services are
  explicitly out of scope (see journal), so this is a hand-placed or
  schematic map, not geo. Spec + design decision needed before code.
- ~~**Add Stories to each plant and observation as optional.**~~ Done
  2026-07-12 as **notes on both plant and observation**. Decision: reuse the
  existing `notes` fields rather than add a separate "story" column - both were
  essentially unused (2 plants, 0 observations) and `plants.notes` already
  prompts for history/provenance. The plant-notes edit and the observation
  edit endpoint already existed; the only gap was the mention editor hiding
  observation notes in a hidden field. Now `/mentions/{id}` has an editable
  "Notes for this sighting" textarea, and the offline viewer shows the plant
  note + per-sighting notes (with zone) read-only on the plant card.
- **Plant stories researched and loaded** (2026-07-12). A four-step research
  pipeline (`scripts/plant_stories.py`, `plant_news_stories.py`,
  `plant_combine_stories.py`, `load_stories_to_notes.py`; see
  `docs/plant-stories-pipeline.md`) produced a botanical + news/discovery story
  per species, merged them de-duplicated into `docs/plant-combined-stories.md`,
  and loaded them into `plants.notes` (294 rows; DB backed up first). Notes now
  render as Markdown - full-width "Notes" section on the web plant page via new
  `garden_inventory/story_md.py`, matching `storyMd` in the viewer's `app.js`.
  Observation-level notes remain empty (none ever entered; parser never emits
  them) so the phone's per-sighting notes show nothing - by data, not by bug.
- **LLM serving switched to vLLM** (2026-07-12). Gemma now served by vLLM on
  `:8000` (spark-vllm-docker recipe `gemma4-26b-a4b`, FP8) after a thermal
  shutdown under llama.cpp; `.env` sets `LLM_BASE_URL`/`LLM_MODEL`, llama.cpp on
  `:8060` is the fallback. Vision on vLLM unverified. See runbook + journal.


Deferred / open backlog:

- **bonsai-collection** (REQ-053..061 / T-65..78) - specced, no code.
  Natural first pickup is T-65 (pipeline neutrality audit, read-only,
  deliverable is a short journal note), then T-66 (`bonsai_collection/`
  scaffolding).
- **Packaging** - REQ-047 (multi-garden, one DB file per garden) still open;
  multi-garden DB layout and a PyInstaller bundle not yet specced. REQ-048
  (the LLM-less viewer) is now built as the offline phone viewer (T-81).
- Editor: **T-26** edit segment boundaries, **T-23b** archive plants,
  **T-22d/e/g**.
- **T-54** zone page lists the family names (small).
- **T-45** scorecard recommendations (T-46 report card is now done).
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

`scripts/dev-restart.sh` restarts a running server cleanly. The LLM server
(vLLM on `:8000`, or llama.cpp on `:8060`) is only needed for an ingest, not
for browsing. For development with a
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
│   ├── reports.py    # shared report computations - taxonomy / regions /
│   │                 #   threatened (used by web routes + the viewer, T-81)
│   ├── export_viewer.py # offline phone viewer builder (REQ-048 / T-81)
│   ├── viewer_assets/   # the viewer's static HTML/CSS/JS/manifest/sw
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
- **LLM + VLM:** vLLM on `:8000` serving `google/gemma-4-26B-A4B-it` (FP8
  online quant), via the spark-vllm-docker recipe (switched 2026-07-12 after
  a thermal shutdown under llama.cpp). Launch:
  `~/vllm/spark-vllm-docker/run-recipe.sh gemma4-26b-a4b --solo`.
  `.env` sets `LLM_BASE_URL` / `LLM_MODEL`; remove those lines to fall back
  to llama.cpp on `:8060` (`scripts/launch-llm.sh`). The user starts the
  server. Vision (the locate stage) is untested on vLLM - verify with an
  image request before the next ingest.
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
- Multiple gardens (REQ-047). The LLM-less viewer (REQ-048) is built - the
  offline phone viewer (T-81)
- **bonsai-collection** sibling app (REQ-053..061 / T-65..78) - planned
  2026-05-20, no code yet. The natural next pickup if you want to start
  on it is T-65 (the pipeline neutrality audit) which is read-only.

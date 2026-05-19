# STATUS - garden-inventory

> Where the project is and where to pick up. A current snapshot - the
> decision history lives in `specs/journal.md`, the task list in
> `specs/tasks.md`.

Last updated: 2026-05-19.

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
- `/manual-add` - add a plant the pipeline missed: upload a photo (shown
  back) then optionally run PlantNet, or attach to an existing plant, or
  add an unknown; `?near_obs={id}` anchors the add to a video frame next
  to an existing observation (T-29a)
- `/glance`, `/review`, `/unknown` - the three review queues
- `/mentions/{id}` - the per-observation editor: a Plant vs Observation
  layout, pick a candidate, redraw the crop box + re-run PlantNet,
  nudge the frame (T-27c), pick a PlantNet candidate, mark unknown,
  re-attribute, move zone, edit count
- `/search` - find plants by name or note
- A PlantNet daily-quota warning banner; an ingest-running banner

**Editor tools** - pick-candidate, redraw crop box (T-27a, save and
re-run-PlantNet are separate steps), nudge a mention's frame (T-27c),
mark still unknown (T-27b), re-attribute, bulk re-attribute, manual add
(T-29) incl. video-frame-anchored (T-29a), rename zones, move an
observation's zone, edit a plant's identity and family, reshuffle all
thumbnail photos from the dashboard (T-60).

293 tests pass; the repo is ruff-clean. `main` is on
`github.com/amegilla-ai/garden-inventory`. Licensed PolyForm Noncommercial
1.0.0 (source-available - see `LICENSE.md`).

**Docs** - current as of 2026-05-19: `README.md`, `LICENSE.md`, `STATUS.md`,
`docs/user-guide.md`, `docs/runbook.md`, `docs/glossary.md`, and
`specs/design.md` refreshed against the built system.

---

## What is next

**Pick up here:** the 2026-05-19 editor / UX / thumbnails pass is finished and
committed on branch `ui-review-and-cleanup` (T-29, T-29a, T-27c, T-60 all
done); nothing is mid-flight. Open a PR for that branch, or pick a backlog
item below from `specs/tasks.md`; specs before code, as usual.

**Tomorrow's focus - packaging.** Two distinct things to think through:

1. **Public repo.** What needs to leave / be reshaped before a public release:
   licence already done (PolyForm Noncommercial 1.0.0). Likely work: scrub
   personal identifiers, decide what `data/` / `videos/` / `backups/` policy
   says, the `experiments/` history, the screenshots (`*.png` in the repo
   root), whether the `tests/` dir stays local-only (it's gitignored by
   policy - see journal 2026-05-16) or ships, the WIKIPEDIA_CONTACT default.
2. **Consumer output - a viewer for someone without the hardware.**
   After an ingest the recipient has a populated `data/garden.db` and the
   uploads / cached frames, but no GPU and no LLM. What they need to
   *read* the garden is far less than what we need to *build* it: the
   FastAPI app browses the database read-only (no PlantNet, no models). A
   read-only mode that disables ingest, manual-add, and shuffle would be
   the minimum; the bigger question is the bundle - DB + frames +
   thumbnails - and whether it's an exported zip, a snapshot DB, or a
   pre-rendered static site. REQ-047/048 already mark this v2 territory
   ("export a garden + LLM-less viewer") - revisit those.

The notable open items:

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
  always NULL from ingest. The notes fields are manual-entry-only. Decided
  2026-05-18 to leave them as manual fields rather than implement the parse
  extraction (high-risk; wants the E-15 eval harness).
- **Bug 1 - parse mis-tags a count.** "N of whatever those things are" can be
  tagged `attach_to_previous` (a count-fold) when it is really N unidentified
  plants. Wants experiment E-15 (a parse eval) before touching `parse.md`.
- **Run-9 finding.** A speaker-disclaimed plant ("something I don't know what
  that is") resolved to a confident PlantNet ID instead of `needs_id` - a
  resolver-policy question, undecided.
- **The SSE job page may not update live** without a manual refresh - the
  mechanism reads correct on inspection; needs a live diagnosis.
- **Family-rank can outrank genus-rank**, the resolver mangles "Callitris" -
  resolver-scoring items, fix belongs with T-41 (needs the eval harness).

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
├── experiments/      # E-01..E-14 - history only, not read at runtime
├── garden_inventory/ # FastAPI app
│   ├── routes/       # dashboard, scorecard, diversity, jobs, locations_plants,
│   │                 #   segments, review, manual_add
│   ├── stages/       # the six ingest stage wrappers + orchestrator
│   ├── taxonomy.py   # GBIF family/IUCN + POWO native-region enrichment
│   ├── biodiversity.py  # curatorial metrics + collection scorecard
│   ├── corrections.py   # the only writer of known_corrections
│   ├── nav.py        # top-nav counters + quota / ingest banners
│   ├── templates/    # Jinja2
│   └── static/       # style.css + self-hosted fonts/
├── migrations/0001..0006
├── specs/{requirements,design,tasks,journal}.md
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

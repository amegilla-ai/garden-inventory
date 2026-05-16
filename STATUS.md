# STATUS - garden-inventory

> Status board for "where we are / what's next".

Last updated: 2026-05-16 (end of the transcription/timestamp session - E-13, E-14, whisper-timestamped)

---

## For Claude starting fresh

**The ingest backend and most of the Phase-2 web app are built. The transcriber was just changed to whisper-timestamped. There are TWO fresh known bugs (see Open bugs) - look at those first, then continue the editor tasks.**

Done: Phase 0 (resolver at `pipeline/`), Phase 1 (T-01-T-15), Phase 2 web app **T-16 through T-22c**, **T-09b**, **T-27** (pick-candidate), **T-23** (edit/delete observation), **T-23a** (re-attribute). Also recent: **count summing** (REQ-011 - within-run observations sum, latest run wins, no count conflicts) and the **transcription change** - the transcribe stage now uses **whisper-timestamped** (settled by experiments E-13 + E-14) for accurate per-word timestamps. **211 tests pass; whole repo is ruff-clean.** Nothing is committed (no git repo yet).

**Read in this order, do not skip:**

1. This file (STATUS.md) - all of it
2. `~/.claude/CLAUDE.md` (global preferences) and `CLAUDE.md` in this directory (project conventions)
3. `specs/journal.md` - read the **2026-05-16** Decisions and Challenges entries. This session ran two experiments (E-13, E-14) on transcription, changed the transcriber, did count summing, and built three editor actions. All 2026-05-16 entries are live context. (The 2026-05-15 entries are still relevant background.)
4. `specs/tasks.md` - everything through T-23a plus T-09b/T-27 is `[x]`. `experiments/E-13/RESULTS.md` and `experiments/E-14/RESULTS.md` record the transcription experiments.
5. `specs/requirements.md` and `specs/design.md` section 6 (web app route map) as needed
6. `docs/runbook.md`, `docs/glossary.md`

---

## START HERE: the next session's work, in priority order

### 1. Two fresh bugs found in UI testing (see Open bugs below for the full diagnosis)

- **Common names are not populated** - 0 of 158 `candidates.common_name`, 1 of 48 `plants.common_name`. Systematic. The resolver/resolve-stage is not writing common names from PlantNet/GBIF/Wikipedia. User-visible (the dashboard/plant pages show no common names).
- **Deictic count-update is lost** - "I've got about eight of those" parsed as its own mention (m2, count=8, deictic "those"), but it produced **no observation** and the count of 8 went nowhere. The Platycerium shows count 1, not 8 (or 9). Deictic back-reference + count is not folded onto the referent plant.

Both have the diagnosis done in Open bugs - start there.

### 2. The remaining editor tasks, in task order

The mention detail page (`/mentions/{id}`) now has working actions: **pick-candidate** (T-27), **edit/delete observation** (T-23), **change identity** (T-23a). The shared correction-event writer is `garden_inventory/corrections.py`. Remaining:

- **T-23b - archive plants** that are gone (sticky `plant_presence` flags; dormant tagging would live here too).
- **T-24 - edit plants and merge** - genus/species/cultivar/common_name; merge two plants.
- **T-27b - mark still unknown**, **T-27a - bbox redraw**, **T-27c - nudge a mention's frame** (NEW, spec'd this session - for the speaker-leads-camera case).
- **T-29 - manual add** (scope extended this session: an "Add new" form with an optional video-position picker - the general recovery for any plant the parser merged or dropped).
- T-25 rename locations, T-26 edit segment boundaries, T-28 (OBSOLETE - count summing retired conflicts).
- T-22d/e/f/g - mention nav, position picker, search, known-* editor pages.

### 3. Smaller fixes

`inventory_state.confidence` never populated, the spoken-notes parse gap, the glance->mention link (all in Open bugs).

---

## What is built (Phase 0 + 1 + Phase-2 through T-22c)

**Pipeline (`pipeline/`)** - parse, resolve, discourse, validate/plantnet, locate. Source of truth for parse + resolve. The app layer wraps it.

**App backend (`garden_inventory/`)** - config, db + migration, models, the six ingest stage wrappers, biodiversity, orchestrator, worker, CLI, FastAPI server.

**Web app (`garden_inventory/routes/` + `templates/`)**:
- `/` dashboard - tiles (genera/species/plants, cultivars only if any exist), Shannon/Simpson, per-location panels, attention counters, active jobs, filters
- `/upload`, `/jobs`, `/jobs/{id}` (SSE progress, attention panel, retry/cancel)
- `/locations`, `/locations/{id}`, `/plants/{id}` (taxonomy, per-location summary, observations table with frame thumbnails + evidence links, merge/render history; prev/next nav, location-scoped via `?location=`)
- `/segments` - name unnamed location segments
- `/glance`, `/review`, `/unknown` - the three-tier review queues
- `/mentions/{id}` - mention detail: frame + bbox overlay, candidates with per-channel evidence, parse output, discourse anchor, collapsible raw artefacts. **Read-only - no actions yet.**
- `/frames/{run_id}/{ts_ms}` - serves a cached video frame, extracts on demand

---

## What this session did (2026-05-16)

1. **T-09b** - PlantNet identifies the VLM bbox crop; locate runs before validate. Migration `0002` added `vlm_label`/`vlm_match_level`/`vlm_alternatives` to `placements`.
2. **T-27 pick-candidate, T-23 edit/delete observation, T-23a re-attribute** - the mention detail page editor actions. New shared module `garden_inventory/corrections.py` (the only writer of `known_corrections`).
3. **Count summing (REQ-011 rewritten)** - within a run, observations of the same `(plant, location)` sum; across runs, latest run wins. `recompute_inventory` no longer writes `count_conflicts`; T-28 marked OBSOLETE.
4. **Transcription change** - two experiments (E-13, E-14) settled that whisper.cpp's word timestamps drift and do not work for frame extraction. The transcribe stage now uses **whisper-timestamped** (`condition_on_previous_text=False`, `detect_disfluencies=True`). E-14 verified 11/12 mention frames land on the right plant. `whisper-timestamped` added to `pyproject.toml`. `experiments/E-13/` and `E-14/` hold the experiment code + RESULTS.md.
5. **Decisions journalled** - pause-based mention splitting was explored and **dropped** (manual-add at a video position is the general recovery instead - T-29 scope extended). New task **T-27c** (frame nudge).
6. The greenhouse video was re-ingested several times; the live `data/garden.db` is the final whisper-timestamped run.

---

## Open bugs / findings

### Fresh bugs (2026-05-16, found in UI testing of the whisper-timestamped run) - START HERE

- **Common names not populated (systematic).** Verified: **0 of 158 `candidates.common_name`**, 1 of 48 `plants.common_name`. ROOT CAUSE FOUND: `pipeline/resolve.py` `_add_candidate()` builds each candidate dict with `genus/species/infraspecific_*/cultivar/evidence/score` and **no `common_name` key at all** - the resolver never attaches a common name to its candidates. So `garden_inventory/stages/resolve.py` `_persist_candidates()` correctly writes `NULL` (line ~116) because the dict has nothing to write. FIX (two parts, not a one-liner - it is a `pipeline/resolve.py` change, spec-first): (1) `_add_candidate` must capture a `common_name` onto the candidate - the common names ARE available (PlantNet evidence rows carry `common_name`; the speaker's `forms.common_name_phrase` is another source). DESIGN DECISION needed: which source wins - PlantNet's English common name, or the speaker's spoken common-name phrase? (2) then `_persist_candidates` writes `cand.get("common_name")` instead of literal `NULL`.

- **Deictic count-update is lost.** Transcript: "...the staghorn ferns. I've got about eight of those." The parser correctly made TWO mentions: m1 "Platicarium bifurcatum, the staghorn ferns" (count 1) and m2 "about eight of those" (count 8, `reference.is_deictic=true`). But m2 has **no `plant_observations` row at all** - it is a pure deictic with no identifier of its own, so the resolver produced no candidate for it, so `write_inventory` created no observation. The count of 8 sits on the `mentions` row and goes nowhere; Platycerium shows count 1. A deictic mention that carries a count ("eight of those") should update the referent plant's count (or its observation), not vanish. This is a resolver / write_inventory gap - a deictic-with-count needs to inherit the prior mention's identity and apply its count.

### Fixed this session (2026-05-16, end)

- **`inventory_state.confidence`** - `recompute_inventory` now populates it (MAX of the run's observation `identification_confidence` per plant). NOTE: it should really be the *winning channel's* confidence (text/image/garden-context - whichever decided the identity), not the resolver's blended score - that needs `write_inventory` to read the candidate's `channel_evidence`; left as a follow-up (TODO comment in `inventory.py`).
- **Confidence column dropped from the dashboard.** Per a 2026-05-16 decision: the dashboard / location / plant-detail plant tables no longer show a per-plant confidence column (every dashboard plant is `auto_confirm` - confidence is acted on in `/review`, not here). REQ-012 updated. The min-confidence *filter slider* + biodiversity threshold stay (they still read `inventory_state.confidence`).
- **Glance rows now link to mention detail** - `/glance` rows have a "detail" link to `/mentions/{id}?from=glance`.

### Older open bugs

- **Parse never extracts spoken notes.** requirements.md specifies a notes slot ("anything else said about the plant" - condition, history). The parse prompt never emits `notes`; `parse.py` writes `notes=NULL`. An unimplemented requirement. Touching the parse prompt is high-risk; verify with the T-41 eval harness. See journal Challenges 2026-05-15.
- **Family-rank candidate can outrank a genus-rank one.** A `Cactaceae` candidate from one Wikipedia P225 hit (0.75) outranked PlantNet's correct `Rhipsalis` (0.039). A resolver-scoring issue; the fix belongs in T-41 (needs the eval harness to retune without flying blind).
- **A VLM prominent-fallback box can send a clearly-named plant to review.** When the VLM cannot find the named plant it boxes the most prominent one (`match_level='prominent'`); PlantNet then confidently IDs that wrong plant and the image-text disagreement rule demotes a correct text resolution. `vlm_match_level` is captured (migration 0002). NOT yet acted on. Open question: should REQ-033 ignore `prominent`-level placements? See journal Challenges 2026-05-16.
- **Resolver mangles "Callitris".** The speaker's "calyterus" / "colectris" (whisper's spelling of the spoken "Callitris") resolved to wrong conifers (Cryptomeria, Araucaria) on the latest run. Resolver accuracy, separate from timing - revisit with T-41.
- **Speaker-leads-camera frame miss.** E-14: 11/12 mention frames correct; the grapevine miss is the speaker naming the plant ~1.5s before panning to it. Not a transcription bug - no transcriber fixes it. The remedy is T-27c (frame nudge) or T-29 (manual add at a video position).

---

## Real test dataset

There is a populated real-ingest DB at the default config path `data/garden.db` (persistent, gitignored). The current run is the full greenhouse video transcribed with whisper-timestamped: 68 mentions, 62 observations (49 auto_confirm / 9 needs_review / 4 needs_id), 45 plants, 1 location, frames in `data/frames/`. Source video at `videos/greenhouse-edited-v2.mp4`. `plant_list.txt` in the project root is a dump of the 62 observations in sequence (regenerate any time). To browser-test (config defaults point here):

```bash
cd ~/Projects/garden-apps/inventory && source ~/Projects/.venv/bin/activate
garden serve --port 8077
```

To rebuild from scratch (LLM/VLM server up on :8060, PlantNet key in `.env`):

```bash
rm -f data/garden.db data/garden.db-* && rm -rf data/frames
garden init-db
garden ingest videos/greenhouse-edited-v2.mp4 --mode add_or_update --yes
```

The full ingest takes a while: whisper-timestamped transcription (~45s on the GPU), then ~one VLM call and ~one PlantNet call per mention (68 here, under the 500/day PlantNet limit). If parse times out (a transient LLM-server hiccup, seen once), just re-run `garden ingest` - transcribe is checkpointed and a re-run resumes fast.

---

## Project shape

```
inventory/
├── pipeline/                  # PRODUCTION transcribe/parse/resolve (Phase 0). Source of truth.
├── experiments/               # E-01..E-14 - history only, NOT read at runtime.
│                              #   E-13/E-14 = the transcription experiments (RESULTS.md each).
├── garden_inventory/          # FastAPI app
│   ├── routes/                # dashboard, jobs, locations_plants, segments, review
│   ├── corrections.py         # the only writer of known_corrections (T-27/T-23a)
│   ├── templates/             # Jinja2
│   ├── stages/                # the six ingest stage wrappers + orchestrator
│   └── static/style.css
├── migrations/{0001_initial,0002_placement_vlm_fields}.sql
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

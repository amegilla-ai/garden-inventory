# Dev Journal

> Narrative record of decisions, problems, and learnings as the project evolves.
> Five sections, each reverse-chronological. Add new entries at the top of the relevant section.
> Lightweight - one entry per event, dated, no template required beyond the section's intent.

## How this file relates to the other specs

- `requirements.md` - what the system must do (atemporal)
- `design.md` - how it works (atemporal)
- `tasks.md` - what to build next (imperative)
- `journal.md` (this file) - **why we got here, in time order**

If a decision changes the spec, update the relevant spec doc *and* add an entry here. The spec stays clean; the journal preserves the reasoning.

## Sections

1. **Decisions** - architectural / design choices and reasoning
2. **Challenges** - obstacles, the actual problem and how we got past it
3. **Workarounds** - ugly-but-necessary code with the reason, marking spots to revisit
4. **Reversed decisions** - when we changed our minds, what shifted and why
5. **Lessons learned** - what we'd do differently next time, generalisable beyond this project

---

## Index (newest first)

Quick lookup for what's in this journal. Search the section heading + entry title to jump to a full entry. **Maintain this index when adding new entries** - one line per entry, same format.

### Decisions

- 2026-07-12 - Gemma serving moved from llama.cpp to vLLM. Thermal shutdown under `llama-server`; switched to the spark-vllm-docker `gemma4-26b-a4b` recipe (FP8, port 8000). Config-only via `.env` `LLM_BASE_URL`/`LLM_MODEL`; llama.cpp on :8060 is the fallback. Vision on vLLM unverified.
- 2026-07-12 - Viewer reports + shared `reports.py` (REQ-048, T-81 cont). Added a 4th "Reports" tab to the offline viewer carrying the web app's analytical views: full scorecard table, threatened taxa, deepest genera, monotypic genera, native regions, and family-coverage-by-order. Each plant gained order (derived from family via the APG reference - no order column exists), native regions, and a monotypic flag, shown as a classification lineage + chips on the detail card. To keep the phone numbers matching the web app, lifted the report computations (`order_coverage`, `taxonomy_breakdown`, `region_groups`, `threatened_plants`) out of the diversity / scorecard / report routes into a shared pure-function module `garden_inventory/reports.py`; those routes now call it, so there is one source of truth. Also: the home specimen strip now leads with threatened taxa then samples A-Z (was the first 12 alphabetically = all A-genus). `data.json` grew 92 KB -> ~180 KB (still text-only, no new images).
- 2026-07-12 - Offline phone viewer (REQ-048, T-81) - resolved the deferred export shape. Chose static export (an installable offline PWA folder built by `garden export-viewer`) over the ship-the-DB-and-run-the-app-in-read-only-mode shape, because the target is an Android phone with the Spark powered off: static files + a service worker are fully offline, the app-mode shape needs Python running and the Spark reachable. Static files also make read-only structural, not a mode flag. `data.json` is computed at export via the existing `biodiversity` + dashboard/plants helpers so the numbers match the live dashboard. Photos compressed to two WebP sizes per plant (320 px thumb / 640 px detail) via Pillow - ~20 MB on the live dataset. Manual refresh (re-export + reload); no live sync (would defeat offline). Pure read of `garden.db` / `data/frames/` / `data/uploads/` - the NO RE-INGEST rule does not gate it.
- 2026-06-21 - Report page (REQ-045, T-79) and CSV export (REQ-062, T-80) built. Report at `/report` combines count tiles, diversity benchmarks, taxonomic breakdown, and threatened taxa with thumbnails. Print-to-PDF via browser (no server deps). CSV at `/export/plants.csv` (stdlib csv, live inventory only). Nav strip shuffle bug fixed: strip order was frozen at query time; now persisted in `app_settings` as `nav_strip_plant_order` JSON and re-randomised on `shuffle_all_thumbnails`. Genus filter added to `/plants?genus=` mirroring existing family filter. Back-links from filtered plant list point to `/diversity/taxonomy` not `/plants`. Report thumbnails use eager loading (no `loading="lazy"`) so browser print-to-PDF captures all images.
- 2026-06-04 - Taxonomic breakdown page (REQ-063, T-80): /diversity/taxonomy with deepest genera, monotypic, and an APG IV order-grouped family-coverage grid (showing gaps). Family view iterated list -> bar chart -> coverage grid; replaced the dashboard Monotypic tile with a Taxonomy nav tile.
- 2026-06-04 - Taxa-to-plant ratio dropped from the scorecard (REQ-042): the benchmark, its summary key, help text, and tests removed; scored benchmarks now 3 (families, pure species, threatened) + informational density.
- 2026-06-04 - Monotypic-genera view (REQ-062, T-79): POWO `genus_species_count`, `/diversity/monotypic` page + dashboard tile. Monotypic = one species in the genus worldwide, not one held.
- 2026-05-24 - Manual IUCN-category override on plant detail (no new REQ): a select in the identity-edit form, validated against the 9 IUCN codes. Saving blank clears the column AND deletes the cached `iucn` lookup row for the binomial, so the next enrich_plant call re-queries. Patches around GBIF's IUCN-mirror lag without inventing a parallel data source.
- 2026-05-20 - [bonsai] sibling app specced (REQ-053..061, T-65..78): individuals-first schema, spine+attribute bag, parsed log categories, VLM identity matching, curate-after-walk, manual updates first-class
- 2026-05-20 - Three pre-export tasks specced: manual-add bbox (REQ-050), Settings page (REQ-051), species density on scorecard (REQ-052)
- 2026-05-20 - User photos attach to observations; the schema does not track individuals (REQ-049)
- 2026-05-18 - License: PolyForm Noncommercial, not MIT/Apache - source-available, not open source
- 2026-05-18 - T-29 manual-add: photo-upload + PlantNet, not video-scrubbing
- 2026-05-18 - T-27a redraw: user picks from the new PlantNet candidates, no resolver re-run
- 2026-05-18 - Full visual redesign (T-53): green-forward design system, app-wide
- 2026-05-18 - Parse: a deictic with no count is a new plant, not a count-fold
- 2026-05-18 - Dashboard zones become one summary table, not stacked panels
- 2026-05-18 - Per-zone replace dropped as unnecessary; keep the per-video add/full-survey choice
- 2026-05-17 - Add/replace should be a per-zone choice, not a whole-run mode (planned design pass)
- 2026-05-17 - Collection recommendations + report card planned (REQ-044/045)
- 2026-05-17 - Render + compile pipelines dropped; the app produces data, not video
- 2026-05-17 - Bulk re-attribute observations built (REQ-043, T-43); reframed from bulk plant-row folding
- 2026-05-17 - No more re-ingestion; segments owned by named zones, no unnamed gaps
- 2026-05-17 - Collection scorecard: garden scored against botanical-institution benchmarks (REQ-042)
- 2026-05-17 - Dashboard biodiversity replaced with a curatorial framework; POWO for native origin
- 2026-05-16 - Common names from Wikidata P1843, not the entity label; back-filled onto existing plants
- 2026-05-16 - A deictic count-statement ("eight of those") folds into the named plant's mention
- 2026-05-16 - Pause-based mention splitting dropped; manual-add recovers a merged/missed plant
- 2026-05-16 - E-13 + E-14: transcribe with whisper-timestamped for accurate word times
- 2026-05-16 - Counts sum within a run, latest run wins across runs; count_conflicts retired
- 2026-05-16 - T-23a re-attribute: confidence set to 1.0; existing-plant picker is a select, not a search API
- 2026-05-16 - T-27 pick-candidate: correction events have one writer; auto-advance walks the pre-pick queue order
- 2026-05-16 - Locate stage stores the VLM's label / match_level / alternatives instead of discarding them
- 2026-05-16 - T-09b implemented: the bbox crop ships; bbox_source stays 'original' for ingest calls
- 2026-05-15 - PlantNet identifies the VLM bbox crop, not the full frame; locate runs before validate
- 2026-05-15 - The unknown queue has no inline dismiss action
- 2026-05-15 - Upload pre-flight estimates PlantNet calls from duration, not mentions
- 2026-05-15 - Ingest failure rolls back only the failed stage; completed stages checkpoint
- 2026-05-15 - jobs.status enum reflects the six pipeline stages
- 2026-05-15 - T-10 includes write_inventory, not just recompute
- 2026-05-15 - T-09 VLM: Gemma 4 IS the VLM; locate runs on mentions, placements gains mention_id
- 2026-05-15 - Known-genera ranks candidates; the image-text disagreement rule still gates
- 2026-05-15 - Unnamed segments come from the gap before naming, not from movement-cue events
- 2026-05-14 - Archive vs dormant: two sticky presence states for "still here but invisible" vs "gone"
- 2026-05-14 - Re-attribute observation to a different plant (free-text, post-confirm)
- 2026-05-14 - Garden context slot: known-genera + known-corrections + within-run discourse
- 2026-05-14 - Plant summary across locations deferred to v2
- 2026-05-14 - Mention detail page + queue-context navigation
- 2026-05-14 - Promotion to pipeline/
- 2026-05-14 - E-12 closed: candidate output + slot-based channel independence
- 2026-05-13 - E-11 closed: discourse memory + mode-restructured prompts
- 2026-05-13 - E-10 closed: forward-cursor timestamp alignment
- 2026-05-13 - E-09 closed: additive parse schema (no `level` field)
- 2026-05-13 - E-08 closed: prompt restructure under ChatGPT review
- 2026-05-12 - External prompt review identifies signal-hierarchy as root cause
- 2026-05-12 - Final end-of-day run after deleting growth-habit-unknown rule
- 2026-05-12 - Restore E-01 capabilities into E-05/E-07 split
- 2026-05-12 - Resolver: one LLM extract + GBIF peel-and-validate + image reconsider
- 2026-05-12 - Parse and resolve are separate LLM stages
- 2026-05-12 - E-03 closed: PlantNet is candidate list, not authority
- 2026-05-11 - Labels are speech-moment captions, not tracked annotations
- 2026-05-11 - E-02 closed: VLM positional labelling viable with Gemma 4 (7/8 hit rate)
- 2026-05-11 - E-01 closed: Gemma 4 26B-A4B is the v1 default LLM
- 2026-05-11 - Use model's botanical training data to normalise phonetic misspellings
- 2026-05-11 - Defer taxonomic-database validation to v2
- 2026-05-11 - Vague quantifiers map to null count, not a guess
- 2026-05-11 - Repeated mentions are presence-refresh, not new observations
- 2026-05-11 - Mode names: Add or Update / Full Survey
- 2026-05-11 - Compile is a third pipeline, not a render mode
- 2026-05-11 - `render_labels` table over JSON snapshot
- 2026-05-11 - Two pipelines: ingest+label and render, both async
- 2026-05-11 - User updates are synchronous, not jobs
- 2026-05-11 - Non-blocking pipeline with attention counters
- 2026-05-11 - Genus/species/cultivar triple, not a single Latin name string
- 2026-05-11 - Location names from speech, exact normalised match, no fuzzy logic
- 2026-05-11 - Spec-driven development for this project
- 2026-05-11 - No GPS

### Challenges

- 2026-05-24 - GBIF reports IUCN-listed species as `NOT_EVALUATED`: a real Red List species (e.g. Disanthus cercidifolius, IUCN NT) came back from GBIF's `iucnRedListCategory` endpoint with `"category": "NOT_EVALUATED"`. Our `_GBIF_IUCN_TO_CODE` map didn't include NOT_EVALUATED, so the lookup returned None and we cached `{"category": ""}` against the binomial - the threatened-list filter then skipped the plant forever. Fix: manual IUCN-category override on the plant detail page; saving blank clears the column AND drops the cached empty so the next enrichment re-queries. Not a wider fix because GBIF's mirror lag is the upstream truth - we can't promote NE to a specific code from our side. Found by the user adding Disanthus cercidifolius via manual-add.
- 2026-05-18 - Zone pages showed 0 families: the zone-page query (`_location_rows`) never selected `family`
- 2026-05-17 - Resolver silently dropped a pure-deictic mention: it returned no candidate, so write_inventory's rank-1 JOIN built no observation and the sighting + count vanished. Fix: emit a needs_id empty-identity candidate. Found via run 10 m159 "two of whatever those things are". The run-9 case ("something I don't know what that is") survived only because parse tagged it attach_to_previous=false. Open finding: that run-9 mention then resolved to a confident PlantNet ID despite the speaker disclaiming it - a separate resolver-policy question, not yet decided.
- 2026-05-17 - Ctrl-C left the terminal stuck: to_thread is not cancellable
- 2026-05-17 - The app froze during every ingest: the pipeline ran in the web event loop
- 2026-05-17 - POWO locationTree is an unordered code set, not a parent chain
- 2026-05-16 - Wrong-plant frames fixed: whisper -dtw needs -nfa or it is silently disabled
- 2026-05-16 - recompute_inventory duplicated count_conflicts on every run (idempotency bug)
- 2026-05-16 - T-23 listed presence/dormant but presence is not an observation field
- 2026-05-16 - End-to-end run: a VLM prominent-fallback box can send a clearly-named plant to review
- 2026-05-15 - The parse layer never extracts spoken notes (an unimplemented requirement)
- 2026-05-15 - A family-rank Wikipedia candidate outranked a more specific genus-rank image candidate
- 2026-05-15 - The image slot never reached the resolver: validate and resolve used different PlantNet stores
- 2026-05-15 - A pre-stage failure left the job queued and the worker spun
- 2026-05-15 - recompute_inventory ran before the run was marked live
- 2026-05-12 - LLM substitutes wrong-but-real Latin genus on noisy phonetics
- 2026-05-12 - Whisper word-level tokens fragment Latin names; use segments
- 2026-05-12 - Whisper repetition loops on greenhouse video
- 2026-05-11 - E-01 run 1: Gemma 4 routes content to `reasoning_content`
- 2026-05-11 - E-01: phonetic species epithets not always normalised
- 2026-05-11 - E-01: Qwen emitted a zero-length location segment
- 2026-05-11 - E-01 run 2: false note attachment ("New Zealand Christmas tree")

### Workarounds

- 2026-05-15 - plantnet_queue needed a mention_id column
- 2026-05-15 - known_corrections uniqueness via index, not inline constraint

### Reversed decisions

- 2026-05-17 - add_or_update SUMS counts across runs (was "latest run wins" / replace) - it silently dropped counts when several videos each surveyed part of one zone
- 2026-05-17 - REQ-043 reframed: bulk re-attribute observations, not bulk plant-row folding (no merge machinery)
- 2026-05-15 - Dropped plantnet_candidates.thumbnail_url - the review thumbnail is the user's video frame
- 2026-05-15 - Segments-to-name route is /segments, not /segments/unnamed
- 2026-05-15 - tasks.md T-08b/c split resolve+discourse into two stages; they are one
- 2026-05-15 - faster-whisper wrapper -> wrap the proven whisper.cpp transcriber
- 2026-05-15 - 5 resolver env knobs -> 3; reconsider gates are code-only
- 2026-05-13 - `level` enum on mentions -> additive `forms` slots
- 2026-05-13 - "PlantNet floor at 0.1" -> 0.3 -> per-slot scoring
- 2026-05-13 - assign_ts via word-level stream -> via segment-level indexed transcript
- 2026-05-11 - Suggested list of locations -> dropped
- 2026-05-11 - Awaiting-verification blocking stage -> dropped
- 2026-05-11 - Render at end of ingest -> separate user-triggered pipeline
- 2026-05-11 - `incremental` / `full` mode names -> `add_or_update` / `full_survey`
- 2026-05-11 - Re-walks insert duplicate rows -> presence-refresh only
- 2026-05-11 - JSON snapshot blob on `renders` -> normalised `render_labels` table

### Lessons learned

- 2026-05-15 - A passing test suite did not catch a wholly disconnected stage
- 2026-05-14 - The user is where confidence lives
- 2026-05-14 - Text channels are correlated; only image is truly independent
- 2026-05-13 - Run-to-run variance is real and the score is a distribution
- 2026-05-13 - Structure outperforms rule accumulation
- 2026-05-13 - High precision over recall for phonetic clustering
- 2026-05-13 - Verbatim storage + task-specific normalisation downstream
- 2026-05-15 - Verify the spec against code before building; audit once, not per-task
- 2026-05-12 - Layered prompt rules average, they don't prioritise
- 2026-05-12 - Refactors lose features silently; port-and-trim, don't rewrite
- 2026-05-12 - Diagnose before restructuring; structure follows failure mode
- 2026-05-12 - Don't score model output against your own guesses
- 2026-05-11 - Don't second-guess the LLM's botanical knowledge without checking
- 2026-05-11 - Ask about workflow before designing approval UX
- 2026-05-11 - Don't assume domain-shaped data helps without checking the actual use case
- 2026-05-11 - Normalised beats JSON for any data the project will query
- 2026-05-11 - Listen to the audio before designing the metadata
- 2026-05-11 - Spec-driven works when reversals are cheap

---

## 1. Decisions

> Entries are split by app. Sibling apps share `pipeline/` and this journal,
> but their inventory layers, schemas, and editors diverge - the decisions
> sit under separate headings so each app's narrative reads cleanly.

### bonsai-collection

### 2026-05-20 - bonsai-collection: a sibling app, shared pipeline, individuals-first schema

A new domain to model alongside garden-inventory. Same hardware, same
core mechanic (walk + transcribe + parse + locate + VLM + PlantNet), but
the unit of inventory is individual trees rather than count-of-species
in zones. Specced as REQ-053..059; T-65..76. Spec only, no code yet.

**The substrate question first.** Three options were considered: a literal
fork (new repo); a multi-mode codebase (one app with a `--domain` flag);
or a shared substrate (one pipeline, two sibling apps). The third is the
honest fit. `pipeline/` is already the production parse + resolve code
and was promoted to a project-root package precisely so it could be the
substrate. The bonsai variant becomes `bonsai_collection/` next to
`garden_inventory/` in the same repo, both importing from `pipeline/`.
The shared substrate needs a small audit pass (T-65) to verify it does
not bake in garden-specific assumptions; per-domain prompts move into
each domain's package.

**The schema diverges, intentionally.** garden-inventory's central
identity is taxonomic - one `plants` row per genus/species/cultivar; an
observation is a sighting of *a species in a zone*. The schema does not
model individual plants (this is documented in REQ-049's grounding facts
and in the 2026-05-20 user-photos decision). For bonsai that model is
wrong by default - each tree is a specific living organism with its own
pot, age, provenance, styling history, and time-series of work done.
The bonsai schema therefore has a real `trees` table where each row is
one individual; rewalks attach `tree_observations` to known trees rather
than creating new species-zone rows.

**Spine plus attribute bag (REQ-054).** The fixed-vs-flexible question on
the trees schema was deliberated. Pure flexibility (everything in
key/value) loses foreign-key safety, query simplicity, and form
shape-awareness. Pure fixed columns bake one keeper's vocabulary into
the schema and force a migration per new field. The chosen middle:
`trees` has a small spine of columns the system itself uses (genus /
species / cultivar / family for VLM narrowing; current_pot_id and
reference_photo_id for referential integrity; label for every UI to
show *something* without a join). Everything else lives in
`tree_attributes(tree_id, key, value, value_type)`. The user adds keys
as they discover what their collection wants to track; the editor renders
a typed key/value table. Same pattern for `pot_attributes`.

**Pots are independent entities (REQ-055).** A pot can outlive a tree,
be on loan, sit empty, or hold a new tree later. Modelling pots as their
own rows (with their own attribute bag) and recording repots as a
separate `repots` history table keeps that lifecycle honest. A repot is
a discrete event with a date, a soil mix, notes; the most-recent
`repots` row's `pot_id` is the tree's `current_pot_id`. Pot mark lookup
against an external database is v2 - v1 stores the mark text and the
user can search their own pots.

**Log entries are parsed with categories from JSON (REQ-056).** The
keeper's commentary on a walk is the most valuable signal a rewalk
produces - "fed with Green Dream", "wired the lower branches", "looking
weak". Capturing it as freeform text would lose half the value; trying
to parse arbitrary structured actions ("which branch, which gauge") is
brittle. The middle: the parser picks a *category* from a closed
vocabulary (feed / prune / style / repot / defoliate / wire / water /
pest / health / acquired / sold / note) and keeps the body text raw.
When no category fits, the entry lands as `note` and the editor's
re-tag dropdown lets the user fix it. The vocabulary lives in
`bonsai_collection/log_categories.json` - keys, labels, parse cue
examples. The parse prompt injects the labels and examples at startup,
so adding a category is a JSON edit not a prompt edit. The editor's
dropdown reads the same file. One source of truth.

**MVP categories (REQ-056).** `feed`, `prune`, `style`, `repot`,
`defoliate`, `wire`, `water`, `pest`, `health`, `acquired`, `sold`,
`note`. The parser is told explicitly NOT to create entries for future
intent ("needs a repot next year"); only past or just-now actions
become entries. A `repot` log entry is the human-readable record; the
structured `repots` row stays a deliberate user action on the repot
screen (linked by `mention_id` where possible).

**Multiple photos per tree, one canonical reference (REQ-057).** A
bonsai is documented from many angles; one photo per tree is too
restrictive. But the VLM matcher needs a single stable reference per
tree to compare against - multiple references would explode compare
cost and reduce match accuracy. The shape: many `tree_photos` per tree
(any perspective; `source` is `ingest` or `upload`); exactly one
flagged as `is_reference`; "set as reference" promotes any photo and
clears the previous reference; deleting a reference auto-promotes the
most-recent remaining photo.

**Identity matching is spoken-narrow + VLM (REQ-058).** Physical labels
were considered and rejected ("not a physical label"). The matcher
chain is: the spoken hint pre-filters candidate trees by genus /
species (the keeper usually says what it is); the VLM compares the
bbox crop to the small candidate set's reference photos; the
top-scoring candidate above a floor is the match. No candidates pass
the floor -> a new-tree candidate is queued for naming during the curate
step. First walk has no references so every tree seeds a new row; the
curate step picks each tree's first reference photo. This is much more
reliable than the garden variant's resolver because the candidate set
is small and the VLM is comparing two real images.

**Per-tree image-selection after a walk (REQ-059).** A walk produces
many frames per tree (the keeper circles each tree). Without a curate
step the gallery accumulates noise; with one, the gallery stays
meaningful and the keeper names new trees while the context is fresh.
The card per tree is the natural unit: matched-tree cards show the
existing identity and the run's frames; new-tree cards show a name-it
form above the same frame list. One submit per card.

**Manual updates are first-class (REQ-060, REQ-061).** Between-walk work
is the common case for a bonsai keeper - feeding everything on a Tuesday
afternoon, pruning a tree on a weekend - and a system that only accepts
input via a video walkthrough would lose half the data. So the spec
adds explicit manual paths: `/trees/new` to add a tree without a walk
(REQ-061), `/trees/{id}/log/new` for a single manual log entry and
`/log/bulk` for an N-tree bulk entry (REQ-060). Manual entries and
parse-driven entries are indistinguishable in the editor - same table,
same kind vocabulary, same display - they differ only in that manual
entries have NULL `run_id` and `mention_id`. The bulk path is the
killer affordance: "feed all the pines" is one click, not 14.

A small shape decision worth noting: the bulk form omits photo upload,
because a photo belongs to a single tree, not many. Single-tree manual
entries accept a photo; bulk entries do not.

**What is explicitly out of scope (v1).** Sharing data between gardens
and bonsai collections (independent apps). Visual matching of
individuals without a spoken hint (the candidate set must be narrow).
External pot-mark database lookup. Sale / loan / show tracking beyond
a `sold` log entry. Auto-watering integrations. Multi-user. Cross-run
voiceprint matching of the keeper.

### garden-inventory

### 2026-07-12 - Gemma serving moved from llama.cpp to vLLM

The Spark thermally shut down mid-session under the llama.cpp `llama-server`.
Switched the Gemma 4 26B-A4B backend to vLLM using the existing
spark-vllm-docker recipe `gemma4-26b-a4b` (FP8 online quant, port 8000,
`google/gemma-4-26B-A4B-it`, container `vllm-node-tf5`, solo `-tp 1`). The app
reads the endpoint from `.env` (`LLM_BASE_URL` / `LLM_MODEL`), so this was a
config change, not code; removing those two lines falls back to llama.cpp on
:8060. Also updated the standalone `scripts/plant_stories.py` constants and the
`pipeline/{parse,resolve,test}.py` click defaults to :8000 / the HF model id.
Not verified: vision (the locate stage) on vLLM - check an image request
before the next ingest. Launch and health-check commands are in
`docs/runbook.md` ("Launch the Gemma server").

### 2026-06-04 - Taxonomic breakdown page (REQ-063, T-80) and its family-view iterations

A `/diversity/taxonomy` page with three sections: deepest genera (2+ species
held), monotypic genera, and family coverage. The family view went through
three designs before landing, and the path is worth recording because each
step was driven by the user pushing back on usefulness:

1. **Expandable family blocks** - 81 families each as a `<details>` with a
   thumbnail table. Too long, a wall of text.
2. **Flat dense list, then a bar chart** - name + count, then a proportional
   bar. The user's verdict: "no data" / "not sure how useful this is". Correct
   - a sorted list of family sizes with a long tail of singletons is the same
   shape every collection has; it states a fact you act on once.
3. **Order-grouped coverage grid (kept)** - families grouped by APG IV order
   (roughly by relatedness), shaded by plants held, with the orders held
   nothing in listed as gaps beneath. This answers a question the flat list
   could not: *where are the holes in the collection's coverage of the plant
   tree*. Bundled `garden_inventory/data/apg_orders.json` (44 orders, 155
   families - full enough to show which orders are missing, family-detailed for
   the ones held). The user asked for "a heatmap against all realistic families
   arranged by association"; a faithful phylogenetic treemap was judged too big
   (needs a JS charting lib and a full phylogeny dataset for ~80% empty cells),
   and the order-grouped CSS grid was the version that gets most of the insight
   cheaply.

Lesson carried into the design notes: a breakdown view earns its place by
showing something actionable (gaps, depth, rarity), not by restating a
distribution. Also fixed two data-quality issues found along the way:
`Poaeceae` -> `Poaceae` (grasses split across a typo) and, earlier, the genus
misspellings.

### 2026-06-04 - Monotypic-genera view (REQ-062, T-79)

The user wanted "a page listing the monotypic species I have". On asking, the
intent was genera that are monotypic *worldwide* (Ginkgo, Wollemia - one
accepted species on Earth), and how many of their plants fall into that set -
NOT genera they happen to hold one species of. The two are different lists;
this distinction is the whole point of asking before building.

The DB had no world-species-count, so a new `genus_species_count` column on
`plants` was added (migration 0010), filled by the existing enrichment path
(auto for new plants, `enrich_all` backfill for existing). Source: the POWO
genus taxon record's `childNameUsages`, counting rank SPECIES with
`taxonomicStatus == Accepted`. Verified against known cases: Ginkgo 1,
Welwitschia 1, Acer 166, Allium 1114. Cached per genus in `lookup_cache`
channel `powo_genus`. `/diversity/monotypic` reuses the regions-page layout;
a dashboard tile counts the monotypic genera held. On the live data: 14
monotypic plants across 12 held genera.

### 2026-05-20 - Three pre-export tasks: manual-add bbox, Settings page, density on scorecard

Three sibling tasks specced before the larger multi-garden / export effort
(REQ-047 / REQ-048), because each is independently useful and clears the
plumbing the export work will need.

**T-62 - manual-add gains a bbox step (REQ-050).** Today manual-add posts
the whole uploaded photo to PlantNet. A wide-bed photo with several
species in frame returns noise. The ingest path already has a redraw +
crop + re-identify flow (T-27a); manual-add never wired into it. The fix
is to let the user *optionally* draw a box on the staged upload before
Identify, persist the bbox as a `placements` row tied to the synthetic
manual mention, and have Identify crop with Pillow before calling
`pipeline.plantnet.run.identify`. The whole-photo button stays for cases
where the photo is already tight - the bbox is a deliberate user choice,
not a required gate.

**T-63 - Settings page (REQ-051).** Two values that have to be
configurable - garden area (for density) and the PlantNet API key (for
the bundled viewer's optional Identify) - currently live in env vars.
A bundled non-technical recipient can't edit `.env`, and a Settings page
is the right UI affordance for both. A new `app_settings(key, value,
updated_at)` table holds them; the env vars are removed entirely (the
user said "I know the number" - clean break, no fallback). One small
one-shot bootstrap on first run after the migration moves any existing
env value into the table so today's setup isn't disrupted.

**T-64 - species density returns to the scorecard (REQ-052).**
`garden_area_sqm` has been silently dead - computed in
`biodiversity.metrics` as `density_per_sqm`, never displayed. Bringing
it back as a benchmark row on `/scorecard`, but framed honestly: domestic
ex-situ collections aren't directly comparable to institutional gardens
(Kew, Edinburgh, Cambridge sit around 0.04-0.05 species/m² over their
*whole* cultivated grounds; a domestic bonsai-plus-greenhouse setup runs
far higher because the area is far smaller). So the row shows the figure
and the institutional reference but has no met/below verdict
(`met = None`) - it's informational, not scored. The earlier alternative
("score against a domestic target") was rejected because the target
would be my invention, not from literature.

The three tasks are ordered T-62, T-63, T-64. T-64 depends on T-63 (it
reads `garden_area_sqm` via the new settings helper). T-62 is independent.

### 2026-05-20 - User photos attach to observations; the schema does not track individuals (REQ-049)

The feature ask was "add a photo to a plant observation, capture it through
the seasons". That phrasing hides a modelling question: an "individual plant"
captured across seasons is a real-world entity, but the schema has no
individual-plant identity. The three identity levels are `plants` (taxonomic
identity - one row per genus/species/cultivar, not per tree), `plant_presence`
(plant_id x location_id, the closest stable proxy for "the same plant in the
same place"), and `plant_observations` (one row per sighting per run).

The dominant use case - "this Frantoio olive in the front bed, photographed
each season" - has no native key in any of those. `(plant_id, location_id)`
is a sufficient proxy *only* while one specimen per (taxon, zone) holds; for
zones with multiple specimens of the same taxon, no key disambiguates them.
The fix would be an `individuals` table that every observation, presence,
and inventory_state row references - a schema-wide change.

Decision: do not introduce an individuals table. Attach user photos to
`plant_observations` (the smallest existing unit), and reconstruct the
across-seasons gallery at read time by joining on `plant_id`. The trade-off
is honest and documented in REQ-049: photos are tied to a sighting event,
not to a specific tree. For the user's collection (one specimen per species
per zone in practice), the gallery is correct; for the future case of
multiple specimens in one zone, photos pool by taxon+zone rather than by
tree.

The snapshot rule is *pin to win* - a user must explicitly pin a photo for
it to override the existing video-frame thumbnail. The alternative
("newest user photo wins automatically") was rejected: the user already has
a thumbnail-choice mechanism (T-60 / `thumbnail_observation_id`) and adding
a parallel automatic rule would create two competing pickers. One pinned
photo per plant; a second pin clears the first.

### 2026-05-19 - Editor and UX pass: manual-add reworked, walk keeps your place, photo thumbnails

A run of related editor and presentation changes, all the same day.

**Manual-add observations get a synthetic mention.** A manually-added
observation had no `mention_id`, so it could not flow through the
mention-keyed editor - its queue card had no edit link and an unknown one
could not be identified. Manual-add now creates a lightweight mention
(`spoken_text='(manually added)'`); the observation behaves like any other
everywhere. The alternative - an observation-id-keyed editor route - was
rejected: every editor path (queue cards, prev/next, re-attribute, redraw,
nudge) keys off `mention_id`, so a second-class mention-less observation
would break in many places. One small row is cheaper than branching all of
that. Adding with no identity is now valid and means "unknown" - the
observation points at the `Unidentified` sentinel, `status='needs_id'`.

**T-29a - add a plant anchored to a neighbour.** T-29 dropped the free
run+scrub video-position picker. The narrower form that earns its place:
"add a plant near an existing observation". The neighbour fixes the run with
no ambiguity (each observation belongs to one run), so a missed plant is
recovered into the right video without a run picker.

**The zone walk keeps your place.** Leaving a walk to edit an observation
stranded you with no way back. The walk card's edit link carries a
`return_to` URL; the mention page threads it into every edit action, and the
identity-decision routes (pick candidate / PlantNet / mark unknown /
re-attribute) honour it - so you land back on the same walk card. The
redraw page threads it on too. Intermediate tweaks (nudge frame, save crop
box) stay on the observation page rather than jumping back - only finished
decisions return to the walk.

**Redraw split into two steps.** Saving the hand-drawn crop box and
re-running PlantNet were one submit; split so the box can be saved without
spending a PlantNet quota call.

**T-60 - photo thumbnails, choosable.** Every photo-bearing page (dashboard
zones, /plants, zone page, diversity regions, threatened list) shows a frame
thumbnail. The default is the most recent framed observation; a "shuffle
photo" button picks a different one and saves the choice (migration 0007).
The frame-selection query, which had been copy-pasted across five routes, is
now one shared module `frames.py`.

### 2026-05-19 - T-29 manual-add: video-position picker and extra entry points dropped; task closed

The 2026-05-18 entry below split T-29 into a built photo-upload slice and a
deferred remainder: the optional video-position picker (scrub a run to a
timestamp, pin the observation there) and "Add new" entry points on the
dashboard and run mention-list.

Both are dropped, and T-29 is closed as done. The photo-upload flow is how
the feature is actually used - upload a photo of the missed plant, PlantNet
identifies it, confirm and save. The video-position picker was never
exercised; pinning a manual add to a video timestamp is a polish nicety
(the observation sits in a run's sequence with a real frame) for the
heaviest remaining piece of UI. The extra entry points are redundant - the
"Add plant" nav link reaches the form from anywhere.

What was added to close it properly: `tests/test_manual_add.py`, the one
acceptance test the slice never had. If video-scrub position-pinning earns
its place later, reopen with a fresh task.

### 2026-05-18 - License: PolyForm Noncommercial 1.0.0 - source-available, not open source

The README long carried "open-source release is a future goal" and T-39 said
"MIT or Apache-2.0". The owner's actual intent: free for personal /
noncommercial use, but commercial use needs the owner's permission and a fee.

That is not open source. An OSI-approved open-source licence (MIT, Apache-2.0)
*cannot* restrict commercial use - the OSI definition forbids it. So MIT/
Apache was the wrong plan for what the owner wants.

Chosen: **PolyForm Noncommercial License 1.0.0** - a lawyer-drafted,
source-available licence built for exactly this. Anyone may use / modify /
share for any noncommercial purpose; commercial use is simply not granted, so
a commercial user must obtain a separate licence from the owner. Adopted
verbatim (PolyForm licences have no blanks to fill). CC BY-NC was rejected -
Creative Commons themselves say not to use CC for software.

Consequence: the project is **source-available, not open source** - the
README wording is corrected throughout. A lawyer check before public release
is still advisable for the commercial-licensing side, but PolyForm-as-is is
the low-risk path (vs a hand-written licence). The bundled web fonts keep
their own SIL OFL.

### 2026-05-18 - T-29 manual-add: photo-upload + PlantNet, not video-scrubbing

T-29 (add a plant the parser missed) was specced around an *optional video
position* - scrub a run's video to a timestamp, pin the observation there.
Built instead around a **photo upload**: the user uploads a photo of the
missed plant, PlantNet identifies it, the user confirms an identity (a
PlantNet candidate or typed), the observation is created.

Reasoning: the realistic recovery workflow is "I noticed a plant the app
missed - here is a photo of it", not "scrub back through the video to find
the second it appeared". The photo is also better evidence than a video
frame for a plant the parser dropped (the frame at the missed moment may not
even show it). Video-scrub position-pinning can still be added later for the
case of recovering a plant from within an existing run.

Two schema realities shaped it:
- `plant_observations.run_id` is NOT NULL. A no-video manual observation has
  no run, so a single **"Manual additions" sentinel run** is created on
  demand; every manual-add observation attaches to it.
- The uploaded photo is stored under `data/uploads/` and PlantNet-identified
  via the existing validate-stage `identify` helper, before the observation
  is created (no half-made observation).

First slice: the photo-upload + PlantNet-identify + confirm + create flow.
The spec's other entry points (dashboard / mention-list) and the video
position picker remain to be added.

### 2026-05-18 - T-27a redraw: user picks from the new PlantNet candidates, no resolver re-run

T-27a (redraw a bbox, re-run PlantNet on the new crop) was specced to then
re-run `pipeline.resolve` for the mention - re-rank every channel and set the
status automatically. Built instead as: redraw -> re-crop -> PlantNet -> the
new candidates appear on the mention page, and the user picks one via the
existing T-27 pick-candidate flow.

Reasoning: the user is already on the mention page when they redraw - they are
right there to choose. The pick-candidate flow already records the correction
event (REQ-040), flips the observation to `auto_confirm`, and recomputes
inventory. An automatic resolver re-run would need the mention's full
discourse / known-genera / known-corrections context rebuilt outside an
ingest, for marginal gain over a one-click pick. The simpler path is also far
less code and less risk. The redraw's job is just to get *better PlantNet
evidence* in front of the user; the user does the resolving.

REQ-005/013/030/037 still satisfied - the redraw + re-identification happens;
only the "automatically re-rank" step is replaced by an explicit pick.

### 2026-05-18 - Full visual redesign (T-53): green-forward design system, app-wide

The dashboard worked but did not communicate - a stack of equal-weight
sections, a row of identical number cards with no context. A design brief
(`docs/design-brief-dashboard.md`) went to three models; the Claude proposal
(`docs/example-dashboard.html`) was the strongest - a complete green-forward
botanical design with the two metric groups visibly separated and each
curatorial metric carrying an explanatory caption and icon.

Adopting it is an app-wide change, decided with the user:

- **Dark theme:** the mockup is light-only; we derive a dark palette from it
  ourselves (vs commissioning a dark mockup, vs dropping dark support).
- **Trend deltas dropped:** the mockup shows "+12 this month" / "↗ +2 since
  April". The app stores only current state - no history - so those are
  fiction. Dropped rather than faked; a real trend feature would need metric
  snapshots over time, out of scope here.
- **Fonts self-hosted:** Fraunces / DM Mono / Inter bundled as local files,
  not loaded from the Google Fonts CDN - the app is single-user over Tailscale
  and aimed at open-source release; a CDN dependency is the wrong call.
- **Whole-app restyle:** every page is styled against the current CSS
  variables, so the new palette/type system rolls across the whole app, not
  just the dashboard - otherwise the dashboard looks like a different product.
- **Photo hero built:** the brief asked for the user's own plant photos; the
  mockup used a decorative SVG instead. We build the real photo hero from
  cached video frames.

Worked on branch `t53-visual-redesign`, staged (foundation -> dashboard ->
photo hero -> rest of the app). Tracked as T-53.

### 2026-05-18 - Parse: a deictic with no count is a new plant, not a count-fold

Found via run 16 mention 219 "that one" - parse tagged it
`attach_to_previous: true`, folding it into the previous mention, so it never
became its own observation. But "that one" (after "this purple flower", with
no count and no name) is the speaker pointing at the *next* plant - a tenth
plant on the bench, not a count for the ninth. Same failure class as
STATUS.md "Bug 1" ("N of whatever those things are" mis-folded).

Root cause, two prompt gaps in `parse.md`:

1. The "Deictic count-statement" rule's intent was count-folds only ("applies
   ONLY to a bare deictic quantity"), but it never said what to do with a
   deictic that has *neither* a count *nor* a name - so a bare "that one" slid
   into `attach_to_previous`.
2. The `attach_to_previous` field definition was just "refers to the
   immediately previous plant mention" - by that wording "that one" qualifies.
   It contradicted the "Unidentified plants" section, which says a pointed-at
   plant with no identity is its own mention.

Fix: `attach_to_previous` is now defined as true ONLY for a bare deictic
*quantity* that folds a count into the previous mention; a deictic with no
count is a separate unidentified mention (`attach_to_previous: false`,
`is_deictic` still true). Two targeted edits, no rewrite (parse prompt is
high-risk - layered rules average, port-and-trim).

Parse-stage change: per the no-re-ingest rule it does not touch run 16's
existing data. The user will re-record the affected walkthrough and ingest it
as a `full_survey` replace of the zone, so the new run parses correctly. Not
verified against a parse eval (no harness, and one is not planned) - the
risk is accepted; re-verify by hand-checking the next ingest's parse output.

The dashboard showed each zone as a stacked panel - a header (`N plants -
M species`) plus that zone's full plant table. Two problems: a garden with
many zones means scrolling past every plant table to compare zones, and a
zone was described in a thinner vocabulary (plants + species) than the
collection-level count tiles (families / genera / species / cultivars /
plants).

Decision: replace the stacked panels with **one zone summary table** - one
row per zone, zones on the left, and the *same five figures as the collection
count tiles* as columns (families, genera, species, cultivars, plants). A
zone reads like a small collection. Density is deliberately not a per-zone
column - `GARDEN_AREA_SQM` is one garden-wide value (REQ-012), there is no
per-zone area. Each zone name links to its `/locations/{id}` page; the
dashboard no longer embeds a per-zone plant table - that table lives on the
zone page, which already has it plus the editor actions.

Inline expand (a `<details>` per row revealing the plant table) was
considered and dropped in favour of the plain link - the zone page already
exists and carries more than an inline table would.

This merges three backlog tasks. T-44 (collapsible zone panels) is obsoleted -
the table replaces panels outright, nothing to collapse. T-51 (per-zone
breakdown, briefly specced this session) is absorbed - the breakdown is the
table's columns. T-48 (a zones-count tile in the dashboard summary row)
stays separate and still wanted. Tracked as T-52 (the table) + T-48.

### 2026-05-18 - Per-zone replace dropped as unnecessary; keep the per-video add/full-survey choice

The 2026-05-17 "add/replace should be per-zone" entry below was reviewed with
the user and **not built**. A design pass settled the mechanism (a
`replace_zone` flag on `location_segments`, set run-wide at upload from the
`full_survey` choice and overridable per-zone in the editor), then the user
asked the right question: is this solving a problem we have?

It is not. The deployed code already gives a per-upload choice: `add_or_update`
**adds** a video's counts to existing zone totals, `full_survey` **replaces**
them. The only case it cannot express is a *single video* that re-walks one
zone (wants replace) and extends another (wants add) at the same time. The
user records one zone, or one re-survey, per video - the workflow REQ-011 is
already built around ("record different parts in different videos"). For that
workflow the per-video choice is exactly right, and the per-zone flag adds a
schema column, an orchestrator step, and an editor route for a case that does
not arise.

A confusion that surfaced here and is worth recording: the user saw an upload
"replace" when they expected "add". Cause - the 12 existing runs were all
uploaded *before* commit `e346bbc` (2026-05-17 19:33, "inventory count fix"),
when the code still did "latest run wins" (replace). The fix changed
`add_or_update` to sum; a one-off `recompute_inventory` over the 4 multi-run
locations then rebuilt the live counts additively (STATUS.md, "11 counts
corrected"). So the replace was old code, already corrected - not a live bug,
and not evidence the per-zone feature is needed.

Decision: drop the per-zone replace feature. REQ-011 stays as the per-video
add/full-survey model. If mixed-zone videos ever become the real workflow,
reopen this - the design pass above is the starting point.

### 2026-05-17 - Add/replace should be a per-zone choice, not a whole-run mode (planned)

While fixing the `add_or_update` count bug (see Reversed decisions 2026-05-17), the underlying design flaw became clear: whether a video *adds to* or *replaces* a zone's counts is decided **per run** (the `add_or_update` / `full_survey` mode), but it is really a **per-zone** question. One video can cover a new section of the bonsai bench (add) and a re-walk of the greenhouse (replace) at once - the current two-mode model cannot express that. `full_survey` is all-or-nothing: it replaces *every* zone the video touches and flags unseen plants in all of them.

The immediate fix shipped this session - `add_or_update` sums, `full_survey` replaces - is correct but coarse. The agreed long-term direction: an ingest run is **additive by default** for every zone, and **replacing a zone is an explicit per-zone action** (chosen at upload, or post-ingest in the editor), never inferred from a whole-run mode. That removes the silent override entirely - the system never guesses re-survey vs new-section.

Not built. Needs a design pass: where the per-zone replace marker lives (a per-`location_segments` flag, an upload-time per-zone choice, or an editor action), what becomes of the `full_survey` mode, whether `count_conflicts` is revived. Tracked in STATUS.md "next session's work".

### 2026-05-17 - Collection recommendations + report card planned (REQ-044/045)

The scorecard (REQ-042) measures the collection against institutional benchmarks. The natural next step: tell the gardener how to *close the gaps* - including specific species worth adding. Specced as two planned features, not built.

The hard question was where "add this species" suggestions come from - the system has no curated list of plants worth collecting. Three sources were weighed:

- **Own data only** - duplicate species, genus-only plants, single-plant families. Free (pure SQL), genuinely useful for "what's wrong", but never names a species to acquire - undersells the ask.
- **GBIF family-children** - lists other species in families you hold. Names real species, but GBIF taxonomy is a catalogue with no notion of "worth collecting" - a family like Myrtaceae returns thousands of species alphabetically. Noise.
- **Threatened species in families held** - GBIF family-children filtered to GBIF's IUCN threatened categories, scoped to families the collection already grows. Names specific species, the picks are *meaningful* (threat status is a real signal), and scoping to families-held keeps them realistic.

Decision: REQ-044 combines own-data gap analysis (the free, useful part) with threatened-species suggestions (the curated "what to add" layer). GBIF-children-as-catalogue was rejected - same effort as the threatened version, far worse signal-to-noise. The IUCN data is the same `iucnRedListCategory` GBIF source REQ-042 already uses.

Honesty constraint baked into the spec: suggestions are framed as "candidates worth researching", never "acquire these" - the system cannot know the gardener's climate, space, or local availability, and GBIF/IUCN carry no growing requirements.

REQ-045 - a publishable report card - is a separate planned feature: a printable/exportable presentation of the metrics + scorecard + recommendations. It computes nothing new; it is a presentation layer over REQ-012/042/044.

### 2026-05-17 - Render + compile pipelines dropped; the app produces data, not video

The user decided the rendered/annotated-video output is no longer wanted. The render pipeline (REQ-008, REQ-019, REQ-029) and the compile pipeline (REQ-031) - all of Phase 3, tasks T-30 through T-33b - are cut. They were spec-only, never coded, so the cut is mostly spec/doc work plus removing the small amount of render-aware app code (the "Renders" nav counter, the render-history section on the plant detail page, the `render`/`compile` job statuses).

The app's shape is now: ingest a garden walk-through -> browse, edit, dashboard, scorecard. No video output.

What is **kept**, and why - this was the user's specific steer. The ingest `locating` stage and the `placements` bounding boxes stay. Their original spec purpose was label placement at render time, but they have a second, independent use: **PlantNet re-identification within the app**. The editor lets the user redraw a plant's bounding box on a frame and re-run PlantNet against that crop (T-27a) - that needs `placements` and the locate stage regardless of render. So locate/placements/bbox-redraw survive the cut; only the render-time consumption of them is gone.

The render-only tables - `renders`, `render_labels`, `compilations`, `compilation_items` - become dead schema and are dropped in migration 0006. (Empty tables are harmless, but the user asked for a clean schema.)

Geo note, raised in the same conversation: the app captures **no geo coordinates** - never has, by design (CLAUDE.md out-of-scope, journal 2026-05-11 "No GPS"). "Locations" are named zones the speaker says aloud, stored as text. POWO native regions on a plant are the plant's origin continent, not the garden's position.

### 2026-05-17 - Bulk re-identify across plants planned (REQ-043)

> **Reframed later the same day - REQ-043 was rebuilt as bulk *observation* re-attribute, not plant-row folding. See Reversed decisions 2026-05-17. The original plan below is kept as the decision trail.**

The resolver often splits one real plant into several `plants` rows at different identification levels - `Ginkgo sp.` from one mention, `Ginkgo biloba` from another. The user wants to correct the species/cultivar once and apply it to several plants together, not edit each duplicate by hand.

Specced as a future feature, not built. Distinct from the two existing/planned tools: per-plant edit (REQ-013, built) changes one row; pairwise merge (T-24 `POST /merge`, unbuilt) combines two. This is the bulk form - select many, set one identity, fold them together.

Key decisions for the spec: the candidate list is plants sharing the starting plant's **family + genus** (the user's framing - "anything with the same top-line parameters could be in scope"), shown with current identity, a frame thumbnail, and a checkbox. The user selects; the app does **not** auto-detect duplicates (a suggested-duplicates feature could come later, deliberately out of scope here). Applying reuses the merge fold/snapshot/reverse machinery, so it depends on T-24's merge landing first.

### 2026-05-17 - No more re-ingestion; segments owned by named zones, no unnamed gaps

Two related decisions, made while reviewing the live data with the user.

**No re-ingestion.** The live `data/garden.db` holds the user's reviewed inventory across three runs. `garden ingest` and `garden reresolve` overwrite it. From now on the pipeline is not re-run against the live DB - recorded as a hard rule in CLAUDE.md and STATUS.md. The consequence: any change to a pipeline stage (parse, resolve) only affects hypothetical future ingests; to apply such a change to existing data, a one-off data fix is written and run only with explicit approval.

**Segments are owned by named zones.** Previously `_build_segments` created an unnamed segment for the span before the first named zone, and that span landed in the "Segments to name" queue. In practice that span is a 1-3s gap before the speaker names the first zone - the live DB had three such segments, all noise. The user's framing: an unnamed gap is never useful; the opening span belongs to the first zone (the camera has not moved), and a gap between two zones belongs to the earlier zone (the speaker was still there, just had not named the next one). So `_build_segments` now starts the first named zone's segment at `0.0`, and since each segment already runs from its event to the *next* event, between-zone spans already belong to the earlier zone. Result: with at least one named zone there is no unnamed segment at all. An unnamed segment exists only when the speaker never names a zone (the whole run). No threshold, no magic number - simpler than a "fold gaps shorter than Ns" rule. REQ-004, design 5.3. (This is parse-stage code; per the no-re-ingestion rule the live DB's three old unnamed segments are not auto-fixed.)

### 2026-05-17 - Collection scorecard: garden scored against botanical-institution benchmarks

Following the curatorial-framework change, the next step was to score the collection, not just measure it - "is 29 families good?" The answer is the benchmarks botanical institutions publish for living collections. New `/scorecard` page (REQ-042), with a summary on the dashboard.

Four scored benchmarks, each with a home-collector target and a world-class institutional figure:

1. **Taxa-to-Plant Ratio** - `plants / species`. A living library minimises duplicate individuals; lower is better. Home target < 2.0 (Cambridge ~1.75, RBG Edinburgh ~2.6).
2. **Phylogenetic Families** - distinct families (the Breadth count). Home target >= 20; Arnold Arboretum tracks 100+.
3. **Pure Species share** - % of plants that are true species, not cultivars/hybrids. Home target >= 40%.
4. **Threatened Taxa** - count of plants in an IUCN threatened category. Home target >= 3.

Benchmarks 1-3 need no new data - ratio and pure-species share are derivable from existing columns (`cultivar` empty = pure species; the resolver does not separately flag nursery hybrids, so an empty cultivar is the proxy). Benchmark 4 needs IUCN Red List status, a new source.

IUCN source: the first plan was the **IUCN Red List API v4**, which is token-gated (free signup). Before building it, checked whether there was an easier source - and there was: **GBIF mirrors IUCN status** and exposes it at `/species/{key}/iucnRedListCategory`. No token, no new service, and `species/match` is a call already made for family. GBIF's data is accurate (Wollemia `CRITICALLY_ENDANGERED`, Metasequoia / Ginkgo `ENDANGERED`, Araucaria `VULNERABLE`). Chosen over the IUCN API purely to avoid the token and the extra dependency. GBIF returns full-word categories; they are mapped to the standard 2-letter codes. Stored as `plants.iucn_category`. Like POWO, an IUCN lookup failure never fails an ingest.

The scorecard is descriptive, not a gate - nothing in the pipeline depends on it. "Pure species" is an honest proxy: the system measures cultivar-vs-species, which is not the same as verified wild provenance (it cannot know a plant's actual collection lineage); the page says so.

### 2026-05-17 - Dashboard biodiversity replaced with a curatorial framework; POWO for native origin

The dashboard showed Shannon H' and Simpson D. For this garden - a greenhouse plus a bonsai collection, one specimen per species - those indices are misleading. Shannon and Simpson both need population *evenness*; with a single individual per species, evenness is fixed and the index becomes a noisy function of richness alone. This garden is an *ex-situ* botanical archive, not a wild ecosystem, and should be measured the way botanical institutions measure collections.

Decision: remove Shannon/Simpson from the dashboard, replace with a **Curatorial Diversity Framework** of three metrics. The plain count tiles (genera/species/cultivars/plants) stay - they are the taxonomic richness and are correct for a collection.

1. **Taxonomic Breadth** - distinct families + distinct genera. Family from GBIF `species/match` (already called by the resolver; the match result carries `family`), stored on the plant.
2. **Geographical Span** - distinct *native* origin regions at TDWG Level 1 (9 botanical continents).
3. **Anthropogenic Density** - distinct species per m2, `species / GARDEN_AREA_SQM`. Garden area is one manual config value.

Source hunt for Geographical Span - the hard part. Checked, in order:
- **Wikidata** P183 (endemic-to), P2341 (indigenous-to), P9714 (taxon-range) - empty for most plant taxa. P9714 returns country QIDs, not a clean origin. Rejected.
- **GBIF** `/species/{key}/distributions` - returns data for every plant, but it is the *full naturalised/cultivated range* (olive lists Bermuda, Botswana, Argentina). The `establishmentMeans` field could in principle separate native from introduced, but in practice every record is `INTRODUCED` or unflagged - zero `NATIVE` records. GBIF cannot tell you where a plant originates. Rejected.
- **POWO** (Plants of the World Online, Kew's own database / World Checklist of Vascular Plants) - its taxon distribution record explicitly splits `natives` from `introduced`, and each native record carries a `locationTree` whose last element is the TDWG Level-1 region. This is real curated native-origin data: *Wollemia* -> New South Wales, *Ginkgo* -> China Southeast. Chosen.

POWO is used **only** for Geographical Span. It has no official public API - the `/api/2/` endpoints (the ones `pykew` uses) are unofficial and could change. Acceptable for one non-critical metric fetched once per taxon and cached forever; not acceptable as a resolver name-validation dependency. GBIF stays the resolver's taxonomy/synonymy channel - its fuzzy match is what absorbs whisper's phonetic misspellings, which a POWO exact search would not.

### 2026-05-16 - Common names from Wikidata P1843, not the entity label; back-filled onto existing plants

PlantNet alone left 12 of 48 plants with no common name - a plant resolved purely from text channels never got one. The fix was to also pull a common name from Wikipedia's Wikidata record.

First attempt used the Wikidata entity's **English label** ("Olive" for the olive). That was wrong: Wikidata labels plant *species* by their binomial - Q37083's English label is "Olea europaea", not "Olive". The label-equals-binomial check then correctly skipped every real plant species, while *garbage* hits (wrong entity, no P225 scientific-name claim) slipped through and produced nonsense common names ("99 Bottles of Beer", "CAM photosynthesis"). 18 of 46 cache rows got a common name and most were junk.

Decision: read **Wikidata property P1843 (taxon common name)** instead - the actual vernacular-name property. Take the first English P1843 value that differs from the scientific name. After the switch, 25/46 Wikipedia cache rows carry a real common name.

Second half of the fix: `get_or_create_plant` only set `common_name` on INSERT. A re-resolve reuses the existing plant row, so a name found on a later pass never landed. It now back-fills `common_name` onto an existing row that lacks one. Final coverage: 27/48 plants. The rest are bare-genus IDs or species with no P1843 entry - expected, not a bug.

### 2026-05-16 - A deictic count-statement ("eight of those") folds into the named plant's mention

The greenhouse run lost a count: "...the Platycarium bifurcatum, the staghorn ferns. I've got about eight of those." The parser emitted TWO mentions - m1 "staghorn ferns" (count 1) and m2 "about eight of those" (count 8, deictic). m2 had no plant name of its own, so the resolver produced no candidate and `write_inventory` created no observation - the count of 8 was stranded on the `mentions` row. Platycerium showed count 1.

Options weighed: re-attach the orphan deictic in the resolver/write_inventory; or interpret it. The user's framing was the cleanest: "eight of those" is not a separate plant, it is the speaker still talking about the staghorn ferns - so it should be **collected into m1**, not split off. The count belongs on the named plant's mention.

Decision: a deictic quantity-statement with no new plant name folds into the immediately-preceding plant mention and supplies its `count`. One mention, not two. Sibling of the existing self-correction rule (a corrected identity for the same plant stays one mention) - a count-statement for the same plant likewise stays one mention. Distinction by language: a bare "N of those / these" is the total for the named plant (fold in); "N *more*" / "another N" marks an addition and stays a separate mention (count summing then adds it). The parse LLM makes this call from the words - a language judgement, which is parse's job, not write_inventory's. REQ-003 updated; parse prompt updated.

### 2026-05-16 - Pause-based mention splitting dropped; manual-add recovers a merged/missed plant

A long thread chased a way to split merged mentions on speaker pauses - the parse LLM reads "I'm not sure what that is, I'm not sure what that is, another finger lime" as 2 mentions, not 3 (the second unknown swallowed). Approaches explored and rejected: `[PAUSE]` markers from word gaps (whisper word timestamps do not preserve gaps - tested every way), audio-energy silence detection, Silero VAD. Each was fragile machinery for one failure mode, and a `[PAUSE]` marker is only a signal anyway - a pause is not always a mention boundary (the speaker pauses mid-description too).

Decision: do not build pause-based splitting. The parse LLM will occasionally merge or drop a plant - it is a model, not deterministic - and the general recovery is **manual-add** (T-29, scope extended): the user adds the missed plant by hand, optionally pinned to a video position. One catch-all escape hatch for every parse miss (drop, merge, mis-split) beats fragile per-failure-mode machinery. The merged finger-lime case is accepted as a known parse imperfection, fixed in the editor.

### 2026-05-16 - E-13 + E-14: transcribe with whisper-timestamped for accurate word times

The session spent a long, messy stretch chasing why mention frames showed the wrong plant and why pause-separated utterances ("I'm not sure what that is" / pause / "...that is" / pause / "another finger lime") merged into one mention. Multiple ad-hoc attempts each half-worked and got reverted. Two experiments settled it.

**E-13** compared 8 transcription candidates. Its first conclusion - `whisper.cpp -ml 1 -dtw` wins at 94/95 pauses - was **wrong**: the metric counted segment *edges* near pauses, and `-ml 1` breaks between every word, so it scored ~100% trivially. Re-scored on actual silence *gaps*, every whisper.cpp variant scored 3-11/95. The real finding from E-13: whisper.cpp word timestamps do not preserve pauses by any flag (`-dtw` makes it worse, stretching words to close gaps). See `experiments/E-13/RESULTS.md`.

**E-14** then tested the tools built for accurate word timing, judged on the real bar - does the video frame at a mention's timestamp show the named plant. `whisper-timestamped` (DTW on Whisper attention weights, run in PyTorch on the GB10 GPU) got **11 of 12 mentions on the correct frame**. The one miss - grapevine - is not a timestamp error: the word is timed correctly, but the speaker said "grapevine" ~1.5s before panning the camera to it. No transcriber fixes that; WhisperX was not run because it could not do better than 11/12 either. See `experiments/E-14/RESULTS.md`.

Decision: the transcribe stage uses **whisper-timestamped** with `condition_on_previous_text=False` (or a repeated utterance is suppressed as a repetition loop - the equivalent of whisper.cpp's `-mc 0`) and `detect_disfluencies=True` (`[*]` markers stripped before use). It produces accurate per-word timestamps - frames land on the right plant - and real word gaps at pauses, which the downstream `[PAUSE]` mention-split step can use.

Lessons: (1) an experiment's metric must measure the real thing - E-13's edge-counting metric was a proxy a candidate satisfied trivially; E-14 judged on the extracted frame, which is unambiguous. (2) When several ad-hoc fixes each half-work, stop and build the experiment - the experiments/ method exists for exactly this.

The first real end-to-end run exposed that the count model did not match how a garden walkthrough is narrated. The greenhouse video is one location; the speaker passes the same species several times ("three Callitris" ... "five more Callitris" ... "one more"). The old `add_or_update` logic kept the first observation's count and filed a `count_conflicts` row for every later differing one - so Callitris showed 3 with three conflicts queued, when the speaker plainly described ~9 plants. The conflict mechanism was built for re-ingest (the same plant re-counted across runs), and it could not tell a re-count from a new group within one walkthrough.

Decision (REQ-011 rewritten): **within a run, observations of the same `(plant, location)` sum** - each mention is a distinct sighting; a walkthrough enumerates groups. **Across runs, the latest run's summed total replaces the earlier one** (upsert on `inventory_state`'s `(location_id, plant_id)` PK). Latest-run-wins means re-recording the garden gives a fresh count and re-ingesting the same video does not double - and a differing count between runs is simply not a conflict. The user confirmed: a reduction since last time should just update, not prompt.

Consequence: `recompute_inventory` no longer writes `count_conflicts` at all. T-28 (conflict-resolution UI) is obsolete - nothing to resolve. The `count_conflicts` table is kept empty in the schema (dropping it needs a migration and gains nothing; a future feature may want a reconciliation prompt). The attention-panel conflict counter was removed from `routes/jobs.py` and `job_detail.html`. A `null` observation count counts as 1 in the sum (the schema makes `plant_observations.count` NOT NULL anyway - `write_inventory` defaults a null mention count to 1 at write time). design.md §4 pseudocode was also rewritten - it was doubly stale, predating both the `write_inventory` split and this change.

### 2026-05-16 - T-23a re-attribute: confidence set to 1.0; existing-plant picker is a select, not a search API

Two points the T-23a task spec left open.

**`identification_confidence` value.** T-23a says re-attribute "changes `plant_id` and `identification_confidence`" and sets status to `auto_confirm` because "the user has confirmed", but does not say what the confidence becomes. T-27 (pick-candidate) had a number to use - the picked candidate's score. Re-attribute has no score: a free-typed identity was never scored, and an existing-plant pick is not a candidate. Decision: set `identification_confidence = 1.0`. The user has directly asserted the identity; that is the strongest signal the system can hold, stronger than any resolver score. This is consistent with `status='auto_confirm'` - a confirmed observation with a mid-range confidence would be contradictory.

**Existing-plant picker.** T-23a's editor surface says "autocomplete on existing `plants` rows". There is no plant-search endpoint (T-22f global search is unbuilt) and a `<datalist>` returns only a text value, not the `plant_id` the route needs. Decision: render a plain `<select>` of all plants (value = `plant_id`, label = `display_name`), server-side, the same way the segments page lists locations. The inventory is small (41 plants in the real run); a select is reliable and needs no API. If the inventory ever grows past a comfortable select size, swap to a typeahead backed by T-22f - the route already takes a `plant_id`, so only the form control changes.

### 2026-05-16 - T-27 pick-candidate: correction events have one writer; auto-advance walks the pre-pick queue order

Two points settled while building T-27 (pick-candidate, the first review-queue action).

**One correction-event writer.** `known_corrections` was read by the resolver (`stages/resolve.py`) but had no writer - T-27, T-23a, and T-27a all need to record corrections. Built one shared module, `garden_inventory/corrections.py`, with `record_correction(conn, forms, genus, species, cultivar)`. It keys the row on a single (spoken_normalised, phonetic_code) pair derived from the mention's `forms` via the existing `pipeline/discourse.py` helpers - the same normalisation the resolver uses to *look up* corrections, so a recorded correction is matchable. The resolver builds a key per populated form slot; the writer picks one slot in priority order (binomial, cultivar, common-name, single-token) so one correction yields one row, not one per slot. A manual-add observation has no `forms` and records nothing - there is no spoken form to learn from. A correction is recorded only when the user picks a *non-top* candidate; picking the already-top one is a confirmation, not a correction.

**Auto-advance walks the pre-pick queue snapshot.** After a pick, `recompute_inventory` runs and the resolved mention leaves the queue (it is now `auto_confirm`). "Next mention" cannot be computed from the post-pick queue alone - the just-resolved mention's position is gone. So the handler snapshots the queue order *before* the pick, finds the resolved mention's index in that snapshot, and walks forward to the first id still in the (recomputed) queue. Picking the last item redirects to the queue page. This keeps auto-advance landing on the mention that *followed* the resolved one, not just "the first remaining" (which would send the user backwards).

### 2026-05-16 - Locate stage stores the VLM's label / match_level / alternatives instead of discarding them

The locate VLM call (`pipeline/prompts/locate.md`) returns a JSON object with `box_2d`, `confidence`, `label`, `match_level`, and `alternatives`. `locate.py` parsed the whole object but kept only `box_2d` and `confidence` - `label`, `match_level`, and `alternatives` were dropped. `match_level` is the field that says *how* the box was chosen: `species`/`common` is a real match to the named plant; `prominent` means the VLM could not find the named plant and boxed the most prominent one instead.

Decision: store all three on `placements` (`vlm_label`, `vlm_match_level`, `vlm_alternatives`; migration `0002`). This is capture-only - no stage or resolver behaviour reads them yet. The trigger was the end-to-end run on 2026-05-16 (see Challenges, same date): we could not tell whether a wrong PlantNet crop came from a real match or a prominent fallback, because the field that answers it was discarded. The principle: do not throw away data the VLM already produced and we already paid for. Whether the resolver should later treat a `prominent` box differently is a separate, open question (see Challenges) - this entry is only about not losing the data.

### 2026-05-16 - T-09b implemented: the bbox crop ships; bbox_source stays 'original' for ingest calls

The 2026-05-15 decision below is now built. The pipeline reorder (locate before validate) and the crop are in `orchestrator.py` / `validate.py`. Two points settled during implementation:

- **`bbox_source` is not the crop-vs-full-frame record.** `plantnet_candidates.bbox_source` has a CHECK constraint of `('original','manual_redraw')` - it distinguishes an ingest-time call from an editor redraw re-run (T-27a), not a crop from a full frame. Ingest calls keep `bbox_source='original'` whether or not a crop was used. Whether the crop was used is implicit in the mention's `placements.source` (`vlm`/`manual` -> cropped, `fallback` -> full frame). Widening the enum was rejected: the column already has a meaning and the placement row already carries the fact.
- **The cropped frame and the located frame can differ.** `locate` extracts the frame at `video_ts_s` exactly; `validate`'s `pick_sharpest_frame` samples three frames at -0.4/0/+0.4s and picks the sharpest. So the bbox (normalised 0..1, computed on the located frame) is applied to a possibly different frame. The bbox is normalised so it maps proportionally; a fast pan within 0.4s could shift the plant partly out of the box. Accepted: the plant rarely moves far in 0.4s, and a bad crop is visible and fixable via the redraw flow (T-27a). Not worth re-extracting the exact located frame for PlantNet.

### 2026-05-15 - PlantNet identifies the VLM bbox crop, not the full frame; locate runs before validate

A real ingest exposed a false-positive review: "a strawberry plant" - text channels all agreed on `Fragaria` (LLM, GBIF, Wikipedia) - was routed to `needs_review` because PlantNet returned `Rhipsalis baccifera` (a hanging cactus) at 0.63 and the image-text disagreement rule fired. The disagreement rule worked exactly as designed (REQ-033: a genus-level image-text disagreement always demotes to review). The problem was upstream: the validate stage sends PlantNet the **whole frame**. In a greenhouse walkthrough a frame contains many plants, and PlantNet identifies whichever is most prominent - which was a Rhipsalis elsewhere in the shot, not the strawberry. The same wrong `Rhipsalis` showed up on the "some kind of succulent" mention too. So correct text resolutions get forced into the review queue by image evidence about the wrong plant.

PlantNet's API has no region-of-interest option (`organs` is a photo-type hint, not a crop). The crop must happen on our side before upload. Decision: the validate stage sends PlantNet the **VLM bounding-box crop** for the mention, not the full frame. The locate stage already produces a per-mention bbox (`placements.bbox_*`); PlantNet should identify exactly that region.

This requires a **pipeline reorder**: locate currently runs *after* validate, so the bbox does not exist at PlantNet time. New ingest order: transcribe -> parse -> **locate** (VLM finds the bbox) -> **validate** (PlantNet on the crop) -> resolve -> write_inventory. locate and validate are independent of each other; resolve consumes both, so both must precede it - the reorder is safe. A center-crop interim (crop the middle ~50%, no reorder) was considered and rejected: it misses edge-of-frame and panning shots, and the VLM bbox is the honest answer since the system already located the plant. Scope of the change: orchestrator stage order + `_STAGES` table, `_stage_done` checkpoint keys, the validate stage (accept a bbox, crop the frame before `identify()`), design.md 5.4/5.5 stage table and the `jobs.status` enum order, and the affected tests. Not started this session - it is the top task for the next one (see tasks.md T-09b).

### 2026-05-15 - The unknown queue has no inline dismiss action

T-22b's original acceptance said the unknown queue's inline "Mark still unknown" button "updates status and removes row". But the `plant_observations.status` enum is `auto_confirm|needs_review|needs_id|not_seen_this_run|superseded` - there is no "confirmed unknown" value, and design.md already defines `POST /observations/{id}/mark-unknown` as the *demote-to-needs_id* action used from the mention detail page (a different action).

Decision: there is no inline action on the unknown queue at all. A `needs_id` observation is already unknown and stays unknown - `needs_id` is the correct resting state, not a transient one to be acknowledged away. The `/unknown` queue is a standing worklist; a row leaves it only by being *resolved* on the mention detail page (pick a candidate, re-attribute, or delete the observation). It shrinks by identifying, not by acknowledging. No new status, no new column, no new route, no client-side hide. The shared `_queue_card` macro renders no button for either queue; `from_queue` is used only for the `?from=` back-link to the mention detail page. tasks.md T-22b was corrected to say this.

### 2026-05-15 - Upload pre-flight estimates PlantNet calls from duration, not mentions

REQ-006 says the pre-flight check shows estimated PlantNet usage as "one call per timestamped mention". But at upload time the video has not been transcribed or parsed, so there are no mentions to count. The estimate has to come from something known before parse runs.

Resolution: estimate as `duration_minutes * PLANTS_PER_MINUTE`, with `PLANTS_PER_MINUTE = 4.0` a documented module constant in `routes/jobs.py`. Duration is read with `ffprobe`; if that fails the confirmation page shows the estimate as unavailable rather than guessing. The constant is deliberately not an env knob (REQ-016) - it tunes a UI figure shown before queueing, not pipeline behaviour, and the real call count is whatever the validate stage makes from actual mentions. The over-budget warning never blocks: ingest still queues, and calls past the daily limit go to `plantnet_queue` for the next day.

### 2026-05-15 - Ingest failure rolls back only the failed stage; completed stages checkpoint

T-12's orchestrator originally rolled back the whole run on any stage failure. T-14's acceptance wants retry to "resume from the failed stage without re-running earlier ones" - which needs completed stages kept. The two task specs were written without reconciling.

Resolution: a stage failure rolls back only the *failed* stage's writes (`_rollback_stage`); completed stages stay as checkpoints. A retry creates a new job on the same `run_id`; the orchestrator's `_stage_done` checks (data-presence, no extra column) skip stages whose output already exists, so the retry resumes at the failed stage. T-12's "no partial writes remain" means no *corrupt half-written* stage - a cleanly completed stage is a checkpoint, not a partial write. The payoff is concrete: re-running `validating` would re-spend PlantNet daily quota, a finite external resource. T-12's failure test was updated to assert checkpoint semantics (mentions kept after a resolving failure, only candidates rolled back).

### 2026-05-15 - jobs.status enum reflects the six pipeline stages

The `jobs.status` enum had `extracting` / `identifying` - old stage names from before the pipeline was split into parse / validate / resolve. The promoted pipeline has six ingest stages, and design.md's stage table already named them correctly (`parsing`, `validating`, `resolving`, `writing`); only the migration's enum was stale. Replaced the enum with one status per stage: `transcribing, parsing, validating, resolving, locating, writing` (plus `queued/rendering/compiling/done/failed`). The progress UI now maps one-to-one to the stage running. Edited `0001_initial.sql` and design.md's `jobs` block (no live DB).

### 2026-05-15 - T-10 includes write_inventory, not just recompute

T-10's task bullets named only `recompute_inventory` / `recompute_presence`. But design.md section 4's algorithm reads "run's observations for loc" - it consumes `plant_observations` rows, which do not exist until something creates them from the resolved candidates. The stage table lists `write_inventory` as the `writing` stage. So `write_inventory` (candidates -> `plant_observations`, resolving each top candidate to a `plants` row via get-or-create, and back-filling `placements.observation_id`) is part of T-10 - the property tests cannot run without it. All three live in `garden_inventory/stages/inventory.py`.

### 2026-05-15 - T-09 VLM: Gemma 4 IS the VLM; locate runs on mentions, placements gains mention_id

STATUS.md and T-09 were scoped around "no multimodal endpoint is up - ship the bottom-third fallback only." That was wrong: Gemma 4 is multimodal, the `mmproj-BF16.gguf` projector ships in the same GGUF snapshot, and E-02 already proved VLM positional labelling viable (7/8 hit rate). `scripts/launch-llm.sh` just wasn't passing `--mmproj` - added it, so the one llama-server serves both LLM and VLM (the `VLM_BASE_URL` defaulting to `LLM_BASE_URL` was designed for exactly this).

Two structural points settled while building T-09:
- **Locate runs on mentions, not observations.** design.md's stage table already said so ("locating: mentions + video"), but the §5.6 prose and the `placements` schema said "per observation". Observations do not exist until `write_inventory` (the stage after locate). Added `mention_id` to `placements`; the locate stage writes it, `write_inventory` back-fills `observation_id`. Same shape of fix as `plantnet_queue`. Edited `0001_initial.sql` directly (no live DB).
- **No "legacy xywh" guessing in the box converter.** E-02's `_gemma_box_to_xywh` had a fallback that treated an unrecognised 4-tuple as 0..1 xywh. But a 0..1 xywh box and a 0..1 corner-corner box are indistinguishable - guessing silently corrupts coordinates. The promoted `gemma_box_to_xywh` accepts only the canonical Gemma corner-corner form and returns None otherwise; the stage then writes a `fallback` placement. Honest over lossy.

### 2026-05-15 - Known-genera ranks candidates; the image-text disagreement rule still gates

REQ-039's worked example claimed that with the known-genera channel, the Callitris candidate "reaches auto_confirm" while Callistemon stays solo-slot. Building T-08d's tests against the real resolver showed it lands `needs_review`, not `auto_confirm` - and that is correct. REQ-039's example has the image slot weakly supporting the *other* genus (Callistemon). REQ-033's image-text disagreement rule fires whenever an image-slot candidate at >= 0.5 disagrees at genus level, and routes to `needs_review` regardless of score. The two requirements interacted and REQ-039's example did not account for it.

Resolution: known-genera does its job - the multi-slot score makes Callitris the *top* candidate over solo-slot Callistemon. It just does not bypass the disagreement gate. The observation auto-confirms only when no disagreeing image candidate exists. REQ-039's worked example amended to say so. Lesson: a worked example that spans two requirements has to be checked against both - REQ-039 was written as if REQ-033's disagreement rule were not also in force.

### 2026-05-15 - Unnamed segments come from the gap before naming, not from movement-cue events

Building T-06 surfaced that design.md 5.3 had the segmentation model wrong. It said an unnamed `location_segments` row (`location_id = NULL`) is inserted for a `kind='movement_cue'` event. But the promoted parse prompt only emits a `location_event` when the speaker explicitly names a zone - "Movement without a zone name is NOT an event." The parser never produces a nameless event.

The real source of an unnamed segment: the span from `start_s=0` to the first named event's timestamp. Plants mentioned before any zone is named belong to a place the speaker simply did not name yet. If no zone is ever named the whole run is one unnamed segment. This is exactly what the T-21 "Segments to name" editor view exists for, so the nullable `location_id` and T-21 stay - they handle a real case. Only the `kind='movement_cue'` enum value is unused; retained for a possible future manual-segment flow. design.md 5.3 rewritten to describe the gap-based segmentation. No prompt or schema change.

### 2026-05-14 - Archive vs dormant: two sticky presence states for "still here but invisible" vs "gone"

Two user-tagged presence states sit alongside the system-computed ones (`visible`, `not_visible_this_season`, `possibly_gone`):

- `dormant` - the plant is still in the garden but invisible right now (bulbs in summer, deciduous tree in winter, ferns that retreat). No date. Counts as present in current-inventory views.
- `archived` - the plant is gone (died, removed, replaced). Has a `removed_on` date. Excluded from "currently visible" by default; included in "all plants ever recorded" views and historical biodiversity. History (observations, mentions, frames, render_labels) all retained.

Both are sticky: `recompute_presence` does not auto-demote them. The system never decides a plant is "archived" - that is always a user action.

**Why two states:** if we only had `dormant`, dying plants either leak into current inventory forever ("dormant for 5 years") or get deleted (losing the historical record). `archived` is the explicit "this is over, but preserved." Per-(plant, location), not per-plant - you can rip out the front-bed Brachychiton and keep the side-path one.

**Un-archive on positive observation:** the worker does NOT auto-unarchive when a future ingest finds the plant in an archived location. Instead it surfaces an "un-archive prompt" in the attention panel. The user confirms it came back or denies it. This protects against false positives in the resolver (PlantNet/text confusion claiming something is there when the user knows it's gone).

**How to apply:** any inventory-affecting feature must check both sticky flags. Filters (REQ-012, REQ-041) treat the two states differently - dormant counts as present; archived doesn't.

---

### 2026-05-14 - Re-attribute observation to a different plant (free-text, post-confirm)

The resolver's pick-candidate flow (T-27) only lets the user pick from candidates the resolver surfaced. When all resolver channels miss the right answer, the user needs an escape hatch.

`POST /observations/{id}/reattribute` (T-23a) accepts either an existing `plant_id` from autocomplete OR a free-text `{genus, species?, cultivar?, common_name?}` for creating a new plant. The observation keeps `mention_id`, `timestamp_s`, `location_id`, transcript context, frame, and PlantNet history - only `plant_id` changes. The fix records a correction event in `known_corrections` (REQ-040) so the resolver learns the user's mapping.

**Why not delete + manual-add:** deletion loses the mention/frame/PlantNet link, breaks the audit trail, and removes the spoken-form -> chosen-identity pair that would have fed `known_corrections`.

**How to apply:** re-attribute is the safety net for cases the resolver missed entirely. Pick-candidate covers candidate-list cases; bbox-redraw covers wrong-frame cases; re-attribute covers everything else. Together they form the three escape hatches from the resolver's verdict.

---

### 2026-05-14 - Garden context slot: known-genera + known-corrections + within-run discourse

Renamed the resolver's third slot from `discourse` to `garden_context` and added two cross-run channels alongside the existing within-run discourse anchors.

The mental model: the slot captures everything the user has told the system. Three channels now live in it:
- `discourse` - within-run anchors built from prior mentions the speaker confidently named (REQ-036)
- `known_genera` - cross-run membership check against the user's live inventory (REQ-039); the set of genera the user has approved
- `known_corrections` - cross-run table of (spoken_normalised, phonetic_code) -> (chosen identity) pairs the user has explicitly corrected; auto-applies when count >= 3 but first auto-apply routes through `needs_review` (REQ-040)

**Why:** the user pushed back on a probabilistic prior (which would have inferred specificity from count - "10 brachychitons therefore this one is too"). The right model is a constraint set: membership boolean, tiebreaker only, never overrides evidence. Discourse already had that shape for within-run; the cross-run levers just extend it.

**Worked example (the Callitris case):** speaker says something ambiguous. Text channels weakly support Callitris; image weakly supports Callistemon. If Callitris is already in the user's garden, the known-genera channel joins the text channels in the garden-context slot. Two slots hit -> multi-slot bonus -> Callitris reaches auto_confirm. Callistemon stays solo-slot. If neither were in the garden, both would route to review.

**Specificity ceiling:** none of the garden-context channels can promote a candidate above the rank the speaker's evidence supports. A single-token "brachychiton" with 10 confirmed B. acerifolius in the inventory still resolves to `Brachychiton sp.`, not the species - because the speaker did not provide species-level evidence.

**How to apply:** any new channel added to the garden-context slot follows the same rules (membership/lookup, tiebreaker contribution, can't promote specificity). The two known-* channels are v1-suitable; the implementation is small (one view, one table, one resolver function) and pays back from the second walk onwards.

**Schema:** `known_corrections` table; `known_genera` is a SQL view over `plant_observations` joined to `plants`. Both surfaced in the editor at `/known-genera` (read-only) and `/known-corrections` (with remove-row buttons for pruning mistakes).

---

### 2026-05-14 - Plant summary across locations deferred to v2

Plant detail page (REQ-012, T-20) covers one plant's data in v1: taxonomy, per-location summary, observations chronologically, presence breakdown, merge history, renders history. A richer "summary across locations" view - one plant compared side-by-side across multiple locations with counts, trends, and presence at a glance - is deferred to v2.

**Why:** v1 needs the basic plant page to land first. The cross-location comparison view is a UI design exercise (column layouts, sparkline-style trend rendering, side-by-side presence chips) that does not block any other v1 task. Pulling it forward would expand scope without unlocking the editor's core review flow.

**How to apply:** v1 plant detail shows observations grouped by location, prev/next walks alphabetically; do not add cross-location comparison affordances yet. Captured in tasks.md "v2 backlog".

---

### 2026-05-14 - Mention detail page + queue-context navigation

The three-tier review UX (REQ-037) gets a dedicated mention detail page rather than packing every candidate's per-channel evidence into a list-card view. The detail page hosts: video frame with bbox + redraw affordance, transcript context, parse output, top-3 candidates with full per-channel evidence, discourse anchor, and a collapsible raw-artefacts panel.

Navigation is queue-context-aware: `?from=review|unknown|glance|run|plant` carries the ordered set. Prev/next, jump-to-position (ordinal or `m_XX`), a position picker (collapsed on mobile, expanded on desktop), and a global substring + FTS5 search box round out the navigation surface.

Schema addition: `mentions.reconsider_raw TEXT NULL` stores the literal JSON the reconsider LLM returned per mention. Optional; only populated when reconsider fired.

**Why:** the per-channel evidence is the whole point of slot scoring - it has to be inspectable. Cramming it into a list card loses the slot structure. Detail page with explicit text / image / discourse sections preserves the model.

**How to apply:** any new editor surface that touches a mention's identity (pick candidate, redraw bbox, mark unknown) routes through `/mentions/{id}` rather than reimplementing the audit view inline.

---

### 2026-05-14 - Promotion to pipeline/

Resolver promoted from experiments/E-12 to pipeline/ at repo root. The pipeline/
tree is the canonical location going forward; experiments/E-01 through
experiments/E-12 stay as the audit trail. PlantNet and transcribe stage code
copied into pipeline/{plantnet,transcribe}/. Transcripts continue to read from
experiments/E-01/outputs/ (legacy location) until a future cleanup introduces a
project-root data/ directory.

**Why:** E-12 settled the architectural shape (candidate output, slot scoring,
status enum, three-tier UX). No remaining experiment hypothesis to test on the
current transcript. Promoting now makes the next phase (app scaffolding) clean.

---

### 2026-05-14 - E-12 closed: candidate output + slot-based channel independence

**Context:** E-11 was scoring 73-77% but had brittle "commit-or-abstain"
behaviour where 5-row swings happened across runs on the same input. The pipeline
treated each mention as a binary identification task. The user-facing reality
is different: the editor surfaces uncertain cases for one-click confirmation,
not a binary "the model said X".

**Architectural shift:** resolve.py now produces a ranked candidate list per
mention instead of a single committed answer. Each candidate accumulates
evidence from every source. A status enum (auto_confirm / needs_review /
needs_id) classifies what the user sees.

**The critical refinement:** text channels (LLM extract, GBIF validation,
Wikipedia P225) are NOT independent. The LLM sees Wikipedia in its input;
GBIF rubber-stamps the LLM's pick. They're one decision viewed three ways.
PlantNet is the only signal looking at pixels rather than text. Discourse
anchors are partially independent.

So the scoring uses three SLOTS (text / image / discourse) where channels
within a slot don't reinforce each other (max not sum), but slots reinforce
each other (multi-slot bonus). Cross-slot disagreement (text top vs image at
>= 0.5 on different genus) triggers needs_review automatically.

**Metrics on E-12 (resolve-only, stable input):**
- Top-1 any-correct: 70-72%
- Top-3 any-correct: 83% (the user-facing metric - is the right answer in the dropdown?)
- Auto-confirm rate: ~74%
- For 60 mentions: ~9 review items + ~6 type-name items = 15 user interactions

**Decision:** the resolver's output shape is `candidates + status`. Legacy
`confirmed_*` fields are derived from the top candidate. Editor will render
three tiers (glance pass over all mentions, review queue for needs_review,
unknown queue for needs_id).

---

### 2026-05-13 - E-11 closed: discourse memory + mode-restructured prompts

**Context:** E-10 left two clusters of regressions: mode-blending in the
extract prompt (flat rule list, Gemma averaged rather than selecting), and
the absence of any cross-mention memory (m_30 "cocky's tongue" failed even
though m_26 had resolved the same phrase correctly minutes earlier).

**Decisions (per ChatGPT 13/5/26-3 through 13/5/26-11):**

1. **Extract prompt restructured around resolution modes**, not flat rules.
   Five modes (A1/A2/B/C/D) with explicit per-mode precedence orders. A
   mode-selection rule at the top: "Choose the highest-precedence applicable
   mode first. Lower-precedence modes may support or weaken confidence, but
   may not replace the selected interpretation unless override conditions
   are met." This stops Gemma averaging across rules.

2. **A1/A2 split for explicit-vs-fuzzy taxonomic evidence.** Explicit speaker
   taxonomy (binomial or structured-DB-confirmed token) outranks discourse;
   fuzzy GBIF matches do NOT outrank discourse. Stops the LLM accepting weak
   GBIF FUZZY hits (Calypteris for "calyptris") over a clear local discourse
   anchor.

3. **Discourse memory** via Double Metaphone phonetic clustering of surface
   forms. Anchor strengths categorical: tentative / supported / stable /
   canonical. Only supported/stable/canonical are surfaced as
   prior_local_resolutions to subsequent mentions. Anchor poisoning
   guard: a single weak resolution doesn't promote.

4. **Branched reconsider.** When extract returns null, reconsider runs a
   different prompt (reconsider_null.md) with three explicit escalation
   paths (structured / visual / discourse). Default decision is keep_null.
   Stops reconsider from inventing phonetic correspondences ("collectress
   is probably a phonetic misreading of finger lime").

5. **Anti-abstention rule restored explicitly in Mode B.** "Global ambiguity
   is not by itself a reason to return null. Use null only when multiple
   interpretations remain genuinely plausible within this garden's context.
   Absence of structured-DB hits does not by itself justify abstention."
   Was implicit in earlier prompts, got lost in the mode restructure, had
   to be added back.

**Outcome:** E-11 reached 73-77% top-1 on the test transcript (vs E-10's
68-71%). Substantial swing across runs - exposed the variance issue that
E-12 addressed.

---

### 2026-05-13 - E-10 closed: forward-cursor timestamp alignment

**Context:** Long-standing latent bug. Word-level whisper output fragments
Latin names ("azalea" -> "az" + "ale" + "a"). The assign_ts function searched
the word stream for a clean "azalea" token, never found it, fell through to
stem-prefix matching on the first plant_token (often "a" or "an" - the
leading article), and matched against any early word starting with "a" or
"an" - assigning timestamps to entirely wrong audio positions.

In one run, 12 of 60 mentions clustered at ts=2.93 (matched "and" early in
the transcript). Frames for those mentions showed the wrong plant. PlantNet
identifications were noise. We'd been operating on broken alignment for
weeks without noticing because PlantNet evidence was filtered out at low
scores.

**Decision:** rewrite assign_ts to use forward-cursor substring search over
the SEGMENT-level concatenated text the LLM read (not the word-level
fragmented stream). Each mention's spoken_text is found by `str.find()` from
a cursor that advances after each match, so repeated phrases recover their
own positions.

**Why segment-level:** the LLM read segment-level text. The mention's
spoken_text is a substring of that. Searching the same string the LLM saw
guarantees correct alignment. Word-level BPE fragmentation doesn't matter.

**Result:** 62/62 mentions aligned via the forward path. Frame extraction
landed on the right plant for the first time. m_38 azalea (previously
PlantNet returned Platycerium 0.79 from the staghorn-fern frame) now
correctly returned Rhododendron 0.77.

---

### 2026-05-13 - E-09 closed: additive parse schema (no `level` field)

**Context:** E-08's parse output had `level=cultivar|binomial|single_taxon_token|common_name|unknown|count_deictic`. The LLM was forced to pick ONE level per mention, even when speech genuinely contained multiple linguistic forms ("another podocarpus willow leafed podocarpus" - both Latin token AND common-name phrase). Information loss at parse poisoned the resolver downstream.

**Decision (per ChatGPT 13/5/26 and 13/5/26-2):** parse becomes additive,
not classificatory. Replace `level` with independent `forms` slots
(binomial_phrase, single_token_phrase, common_name_phrase, cultivar_phrase),
each independently nullable. Same surface string may populate multiple slots
when it functions as multiple forms. `level=unknown` replaced by
`contains_identity_claim` boolean. `level=count_deictic` replaced by
orthogonal `reference.{is_deictic, attach_to_previous}` metadata.

**Why:** speech is additive, not classificatory. The schema should record
linguistic evidence channels present, not pick a winning interpretation.

---

### 2026-05-13 - E-08 closed: prompt restructure under ChatGPT review

**Context:** E-07 baseline 65.6% had regressions ChatGPT diagnosed
(`experiments/chatgpt-fb.md` 12/5/26) as "layered rules averaging instead of prioritising".
The prompts had ~14 flat rules; Gemma weighted them all equally rather than
following an explicit signal hierarchy.

**Decisions:**
1. Explicit signal-priority section at top of extract.md (speaker > structured
   DB > phonetic > nearby > PlantNet > general knowledge).
2. PlantNet floor raised 0.1 -> 0.3 in the LLM input (below 0.3 is noise on
   cluttered garden frames).
3. Reconsider tightened: family mismatch alone removed as trigger; SKIP path
   for high confidence + structured linguistic support.
4. Reconsider reframed from "weigh image vs prior" to "burden of proof on
   image".

**Outcome:** 70.7% on the test transcript. Most known regressions fixed; the
flat-rule problem persisted, leading to the E-09 schema redesign.

---

### 2026-05-12 - External prompt review identifies signal-hierarchy as root cause

**Context:** end-of-day full-pipeline runs were showing real regressions despite individual rule fixes (Callitris/Calathea, bottle tree -> Acer, Ginkgo species drop, "some kind of acacia" -> unknown). Pasted all three active prompts plus a constraints brief into ChatGPT for an external review.

**Diagnosis returned (see `experiments/chatgpt-fb.md`):** the architecture is sound but rules are competing. The implicit signal priority should be **speaker > structured taxonomic databases > phonetics > nearby coherence > PlantNet image** - but the prompts don't enforce that hierarchy. Gemma averages flat-list rules instead of prioritising. Parse is doing too much taxonomy classification; reconsider is doing too much fresh identification.

**Decision:** create **E-08** as a fork of E-07 (don't modify E-07 in place - it's the comparison baseline). E-08 will:
- Move biological-validity classification OUT of parse (parse becomes pure linguistic structure extraction; rename `genus` level to `single_taxon_token` and let extract decide validity).
- Add an explicit signal-priority section at the top of extract.md.
- Reframe reconsider from "image suggests different plant" to "determine whether image evidence is strong enough to overturn the prior linguistic resolution" - burden-of-proof on the image, not the speaker.
- Raise PlantNet meaningful-signal threshold from 0.1 to 0.3 (below 0.3 is noise on cluttered garden frames).
- Tighten reconsider gates: family mismatch alone is NOT enough; only fires when linguistic evidence is weak AND image evidence is internally coherent across top-3.

**Why:** the bottle tree -> Acer regression specifically came from family_mismatch firing on a single 0.58 top-1 over a confident-but-not-very LLM answer that the speaker had named via common name. The burden-of-proof reframing makes that impossible.

**Spec implications:** REQ-003 will gain a stronger statement about the signal hierarchy. Mention schema may add `raw_taxon_token` to assertion.

**Estimated scope:** ~25-35% of current rules deletable.

---

### 2026-05-12 - Final end-of-day run after deleting growth-habit-unknown rule

**Context:** the parse rule "growth-habit-only descriptors -> unknown" had silently caught "some kind of [real genus]" cases (acacia, euphorbia) and classified them as unknown. Deleted the rule, re-ran parse + E-07 against the same E-05 mentions + E-03 PlantNet output.

**Result vs previous E-07:**

| Metric | Previous | After delete | Δ |
|---|---|---|---|
| Species | 26 | 27 | +1 |
| Genus only | 23 | 25 | +2 |
| Unresolved | 12 | 9 | -3 |
| Needs review | 16 | 11 | -5 |
| Reconsider fired | 7 | 5 | -2 |
| High-confidence (>=0.9) | 34 | 39 | +5 |

**Why this worked:** the deleted rule was competing with rule 7 (hedging within a level keeps the level). Removing it let rule 7 do its job. Acacia and euphorbia mentions correctly classified as `genus` with hedging, then resolved properly downstream.

**Implication:** confirms ChatGPT's "fewer rules, stronger hierarchy" recommendation. Single rule deletion reduced needs_review by 31% (16 -> 11) and added 3 resolutions.

**Artefacts:** E-07 run `20260512-230720` is the baseline going into tomorrow's restructure.

---

### 2026-05-12 - Restore E-01 capabilities into E-05/E-07 split

**Context:** when we split parse from resolve (E-05 + E-07), the new parse step was written from scratch as a leaner prompt. We lost capabilities that E-01's original combined prompt had, and we didn't notice until they bit us in real runs. Documenting all of them now so they don't get lost a second time.

**What was lost vs requirements.md:**

1. **Location segmentation (REQ-004).** E-05 doesn't extract location segments. The "plants in zones" model breaks without this. Plants can't be attributed to zones; dashboards can't show per-location biodiversity; renders can't show location labels. This cascades into REQ-007 / REQ-012 / REQ-013 / REQ-008.
2. **`assign_ts` post-process.** E-01 aligned each mention's `spoken_text` against whisper's word-level stream to recover an accurate per-plant timestamp. E-05 didn't port this. Resulted in mentions with no timestamp, so E-03 extracted no frame, so PlantNet had no input.
3. **Count rubric (REQ-003).** "a juniper" -> 1; "three or four" -> 3 (lower bound, full phrase in hedging_text); "some lavender" -> null; "the junipers" / bare reference -> null. The parse prompt has a `count` field but no rubric guiding what to put in it.
4. **Confidence rubric (REQ-018).** Latin -> 1.0, common name -> 0.85, hedged -> 0.5, "not sure" -> 0.3. E-05 doesn't compute confidence per mention; E-07 does it but not against this rubric.
5. **`needs_id` flag (REQ-003).** Mentions where the LLM can't resolve at least a genus should be flagged for the unknown-plant ID path (REQ-005). E-07 has `needs_review` but the semantics aren't aligned.
6. **Common-name handling for colour cues (REQ-003).** "red tulip" / "Japanese maple" should stay as common_name with the modifier preserved; colours and origins are not promoted to structured species data. E-05 prompt is silent.
7. **Notes capture rules (REQ-003).** Anything that isn't name/count/location cue ("the ones by the path are looking ragged", "needs splitting") belongs in `notes`. E-05 has the field but no anchor for what goes in it.
8. **Schema-constrained JSON output.** E-01 sent a real JSON Schema to the LLM endpoint; E-05 uses loose `response_format: json_object`. Stricter is more reliable.

**Decision:** restore all of the above into the E-05 / E-07 split. Locations as a separate top-level field on the parse output (alongside mentions). Count and confidence rubrics in the parse prompt. `needs_id` as a derived field on resolve output. `notes` rules in the prompt. JSON Schema sent to the LLM.

**Why this happened:** I rewrote E-05's parse prompt from a clean slate instead of porting E-01's prompt and trimming the resolve-related parts. Same with the code. Every feature in E-01 was an explicit design choice in requirements.md or this journal; rewriting from a clean slate dropped them silently.

**Process rule going forward:** when splitting or refactoring an existing pipeline, port-and-trim instead of rewrite. If a feature is removed, document the removal in this journal at the time, not retroactively after losing it.

---

### 2026-05-12 - Resolver: one LLM extract + GBIF peel-and-validate + image reconsider

**Context:** three resolver designs tried in sequence:
- **E-05** (one LLM call, then GBIF check): worked once the validator stopped rejecting GBIF HIGHERRANK responses for valid genus matches.
- **E-06** (strict bottom-up cascade: confirm genus, then species, then cultivar): over-engineered. The narrow species step regressed on common-name-to-unique-species cases (yuzu, NZ Christmas tree, basil all dropped from species to genus).
- **E-07** (one LLM extract of all ranks + deterministic GBIF peel-and-validate + image-evidence reconsider on low confidence / disagreeing alternatives / family mismatch).

**Decision:** the resolver is **one LLM extraction + GBIF peel-and-validate cascade + conditional image reconsider**. The cascade is over the *validation*, not over the LLM. Spec change: design.md ingest pipeline gains a `resolve` stage after extraction; mention schema carries `confirmed_genus/species/infraspecific_*/cultivar` and `highest_confirmed_rank`.

---

### 2026-05-12 - Parse and resolve are separate LLM stages

**Context:** the original E-01 prompt asked one LLM call to both parse the speaker's words AND resolve them to canonical taxa. Errors entangled - a phonetic miss in parsing produced a confidently-wrong canonical answer in extraction.

**Decision:** two LLM stages. **Parse** captures verbatim spoken fragments and side context (no normalisation). **Resolve** interprets to canonical taxa with GBIF + PlantNet evidence. REQ-006 splits into REQ-006a (parse) and REQ-006b (resolve). Mention schema carries `assertion` (verbatim) and `side_context` (hedging, geographic_hint, physical_hint, count, notes, state) separately.

---

### 2026-05-12 - E-03 closed: PlantNet is candidate list, not authority

**Context:** ran PlantNet on the my-walk and greenhouse-0-110 frames.

**Result:** top-1 species match rare (3/48 on greenhouse); top-1 genus match modest (~29%). PlantNet's value is "short candidate list, often correct at family level". Real rescues observed: *Pelargonium × hybridum* at 0.77 for "geranium" (LLM had picked the wrong real genus); *Juniperus chinensis* and *Hesperocyparis macrocarpa* on *Callitris* frames (Cupressaceae - right family, wrong genus, useful family signal).

**Decision:** PlantNet stays in v1 as **evidence**, not authority. Surfaced in editor as candidate list with scores; resolver weighs alongside LLM extraction; user confirms. REQ-005 unchanged; quota 500/day is fine for typical use.

---

### 2026-05-11 - Labels are speech-moment captions, not tracked annotations

**Context:** when the camera pans or walks during narration, a bbox-positioned label drifts off the plant within a second or two. Considered adding a per-frame tracker so labels follow the plant.

**Decision:** don't track. A label appears at the timestamp the speaker named the plant, holds briefly, fades out. The bbox sets its starting position; whether the camera moves past the plant during the fade window is irrelevant.

**Why:** the label's job is to confirm what was just said, like a lower-third caption on a news segment. It's a memory aid for the viewer at the moment of speech. By the time the label fades, the viewer has read the name. Tracking would add real complexity (per-frame OpenCV tracker or per-second VLM call) for marginal aesthetic gain, and trackers fail on occlusion / leaving frame anyway.

**Tradeoff:** if the camera moves fast, the label may briefly sit over background after the plant exits frame. Acceptable. Default hold time reduced to 1.5s (was 3s) so the empty-pixel window is shorter.

**Spec changes applied:**
- REQ-008 explicitly states "tied to the moment of speech, not the plant's continued presence on screen"
- `LABEL_FADE_S` replaced with three separate env vars: `LABEL_FADE_IN_S=0.2`, `LABEL_HOLD_S=1.5`, `LABEL_FADE_OUT_S=0.5`
- No tracking task added to tasks.md

---

### 2026-05-11 - E-02 closed: VLM positional labelling viable with Gemma 4 (7/8 hit rate)

**Context:** ran E-02 against the demo walk's E-01 mentions (8 plants). Gemma 4 26B-A4B served the VLM via the same llama.cpp `--mmproj` endpoint as the LLM.

**Result:** **7/8 on_target, 0 nulls.** The single miss was a *Brachychiton* seedling at frame 00 - too small/undifferentiated for visual ID, Gemma guessed *Ficus lyrata* but its `alternatives` field correctly noted "Brachychiton per the hint, but visuals suggest Fiddle Leaf Fig" - exactly the kind of mismatch the user can resolve in the editor.

Per the stop conditions in `experiments/experiments-plan.md`: ≥70% on_target -> ship VLM, fallback is the edge case. We're past that threshold.

**Load-bearing fixes that got us there** (the first run was 4/8):

1. **Gemma's native bbox format.** The prompt now asks for `box_2d: [y1, x1, y2, x2]` integers 0..1000 (Gemma's documented convention per ai.google.dev/gemma/docs/capabilities/vision), not a generic "normalised 0..1 xywh" format. Parser descales by 1000 and reorders y1x1y2x2 -> xywh at draw time.
2. **Waterfall prompt.** When the speaker's named species isn't matched visually, Gemma falls through to common-name match, then to "prominent plant in frame", populating `match_level` and `label_returned` per step. Reserves `null` for genuinely plant-free frames.
3. **Alternatives field.** Gemma emits 0-3 alternative IDs with rationale (e.g. for "quince": Chaenomeles -> Cydonia / Pseudocydonia). Surfaces ambiguity for the user to resolve later instead of forcing one answer.
4. **Burst frame extraction.** `--burst` extracts frames at -1s / 0 / +1s around each mention's timestamp, takes the first non-null bbox. Catches camera-vs-speech lag (e.g. demo frame 05 - speaker said "bougainvillea" while the camera was momentarily on the dog at t=0; the -1s frame had the plant).
5. **Aligned timestamps from E-01.** Mentions now have accurate per-plant timestamps (post-process alignment from `spoken_text`), not whisper-segment starts. Frames land on the right moment.

**Single miss analysis - "Brachychiton seedling":**
A 2-leaf seedling lacks the genus's diagnostic bottle-trunk. Visually it looks like many broadleaf plants. Gemma's choice (`Ficus lyrata`) was a reasonable guess from leaves alone; the speaker's intent (a Brachychiton sapling they planted) is unrecoverable from pixels.

**Implication for the user:** narrator note in the README - "for young or unusual specimens, say what they are AND what makes them recognisable" (e.g. "this is a baby Brachychiton, the seedling I grew from seed last year"). The notes field captures that context and improves both the LLM extraction and the VLM hint.

**Implication for the pipeline:** the `alternatives` field is more useful than I initially designed it for. When `label_returned` differs from the speaker's `genus`, that's a signal to flag the observation as `needs_review` regardless of confidence score. Apply to REQ-018 / T-09 when implementing the production locating stage.

**Production wiring:**
- `VLM_BASE_URL` defaults to `LLM_BASE_URL` (same server with `--mmproj` for the multimodal projector)
- `--burst` semantics carry over: REQ-005 calls for "3 frames around the timestamp, sharpest picked"; we do "first non-null bbox" which is structurally equivalent
- `placements.source` enum on the placements table (REQ-008) should also include the `match_level` from the VLM response, so the editor can show "found by common-name match" badges

**Artefacts:**
- Latest run: `experiments/E-02/outputs/20260511-220829/`
- Annotated frames: subfolder `annotated/`
- Raw VLM responses: one JSON per frame, captured verbatim
- Scores CSV with `match_level`, `alternatives`, `confidence`, `latency_s`

**Latency note:** 2-4s per VLM call on Gemma 4. With burst (3 frames each) that's ~6-12s per plant mention, or ~1-2 minutes total for a typical 20-mention video. Acceptable for the async pipeline (REQ-020). If we ever want faster, vLLM continuous batching is the v2 escape hatch we already journaled.

---

### 2026-05-11 - E-01 closed: Gemma 4 26B-A4B is the v1 default LLM

**Context:** A/B'd Gemma 4 26B-A4B vs Qwen3.5-35B-A3B on the demo walk + five synthetic test transcripts (counts/quantifiers, locations/moves, confidence/hedging, cultivars/self-correction, tricky-mixed). Identical prompt, schema, and chat-template-kwargs across runs. Both models served via llama.cpp with `--mmproj` for future multimodal use.

**Decision:** Gemma 4 26B-A4B is the v1 default. Qwen3.5 remains available as an alternative endpoint.

**Wins for Gemma:**
- **Location segmentation.** This is the clearest signal across the test set:
  - Test 03 (one move at the end): Gemma 2 segments, Qwen 9 (whisper-boundary hallucination)
  - Test 04 (no moves stated): Gemma 1 segment, Qwen 8
  - Test 05 (3 named locations): Gemma 4 segments named correctly, Qwen 10 with most unnamed
  - Demo walk (1 named, 2 unnamed moves): Gemma 3, Qwen 5 (including a zero-length tail)
  Qwen consistently treats every whisper segment as a potential location boundary; Gemma understands that whisper segmentation is unrelated to spoken movement.
- **Taxonomic accuracy.** Rosemary -> `Salvia rosmarinus` (the 2019 reclassification) in both Gemma occurrences; Qwen called rosemary `Salvia officinalis` (= sage) in test 01. Qwen got it right in test 02 - inconsistent. Gemma was consistent.
- **Per-plant timestamps.** Gemma localises within whisper segments (2.0, 5.0, 9.0, ...); Qwen pins to segment starts (0.0, 8.0, 16.0, ...). Gemma's per-plant ts is more useful for the downstream locating stage.
- **Confidence calibration on hedged counts.** "around ten daffodils" -> Gemma 0.70 (acknowledged the hedge); Qwen 0.85 (treated as confident even with hedging_text populated). Gemma propagates hedging into confidence per rubric.
- **Restraint on species claims.** Yew said as "yew trees" -> Gemma `Taxus` (genus); Qwen `Taxus baccata` (asserted species). Gemma claims only what was said.
- **Recall on demo walk.** Gemma caught "quince" -> *Cydonia*; Qwen missed it.

**Wins for Qwen:**
- **Self-correction surface area.** Test 04 has a back-and-forth "Apeldoorn / Negrita / actually Queen of Night" - Qwen emitted three mentions covering the speaker's full thought process; Gemma collapsed to two. Both reach the correct final state. Qwen's audit trail is richer; Gemma's is cleaner. Defensible either way.
- **Pelargonium common-name split.** Test 01 demo: Qwen separated "Chinese" into notes vs Gemma's run-on common_name. Minor.
- **Eryngium common name.** Test 05: Qwen put "miss willmotts ghost" in common_name; Gemma promoted it to cultivar (`'Miss Willmotts Ghost'`). Gemma's choice is technically wrong - it's a common name with cultivated provenance, not a cultivar designation. Mild loss for Gemma.

**Shared misses (both models):**
- "leukotrica" not normalised to *leucotricha*. Genus normalised correctly by both; species epithet less reliably.
- Both occasionally over-merge or under-merge multi-mention runs (lavender x2 in test 01 - Gemma split, Qwen merged).

**Verdict:**
Gemma's location-segmentation win is the most operationally meaningful. Wrong location data means every plant attached to it is wrong; wrong species in one observation is just one observation. Add in taxonomic accuracy (rosemary) and confidence calibration, and Gemma is the right default.

**Production wiring:** default `LLM_BASE_URL=http://127.0.0.1:8060/v1`, `LLM_MODEL=gemma-4-26b-a4b` in `.env.example`. Both servers can run multimodal via `--mmproj`, so the same endpoint will also serve VLM bbox calls (E-02).

**Artefacts:** five comparison markdown files in `experiments/E-01/comparisons/` document each test side-by-side; raw runs in `experiments/E-01/outputs/<timestamp>/`.

**Prompt change applied + verified (2026-05-11):** added the cultivar-vs-common-name distinction (nursery designation vs folk attribution). Re-ran test 04 on Gemma. Cultivar leak fixed - `Tulipa queen of night 'Queen of Night'` -> `Tulipa 'Queen of Night'` with species correctly null. The "Miss Willmott's Ghost" miss in test 05 should also clear on next re-run; not retested because the fix mechanism is the same prompt clause.

---

### 2026-05-11 - Use model's botanical training data to normalise phonetic misspellings

**Context:** E-01 first runs showed Whisper transcribed Latin names phonetically ("brachycyton", "syningia") and the LLM kept those spellings in the structured output.

**Decision:** the LLM extraction prompt explicitly instructs the model to normalise phonetic misspellings to canonical botanical spellings from its training data. No external taxonomy lookup in v1.

**Why:** the LLM already has plant nomenclature in its training set. Cheap to invoke. A taxonomic-database call (GBIF / IPNI) is a real validator but adds latency, dependency, and another failure point.

**Tradeoffs:** still trusts the LLM not to hallucinate plausible-sounding names. We accept this for v1 because:
- The user reviews low-confidence observations anyway (needs-review queue)
- A real validator is a v2 path, recorded as future work

---

### 2026-05-11 - Defer taxonomic-database validation to v2

**Context:** prompt-level normalisation handles common Whisper misspellings but cannot catch a confidently-hallucinated plausible-sounding name.

**Decision:** v1 trusts the LLM's botanical knowledge. v2 adds a validation pass against an external taxonomic source (GBIF, IPNI, or Plants of the World checklist) that rejects names not in the reference set.

**Why deferred:** real implementation needs: a source choice (each has tradeoffs), a fetch/cache strategy for an offline-friendly local mirror, and matching tolerance (fuzzy or exact). Not v1-critical because the needs-review queue surfaces low-confidence observations for human inspection anyway.

**Revisit when:** users report repeated species-name hallucinations, or biodiversity calculations are visibly off due to invented species.

**Note (2026-05-11):** the validator must accept synonyms and varieties, not just accepted-species names. Some apparently-unusual binomials (e.g. `Brachychiton australis`) are real names that a strict accepted-name-only filter would reject. GBIF/IPNI/Plants of the World checklists handle synonyms; a hand-rolled list would not.

---

### 2026-05-11 - Vague quantifiers map to null count, not a guess

**Context:** when refining the count rules, considered mapping "some" / "a few" / "lots" to a sensible default (e.g. 2 or 3).

**Decision:** vague quantifiers emit `count: null`, with the spoken phrase preserved in `hedging_text`. The pipeline does not fabricate numbers. "A juniper" is treated as 1 (explicit determiner = quantifier).

**Why:** counts feed biodiversity indices via Shannon weighting. A guess of "3" for "a few" would silently distort diversity calculations. `null` is honest; the editor lets the user fix it later when they actually want a number.

**Tradeoffs:** more "needs review" / count-null observations in the editor. Acceptable - the alternative is invented data.

---

### 2026-05-11 - Repeated mentions are presence-refresh, not new observations

**Context:** in Add-or-Update mode, re-walking the same area would create duplicate observation rows for plants already in inventory.

**Decision:** when a mention matches an existing `(plant, location)` and either has no quantifier or the same count, no new `plant_observations` row is inserted. The mention is processed for its side effect on `plant_presence.last_seen` (and notes, if spoken). Only new species, new locations for known species, and count changes produce new rows.

**Why:** keeps the observation history clean. Says-what-you-see ergonomics without redundant data. Notes can still attach (rare).

**Tradeoffs:** the LLM must emit `null` count when the speaker didn't say a number, rather than defaulting to 1. The pipeline interprets `null` per mode.

---

### 2026-05-11 - Mode names: Add or Update / Full Survey

**Context:** original names were `incremental` / `full`. Technical-sounding, ambiguous about behaviour.

**Decision:** renamed to `add_or_update` (default) and `full_survey`. UI labels are "Add or Update" and "Full Survey".

**Why:** the names describe what the mode does, not how it does it. New users see the difference immediately.

---

### 2026-05-11 - Compile is a third pipeline, not a render mode

**Context:** user wanted a way to stitch multiple walks into one final video. First instinct was a "compilation render" job that draws labels with shifted timestamps across concatenated source videos.

**Decision:** keep render single-video. Add a third pipeline `compile` that concatenates **already-rendered** mp4s using ffmpeg's concat demuxer with `-c copy`. Lossless, near-instantaneous, no label redraw.

**Why:** the rendered videos already contain the correctly-positioned labels in pixels. There's no need to reshift timestamps or recompose. Concat at the container level is one ffmpeg command.

**Tradeoffs:** all input renders must share codec/resolution/framerate. In practice they do (same pipeline, same settings). If they don't, the compile fails fast with a clear error.

---

### 2026-05-11 - `render_labels` table over JSON snapshot

**Context:** needed a way to make historical renders fully describable in SQL even after inventory edits change plant names.

**Decision:** normalised `render_labels` table, one row per drawn label per render. Stores frozen bbox + display_name + common_name + location_name.

**Rejected alternative:** JSON blob on `renders` row.

**Why:** the rest of the schema is properly normalised; the snapshot should be too. Queryable in SQL ("which renders mentioned Lavandula?"), FK-friendly, no ad-hoc JSON parsing in app code. Storage cost is trivial (a few KB per render).

---

### 2026-05-11 - Two pipelines: ingest+label and render, both async

**Context:** originally one pipeline (ingest -> render). User asked if there should be a pause before render so the web UI could refine data first.

**Decision:** split into two pipelines. Ingest produces data and stops at `done`. Render is user-triggered, reads current DB state, produces the mp4. Multiple renders per run are allowed.

**Why:** rendering is the expensive stage and the visible output. User refines data between ingest and render. Re-rendering is also useful when overlay options change. No need for an awkward "pause" state - separate pipelines model this naturally.

---

### 2026-05-11 - User updates are synchronous, not jobs

**Context:** considered making editor edits go through the job queue for consistency.

**Decision:** editor POSTs are direct DB writes with synchronous `recompute_inventory` before returning. Not in `jobs` table.

**Why:** edits are interactive - users expect immediate feedback. A queue adds latency for no real benefit. Recomputes are cheap (sub-second for small gardens).

---

### 2026-05-11 - Non-blocking pipeline with attention counters

**Context:** had a blocking `awaiting_verification` stage where the worker paused for the user to rename locations.

**Decision:** ingest runs straight through with no pauses. Unnamed segments and low-confidence observations surface as counters on the dashboard and CTAs on the job detail page. Render warns if attention items exist but doesn't block.

**Why:** matches the user's "I want to walk away" workflow. The blocking design forced users to be at their browser the moment ingest completed. Counters preserve discoverability without gating.

---

### 2026-05-11 - Genus/species/cultivar triple, not a single Latin name string

**Context:** originally `plants.latin_name TEXT UNIQUE`.

**Decision:** split into `genus NOT NULL`, `species NULL`, `cultivar NULL`. UNIQUE on the triple. Derived `display_name` follows botanical convention (`Genus species 'Cultivar'`, `Genus sp.` when species unknown).

**Why:** users speak at three different specificity levels ("red tulip" / "Tulipa gesneriana" / "Tulipa 'Queen of Night'"). Biodiversity should group by species; the dashboard should show cultivars. A flat string can't represent the hierarchy or merge cleanly when users later identify a cultivar.

---

### 2026-05-11 - Location names from speech, exact normalised match, no fuzzy logic

**Context:** considered a suggested list + fuzzy matching for spoken location names.

**Decision:** strip suggested list entirely. LLM returns the name as spoken (or null). Pipeline normalises (trim, lowercase, strip articles) and matches on `normalised_name`. No match -> new row. User merges duplicates in the editor with the same flow as plant merges.

**Why:** suggested lists assume the same vocabulary across users (open-source goal makes this wrong). Fuzzy matching introduces failure modes (false merges) for marginal gain. Exact match is predictable; merge flow already exists.

---

### 2026-05-11 - Spec-driven development for this project

**Context:** new project, eventually open-source, user asked for spec-driven approach.

**Decision:** three spec docs (`requirements.md`, `design.md`, `tasks.md`) approved before any code. Every code change cites a REQ-###. Spec drift requires updating the spec first.

**Why:** open-source projects benefit from the explicit contract. Reduces "what does this codebase actually do?" friction for new contributors.

---

### 2026-05-11 - No GPS

**Context:** user asked if phone GPS would help with location tagging.

**Decision:** no GPS in v1. Recorded as a non-goal in REQ-15.

**Why:** phone GPS is too imprecise for sub-30 m garden zones, unreliable indoors (greenhouse, garden room), and would leak the user's home location into the DB. Spoken cues + manual rename are more accurate at this scale.

**Revisit if:** multi-site mode (allotment + home) or citizen-science use case arrives.

---

## 2. Challenges

### bonsai-collection

_None yet - the app is spec-only._

### garden-inventory

### 2026-05-18 - Zone pages showed 0 families: the zone-page query never selected `family`

T-52 made the zone page header show a families count, but every zone page
showed `0 families` despite the plants having families in the DB. Cause: the
zone page uses `_location_rows` in `locations_plants.py`, a different query
from the dashboard's `_inventory_rows`. `_location_rows` never selected
`p.family` - before T-52 the zone page did not show families, so it never
needed the column. `zone_counts` read `o["family"]` off a dict where the key
was absent and counted zero. Fix: add `p.family` to the `_location_rows`
SELECT and row dict. Lesson: when a display helper gains a new field, every
query that feeds it must be checked - not just the one you are looking at.

### 2026-05-17 - Resolver silently dropped a pure-deictic mention

The user found run 10 had "missed" two plants the speaker pointed at: "two of whatever those things are". The transcript and parse were fine - parse emitted a mention (m159, `count=2`, `contains_identity_claim=false`). But no `plant_observations` row existed for it: the two plants vanished from the inventory entirely.

Cause: parse tagged m159 `is_deictic=true, attach_to_previous=true` (the phrase opens with "two of ...", matching the deictic count-statement surface pattern). The resolver's pure-deictic block (`resolve.py`, the `is_deictic and attach_to_previous and not any_form_populated and not contains_identity_claim` branch) set `status=needs_id` and returned with `candidates: []` - an **empty** candidate list. `write_inventory` builds one observation per mention via `JOIN candidates c ON c.mention_id = m.id AND c.ordinal = 1`; with no candidate row, the JOIN matched nothing and the mention produced no observation. The sighting and its spoken count of 2 were lost with no error and no warning.

The run-9 mention "something that I don't know what that is" survived only because parse tagged it `attach_to_previous=false` - it skipped the deictic block, took the PlantNet-only path, got real candidates, and became an observation. So the silent drop was specifically the combination of the `attach_to_previous` flag and the empty return.

Fix: the deictic block now emits **one rank-1 candidate** with a null identity (genus/species/cultivar all NULL) and `status=needs_id`, instead of returning `[]`. `write_inventory`'s JOIN then builds a `needs_id` observation; the mention's `count` is carried by `write_inventory` from `mentions.count`, so the count survives. The observation lands in the unknown queue for the user to identify.

This is a resolver-side fix only. Whether parse *should* tag "N of whatever those things are" as `attach_to_previous` at all is a separate parse-prompt question; the fix is a single rule change, hand-checked against the next ingest's parse output (no eval harness planned). Open finding, not yet decided: run 9's "something I don't know what that is" resolved to a confident PlantNet ID (`Ficus pumila`) despite the speaker explicitly disclaiming it - arguably a speaker-disclaimed plant should stay `needs_id` rather than auto-confirm on PlantNet alone. That is a resolver-policy call, logged here, deferred.

Lesson: a stage that "skips" an item must still emit the row the next stage joins on. An empty return from one stage becomes a silent data loss two stages later when the consumer is an inner JOIN. The skip should produce a placeholder row (here, a null-identity `needs_id` candidate), not nothing.

### 2026-05-17 - Ctrl-C left the terminal stuck: to_thread is not cancellable

A regression from the "run the ingest in a thread" fix earlier the same day. After that change, Ctrl-C on `garden serve` left the terminal unusable - no shell prompt, could not type. The process showed as `STAT Sl+` - still the foreground process group, i.e. alive and holding the terminal, not exited.

Cause: the first threaded design used `await asyncio.to_thread(process_next_job, ...)` once per poll cycle. `asyncio.to_thread` runs work on the default thread-pool executor, and **a running executor thread cannot be cancelled**. On shutdown the lifespan does `task.cancel()` then `await task`; the cancellation reaches the awaiting coroutine, but the underlying thread keeps running and `await task` blocks until it finishes. Worse, at interpreter exit Python joins all executor threads - a stuck thread blocks the process from exiting at all, past the point where SIGINT is even handled. The user confirmed it hung even when no ingest was running, so it was not "waiting for the ingest" - it was the executor-thread join.

Fix: a long-lived worker does not belong in `to_thread` (which is for one-off offloads). The worker now runs on a **dedicated daemon thread** (`run_worker`) with a `threading.Event` stop flag checked between jobs. Shutdown sets the event; an idle worker exits within one poll interval, an in-progress ingest finishes its current job then exits (the user chose "wait for the ingest to finish" - the pipeline is not interruptible mid-stage). The thread is a **daemon**, so even a genuinely wedged worker cannot block interpreter exit - the process can always terminate. The lifespan also prints a "shutting down - stopping the worker" line so the wait is not silent.

Lesson: `asyncio.to_thread` is for short offloads, not a forever-loop. A background loop that must be stoppable belongs on its own thread with an explicit stop `Event`, and should be a daemon so it can never wedge process exit.

### 2026-05-17 - The app froze during every ingest: the pipeline ran in the web event loop

The user reported the web app "shut down" whenever an ingest ran, and "came back up" when the ingest finished. The first guess was a crash, but the evidence ruled that out: `garden serve`'s parent is a plain terminal (nothing would restart it), `uvicorn.run` has no `reload`, and `process_job` wraps the pipeline in `except Exception` (so a normal exception cannot kill the process). A process that is alive, unresponsive during an ingest, and responsive after is not crashing - it is **frozen**.

Root cause: `garden serve` runs the background worker in-process (by design - one process, the Spark cannot parallelise ingests anyway), and `worker_loop` called `process_next_job` -> `run_ingest` **synchronously inside the asyncio event loop**. `run_ingest` is minutes of blocking work (whisper transcription, LLM parse, VLM locate, PlantNet, LLM resolve). While it ran, the event loop could not service any HTTP request - every page hung until the ingest returned. A 2026-05-15 "always yield" tweak only yielded *between* jobs, not *within* a job's synchronous run.

Fix: `worker_loop` offloads each job via `asyncio.to_thread`, so the blocking pipeline runs on a worker thread and the event loop stays free. `process_next_job` opens its own DB connection (a SQLite connection must not cross threads); WAL mode (added the same day) lets the worker thread's writes and the request threads' reads proceed without blocking each other. Still one process, one `garden serve` command. The separate-worker-process option was considered and not taken - it is more robust against a hard crash (OOM, segfault) but the observed problem was a freeze, not a crash, and threading solves the freeze with far less change.

Lesson: a long synchronous call inside an async server's event loop freezes the whole server. Anything slow - subprocess, model inference, blocking HTTP - belongs in `to_thread` or a separate process, never inline in an `async` handler or an awaited task.

### 2026-05-17 - POWO locationTree is an unordered code set, not a parent chain

Building Geographical Span, the first version read `locationTree[-1]` per native distribution record, assuming the array ran leaf -> root so the last element was the TDWG Level-1 botanical continent. The first probe (`Eucalyptus caesia`) returned `["WAU_WA","WAU_AC","WAU","AUSTRALIA","AUSTRALASIA"]` - last element `AUSTRALASIA`, which looked right and confirmed the assumption.

It was wrong. The full backfill produced regions like `["MALESIA","LSI","PACIFIC","AUSTRALASIA","NFK_NI","SUL_OO"]` - a mix of levels, and only 9 of 48 plants got any region. Inspecting more records showed `locationTree` is an **unordered flat set** of every TDWG code the location belongs to at all four levels - `["ASIA_TROPICAL","JAW","JAW_OO","MALESIA"]` for one record, `["NWC_OO","NWC","SOUTHWESTERN_PACIFIC","PACIFIC"]` for the next. There is no positional meaning; `[-1]` is whichever code the JSON happened to list last.

Fix: the TDWG Level-1 regions are a fixed set of 9 named continents (`AUSTRALASIA`, `EUROPE`, `ASIA_TROPICAL`, ...). Intersect each `locationTree` with that set instead of indexing by position. Coverage rose to 33/48. The lesson - again - is that one confirming example is not validation: the Eucalyptus probe satisfied a wrong model by coincidence (its tree happened to end with the Level-1 code), exactly the E-13 metric trap from the previous session. Two latent bugs were also fixed here: `distribution` can be JSON null (POWO has the taxon, no range) - `get("distribution", {})` returns `None` not `{}` in that case; and a no-result POWO search must still be cached so a re-run does not re-query it.

### 2026-05-16 - Wrong-plant frames fixed: whisper -dtw needs -nfa or it is silently disabled

UI testing showed mention detail pages with frames that did not match the spoken plant - "wa peppermint" showing a grapevine. The cause: whisper.cpp's per-word timestamps **smear words across silences**. Audio-energy analysis of the greenhouse video confirmed it - the "and a wa peppermint" speech burst is at 308.4-311.3s (clear silence 306.4-308.4 before it), but whisper timestamped "and"/"a"/"wa" at 306.2-308.1s, *inside* the silence. The mention timestamp, taken from the phrase's first word, landed in the gap. Standard whisper word offsets are not frame-accurate.

The fix is whisper's own feature, **`-dtw` (dynamic time warping)**, which aligns each token to the audio. It took three wrong turns to get there - recorded so they are not repeated:

- **Wrong turn 1** - "whisper timestamps regressed." They had not; `pipeline/parse.py` alignment is byte-identical to E-10's.
- **Wrong turn 2** - "`-dtw` is inert on this build" (it returned `t_dtw: -1`). **Wrong conclusion.** `-dtw` was not inert - it was being *silently disabled*. Running whisper-cli without `-np` revealed the real message: `dtw_token_timestamps is not supported with flash_attn - disabling`. Flash attention is on by default (`-fa [true]`); `-dtw` is incompatible with it. The `--help` output listed `-fa`/`-nfa` and `-dtw` plainly - the incompatibility was missed by scanning for "the dtw flag" instead of reading the parameter list.
- **Wrong turn 3** - `-ml 1 -sow` as a substitute, and a 5-frame VLM burst in `locate` (restoring E-02's approach). Both were workarounds for a problem `-dtw` actually solves. Reverted.

The fix: run whisper with `-dtw <preset> -nfa` (the preset from the model filename, flash attention off). Verified on the full greenhouse video - the "and a wa peppermint" tokens now DTW-time to 308.68-311.32s, on the real speech burst; "peppermint" at 310.77s matches the plant verified on camera at ~310.8s. Same for grapevine/alocasia/ficus. With correct timestamps, `locate` needs no burst - a single frame at `video_ts_s` shows the plant, because the speaker keeps the camera on the plant while naming it.

**Follow-up - anchor to the plant word, not the phrase start.** After `-dtw` landed, UI testing found "um three collectress here" still showing the wrong plant. DTW timing was fine; the cause was `assign_ts_forward` taking the timestamp of the *first character of the spoken phrase* - which is the filler "um", ~3s before the plant word "collectress". Fix: `assign_ts_forward` now anchors to the plant word - the longest populated `forms` identifier slot - searched within the matched phrase span, falling back to phrase start when a mention has no identifier (4 of 65 mentions, deictic). On the real transcript: collectress 114.65 -> 117.54s (verified-correct conifer frame). One residual: "A she-oak just here" - the speaker pans to the plant *during* the phrase, so even the word "she-oak" (226.7s) is ~2s before the camera settles (~228.5s). No transcript-side fix moves a timestamp onto a frame that came after the word was spoken; the bbox-redraw flow (T-27a) is the manual fallback for that rare case.

**Lesson: when a tool's feature appears to do nothing, run it without the quiet flag and read the full output before concluding it is unsupported. `-np` (no-prints) hid the one line that explained everything.**

### 2026-05-16 - recompute_inventory duplicated count_conflicts on every run (idempotency bug)

Inspecting the real-run DB while investigating the counts showed 16 `count_conflicts` rows for 8 distinct conflicts - every conflict appeared twice. Cause: `recompute_inventory` clears `inventory_state` for the location before rebuilding it, but never cleared `count_conflicts`. The add_or_update branch re-files a conflict row whenever a second observation hits an occupied (location, plant) cell with a differing count - so every recompute appended another copy of every open conflict. T-10's idempotency requirement was tested only against `inventory_state`; the idempotence test had no differing-count scenario, so it never exercised `count_conflicts`.

Fix: at the start of each location's rebuild, `DELETE FROM count_conflicts WHERE location_id = ? AND resolved_at IS NULL` - the same clear-then-rebuild pattern `inventory_state` uses. Resolved conflicts (`resolved_at` set) are a real user-action record and are kept; only the open ones are rebuilt. Added two tests: three recomputes yield one conflict; a resolved conflict survives recompute while a fresh unresolved one is re-filed. The 8 duplicate rows in `data/garden.db` were cleared by one recompute.

### 2026-05-16 - T-23 listed presence/dormant but presence is not an observation field

T-23's task bullet said `POST /observations/{id}/edit` should edit "count, extraction_confidence, identification_confidence, presence/dormant, timestamp, notes". But presence is not a `plant_observations` column - it lives in `plant_presence`, keyed by `(plant_id, location_id)`, with sticky `is_dormant_tagged` / `is_archived_tagged` flags. An observation belongs to one mention at one timestamp; presence is a standing per-(plant, location) state. The two are different grains, and a per-observation edit handler genuinely cannot set a per-(plant, location) field without picking which pair to apply it to.

Resolution: T-23 edits only the observation's own columns - `count`, both confidences, `timestamp_s`, `notes`, plus delete. Presence/dormant is removed from T-23; `REQ-017` dropped from its reference list. Dormant tagging, if it is built at all, belongs with T-23b (archive), which already owns the sticky `plant_presence` flags. The user was unsure dormant is needed, so it stays unbuilt for now rather than being designed speculatively. tasks.md T-23 corrected.

### 2026-05-16 - End-to-end run: a VLM prominent-fallback box can send a clearly-named plant to review

The first full end-to-end ingest on real data (the 795 MB greenhouse video, 62 mentions, run 1 in `data/garden.db`) confirmed T-09b works - the journal's named strawberry false-positive (m11/m44) now auto-confirms because PlantNet on the crop scores `Rhipsalis` below the 0.5 disagreement floor. But it surfaced a separate issue. 13 of 62 observations went to `needs_review`; several are clearly-named plants whose image channel disagrees:

- m12 "A finger lime, Australian finger lime" - text `Citrus australasica` at 1.0; image `Fragaria` (strawberry) at 0.66 -> `needs_review`.

Tracing m12: the speaker said "finger lime"; the frame at that timestamp shows a large strawberry plant centre-frame (a slow pan; the finger lime is a small background pot). The VLM was given the hint "finger lime" but boxed the prominent strawberry. PlantNet on that crop correctly returned strawberry. The resolver saw a confident image disagreeing with confident text and routed to review per REQ-033 - which is correct given its inputs. Every stage did its job except the VLM box, which landed on the wrong plant.

The locate prompt explicitly handles this case: when it cannot match the named plant it boxes the most prominent one and sets `match_level='prominent'`. So a `prominent`-level box is the VLM saying "this is not your plant, it's just the biggest one." The open question: should the image-text disagreement rule (REQ-033) ignore a `prominent`-level placement, so a fallback box cannot demote a confident text resolution? Plausible, but not acted on - one run is too few cases to change a resolver rule. The data is now captured (`vlm_match_level`, see Decisions same date) so future runs can be measured. Other suspected cases in this run: m39, m47, m59, m62. Revisit when more cases have accumulated.

UI testing of the plant detail page surfaced that the notes column is always empty. Initially read as "notes are user-entered, nobody has typed any" - wrong. requirements.md line 75 specifies a notes slot that "captures anything else said about the plant that isn't name/count/location cue" with worked examples ("the ones by the path are looking ragged", "needs splitting"), and line 59 lists `notes` as a per-mention parse field. The intent was always that the LLM extracts descriptive speech into `notes` while a gardener narrates.

But the promoted parse prompt (`pipeline/prompts/parse.md`) emits only `forms`, `count`, `hedging_text`, `reference` - never `notes`. `models.py`'s parse schema has no notes field, and `garden_inventory/stages/parse.py:135` explicitly persists `notes=NULL` with a comment "the prompt does not emit it". So every descriptive thing the speaker says about a plant - condition, history, placement - is dropped at parse time. This is the same shape as the PlantNet-store regression: the spec called for something the promoted code does not do. Tracked as tasks.md T-17-class work (a parse-prompt + schema + persistence change); flagged here because it is a dropped requirement, not a feature request, and because touching the parse prompt is high-risk (see lesson "layered prompt rules average, they don't prioritise") - it needs the T-41 eval harness to confirm plant-name extraction is not perturbed.

### 2026-05-15 - A family-rank Wikipedia candidate outranked a more specific genus-rank image candidate

Eval of the DB-as-source-of-truth fix against `ground_truth.md` scored 23/25 genus. One of the two misses, traced in full: the mention "I'm not sure what that is, some kind of succulent" (truth: `Rhipsalis`). PlantNet identified it correctly - both candidates it returned were `Rhipsalis` (teres, baccifera) - but at scores of 0.039, far below `PLANTNET_FLOOR`; the frame was a poor shot. The resolver's rank-1 candidate was instead `Cactaceae sp.` at score 0.75, with `channel_evidence: {"wikipedia_p225": 1.0}` - a single Wikidata P225 (taxon name) hit on a Wikipedia page reached from the vague word "succulent". The two correct `Rhipsalis` candidates sat at ordinal 2 and 3.

So a **family-rank** identity, from one text-channel hit on a hedged common-name phrase, outscored a **genus-rank** identity that had independent image support. The reconsider LLM ran and correctly declined to commit (`keep_null` - "Wikipedia provides a family but not a specific genus"), and the observation correctly landed in `needs_review` with all three candidates preserved, so the user is not shown a wrong answer silently. But the *ranking* is backwards in usefulness: the vaguer answer is on top.

This is not the regression that was just fixed (the image slot now works - PlantNet's evidence is in the candidate list, which is how this was even diagnosable). It is a separate, pre-existing resolver-scoring issue: STATUS.md line 103 already states "garden context never promotes a candidate above the speaker's specificity ceiling", but that specificity principle is applied only to the garden-context slot, not to a Wikipedia family hit. A family-rank candidate should not be able to outrank a genus-rank one that has image support; and one Wikipedia P225 hit derived from a hedged common-name phrase should not weight as 1.0. Deferred to T-41 (resolver eval regression in CI): changing resolver weights without the eval harness running across all of ground truth would be tuning blind - one mention is not enough signal. Recorded as a T-41 acceptance criterion and on STATUS.md's channel-weights open question.

### 2026-05-15 - The image slot never reached the resolver: validate and resolve used different PlantNet stores

**Problem:** A real ingest of a 150s greenhouse clip produced 26 observations, all `auto_confirm` or one `needs_review` - and zero of them carried any PlantNet evidence. The image identification slot had never contributed to a single observation in any run. A fidelity audit traced it: the `validate` stage writes PlantNet results to the `plantnet_candidates` DB table, but `pipeline/resolve.py` reads PlantNet evidence from an `e03_dir` - a file directory (`scores.csv` + `frames/`) left over from experiment E-03. The orchestrator calls `resolve_and_persist(...)` without the `e03_dir` argument, so it defaults to `None`, so `find_frame_for_mention`/`plantnet_top_k` return nothing, so `plantnet = []` for every mention.

This silently disabled four things design.md 5.5 specifies as load-bearing: the PlantNet candidate channel, the reconsider trigger `plantnet_strong_and_coherent`, the image-text disagreement guard (the rule that forces a review when PlantNet contradicts the text - "the only signal that does not flow through the LLM's parse decision"), and convergent-evidence anchor strengthening in discourse. It also meant a pure "I don't know" mention (`contains_identity_claim=false`) - the exact case the `needs_id` queue exists for - produced no observation at all, because its image-primary path built candidates from an empty PlantNet list.

The experiments never hit this: `pipeline/resolve.py` was run directly with `--e03 <dir>` pointing at real E-03 output. The app layer was specced to wrap `pipeline/` and persist to the DB, but the resolve wrapper was built without checking that `pipeline/resolve.py` actually reads PlantNet from the DB rather than from experiment-era files. design.md 5.4/5.5 always said the right thing ("the resolver reads validate-stage outputs: PlantNet candidates + cached GBIF/Wikipedia"); the code diverged from the spec.

**Fix:** the resolve stage wrapper reads `plantnet_candidates` from the DB (joined on `mention_id`) and attaches a per-mention `plantnet_candidates` list to each mention dict. `pipeline/resolve.py` uses that DB-supplied list when present, and falls back to the `e03_dir` file lookup only when it is not - so the experiment harness path is untouched and the app path is fully DB-driven. The audit also found three related dead-plumbing gaps fixed in the same pass: validate now persists `plantnet_candidates.raw_response` (the full PlantNet payload, a schema column that was left NULL); `write_inventory` back-fills `plantnet_candidates.observation_id`; and the GBIF/Wikipedia lookups read and write the `lookup_cache` table instead of an in-process dict, so the cross-run cache the design specifies actually works. (The audit's fourth item, the NULL `thumbnail_url` column, turned out not to be a gap - that column was specced on a wrong assumption and was dropped instead; see Reversed decisions.)

### 2026-05-15 - A pre-stage failure left the job queued and the worker spun

**Problem:** T-18's cancel test queued an ingest job for a missing video file. The web app then hung - no response to any request. `run_ingest` hashes the video, inserts the `videos` row, and creates the `runs` row *before* the per-stage `try/except`. A missing file raises `FileNotFoundError` at the hash step, before the `try`, so the `except` that marks the job `failed` never runs. The job stayed `queued`; the worker re-picked it every iteration, failed again, and - because `worker_loop` only `await`s when no job ran - spun synchronously with no yield, starving the event loop so no HTTP request could be served.

**Fix (two parts):** (1) wrap the pre-stage setup (hash, `videos` row, `_ensure_run`) in its own `try/except` in `run_ingest` that marks the job `failed` with `error='setup: ...'` and re-raises - a setup failure has no run to roll back, but the job must still leave the `queued` state. (2) `worker_loop` now `await asyncio.sleep(0)` even after running a job, not only when idle, so the loop always yields a turn to the event loop. Either fix alone stops the hang; together they remove both the trigger and the structural fragility.

### 2026-05-15 - recompute_inventory ran before the run was marked live

**Problem:** the orchestrator's write_inventory stage called `recompute_inventory` and *then* set `runs.status='live'`. But `recompute_inventory` rebuilds `inventory_state` from `_live_runs_touching`, which selects only `status='live'` runs. At recompute time the run was still `in_progress`, so the just-written observations were invisible and `inventory_state` came out empty.

**Fix:** set `runs.status='live'` *before* the recompute call. Caught by the T-12 end-to-end test asserting `inventory_state` row count. A reminder that the materialised-state recompute has an ordering dependency on run status - the run must be live before its observations count.

### 2026-05-12 - LLM substitutes wrong-but-real Latin genus on noisy phonetics

**Problem:** speaker said "calitrus", meaning *Callitris* (Australian cypress-pine). Original E-01 LLM extraction returned *Callistemon* (bottlebrush) - a different Australian genus, also real, phonetically nearby but not what the speaker grows. GBIF validation accepts *Callistemon* as a real plant, so the bug is invisible to taxonomic existence checks. Same class: "Wallabia nobilis" (animal genus) for *Wollemia nobilis*; "Cariniana citriodora" for *Corymbia citriodora*; "Calathea" for *Callitris* (E-06).

**Cause:** the LLM normalises phonetically without context. With multiple plausible real candidates it picks the most familiar one in its training set, not the right one for this garden.

**Fix in E-07:**
- Extraction prompt includes nearby *resolved* mentions + side context (geographic hints) + PlantNet candidates (family-level signal).
- Reconsider trigger fires on family-level disagreement between LLM's chosen genus and PlantNet top-1.

**Real fix in production:** once the user has built up a `plants` table, prime the LLM with "this user grows: Callitris, Brachychiton, ...". Tracked as a v2 enhancement; v1 relies on the editor's needs-review queue.

---

### 2026-05-12 - Whisper word-level tokens fragment Latin names; use segments

**Problem:** whisper.cpp's `-ojf` (output-json-full) splits unusual / Latin words into syllable-level tokens ("Plat", "y", "car", "ium", "b", "if", "ur", "cat", "um" for *Platycerium bifurcatum*). The original `render_transcript_for_prompt` joined word-level tokens; the LLM saw garbled text.

**Fix:** E-05's parse.py uses segment-level `text` (whole words preserved) for the LLM prompt. Word-level tokens reserved for downstream timestamp alignment only.

**Implication for production:** REQ-002 consumer must use segment-level text for any LLM call. Document in design.md.

---

### 2026-05-12 - Whisper repetition loops on greenhouse video

**Problem:** transcribing a 5-minute greenhouse walk-through, whisper.cpp emitted repeated/looped segments where the speaker paused or repeated phrasings ("this is another podocarpus" x4, "the scot's pine in the background" x3, plus a zero-length segment). The LLM faithfully extracted one mention per spoken occurrence, so the doubled audio produced doubled `plant_observations` candidates - five Podocarpus, five Pinus scotica, etc.

**Cause:** whisper-cli without `-nc`/`--no-context` carries each segment's text into the next segment's prompt, which seeds a loop when the model is uncertain (pause, off-mic, similar-sounding repeated phrasing). Documented behaviour in whisper.cpp.

**Fix (whisper side):** pass `-nc` to whisper-cli in `E-01/run.py`'s transcribe function. Breaks the prompt-context feedback that feeds the loop.

**Fix (defensive side):** added a dedup pass after `assign_ts` in `E-01/run.py`. Mentions with the same `(genus, species, cultivar)` within `DEDUP_S=2.0s` collapse to the first occurrence. Also collapses LLM over-emission (e.g. the LLM emitting the same Fragaria mention twice with the same recovered ts).

**Implication for production:**
- REQ-002 (transcription) should specify `-nc` for whisper-cli, or whichever flag the chosen engine exposes.
- The dedup pass belongs in `ingest.py` between LLM extraction and inventory recompute. Same logic, same threshold to start; tune if real data shows loss of legitimate adjacent mentions (e.g. "two yews here and one over there").
- Journal entry "Whisper repetition loops" cross-links to REQ-002 + REQ-006.

**Limitation of the fix:** the LLM phonetic-spelling errors on the same run (`Pinus scotica` for Scots pine = *Pinus sylvestris*, `Cariniana citriodora` for *Corymbia citriodora*, `Xeremophila nobilis` for *Wollemia nobilis*, `Citrus yunnanensis` for *Citrus junos* yuzu) are a separate issue tracked under the v2 taxonomic-validator decision. Not fixed by dedup or by `-nc`.

---

### 2026-05-11 - E-01 run 1: Gemma 4 routes content to `reasoning_content`

**Problem:** first E-01 run produced an empty `content` field after 148 s of LLM time. JSON parse failed.

**Cause:** Gemma 4 26B-A4B is reasoning-tuned. llama-server's response put the model's output into `choices[0].message.reasoning_content` and left `content` empty. Same failure mode improvz/docs/MODELS.md documents for Magidonia ("vLLM issue #30139 routes content into `reasoning_content` when `[THINK]` tokens aren't emitted").

**Fix in experiment script:** read `content` then fall back to `reasoning_content`. Also pass `chat_template_kwargs: {enable_thinking: false}` in the request payload for servers that honour it. Saved full response to `llm_full_response.json` for debugging.

**Implication for build:** the production LLM client must do the same fallback or, better, accept a server config that disables thinking globally. Add to design.md when we implement the LLM client.

---

### 2026-05-11 - E-01: phonetic species epithets not always normalised

**Problem:** Whisper transcribed "Sinningia leucotricha" as "syningia leukotrica". Gemma normalised the genus to `Sinningia` correctly but kept `leukotrica` as the species. Qwen made the same miss. The genus fix is reliable across both models; species epithets are less so.

**Cause:** species epithets are smaller, less familiar fragments than genus names. Genus + epithet pairs co-occur in training data but the epithet alone is rarer in canonical form.

**Mitigation in v1:** acceptable. The mention has confidence 0.85 (species stated) and the user will see it in the "needs review" view if they have time. PlantNet's response would also correct it on any unknown-plant fallback.

**Real fix:** v2 taxonomic validator (already on the roadmap). With a real database, "Sinningia leukotrica" wouldn't match - "Sinningia leucotricha" would. Synonym tolerance applies (per the lessons-learned note).

---

### 2026-05-11 - E-01: Qwen emitted a zero-length location segment

**Problem:** Qwen3.5 returned a final segment `start_s=55.14, end_s=55.14` (the end of the transcript), violating the "end > start" invariant. The alignment query `WHERE ts >= start AND ts < end` will never match such a segment - it's dead data.

**Fix:**
- Schema: `end_s` has `exclusiveMinimum: 0`, `start_s` has `minimum: 0` (catches some cases)
- Pydantic model raises on `end_s <= start_s` (the actual constraint, since JSON Schema can't cross-reference fields)
- Prompt: explicit rule "Never emit a zero-length segment. The last segment's `end_s` is the end of the transcript, not equal to its `start_s`."

**Future:** when the production locations.py runs, it should also reject and log these rather than crashing. Same fix pattern as the experiment.

---

### 2026-05-11 - E-01 run 2: false note attachment ("New Zealand Christmas tree")

**Problem:** the LLM attached the descriptor "that's a New Zealand Christmas tree" as a `notes` field on *Sinningia cardinalis*. The two are botanically unrelated - New Zealand Christmas tree is *Metrosideros excelsa*.

**Cause:** the LLM trusted speech proximity over taxonomic plausibility. It also kept phonetic transcription errors ("syningia" for *Sinningia*, "brachycyton" for *Brachychiton*) verbatim instead of normalising to canonical spellings.

**Fix in prompt:**
- Explicit instruction to normalise phonetic misspellings using the model's training data
- Explicit instruction to refuse to attach a note when the descriptor obviously refers to a different species
- Instruction to handle self-corrections ("no, that's X") by using the corrected value and noting the prior misidentification

**Future fix (deferred):** validate every emitted `(genus, species)` against an external taxonomic database (GBIF / IPNI / Plants of the World checklist). Reject names not found. Tracked as a v2 task.

---

## 3. Workarounds

### bonsai-collection

_None yet - the app is spec-only._

### garden-inventory

### 2026-05-15 - plantnet_queue needed a mention_id column

design.md gave `plantnet_queue` only an `observation_id` FK, assuming the queue is fed by editor bbox-redraws (which act on existing observations). But ingest-time PlantNet runs per mention, before any observation exists - so an ingest-time quota-overflow row had nothing to point at (`observation_id` was being inserted NULL with no way back to the mention). Added a nullable `mention_id` column to `plantnet_queue`, mirroring `plantnet_candidates` which already carries both. Ingest overflow sets `mention_id`; editor-redraw overflow sets `observation_id`. Edited `0001_initial.sql` directly (no live DB). Surfaced building T-08.

### 2026-05-15 - known_corrections uniqueness via index, not inline constraint

design.md section 3 specifies `UNIQUE (spoken_normalised, phonetic_code, chosen_genus, COALESCE(chosen_species,''), COALESCE(chosen_cultivar,''))` on `known_corrections`. SQLite rejects `COALESCE()` inside a table-level UNIQUE constraint ("expressions prohibited in PRIMARY KEY and UNIQUE constraints") but allows it in `CREATE UNIQUE INDEX`. The migration uses a unique index instead - same null-aware key, enforced identically. `plants` already used this pattern for its genus/species/cultivar triple. Not a behaviour change; noted so the design/code difference is not mistaken for drift.

---

## 4. Reversed decisions

### bonsai-collection

_None yet - the app is spec-only._

### garden-inventory

### 2026-05-17 - add_or_update sums counts across runs, not "latest run wins"

On 2026-05-16 `add_or_update` was set to "latest run wins": a later run's count for a `(plant, location)` pair *replaced* the earlier run's count, and `count_conflicts` was retired. The stated rationale was that re-recording the garden should give a fresh count and a re-ingested video should not double-count.

That was wrong for the most common real case. The user records the garden in **many short videos, each covering a different part of one zone** - four separate videos all of "the bonsai bench", each walking a different section. Every one is `add_or_update`. Under latest-run-wins, run 5's bench count *replaced* runs 2/3/4's bench counts instead of adding to them. A `Larix decidua` seen as 1 + 3 in one video and 3 in another showed an inventory count of **3**, not 7. The plant detail page listed all three observations (so the user saw the parts) while the inventory tile showed only the last run's total - a visible, confusing contradiction. The user confirmed every run was an additive partial survey; none was a re-survey.

Fixed: `add_or_update`'s cross-run rule is now **sum**, not replace - `recompute_inventory` adds each run's `(plant, location)` total to the running total. Within-run summing was already correct and is unchanged. `full_survey` still replaces and remains the path for genuinely re-surveying a zone.

Cost of the reversal: re-walking the *same* plants in `add_or_update` now double-counts them - the user must pick `full_survey` for a true re-survey. The old rule's one merit (re-ingesting an identical video does not double-count) is lost; that is the right trade - silently dropping real counts is worse than a re-ingest the user controls. A finer **per-zone** add/replace choice (rather than a whole-run mode) is the better long-term model and is a planned design task; this reversal is the immediate correctness fix.

Lesson: "latest run wins" quietly assumes every run re-surveys the same thing. When the actual workflow is many partial videos of one zone, "latest wins" is data loss. A mode that *discards* prior data needs the user to have explicitly asked for a replace - it must not be the silent default of the mode named "Add or Update".

### 2026-05-15 - Dropped plantnet_candidates.thumbnail_url - the review thumbnail is the user's video frame

`0001_initial.sql` and design.md gave `plantnet_candidates` a `thumbnail_url` column, and design 6's review-surface description listed "PlantNet thumbnails" as an evidence element. The assumption: show the user a picture of each PlantNet candidate so they can compare.

Two things make that wrong. PlantNet's `/identify` response carries no per-result image by default - you have to pass `include-related-images=true` to get one. And even then it is a stock reference photo of the *species* from PlantNet's library, not the user's plant. For the question the review tier actually asks - "is this ID of *this plant* right?" - the correct thumbnail is the frame from the user's own video at the mention's timestamp. That frame is already served by `GET /frames/{run_id}/{ts_ms}` (T-22) and the queue cards already use it.

So `thumbnail_url` was a column specced on a wrong assumption. Dropped it from `0001_initial.sql` and design.md's table def; design 6's "PlantNet thumbnails" wording changed to "a thumbnail of the frame from the user's own video". `raw_response` stays - the full PlantNet payload is genuinely useful for the read-only evidence panel. Surfaced during the DB-as-source-of-truth fix when a real run showed all 48 `thumbnail_url` values NULL and the fix briefly, wrongly, added the `include-related-images` API param to chase them.

### 2026-05-15 - Segments-to-name route is /segments, not /segments/unnamed

T-21's task bullet named the list route `GET /segments/unnamed`. But the base-template top nav (T-16) links `Segments` to `/segments`, and design.md section 6's route map had no segments route at all - so there was no canonical source, just two task docs that disagreed. Settled on `/segments`: there is only one segments view (the unnamed list *is* the page), the nav already points there, and `/unnamed` is redundant. tasks.md T-21 updated; the route map in design.md gains the `/segments` and `/segments/{id}/name` rows it was missing.

### 2026-05-15 - tasks.md T-08b/T-08c split resolve+discourse into two stages; they are one

After three spec-vs-code mismatches surfaced in T-02, T-05, T-06, a full audit reconciled `requirements.md` / `design.md` / `tasks.md` against the promoted `pipeline/` API surface. Most of the spec held up - all 26 tables + the `known_genera` view match the migration exactly, and design.md section 5.4a/5.5 correctly describe discourse as woven into the resolve walk. But tasks.md T-08b/T-08c described resolve and discourse as two separate sequential stages ("discourse half", "resolver half"). The promoted code has no such split: `pipeline/resolve.py` walks mentions in `ordinal` order with a single shared `DiscourseMemory` mutated by each `resolve_mention()` call. T-08b rewritten to add a pure `run()` entry point to `resolve.py` (it only exposed `resolve_mention()` + a click `main()`); T-08c rewritten as one stage that calls `run()` and persists both `candidates` and `discourse_clusters`.

The audit also fixed: design.md section 7 duplicated a stale `.env` block (the original source of the ghost `RECONSIDER_NULL_VISUAL_THRESHOLD` / `RECONSIDER_TIER2_PLANTNET_FLOOR` names, and `WHISPER_MODEL=base.en`) - replaced with a pointer to `.env.example` as the single source. Three stale `faster-whisper` references (requirements.md REQ-002, tasks.md T-01 dep list, design.md 5.1) that the T-05 reversal missed.

Follow-up during T-06: the `location_events` table itself did not match the parse-stage `LocationEvent` - column `spoken_phrase` vs the model's `spoken_text`, and no columns for the model's `hedging_text` or aligned timestamp. The audit had checked table/column *lists* against design.md, but design.md's own `location_events` block was wrong, so the migration inherited the error. Fixed `migrations/0001_initial.sql` directly (no live DB exists - only fresh test DBs - so a 0002 rename-migration would be noise): renamed to `spoken_text`, added `hedging_text` and `video_ts_s`. The table now mirrors the parse model, consistent with how `mentions` stores both. Lesson: auditing a spec against a migration only catches code-vs-spec drift, not spec-vs-spec drift - the migration was faithfully built from a design doc that was itself wrong.

Root cause: the 2026-05-14 spec rewrite described an intended app layer without grepping the promoted code for exact identifiers (env var names, function signatures, stage boundaries). The architecture-level content was sound; the interface-level claims drifted. See lessons learned 2026-05-15.

T-05 and REQ-016 specified a `faster-whisper` Python wrapper with `WHISPER_MODEL` default `base.en`. But the experiments (E-01 onward) ran on whisper.cpp's `whisper-cli`, and `pipeline/transcribe/run.py` is the transcriber that was actually proven on the greenhouse video - including the `-mc 0` fix for whisper repetition loops (challenge entry 2026-05-12). The faster-whisper line in REQ-016/pyproject.toml predated that and was never reconciled.

Building two transcribers would duplicate the job and re-expose the repetition-loop risk on an untuned path. Decision: the app-layer `stages/transcribe.py` wraps `pipeline.transcribe.run.transcribe()`. faster-whisper dropped from `pyproject.toml`. `WHISPER_MODEL` default becomes the GGML filename `ggml-large-v3-turbo.bin`; `WHISPER_CLI` and `WHISPER_MODEL_DIR` added to REQ-016. Consistent with the standing rule: wrap `pipeline/`, keep what the experiments proved, do not reimplement.

### 2026-05-15 - 5 resolver env knobs -> 3; reconsider gates are code-only

REQ-016 and `.env.example` listed 5 resolver env vars: 3 score thresholds plus `RECONSIDER_NULL_VISUAL_THRESHOLD` (0.75) and `RECONSIDER_TIER2_PLANTNET_FLOOR` (0.03). Reviewing the promoted `pipeline/resolve.py` while building the config loader (T-02): the 3 score thresholds match exactly, but the two reconsider names match nothing in the code. The actual reconsider gating is three constants - `RECONSIDER_SKIP_CONFIDENCE` (0.75), `RECONSIDER_LOW_CONFIDENCE` (0.5), `RECONSIDER_PLANTNET_STRONG` (0.6) - and `PLANTNET_FLOOR` (0.3) is a fourth tunable the spec omitted entirely. The invented names look like leftovers from an E-07/E-08 design that the E-12 promotion superseded.

Decision: only the 3 score thresholds become env vars (they control queue routing, an operator-facing choice). The reconsider gates and `PLANTNET_FLOOR` stay as code constants - they were tuned against ground truth and exposing them invites misconfiguration with no operational benefit. REQ-016 and `.env.example` corrected accordingly.

### 2026-05-13 - `level` enum on mentions -> additive `forms` slots

E-08's mutually-exclusive `level` enum (cultivar | binomial | single_taxon_token | common_name | unknown | count_deictic) prevented the parse step from recording multiple linguistic forms in a single mention. Replaced with additive `forms` object in E-09. Drove a small cascade of downstream changes: `count_deictic` becomes `reference.is_deictic`, `level=unknown` becomes `contains_identity_claim=false`, the post-parse doubt-splitter is dropped.

---

### 2026-05-13 - "PlantNet floor at 0.1" -> 0.3 -> per-slot scoring

Originally PlantNet candidates below score 0.1 were filtered out of the LLM's input. ChatGPT review flagged that 0.1 is noise on cluttered garden frames - raised to 0.3 in E-08. In E-12 PlantNet became its own evidence slot with score contribution = the raw PlantNet score; the floor only filters inputs to the LLM, not scoring weight in the candidate aggregator.

---

### 2026-05-13 - assign_ts via word-level stream -> via segment-level indexed transcript

Word-level whisper output fragments Latin names into BPE tokens, defeating substring search. Replaced with forward-cursor search over segment-level text the LLM read. Discovered when ~20% of mentions had visibly wrong PlantNet candidates due to wrong frames - the misalignment had been latent for weeks.

---

### 2026-05-11 - Suggested list of locations -> dropped

**Was:** ingest had a hard-coded list of suggested zone names (garden room, kitchen, front garden, greenhouse, back bonsai bench). Used for fuzzy matching of spoken names and dropdown defaults in the rename UI.

**Now:** no suggested list. LLM extracts whatever the speaker said. Pipeline matches by exact normalised string. Editor autocomplete suggests existing `locations` rows only.

**Why reversed:** user pointed out that they would speak the names anyway during the video, so the suggested list was redundant. Open-source goal makes assumed vocabulary wrong - other users have other zones.

---

### 2026-05-11 - Awaiting-verification blocking stage -> dropped

**Was:** worker transitioned ingest job to `awaiting_verification` after location detection. Job paused until user submitted a rename form.

**Now:** ingest runs straight through. Unnamed segments get placeholder labels (`Location N @ MM:SS`) and surface as a dashboard counter. User names them whenever they want, no gating.

**Why reversed:** user wanted async "walk away" semantics. The blocking design also meant the worker sat idle - no parallel benefit.

---

### 2026-05-11 - Render at end of ingest -> separate user-triggered pipeline

**Was:** ingest pipeline included a `rendering` stage. Mp4 always produced at the end.

**Now:** ingest produces inventory data only. Render is a separate `job_type='render'` pipeline, user-triggered with chosen options, reads current DB state.

**Why reversed:** render is the expensive stage and users want to refine data first. Auto-render wastes compute and produces a video with placeholder labels users haven't fixed yet.

---

### 2026-05-11 - `incremental` / `full` mode names -> `add_or_update` / `full_survey`

**Was:** mode values were `incremental` and `full`. Used internally in schema, CLI, and UI.

**Now:** `add_or_update` (default) and `full_survey`. UI labels capitalised ("Add or Update", "Full Survey").

**Why reversed:** "incremental" and "full" describe behaviour in technical terms, not in user terms. Add/update vs survey is what gardeners actually do.

---

### 2026-05-11 - Re-walks insert duplicate rows -> presence-refresh only

**Was:** every plant mention in an Add-or-Update re-walk would insert a new `plant_observations` row, even when nothing changed.

**Now:** mentions matching an existing `(plant, location)` with same/no count update `last_seen` only - no new row. New rows only for new species, new (plant, location) pairs, or count changes.

**Why reversed:** user noted that repeating the same yews shouldn't pollute the history. The cleaner behaviour is what users expect; the original was a leak of implementation into observed data.

---

### 2026-05-11 - JSON snapshot blob on `renders` -> normalised `render_labels` table

**Was:** considered `renders.render_snapshot TEXT` holding a JSON list of labels frozen at render time.

**Now:** `render_labels` table, one row per drawn label, normalised with FK back to observation.

**Why reversed:** user pushback on JSON-in-TEXT. Normalised is queryable, FK-friendly, consistent with the rest of the schema. JSON would have been a convenience shortcut, not the right answer.

---

## 5. Lessons learned

### bonsai-collection

_None yet - the app is spec-only._

### garden-inventory

### 2026-06-04 - POWO rate-limits a rapid sequential backfill; the cache write and the plants write are separate steps

Backfilling `genus_species_count` (REQ-062) over 206 genera in one tight
`enrich_all` loop, common genera (Acer, Abies, Allium) came back NULL even
though each resolved fine when queried alone afterwards. POWO was dropping
connections under the rapid back-to-back load; those transient failures
correctly return None and (by design) do not cache, so the result was a
half-filled column. A second pass with a 0.4 s delay between calls resolved
177/185 remaining genera with zero errors. Lesson: POWO's unofficial API
tolerates a few hundred lookups only if paced - add a small inter-request
sleep to any bulk enrichment over it, or expect to re-run.

Second, subtler lesson from the same backfill: `powo_genus_species_count`
writes to `lookup_cache`; `enrich_plant` is what copies the cached value
onto `plants.genus_species_count`. A retry loop that only called the lookup
function filled the cache but left the column NULL - the counts were "known"
but not "applied". Re-running `enrich_all` (cache-backed, no network) then
filled the column instantly. Lesson: the lookup and the apply are two
distinct writes; a backfill must end with the apply step, not just the
lookup. Re-running `enrich_all` after warming the cache is the cheap,
correct way to finish.

### 2026-05-15 - A passing test suite did not catch a wholly disconnected stage

The PlantNet image slot never reached the resolver - validate wrote `plantnet_candidates` to the DB, resolve read PlantNet from experiment-era `e03_dir` files, and the orchestrator never connected them. 160 tests passed throughout. They passed because every stage test seeded its own DB rows directly: the resolve tests hand-wrote `candidates`, the validate tests checked `plantnet_candidates` was written - but no test asserted that the rows validate writes are the rows resolve reads. The gap was a *handoff* between two stages, and unit tests that mock or seed each side independently are blind to handoff breaks by construction. What caught it was a real end-to-end ingest of an actual video, then scoring the output against ground truth - not the test suite. Lesson: for a pipeline, a green suite proves each stage works in isolation; it does not prove the stages are wired to each other. An integration test that runs the real orchestrator and asserts stage N consumes stage N-1's actual DB output is worth more than any number of seeded-fixture stage tests. And: run a real end-to-end pass against ground truth periodically - it is the only thing that finds "the plumbing is disconnected" class of bug.

### 2026-05-14 - The user is where confidence lives

Pursuing higher top-1 accuracy via prompt engineering hit diminishing returns around 75%. The architectural shift to candidate output + status enum reframed the metric: not "did the model get it right" but "did the model surface the right answer in a place where the user can confirm it in one click". Top-3 accuracy is 83% and the user touches ~15 of 61 mentions per walk. That's a usable product. Top-1 accuracy alone was the wrong target.

---

### 2026-05-14 - Text channels are correlated; only image is truly independent

LLM extract + GBIF validation + Wikipedia P225 all look at TEXT. The LLM sees Wikipedia in its input; GBIF rubber-stamps whatever the LLM picked. Treating them as three independent corroborators triple-counts one decision. PlantNet is the only signal looking at pixels. The slot-based scoring model in E-12 reflects this: text channels share a slot (max not sum within slot), PlantNet gets its own slot, multi-slot bonus only applies between slots.

---

### 2026-05-13 - Run-to-run variance is real and the score is a distribution

Same code, same parse, same E-03: resolver produces different outputs across runs. Variance sources: (1) PlantNet image classifier is non-deterministic even on identical input pixels; (2) Wikipedia search API returns different top hits across calls; (3) Gemma at temp 0 with llama.cpp `-np 2` is not perfectly deterministic due to batch scheduling. Top-1 swings ~5pp across runs. Top-3 is much more stable.

**Implication:** don't tune for a single run's score. Caching external services (image SHA, query string) would remove 2 of 3 noise sources. Tracked as Phase 2 work.

---

### 2026-05-13 - Structure outperforms rule accumulation

Across E-08..E-12 the prompts grew, then shrank as we restructured. The final extract.md is shorter than E-10's, and outperforms it. The win came from mode headers + precedence tables + arbitration logic, not from more rule sentences. Gemma blends flat rules; mode structures let it switch reasoning rather than average.

---

### 2026-05-13 - High precision over recall for phonetic clustering

Double Metaphone clusters "calitris" / "calitrus" / "Calitris" correctly via the same code. "calyptris" / "collectress" get different codes and don't cluster - missed merges. That's tolerated. The alternative would be relaxing similarity to catch them, which risks merging "Callitris" with "Callistemon" (catastrophic anchor poisoning). False merges are much worse than missed merges in discourse memory.

---

### 2026-05-13 - Verbatim storage + task-specific normalisation downstream

Articles, count words, deictics all matter for the audit trail but actively mislead structured DB lookups (Wikipedia "an azalea" 404; "azalea" works). The right pattern is: parse stores verbatim, each downstream consumer (resolver, GBIF, Wikipedia, discourse clustering) applies its own normalisation. Forcing one representation to serve both audit and reasoning roles fails both.

---

### 2026-05-15 - Verify the spec against code before building; audit once, not per-task

Four mismatches surfaced building T-01..T-06: two ghost env-var names, a dropped dependency, and a fictional stage split. All shared one cause - the 2026-05-14 spec rewrite described an intended app layer without grepping the promoted `pipeline/` code for exact identifiers. The spec's architecture was sound; its interface-level claims (env var names, function signatures, where one stage ends and the next begins) drifted.

Two lessons:
1. When a spec enumerates anything that must match code - env vars, constants, table columns, JSON keys, function signatures, stage boundaries - the code is the contract and the spec is intent. Grep the module before trusting the list.
2. When a spec was written ahead of the code it describes, do one reconciliation audit up front (diff the spec's interface claims against the actual API surface) rather than discovering mismatches one task at a time. Catching them per-task works but interrupts every task; the single audit found all four at once and the rest of the build runs against a verified spec. A cheap diff pass at the "specs done, start building" boundary would have caught all of this.

### 2026-05-12 - Layered prompt rules average, they don't prioritise

**What happened:** kept adding rules to extract.md and parse.md to fix specific failure cases (rule 5a for phonetic match, rule 5b for Wikipedia rank, growth-habit-unknown for "succulent" cases). Each fix worked in isolation, then broke a different case. Gemma at temperature 0 treats every rule in a flat list as equally salient and averages their influence; it doesn't pick one rule's logic over another.

**What we'd do differently:** instead of adding a new rule for each failure, structure prompts as **signal-priority hierarchy + small set of exceptions**, not a flat numbered list. The ChatGPT review made this concrete: speaker > structured databases > phonetics > nearby context > image. With explicit ordering, the LLM commits to one signal source per case rather than averaging. Estimate: 25-35% of current rules become deletable when priority replaces them.

**Generalises to:** any prompt that accumulates rules over an iteration. When you find yourself writing rule N+1 to handle a case rule N missed, the symptom is "missing rule" but the cause is usually "missing hierarchy". The user said this directly in one of today's exchanges: "Gemma is averaging instead of prioritizing."

---

### 2026-05-12 - Refactors lose features silently; port-and-trim, don't rewrite

**What happened:** when I split E-01's combined parse+resolve into E-05 (parse) and E-07 (resolve), I wrote E-05 from a clean slate. Nine features were lost without flag (locations, assign_ts, count rubric, confidence rubric, needs_id, notes rules, common-name modifier rule, schema-constrained JSON, plus the LocationSegment cross-check). Some weren't noticed until the next day's runs surfaced regressions. Today's session spent significant time restoring them.

**What we'd do differently:** when refactoring an existing pipeline component, **port the existing file and trim what doesn't fit**, don't open a blank file. Every existing feature is there for a reason - either in requirements.md, the journal, or as scar tissue from a real failure. A clean-slate rewrite drops all of those without record.

**Generalises to:** any code refactor where the new shape is a "cleaner version" of an existing thing. If something was in the original, default to keeping it unless you've explicitly journaled why it goes.

---

### 2026-05-12 - Diagnose before restructuring; structure follows failure mode

**What happened:** introduced a strict bottom-up cascade (E-06) to fix the E-05 problem of "species fails, no fallback to genus". The cascade introduced new regressions (species step too cautious on common-name-to-unique-species cases) while solving the original bug - which turned out to be one validator-strictness line. E-07 reverted to the simpler one-shot shape with the validator fix and added image reconsider for the harder cases.

**What we'd do differently:** before introducing structure, isolate which failure mode it fixes and confirm the simpler design can't be patched. A cascade over LLM calls was a sledgehammer for a small validator bug.

**Generalises to:** any pipeline restructure motivated by error patterns. Diagnose first; restructure only when patching is insufficient.

---

### 2026-05-12 - Don't score model output against your own guesses

**What happened:** during E-01 evaluation I called *Brachychiton australis* a hallucination because I didn't recognise the binomial (it's real). Later I called *Callistemon* a correct phonetic correction for "calitrus" without checking that *Callitris* (a different real genus) was the actual plant the user grew. Two confidently wrong scoring calls on the same project.

**What we'd do differently:** when evaluating a pipeline, the only ground truth is the user's confirmation. Internal "this looks right to me" is unreliable when the LLM's training set is broader than the evaluator's domain knowledge.

**Implication for the experiments:** evaluation always involves the user reviewing the final list. Don't compute accuracy metrics against assumed-correct internal answers.

---

### 2026-05-11 - Don't second-guess the LLM's botanical knowledge without checking

**What happened:** during E-01 hand-scoring I called `Brachychiton australis` a hallucination because I didn't recognise the binomial. The user corrected me - it's a real plant (accepted in Australian flora references, sometimes as a synonym/variety of *B. acerifolius*).

**What we'd do differently:** when validating LLM output against my own knowledge, check first. The LLM has wider botanical recall than I do; assuming "looks unusual" = "made up" inverts the actual signal.

**Generalises to:** any domain where the LLM's training set is broader than my reference knowledge. Verify before flagging.

**Implication for the v2 taxonomic validator:** the validator must accept synonyms and varieties, not just accepted-species lookups. A strict accepted-name-only filter would reject correct identifications. GBIF/IPNI handle this; a naive list wouldn't.

---

### 2026-05-11 - Ask about workflow before designing approval UX

**What happened:** designed a blocking `awaiting_verification` stage assuming users would want to confirm location names before render. User wanted the opposite - non-blocking with attention counters.

**What we'd do differently:** when an approval-style UI is on the table, ask "do you want to be gated or notified?" first. Default to notified - users can self-gate if they want; the reverse is harder to undo.

**Generalises to:** any pipeline that produces user-facing output.

---

### 2026-05-11 - Don't assume domain-shaped data helps without checking the actual use case

**What happened:** considered GPS for location tagging because "phones have it". Realised on inspection it's unreliable indoors, too imprecise for garden zones, and leaks privacy.

**What we'd do differently:** before adding a data source, ask what precision and reliability it actually delivers in the user's environment. Don't assume the data type implies the data quality.

**Generalises to:** any project considering sensor / device data integration.

---

### 2026-05-11 - Normalised beats JSON for any data the project will query

**What happened:** suggested a JSON snapshot for historical render data. User pushed back. Normalised table was the better answer.

**What we'd do differently:** default to a real table for anything the project will need to query. Only use JSON blobs for opaque-to-the-app payloads (raw API responses, audit traces) where you never need to filter or aggregate.

**Generalises to:** any persistence design.

---

### 2026-05-11 - Listen to the audio before designing the metadata

**What happened:** designed location detection around movement cues + a suggested list + fuzzy matching. User asked "won't the audio already contain location names?". Yes - and once we leaned on that, half the design dropped out.

**What we'd do differently:** for any system that processes speech/text, look at what the input actually contains before designing the data structures that *should* augment it. The input often already has what you need.

**Generalises to:** any system layered on top of user-generated content.

---

### 2026-05-11 - Spec-driven works when reversals are cheap

**What happened:** we reversed four decisions during the spec phase. None cost any code, all of them improved the design.

**What we'd do differently:** keep doing this. The spec-driven phase exists exactly so reversals are free.

**Generalises to:** any new project where the user is involved in the design conversation.

---

*Process: when a decision is made, reversed, or a lesson learned, add an entry to the relevant section. Keep entries short (3-6 lines is fine). Date format YYYY-MM-DD. Newest at the top.*

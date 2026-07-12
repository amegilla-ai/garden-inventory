# garden-inventory - Requirements

> Status: APPROVED - amended as the build proceeds; see specs/journal.md for changes
> Last updated: 2026-05-15

## Purpose

Walk a garden, record video while naming plants and locations, and produce:
- An annotated video with species labels positioned near each plant
- A persistent inventory of plants with counts and locations
- Biodiversity indices (whole property and per-location)
- A web app to browse, edit, and correct everything

Single-user for now. Open-source release is a future goal, so no personally identifying data goes in the repo.

---

## User stories and acceptance criteria

> REQs are grouped by app. Sibling apps share `pipeline/` and this file, but
> their inventory layers diverge - the REQs sit under separate headings so
> each app's surface area reads as a contiguous block. Numbering is
> chronological across the whole repo, so a high garden REQ number can
> follow the bonsai section (e.g. REQ-038 was added late).

### garden-inventory

### REQ-001 - Ingest a garden video

**As** a gardener
**I want** to upload a video from my phone in the web app and have it processed end-to-end
**So that** I don't need to SSH or use a terminal after recording

**Acceptance:**
- Primary path is the web app: upload form (drag-and-drop or file picker) accepting mp4/mov/mkv, with selectors for ingest mode (`add_or_update` / `full_survey`)
- The web app also lists any video files already in `videos/` (placed via Syncthing/scp/etc.) for ingest without re-upload
- Submitting creates a queued **ingest** job (REQ-020) that runs straight through (no pauses): audio extraction -> transcription -> plant + location extraction -> unknown-plant ID -> positional labelling -> DB write
- Ingest ends after the inventory is written - it produces data, no video. (The annotated-video render pipeline was dropped 2026-05-17, REQ-008.)
- A pre-flight check before queueing shows estimated PlantNet usage (REQ-006) and ingest-mode impact, and asks the user to confirm
- Secondary path: CLI command `garden ingest <path-to-video>` for scripting and power-user use, with the same stages and a `--yes` flag to skip the confirmation
- Failure at any stage transitions the job to `failed` with the stage name, prints a clear error, and does not corrupt the DB
- Re-running on the same video creates a new run (REQ-010), it does not overwrite

---

### REQ-002 - Transcribe spoken audio with timestamps

**As** the system
**I need** word-level timestamps from the audio
**So that** plant mentions can be aligned to video frames

**Acceptance:**
- Uses **whisper-timestamped** (openai-whisper + DTW on the model's attention weights for accurate word timing) - chosen in experiment E-14 over whisper.cpp, whose word timestamps drift ~1s over a long file. Runs in PyTorch, uses the GPU when available. Model configurable via `WHISPER_MODEL` (default `ggml-large-v3-turbo.bin`, mapped to the `large-v3` checkpoint).
- Run with `condition_on_previous_text=False` so a repeated utterance is not suppressed as a repetition loop, and `detect_disfluencies=True` (its `[*]` markers are stripped; real-word gaps carry the pause information).
- Output: `segments` (sentence-sized, for the LLM prompt) and `words` (the per-word timeline, with start/end in seconds - used for frame alignment and pause detection). English only for v1.

---

### REQ-003 - Extract plant mentions from transcript

**As** the system
**I need** to identify plant names spoken in the transcript
**So that** I can label them and add them to inventory

**Acceptance:**
- Parse is a single LLM pass over the transcript that emits two streams: plant `mentions` and `location_events` (REQ-035).
- Each mention has: `id`, `spoken_text`, `forms` (additive booleans, see below), `count` (nullable), `hedging_text`, `notes`, `reference` (deictic + attach-to-previous flags), `contains_identity_claim` (boolean), `extraction_confidence` (REQ-018), and a segment reference (alignment is post-processed forward-cursor, REQ-035).
- `forms` is an additive object - multiple booleans may be true on the same mention:
  - `binomial_phrase` - speaker uttered a Latin binomial ("Lavandula angustifolia")
  - `single_token_phrase` - one Latin/genus-like token ("Tulipa", "a maple")
  - `common_name_phrase` - common-name phrasing including colour and modifiers ("red tulip", "Japanese maple")
  - `cultivar_phrase` - cultivar fragment present ("Bloodgood", "Queen of Night")
- Identification (genus/species/cultivar) is NOT produced by the parse LLM. It is the job of the resolve stage (REQ-034) which builds a candidate list from multiple channels (REQ-033). Parse only captures what was said.
- `contains_identity_claim` is `false` for descriptor-only or navigational utterances ("this is huge", "moving on"). These rows are still emitted (they may carry deictic references or counts) but contribute no identification signal.
- `reference.is_deictic` is `true` for follow-up phrasings ("the one on the left", "another"). `reference.attach_to_previous` flags that the count or scope belongs to the prior mention rather than starting a new one. This replaces the older `count_deictic` field.
- **Deictic count-statement folds into the plant mention.** When the speaker names a plant and then quantifies it deictically *without naming a new plant* - "...the staghorn ferns. I've got about eight of those." - that is ONE mention, not two. "Eight of those" is the speaker continuing to talk about the plant just named; its count becomes that mention's `count`, and no separate mention is emitted. This is the sibling of the self-correction rule: a count-statement about the same plant, like a corrected identity for the same plant, stays one mention. (If the deictic instead carries "more" / "another" - "five *more* Callitris" - it IS a separate sighting and stays a separate mention; "more" marks an addition, a bare "N of those" is the total for the named plant.)
- Count handling - LLM returns `count` based on what was spoken:
  - Numeric quantifier ("a juniper", "one rosemary", "two lavenders", "a pair of yews") -> the integer ("a" / "one" = 1)
  - Range ("three or four junipers") -> the lower bound (conservative); the spoken phrase is preserved in `hedging_text`
  - Vague quantifier ("some lavender", "a few rosemary", "lots of tulips") -> `null`; the spoken phrase preserved in `hedging_text`
  - Referential ("the junipers", "these lavenders") or bare mention with no quantifier ("juniper grows well here") -> `null`
  - A `null` count on an observation counts as 1 when the run's per-(plant, location) total is summed (REQ-011). `null` records "the plant is here" without a spoken number; it still contributes one plant to the location total.
- The system never fabricates a count from a vague quantifier - vague stays `null` so biodiversity calculations are not polluted by guesses.
- Notes slot captures anything else said about the plant that isn't name/count/location cue ("the ones by the path are looking ragged", "needs splitting").
- `extraction_confidence` is hedging-based ("I think", "probably", "not sure"); `identification_confidence` is set later by the resolver (REQ-018).
- LLM endpoint and model name are env-var configurable. The same endpoint may serve both the LLM (text) and VLM (multimodal) calls if it supports both - `VLM_BASE_URL` / `VLM_MODEL` default to the LLM values if unset.

---

### REQ-004 - Detect location changes and names

**As** the system
**I need** to know when the user has moved to a new location, and use any location name they spoke
**So that** plants are attributed to the right zone without forcing the user to name them again later

**Acceptance:**
- The parse LLM emits a stream of `location_events` alongside `mentions`. It emits an event only when the speaker explicitly names or renames a zone - movement without a zone name is not an event. Each event has: `id`, `spoken_text` (verbatim phrase where the zone was named), `name` (verbatim zone name), `hedging_text` (location uncertainty, nullable), `kind`, and an aligned `video_ts_s` (forward-cursor alignment, REQ-035).
- The pipeline normalises spoken names (trim + lowercase for storage, title-case for display) and links each segment to a `locations` row by exact normalised string match, creating a new `locations` row if needed.
- Segments are owned by named zones; there is no leading or between-zone unnamed gap (changed 2026-05-17). Each named event's aligned `ts` starts a segment that runs to the next named event (or video end). The **first** named zone's segment starts at `0.0` - the opening span before the speaker names anything folds into it (the camera has not moved yet). A span between two named zones already belongs to the earlier zone, since a segment runs from its event to the *next* event. A segment is left with `location_id = NULL` (placeholder `Location N @ MM:SS`) only when **no zone is ever named** in the run - then the whole run is one unnamed segment. This is editable any time (REQ-007, REQ-013). See design.md 5.3.
- Each plant mention is assigned to the active segment at its timestamp.
- No suggested list, no fuzzy matching - exact normalised string only. Variations like "greenhouse" and "the greenhouse" produce two `locations` rows until the user merges them in the editor.

---

### REQ-005 - PlantNet image identification as a resolver channel

**As** a gardener
**When** the camera captures a plant
**I want** PlantNet's image identification fed into the resolver alongside text channels

**Acceptance:**
- PlantNet runs against **every mention with a video timestamp**, not just those the LLM couldn't identify. It is one channel among several (REQ-033), not a gate.
- The system extracts a frame (or short burst of frames) from the video at the mention's timestamp and sends to the PlantNet API.
- Stores the **top 60% of candidates by confidence**, not just the top match.
- PlantNet's top score for each candidate feeds the resolver's image slot (REQ-033). The image slot is the only signal that is independent of the LLM's text decisions.
- In the editor (REQ-013) the gardener can:
  - Pick a different PlantNet candidate.
  - Redraw the plant bbox on the sample frame and request a PlantNet re-run against the new crop. Re-runs count toward the daily quota (REQ-006) and replace the stored candidate list for that observation.
  - Mark the observation as "still unknown".
- API key configured via `PLANTNET_API_KEY` env var. See REQ-006 for rate-limit handling.

---

### REQ-006 - PlantNet rate limit awareness

**As** the system
**I need** to respect PlantNet's free-tier rate limit (500 requests/day)
**So that** ingestion does not silently fail

**Acceptance:**
- The upload form's pre-flight check (REQ-001) shows an *estimate* of PlantNet calls (one per mention with a timestamp) and warns if it would exceed the daily remaining budget.
- During ingest, before the identify stage runs, the exact count is known; if it would exceed budget, the excess is queued for the next day.
- Editor-triggered PlantNet re-runs (REQ-005 bbox redraw) also count against the quota and are queued under the same rule.
- On next ingest, the queue is processed first.
- The web app shows current daily PlantNet usage and any queued items.
- Suggested workflow ("one walk per day") is documented in the README.

---

### REQ-007 - Name unnamed location segments

**As** a gardener
**When** a segment had no spoken name (REQ-004)
**I want** to assign a name to it from the editor whenever I'm ready

**Acceptance:**
- Non-blocking: ingest runs straight through without a verification step. Segments without spoken names get placeholder labels `Location N @ MM:SS` and `location_id = NULL`
- The dashboard surfaces a counter: "N segments to name" (REQ-012). Clicking opens a list view (REQ-013) with one row per unnamed segment, showing video, timestamp, plant count, and a name input
- The name input autocompletes against existing `locations` rows; free text is always allowed and creates a new row
- Submitting a name links the segment to the matched/created `locations` row, cascades to all observations in that segment, and triggers an inventory recompute

---

### REQ-008 - Annotated video output  [DROPPED 2026-05-17]

**DROPPED.** The user decided the rendered/annotated-video output is not wanted. The render and compile pipelines (REQ-008, REQ-019, REQ-029, REQ-031) are cut; the app ends at ingest + browse/edit + dashboard/scorecard. The ingest `locating` stage and the `placements` bounding boxes are **kept** - they serve PlantNet re-identification within the app (redraw a box, re-run PlantNet on the crop), not label placement. The render-only tables are dropped in migration 0006. The requirement text below is retained for history. See journal 2026-05-17.

**As** a gardener
**I want** the output video to show species labels next to each plant
**And** the render to use the current DB state so my refinements are reflected

**Acceptance:**
- Always produced by a **render job** (REQ-029), never automatically at the end of ingest
- Reads current state of the DB at render start: plant names, location names, counts, notes, overlay options. Edits made after render start are not reflected in that render but will be in the next
- Labels positioned **near the plant in the frame** using bounding boxes computed during the ingest `locating` stage and stored in the `placements` table, one row per observation. The render stage reads placements and composites only - no VLM call at render time
- The `locating` stage extracts one frame at each mention's timestamp. With `-dtw` word timestamps (REQ-035) that moment is when the speaker named the plant - and the speaker keeps the camera on the plant while naming it - so the frame shows the named plant
- Bbox source is recorded per placement: `vlm` (computed), `fallback` (null bbox, render places at bottom-third), or `manual` (user-edited in the editor)
- **Labels are tied to the moment of speech, not the plant's continued presence on screen.** A label appears around the timestamp at which the speaker named the plant, holds briefly (~2 seconds, env-var configurable), then fades out. If the camera moves past the plant during that window the label may end up over background pixels - this is expected and acceptable. The label is a confirmation of what was just spoken, like a lower-third caption, not a tracked annotation of an on-screen object.
- Label text shows display name (e.g. `Lavandula angustifolia 'Hidcote'`) and common name by default; configurable per render
- Default fade timing: 0.2s fade in, 1.5s hold, 0.5s fade out (configurable via `LABEL_FADE_IN_S` / `LABEL_HOLD_S` / `LABEL_FADE_OUT_S`)
- Original audio is muted (user adds music in their editor)
- Output written to `plant-labels/<video-stem>-<render-id>.mp4` (multiple renders can coexist)
- Each render writes one `render_labels` row per drawn label, freezing bbox + display_name + common_name + location_name as drawn. This makes any historical render fully describable in SQL even after the inventory is later edited
- Render reads the current `location_id` for each segment. Segments still unnamed show their placeholder text (REQ-004); the render UI warns about unnamed segments before starting (REQ-020)

---

### REQ-009 - Inventory storage

**As** the system
**I need** persistent storage of plants, locations, runs, and provenance
**So that** the inventory survives across ingests and edits

**Acceptance:**
- SQLite database at `data/garden.db`.
- Schema covers: videos, runs, jobs (REQ-020), locations, location_segments, location_events, mentions, candidates, discourse_clusters, known_corrections, plants, plant_observations, plantnet_candidates, plantnet_quota, plantnet_queue, count_conflicts, plant_presence, inventory_state, placements. A `known_genera` view derives from `plant_observations` joined to `plants` (REQ-039). (The render-only tables `renders` / `render_labels` / `compilations` / `compilation_items` were dropped in migration 0006 when the render pipeline was cut - REQ-008.)
- `plants` rows have: `genus` (NOT NULL), `species` (nullable), `cultivar` (nullable), `common_name`, `family` (nullable - the GBIF-derived botanical family, REQ-012), `native_regions` (nullable JSON array - POWO-derived TDWG Level-1 native regions, REQ-012), `iucn_category` (nullable - the IUCN Red List category code, REQ-042), `notes` (nullable free-text - plant-level notes, REQ-013), with UNIQUE constraint on the (genus, species, cultivar) triple. Derived `display_name` follows convention `Genus species 'Cultivar'` with sensible fallbacks (`Genus sp.` when species null, etc.).
- `mentions` rows store parse output: `spoken_text`, `forms` (JSON), `count`, `hedging_text`, `notes`, `reference` (JSON), `contains_identity_claim`, `extraction_confidence`, segment ref, video timestamp.
- `candidates` rows store resolver output, one row per (mention_id, candidate plant identity) with columns: `mention_id`, `genus`, `species`, `cultivar`, `score`, `slots_hit` (JSON: text/image/garden_context), `channel_evidence` (JSON: per-channel scores), and ordinal. The top candidate per mention is denormalised onto `plant_observations` for inventory queries.
- `plant_observations` rows have: count (INTEGER), timestamp_s, location_id, run_id, mention_id, plant_id (top candidate), `status` enum {`auto_confirm`, `needs_review`, `needs_id`} (REQ-033), `extraction_confidence` and `identification_confidence` (REQ-018), `source` (transcript|plantnet|manual), hedging_text, and `notes` (free-form text, nullable, no length cap beyond 4000 chars).
- `location_events` rows store parse output: `spoken_text`, `name`, `hedging_text`, `kind`, `video_ts_s`, segment ref (REQ-004, REQ-035).
- `discourse_clusters` rows store the per-run discourse memory: anchor genus/species, member mention IDs (JSON), anchor strength (`tentative` / `supported` / `stable` / `canonical`), normalised surface forms (REQ-036).
- Original transcript text, raw LLM responses, and raw PlantNet responses are stored verbatim and are not editable (audit trail).
- Schema is versioned; migrations live in `migrations/`.

---

### REQ-010 - Re-ingest creates a new run

**As** a gardener
**When** I ingest the same video twice
**I want** a new version, not an overwrite

**Acceptance:**
- Each video file is identified by content hash (sha256)
- Each ingest creates a `runs` row referencing the video hash
- Prior runs for the same video are marked `superseded` but retained
- The dashboard shows the latest non-superseded run by default
- The user can view or delete superseded runs in the web app
- When a run is superseded, its effects on the inventory are rolled back and the replacement run's effects are applied per its REQ-011 mode (`add_or_update` or `full_survey`). Manual edits made after the superseded run are preserved.
- Inventory state is always derivable from `{live runs} + {manual edits}`; superseding triggers a recompute for the affected locations

---

### REQ-011 - Multiple videos and ingest modes

**As** a gardener
**I want** to record different parts of the garden in different videos, and walk the garden across seasons without losing or double-counting plants
**So that** I'm not forced to do everything in one take and bulbs don't disappear in summer

**Acceptance:**
- Each ingest takes a `--mode` flag: `add_or_update` (default) or `full_survey`
- **Counts sum within a run.** A walkthrough enumerates plants in groups - the speaker passes "three Callitris" here and "five more Callitris" there. Every timestamped mention of a plant becomes an observation carrying its own count (a `null` spoken count counts as 1). The inventory count for a `(plant, location)` pair from one run is the **sum** of that run's observation counts for the pair. Three Callitris observations of 3, 5, 1 in one location -> inventory count 9.
- **Add or Update mode** (default): for each `(plant, location)` the run covers:
  - The run's summed total for the pair is **added** to any earlier run's total for that pair. Each run is an additive partial survey - a separate video of a different part of a zone adds its plants, it does not overwrite the earlier video's plants. The inventory count for a `(plant, location)` pair is the sum across all live add_or_update runs.
  - New `(plant, location)` -> the run's summed total is inserted.
  - Species in covered locations not mentioned in this run are left alone (silent doesn't equal absent; presence drift via REQ-017 catches removals over time).
  - **Re-surveying a zone is `full_survey`, not `add_or_update`.** Because add_or_update sums, re-walking the *same* plants in add_or_update mode double-counts them. To replace a zone's counts with a fresh survey, ingest that video as `full_survey`. The add/replace choice is per *video*, not per zone - a video that re-walks one zone and extends another should be split into two recordings (a per-zone replace mechanism was considered 2026-05-17/18 and dropped as unnecessary - see journal).
  - **Changed 2026-05-17** (reverses the 2026-05-16 "latest run wins" decision): add_or_update previously *replaced* an earlier run's count for a repeated pair. That silently discarded counts when several videos each surveyed a different part of one zone - the common real case - so a larch seen as 1+3 in one video and 3 in another showed 3, not 7. See journal Reversed decisions 2026-05-17.
- **Full Survey mode**: this video is a complete survey of its locations. Each `(plant, location)` count is set to this run's summed total. Species in covered locations not seen in this run get flagged `not_seen_this_run` immediately (REQ-017).
- Locations a video does not cover are never affected, regardless of mode
- The user can manually override any count, species, or presence flag in the editor
- Ingest mode is recorded on the `runs` row

---

### REQ-012 - Web app: dashboard

**As** a gardener
**I want** a web view of my inventory and biodiversity

**Acceptance:**
- FastAPI app, runs locally, binds `0.0.0.0` for Tailscale phone access
- Dashboard shows: total genera / species / cultivars / plants, the curatorial diversity metrics (below), per-location breakdowns, recent runs

**Curatorial diversity model (changed 2026-05-17).** This garden is a cultivated collection - a greenhouse and a bonsai collection, one specimen per species. It is an *ex-situ* botanical archive, not a wild ecosystem. Standard ecological indices (Shannon H', Simpson D) need population *evenness* to be meaningful; with one individual per species they collapse to an artefact of richness alone. They are therefore **removed** from the dashboard. The dashboard instead reports the three metrics botanical institutions use for collections:

- **Taxonomic Breadth** - the count of distinct plant **families** and distinct **genera** across the inventory. The wider the family spread, the more evolutionary lineages the garden keeps. Family is derived from genus via a GBIF `species/match` lookup (REQ-005 already calls GBIF; the match result carries `family`) and stored on the plant; genus comes straight from the plant row.
- **Geographical Span** - the count of distinct **native** origin regions the collection draws from, at TDWG Level 1 (the 9 botanical continents: Africa, Antarctic, Asia-Temperate, Asia-Tropical, Australasia, Europe, Northern America, Pacific, Southern America). Source is **POWO** (Plants of the World Online, Kew's database) - its taxon distribution record separates `natives` from `introduced`, and each native record's `locationTree` ends with the TDWG Level-1 region. GBIF and Wikidata were rejected for this: GBIF distributions record naturalised/cultivated range with no native flag, and Wikidata's origin properties are empty for most plant taxa. See journal 2026-05-17. The per-plant native regions are stored on the plant; a plant POWO cannot resolve contributes nothing to the span (not an error).
- **Anthropogenic Density** - distinct species per square metre of garden: `species_count / GARDEN_AREA_SQM`. The garden area is a single manually-set value (REQ-016, `GARDEN_AREA_SQM`), garden-wide, not per zone. When the area is unset the density figure is shown as unavailable rather than zero.
- The plain count tiles (genera, species, cultivars, plants) are kept - they ARE the taxonomic richness, and stay correct for a collection.

- A collapsible explainer on the dashboard describes in plain language what Taxonomic Breadth, Geographical Span, and Anthropogenic Density mean and why a collector's garden is measured this way rather than with ecological indices
- The dashboard also shows a short summary of the collection scorecard (REQ-042) with a link to the full `/scorecard` page
- **Zone summary table (changed 2026-05-18).** The dashboard presents its zones as one table - one row per zone (a `locations` row with live inventory), zones in the left column, and a per-zone breakdown across the remaining columns in the *same vocabulary as the collection count tiles*: distinct **families**, **genera**, **species**, **cultivars**, and **total plants** (individuals) in that zone. A zone reads like a small collection. The breakdown deliberately omits Anthropogenic Density - `GARDEN_AREA_SQM` is a single garden-wide value with no per-zone area, so a per-zone density would be meaningless. Each zone name links to that zone's `/locations/{id}` page; the dashboard itself does not render a per-zone plant table. This table replaces the earlier stacked per-location panels (each panel a zone header plus its own plant table).
- The dashboard does not show a plant table. The per-zone plant table - `display_name`, common name, count, presence, a truncated notes preview, sortable - lives on the `/locations/{id}` zone page, reached from the zone summary table. (Changed 2026-05-18; the dashboard previously embedded a plant table per zone.)
- The cultivars tile counts distinct plants that actually have a non-empty `cultivar`
- Filters: "currently visible" (excludes `archived` and `possibly_gone`) vs "all plants ever recorded" (includes everything); minimum confidence threshold (default 0.0, i.e. include all); free-text search across common name, display_name, and notes
- The curatorial metrics can optionally exclude observations below a confidence threshold (the min-confidence filter); archived plants are excluded by default with a "include archived" toggle (REQ-041)
- Three non-blocking attention counters:
  - "N segments to name" (REQ-007 - links to the to-name list)
  - "M observations to review" (`status='needs_review'`, REQ-037)
  - "K observations to identify" (`status='needs_id'`, REQ-037)
- Mobile-friendly layout (will be viewed on phone via Tailscale)

---

### REQ-013 - Web app: edit everything

**As** a gardener
**I want** to correct any data the pipeline got wrong

**Acceptance:**
- Video upload + ingest controls (REQ-001) and job progress views (REQ-020) live in the same app
- Editable per plant: `genus`, `species`, `cultivar`, `common_name`, and a free-text `notes` field (plant-level - condition, history, provenance; distinct from per-observation notes). Each is its own input; `display_name` is derived, never edited directly. The edit form is on both the plant detail page and the mention detail page, so identity can be corrected while looking at the frame evidence. Editing the genus/species/cultivar triple onto one an existing plant already holds is the merge case (the triple is UNIQUE) - the edit is rejected with a message pointing at merge, rather than the two plants being silently conflated. This edits the plant in place; it does not move observations - re-attribute (below) does that.
- Editable per observation: count, confidence (REQ-018), presence status / dormant flag (REQ-017), timestamp boundaries, **notes** (free-form, multi-line text), observation deletion, **re-attribute to a different plant identity** (free-text name or pick from existing inventory) when the right answer was not among the resolver's candidates - the observation keeps its mention/transcript/frame/PlantNet history; only `plant_id` changes. A re-attribute records a correction event (REQ-040). Also **move the observation to a different zone**: a per-observation picker (on the plant detail page) re-points just that observation's `location_id` to a chosen existing location, for when the locate stage assigned the wrong zone (e.g. a frame near a segment boundary). Only that observation moves - its segment and the other observations are untouched; the old and new locations are both recomputed so the dashboard counts follow.
- Editable per placement: redraw the plant's bounding box on a sample frame. Sets `placements.source='manual'`. The redrawn box is what PlantNet re-identifies against (next bullet) - it is not for label placement (the annotated-video output was dropped 2026-05-17, REQ-008).
- Re-run PlantNet against a redrawn bbox: a "Re-identify with this crop" affordance sends the new bbox crop to PlantNet, replaces the stored candidates for the observation, and re-runs the resolver for that single mention. Counts against the daily quota (REQ-006).
- Editable per location: name, with autocomplete from existing `locations` rows; free text always allowed and creates a new row
- Dedicated views (the three-tier review UX, REQ-037):
  - "Segments to name" - lists unnamed `location_segments` with video, timestamp, plant count, and an inline name input (REQ-007).
  - "Glance pass" - `auto_confirm` observations, listed for skim only; one-click "looks wrong" to demote to review.
  - "Review queue" - `needs_review` observations, each showing top-3 candidates with per-channel evidence (LLM, GBIF, Wikipedia, PlantNet thumbnails, discourse anchor, known-genera membership, known-corrections match) plus the bbox-redraw + re-identify affordance (REQ-005).
  - "Unknown queue" - `needs_id` observations, same affordances as review queue plus "still unknown".
- Merge duplicate plants: combines two `plants` rows into one (e.g. merging `Tulipa sp.` into `Tulipa gesneriana 'Apeldoorn'` when you later identify the cultivar). All observations re-point to the surviving row; merge is reversible from the run history
- Picking PlantNet candidates: the web app shows the stored top-60% candidates with thumbnails and confidences; user picks one, types in a different name, or marks the observation as "still unknown"
- Resolving Add-or-Update count conflicts: the web app shows pending count changes from later runs and lets the user accept the new count, keep the old one, or set a different value
- Manual additions: user can add a plant observation that wasn't in any video (location, genus/species/cultivar/common name, count, notes, optional photo upload)
- Free-text search covers `common_name`, `display_name`, and `notes`
- Locked fields (read-only): video hash, original transcript text, raw PlantNet response

---

### REQ-014 - File and folder layout

**As** a gardener
**I want** a predictable place for inputs and outputs

**Acceptance:**
- Input videos: `videos/`
- Annotated outputs: `plant-labels/`
- Database: `data/garden.db`
- All four (`videos/`, `plant-labels/`, `data/`, `.env`) are gitignored

---

### REQ-015 - Open-source readiness

**As** the project owner
**I want** the repo to be safe to publish

**Acceptance:**
- No real-world location data, GPS coordinates, addresses, or recognisable garden imagery in the repo
- Zone names themselves are not sensitive and may appear as defaults
- Sample fixtures use a fictional garden with public-domain plant photos
- LICENSE present (MIT or Apache-2.0; choose during release prep)
- README explains setup, config, and the spoken-cue workflow

---

### REQ-016 - Configuration

**As** an operator
**I want** all environment-specific settings in env vars
**So that** the same code runs on different machines

**Acceptance:**
- `LLM_BASE_URL` - OpenAI-compatible endpoint for text-only calls
- `LLM_MODEL` - model name string the server reports
- `VLM_BASE_URL` - multimodal endpoint (defaults to `LLM_BASE_URL` if unset, suitable for Gemma 3 / Qwen3-VL which serve both)
- `VLM_MODEL` - multimodal model name (defaults to `LLM_MODEL` if unset)
- `PLANTNET_API_KEY`
- `WIKIPEDIA_CONTACT` - contact string for the Wikipedia API User-Agent (default a generic project URL; no personal address in committed code)
- `WHISPER_MODEL` - Whisper model name; mapped to a checkpoint by `whisper_model_name` (default `ggml-large-v3-turbo.bin` -> `large-v3`)
- `DB_PATH` (default `data/garden.db`)
- `VIDEOS_DIR`, `OUTPUT_DIR`
- `GARDEN_AREA_SQM` - total garden area in square metres, used for the Anthropogenic Density metric (REQ-012). Default `0.0` (unset), in which case the density figure is shown as unavailable.
- `NOT_VISIBLE_DAYS`, `POSSIBLY_GONE_DAYS` (REQ-017)
- `OVERLAY_STATS` (REQ-019); `LABEL_FADE_IN_S`, `LABEL_HOLD_S`, `LABEL_FADE_OUT_S` (REQ-008); `PLANTNET_DAILY_LIMIT` (REQ-006)
- `REVIEW_THRESHOLD` (REQ-018, default 0.7; dashboard filter only, not status routing)
- Resolver scoring knobs (REQ-033): `AUTO_CONFIRM_SCORE_MULTI` (default 0.80), `AUTO_CONFIRM_SCORE_SOLO` (default 0.90), `REVIEW_FLOOR` (default 0.30). These three control queue routing and are the only resolver constants exposed as env vars.
- Reconsider gates and `PLANTNET_FLOOR` are NOT env vars. They are internal resolver calibration in `pipeline/resolve.py` (`RECONSIDER_SKIP_CONFIDENCE`, `RECONSIDER_LOW_CONFIDENCE`, `RECONSIDER_PLANTNET_STRONG`, `PLANTNET_FLOOR`), tuned against ground truth in E-08. Exposing them invites misconfiguration with no operational benefit. Re-tune in code, not config. (Corrected 2026-05-15; the earlier `RECONSIDER_NULL_VISUAL_THRESHOLD` / `RECONSIDER_TIER2_PLANTNET_FLOOR` names matched nothing in the promoted code - see journal.)
- `.env.example` ships in the repo; `.env` is gitignored

---

### REQ-017 - Seasonality and presence tracking

**As** a gardener
**I want** the inventory to remember plants that aren't visible right now (e.g. bulbs in summer)
**So that** seasonal absence is not mistaken for the plant being gone

**Acceptance:**
- Each (plant, location) pair tracks: `first_seen`, `last_seen`, `removed_on` (nullable), and a `presence` status
- `presence` values:
  - `visible` - seen in the most recent run that covered its location
  - `not_visible_this_season` - last_seen older than `NOT_VISIBLE_DAYS` but younger than `POSSIBLY_GONE_DAYS`
  - `possibly_gone` - last_seen older than `POSSIBLY_GONE_DAYS` (default 365)
  - `dormant` - user-tagged; never demoted to `possibly_gone` (e.g. bulbs)
  - `archived` - user-tagged; the plant is gone (died, removed) but the history is retained. Carries a `removed_on` date. Excluded from "currently visible" filters and biodiversity indices by default; included in "all plants ever recorded" views (REQ-041)
- Thresholds configurable via env vars (`NOT_VISIBLE_DAYS` default 90, `POSSIBLY_GONE_DAYS` default 365)
- The user can mark any plant as `dormant` or `archived` in the web app
- Presence status is recomputed on every ingest and on demand; user-tagged states (`dormant`, `archived`) are sticky and not auto-demoted
- Dashboard filters use these states (REQ-012)

---

### REQ-018 - Confidence scores

**As** a gardener
**I want** every plant observation to carry a confidence score
**So that** I know which entries are reliable and which need review

**Acceptance:**
- Every `plant_observations` row carries two confidences (range 0.0-1.0):
  - `extraction_confidence` - set at parse time, based on the speaker's hedging language (REQ-003).
  - `identification_confidence` - set at resolve time, the top candidate's score (REQ-033).
- Default `extraction_confidence` by hedging cue:
  - User stated specific Latin name -> 1.0
  - User stated common name only -> 0.85
  - User hedged ("I think it's X", "probably") -> 0.5
  - User said "not sure" / "needs checking" -> 0.3
  - Manual entry in web app -> 1.0
- `identification_confidence` comes from the candidate score (REQ-033): channel-weighted evidence with multi-slot bonus.
- The LLM extraction prompt (REQ-003) returns `extraction_confidence` per mention; the rubric above is in the prompt.
- Both confidences are editable per observation in the web app (REQ-013).
- Routing to the three-tier UX (REQ-037) is by `status` (`auto_confirm` / `needs_review` / `needs_id`), not by a raw confidence threshold. `REVIEW_THRESHOLD` is retained as a dashboard filter knob (REQ-012) for ad-hoc views but does not drive queue assignment.

---

### REQ-019 - Optional running stats overlay on video  [DROPPED 2026-05-17]

**DROPPED.** Part of the rendered-video output, which is cut - see REQ-008. Text retained for history.

**As** a gardener
**I want** the annotated video to optionally show running totals as I walk
**So that** I can see the inventory build up in real time

**Acceptance:**
- Off by default. Enabled via `--stats` CLI flag or `OVERLAY_STATS=1` env var
- Configurable fields, comma-separated via `--stats-fields` (default `species,plants,location`):
  - `species` - cumulative count of unique species seen so far in this video
  - `plants` - cumulative sum of observation counts so far
  - `location` - current detected location name
  - `shannon` - rolling Shannon index for the video so far
- Configurable position via `--stats-position` (one of `top-left`, `top-right`, `bottom-left`, `bottom-right`; default `top-right`)
- Configurable scope via `--stats-scope` (one of `global` = whole video so far, `location` = resets per location; default `global`)
- Counters reset at video start; in `location` scope they also reset on each detected location change
- The web app exposes the same toggles and can re-render the annotated video with different overlay settings
- HUD styling is unobtrusive: small monospace font, semi-transparent background, never covers the species labels (REQ-008)
- `location` field displays the placeholder text (`Location N @ MM:SS`) for segments that have not yet been named

---

### REQ-020 - Job queue and progress

**As** a gardener
**I want** to submit an ingest and see progress without keeping a terminal open
**So that** I can walk away while the pipeline runs and check back from my phone

**Acceptance:**
- A `jobs` table tracks two job types:
  - **Ingest jobs** (`job_type='ingest'`) with status: `queued`, `transcribing`, `parsing`, `locating`, `validating`, `resolving`, `writing`, `done`, `failed`. (Render jobs were dropped 2026-05-17 with the render pipeline - REQ-008.)
- After an ingest job reaches `done`, the job detail page shows an **attention panel** with non-blocking counters:
  - N unnamed location segments (REQ-007)
  - M observations with `status='needs_review'` (REQ-037)
  - K observations with `status='needs_id'` (REQ-037)
  And a "Review & refine data" CTA that opens the editor pre-filtered to attention items.
- One background worker consumes the ingest queue. Started by `garden serve`; can also run standalone via `garden worker`
- Each stage emits progress events (status change + a percentage and message), persisted to the job row. The percentage is stage-step progress: the ingest has six ordered stages, so a stage starting sets the bar to `stage_index / 6` and the message names the stage ("... (step N of 6)"). It is not a within-stage estimate.
- The web app shows a job list with current stage, progress, elapsed time, and a button to view details
- Job detail page updates live (SSE or polling at ~2 s)
- While any job is running a pipeline (status is non-terminal), every page shows a banner warning the user not to edit - naming segments, picking candidates, changing observations - because a run rewrites mentions / candidates / observations and a concurrent edit may be overwritten. The banner is advisory; it does not hard-block the editor.
- If the worker crashes mid-job, on restart the in-flight job is marked `failed` with the stage it died in
- Failed jobs can be retried from the stage they failed in; earlier stage outputs (transcript, extracted mentions, etc.) are reused from the `runs` row
- Single-machine, single-worker design: no Redis, no Celery, no external broker. Queue is just the `jobs` table polled by the worker

---

### REQ-029 - Render pipeline (user-triggered)  [DROPPED 2026-05-17]

**DROPPED.** The rendered-video output is cut - see REQ-008. Text retained for history.

**As** a gardener
**I want** to render the annotated video on demand using the current state of my inventory
**So that** my edits and refinements are reflected, and I can render multiple variants

**Acceptance:**
- Render is a separate pipeline (`job_type='render'`) triggered from the web app (job detail page, run history page, or any plant/location page with a "render with these settings" affordance)
- Render-options form before submission: overlay stats fields/position/scope (REQ-019), label fade duration, label text fields (display_name only / display_name + common / common only)
- Submitting creates a queued render job referencing a `run_id`
- The render worker reads current DB state (latest plant names, location names, observations) at job start
- Output written to `plant-labels/<video-stem>-<render-id>.mp4`; a `renders` row records the path and options
- Multiple renders can coexist for the same run (different overlay options); each is listed on the run page with timestamp and options summary
- Failure transitions the job to `failed` with a stage error; retry uses the same options
- CLI alternative: `garden render <run-id> [--stats ...] [--label-style ...]`

---

### REQ-030 - User updates

**As** a gardener
**I want** to refine inventory data any time
**So that** I can correct mistakes and add detail without re-ingesting

**Acceptance:**
- Every user-update endpoint (REQ-013) is a synchronous HTTP POST. No worker, no queue.
- After any update that affects observations, plants, locations, or merges, the handler runs `recompute_inventory(affected_location_ids)` and (where relevant) `recompute_presence(...)` before returning
- Updates are independent of the ingest pipeline:
  - Updates may happen while an ingest job is running; the running ingest's writes happen at its own `write_inventory` step. The editor shows an advisory banner during an ingest (REQ-020).
- Updates are not jobs and do not appear in the `jobs` table
- All updates respect the locked fields rule (REQ-013): video hash, original transcript text, raw PlantNet responses are never editable
- The editor's "attention panel" (REQ-020) routes users to the most impactful updates after a fresh ingest: name segments, resolve conflicts, review low-confidence observations

---

### REQ-031 - Compile renders  [DROPPED 2026-05-17]

**DROPPED.** Compile stitches rendered videos together; with render cut (REQ-008) there is nothing to compile. Text retained for history.

**As** a gardener
**I want** to stitch multiple already-rendered annotated videos into one combined mp4
**So that** I can produce a single video covering several walks of the garden

**Acceptance:**
- A `compile` job (`job_type='compile'`) takes an ordered list of `render_id`s and produces one combined mp4 via ffmpeg's concat demuxer with `-c copy` (lossless, no re-encode)
- Inputs must share codec, resolution, framerate, audio config; if not, the job fails fast with a clear error pointing at the mismatched render
- Output written to `plant-labels/<name>-compilation.mp4`; one `compilations` row records the output path; one `compilation_items` row per input render with its `ordinal`
- Triggered from the web app (compile form on the renders list, drag-to-reorder) and from CLI (`garden compile <render-id-1> <render-id-2> ... [--output name.mp4]`)
- A compilation can be deleted: removes the mp4 file and the `compilations` / `compilation_items` rows; component renders are unaffected
- No new labels are drawn at compile time. Labels in the output are exactly what was in each input render at the time it was produced

---

### REQ-032 - Structured-DB validation

**As** the system
**I need** every parse mention validated against authoritative botanical references
**So that** the resolver has independent text-channel evidence beyond the LLM

**Acceptance:**
- For each mention, the pipeline queries:
  - **GBIF** via the fuzzy name match endpoint (`/v1/species/match`). Stores match status, confidence, and the matched canonical name.
  - **Wikipedia** via the page lookup endpoint. Stores hit/no-hit, page title, and any infobox-derived binomial.
- Both calls are cached by query string; cache survives across runs (a separate `lookup_cache` table or on-disk JSON).
- Results are persisted as channel evidence on `candidates` rows (REQ-033), one entry per channel.
- GBIF/Wikipedia results are stored even when the LLM returned no identity claim - they may surface a candidate the LLM missed.

---

### REQ-033 - Candidate scoring and status

**As** the system
**I need** a deterministic scoring rule that combines text, image, and garden-context signals into a single status per mention
**So that** the editor can route work to glance/review/identify queues without per-mention judgement

**Acceptance:**
- Resolver builds a candidate list per mention from these channels: `llm_extract`, `llm_reconsider`, `peel_and_validate`, `wikipedia`, `gbif_fuzzy`, `plantnet`, `discourse`, `known_genera`, `known_corrections`.
- Channels are grouped into three slots:
  - `text` (correlated, share the LLM's parse): `llm_extract`, `llm_reconsider`, `peel_and_validate`, `wikipedia`, `gbif_fuzzy`
  - `image` (independent of the LLM): `plantnet`
  - `garden_context` (partially independent, captures what the user has already told the system): `discourse` anchors (within-run, REQ-036), `known_genera` (cross-run, REQ-039), `known_corrections` (cross-run, REQ-040)
- Scoring: weighted sum of channel evidence inside each slot, then a multi-slot bonus (`+0.10` for a second slot hit, `+0.05` for a third). Weights are tuneable.
- Each candidate row stores `score`, `slots_hit`, and the per-channel breakdown.
- Top candidate's `status` is derived:
  - `auto_confirm` if `score >= AUTO_CONFIRM_SCORE_MULTI` (multi-slot) or `score >= AUTO_CONFIRM_SCORE_SOLO` (single slot), AND no image-slot disagreement with the text-slot top.
  - `needs_review` if `score >= REVIEW_FLOOR`, or if there is image/text disagreement at any score.
  - `needs_id` otherwise (no candidate met the floor, or `contains_identity_claim` was false but a candidate still emerged below the floor).
- Image-slot disagreement: PlantNet's top candidate disagrees at genus level with the text-slot top. Example: text channels converge on `Geranium`, PlantNet top is `Pelargonium`. This always triggers `needs_review` regardless of text-slot score.
- Top-N candidates (default 3) are persisted; UI shows them in the review queue (REQ-037).
- **Every mention produces at least one candidate row.** A mention the resolver cannot identify - including a pure deictic back-reference with no identifier and no identity claim - still gets a rank-1 candidate with `status = needs_id` and a null identity (genus/species/cultivar all NULL). It must not be dropped: `write_inventory` builds one observation per rank-1 candidate, so a mention with no candidate row leaves no observation and the sighting (and its spoken `count`) is lost silently. The empty-identity candidate routes the mention to the unknown queue where the user identifies it.

---

### REQ-034 - Reconsider stage

**As** the system
**I need** a second LLM pass that revisits each mention with all collected evidence
**So that** clear cases auto-confirm and ambiguous ones get the right candidate ranking

**Acceptance:**
- After initial extraction + structured-DB validation + PlantNet, a reconsider LLM pass revisits each mention with: the current candidate list, PlantNet results, segment context.
- Whether reconsider fires is gated by `should_reconsider()` in `pipeline/resolve.py` using three code constants (`RECONSIDER_SKIP_CONFIDENCE`, `RECONSIDER_LOW_CONFIDENCE`, `RECONSIDER_PLANTNET_STRONG`); these are calibration, not env vars (see REQ-016).
- Two prompt variants:
  - `reconsider.md` - non-null prior (LLM previously named a plant). Confirm / refine / escape decision with burden-of-proof framing.
  - `reconsider_null.md` - null prior (LLM previously emitted no identity). The prompt lifts the null only via one of three escalation paths; their thresholds live in the prompt text, not code constants:
    - Path 1 (structured): GBIF EXACT match or unambiguous Wikipedia P225 link.
    - Path 2 (visual): PlantNet top-1 >= 0.75 -> genus + species; top-1 >= 0.6 with two of top-3 sharing a genus -> genus only.
    - Path 3 (discourse): a `stable` or `canonical` within-run anchor matching the surface-form family.
    - None apply -> `keep_null`.
- Reconsider outputs feed back as the `llm_reconsider` channel in REQ-033.
- Anti-abstention rule in Mode B: global ambiguity is not by itself a reason to return null. The resolver still ranks candidates; status routing handles uncertainty downstream.

---

### REQ-035 - Forward-cursor timestamp alignment

**As** the system
**I need** every mention and location event tied to a transcript segment without asking the LLM to produce timestamps
**So that** alignment is deterministic and free of LLM hallucination

**Acceptance:**
- The LLM is given an indexed segment-level transcript and emits mentions/events referencing segment indices (or spoken-text snippets).
- A post-processing step walks a forward cursor over the indexed segments and binds each mention/event to the segment whose text contains its spoken phrase.
- The cursor never rewinds within a run; this enforces monotonic ordering and matches the speaker's natural narration order.
- The timestamp assigned to a mention is the audio time of the **word** where its spoken phrase begins, read from whisper-timestamped's per-word timestamps - not interpolated by character position across a segment. A long transcript segment ("...grapevine and a peppermint and this alocasia...") covers many seconds and several plants; character interpolation cannot place a fast-listed plant within it. whisper-timestamped refines word timing with DTW on the model's cross-attention weights, which keeps offsets from smearing across silences - a misplaced timestamp would feed a wrong video frame to the locate stage. (Experiment E-14 chose it over whisper.cpp for exactly this; see journal 2026-05-16.)
- Mentions whose spoken text cannot be located forward of the cursor are flagged (parse warning) but retained, with a `null` segment ref; the resolver still scores them but the UI shows them without timestamp-derived placement.

---

### REQ-036 - Discourse memory

**As** the system
**I need** a within-run memory of plants the speaker has already named confidently
**So that** later vague or deictic mentions can inherit identity from earlier strong ones

**Acceptance:**
- Resolver builds discourse clusters over the mention stream as it processes mentions in order.
- Clustering uses Double Metaphone phonetic codes on normalised surface forms (after a glue-strip normalisation that removes leading/trailing fillers).
- Each cluster has members (mention IDs + their resolver outputs) and an anchor strength:
  - `tentative` - one member, any confidence
  - `supported` - any resolved member at `identification_confidence >= 0.7`
  - `stable` - 2+ members agreeing on identity, at least one at `>= 0.7`, OR 3+ members at any `>= 0.5`
  - `canonical` - structured-DB confirmation (GBIF or Wikipedia agrees) on top of `stable`
- Resolver consumes anchors at strength `supported` and above as the within-run `discourse` channel in the garden-context slot (REQ-033). It is one channel among the slot's three (the others are `known_genera` per REQ-039 and `known_corrections` per REQ-040).
- Discourse is per-run; cross-run plant linkage is the inventory layer's job (REQ-009).

---

### REQ-037 - Three-tier editor review UX

**As** a gardener
**I want** the editor to surface only the observations that actually need my attention
**So that** I'm not eyeballing rows the system already got right

**Acceptance:**
- Editor surfaces mentions in three tiers, derived from `plant_observations.status`:
  - **Glance pass** - `auto_confirm` rows, listed for skim. Sortable by location/time. One-click "looks wrong" demotes to review.
  - **Review queue** - `needs_review` rows, each showing top-3 candidates with per-channel evidence (LLM, GBIF, Wikipedia tile, PlantNet thumbnails, discourse anchor link, known-genera badge, known-corrections badge). User picks a candidate, types a different name, or marks "still unknown". Includes the bbox-redraw + PlantNet re-run path (REQ-005, REQ-013).
  - **Unknown queue** - `needs_id` rows, same affordances as review queue plus "still unknown".
- Picking any candidate in any tier writes the chosen identity to `plant_observations` and recomputes inventory (REQ-030).
- Tier assignment is derivable; no new fields beyond REQ-033.

---

### REQ-039 - Known-genera membership (garden context)

**As** a gardener
**When** I have already approved a plant in my inventory
**I want** the resolver to know that genus is in my garden so it prefers familiar genera over unfamiliar ones

**Acceptance:**
- Set of "known genera" is derived from the live inventory: distinct `genus` from `plants` where any non-superseded `plant_observations` row references that plant. Source of truth is the same inventory the dashboard shows; whatever the user has accepted into their garden counts (system-auto-confirmed-then-not-demoted, user-picked, user-typed, or manual-add).
- Resolver consumes it as the `known_genera` channel in the **garden context slot** (REQ-033 renamed slot, see REQ-036 for the slot definition).
- Scoring rule: membership is a tiebreaker between candidates with comparable text/image evidence, not a promoter. The channel cannot lift a candidate above the speaker's evidence ceiling (REQ-033 specificity rule).
- Worked example: speaker says something the resolver could parse as either `Callitris` or `Callistemon`. Text channels weakly support Callitris; image channel weakly supports Callistemon. If the user already has Callitris confirmed in the garden, the known-genera channel adds to Callitris's garden-context slot. With two slots hit (text + garden context) Callitris outscores solo-slot Callistemon and becomes the **top** candidate. Note: because the image slot still disagrees at genus level, the image-text disagreement rule (REQ-033) routes the observation to `needs_review`, not `auto_confirm` - known-genera decides the ranking, it does not bypass the disagreement gate. The observation auto-confirms only when no disagreeing image candidate exists.
- New genera enter the set the moment the user confirms the first observation; no friction.
- Surfaced in the editor: `GET /known-genera` lists the genera in the garden with observation counts. Read-only (derived from inventory).
- Implementation: small SQL view; no new tables.

---

### REQ-040 - Known-corrections memory

**As** a gardener
**When** I've corrected the same misidentification several times
**I want** the resolver to learn my correction so I don't keep redoing the same fix

**Acceptance:**
- A "correction event" is recorded every time the user performs an editor action that changes a system decision, regardless of what the system was going to do: picked a non-top candidate, typed a different name, or redrew the bbox and accepted the new PlantNet candidate. Each event captures the mention's normalised spoken form, its Double Metaphone phonetic code, and the chosen `(genus, species, cultivar)`.
- `known_corrections` table aggregates events by `(spoken_normalised, phonetic_code, chosen_genus, chosen_species, chosen_cultivar)`: stores `count`, `first_seen_at`, `last_used_at`.
- Resolver consumes it as the `known_corrections` channel in the **garden context slot**. Lookup is by phonetic code AND normalised surface form; matches contribute proportionally:
  - 1 correction: weak hint (small score contribution)
  - 2 corrections: stronger hint
  - 3+ corrections: strong signal; the corrected identity becomes the canonical mapping for that surface form in this user's vocabulary
- Even strong corrections still route the observation through `needs_review` on first auto-application so the user sees that the correction was applied (and can demote or remove the correction if it was a mistake).
- Cannot override the speaker's evidence ceiling (REQ-033 specificity rule). A correction of "geranium" -> `Pelargonium x hortorum` cannot reach cultivar level unless the speaker also said something cultivar-shaped.
- Worked example: user has corrected "geranium" -> `Pelargonium` 4 times across past runs. Next mention "geranium" gets a known-corrections channel contribution toward Pelargonium. Combined with PlantNet (image slot) image-slot evidence, the resolver routes the observation to review with Pelargonium as the top candidate rather than Geranium.
- Surfaced in the editor: `GET /known-corrections` lists pairs with counts, last-used dates, and a "Remove correction" button so the user can prune mistaken patterns.
- Storage: new `known_corrections` table (REQ-009 schema amendment).

---

### REQ-041 - Archive plants that are gone

**As** a gardener
**When** a plant has died, been removed, or is otherwise no longer in the garden
**I want** to archive it with a removal date so it stops showing up as current inventory but its history is retained

**Acceptance:**
- Archive is a presence state (REQ-017), not a deletion. The `plants` row, all `plant_observations`, mentions, and candidates stay intact.
- User-triggered from the editor: per-plant ("archive all locations") or per-(plant, location) ("archive this location only").
- Sets the presence state on the affected `plant_presence` rows to `archived`. Sets `removed_on` to the user-supplied date (default today).
- Archived (plant, location) pairs are excluded from "currently visible" dashboard counts and from biodiversity indices by default. A toggle on the dashboard surfaces them.
- The plant detail page (T-20) shows the archive in its presence breakdown and surfaces the `removed_on` date.
- Reversible: the user can un-archive (clears `removed_on`, presence recomputes from `last_seen`).
- A plant can be archived in one location while remaining visible in another (e.g. you removed the front-bed Brachychiton but the side-path one survives). State is per-(plant, location), not per-plant.
- Future ingests that mention an archived (plant, location) pair create a count_conflict if the spoken count differs, or auto-unarchive if a positive observation lands - the user is asked to confirm the un-archive on next dashboard load.
- Biodiversity at "all plants ever recorded" granularity includes archived plants weighted by `last_seen - first_seen` duration; default current-visibility excludes them.

---

### REQ-042 - Collection scorecard

**As** a gardener running a cultivated collection
**I want** my garden scored against the benchmarks botanical institutions use for living collections
**So that** I can see whether the collection is a curated *ex-situ* archive (a "micro-Kew") or just a hobbyist's yard, and what to improve

**Acceptance:**
- A dedicated `/scorecard` page presents the collection against institutional benchmarks. The dashboard shows a short summary of it (a few headline figures) with a link to the full page.
- Scored benchmarks, each shown as: the live value, a home-collector target, and the world-class institutional benchmark, with a pass / below-target status against the home target:
  - **Phylogenetic Families** - distinct botanical families (the Taxonomic Breadth family count, REQ-012). Home target `>= 20`; institutional benchmark `100+` (Arnold Arboretum).
  - **Pure Species share** - the percentage of plants that are true botanical species rather than cultivars or named hybrids. A plant counts as a pure species when it has a non-empty `species` and an empty `cultivar` (the resolver does not separately flag nursery hybrids; a non-empty cultivar is the available proxy). Home target `>= 40%`; institutional benchmark `50-80%` wild-sourced.
  - **Threatened Taxa** - count of plants whose IUCN Red List category is a threatened class (`NT`, `VU`, `EN`, `CR`, `EW`, `EX`). Home target `>= 3`; institutional benchmark `1000+`.
- IUCN Red List category per plant is sourced from **GBIF**, which mirrors IUCN status at `/species/{key}/iucnRedListCategory` - no API token, and `species/match` is a call the resolver already makes. Stored on the plant as `iucn_category` (the standard 2-letter code; GBIF's full-word categories are mapped to codes). A taxon GBIF has no IUCN status for contributes nothing to the count - expected coverage, not an error.
- The scorecard is descriptive, not a gate. Nothing in the pipeline depends on it.
- The page explains in plain language that the targets are aspirational benchmarks borrowed from botanical institutions, and that "pure species" is a proxy for wild provenance (the system cannot verify a plant's actual collection lineage).

---

### REQ-043 - Bulk re-attribute observations

**As** a gardener
**When** several observations under one plant were really a different plant (the resolver mislabelled them - e.g. three observations under a generic `Ficus` that are all `Ficus pumila`)
**I want** to re-attribute several observations to one corrected identity in a single action
**So that** I do not have to re-attribute each observation separately

**Status:** built 2026-05-17 (T-43).

**Reframed 2026-05-17.** REQ-043 was originally specified as bulk *plant-row* re-identify - folding several `plants` rows into one survivor via the merge machinery (`plant_merges`). It is now scoped as bulk **observation re-attribute**: it works at the observation level, the same operation as the single-observation re-attribute (REQ-013, `POST /observations/{id}/reattribute`), applied to several observations at once. No `plants` rows are folded or deleted. See journal Reversed decisions 2026-05-17.

**Acceptance:**
- The plant detail page's observations table has a checkbox per observation and one target-plant dropdown - the existing plants, the current plant excluded. (The route also accepts a free-text identity, as single re-attribute does, but the bulk UI offers the dropdown only.)
- Applying re-points every ticked observation's `plant_id` to the target plant (looked up or created via `get_or_create_plant`), sets `identification_confidence = 1.0` and `status = 'auto_confirm'`, exactly as single re-attribute does. A correction event is recorded per ticked observation that has a `mention_id` (REQ-040).
- Inventory is recomputed once over every affected location (REQ-030).
- The source plant may be left with zero live observations; that is expected and harmless - it is reachable from the all-plants list (`GET /plants`) and is not folded or deleted.
- The corrected identity is not held to the resolver's specificity ceiling (REQ-033) - this is a manual user correction, the user owns the call (consistent with single re-attribute, REQ-013).
- Out of scope: folding `plants` rows (that is pairwise merge, T-24 `POST /merge`, still unbuilt); automatic duplicate detection.

---

### REQ-044 - Collection recommendations (planned, not built)

**As** a gardener running a curated collection
**When** I look at the scorecard (REQ-042) and see a benchmark below target
**I want** concrete recommendations for improving it - including specific species worth adding
**So that** the scorecard tells me not just where I stand but what to do next

**Status:** planned future feature, not built. Builds on the scorecard (REQ-042).

**Acceptance (intended).** Two kinds of recommendation, both shown on `/scorecard` below the benchmark table:

- **Gap analysis from the collection's own data** (no external source - pure SQL):
  - Species with duplicate individuals (3+), with the count - heavy duplication of one plant is a curatorial-balance signal; thinning or rebalancing them spreads the collection wider.
  - Genus-only plants (no species) - identifying them to species sharpens every metric; lists them with a link to each plant's edit form.
  - Families represented by a single plant - candidates for adding depth.
  - Each gap names the benchmark it bears on and the direction it would move it.
- **Threatened-species suggestions** (sourced from GBIF, scoped to families the collection already holds):
  - For each botanical family already in the collection, suggest specific threatened species (IUCN category NT/VU/EN/CR) in that family that the collection does **not** yet have - via GBIF's family-children listing filtered to GBIF's IUCN Red List data (the same `iucnRedListCategory` source REQ-042 uses).
  - Scoping to families already held keeps suggestions realistic - it grows existing strengths rather than proposing a collection from scratch.
  - Suggestions are framed as **candidates worth researching**, not "acquire these": the system cannot know the gardener's climate, space, or local availability, and GBIF/IUCN do not carry growing requirements. The page says so.
- GBIF family-children results are cached in `lookup_cache` (a new channel), one lookup per family - re-running recommendations costs no network calls.
- Recommendations are descriptive guidance, not a gate; nothing in the pipeline depends on them.

### REQ-045 - Printable collection report (planned, not built)

**As** a gardener
**I want** a clean, printable report of my collection's current state
**So that** I can share or archive a point-in-time snapshot

**Status:** planned, not built. Does not depend on REQ-044 (recommendations) - scope narrowed 2026-06-21.

**Acceptance:**
- `GET /report` renders a read-only print-optimised page combining: the dashboard count tiles + curatorial diversity metrics (REQ-012), the taxonomic breakdown (REQ-063), and the threatened-taxa list (REQ-042).
- A print stylesheet hides nav, buttons, and editor chrome; the user prints to PDF from the browser.
- Dated at the top so a saved PDF is a clear point-in-time snapshot.
- No new server-side PDF dependencies - the browser handles PDF generation.

### REQ-062 - CSV export of all plants (planned, not built)

**As** a gardener
**I want** to download all plant data as a CSV file
**So that** I can analyse or archive the inventory in a spreadsheet

**Status:** planned, not built.

**Acceptance:**
- `GET /export/plants.csv` returns a downloadable CSV with one row per plant: genus, species, cultivar, common name, family, inventory count, observation count.
- Covers live inventory only (plants with at least one non-superseded observation), matching the `/plants` page scope.
- No new dependencies - stdlib `csv` module.

### REQ-046 - Transcript view page

**As** a gardener
**I want** to read the full transcript of an ingested walk-through
**So that** I can check what the recording captured and how it was understood

**Status:** built 2026-05-17 (T-47).

**Acceptance:**
- A read-only page showing one run's full transcript - the timestamped segments from `runs.transcript_json` (the whisper-timestamped output), each segment with its start time and text.
- Linked from the job detail page (`/jobs/{id}`): a "View transcript" link to the job's run. The job already carries `run_id`.
- Read-only - the original transcript is a locked audit field (REQ-013); the page never edits it.
- Optionally, each segment links to the mentions that fall within it, so the transcript doubles as an index into the per-mention detail pages.
- If a run has no transcript (e.g. a failed/early-stage job), the page says so rather than erroring.

---

### REQ-047 - Multiple gardens (planned, not built)

**As** a gardener with more than one property
**I want** to keep a separate inventory for each garden
**So that** plants, zones, and runs from one property are not mixed with another

**Status:** planned future feature, not built. v1 is single-garden: one `db_path`, a global `garden_area_sqm`, no `garden` table, no garden id on any row.

**Acceptance (intended).** Two candidate models, the choice deferred to when the task is picked up:

- **One DB file per garden** - each garden is its own `garden.db`. The app switches which file it opens; a garden-management screen creates and selects gardens. Per-garden config (name, `garden_area_sqm`) moves from env vars into a config table inside the DB so it travels with the garden. Fits the current architecture - one DB already is one garden implicitly - and pairs with REQ-048 (an exported garden is a DB file).
- **Multi-garden in one DB** - a `gardens` table; every `runs` / `locations` / `plants` row carries a `garden_id`; a garden picker in the top nav scopes every page. Touches nearly every query and route.

---

### REQ-048 - Export a garden as an offline phone viewer

**As** a gardener with a populated inventory
**I want** a self-contained copy of the garden I can browse on my Android phone
**So that** I can see what is in the garden while standing in it, with the Spark powered off or out of range

**Status:** being built 2026-07-12 (T-81). The user runs it on an Android phone and wants the dashboard-level view - zones and the diversity/scorecard metrics - as much as the plant list.

**Grounding fact:** the web app's routes never call the LLM. Browsing, the dashboard, the scorecard, and the review queues are pure DB reads. Only the ingest pipeline (transcribe / parse / resolve) and PlantNet re-identification need the LLM. A populated `garden.db` is therefore fully browsable with no LLM and no PlantNet key. The biodiversity metrics and scorecard are pure functions of the inventory rows (`biodiversity.metrics`, `biodiversity.scorecard`, `biodiversity.zone_counts`) - they can be computed once at export time and frozen into a data file.

**Decision (resolves the deferred choice):** the **static export** shape, not the "ship the DB + run the app in read-only mode" shape. The export is a folder of static files that opens in a phone browser as a Progressive Web App (PWA) - no Python, no server, no LLM on the phone. This was chosen over the app-mode shape because the target is a phone with the Spark off; a static bundle plus a service worker is fully offline, whereas the app-mode shape needs the recipient to run Python and keep the Spark reachable. It also satisfies "read-only" by construction: static files have no write path back to the garden.

**Acceptance.**
- A CLI command `garden export-viewer [--out PATH]` writes a self-contained `viewer/` folder (default `output/viewer/`). The command is a pure read of `garden.db`, `data/frames/`, and `data/uploads/` - it never writes to the database or runs the pipeline, so the NO RE-INGEST rule does not apply to it.
- The folder is an installable offline PWA: `index.html` + a self-hosted vanilla-JS app (no framework, no external CDN - everything self-hosted, matching the self-hosted-fonts convention), a `manifest.webmanifest` with icons so Android offers "Add to Home Screen", and a `sw.js` service worker. The service worker caches the app shell, `data.json`, and fonts **atomically** (they must all succeed for the app to work), and caches the images **individually and best-effort** - both up front and as they are viewed - so an interrupted first load or one failed image request does not discard the whole cache. Once the background image download finishes (or the user has scrolled through the list), the viewer works with no network. The home-screen icon defaults to a generated botanical glyph; a `--icon PATH` supplies a custom image, centre-cropped to a square.
- **Data** is a single `data.json` snapshot computed at export time, holding: the collection count tiles (genera / species / cultivars / plants / zones), the three curatorial diversity metrics (`biodiversity.metrics`), the scorecard summary figures (`biodiversity.scorecard`), every zone with its per-zone counts (`biodiversity.zone_counts`) and its plant list, every live plant with taxonomy, family, **order** (derived from family via the APG IV reference), **native regions**, a **monotypic-genus flag**, IUCN category, per-zone counts, and its snapshot image ids, and a **`reports` block** carrying the analytical views (full scorecard benchmark table, the taxonomy breakdown - deepest genera, monotypic genera, family-coverage-by-order - the native-region grouping, and the threatened-taxa list). Plants with no live observation are excluded, matching `/plants` (T-56). The report structures are computed by a shared `reports.py` module that the web `/scorecard`, `/diversity/taxonomy`, `/diversity/regions`, `/scorecard/threatened`, and `/report` routes also use, so the phone reports match the web app exactly. No PlantNet key or other secrets are written to the bundle - only the garden area value, since it drives the density metric already shown on the dashboard.
- **Images** are compressed for the phone: for each plant, the snapshot is resolved the same way the live app resolves it (`frames.plant_frame_refs` - pinned user photo > chosen thumbnail > most-recent framed observation), then the source JPEG (from `data/frames/` or `data/uploads/`) is re-encoded to two WebP sizes - a 320 px thumbnail for lists and a 640 px image for the plant detail view. Each zone also gets one 640 px WebP banner from its own snapshot (`frames.zone_frame_refs`), for the zone cards and the home specimen strip. A plant or zone with no resolvable source image has no image in the bundle and the viewer shows a pressed-leaf placeholder. Measured on the live dataset (~269 plants, 9 zones), the image bundle is roughly 20 MB.
- **Typography** ships with the bundle: the same self-hosted faces as the main app (Fraunces display, Inter body, DM Mono for data/labels) are copied into `viewer/fonts/` and referenced by `@font-face`, so the viewer looks styled offline with no font CDN. The visual identity is a herbarium-plate treatment (warm paper ground, foliage + bark accents, a serif display face), not a flat single green.
- The viewer is **read-only**: four tabs - Garden (a specimen-photo strip, count tiles, the three metrics, scorecard summary), Zones (each zone as a photo-banner card, its counts, its plants), Plants (searchable list, tap to a detail card with the full classification lineage Order->Family->Genus->Species, native-range chips, a monotypic-genus chip, per-zone counts, and the 640 px image), and Reports (the full scorecard table, threatened taxa, deepest genera, monotypic genera, native regions, and families-by-order coverage). Client-side name search only. No forms, no POST, no ingest, no edit controls.
- **Refresh is manual**: re-running `garden export-viewer` regenerates the folder; the user reloads it on the phone to update. There is no live sync to the Spark (that would defeat the offline goal).
- An acceptance test runs `export-viewer` against a seeded temp DB and asserts the folder is created with `index.html`, `data.json` (valid JSON with the expected top-level keys), `manifest.webmanifest`, and `sw.js`, and that a plant with a resolvable frame gets thumbnail and detail WebP files.

Interlocks with REQ-047: under future multi-garden, one exported viewer corresponds to one garden's DB file.

---

### REQ-049 - User photos on observations

**As** a gardener
**I want** to attach my own photos to a specific sighting of a plant
**So that** the record carries a real photo I took, captured across seasons

**Status:** planned 2026-05-20.

**Grounding facts.**
- The schema has no individual-plant identity. The smallest unit that can carry a photo is `plant_observations` - one row per sighting per ingest run. `(plant_id, location_id)` is the closest stable proxy for "the same plant in the same place across runs", used today by `plant_presence` and `inventory_state`.
- Each observation already has a video-frame crop (the VLM bbox) via `placements`; that crop is the current snapshot source (see REQ-012, T-60).
- The plant detail page (`/plants/{id}`) iterates a plant's observations; the snapshot picker in `garden_inventory/frames.py` reads one `thumbnail_observation_id` per plant and per zone.

**Acceptance.**
- A new table `observation_photos(id, observation_id FK plant_observations(id), file_path, captured_at, uploaded_at, is_pinned_for_plant)`. `captured_at` comes from the file's EXIF `DateTimeOriginal` when present, else from `uploaded_at`. `is_pinned_for_plant` is a boolean - at most one pinned photo per plant.
- An upload form on `/mentions/{id}` accepts an image file. The file is written to `data/uploads/observation_photos/`; the row is inserted with the observation id derived from the mention. The mention editor lists the observation's existing user photos with a delete action and a "Pin for plant snapshot" action.
- The plant detail page (`/plants/{id}`) gallery merges the plant's `observation_photos` (across all observations of that plant) with the existing video-frame crops, sorted by date - `captured_at` for user uploads, run created_at for video crops.
- The plant snapshot picker prefers a pinned user photo when one exists for the plant; otherwise it falls back to the existing `thumbnail_observation_id` / most-recent-framed-observation behaviour. Zone, dashboard, scorecard, and regions snapshots use the same picker.
- Pinning a photo for a plant unpins any previously-pinned photo for that plant (single pin per plant).
- Out of scope: per-individual photo tracking (the schema does not model individuals - REQ-049 photos are bound to an observation, not to a specific tree). Cross-observation photo galleries are reconstructed at read time by joining on `plant_id`.

---

### REQ-050 - Bounding box on manual-add before PlantNet

**As** a gardener adding a plant the pipeline missed
**I want** to draw a box around the plant in my uploaded photo before identifying it
**So that** PlantNet gets a tight crop and returns useful candidates rather than noise from a wide bed

**Status:** planned 2026-05-20.

**Grounding facts.**
- Ingested observations already have a redraw + re-run-PlantNet flow keyed on `placements.mention_id` (T-27a, `redraw_bbox.html`, `/observations/{id}/save-bbox` and `/redraw-bbox`).
- Manual-add today posts the *whole* uploaded photo to `pipeline.plantnet.run.identify`. A wide-bed photo with several species in frame returns mixed candidates.
- Manual-add already creates a synthetic mention (journal 2026-05-19), so a `placements` row can hang off it the same way an ingest mention's does.

**Acceptance.**
- After photo upload on `/manual-add`, before any PlantNet call, the user can choose "Identify whole photo" (the current one-click path) or "Draw a box first" (the new path).
- The "Draw a box first" path reuses the existing redraw canvas - drag a rectangle on the staged photo, save the four normalised floats.
- The saved bbox is persisted as a `placements` row tied to the manual-add observation's mention. The placement `source` is `manual` (the value the existing T-27a redraw uses for hand-drawn boxes; the `placements.source` enum is `vlm | fallback | manual`).
- When the user then runs Identify, the upload is cropped by the bbox (Pillow) and the crop is sent to PlantNet. Manual-add does not persist PlantNet candidates today, so the `bbox_source` distinction on `plantnet_candidates` is not used by this flow.
- Re-opening the manual-added observation later shows its bbox the same way an ingested observation does - the redraw page works against the manual mention.
- Out of scope: a separate "bbox required" gate. The whole-photo path stays available; choosing a box is the user's call when the photo demands it.

---

### REQ-051 - Settings page for per-installation values

**As** a gardener
**I want** one place in the UI to set the garden area and (optionally) my PlantNet API key
**So that** the values are not buried in environment variables and the app can prompt me when they are missing

**Status:** planned 2026-05-20.

**Grounding facts.**
- `garden_area_sqm` is currently env-only (`GARDEN_AREA_SQM`); it is needed for the species-density metric (REQ-012) and was effectively dormant after the dashboard simplification - REQ-052 brings it back as a scorecard row.
- `plantnet_api_key` is currently env-only (`PLANTNET_API_KEY`); the planned bundled viewer (REQ-048) needs the recipient to be able to enable PlantNet without editing a file.
- Both values are per-installation rather than per-observation or per-plant. Today they live alongside the one DB; under future multi-garden (REQ-047) they will naturally travel with the garden's DB.

**Acceptance.**
- New `app_settings` table - one row keyed by setting name, stores text values. Initially holds `garden_area_sqm` (number-as-text) and `plantnet_api_key` (text). Schema is `(key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)`.
- `GET /settings` renders a form for both values. Empty inputs mean unset.
- `POST /settings` writes both values; empty string clears.
- `garden_area_sqm` is read from `app_settings` on every request that needs it (`biodiversity.metrics`, the new scorecard row). The env var `GARDEN_AREA_SQM` is removed; the DB value is the single source of truth. First-run default is unset.
- `plantnet_api_key` is read from `app_settings` on every PlantNet call site. The env var `PLANTNET_API_KEY` is removed (a one-time migration moves the existing dev value into `app_settings` on the first run after the migration).
- The Settings link sits in the top navigation.
- Out of scope: multiple user settings, per-garden settings (deferred to REQ-047), settings versioning.

---

### REQ-052 - Species density on the scorecard

**As** a gardener
**I want** to see how my collection's species-per-square-metre compares with institutional ex-situ collections
**So that** the curatorial intensity of the garden has a numeric reading

**Status:** planned 2026-05-20.

**Grounding facts.**
- Today `garden_area_sqm` is computed into `biodiversity.metrics()` as `density_per_sqm` but no template renders it - the value flows to nothing.
- Domestic ex-situ collections (greenhouse + bonsai + intentional bed) run densely because the cultivated area is small; institutional botanical gardens spread far fewer species per m² because they include paths, lawns, and large-canopy trees over hectares.
- Comparable published institutional figures (taxa counts divided by cultivated grounds area): RBG Kew ~50,000 taxa over ~132 ha (~0.038 species/m²); RBG Edinburgh ~13,500 taxa over ~28 ha (~0.048); Cambridge UBG ~8,000 taxa over ~16 ha (~0.05). Domestic ex-situ collections are not directly comparable - a higher density figure is mechanical (less area), not better or worse, so this row is *informational only*, not scored.

**Acceptance.**
- `biodiversity.scorecard()` includes a new benchmark row with key `density`, label "Species density".
- Value: `n_species / garden_area_sqm`, formatted as `f"{value:.2f} species/m²"`. When `garden_area_sqm` is unset (REQ-051 not yet filled in), value is `"-"`.
- The row's `met` field is `None` (no verdict). The scorecard renders an em-dash (or equivalent neutral marker) instead of the green tick / red cross.
- `institutional` reference text on the row: "Kew ~0.04, Edinburgh ~0.05, Cambridge ~0.05 species/m² (institutional ex-situ figures). Domestic collections run far higher because cultivated area is much smaller."
- When `garden_area_sqm` is unset, the row's `note` text invites the user to fill it in on the Settings page.
- Out of scope: zone-level density, plant-density (individuals/m²) variants.

---

### bonsai-collection

### REQ-053 - bonsai-collection: a sibling app for tracking individual bonsai trees

**As** a bonsai keeper
**I want** an inventory app that treats each tree as an individual (not a species count)
**So that** I can record per-tree history, pot, photos, and work-done across rewalks of the same collection

**Status:** planned 2026-05-20.

**Audience and contrast with garden-inventory.** garden-inventory models a cultivated property as `(taxon, zone, count)` triples - one row per species per zone. A bonsai collection breaks that model: each tree is a specific living individual with its own pot, age, provenance, styling history, and time-series of work done. A bonsai keeper rewalks the same collection every few months and the *output of an ingest* is not a new inventory - it is fresh observations on known trees plus the occasional new tree.

**Substrate.** Sibling Python package `bonsai_collection/` in the same repo as `garden_inventory/`. Both packages import `pipeline/` (transcribe / parse / resolve / locate / validate). The pipeline becomes the shared substrate; per-domain prompts and the inventory layer above the pipeline diverge. No code is shared between the two app layers - the schema, routes, templates, and editor mechanics differ enough that reuse would be more cost than benefit. The lift the shared substrate requires is a small refactor pass in `pipeline/` to verify it makes no garden-specific assumptions (zones, species observations, presence states).

**Grounding facts.**
- The schema diverges meaningfully. The bonsai variant has a real `trees` table where each row is one living organism; identity is the central key.
- VLM-based image matching against per-tree reference photos is the rewalk identity mechanism. The spoken hint ("the Trident") narrows candidates by genus/species first; the VLM picks the individual from the small candidate set.
- PlantNet stays available as a fallback identity channel for trees whose species the keeper is unsure of, but it is not the primary identifier.
- The hardware story (DGX Spark, local llama.cpp Gemma 4, whisper-timestamped) is identical. The bonsai app reuses these directly.
- The bonsai app inherits REQ-051 (`app_settings`) for per-installation values like PlantNet API key.

**Out of scope (v1).**
- Sharing data between gardens and bonsai collections - the two apps are independent.
- Visual matching of individuals across species (the VLM matcher is narrowed by spoken hint; no general re-id model).
- Sale / loan / show tracking beyond a "sold" log entry.
- Multi-user / authorisation.
- Auto-watering integrations.

---

### REQ-054 - trees schema with a fixed spine + attribute bag

**As** a bonsai keeper
**I want** a per-tree record that has the few fields the system actually uses plus an open-ended attribute bag
**So that** the schema does not force a fixed shape on data that varies between collections

**Status:** planned 2026-05-20.

**Grounding facts.**
- The system itself needs a small set of fields: enough taxonomy for VLM narrowing (genus, species, cultivar, family) and enough identity for the matcher (a display label + a reference photo).
- Everything else - acquisition date, source, price, age, styling history, soil mix preference - varies between keepers and between collections. A fixed column per field bakes one keeper's vocabulary into the schema; a key/value bag does not.
- The trade-off is documented in the journal entry 2026-05-20: queries on attribute-bag fields are harder, type safety is the app's job, no foreign-key safety for attributes that reference other rows.

**Acceptance.**
- `trees(id, label, genus, species, cultivar, family, current_pot_id, reference_photo_id, created_at, archived_at)`. The columns the system needs to function are real columns; nothing else lives here.
- `tree_attributes(tree_id, key, value, value_type, updated_at, PRIMARY KEY (tree_id, key))`. One row per `(tree, key)`. `value_type` is one of `text | number | date | boolean` so the editor can render the right input and queries can cast when needed.
- The tree editor renders the spine columns as named fields and the attribute bag as a key/value table with an "Add field" button. The user picks the type when adding a new key; subsequent edits keep the type.
- Reading "what attributes does this tree have?" is one query keyed on `tree_id`. Reading "which trees have attribute X?" is one query on the `(key, value)` columns.
- Out of scope: typed columns for any attribute (forces a migration per category); a JSON column for the whole bag (loses per-key indexing).

---

### REQ-055 - Pots as an independent entity with repot history

**As** a bonsai keeper
**I want** to track pots as their own records with their own metadata and history
**So that** a repot moves a tree to a different pot row rather than overwriting fields, and a pot survives the tree

**Status:** planned 2026-05-20.

**Grounding facts.**
- A pot has independent identity. It may outlive its current tree, be on loan, sit empty in storage, or hold a different tree later.
- Pot metadata (maker, country, era, mark/seal, dimensions) varies and is sometimes unknown; an attribute bag pattern fits pots too.
- Repotting is a discrete event with its own date and notes. It needs its own row; folding it into a column on `trees` loses the history.
- "Pot mark database" lookup will be added later if a queryable source exists; v1 just stores the mark text and the user can search their own pots.

**Acceptance.**
- `pots(id, maker, country, era, mark, dimensions_cm, photo_id, created_at, archived_at)`. The columns the UI surfaces directly.
- `pot_attributes(pot_id, key, value, value_type, updated_at, PRIMARY KEY (pot_id, key))`. Same pattern as `tree_attributes` for anything beyond the spine (kiln, signature, provenance).
- `repots(id, tree_id, pot_id, repotted_at, soil_mix, notes, created_at)`. One row per repot event; the most-recent row's `pot_id` matches `trees.current_pot_id`.
- A pot can exist with no current tree (`trees.current_pot_id` is nullable).
- Out of scope (v1): pot mark lookup against an external database; pot photo gallery beyond a single `photo_id`; selling / loan tracking.

---

### REQ-056 - Log entries with parsed categories

**As** a bonsai keeper
**I want** the spoken commentary on a walkthrough to land as dated log entries against the right tree, tagged with the action category
**So that** the rewalk's commentary becomes a queryable record - "what was done to this tree this year" reads cleanly

**Status:** planned 2026-05-20.

**Grounding facts.**
- The keeper says things like "fed this with Green Dream last week", "pruned the apex", "wired the lower branches", "looks healthy". Each is a log entry on a specific tree.
- The category vocabulary is settled - feed / prune / style / repot / defoliate / wire / water / pest / health / acquired / sold / note - and worth pinning in one place rather than scattered through the prompt and the editor.
- The parse stage should attempt category extraction (the LLM picks a category and the body text); when no category fits confidently, the entry lands as `note` with the spoken text and the editor's re-tag dropdown lets the user fix it.
- Parsing intent vs action is hard. "Needs a repot next year" is intent, not action; the parser should resist creating a log entry for future intent. The prompt makes this explicit.

**Acceptance.**
- New file `bonsai_collection/log_categories.json` is the single source of truth for category keys, display labels, and parse cue examples. Shape: `{"categories": [{"key": "...", "label": "...", "examples": [...]}, ...]}`. The MVP categories are listed in the journal entry 2026-05-20.
- `log_entries(id, tree_id, entry_at, kind, body, photo_id, run_id, mention_id, created_at)`. `kind` is one of the category keys; `entry_at` is the entry's effective date (the keeper's "last week" parsed against the run date, falling back to the run date); `run_id` and `mention_id` are nullable so manual log entries are allowed.
- The bonsai parse prompt loads the categories JSON at startup and renders each category's `label` and `examples` into a section the LLM consults. Adding a category requires no prompt change.
- The log editor renders a `kind` dropdown populated from the same JSON. Re-tagging an entry updates `kind`; no schema migration.
- The parser may emit `kind = "note"` for an utterance that does not fit any category. The editor flags `note` entries so the user can re-tag in bulk.
- A repot log entry is the human-readable record of a repot; it does NOT create a `repots` row by itself. The user creates the structured repot from the repot screen, and the system links the two by `mention_id` where possible.
- Out of scope (v1): structured action parsing (which branch, which tool, what wire gauge); auto-generation of `repots` rows from `repot` log entries.

---

### REQ-057 - Tree photo gallery with a chosen reference image

**As** a bonsai keeper
**I want** many photos per tree from different perspectives, with one flagged as the canonical reference image
**So that** the gallery captures the tree across seasons and styling stages, and the VLM matcher has a stable reference to compare against

**Status:** planned 2026-05-20.

**Grounding facts.**
- A bonsai is documented from multiple angles - front, back, sides, deadwood, nebari, pot detail. One photo per tree is too restrictive.
- The VLM matcher (REQ-058) needs a single canonical image per tree to compare against. Multiple references would explode the compare cost; the user picks one.
- After a walk, many frames bind to one tree (the user walks around it). The user should be able to pick the keepers from that haul rather than the system silently keeping everything.

**Acceptance.**
- `tree_photos(id, tree_id, file_path, captured_at, perspective, source, run_id, is_reference, created_at)`. `perspective` is freeform text (`front`, `back`, `nebari`, ...). `source` is `ingest` (extracted from a walk) or `upload` (added by hand). `is_reference` is a boolean - at most one per tree, enforced by app code (the table-level partial unique index does the heavy lifting where SQLite allows).
- The tree detail page renders a gallery sorted by `captured_at`, with the reference image first and a "Set as reference" action on each other photo.
- Photos uploaded directly bypass the walk and land with `source = 'upload'` and a captured_at default of upload time (EXIF when present, same helper as `garden_inventory.image_resize`).
- A photo can be deleted; if the deleted photo was the reference, the most-recent remaining photo for that tree is promoted to reference.
- Out of scope (v1): pot-only photos as their own row (covered by `pots.photo_id`); photo crops; photo annotation overlays.

---

### REQ-058 - Walkthrough mechanic and VLM identity matching

**As** a bonsai keeper
**I want** to walk the collection on video the same way garden-inventory does, and have the system match each spoken tree to the existing tree it refers to
**So that** rewalks add observations to known trees rather than creating duplicates, while genuinely new trees are flagged for naming

**Status:** planned 2026-05-20.

**Grounding facts.**
- The mechanic is unchanged from garden-inventory: record a walk, the pipeline transcribes / parses / locates the VLM bbox / writes inventory.
- What differs is the *write* step. Garden ingests write new `(plant, zone)` rows. Bonsai ingests write a `tree_observations` row against a *known* tree where possible, and only create a new `trees` row when no match is found.
- The matcher chain is: spoken identity narrows by genus/species, VLM compares the bbox crop to the candidate set's reference photos, the best-scoring candidate above a floor is the match. No candidates pass the floor → a new-tree candidate is queued for naming (REQ-059).
- First walk has no references - every tree is a new tree, named by the keeper, and the first walk's chosen frames become the initial reference photos.

**Acceptance.**
- `tree_observations(id, tree_id, run_id, observation_ts, vlm_match_confidence, plantnet_match_confidence, status, created_at)`. One row per (tree, walk). `status` is `auto_confirm | needs_review | needs_id` - same vocabulary as garden's plant_observations.
- Pipeline writes one `tree_observations` row per resolved tree per walk, linking to the existing `trees.id` where the matcher found one, and to a freshly-inserted `trees.id` otherwise.
- The VLM matcher has its own prompt at `bonsai_collection/prompts/match.md` that compares one bbox crop to a candidate set of reference images and returns a per-candidate score + best-match key.
- A spoken identity that fails the spoken-narrow step (no genus/species pre-filter) falls back to comparing against all reference photos within a hard candidate cap (e.g. 12). Above the cap, the resolver emits `needs_review` rather than guessing.
- The first walk into a collection with no existing trees treats every parsed mention as a new tree; no VLM match attempted.
- Out of scope (v1): visual matching without a spoken hint; cross-collection matching; matching across runs by audio voiceprint.

---

### REQ-059 - Per-tree image-selection UI after a walk

**As** a bonsai keeper
**I want** to see one card per tree from a walk - with every frame that bound to that tree and any new-tree candidates - and pick which photos to keep
**So that** the gallery does not silently accumulate every frame, and new trees get named at the same moment

**Status:** planned 2026-05-20.

**Grounding facts.**
- After a walk, `tree_observations` rows exist for matched trees and new-tree candidates. Every parsed mention has a placement (bbox crop) which is a candidate photo for the tree.
- A walk produces many frames per tree - the keeper circles each tree commenting. Without a curation step the gallery accumulates noise; with one, the gallery stays meaningful.
- Naming a new tree at curate time keeps the workflow tight - no follow-up trip back to a "name the unknown trees" page later.

**Acceptance.**
- After a walk's ingest finishes, `GET /walks/{run_id}/curate` renders one card per `tree_observations` row from that run. Matched-tree cards show the existing tree's label and reference; new-tree cards show a "name this tree" form (label, genus, species, cultivar - PlantNet identify available if a key is set).
- Each card lists every frame the locate stage bound to that tree (the bbox crops). Each frame has a "keep" toggle (default off) and a "set as reference" action.
- `POST /walks/{run_id}/curate` writes `tree_photos` rows for kept frames; promotes a chosen frame to reference (clearing the prior reference); finalises new-tree cards by inserting their `trees` row and re-keying their tree_observations row to it.
- An unfinished curate step is reachable from `/walks/{run_id}` until completed. The dashboard surfaces a banner: "1 walk awaiting curation".
- Out of scope (v1): bulk-promote ("keep front-perspective from every card"); cross-walk de-dup; auto-pick the best frame by VLM quality score.

---

### REQ-060 - Manual log entries, single and bulk

**As** a bonsai keeper
**I want** to record log entries against one tree or many trees at once, without recording a walk
**So that** between-walk work (a Tuesday afternoon feeding all the pines, a single pruning session) becomes part of the record without the overhead of an ingest

**Status:** planned 2026-05-20.

**Grounding facts.**
- The keeper does work between walks. Without a manual route the only way to log a feeding session would be to record a video of it - friction that loses entries.
- Single-tree manual entries (prune, style) and multi-tree bulk entries (feed, water, pest treatment) have different shapes; one form can't comfortably do both.
- Manual entries reuse the same `log_entries` table and the same `log_categories.json` vocabulary as parse-driven entries. The only difference is that `run_id` and `mention_id` are NULL on manual entries.

**Acceptance.**
- `GET /trees/{id}/log/new` renders a single-entry form: kind (dropdown from the categories JSON), entry_at (date input, defaults to today), body (textarea), optional photo upload.
- `POST /trees/{id}/log` inserts one `log_entries` row with `run_id` and `mention_id` left NULL. Returns to the tree's detail page.
- `GET /log/bulk` renders the bulk form: tree pickers (multi-select with checkbox per tree, with a search/filter), kind, entry_at, body. No photo on bulk - a photo belongs to a single tree, not many.
- `POST /log/bulk` inserts N `log_entries` rows, one per picked tree, with the same kind / entry_at / body. Returns to the bulk form with a confirmation banner ("Logged feed for 14 trees").
- An entry created by either path is indistinguishable from a parse-driven entry in the editor and on the tree detail page - they sort and re-tag the same way.
- Out of scope (v1): templates ("repeat this entry every two weeks"); recurring schedules; bulk delete / bulk re-tag.

---

### REQ-061 - Manual tree add

**As** a bonsai keeper
**I want** to add a new tree to the collection without recording a walk
**So that** a new acquisition is in the system the moment I bring it home, not the next time I walk the bench

**Status:** planned 2026-05-20.

**Grounding facts.**
- Today's REQ-058/059 only create new `trees` rows as a side effect of an ingest (resolver creates a row when no match passes the floor; the curate step finalises new-tree candidates). That excludes the common case of bringing a new tree home between walks.
- A tree without a reference photo is awkward (the gallery shows a placeholder, the matcher has nothing). Asking for a photo on create is friction the user accepts because they are adding the tree deliberately.
- A tree without a current pot is technically allowed by REQ-055 (`trees.current_pot_id` is nullable), but a real bonsai is always in a pot - the form should let the user pick an existing pot or create one inline.

**Acceptance.**
- `GET /trees/new` renders the create form: label (required), genus / species / cultivar / family (optional spine fields), photo upload (optional, becomes the first `tree_photos` row with `is_reference = 1` and `source = 'upload'`), current_pot_id picker with a "new pot" link to `/pots/new?return_to=/trees/new`.
- `POST /trees` inserts one `trees` row, the photo if present, and returns to the new tree's detail page so the user can add attributes / log entries.
- A new tree with no photo is allowed; the next walk's curate step will offer to make a frame its reference.
- A new tree with no pot is allowed; the user can repot it later.
- Out of scope (v1): PlantNet identify on the photo at create time (the user knows what they bought; PlantNet on first upload can come back as a later enhancement); inline pot creation in the same form (a separate page is fine).

---

### garden-inventory (cont.)

### REQ-038 - Pipeline directory as source of truth

**As** the maintainer
**I want** one canonical location for the production parse + resolve code
**So that** future work amends pipeline behaviour without grepping experiment directories

**Acceptance:**
- `pipeline/` holds the production parse, resolve, discourse, prompts, eval, and PlantNet stage runner.
- `experiments/` is retained for evaluation history and ad-hoc work but is no longer the source of truth; production reads do not depend on it.
- The runner `pipeline/test.py` drives the canonical end-to-end run (parse + PlantNet + resolve + carry + eval).
- The legacy `experiments/E-01/outputs/` transcript path is read-only input to the pipeline until a project-root `data/` directory replaces it.

---

### REQ-062 - Monotypic-genera diversity view

**As** the collector
**I want** a page listing the plants I hold whose genus is monotypic worldwide
**So that** I can see how much of my collection sits in single-species genera - a curatorial-interest signal a flat plant table cannot surface

**Definition:** a genus is *monotypic* when it contains exactly one accepted species worldwide. This is a property of the genus in global taxonomy, not of the collection - a genus stays monotypic regardless of how many of its species the collection holds. (This is distinct from "genera the collection happens to hold one species of"; that is not what this view shows.)

**Acceptance:**
- Each plant's genus carries a `genus_species_count` - the number of accepted species in the genus worldwide. Source: POWO genus record, counting `childNameUsages` of rank `SPECIES` with `taxonomicStatus = Accepted`. Cached per genus in `lookup_cache` (channel `powo_genus`); stored on the plant alongside `family` / `native_regions` / `iucn_category`.
- The count is filled by the same enrichment path as the other taxon fields: automatically for new plants at write time, and via the one-off `enrich_all` backfill for existing plants. A genus POWO has no accepted-species data for leaves the count NULL (unknown), not zero.
- `GET /diversity/monotypic` lists the live-inventory plants whose `genus_species_count = 1`, deduplicated per plant, as a single flat table (thumbnail, genus, plant, common name) sorted by genus then name - not one heading + table per genus, since a one-species-per-genus set is almost all single-plant genera and the per-genus heading just repeated the binomial. The heading states the distinct-genus count. Cryptomeria's several cultivars simply appear as adjacent rows sharing the genus column.
- The monotypic genera are reachable both at this standalone URL and as a section of the taxonomy breakdown page (REQ-063). The dashboard no longer carries a dedicated Monotypic tile - the Taxonomy tile (REQ-063) is the diversity-block entry point, and the monotypic count is shown within the breakdown.
- A genus with NULL count is treated as not-yet-known and excluded from the list, not counted as monotypic.

---

### REQ-063 - Taxonomic breakdown page

**As** the collector
**I want** one page that shows the taxonomic shape of the collection - its family spread, where it runs deep, and where it is rare
**So that** I can read the collection's breadth-vs-depth at a glance rather than inferring it from scattered count tiles

**Acceptance:**
- `GET /diversity/taxonomy` presents three stacked sections, each computed from the live inventory (`_inventory_rows`, `visible_only=False`, `min_conf=0.0`):
  - **Family coverage** - the collection's families grouped by their APG IV order (roughly by relatedness), shown last on the page. Source: a bundled `garden_inventory/data/apg_orders.json` reference of order -> families. Each order the collection reaches is a card; its families are cells shaded by plants held (heat = count relative to the largest held family), with the order's relatives the collection lacks shown as faint "absent" cells. Orders the collection holds nothing in are listed beneath as "orders not represented" - the missing branches. A held family absent from the reference is folded into an "Other / unplaced" card, never dropped. Families with `NULL` family are omitted. Each held family cell links to `/plants?family={name}` - the plant list filtered to that family (the list gained an optional `family` query param). Absent-family cells and the gap-order chips link out to the corresponding Wikipedia article (`en.wikipedia.org/wiki/{name}`, new tab) so an unfamiliar family or missing order can be looked up. This replaces an earlier flat family list / bar chart (the distribution alone was not actionable - journal 2026-06-04).
  - **Deepest genera** - genera the collection holds two or more *species* of, ranked by species-held count descending. Each lists the species held. The `Unidentified` sentinel and genus-only plants (no species) are excluded.
  - **Monotypic genera** - the REQ-062 set (genera with `genus_species_count = 1`), shown here as a section as well as at its own `/diversity/monotypic` URL.
- Each section heading carries its own count (e.g. "Families (62)", "Deepest genera (32)", "Monotypic genera (13)").
- The dashboard's diversity block replaces the Monotypic tile with a **Taxonomy** navigation tile linking to this page. It is a link cell (a distinct dashed-border tint, an arrow glyph instead of a number) - not a metric, since the family count is already shown by the Families tile next to it. The standalone `/diversity/monotypic` page and its heading are unchanged.
- Pure read-only aggregation over existing columns - no enrichment, no new schema, no pipeline run.

---

## Non-goals (v1)

- Multi-user / authentication
- Cloud hosting
- Non-English transcription
- Real-time / live processing during recording
- Mobile app (web app via Tailscale is enough)
- Plant health diagnosis (just identification and inventory)
- GPS / location services - phone GPS is too imprecise for sub-30 m garden zones, unreliable indoors (greenhouse, garden room), and would leak the user's home location into the DB. Spoken cues + manual rename are more accurate at this scale. Revisit if multi-site or citizen-science use cases arrive.
- Cross-segment plant tracking (a single label following a plant as it moves across frames). Labels are tied to the moment of speech (REQ-008), not the on-screen object.
- Automatic species-vs-cultivar disambiguation without user input. When the LLM extracts only a binomial but the cultivar is visually obvious, the editor lets the user add it; the resolver does not guess cultivars.
- Cross-run discourse memory. Discourse anchors (REQ-036) are per-run only; inventory persistence is the cross-run mechanism.
- Plant summary view that compares one plant's presence, counts, and trends across multiple locations side-by-side. Plant detail page (REQ-012) lists observations grouped by location but does not yet provide a cross-location comparison view. Deferred to v2.

---

## Open assumptions to confirm

- `[ASSUMPTION]` Label fade duration ~3 seconds default - editable in env var
- `[ASSUMPTION]` Frame extraction for PlantNet uses 3 frames around the timestamp, sends the highest-quality one
- `[ASSUMPTION]` VLM for positional labelling will be a local Qwen2.5-VL or similar via vLLM/llama-server with vision support; if not available, the fallback bottom-third placement is used and a warning logged
- `[ASSUMPTION]` "Daily" for PlantNet rate limit = UTC midnight reset (matches PlantNet docs)
- `[ASSUMPTION]` Default `NOT_VISIBLE_DAYS` = 90, `POSSIBLY_GONE_DAYS` = 365 (REQ-017) - tuneable via env var
- `[ASSUMPTION]` Default ingest mode is `add_or_update` (REQ-011) - safer; user opts into `full_survey` when they want a clean re-survey

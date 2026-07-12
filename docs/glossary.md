# Glossary

> Short, atemporal definitions of project terms. Same word can mean different things across requirements/design/tasks; this is the source of truth.

## Core entities

| Term | Definition |
|------|------------|
| **Video** | Source mp4/mov/mkv that the user recorded. Identified by sha256. One row in `videos`. |
| **Run** | One ingest pass over a video. Multiple runs per video are possible (re-ingest). Each has a status (`live`, `superseded`, `failed`). |
| **Job** | A unit of background work. The only type is `ingest` (the render/compile job types were dropped with the render pipeline, 2026-05-17). Tracked in `jobs` with progress and status. |
| **Mention** | The parse stage's output for one plant utterance. Has independent `forms` slots, `reference` flags, `contains_identity_claim`, `side_context`, parse-clarity `confidence`, and `ts`. The resolver turns mentions into observations. |
| **Observation** | One resolved plant mention in a video at a specific timestamp, attributed to a location. Row in `plant_observations`. Carries `status` (auto_confirm / needs_review / needs_id), top candidate, and the full candidate list. |
| **Plant** | A taxonomic identity (genus + optional species + optional cultivar). Row in `plants`. Many observations can reference one plant. |
| **Location** | A user-named zone (e.g. "greenhouse"). Row in `locations`. |
| **Location event** | Zero-duration utterance where the speaker named or renamed a zone. Has `spoken_text`, `name`, `ts`. The primary location unit since the E-09 schema. |
| **Location segment** | A derived time interval from one location event to the next (or to walk end). Computed post-hoc from events. Not a primary table. |
| **Placement** | The bounding box on a plant's frame for an observation. Row in `placements`, computed by the VLM during the locate stage. Originally for label rendering; now used for PlantNet re-identification (the redraw-bbox editor action, T-27a). |
| **Render / Compilation** | *Dropped.* An earlier render pipeline burned species labels onto the video and a compile pipeline concatenated renders. Cut 2026-05-17 - the app produces inventory data, not video. The `renders`/`compilations` tables were dropped in migration 0006. |

## Processes

| Term | Definition |
|------|------------|
| **Ingest pipeline** | The background pipeline that turns a video into inventory data - transcribe, parse, locate, validate, resolve, write. Produces data, not video. The only pipeline (render/compile were dropped). |
| **User updates** | Synchronous DB edits via the editor (pick a candidate, redraw a bbox, re-attribute, manual add, ...). Not a job; trigger `recompute_inventory` inline. |
| **Recompute** | Rebuilding `inventory_state` and `plant_presence` from `{live runs} + {manual edits}` for a set of locations. |

## Resolver architecture

| Term | Definition |
|------|------------|
| **forms** | Additive object on a mention. Four independent slots, each may be null or populated. Storage is verbatim. Not mutually exclusive: the same spoken word may populate multiple slots. |
| **binomial_phrase** | A two-part Latin-shaped or taxonomic-style phrase the speaker uttered as one unit. |
| **single_token_phrase** | A standalone single-word identifier uttered by the speaker. Linguistic only - parse does not validate whether the token is a real taxon. |
| **common_name_phrase** | A vernacular or descriptive plant phrase. Modifiers (colour, origin, descriptor prefixes) are kept inline. |
| **cultivar_phrase** | A cultivar or named-selection phrase. |
| **reference** | Structural metadata on a mention: `is_deictic` (speaker referred back to a previously-named plant) and `attach_to_previous` (this mention attaches to the immediately previous one). A referential mention may still contain a fresh identifier. |
| **contains_identity_claim** | Bool: did the speaker attempt to identify the plant? False routes the mention to the image-primary path (PlantNet only, no LLM extract call). |
| **side_context** | Per-mention metadata: `hedging_text`, `count`. |

## Resolver evidence and scoring

| Term | Definition |
|------|------------|
| **Candidate** | One ranked entry in the resolver's per-mention output. Has `genus`, optional `species/infraspecific/cultivar`, an `evidence` list of channels that support it, `slot_scores` per slot, and a final `score`. |
| **Candidate list** | Ranked list of candidates per mention, populated from every evidence source (LLM extract, LLM reconsider, GBIF validation, Wikipedia P225, GBIF FUZZY, PlantNet, discourse anchors). Same-taxon entries from different sources are merged into one candidate with multiple evidence channels. |
| **Top-1 / Top-3** | The first candidate vs the best of the first three candidates. Top-1 is the auto-confirmed pick; top-3 is what the user sees in the review-queue dropdown. |
| **Evidence channel** | One source of support for a candidate. Channels: `llm_extract`, `llm_reconsider`, `gbif_exact`, `gbif_fuzzy`, `wikipedia_p225`, `plantnet`, `discourse_canonical/stable/supported`. |
| **Slot** | A grouping of channels that are NOT independent. Three slots: `text` (LLM + GBIF + Wikipedia - the LLM sees Wikipedia in its input and GBIF rubber-stamps the LLM's pick), `image` (PlantNet alone - the only signal looking at pixels), `garden_context` (within-run discourse anchors + cross-run `known_genera` membership + cross-run `known_corrections`). |
| **garden_context slot** | The slot that captures everything the user has told the system. Three channels: `discourse` (within-run anchors, REQ-036), `known_genera` (genera in the live inventory, REQ-039), `known_corrections` (cross-run corrections, REQ-040). Contributions are tiebreakers, never promotions beyond the speaker's specificity ceiling. |
| **Known genera** | Set of genera with at least one non-superseded observation in the user's inventory. Derived view, source of truth is the dashboard. |
| **Known corrections** | Persistent table of (spoken_normalised, phonetic_code) -> (chosen identity) pairs the user has explicitly corrected. Auto-applies when count >= 3; still routes through `needs_review` on first auto-apply. |
| **Slot score** | Max channel contribution within a slot. Channels in the same slot don't reinforce each other (correlated). Slots reinforce each other (independent). |
| **Multi-slot bonus** | Small score bonus (+0.10 for two slots agreeing, +0.05 for a third) added when multiple independent slots support the same taxon. Caps total score at 1.0. |
| **Image-slot disagreement** | When the top candidate's image-slot is low but another candidate has image-slot >= 0.5 in a different genus, the mention is flagged `needs_review` regardless of top-1 confidence. The classic Wikipedia-vs-PlantNet conflict on "geranium" is this case. |
| **status** | Final classification per mention: `auto_confirm`, `needs_review`, or `needs_id`. |
| **auto_confirm** | Top candidate has multi-slot agreement at score >= 0.80, OR overwhelming single-slot evidence at >= 0.90, AND no high-confidence image-slot disagreement. Written to inventory without user review. |
| **needs_review** | Top is plausible but either weak or has cross-slot conflict. User picks from top-3 in one click. |
| **needs_id** | No candidate has any slot above REVIEW_FLOOR (0.30). User types a name. |

## Resolver prompts

| Term | Definition |
|------|------------|
| **Mode A1** | Explicit speaker taxonomy. Speaker uttered a binomial or single-token-with-structured-match. Precedence: A1 > C > B > D. |
| **Mode A2** | Inferred taxonomic retrieval (fuzzy GBIF, weak lexical similarity). Precedence: C > A2 > B > D. |
| **Mode B** | Ambiguous vernacular. Common-name only, structured channels silent or weak. Precedence: C > B > A2 > D. Uses nearby-thematic coherence. |
| **Mode C** | Local discourse continuity. Prior_local_resolutions anchor matches this mention. |
| **Mode D** | Weak or insufficient evidence. Abstain. |
| **Mode-selection rule** | Highest-precedence applicable mode wins. Lower-precedence modes may support or weaken confidence but may not replace the selected interpretation. |
| **reconsider** (non-null prior) | Second LLM call when extract committed to a taxon but the reconsider trigger fired (low conf / strong-coherent PlantNet without linguistic support). Burden-of-proof framing: prior answer presumed correct unless contradictory evidence is strong AND coherent. |
| **reconsider_null** | Variant for when extract returned null. Three explicit escalation paths only: structured (GBIF EXACT / Wikipedia P225), visual (PlantNet top-1 >= 0.75 or >= 0.6-coherent), discourse (anchor present). Default decision: `keep_null`. Forbids inventing phonetic correspondences. |

## Discourse memory

| Term | Definition |
|------|------------|
| **Discourse memory** | In-walk store of resolution clusters. Mutated as resolve.py walks mentions in order. Earlier resolutions become anchors for later same-surface-form mentions. |
| **Surface form** | A speaker-uttered identifier string. The value of a forms.* field. |
| **Normalised surface form** | Surface form with leading and trailing glue tokens (articles, numerals, deictics) stripped. Used for phonetic clustering. |
| **Metaphone code** | Double Metaphone primary code computed from a normalised surface form. Two surface forms cluster if they share the same code. |
| **Cluster** | Phonetic surface-form family. Members are mentions whose forms produced the same metaphone code. |
| **Anchor strength** | Categorical confidence in a cluster's dominant resolution. Four levels: `tentative`, `supported`, `stable`, `canonical`. Only `supported`/`stable`/`canonical` are surfaced to downstream mentions as prior_local_resolutions. |
| **canonical anchor** | Cluster has at least one member resolved via explicit binomial OR GBIF EXACT OR Wikipedia P225 mapping. |
| **stable anchor** | Cluster has repeated independent convergence (2+ members on same genus + at least one >= 0.7 conf, OR 3+ at any conf >= 0.5), OR strong multimodal convergence on one member. |
| **supported anchor** | Cluster has one resolved member at confidence >= 0.7. Modest reuse evidence. |
| **tentative anchor** | Anything else. Not surfaced - too weak to propagate. |
| **prior_local_resolutions** | Field on the resolver's LLM input: list of cluster anchors (supported/stable/canonical) matching this mention's surface forms. Lets the LLM reuse the speaker's demonstrated local vocabulary. |
| **Anchor poisoning** | The risk that a wrong early resolution becomes a stable anchor and propagates. Mitigated by the `tentative` exclusion + requiring repeated convergence for `stable`. |

## Pipeline alignment

| Term | Definition |
|------|------------|
| **Forward-cursor alignment** | The parse step's timestamp recovery. Each mention's `spoken_text` is searched forward from a cursor in the indexed transcript; the character position maps to a `ts`. The cursor advances past each match so repeated phrases find their own occurrences. |
| **Indexed transcript** | The concatenated transcript text the LLM read, with a parallel per-character time map built from the whisper-timestamped per-word timings. |
| **Alignment method** | Per-mention diagnostic: `forward` (cursor match succeeded), `fallback` (search from start succeeded), `fail` (spoken_text not found). |

## Editor review UX

| Term | Definition |
|------|------------|
| **Glance queue** (`/glance`) | The `auto_confirm` observations as a scrollable list with frame thumbnail + spoken text + resolved taxon. The user scans for silent failures (an auto-confirmed plant that looks wrong on the frame) and can demote one to `needs_review`. |
| **Review queue** (`/review`) | The `needs_review` observations. The user opens the mention page and picks from the candidates in one click. |
| **Unknown queue** (`/unknown`) | The `needs_id` observations. The user picks a candidate, redraws the bbox, or marks the plant still unknown. |
| **Mention detail page** (`/mentions/{id}`) | The per-mention editor and evidence audit: the frame + bounding box, the resolver candidates and PlantNet candidates (both pickable), parse output, the identity edit forms. The redraw-bbox, mark-unknown, pick-candidate, re-attribute, and edit-identity actions all live here. |
| **Pick candidate** | Confirming an observation's identity by choosing one of its mention's candidates. Picking a non-top candidate records a `known_corrections` event. |
| **Mark still unknown** | The T-27b action - re-point an observation at the `Unidentified` sentinel plant and set `needs_id`. The honest state when no candidate is right. |

## Modes and states

| Term | Definition |
|------|------------|
| **Add or Update mode** (`add_or_update`) | Default ingest mode. The run's counts are **added** to whatever earlier runs recorded for the same `(plant, location)` - each `add_or_update` run is an additive partial survey (REQ-011, changed 2026-05-17 - it previously replaced). Within a run, mentions of the same plant in a zone also sum. Silence about an existing plant leaves it alone. Re-ingesting the *same video* double-counts it - the upload page warns. |
| **Full Survey mode** (`full_survey`) | Ingest mode treating the video as a complete re-count of its covered zones. Counts are **replaced**. Plants in covered zones not seen this run are flagged `not_seen_this_run`. Use for a fresh survey of a zone. |
| **Presence states** | `visible`, `not_visible_this_season`, `possibly_gone`, `dormant`, `archived`. See REQ-017, REQ-041. |
| **Dormant** | User-tagged sticky state: plant is in the garden but invisible right now (bulbs in summer, deciduous tree in winter). Counts as present. No `removed_on`. |
| **Archived** | User-tagged sticky state: plant is gone (died, removed). Has a `removed_on` date. Excluded from "currently visible" by default; history retained. Per-(plant, location); a plant can be archived in one location and visible in another. |
| **Un-archive prompt** | When a future ingest produces a positive observation on an archived (plant, location), the worker does NOT auto-unarchive. Instead it surfaces an attention-panel prompt asking the user to confirm the plant has come back. |
| **Re-attribute** | Editor action that changes which `plants` row an observation points at, without deleting the observation. Used when the resolver missed the right answer entirely. Records a `known_corrections` event so future runs learn. |

## Confidence and naming

| Term | Definition |
|------|------------|
| **Parse-clarity confidence** | 0.0-1.0 score the LLM emits at parse time, reflecting how clearly the speaker referred to a plant. Rubric: 1.0 clear, 0.7 fragmented or hedged, 0.4 weak fragment. NOT a taxonomic-correctness score. Lives on the mention. |
| **Resolver score** | 0.0-1.0 per-candidate score from slot-based aggregation. The top candidate's score drives the auto_confirm / needs_review / needs_id classification. Lives on the observation. |
| **REVIEW_FLOOR** | Resolver threshold (default 0.30). Top candidate below this -> `needs_id`. |
| **AUTO_CONFIRM_SCORE_MULTI** | Resolver threshold (default 0.80). Top candidate at or above with >=2 slots -> `auto_confirm`. |
| **AUTO_CONFIRM_SCORE_SOLO** | Resolver threshold (default 0.90). Top candidate at or above on any single slot -> `auto_confirm`. |
| **display_name** | Computed string from (genus, species, cultivar). Examples: `Tulipa sp.`, `Lavandula angustifolia`, `Acer palmatum 'Bloodgood'`. |
| **normalised_name** | Lowercased, trimmed location name with leading articles stripped. Used for exact-match dedup in `locations`. |
| **Placeholder label** | `Location N @ MM:SS` shown when a segment has no spoken name yet. |

## Biodiversity

The dashboard measures this garden as a cultivated *collection* (an *ex-situ*
botanical archive), not a wild ecosystem - see journal 2026-05-17. Shannon H'
and Simpson D were removed; they need population evenness to be meaningful and
a collection has one specimen per species.

| Term | Definition |
|------|------------|
| **Curatorial Diversity Framework** | The way botanical institutions measure a collection, used here in place of ecological indices: Taxonomic Breadth, Geographical Span, Species Density. Taxonomic Breadth (families) is reported via the collection scorecard; Geographical Span has its own `/diversity/regions` page; Species Density is a scorecard row (REQ-052). |
| **Taxonomic Breadth** | Count of distinct botanical **families** and **genera** in the inventory. More families = more separate branches of the plant evolutionary tree kept alive. |
| **Geographical Span** | Count of distinct **native** origin regions the collection draws from, at TDWG Level 1 (the 9 botanical continents). The `/diversity/regions` page lists all 9, marking which the collection lacks. |
| **Species density** | Distinct species per square metre of cultivated garden area (`species / garden_area_sqm`). Reported as an informational row on the scorecard (REQ-052) - no met/below verdict because domestic ex-situ collections are not directly comparable to institutional gardens. The area lives in `app_settings`, edited on `/settings` (REQ-051). Previously called "Anthropogenic Density"; renamed 2026-05-20. |
| **TDWG Level 1** | The coarsest tier of the World Geographical Scheme for Recording Plant Distributions - 9 botanical continents (Africa, Antarctic, Asia-Temperate, Asia-Tropical, Australasia, Europe, Northern America, Pacific, Southern America). |
| **POWO** | Plants of the World Online - Kew's plant database. Source of the per-plant native distribution (`natives` vs `introduced`) behind Geographical Span, and of the per-genus world species count behind the monotypic view (REQ-062). |
| **Monotypic genus** | A genus with only one accepted species **worldwide** (Ginkgo, Wollemia) - not a genus the collection happens to hold one species of. Stored per plant as `genus_species_count` (= 1), sourced from POWO. Listed on `/diversity/monotypic` and in the taxonomy breakdown (REQ-062). |
| **Taxonomy breakdown** | The `/diversity/taxonomy` page (REQ-063): the collection's taxonomic shape in three parts - deepest genera (genera held at 2+ species), monotypic genera, and family coverage (families grouped by APG IV order, shaded by plants held, with the missing orders shown as gaps). Descriptive; no pipeline dependency. |
| **Family coverage / APG IV order** | The family section of the taxonomy breakdown groups botanical families under their order (APG IV, the standard flowering-plant classification) so coverage and gaps cluster by relatedness. Reference data is bundled in `garden_inventory/data/apg_orders.json`. |
| **Collection scorecard** | The `/scorecard` page (REQ-042). Scores the garden against botanical-institution benchmarks: phylogenetic families, pure-species share, threatened taxa. Descriptive only - nothing in the pipeline depends on it. |
| **Pure species share** | The percentage of plants that are true botanical species (a known `species`, no `cultivar`) rather than cultivars or hybrids. A proxy for wild provenance; the system cannot verify a plant's actual collection lineage. |
| **Threatened taxa** | Count of plants in an IUCN Red List threatened category (NT, VU, EN, CR, EW, EX). IUCN status is sourced from GBIF, which mirrors the Red List. |

## Other

| Term | Definition |
|------|------------|
| **Attention panel** | Counters + CTAs on the job detail page after an ingest finishes - the review-queue and unknown-queue sizes, the zones the run covered. Non-blocking. |
| **Count conflict** | *Retired.* The `count_conflicts` table is unused - `add_or_update` now sums counts rather than flagging a differing count as a conflict (REQ-011, 2026-05-17). The empty table is kept in case a later feature needs it. |
| **Repeat sighting** | An observation of a `(plant, zone)` from a *later* `full_survey` run than the one that first recorded it - a re-count, not a new individual. Marked on the plant detail page. `add_or_update` runs are additive and never produce repeats. |
| **Manual add** | The `/manual-add` editor flow (T-29) - record a plant the ingest pipeline missed: upload a photo (optionally PlantNet-identify it) or pick an existing plant or type a name, choose a zone. With no identity it becomes an `Unidentified` / `needs_id` observation. A no-video add joins a shared "Manual additions" sentinel run; `?near_obs={id}` (T-29a) instead anchors it to a real run's video frame next to an existing observation. Every manual add gets a synthetic mention. |
| **Synthetic mention** | A `mentions` row created for a manual-add observation (`spoken_text='(manually added)'`, no resolver candidates). Manual observations have no real spoken mention; the synthetic one lets them flow through the mention-keyed editor like any other. |
| **Redraw crop box** | The T-27a editor action - on the mention page, draw a new bounding box on the frame (step 1, saved on its own) then re-run PlantNet on that crop (step 2). The fresh PlantNet candidates become pickable. |
| **Frame nudge** | The T-27c editor action - a slider on the mention page that moves the displayed frame +/-5s, for when the camera reached the plant after it was named. Changes `placements.timestamp_s` only, not the spoken time. |
| **Thumbnail / shuffle** | One representative video frame shown per plant or zone on the dashboard, `/plants`, zone, diversity, and threatened pages. The default is the most recent framed observation; the "shuffle all photos" action on the dashboard (T-60) picks a different one for every plant and zone in one pass and saves the choice as `thumbnail_observation_id`. |
| **Zone walkthrough** | `/locations/{id}/walk` - step through a zone's observations one at a time (frame, identity, status), in video order, with a jump-to list. A review flip-through, not an editor; editing an observation from a walk card returns to that card. |
| **Plant merge** | *Not built.* Collapsing two `plants` rows into one was planned (T-24); the `plant_merges` table exists but the merge action was dropped as not-wanted. Re-attribute (moving observations between plants) covers the practical need. |
| **Notes** | Two free-text fields, both user-edited. `plants.notes` - about the plant (history, provenance, interesting facts); edited on the plant page's "Edit identity & notes" form and shown at the top of the plant page. `plant_observations.notes` - about one sighting (where this plant came from, its condition then); edited in the "Notes for this sighting" box on the observation editor (`/mentions/{id}`) and shown on the plant page's observation table. (`plant_observations.notes` was also *specced* to be auto-filled by the parser from spoken notes, but the parse prompt never emits them - see STATUS open bugs - so in practice notes are manual-entry.) Both kinds export read-only into the offline phone viewer's plant card. `mentions.notes` is a separate, unused parser slot. |
| **Offline phone viewer** | A static, installable Progressive Web App copy of the collection, built by `garden export-viewer` (REQ-048 / T-81) and meant for browsing on a phone with the server off. A `viewer/` folder of `index.html` + vanilla JS, a `data.json` snapshot, self-hosted fonts, a service worker, and compressed WebP photos. Four read-only tabs (Garden, Zones, Plants, Reports). A pure read of the database and image caches - it never writes the database or runs the pipeline. Refresh is manual (re-export). |
| **Viewer export (`garden export-viewer`)** | The CLI command that builds the offline phone viewer. `--out PATH` sets the output folder (default `output/viewer/`), `--name NAME` the garden name shown in the app. Run from the project root (the default `DB_PATH` is relative). |
| **`reports.py`** | The shared module holding the report computations - family-coverage-by-order, deepest genera, monotypic set, native-region grouping, threatened-taxa list - as pure functions. The web `/scorecard`, `/diversity/taxonomy`, `/diversity/regions`, `/scorecard/threatened`, and `/report` routes and the offline-viewer export all call it, so their figures match. |

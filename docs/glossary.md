# Glossary

> Short, atemporal definitions of project terms. Same word can mean different things across requirements/design/tasks; this is the source of truth.

## Core entities

| Term | Definition |
|------|------------|
| **Video** | Source mp4/mov/mkv that the user recorded. Identified by sha256. One row in `videos`. |
| **Run** | One ingest pass over a video. Multiple runs per video are possible (re-ingest). Each has a status (`live`, `superseded`, `failed`). |
| **Job** | A unit of background work. Three types: `ingest`, `render`, `compile`. Tracked in `jobs` with progress and status. |
| **Mention** | The parse stage's output for one plant utterance. Has independent `forms` slots, `reference` flags, `contains_identity_claim`, `side_context`, parse-clarity `confidence`, and `ts`. The resolver turns mentions into observations. |
| **Observation** | One resolved plant mention in a video at a specific timestamp, attributed to a location. Row in `plant_observations`. Carries `status` (auto_confirm / needs_review / needs_id), top candidate, and the full candidate list. |
| **Plant** | A taxonomic identity (genus + optional species + optional cultivar). Row in `plants`. Many observations can reference one plant. |
| **Location** | A user-named zone (e.g. "greenhouse"). Row in `locations`. |
| **Location event** | Zero-duration utterance where the speaker named or renamed a zone. Has `spoken_text`, `name`, `ts`. The primary location unit since the E-09 schema. |
| **Location segment** | A derived time interval from one location event to the next (or to walk end). Computed post-hoc from events. Not a primary table. |
| **Placement** | The bbox where a label should be drawn for an observation. Row in `placements`. Computed by the VLM during ingest. |
| **Render** | One produced annotated mp4. Row in `renders`, plus one `render_labels` row per drawn label. |
| **Compilation** | A concatenation of multiple existing renders into one mp4. Row in `compilations` + one `compilation_items` row per included render. No labels redrawn - the bytes from each input pass through. |

## Processes

| Term | Definition |
|------|------------|
| **Pipeline 1** (ingest & label) | Background pipeline producing inventory data. Does **not** produce a video. |
| **Pipeline 2** (render) | User-triggered pipeline producing the annotated mp4 from current DB state. |
| **Pipeline 3** (compile) | User-triggered pipeline concatenating existing renders into one mp4 via ffmpeg `-c copy`. No re-encoding, no DB inventory writes. |
| **User updates** | Synchronous DB edits via the editor. Not a pipeline. Trigger `recompute_inventory` inline. |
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
| **Glance pass** | The default editor view: all mentions in a scrollable list with frame thumbnail + spoken text + resolved taxon. User scans top to bottom and catches silent failures (auto_confirm mentions that look wrong on the frame). |
| **Review queue** | The subset of mentions where status is `needs_review`. Badged and prioritised. User picks from top-3 candidates in one click. |
| **Unknown queue** | Mentions where status is `needs_id`. User types a taxon name. |

## Modes and states

| Term | Definition |
|------|------------|
| **Add or Update mode** (`add_or_update`) | Default ingest mode. Records new species and changes. Repeated mentions with same/no count are presence-refresh only (no new observation row, just `last_seen` update). Differing counts become conflicts. Silence about an existing plant leaves it alone - removals are caught by presence drift over time, not by absence in one run. |
| **Full Survey mode** (`full_survey`) | Ingest mode treating the video as a complete survey of its covered locations. Counts are replaced. Species in covered locations not mentioned this run are flagged `not_seen_this_run` immediately. Use for a fresh survey of a zone. |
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
| **Curatorial Diversity Framework** | The three metrics the dashboard shows in place of ecological indices: Taxonomic Breadth, Geographical Span, Anthropogenic Density. The way botanical institutions measure collections. |
| **Taxonomic Breadth** | Count of distinct botanical **families** and **genera** in the inventory. More families = more separate branches of the plant evolutionary tree kept alive. |
| **Geographical Span** | Count of distinct **native** origin regions the collection draws from, at TDWG Level 1 (the 9 botanical continents). |
| **Anthropogenic Density** | Distinct species per square metre of garden (`species / GARDEN_AREA_SQM`). How much variety is compressed into the space. |
| **TDWG Level 1** | The coarsest tier of the World Geographical Scheme for Recording Plant Distributions - 9 botanical continents (Africa, Antarctic, Asia-Temperate, Asia-Tropical, Australasia, Europe, Northern America, Pacific, Southern America). |
| **POWO** | Plants of the World Online - Kew's plant database. Source of the per-plant native distribution (`natives` vs `introduced`) behind Geographical Span. |
| **Collection scorecard** | The `/scorecard` page (REQ-042). Scores the garden against botanical-institution benchmarks: taxa-to-plant ratio, phylogenetic families, pure-species share, threatened taxa. Descriptive only - nothing in the pipeline depends on it. |
| **Taxa-to-plant ratio** | `total plants / distinct species`. Lower is a more efficient living library (fewer redundant duplicates of the same plant). |
| **Pure species share** | The percentage of plants that are true botanical species (a known `species`, no `cultivar`) rather than cultivars or hybrids. A proxy for wild provenance; the system cannot verify a plant's actual collection lineage. |
| **Threatened taxa** | Count of plants in an IUCN Red List threatened category (NT, VU, EN, CR, EW, EX). IUCN status is sourced from GBIF, which mirrors the Red List. |

## Other

| Term | Definition |
|------|------------|
| **Attention panel** | Counters + CTAs shown on the job detail page after ingest done, surfacing review queue size, unknown queue size, and unresolved conflicts. Non-blocking. |
| **Count conflict** | Row in `count_conflicts`. Created in Add-or-Update mode when a re-ingested mention reports a different count than the existing value for a (location, plant) pair. User resolves in the editor. |
| **Presence refresh** | An Add-or-Update mention of an already-known (plant, location) with same/no count. Does not insert a new observation row; only updates `last_seen`. Keeps the inventory clean and seasonal absence honest. |
| **Plant merge** | Collapsing two `plants` rows into one. Re-points all observation FKs. Reversible via `plant_merges` snapshot. |

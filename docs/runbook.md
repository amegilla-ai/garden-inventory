# Runbook

> Operational doc: how to fix things when they break. Read in panic; don't bury this in design notes.
> Populated as we hit real issues. New entries at the top of each section.

## Worker

### Worker won't start

- Check `garden serve` logs for the worker startup line
- Check DB lock: `sqlite3 data/garden.db '.tables'` should succeed
- If a previous worker process is still running, kill it: `pkill -f "garden worker"`
- On startup, the worker marks any non-terminal job as `failed` with `error="worker restarted mid-stage"`. This is expected after a crash. Retry the affected job from the editor.

### Job stuck in a non-terminal state

- Worker process probably died without flagging it
- Restart `garden serve` (the worker's startup sweep will mark stuck jobs as failed)
- If the job's stage outputs are valid on `runs`, retry will skip already-completed stages

### Ctrl-C does not return the shell prompt / terminal is stuck

- As of 2026-05-17 this should not happen: the worker is a daemon thread, shutdown sets a stop `Event`, and the daemon can never block process exit.
- On Ctrl-C the app prints "Shutting down - stopping the worker...". If an ingest is in progress, shutdown waits for it to finish (the pipeline is not interruptible mid-stage) - this is intended; the wait is not a hang.
- If the prompt never returns and no ingest is running, the running `garden serve` has pre-2026-05-17 code (the interim `asyncio.to_thread` worker, whose executor threads cannot be cancelled). Force-kill it: `pkill -9 -f "garden serve"`, then restart - the new build shuts down cleanly.
- A `garden serve` process showing `STAT Sl+` in `ps` is still the terminal's foreground process - that is what blocks the prompt. Once it exits, the prompt returns.

### The web app is unresponsive while an ingest runs

- As of 2026-05-17 this should not happen: the ingest pipeline runs on a worker thread (`worker_loop` -> `asyncio.to_thread`), so the event loop stays free.
- If it DOES recur, the running `garden serve` has pre-2026-05-17 code - the pipeline ran synchronously in the event loop and froze the whole app for the length of the ingest. Restart `garden serve` so it picks up the threaded worker.
- This was misdiagnosed as the app "crashing" - it was a freeze, not a crash. The process stays alive; it just cannot answer HTTP until the blocking call returns. See journal Challenges 2026-05-17.
- A genuine crash (process actually gone, PID changes) during ingest is different - that points at the OOM-killer or a native segfault in whisper/llama. Capture it: `garden serve 2>&1 | tee ~/garden-serve.log`, reproduce, check the log for `Killed` (OOM) or a traceback.

## PlantNet

### Quota exhausted

- Check `data/garden.db` -> `plantnet_quota` for today's row
- Items over the limit are in `plantnet_queue`; processed first on next ingest
- Editor-triggered bbox-redraw re-runs (REQ-005) also count against the same quota and go through the same queue. The `/quota` page shows ingest vs editor-triggered calls separately.
- If you need to force a queue flush before midnight: not supported; PlantNet's daily reset is the only way.

### Wrong API key

- Failed jobs at the `validating` stage with HTTP 401 from PlantNet -> bad key
- Update `.env`, restart `garden serve`, retry the job

### PlantNet returned different top candidates than yesterday on the same frame

- Expected. PlantNet ranking is not deterministic across calls. Variation of a few percent on the top score and occasional ordering swaps in the top 3 are normal.
- The candidate set is preserved on the observation; if the user had picked a specific candidate, the selection survives a re-run because pick stamps the chosen `candidate_id`, not the rank.
- If a bbox-redraw replaced the candidate set, the prior set is stamped `superseded_at` rather than deleted - you can query history via `SELECT * FROM plantnet_candidates WHERE observation_id=? ORDER BY created_at`.

## Resolver

### Top-1 accuracy fluctuates 5pp run-to-run on the same transcript

- Expected. Reconsider LLM and PlantNet are both non-deterministic; Wikipedia occasionally returns different top hits for the same query.
- Parse output is deterministic (byte-identical mentions JSON across runs given the same transcript + prompt). If the parse output is moving, the model or prompt changed.
- Track top-3 alongside top-1 in `pipeline/eval/eval.py` output - top-3 is the stable metric.

### `lookup_cache` getting stale

- GBIF, Wikipedia, and POWO results are cached forever in `lookup_cache (channel, query)` with no TTL. Channels: `gbif`, `wikipedia`, `powo`.
- To force a re-lookup of a single surface form: `DELETE FROM lookup_cache WHERE channel=? AND query=?`.
- To clear the whole cache: `DELETE FROM lookup_cache;`. Safe; next ingest just re-fetches.

### Dashboard / scorecard metrics look empty or partial (families / regions / IUCN)

- The curatorial metrics (REQ-012) and scorecard (REQ-042) read `plants.family`, `plants.native_regions`, and `plants.iucn_category`. All three are filled by `garden_inventory/taxonomy.py` (`enrich_all`), run automatically at the end of every ingest and re-resolve.
- Family and IUCN status come from GBIF (`species/match` and `/species/{key}/iucnRedListCategory`); native regions from POWO. All cached in `lookup_cache` (channels `gbif` / `powo` / `iucn`). No API tokens needed.
- To backfill an existing DB without an ingest: `python -c "from garden_inventory.db import connect; from garden_inventory.taxonomy import enrich_all; print(enrich_all(connect('data/garden.db')))"`. Idempotent and cached - a re-run costs no network calls.
- Partial coverage is expected, not a bug: a genus-only plant or a species POWO has no distribution record for contributes no native region; a plant GBIF cannot match has no family; many taxa have no IUCN status. The metric just does not count it.
- `iucn_category` stores `''` (empty string) for "looked up, GBIF had no status" - distinct from NULL (not looked up). Only NULL triggers a re-lookup.
- To force a re-fetch (e.g. after a `taxonomy.py` change): clear the channel (`DELETE FROM lookup_cache WHERE channel='powo'` / `'iucn'`), null the column (`UPDATE plants SET native_regions = NULL` / `iucn_category = NULL`), then run `enrich_all`.
- POWO has no official public API - the `/api/2/` endpoints are unofficial. If POWO changes them, native regions stop populating; family and IUCN (both GBIF) are unaffected. None of these failures fail an ingest - `_enrich_taxonomy` swallows the error and the metric stays partial.

### Common names missing on the dashboard / plant pages

- Common names come from two channels: PlantNet (its `common_name` field) and Wikipedia (Wikidata property **P1843**, taxon common name - NOT the entity label, which Wikidata sets to the binomial for plant species).
- A plant resolved purely from text channels with no PlantNet hit and no P1843 entry will have no common name. That is expected coverage, not a bug - bare-genus IDs especially.
- To apply a resolver-side common-name change to an existing run without a full re-ingest: clear the Wikipedia cache (`DELETE FROM lookup_cache WHERE channel='wikipedia'`) then `garden reresolve <run_id> --yes`. This re-runs resolve + write_inventory only - no transcribe, no LLM parse, no VLM. It overwrites the run's candidates and observations, so any manual editor edits on the run are lost.
- `get_or_create_plant` back-fills `common_name` onto an existing plant row that lacks one - a re-resolve reuses the plant row, so the name lands without recreating the plant.

### Mention status looks wrong (e.g. obvious plant landed in needs_review)

- Open `/mentions/{id}` and check the candidates panel. Most "wrong" statuses come from image-text disagreement (text channels agree, PlantNet disagrees at genus -> always `needs_review`). This is by design.
- For deeper diagnosis: the "Raw artefacts" panel shows `mentions.reconsider_raw` (the literal reconsider LLM output) and the PlantNet raw response. That is usually enough to see why a mode escalation did or did not fire.
- A correct text ID forced to review by a PlantNet hit on a *different* plant means the full frame caught another plant in shot - until T-09b lands (PlantNet on the VLM bbox crop), the validate stage sends whole frames. See journal 2026-05-15.

### No PlantNet evidence on any candidate (image slot empty across a whole run)

- Symptom: every candidate's `channel_evidence` has only text channels, `slots_hit` shows `image: false` everywhere, even though the run had a PlantNet key.
- Check `plantnet_candidates` has rows for the run's mentions: `SELECT COUNT(*) FROM plantnet_candidates pc JOIN mentions m ON m.id=pc.mention_id WHERE m.run_id=?`. If zero, the validate stage did not run or had no key.
- If `plantnet_candidates` HAS rows but resolve still shows no image evidence, the resolve stage is not reading the table. The resolve wrapper (`stages/resolve.py`) must attach a `plantnet_candidates` list to each mention dict from `_fetch_plantnet_by_mention`. This was the 2026-05-15 regression - see journal Challenges "The image slot never reached the resolver".
- Tuning knobs in `.env`: `AUTO_CONFIRM_SCORE_MULTI`, `AUTO_CONFIRM_SCORE_SOLO`, `REVIEW_FLOOR`, `RECONSIDER_NULL_VISUAL_THRESHOLD`, `RECONSIDER_TIER2_PLANTNET_FLOOR`. Restart `garden serve` after editing.

### Discourse anchor not surfacing for a deictic mention ("the one on the left")

- Check `discourse_clusters` for the run. Filter to the cluster whose `member_mention_ids` includes the prior naming mention.
- `anchor_strength` must be `supported` or higher to feed the resolver. Strength rules: any resolved member at >= 0.7 conf; OR 2+ members agreeing with one >= 0.7; OR 3+ members at any >= 0.5.
- If the strength looks too low for what was said, eyeball `mentions.extraction_confidence` on the cluster members - the hedging-based confidence may have come in lower than expected. Fix by editing the upstream mention's confidence in the editor.

## Database

### DB corruption

- `sqlite3 data/garden.db 'PRAGMA integrity_check;'` should report `ok`
- If corrupt: restore from backup; SQLite recovery is unreliable
- Last-resort partial extract: `sqlite3 data/garden.db .recover > recovered.sql`, then load into a fresh DB

### Migration failed mid-run

- Migrations are versioned in `migrations/`; runner records applied versions
- If a migration aborted halfway, fix the SQL and rerun `garden init-db` - the runner is idempotent per file but a partially-applied file needs manual cleanup

### Locked DB / `database is locked` during an ingest

- `db.connect()` sets `PRAGMA journal_mode=WAL` and a 30s busy timeout (2026-05-17). In WAL mode readers never block writers and vice versa, so browsing the web app during an ingest is fine; the busy timeout makes the rare write-write contention wait rather than fail.
- WAL creates `data/garden.db-wal` and `data/garden.db-shm` sidecar files - normal, leave them. They are checkpointed back into the main file automatically.
- If you still see `database is locked`: a process is using the OLD pre-WAL code. Restart `garden serve` (and any standalone `garden worker`) so every connection re-opens with WAL.
- A genuinely stuck lock: `lsof data/garden.db` to find the holder; kill it if it is a stale process.
- Symptom before the WAL fix was: pages 500 with `sqlite3.OperationalError: database is locked` whenever the worker was mid-write. If that recurs, confirm `journal_mode=WAL` is actually set: `sqlite3 data/garden.db "PRAGMA journal_mode;"`.

## Models

### Launch the Gemma server (vLLM, current default since 2026-07-12)

Switched from llama.cpp after a thermal shutdown. `.env` points the app at
vLLM via `LLM_BASE_URL` / `LLM_MODEL`.

```bash
~/vllm/spark-vllm-docker/run-recipe.sh gemma4-26b-a4b --solo
```

Verify it is up (model name should be `google/gemma-4-26B-A4B-it`):

```bash
curl -s http://127.0.0.1:8000/v1/models | head -c 300
```

- Recipe: `~/vllm/spark-vllm-docker/recipes/gemma4-26b-a4b.yaml` (FP8 online
  quant, port 8000, container `vllm-node-tf5`; solo mode sets `-tp 1`)
- The model is already in the HF cache (`models--google--gemma-4-26B-A4B-it`)
- Tool calling is on (`--tool-call-parser gemma4`) - `scripts/plant_stories.py`
  relies on it
- To fall back to llama.cpp: remove the `LLM_BASE_URL` / `LLM_MODEL` lines
  from `.env` and run `scripts/launch-llm.sh` (port 8060)

### LLM parse returning garbage

- Check the LLM is alive: `curl $LLM_BASE_URL/models`
- Check the prompt hasn't drifted: `pipeline/prompts/parse.md` is the source of truth for the parse stage; `pipeline/prompts/reconsider.md` and `pipeline/prompts/reconsider_null.md` for the resolver's second pass
- The pipeline retries once on JSON parse failure; if both attempts fail, the run is marked `failed`
- For ad-hoc reproduction outside the app: `python pipeline/test.py --run --resolve-only` reuses the latest parse output without re-calling the LLM. Useful for resolver-only iteration.

### Reconsider firing on cases it shouldn't, or skipping cases it should

- Reconsider invocation is driven by the resolver's candidate-list state at end of validate. If the candidate list is trivial (single high-confidence hit, no contradictions) reconsider is skipped to save LLM calls.
- To force a reconsider on a single mention from the editor: pick a non-top candidate then revert; this triggers the resolver re-run path.
- The literal reconsider output is in `mentions.reconsider_raw` - inspect via `/mentions/{id}` "Raw artefacts" panel or `SELECT reconsider_raw FROM mentions WHERE id=?`.

### llama-server not responding on port 8060

- Start it with `scripts/launch-llm.sh` (or the version under `~/Projects/improvz/scripts/`)
- Verify model file exists: `ls -lh ~/.cache/huggingface/hub/<model>.gguf`
- Common failure: GPU OOM on the Spark - drop `-np 2` to `-np 1` or shrink `-c` (context length)
- llama-server logs are stderr-only; redirect to a file when launching for debugging

### VLM bbox always null

- VLM might not actually be multimodal at the configured endpoint
- Fall back path is bottom-third (this is fine for v1)
- Check `placements.source` - should be `vlm` for non-null bboxes, `fallback` for null

## Inventory states

### A new video replaced a zone's counts when you expected it to add (or vice versa)

The add-vs-replace behaviour is set by the **ingest mode**, chosen per video on the upload-confirm screen (REQ-011):

- **Add or Update** (default): the video's counts are *added* to whatever earlier videos recorded for the same zone. Larch was 4, this video records 3 more -> inventory shows 7. Use it for a video covering a new part of the garden or adding plants not yet recorded. A plant the video does not mention is left untouched.
- **Full Survey**: the video's counts *replace* the zone's existing counts entirely. Larch was 4, this complete re-count finds 3 -> inventory shows 3. Any plant previously in the zone but not in this video is flagged `not_seen_this_run`.

If a video replaced when you wanted add, it was ingested as `full_survey`. Check the mode: `sqlite3 data/garden.db "SELECT id, mode, completed_at FROM runs ORDER BY id"`.

The mode applies to the **whole video**, not per zone. A single video that re-walks one zone (wants replace) and extends another (wants add) cannot do both - record those as two videos, one per mode. A per-zone replace flag was considered 2026-05-17/18 and dropped as unnecessary (see journal Decisions 2026-05-18).

To correct a run's effect after the fact:
- Counts are derived, not stored per-run-final: `recompute_inventory` rebuilds `inventory_state` for a location from all its live runs. A wrong count is usually a wrong mode on a run, or a wrong observation count.
- A manual count override in the editor (REQ-013) sets the final number directly and survives recompute (`inventory_state.manual_override = 1`).
- Historical note: runs ingested before commit `e346bbc` (2026-05-17 19:33) ran the old "latest run wins" logic - `add_or_update` *replaced* instead of summing. The live DB was corrected by a one-off `recompute_inventory` afterwards. If you see counts that look like a replace on an `add_or_update` run, confirm the running `garden serve` post-dates that commit.

### A zone's counts roughly doubled - the same video was ingested twice

- An `add_or_update` ingest *sums*. Ingesting the **same video** a second
  time therefore double-counts every plant in it. The upload-confirm screen
  now warns when a video's content hash matches an already-ingested run -
  but a pre-warning duplicate, or ignoring the warning, lands two runs of one
  video.
- Find duplicates: two `runs` rows whose `video_id` is the same -
  `SELECT r.id, v.filename FROM runs r JOIN videos v ON v.id=r.video_id ORDER BY v.id, r.id`.
- Fix: delete the duplicate run entirely (a one-off data fix - back up
  `data/garden.db` first). Delete in FK order - `candidates`,
  `plantnet_candidates`, `plantnet_queue`, `placements` (mention-keyed), then
  `plant_observations`, `mentions`, then `recompute_inventory` for the
  affected zones, then null `inventory_state.source_run_id` /
  `plant_presence.last_seen_run_id` that still point at the run, then
  `location_events`, `location_segments`, `discourse_clusters`, `jobs`, and
  the `runs` row. Recompute **before** deleting the run row, or the FK fails.

### A manual-add created two observations of one plant

- A double-click / re-submit of the `/manual-add` form created two
  observations. The form now disables its button on submit, so this should
  not recur.
- Fix an existing pair: the two rows have the same `plant_id`, `location_id`,
  and `created_at`. Delete the duplicate `plant_observations` row (manual-add
  rows have no mentions/candidates, so no FK children) and
  `recompute_inventory` the zone.

### Plant archived but a new ingest still flags it for review

- This is expected. When an archived (plant, location) gets a new positive observation, the worker does NOT auto-unarchive (REQ-041, T-23b). It creates an un-archive prompt in the attention panel.
- Confirm the prompt to un-archive; the observation lands normally.
- Deny the prompt to keep the archive; the observation is dropped from inventory but the mention and frame stay in the audit trail.

### User says "dormant" but means "gone" (or vice versa)

- `dormant` and `archived` are not interchangeable. Dormant counts as present (bulb in summer); archived does not (plant died).
- If a plant is mistakenly archived, `POST /plants/{id}/unarchive` clears the flag and `recompute_presence` reassigns based on `last_seen`.
- If a plant is mistakenly dormant, edit the observation's presence state from the editor.

### Biodiversity index dropped suddenly after archiving

- Default biodiversity excludes archived plants. Toggle "include archived" on the dashboard to restore the historical view.
- If the drop is unexpected, look for recent archive actions: `SELECT plant_id, removed_on FROM plant_presence WHERE is_archived_tagged=1 ORDER BY removed_on DESC LIMIT 10`.

## Editor + frames

### Sample frame for the mention page / bbox redraw is missing or wrong

- Frames are extracted on demand from the source mp4 and cached at
  `data/frames/<run_id>/glance/frame_<ts_ms>.jpg`. They are not stored in the DB.
- If the source video file is missing (moved, deleted), extraction fails and
  the editor shows a placeholder. Restore the file in `videos/` to fix.
- To force re-extraction of one frame: delete its cached
  `frame_<ts_ms>.jpg`; next page load re-extracts.
- To purge the cache: `rm -rf data/frames/`. Mostly safe - it rebuilds on
  demand - **but** manual-add photos also live there
  (`data/frames/<sentinel_run>/glance/`); a purge deletes them and a
  manual-added plant loses its thumbnail. The photo copy under
  `data/uploads/obs_<id>.jpg` survives a frames-cache purge.

### Redraw bbox: nothing seems to change on the mention page

- The redraw re-runs PlantNet on the new crop and writes fresh
  `plantnet_candidates` (`bbox_source='manual_redraw'`, the prior set stamped
  `superseded_at`). It does **not** re-run the resolver - the top "Candidates"
  list (resolver output) is unchanged by design.
- The fresh results appear in the **"PlantNet candidates"** section, which
  jumps **above** the resolver Candidates after a redraw. Pick one there
  ("Use this identity"). If you only looked at the top Candidates list, that
  is why it looked inert.
- If the PlantNet candidates section is empty: the call may have failed (no
  key, network) or been refused on quota - check `jobs`/logs and the quota
  banner.

### A manual-added plant has no photo / thumbnail

- A manual-add (`/manual-add`) with a photo stores it as the observation's
  frame: a synthetic `timestamp_s` (the observation id) and the photo at
  `data/frames/<sentinel_run>/glance/`. A manual-add with no photo has no
  thumbnail - expected.
- A manual observation lives on the shared "Manual additions" run (the video
  row has sha256 `__manual__`).

## Offline phone viewer

### `garden export-viewer` fails with "No database at data/garden.db" / `unable to open database file`

- The default `DB_PATH` is the **relative** path `data/garden.db`, so it only
  resolves when you run the command from the project root. Running it from
  elsewhere (a common trap: after `cd output/viewer` to serve the last export)
  makes it look for `data/garden.db` under that directory.
- Fix: `cd` back to the project root before `garden export-viewer`, or set
  `DB_PATH` to an absolute path to the `garden.db` you want to export.
- The exporter now checks first and prints this as a clear message; an older
  build raised a raw `sqlite3.OperationalError` here.

### The exported viewer shows leaf placeholders instead of photos

- A plant or zone gets no image when its snapshot cannot be resolved to a file:
  the cached frame is gone and the source video is missing from `videos/`, or a
  pinned user photo file was deleted. The viewer then shows a pressed-leaf
  placeholder for that item - the rest of the bundle is unaffected.
- Fix: restore the source video (or re-pin a photo) and re-export. To confirm
  which items lack images, the export summary prints how many plants and zones
  got images.

### The phone won't offer "Add to Home screen" (only a bookmark)

- Chrome installs a PWA only from a **secure context** - HTTPS or localhost. A
  plain `http://<lan-ip>:PORT/` address often yields just a bookmark, not a
  full install.
- Fix: serve the folder over an HTTPS URL. The simplest is Tailscale Serve
  (`tailscale serve --bg --https=443 http://127.0.0.1:8078` after starting a
  local `http.server` on 8078), which gives an `https://<host>.ts.net/` URL the
  phone can install from. A Tailscale IP is also treated as secure by Chrome.

### Photos are missing after turning Wi-Fi off (they showed while online)

- The photos precache in the **background** after the app first appears, and
  the plant list uses lazy loading (images fetch as they scroll into view). If
  Wi-Fi goes off before the background download finishes, the not-yet-fetched
  images are not on the phone.
- Fix: on the first visit, leave it on the network for a bit, or scroll through
  the plant list once, before going offline. Anything viewed while online is
  cached; the full set finishes in the background given a little time.
- This is expected pacing, not the old bug. The service worker caches images
  individually now (best-effort), so a single failed request no longer discards
  the whole cache - and the app shell, data, and fonts always cache atomically,
  so the viewer itself works offline immediately.

### Changing the home-screen icon

- Default is a botanical leaf glyph generated at export. Use your own with
  `garden export-viewer --icon path/to/image.png` (centre-cropped to a square).
- After re-exporting, the phone keeps the old icon until you reload the app (or
  remove and re-add the home-screen shortcut) - Android caches the manifest.

### The phone viewer shows stale data after editing the inventory

- Expected. The viewer is a point-in-time export with no live sync - that is
  what lets it work with the server off. Re-run `garden export-viewer` and
  reload the app on the phone (the service worker's cache name is stamped per
  export, so a reload picks up the new bundle).

## Logs

- `garden serve` writes structured logs to stderr
- Redirect with shell: `garden serve 2> /tmp/garden.log`
- Per-job logs are persisted on `jobs.message` (current stage detail) and `jobs.error` (failure reason)

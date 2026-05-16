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

- GBIF and Wikipedia results are cached forever in `lookup_cache (channel, query)` with no TTL.
- To force a re-lookup of a single surface form: `DELETE FROM lookup_cache WHERE channel=? AND query=?`.
- To clear the whole cache: `DELETE FROM lookup_cache;`. Safe; next ingest just re-fetches.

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

### Locked DB

- SQLite locks during concurrent writes are usually transient
- If persistent: `lsof data/garden.db` to find the holder, kill if it's a stale process
- The worker and the FastAPI process share one DB; both should be using WAL mode (`PRAGMA journal_mode=WAL`)

## Render

### Render produces a black or corrupt mp4

- Check the filter graph: `garden render <run-id> --dry-run` prints the ffmpeg command
- Run that command manually and inspect ffmpeg's output
- Common cause: a `drawtext` filter with an invalid `fontfile` path; bundled DejaVu Sans should resolve this

### "File missing" on a renders row

- The mp4 was deleted from disk
- Either re-render (button in the renders list) or delete the orphan row from the editor

## Models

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

### Sample frame for mention detail / bbox redraw is missing or wrong

- Frames are extracted on demand from the source mp4 and cached at `data/frames/<run_id>/<video_ts_ms>.jpg`. They are not stored in the DB.
- If the source video file is missing (moved, deleted), extraction fails and the editor falls back to a placeholder image. Restore the file in `videos/` to fix.
- To force re-extraction of a single frame: `rm data/frames/<run_id>/<video_ts_ms>.jpg`. Next page load re-extracts.
- To purge the whole frame cache: `rm -rf data/frames/`. Safe; cache rebuilds on demand.

### Redraw bbox saved but PlantNet candidates didn't change

- Check `plantnet_queue` - the re-run may be queued behind quota
- Check `plantnet_candidates` for the observation: there should be a new row set with `bbox_source='manual_redraw'` and the prior set with `superseded_at` populated
- If neither: the resolver may have decided the new candidates didn't improve the score and kept the old top. Inspect `candidates.channel_evidence` for the mention; the redraw's PlantNet result is in there as the `plantnet` channel score.

## Logs

- `garden serve` writes structured logs to stderr
- Redirect with shell: `garden serve 2> /tmp/garden.log`
- Per-job logs are persisted on `jobs.message` (current stage detail) and `jobs.error` (failure reason)

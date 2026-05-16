# pipeline - end-to-end run

One command runs parse + PlantNet + resolve + carry-truth + eval against the latest transcript.

## 0. Activate venv

```bash
source ~/Projects/.venv/bin/activate
```

```bash
cd ~/Projects/garden-apps/inventory/pipeline
```

The PlantNet API key is loaded automatically from `inventory/.env` (gitignored). If you want to override per-shell, `export PLANTNET_API_KEY=...` takes precedence.

## 1. Confirm Gemma server is up on :8060

```bash
curl -s http://127.0.0.1:8060/v1/models | head -c 200
```

If you see `"Loading model"` or no response, wait for the server to finish loading (or relaunch per `scripts/launch-llm.sh` once T-01 lands; for now the existing pattern is `~/Projects/improvz/scripts/launch-llama-cpp-gemma.sh`) before continuing.

## 2. Dry-run the plan (prints commands, no execution)

```bash
python test.py
```

## 3. Run end-to-end

```bash
python test.py --run
```

This will:
1. Parse the latest transcript (still read from `experiments/E-01/outputs/<latest>/` until a project-root `data/` directory replaces it) into `pipeline/outputs/parse/<ts>/`.
2. Run PlantNet `--from-parse` against that parse, producing a fresh frame extraction + `scores.csv` aligned to the mention indices.
3. Run resolve against both into `pipeline/outputs/resolve/<ts>/`.
4. Carry canonical truth (`pipeline/truth/ground_truth.md`) across to the new parse, writing `<parse_dir>/truth_carried.md`. Default is forgiving: unmatched rows are scored as `unscored`. Pass `--strict-truth` to halt on any NO_MATCH row.
5. Run eval: join carried truth to resolve results by mention_id, write per-mention `08_accuracy.csv`, prepend an Accuracy block to `06_report.md`.

## 4. Inspect outputs

```bash
RESOLVE_DIR=$(ls -1dt outputs/resolve/*/ | head -1 | sed 's:/$::') && echo "$RESOLVE_DIR"
```

```bash
less "$RESOLVE_DIR/06_report.md"
```

```bash
column -t -s, "$RESOLVE_DIR/07_per_mention.csv" | less -S
```

Headline numbers to look at:
- Accuracy block at top of `06_report.md`: top-1 vs top-3, per-status counts (auto_confirm / needs_review / needs_id).
- `07_per_mention.csv`: each mention's spoken_text, top candidate, score, status, slots_hit, channel_evidence breakdown.
- `08_accuracy.csv`: per-mention truth vs predicted, scoring result (correct / wrong_genus / over_specific / under_specific / missing / unscored).

## 5. Modes

```bash
python test.py --run --resolve-only             # skip parse + plantnet, reuse latest of each
python test.py --run --no-e03                   # parse + resolve, no PlantNet
python test.py --run --no-eval                  # skip carry + eval
python test.py --run --strict-truth             # halt if carry has any NO_MATCH rows (default: tolerate)
python test.py --run --e01 <transcript-dir>     # explicit transcript source
python test.py --run --mentions <parse-dir>     # explicit parse dir (implies --resolve-only)
python test.py --run --e03 <plantnet-dir>       # explicit PlantNet dir
```

## What is deterministic and what isn't

- **Parse output is deterministic.** Given a fixed transcript and prompt, `pipeline/outputs/parse/<ts>/02_mentions.json` is byte-identical run-to-run. If it isn't, the model or prompt changed.
- **PlantNet is non-deterministic.** Ranking and scores vary across calls; ~604 score lines in the CSV differ between consecutive runs. Caching is per-mention via `plantnet_candidates`; once written, the row is stable.
- **Wikipedia is non-deterministic.** Top page hits occasionally differ for the same query.
- **Reconsider LLM is non-deterministic.** Mode escalation can flip on borderline cases.
- **Net effect:** top-1 accuracy swings ~5pp run-to-run on the same input. Top-3 is the stable metric.

## Where things land on disk

```
pipeline/outputs/
  parse/<ts>/
    01_transcript_used.txt
    02_mentions.json            # parse output (deterministic for fixed input)
    03_location_events.json
    truth_carried.md            # carried after step 4 of `--run`
  resolve/<ts>/
    04_candidates.json          # per-mention top-N candidates with channel evidence
    05_discourse_clusters.json
    06_report.md                # human-readable report with Accuracy block on top
    07_per_mention.csv          # per-mention status + channel breakdown
    08_accuracy.csv             # per-mention truth vs predicted (when eval ran)
  plantnet/<ts>/
    scores.csv
    frames/<mention_id>.jpg
```

## Iteration patterns

**Resolver-only iteration (no LLM cost, no PlantNet cost):**

```bash
python test.py --run --resolve-only
```

Reuses the latest parse dir and the latest PlantNet dir. Fast loop for changes to `resolve.py`, `discourse.py`, or the reconsider prompts.

**Parse + resolve iteration (no PlantNet cost):**

```bash
python test.py --run --no-e03
```

Useful when changing `parse.py` or `prompts/parse.md` and you only care about resolver behaviour against text channels.

**Single-mention debug:**

The `07_per_mention.csv` shows per-mention `channel_evidence`. To trace a single mention end-to-end, search by `mention_id` in:
- `outputs/parse/<ts>/02_mentions.json`
- `outputs/resolve/<ts>/04_candidates.json`
- `outputs/plantnet/<ts>/scores.csv`

## Common issues

- **PLANTNET_API_KEY is not set** - either add it to `inventory/.env` or pass `--no-e03` to skip PlantNet entirely.
- **No subdirs in E-01/outputs** - transcribe has not run; either run it under `experiments/E-01/` or point at a transcript dir via `--e01 <path>`.
- **Carry step shows NO_MATCH** - the canonical truth file does not have a row for some new mention. By default these are scored `unscored`; add rows to `pipeline/truth/ground_truth.md` or pass `--strict-truth` to force the issue.
- **AMBIGUOUS rows in carry** - the carry script picked the longest candidate. Eyeball the flagged rows; if wrong, tighten the canonical row text.

See `docs/runbook.md` for operational fixes (quota, llama-server, lookup_cache invalidation, status diagnosis).

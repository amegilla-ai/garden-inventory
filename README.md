# garden-inventory

Walk your garden, talk into the camera as you name plants and zones, and get
back a persistent, browsable inventory of what grows where.

## What it does

1. You record a video walking the garden, naming plants and zones as you go
   ("now I'm in the greenhouse... that's rosemary... I think this one's a
   Pelargonium...").
2. The ingest pipeline turns the video into structured inventory data:
   - Extract audio, transcribe with whisper-timestamped (accurate per-word
     timestamps).
   - A local LLM parses plant mentions and zone events from the transcript -
     verbatim, identifying nothing.
   - A VLM places a bounding box on the plant the speaker named; PlantNet
     identifies the plant from that frame crop; GBIF and Wikipedia validate
     the spoken names.
   - The resolver combines text, image, and garden-context evidence into a
     ranked candidate list per mention, with a status of `auto_confirm`,
     `needs_review`, or `needs_id`.
   - Rows land in `data/garden.db`.
3. The web app shows a dashboard, a collection scorecard, three review queues
   (glance / review / unknown), and a per-mention editor where you confirm or
   correct identifications - redraw a bounding box and re-run PlantNet, mark a
   plant unknown, re-attribute observations, or add a plant the pipeline
   missed.

The app produces inventory **data**, not video. (An earlier annotated-video
render pipeline was dropped - see the journal, 2026-05-17.)

Single-user. Phone access via Tailscale. A source-available public release is
a future goal (see License below).

## Project state

A **spec-driven project**. The resolver pipeline, the ingest orchestrator, the
worker, the web app (dashboard, scorecard, three-tier review UX, editor), and
a green-forward visual design are all built and running.

- **Phase 0 (done):** resolver pipeline at `pipeline/`
- **Phase 1 (done):** app scaffolding + ingest stage wrappers
- **Phase 2 (done):** orchestrator, CLI, worker, the editor + review UX
- **Phase 3 (dropped 2026-05-17):** render + compile pipelines - the app
  produces data, not video
- **Phase 4 (in progress):** docs, fixtures, CI, release prep

See `STATUS.md` for where to pick up, `specs/tasks.md` for the task list, and
`docs/user-guide.md` for how to use the app.

## Repo layout

```
inventory/
├── pipeline/            # PRODUCTION resolver: parse, resolve, discourse, prompts, eval
├── experiments/         # E-01..E-14 history (not source of truth)
├── garden_inventory/    # app: config, db, models, stages/, orchestrator, worker,
│                        #      routes/, templates/, static/ (incl. self-hosted fonts)
├── specs/               # requirements.md, design.md, tasks.md, journal.md
├── docs/                # user-guide.md, runbook.md, glossary.md
├── STATUS.md            # where to start
└── CLAUDE.md            # session conventions for Claude Code
```

## Stack

- Python 3.12 (venv at `~/Projects/.venv/`)
- whisper-timestamped for transcription (per-word timestamps)
- Local llama.cpp `llama-server` (OpenAI-compatible) for the parse, reconsider,
  and VLM calls; Gemma 4 26B-A4B is the v1 default and is multimodal (served
  with `--mmproj`)
- PlantNet API for image identification
- GBIF, Wikipedia, and POWO APIs for taxonomy, common names, IUCN status, and
  native distribution
- ffmpeg for audio and frame extraction
- SQLite for inventory storage
- FastAPI + Jinja2 for the web app; one CSS file, self-hosted fonts, no
  frontend framework

## Setup

```bash
source ~/Projects/.venv/bin/activate
cd ~/Projects/garden-apps/inventory
pip install -e .
cp .env.example .env        # then fill in PLANTNET_API_KEY
```

Start the local LLM server (Gemma 4 on `:8060`):

```bash
scripts/launch-llm.sh
```

The `garden` CLI is then on PATH (`garden --help`). Resolver pipeline commands
are in `pipeline/RUN.md`.

## Running the web app

Create or migrate the database, then start the server (the background worker
runs in the same process):

```bash
source ~/Projects/.venv/bin/activate
cd ~/Projects/garden-apps/inventory
garden init-db
garden serve --port 8077
```

`garden init-db` only applies pending schema migrations - it is idempotent
and never drops or recreates an existing database, so it is safe to run
against a populated `data/garden.db`. Which database it (and every other
command) touches is set by `DB_PATH`; for a throwaway development database,
point `DB_PATH` at a different file before running these commands.

`scripts/dev-restart.sh` restarts the running server cleanly during
development.

Open `http://localhost:8077`. The server binds `0.0.0.0`, so from a phone on
the same Tailscale network use the Spark's Tailscale address, e.g.
`http://<spark-tailscale-name>:8077`.

Key pages: `/` dashboard, `/scorecard`, `/plants` (the sortable master plant
table), `/upload` (ingest a video), `/manual-add` (add a missed plant),
`/jobs`, `/review` and `/unknown` (review queues), `/search`. The LLM server
on `:8060` must be running for an ingest; browsing an already-populated
database does not need it.

To ingest a video from the command line instead of the upload page:

```bash
garden ingest videos/your-video.mp4 --mode add_or_update --yes
```

## Config

All config via env vars; defaults are sensible. Copy `.env.example` to `.env`:

- `LLM_BASE_URL` - OpenAI-compatible endpoint (default `http://127.0.0.1:8060/v1`)
- `LLM_MODEL` - model name the server reports
- `VLM_BASE_URL` / `VLM_MODEL` - multimodal endpoint (defaults to LLM if unset)
- `PLANTNET_API_KEY` - free at https://my.plantnet.org/
- `WIKIPEDIA_CONTACT` - contact string for the Wikipedia API User-Agent
- `WHISPER_MODEL` - GGML model filename, default `ggml-large-v3-turbo.bin`
- `GARDEN_AREA_SQM` - garden area, for the species-per-m² metric

Plus the three resolver scoring knobs (see `specs/requirements.md` REQ-016):
`AUTO_CONFIRM_SCORE_MULTI=0.80`, `AUTO_CONFIRM_SCORE_SOLO=0.90`,
`REVIEW_FLOOR=0.30`. The reconsider gates and `PLANTNET_FLOOR` are code-only
calibration in `pipeline/resolve.py`.

## Spoken-cue workflow

Zones are detected from speech, not seeded. The parser emits a zone event only
when you explicitly name or rename a zone ("now I'm in the greenhouse") -
movement alone is not an event. Spoken names become `locations` rows by exact
normalised string match - no fuzzy matching, no suggested list. Variations
like "greenhouse" and "the greenhouse" produce two rows; rename a zone in the
editor to consolidate.

Plant mentions follow the same principle: the parse LLM captures what was said
without identifying anything. The resolver combines that with PlantNet, GBIF,
Wikipedia, and discourse memory to rank candidate identities, and routes
uncertain cases to the review queues for one-click confirmation.

## Ingest modes

You choose a mode per video on the upload screen - whether the video's counts
**add to** or **replace** the existing inventory for the zones it covers.

- **Add or Update** (default): the video's counts are *added* to whatever
  earlier videos recorded for the same zone. Use it for a video covering a new
  part of the garden, or adding plants not yet recorded. Plants the video does
  not mention are left untouched.
- **Full Survey**: the video is a complete re-count of its zones; its counts
  *replace* the existing values. Any plant previously in a covered zone but not
  seen this time is flagged `not_seen_this_run`.

The mode applies to the whole video - a video that re-counts one zone but
extends another should be split into two recordings. See `specs/requirements.md`
REQ-011 for the full semantics, and `docs/runbook.md` if counts came out wrong.

## Documentation

- `docs/user-guide.md` - how to use the app, for the gardener
- `docs/runbook.md` - operational fixes when something breaks
- `docs/glossary.md` - the project's terms
- `specs/` - requirements, design, the task list, the dev journal

## License

**Source-available, not open source.** Licensed under the PolyForm
Noncommercial License 1.0.0 - free to use, modify, and share for any
**noncommercial** purpose (personal, hobby, research, teaching, charity).
**Commercial use requires a separate license** from the copyright holder.
See `LICENSE.md`.

## Public-release notes

- Real-world location data, GPS coordinates, addresses, and recognisable
  garden imagery stay out of the repo (see `.gitignore`)
- Sample fixtures use generic plant names and public-domain photos
- The bundled web fonts are SIL OFL (`garden_inventory/static/fonts/LICENSE.md`)

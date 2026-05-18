# garden-inventory

Walk your garden, talk into the camera as you name plants and locations, and get back an annotated video plus a persistent inventory of what grows where.

## What it does

1. You record a video walking the garden, naming plants and locations as you go ("now I'm in the greenhouse... that's rosemary... I think this one's a Pelargonium...").
2. The ingest pipeline turns the video into structured inventory data:
   - Extract audio, transcribe with whisper.cpp
   - Local LLM parses plant mentions and location events from the transcript
   - PlantNet identifies plants from frames; GBIF and Wikipedia validate textual names
   - Resolver combines text, image, and garden-context evidence (within-run discourse anchors plus your existing inventory and past corrections) into a ranked candidate list per mention with a status of `auto_confirm`, `needs_review`, or `needs_id`
   - VLM positions a bounding box near each plant for label rendering
   - Rows land in `data/garden.db`
3. The web app shows a dashboard, three review queues (glance / review / unknown), and a per-mention detail page where you confirm or correct identifications, optionally redrawing the bounding box to re-run PlantNet on a cleaner crop.
4. A separate render pipeline burns species labels onto the video at the right timestamps, using the inventory's current state.
5. A compile pipeline concatenates multiple rendered videos losslessly.

Single-user. Phone access via Tailscale. Open-source release is a future goal.

## Project state

This is a **spec-driven project**. The resolver pipeline, the ingest
orchestrator, the worker, and the web app (dashboard, scorecard, three-tier
review UX, editor) are all built and running.

- **Phase 0 (DONE):** resolver pipeline at `pipeline/`
- **Phase 1 (DONE):** app scaffolding + ingest stage wrappers (transcribe, parse, validate, resolve, locate, inventory)
- **Phase 2 (DONE):** orchestrator, CLI, worker, the editor + three-tier review UX
- **Phase 3:** render + compile pipelines
- **Phase 4:** polish, fixtures, CI

See `STATUS.md` for where to pick up and `specs/tasks.md` for the ordered task list.

## Repo layout

```
inventory/
├── pipeline/            # PRODUCTION resolver: parse, resolve, discourse, prompts, eval
├── experiments/         # E-01..E-12 history (not source of truth)
├── garden_inventory/    # app: config, db, models, stages/, orchestrator, worker, routes/, templates/
├── specs/               # requirements.md, design.md, tasks.md, journal.md
├── docs/                # glossary.md, runbook.md
├── STATUS.md            # where to start
└── CLAUDE.md            # session conventions for Claude Code
```

## Stack

- Python 3.12 (venv at `~/Projects/.venv/`)
- whisper-timestamped for transcription (accurate per-word timestamps)
- Local llama.cpp `llama-server` (OpenAI-compatible) for the parse, reconsider, and VLM calls; Gemma 4 26B-A4B is the v1 default and is multimodal (served with `--mmproj`)
- PlantNet API for image identification
- GBIF, Wikipedia, and POWO APIs for taxonomy, common names, and native distribution
- ffmpeg for audio extraction, frame extraction, and label rendering
- SQLite for inventory storage
- FastAPI + Jinja2 for the web app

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

Open `http://localhost:8077`. The server binds `0.0.0.0`, so from a phone on
the same Tailscale network use the Spark's Tailscale address, e.g.
`http://<spark-tailscale-name>:8077`.

Key pages: `/` dashboard (inventory, curatorial diversity metrics),
`/scorecard` (collection scored against institutional benchmarks), `/upload`
(ingest a video), `/jobs` (ingest progress), `/review` and `/unknown` (the
review queues). The LLM server on `:8060` must be running for an ingest;
browsing an already-populated database does not need it.

To ingest a video from the command line instead of the upload page:

```bash
garden ingest videos/your-video.mp4 --mode add_or_update --yes
```

## Config

All config via env vars; defaults are sensible. Copy `.env.example` to `.env` and fill in:

- `LLM_BASE_URL` - OpenAI-compatible endpoint (default `http://127.0.0.1:8060/v1`)
- `LLM_MODEL` - model name the server reports
- `VLM_BASE_URL` / `VLM_MODEL` - multimodal endpoint (defaults to LLM if unset)
- `PLANTNET_API_KEY` - free at https://my.plantnet.org/
- `WIKIPEDIA_CONTACT` - contact string for the Wikipedia API User-Agent
- `WHISPER_MODEL` - GGML model filename, default `ggml-large-v3-turbo.bin`

Plus the three resolver scoring knobs (see `specs/requirements.md` REQ-016):

- `AUTO_CONFIRM_SCORE_MULTI=0.80`
- `AUTO_CONFIRM_SCORE_SOLO=0.90`
- `REVIEW_FLOOR=0.30`

The reconsider gates and `PLANTNET_FLOOR` are code-only calibration in
`pipeline/resolve.py`, not env vars - see REQ-016.

## Spoken-cue workflow

Locations are detected from speech, not seeded. The parser emits a location event only when you explicitly name or rename a zone ("now I'm in the greenhouse") - movement alone is not an event. Spoken names become `locations` rows by exact normalised string match - no fuzzy matching, no suggested list. Variations like "greenhouse" and "the greenhouse" produce two rows until you merge them in the editor. Plants mentioned before the first named zone belong to an unnamed segment, which you name in the editor's "Segments to name" view.

Plant mentions follow the same principle: the parse LLM captures what was said (the additive `forms` schema - binomial / single-token / common-name / cultivar phrases) without identifying anything. The resolver combines that with PlantNet, GBIF, Wikipedia, and discourse memory to rank candidate identities, and routes uncertain cases to the review queue for one-click confirmation.

## Ingest modes

You choose a mode per video on the upload screen. It decides whether the
video's counts **add to** or **replace** the existing inventory for the zones
it covers.

- **Add or Update** (default): the video's counts are *added* to whatever
  earlier videos recorded for the same zone. If a zone had 4 of a plant and
  this video records 3 more, the inventory shows 7. Use it when a video covers
  a new part of the garden, or adds plants you had not recorded yet. Plants the
  video does not mention are left untouched.
- **Full Survey**: the video is a complete re-count of its zones; its counts
  *replace* the existing values. If a zone had 4 of a plant and this complete
  survey finds 3, the inventory shows 3. Any plant previously in a covered zone
  but not seen in this video is flagged `not_seen_this_run`.

The mode applies to the whole video. A video that re-counts one zone but only
extends another should be split into two recordings - one per mode. (The
project is built around recording different parts of the garden in different
videos.)

See `specs/requirements.md` REQ-011 for the full semantics, and
`docs/runbook.md` if a video's counts came out wrong.

## Open-source notes

- All real-world location data, GPS coordinates, addresses, or recognisable garden imagery stays out of the repo (see `.gitignore`)
- Sample fixtures use generic plant names and public-domain photos
- LICENSE decision deferred until publish (MIT or Apache-2.0)

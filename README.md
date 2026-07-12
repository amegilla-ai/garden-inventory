# garden-inventory

Walk your garden, talk into the camera as you name plants and the areas you
move through, and get back a persistent, browsable inventory of your
collection, grouped by the zones you named as you walked.

The areas - "the greenhouse", "the front bed" - are the names you say out
loud, not captured locations. The app records no GPS or coordinates; a zone is
simply a label for a stretch of the walk.

## What it does

1. You record a video walking the garden, naming plants and zones as you go
   ("now I'm in the greenhouse... that's rosemary... I think this one's a
   Pelargonium...").
2. The ingest pipeline turns the video into structured inventory data:
   - Extract audio and transcribe it with per-word timestamps.
   - A local language model parses plant mentions and zone events from the
     transcript - verbatim, identifying nothing.
   - A vision model places a bounding box on the plant the speaker named;
     PlantNet identifies the plant from that frame crop; GBIF and Wikipedia
     validate the spoken names.
   - The resolver combines text, image, and garden-context evidence into a
     ranked candidate list per mention, and marks each as confidently
     identified, needing a quick review, or still unknown.
3. The web app shows a dashboard, a collection scorecard, three review queues
   (glance / review / unknown), and a per-mention editor where you confirm or
   correct identifications - redraw a bounding box and re-run PlantNet, mark a
   plant unknown, re-attribute observations, or add a plant the pipeline
   missed.

The app is single-user and produces a browsable inventory database. By
default everything except the taxonomy lookups runs on your own hardware; the
model server can also be pointed at a hosted API (see Hardware below).

You can also export the finished collection as an **offline phone viewer** - a
self-contained web app you add to an Android home screen and browse with the
server switched off (see "Offline phone viewer" below).

## Requirements

- Python 3.12
- A CUDA-capable GPU - transcription runs PyTorch and is much faster on a GPU
  (it also runs CPU-only, more slowly)
- A local OpenAI-compatible model server (for example llama.cpp's
  `llama-server`) running a multimodal model for the parse and vision calls
- ffmpeg, for audio and frame extraction
- A free PlantNet API key - https://my.plantnet.org/

Transcription uses [whisper-timestamped](https://github.com/linto-ai/whisper-timestamped),
which is installed by `pip install -e .` - it runs OpenAI Whisper and refines
word timestamps with DTW on the model's attention weights. The Whisper model
checkpoint downloads automatically on first use; the default is `large-v3`
(about 3 GB), and a smaller one can be chosen with `WHISPER_MODEL`.

Taxonomy data comes from the public GBIF, Wikipedia, and POWO APIs; inventory
is stored in SQLite.

### Hardware

The project was built and tuned for an NVIDIA DGX Spark - a Grace-Blackwell
machine with 128 GB of unified memory - running the language and vision models
locally so that no video or transcript leaves the machine.

That setup is not required. The models are reached over an OpenAI-compatible
HTTP endpoint, so `LLM_BASE_URL` and `VLM_BASE_URL` (see Configuration) can
point at any compatible server - including a hosted API. Using a cloud model
trades the local-only privacy guarantee for not needing a capable GPU; a model
server is just an endpoint to the app, wherever it runs. Transcription still
runs locally and benefits from a GPU.

## Setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env        # then fill in PLANTNET_API_KEY
```

`pip install -e .` puts the `garden` CLI on PATH; run `garden --help` for the
full command list. Transcription (whisper-timestamped) is installed as part of
this; no separate build is needed.

### Model server

The parse and vision stages call a local OpenAI-compatible model server. Any
such server works; the project runs Gemma 4 26B-A4B, a multimodal model whose
vision also serves the plant-bounding-box stage. Two serving paths are set up,
selected by `LLM_BASE_URL` / `LLM_MODEL` in `.env` (see Configuration):

**vLLM (current default, port 8000).** The app's `.env` points here. Uses the
spark-vllm-docker recipe (FP8 online quantisation):

```bash
~/vllm/spark-vllm-docker/run-recipe.sh gemma4-26b-a4b --solo
curl -s http://127.0.0.1:8000/v1/models | head -c 200   # verify
```

The model (`google/gemma-4-26B-A4B-it`) downloads to the Hugging Face cache on
first run. Note: vision (the locate stage) on vLLM is not yet verified against
a live ingest - confirm an image request works before relying on it.

**llama.cpp (fallback, port 8060).** Remove the `LLM_BASE_URL` / `LLM_MODEL`
lines from `.env` to fall back to this. Download the quantised GGUF and its
multimodal projector:

```bash
pip install huggingface_hub
huggingface-cli download unsloth/gemma-4-26b-a4b-it-gguf \
  gemma-4-26B-A4B-it-UD-Q4_K_XL.gguf mmproj-BF16.gguf
scripts/launch-llm.sh                       # uses the cached GGUF on :8060
```

`scripts/launch-llm.sh` expects `llama-server` at `~/llama.cpp/build/bin/`; set
`LLAMA_BIN` if yours is elsewhere. Any other model or server is fine too - just
point `LLM_BASE_URL` / `VLM_BASE_URL` at it.

## Running the web app

Create or migrate the database, then start the server. The background ingest
worker runs in the same process.

```bash
garden init-db
garden serve --port 8077
```

`garden init-db` only applies pending schema migrations - it is idempotent and
never drops or recreates an existing database, so it is safe to run against a
populated one. The `DB_PATH` variable selects which database file every
command uses; point it at a separate file for a throwaway development database.

Open `http://localhost:8077`. The server binds `0.0.0.0`, so it is reachable
from another device on the same network at the host's address. For phone
access over an untrusted network, put it behind a VPN or reverse proxy - the
app has no authentication of its own.

Key pages: `/` dashboard, `/scorecard`, `/plants` (the sortable master plant
table), `/upload` (ingest a video), `/manual-add` (add a missed plant),
`/jobs`, `/review` and `/unknown` (review queues), `/search`. The local model
server must be running to ingest a video; browsing an already-populated
database does not need it.

### Where videos are stored

Videos live in a `videos/` directory in the repo (override with `VIDEOS_DIR`).
The `/upload` page copies an uploaded video there, naming it by its content
hash. To ingest from the command line, pass the path to the video - it can be
anywhere; copying it into `videos/` first is optional:

```bash
garden ingest path/to/your-video.mp4 --mode add_or_update --yes
```

Videos are large and personal - the `videos/` directory is gitignored and
stays out of the repository.

## Offline phone viewer

Export the collection as a self-contained web app you can browse on an Android
phone with the server switched off - useful for checking what is in the garden
while standing in it.

```bash
garden export-viewer --name "My Garden"
```

This writes a `viewer/` folder (default `output/viewer/`; override with
`--out`). It is a pure read of the database and the image caches - it never
writes the database or runs the pipeline, so it is safe to run against a live
collection. Run it from the project root (the default `DB_PATH` is relative);
re-run it whenever you want to refresh the exported copy.

The folder is an installable Progressive Web App: an `index.html` plus a small
vanilla-JS app, a `data.json` snapshot, self-hosted fonts, a service worker
that caches everything for offline use, and compressed WebP photos (one
thumbnail and one detail image per plant, plus a photo per zone - about 20 MB
on a ~300-plant collection). It has four read-only tabs - Garden (count tiles,
diversity metrics, scorecard summary), Zones, Plants (searchable, with a full
taxonomic lineage and native range per plant), and Reports (the scorecard,
threatened taxa, deepest and monotypic genera, native regions, and families by
order - the same figures as the web app).

To get it onto a phone, serve the folder over your network and open it once in
Chrome, then use the browser's **Add to Home screen**:

```bash
cd output/viewer && python3 -m http.server 8078 --bind 0.0.0.0
```

After that first load the app is cached on the phone and works with no network.
Give it a moment on that first visit: the photos download in the background
after the app appears, so leave it on Wi-Fi for a bit (or scroll through the
plant list once) before going offline. Chrome offers a proper install only over
HTTPS or localhost, so a plain `http://` LAN address may only make a bookmark;
a Tailscale (or other HTTPS) URL gives the full install. Refreshing the data is
manual - re-export and reload on the phone.

The home-screen icon defaults to a botanical leaf glyph. To use your own
picture (a photo of the garden, say), pass `--icon`:

```bash
garden export-viewer --name "My Garden" --icon path/to/photo.jpg
```

The image is centre-cropped to a square and written at both required sizes.

## Configuration

All configuration is through environment variables, with sensible defaults.
Copy `.env.example` to `.env` and set what you need:

- `DB_PATH` - inventory database file
- `LLM_BASE_URL` - OpenAI-compatible endpoint for the parse calls. The shipped
  `.env` sets `http://127.0.0.1:8000/v1` (vLLM); the built-in code default if
  unset is `http://127.0.0.1:8060/v1` (llama.cpp). See Model server above.
- `LLM_MODEL` - model name the server reports (`google/gemma-4-26B-A4B-it`
  on vLLM)
- `VLM_BASE_URL` / `VLM_MODEL` - multimodal endpoint (defaults to the LLM
  endpoint if unset)
- `PLANTNET_API_KEY` - your PlantNet key
- `WIKIPEDIA_CONTACT` - contact string for the Wikipedia API User-Agent
- `WHISPER_MODEL` - the Whisper transcription model; the default resolves to
  `large-v3`, and a smaller checkpoint can be named here
- `VIDEOS_DIR` - directory for video files (default `videos/` in the repo)
- `GARDEN_AREA_SQM` - garden area, for the species-per-square-metre metric

Three resolver scoring thresholds are also configurable -
`AUTO_CONFIRM_SCORE_MULTI`, `AUTO_CONFIRM_SCORE_SOLO`, and `REVIEW_FLOOR`;
`.env.example` lists their defaults.

## How zones and plants are detected

Zones come from speech, not a preset list. The parser records a zone event
only when you explicitly name or rename a zone ("now I'm in the greenhouse") -
moving without saying anything is not an event. Spoken names become zone
records by exact normalised string match, with no fuzzy matching: "greenhouse"
and "the greenhouse" produce two separate zones, which you can merge by
renaming one in the editor.

Plant mentions work the same way - the parser captures what was said and
identifies nothing. The resolver then combines that text with PlantNet, GBIF,
Wikipedia, and within-video discourse memory to rank candidate identities, and
routes uncertain cases to the review queues for one-click confirmation.

## Ingest modes

You choose a mode per video on the upload screen - whether the video's counts
**add to** or **replace** the existing inventory for the zones it covers.

- **Add or Update** (default): the video's counts are added to whatever earlier
  videos recorded for the same zone. Use it for a video covering a new part of
  the garden, or adding plants not yet recorded. Plants the video does not
  mention are left untouched.
- **Full Survey**: the video is a complete re-count of its zones; its counts
  replace the existing values. Any plant previously in a covered zone but not
  seen this time is flagged `not_seen_this_run`.

The mode applies to the whole video - a video that re-counts one zone but
extends another should be split into two recordings. `docs/user-guide.md`
covers the count semantics in full.

## Project layout

- `pipeline/` - the resolver pipeline: parse, resolve, discourse, prompts, eval
- `garden_inventory/` - the app: config, database, models, ingest stages, the
  orchestrator and worker, and the FastAPI routes, templates, and static assets;
  also `reports.py` (shared report computations) and `export_viewer.py` +
  `viewer_assets/` (the offline phone viewer)
- `docs/` - user guide, runbook, glossary

## Documentation

- `docs/user-guide.md` - how to use the app, for the gardener
- `docs/runbook.md` - operational fixes when something breaks
- `docs/glossary.md` - the project's terms

## License

**Source-available, not open source.** Licensed under the PolyForm
Noncommercial License 1.0.0 - free to use, modify, and share for any
**noncommercial** purpose (personal, hobby, research, teaching, charity).
**Commercial use requires a separate license** from the copyright holder.
See `LICENSE.md`.

The bundled web fonts are licensed separately under the SIL Open Font License
(`garden_inventory/static/fonts/LICENSE.md`).

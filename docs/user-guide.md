# User guide - garden-inventory

How to use the app: what the pieces mean, and step-by-step walkthroughs of
the common tasks. For operational fixes when something breaks, see
`runbook.md`. For terms, see `glossary.md`.

---

## What the app does

You walk your garden with your phone, narrating what you see ("a young larch
here, three hostas behind it, and that one I'm not sure about"). The app
turns that spoken walkthrough into a persistent, browsable inventory of every
plant - its name, where it is, how many, and how the identification was
reached. You then review and correct what the pipeline got wrong.

There is no video output. The app produces data, not a film.

---

## Concepts

### Mention, observation, plant, zone

These four words are used precisely throughout the app.

- **Mention** - one moment in the recording where you referred to a plant
  ("that hosta"). A mention has a timestamp, the words you said, and a sample
  frame from the video at that moment. It is raw evidence.
- **Observation** - the pipeline's conclusion about one mention: this plant,
  in this zone, this many, with this confidence. An observation belongs to
  one **run** (one ingested video).
- **Plant** - a distinct taxon in your collection (a genus, usually a
  species, sometimes a cultivar). Many observations across many videos can
  point at the same plant.
- **Zone** - a named part of the garden (Back Garden, Terrarium, Front Bed).
  Counts are kept per zone. A plant can exist in more than one zone.

A mention is what you *said*; an observation is what the app *concluded*; the
plant and zone are what the observation points at.

### Editing a plant vs editing an observation

This distinction matters whenever you correct something, so it is worth being
clear about.

- An **observation** is one sighting - the plant seen in one spot in one
  video. Its editable fields are its **count**, its **zone**, and which
  **plant** it is identified as. Editing an observation changes only that one
  sighting.
- A **plant** is the shared taxon record - its **family, genus, species,
  cultivar, common name, and notes**. Editing a plant changes it *everywhere*:
  every observation across every video that points at that plant.

So:

- Wrong count, or recorded in the wrong zone? Edit the **observation** (on its
  mention page).
- The plant's name is incomplete or wrong - a missing species, the wrong
  family? Edit the **plant**, on its plant page (`/plants/{id}`). The mention
  page links through to it; it does not edit the plant itself.
- This sighting is actually a different plant entirely? That is re-attribution
  - "This is actually a different plant" on the mention page moves the one
  observation to another plant, without touching either plant's details.

The rule of thumb: the mention/observation page edits the *sighting*; the
plant page edits the *plant*. To fold two duplicate plant records into one,
see "Merge two plants into one" below.

### The three review tiers

Every observation lands in one of three queues, by how sure the resolver is:

- **Glance** (`/glance`) - `auto_confirm`. The resolver is confident. You
  skim these; you do not have to touch them. Tap "Looks wrong" to demote one
  into Review.
- **Review** (`/review`) - `needs_review`. The resolver had a candidate but
  was not sure - often the spoken name and the photo disagreed. You open it,
  look at the candidates and evidence, and pick.
- **Unknown** (`/unknown`) - `needs_id`. No identity at all - you said you
  did not know the plant, or nothing identified it. You give it a name. A row
  leaves this queue only when it is actually identified.

Work them in any order. A healthy session is: skim Glance, resolve Review,
identify what you can in Unknown.

### How an identification is reached

For each mention the resolver weighs three independent kinds of evidence:

- **Text** - the name you spoke, matched against botanical databases.
- **Image** - PlantNet's identification of the sample frame.
- **Garden context** - what else is known to grow in that zone.

When the spoken name and the photo disagree, the observation is demoted to
Review on purpose - you settle it visually. Garden context only breaks ties;
it never overrides what you actually said.

### The dashboard metrics

The dashboard (`/`) shows count tiles and a **diversity scorecard** - your
collection scored against the kind of benchmarks a botanic garden uses
(family spread, pure-species share, threatened-taxa representation, geographic
origin). `/scorecard` is the full breakdown; `/scorecard/threatened` lists
the threatened plants in your collection.

The diversity block also links to two drill-downs:

- **Regions** (`/diversity/regions`) - the 9 botanical continents the
  collection draws from, and the ones it does not.
- **Taxonomy** (`/diversity/taxonomy`) - the taxonomic shape of the
  collection: the genera you hold deepest (most species), the genera that are
  **monotypic** worldwide (only one species on Earth - Ginkgo, Wollemia), and
  a **family-coverage** view that groups your families by their botanical
  order and shows which whole branches of the plant tree you have nothing in
  yet. Click any family you hold to see its plants. The monotypic genera also
  have their own page at `/diversity/monotypic`.

### Add or Update vs Full Survey

When you ingest a video you choose one of two modes - this is the single most
important choice in the app:

- **Add or Update** - the video's counts are *added* to what each zone
  already holds. Use it for a video covering a *new* part of the garden.
- **Full Survey** - the video's counts *replace* a zone's existing counts.
  Use it when you re-walk and re-count zones you have already recorded.

Picking Add or Update for a video that re-records an existing zone
double-counts every plant in it. The mode applies to the whole video; if one
video re-counts one zone and extends another, record it as two videos.

---

## Walkthroughs

### Record a good walkthrough video

The quality of the inventory depends on the recording. While walking:

- Name each plant out loud as you reach it. A botanical name is best, a
  common name is fine, "I don't know this one" is also fine - say so.
- Give a count when there is more than one ("three of these").
- Hold the camera on each plant for a moment - that frame is what PlantNet
  sees.
- Say which zone you are in when you move ("now in the front bed").
- One mode per video: either a fresh part of the garden, or a re-count of
  zones you have already done. Do not mix.

### Upload a video

1. Go to `/upload`.
2. Either pick **Upload from device** and choose the file, or **From videos
   folder** and select a file already on the Spark. Press **Continue**.
3. The **Confirm ingest** screen shows the video, its duration, and the
   estimated PlantNet calls against today's budget. If the video has been
   ingested before, a warning says so - heed it.
4. Choose the **ingest mode** (see the concept above). Add or Update is the
   default.
5. Press **Queue ingest job**. You land on `/jobs`.

The LLM server must be running for an ingest - vLLM on `:8000` (the current
default; launch with `~/vllm/spark-vllm-docker/run-recipe.sh gemma4-26b-a4b
--solo`), or llama.cpp on `:8060` (fallback). See the README's "Model server"
section.

### Watch a job and read the result

- `/jobs` lists ingest jobs and their state. `/jobs/{id}` is one job's
  detail, including a link to the transcript once transcription is done.
- The job page may not refresh on its own - reload it to see progress.
- When the job finishes, the new observations are in the three review queues.

### Review the glance pass

1. Go to `/glance`. Sort by location or by time.
2. Skim each row - thumbnail, name, zone, count.
3. If one is wrong, press **Looks wrong**. It moves to the Review queue.
4. To inspect a row before deciding, open its **detail** (the mention page).

You do not have to clear Glance. It is a skim, not a queue to empty.

### Resolve a review item

1. Go to `/review` and open a card. This is the **mention page**
   (`/mentions/{id}`).
2. Look at the sample frame and the **Candidates** list - the resolver's
   ranked options with per-channel evidence (text / image / garden context).
3. Pick the correct candidate. If none is right:
   - **Redraw the box** if PlantNet identified the wrong thing in the frame
     (next walkthrough).
   - **Mark unknown** if you genuinely cannot identify it - it moves to the
     Unknown queue.
   - **Edit the identity** directly (the collapsed identity form) if you know
     the name.

### Redraw the crop box and re-run PlantNet

Use this when the frame is right but PlantNet boxed the wrong plant in it.

1. On the mention page, open **Redraw box / Re-run PlantNet**.
2. **Step 1** - drag a box around the correct plant and **Save crop box**.
   Saving the box does not cost a PlantNet request.
3. **Step 2** - **Re-run PlantNet on the saved box**. The fresh results
   appear in the **PlantNet image matches** section, which jumps above the
   resolver's Candidates list.
4. Press **Use this identity** on the right candidate.

The redraw does not re-run the resolver - the top Candidates list is
unchanged by design. Always check the PlantNet matches section after a
redraw.

### Nudge a mention's frame

Sometimes the spoken time is right but the camera reached the plant a moment
later, so the frame shows the previous plant. On the mention page, the frame
has a slider spanning five seconds either side - drag it until the frame
shows the right plant, then **Save this frame**. Saving stays on the
observation page so you can carry on (redraw the box, re-run PlantNet).

### Mark an observation as still unknown

On the mention page, **Mark unknown** when you cannot identify the plant and
do not want it sitting in Review. It moves to the Unknown queue, where it
waits until someone gives it a name.

### Add notes to a plant or a sighting

Two places to jot things down, for two kinds of note:

- **About the plant** (its history, interesting facts, where the species is
  from): open the plant page (`/plants/{id}`), expand **Edit identity &
  notes**, and write in the Notes box. This note belongs to the plant and shows
  at the top of its page.
- **About one sighting** (where this particular plant came from, its condition
  in that video, anything specific to that moment): open the observation from
  its **evidence** link, and use the **Notes for this sighting** box next to the
  count, then **Save count & notes**.

Both kinds of note also travel into the offline phone viewer - the plant note
and any per-sighting notes appear (read-only) on the plant's card there.

### Add a plant the pipeline missed

From the **Add plant** nav link:

1. Upload a photo of the plant - it is shown back on the form.
2. Optional: **Run PlantNet on this photo** to identify it; pick a candidate
   to fill the name (each candidate has GBIF and Wikipedia links to check).
   You can skip this and type the name, or pick an existing plant from the
   collection instead.
3. Choose the **zone** and a count.
4. Press **Add plant**. Leaving the name blank records it as an unknown,
   which then shows in the Unknown queue to identify later.

**Add a plant near an existing one** - from a zone walk card or a mention
page, **Add a plant near here** opens the form anchored to that
observation's video: it joins the same run and zone, and a slider lets you
land on the frame where the new plant appears. Use this to recover a plant
the parser merged or dropped, into the right place in the video.

### Walk a zone

1. From a zone page (`/locations/{id}`), press **Walk this zone**.
2. `/locations/{id}/walk` shows one observation at a time - frame, name,
   family/genus/species, count - with **Prev** / **Next** and a jump-to list.
   Observations are in video order, run by run.
3. Use `[` and `]` to step through, like flipping through the zone in person.
4. **Edit observation** opens the mention page; when you finish editing you
   land back on the same walk card, so you keep your place.

### Reshuffle the thumbnail photos

The dashboard, plant table, zone pages, and the diversity and threatened
lists each show one representative photo per plant or zone - by default the
most recent one. **Shuffle all photos** on the dashboard actions line picks
a new random thumbnail for every plant and zone in one pass and keeps each
choice. The masthead strip at the top of every page also picks up the new
selections where the chosen frame is already cached.

### Rename a zone

On a zone page, use the rename control. Pipeline-named zones often need
tidying ("zone 3" -> "Front Bed").

### Merge two plants into one

Sometimes the same plant ends up as two separate plant records - for example
the resolver recorded one walkthrough's mentions as `Citrus` (genus only) and
another's as `Citrus australasica`, so the master plant table shows two rows
for what is really one plant. To merge them, move every observation off one
record onto the other, then correct the surviving record's details.

1. Decide which record is the **keeper** - usually the one with the more
   complete or correct name.
2. Open the **other** record's plant page (`/plants/{id}` - the one you want
   to empty).
3. In its observation table, tick every row. (If you submit with nothing
   ticked, the app warns you and does nothing.)
4. Under **Move ticked observations to another plant**, choose the keeper from
   the **Move to** list and press **Move ticked observations**. Every ticked
   observation is re-pointed to the keeper and its counts move with it.
5. The emptied record now has zero observations. It is not deleted, but the
   `/plants` table hides plants with no live observations, so it drops out of
   the list on its own.
6. Open the keeper's plant page and use **Edit this plant's identity** (also
   available on any mention page) to fix its name, family, or notes - for
   example adding the species onto a genus-only keeper.

This is a manual merge. The app has no one-click "merge plants" button yet;
moving the observations and editing the survivor does the same job.

### Read the dashboard

- The **count tiles** are the headline totals - plants, observations, zones.
- The **zone table** is per-zone counts; click a zone to open it.
- The **diversity scorecard** scores the collection; open `/scorecard` for
  the full breakdown and `/scorecard/threatened` for the threatened list.
- **Regions** (`/diversity/regions`) and **Taxonomy** (`/diversity/taxonomy`)
  drill into geographic origin and taxonomic shape (deepest genera, monotypic
  genera, family coverage with clickable families).
- `/plants` is the sortable master table - sort by family, genus, species,
  common name, count, or observation count; `/plants?family=NAME` narrows it
  to one family.
- `/search` finds a plant by name or by a note you have added.

### Take the collection with you on a phone

You can export the collection as an offline app for your phone, so you can see
what is in the garden while standing in it - with the server switched off.

1. On the machine that runs the app, from the project root:
   ```bash
   garden export-viewer --name "My Garden"
   ```
   This writes a `viewer/` folder (by default `output/viewer/`). It only reads
   your data - it never changes the inventory - so it is safe to run any time.
   Run it again whenever you want the phone copy to catch up with edits.
2. Serve the folder over your network:
   ```bash
   cd output/viewer && python3 -m http.server 8078 --bind 0.0.0.0
   ```
3. On the phone (on the same network, or over a VPN like Tailscale), open the
   address in Chrome - for example `http://<server-address>:8078/`. Let it load.
4. Use Chrome's **Add to Home screen**. From then on, open it from the
   home-screen icon: it runs full-screen and works offline, because the whole
   thing is cached on the phone after the first load.

The viewer has four tabs. **Garden** shows the count tiles, diversity metrics,
and scorecard summary. **Zones** lists each zone with a photo and its counts,
tapping through to the zone's plants. **Plants** is a searchable list; a plant's
detail card shows its photo, its full classification (order, family, genus,
species), its native range, and which zones it is in. **Reports** carries the
same analytical views as the web app - the scorecard, the threatened taxa, the
deepest and monotypic genera, native regions, and the families-by-order
coverage.

To refresh the phone copy after editing the inventory, re-run
`garden export-viewer` and reload the app on the phone. There is no automatic
sync - the point of the viewer is that it keeps working when the server is off.

---

## What the app does not do

Out of scope by design: GPS / location services, suggested-location lists or
fuzzy name matching, multi-user accounts, non-English transcription, and any
video output. See `specs/journal.md` for why.

# Design brief: garden-inventory dashboard

> A brief to hand to a design model (Gemini / GPT-5 / Claude) for a dashboard
> redesign. Pair it with a current screenshot of the dashboard for before/after
> context. Tool-agnostic - works for any model.

## Product

A single-user web app that turns a spoken garden walkthrough into a plant
inventory. The user records a video naming plants and zones; the app
transcribes it, identifies the plants, and builds a database. The dashboard is
the home screen - the first thing seen on every visit.

## Who reads it

One person - the gardener who owns the collection. Not a data analyst. Viewed
on desktop and on a phone (via Tailscale). A personal, calm, content-first
tool - not a corporate analytics product.

## The collection

A *cultivated botanical collection* - a greenhouse and a bonsai collection,
typically one specimen per species. Treated like a miniature institutional
collection (a small Kew), not a wild ecosystem.

## The problem

The dashboard works but does not *communicate*. It is a stack of equal-weight
sections - a row of identical number cards, a scorecard, a task list, a
table - with no hierarchy and no context. A viewer cannot tell what the metrics
mean, what matters most, or where to look first. We want it redesigned into a
considered, modern page.

## Design language

A **new green-forward design language**, a fuller rethink rather than a
touch-up:

- **Green as a primary surface colour**, not just an accent - the page can use
  green panels, headers, or backgrounds, with a confident modern palette
  around it. Must still support a light and a dark theme.
- **Botanical, warm, calm** - this is a gardener's personal tool. Generous
  whitespace, good type, nothing corporate or clinical.
- **Imagery, three kinds, all wanted:**
  1. *The user's own plant photos.* The app already stores cached video frames
     of the user's actual plants (one per observation). Use these - e.g. a
     curated selection, or a poster-style compilation / collage as a hero
     element on the dashboard. Real content, no new assets needed.
  2. *Botanical illustration.* Decorative line art / leaf motifs to set tone -
     section dividers, a header treatment, accents.
  3. *Icons.* A small consistent icon set beside metrics and sections to make
     the page scannable (leaf, globe, ruler, etc.).
- **Modern but lightweight** - it must render as server-side HTML + one CSS
  file with minimal JavaScript (see Constraints).

## Everything on the page, top to bottom

1. **Top navigation bar** (site-wide). Brand "garden"; links: Dashboard,
   Plants, Scorecard, Upload, Jobs, Review, Unknown, Segments, Quota - the last
   four carry small count badges. A search box (plants / notes). Shared site
   chrome; the brief may restyle it.

2. **Ingest banner** (conditional). When a video is processing, a status strip
   warns the user not to edit. Appears only mid-ingest.

3. **Hero / plant imagery.** New element - a poster-style compilation or
   curated selection of the user's own plant photos, giving the dashboard a
   sense of *their* garden at a glance. Design its placement and treatment.

4. **Metric tiles** - currently ~9 identical cards in one row. They are **two
   distinct groups** the layout must visibly separate:
   - *Inventory counts (plain totals - "how much"):* Zones, Genera, Species,
     Cultivars, Plants (Plants = total individuals). Self-evident; little
     explanation needed.
   - *Curatorial diversity (quality metrics - "how good a collection"):*
     **Taxonomic Breadth** (distinct families + genera - wider family spread =
     more branches of the plant tree of life kept alive); **Geographical Span**
     (native regions drawn from, across 9 botanical continents);
     **Anthropogenic Density** (distinct species per m2 - how much variety
     packed into the space). These need explanation to mean anything and
     currently have no good/bad signal.

5. **Collection Diversity Scorecard.** A heading, a one-line summary ("3 of 4
   institutional targets met"), a link to the full `/scorecard` page, and 4
   benchmark chips - each a value + label, colour-coded pass (green) or
   below-target. This is the page's existing health signal.

6. **Actions.** A short list of tasks needing attention, each a count linking
   onward: "N segments to name", "M to review", "K to identify". When all zero
   it should read as a clean, complete state - not an error.

7. **Active jobs** (conditional). When ingests run, a list with status and
   progress. Hidden when idle.

8. **Zones table.** One row per garden zone; columns Zone, Families, Genera,
   Species, Cultivars, Plants; each zone name links to its own page. The
   per-zone breakdown of the collection.

## What we want from the design

1. **Hierarchy** - a clear visual order; what the eye lands on first, second,
   third.
2. **Grouped meaning** - the two metric groups visibly distinct; each
   curatorial metric communicates *what it measures*, not just a number
   (captions, icons, sectioning).
3. **Health signalling** - the scorecard shows pass/fail; the curatorial
   metrics have none. Propose whether they should and how, without inventing
   fake thresholds.
4. **Imagery integrated, not bolted on** - the plant-photo hero, botanical
   illustration, and icons should feel part of one system.
5. **Responsive** - desktop and narrow phone; the metric grid, hero, and zones
   table all need a mobile story.
6. **Cohesion** - the eight elements read as one designed page, not eight
   stacked widgets.

## Constraints

- Server-rendered HTML (Jinja2) + a single CSS file. **No frontend framework,
  minimal JavaScript.**
- Light **and** dark themes both required.
- Imagery must be lightweight - the plant photos are existing local files; any
  illustration/icons should be SVG or a small icon font, not heavy raster
  assets.
- Conditional sections (ingest banner, active jobs) must look right both
  present and absent.

## Deliverable

Propose the full dashboard design - the new green design language (palette,
type, treatment of imagery), the page layout and hierarchy, and how each of the
eight elements is presented. Detail the metric-tile area and the plant-imagery
hero most; the scorecard, actions, jobs, and zones table can be sketched
lighter but must fit the same system. Deliver as an annotated layout /
wireframe, a description of the visual language, and example HTML + CSS
structure to adapt.

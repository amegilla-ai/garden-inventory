# Plant stories pipeline

How the per-plant "story" text in `plants.notes` is produced. These are
standalone research drivers in `scripts/` - not part of the app or the ingest
pipeline. They use the local Gemma server (vLLM on `:8000`) plus web search and
public APIs, and write Markdown files under `docs/`. Re-runnable and resumable
(each keeps a JSON checkpoint); safe to interrupt.

Run from the repo root with the venv active:

```bash
source ~/Projects/.venv/bin/activate
```

## The four steps

1. **Botanical stories** - `scripts/plant_stories.py` -> `docs/plant-stories.md`
   One sourced write-up per species (wild range, habitat, taxonomy,
   conservation). Sources: Europe PMC + GBIF + web, filtered to credible hosts
   (botanic gardens, herbaria, journals; retail/SEO/Wikipedia blocked).

2. **News / discovery stories** - `scripts/plant_news_stories.py` ->
   `docs/plant-news-stories.md`
   One notable real-world *event* per species (a famous find or rediscovery, a
   plant-hunter, a historical/cultural episode, a news appearance). Uses the
   **Tavily** search API (`TAVILY_API_KEY` in `.env`) because free scraped
   engines (DuckDuckGo, Mojeek) throttle a batch loop; DuckDuckGo HTML is a
   fallback if no key is set. Broader source policy than the botanical pass:
   trusts Tavily's ranking, blocks only retail/social/Wikipedia. Many species
   have no story - those are marked and skipped.

3. **Merge** - `scripts/plant_combine_stories.py` ->
   `docs/plant-combined-stories.md`
   Pairs the two files by scientific name and has Gemma weave each pair into
   one de-duplicated entry (story first, botanical context after; merged source
   list). A guard strips any cited URL not present in the inputs, so no
   fabricated sources survive. This is the file that gets loaded.

4. **Load into the DB** - `scripts/load_stories_to_notes.py`
   Writes `docs/plant-combined-stories.md` into `plants.notes`, matching each
   plant row by genus+species (normalising the hybrid mark, so `Citrus x junos`
   matches `Citrus × junos`). Plants that already have a note keep it - the
   story is appended after a separator, never overwritten.

   ```bash
   python scripts/load_stories_to_notes.py            # dry run - reports matches
   python scripts/load_stories_to_notes.py --apply    # write to the live DB
   ```

   **This writes the live `data/garden.db`.** Back it up first
   (`cp data/garden.db backups/garden.db.pre-...`) - see the no-re-ingest rule
   in `STATUS.md` / `CLAUDE.md`.

Each research script also takes `--limit N`, `--start-at "Genus species"`, and
`--list`.

## Where the notes show up

- Web plant page (`/plants/{id}`) - full-width "Notes" section, Markdown
  rendered via `garden_inventory/story_md.py`.
- Offline phone viewer - the plant card's "Notes" section, same Markdown
  subset rendered by `storyMd` in `viewer_assets/app.js`. Re-run
  `garden export-viewer` after loading notes to pick them up.

Only a small Markdown subset is used and rendered: paragraphs, `## headings`,
`**bold**`, `*italic*`, `[text](url)` links. Both renderers escape first and
allow only http/https links.

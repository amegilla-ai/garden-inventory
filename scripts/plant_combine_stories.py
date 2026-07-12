#!/usr/bin/env python3
"""Merge the botanical and news/discovery story passes into one entry per plant.

Pairs entries from `docs/plant-stories.md` (botanical facts) and
`docs/plant-news-stories.md` (discovery / plant-hunter / news) by scientific
name, then asks the local Gemma server (vLLM on :8000) to weave the two into a
single, non-repetitive story - one metadata line, flowing paragraphs, a merged
source list. Output goes to `docs/plant-combined-stories.md` (for uploading as
the per-plant story). A checkpoint lets a re-run resume.

A species with only one source pass is passed through lightly (no merge call).
No-story news entries (⛔) contribute nothing; the botanical entry stands alone.

Usage:
    python scripts/plant_combine_stories.py [--limit N] [--start-at "Genus species"]
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

import httpx

REPO = Path(__file__).resolve().parent.parent
BOTANICAL_MD = REPO / "docs" / "plant-stories.md"
NEWS_MD = REPO / "docs" / "plant-news-stories.md"
OUT_MD = REPO / "docs" / "plant-combined-stories.md"
CHECKPOINT = REPO / "docs" / ".plant-combined-progress.json"

LLM_URL = "http://127.0.0.1:8000/v1/chat/completions"
LLM_MODEL = "google/gemma-4-26B-A4B-it"

SYSTEM = """You merge two short write-ups about the SAME plant species into one \
clean story for a plant collector. One write-up covers botanical facts (wild \
range, habitat, taxonomy, conservation); the other covers a notable real-world \
story (a discovery, plant-hunter, historical, cultural, or news event).

RULES:
- Produce ONE flowing entry, 2-4 short paragraphs. Do not label or section it.
- Remove duplicated facts. If both mention the native range or family, say it \
once. Keep every distinct fact from both.
- Do NOT add new facts, names, dates, claims, or sources. Use ONLY sentences \
and sources that appear in the two inputs. If a fact or URL is not in either \
input, it must not appear in your output. Do not draw on outside knowledge.
- Keep the tone factual and concrete - no marketing, no filler, no growing \
instructions.
- Lead with whatever is most interesting (often the story), then the botanical \
context, or blend them naturally.
- Preserve the metadata line exactly as given (Family / Native to / IUCN).
- Merge the two source lists into one, de-duplicating identical URLs, keeping \
every distinct source.

Reply with ONLY the finished entry in EXACTLY this markdown, no preamble:

## <HEADING>

**Family:** <...> · **Native to:** <...> · **IUCN:** <...>

<merged paragraphs>

*Sources:* [Title](url) · [Title](url)"""


def _split_entries(path: Path) -> list[str]:
    if not path.exists():
        return []
    _, _, body = path.read_text().partition("\n---\n")
    return [b.strip() for b in body.split("\n---\n")
            if b.strip() and b.strip().startswith("## ")]


def _sci_key(entry: str) -> str:
    """Scientific-name prefix from a '## Genus species — Common MARKER' heading."""
    m = re.match(r"##\s+(.+)", entry)
    if not m:
        return ""
    head = m.group(1)
    head = head.split(" — ")[0].split(" - ")[0]
    # strip a trailing status marker if there was no common-name dash
    head = re.sub(r"\s*[✍️⚠️⛔]+\s*$", "", head)
    return head.strip()


def _is_no_story(entry: str) -> bool:
    return "⛔" in entry or "no notable story located" in entry.lower()


def _clean_heading(entry: str) -> str:
    """Heading line without the status marker, for the merged output."""
    line = entry.splitlines()[0]
    return re.sub(r"\s*[✍️⚠️⛔]+\s*$", "", line).rstrip()


def _input_urls(*entries: str) -> set[str]:
    urls: set[str] = set()
    for e in entries:
        urls.update(re.findall(r"\((https?://[^)]+)\)", e))
    return urls


def _drop_fabricated_sources(entry: str, allowed: set[str]) -> str:
    """Remove any cited link whose URL was not in the input entries."""
    m = re.search(r"(\*Sources:\*\s*)(.*)$", entry, flags=re.DOTALL)
    if not m:
        return entry
    links = re.findall(r"\[([^\]]+)\]\((https?://[^)]+)\)", m.group(2))
    kept = [(t, u) for t, u in links if u in allowed]
    tail = " · ".join(f"[{t}]({u})" for t, u in kept) if kept \
        else "(sources unavailable)"
    return entry[:m.start()] + m.group(1) + tail + "\n"


def merge_one(client: httpx.Client, botanical: str, news: str) -> str:
    user = (f"BOTANICAL WRITE-UP:\n{botanical}\n\n"
            f"STORY WRITE-UP:\n{news}\n\n"
            f"Use this exact heading line: {_clean_heading(botanical)}")
    resp = client.post(
        LLM_URL,
        json={"model": LLM_MODEL,
              "messages": [{"role": "system", "content": SYSTEM},
                           {"role": "user", "content": user}],
              "temperature": 0.3, "max_tokens": 1400},
        timeout=180.0,
    )
    resp.raise_for_status()
    return (resp.json()["choices"][0]["message"].get("content") or "").strip()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--start-at", default=None)
    args = ap.parse_args()

    botanical = {_sci_key(e): e for e in _split_entries(BOTANICAL_MD)}
    news = {_sci_key(e): e for e in _split_entries(NEWS_MD)}

    if not OUT_MD.exists():
        OUT_MD.write_text(
            "# Plant stories (combined)\n\n"
            "One merged story per plant: botanical facts woven together with the "
            "discovery / plant-hunter / news story, de-duplicated. Built by "
            "`scripts/plant_combine_stories.py` from `plant-stories.md` + "
            "`plant-news-stories.md`. This is the file to upload as the per-plant "
            "story.\n\n---\n")

    done: set[str] = set()
    if CHECKPOINT.exists():
        done = set(json.loads(CHECKPOINT.read_text()).get("done", []))

    keys = [k for k in botanical if k]  # every plant with a botanical entry
    todo = [k for k in keys if k not in done]
    if args.start_at:
        idx = next((i for i, k in enumerate(todo) if k == args.start_at), 0)
        todo = todo[idx:]
    if args.limit:
        todo = todo[:args.limit]

    print(f"{len(done)} done, {len(todo)} to merge this run.", flush=True)
    client = httpx.Client()
    for i, key in enumerate(todo, 1):
        t0 = time.time()
        bot = botanical[key]
        nws = news.get(key)
        try:
            if nws and not _is_no_story(nws):
                entry = merge_one(client, bot, nws)
                if "## " not in entry:  # bad model output - fall back
                    entry = bot
                    tag = "botanical-only(fallback)"
                else:
                    entry = _drop_fabricated_sources(entry, _input_urls(bot, nws))
                    tag = "merged"
            else:
                # no story to merge: keep the botanical entry, drop its marker
                entry = _clean_heading(bot) + "\n" + bot.split("\n", 1)[1]
                tag = "botanical-only"
        except Exception as exc:  # noqa: BLE001
            print(f"[{i}/{len(todo)}] {key}: ERROR {exc}", flush=True)
            continue
        with OUT_MD.open("a") as f:
            f.write("\n" + entry.strip() + "\n\n---\n")
        done.add(key)
        CHECKPOINT.write_text(json.dumps({"done": sorted(done)}, indent=1))
        print(f"[{i}/{len(todo)}] {key} [{tag}] ({time.time()-t0:.0f}s)", flush=True)
    print("Done.", flush=True)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""One-off data fix: load the combined plant stories into plants.notes.

Parses docs/plant-combined-stories.md (one entry per species, keyed by
scientific name), matches each plant row in the live DB by genus+species, and
writes the story into plants.notes. Plants that already have a note keep it -
the story is appended after a separator, never overwritten.

Dry-run by default; pass --apply to write. Back up data/garden.db first.

Usage:
    python scripts/load_stories_to_notes.py            # dry run, reports matches
    python scripts/load_stories_to_notes.py --apply    # write to the live DB
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from garden_inventory.config import get_settings
from garden_inventory.db import connect

REPO = Path(__file__).resolve().parent.parent
COMBINED_MD = REPO / "docs" / "plant-combined-stories.md"
SEP = "\n\n---\n\n"  # between an existing note and the appended story


def _norm(key: str) -> str:
    """Normalise a scientific-name key: unify the hybrid mark (× vs x) and
    collapse whitespace, so 'Citrus × junos' matches 'Citrus x junos'."""
    key = key.replace("×", "x")
    key = re.sub(r"\bx\b", "x", key)
    return re.sub(r"\s+", " ", key).strip().lower()


def _parse_stories() -> dict[str, str]:
    """{normalised scientific-name: story markdown body (heading stripped)}."""
    _, _, body = COMBINED_MD.read_text().partition("\n---\n")
    out: dict[str, str] = {}
    for block in body.split("\n---\n"):
        block = block.strip()
        if not block.startswith("## "):
            continue
        head, _, rest = block.partition("\n")
        key = head[3:].split(" — ")[0].split(" - ")[0]
        key = re.sub(r"\s*[✍️⚠️⛔]+\s*$", "", key).strip()
        out[_norm(key)] = rest.strip()
    return out


def _plant_key(genus: str, species: str | None) -> str:
    return _norm(f"{genus} {species}".strip() if species else genus)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    stories = _parse_stories()
    conn = connect(get_settings().db_path)
    plants = conn.execute(
        "SELECT id, genus, species, notes FROM plants "
        "WHERE genus IS NOT NULL AND genus != 'Unidentified'"
    ).fetchall()

    matched = appended = set_new = skipped = 0
    updates: list[tuple[str, int]] = []
    for p in plants:
        key = _plant_key(p["genus"], p["species"])
        story = stories.get(key)
        if not story:
            skipped += 1
            continue
        matched += 1
        existing = (p["notes"] or "").strip()
        if existing and story in existing:
            continue  # already loaded
        if existing:
            new = existing + SEP + story
            appended += 1
        else:
            new = story
            set_new += 1
        updates.append((new, p["id"]))

    print(f"stories parsed:   {len(stories)}")
    print(f"plants:           {len(plants)}")
    print(f"matched a story:  {matched}")
    print(f"  set (was empty): {set_new}")
    print(f"  appended (had a note): {appended}")
    print(f"no story for:     {skipped}")

    if not args.apply:
        print("\nDRY RUN - no writes. Re-run with --apply to write.")
        return

    conn.executemany("UPDATE plants SET notes = ? WHERE id = ?", updates)
    conn.commit()
    print(f"\nAPPLIED: updated {len(updates)} plant rows.")


if __name__ == "__main__":
    main()

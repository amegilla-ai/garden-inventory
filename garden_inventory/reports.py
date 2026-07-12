"""Shared report computations (REQ-042, REQ-048, REQ-063).

Pure functions that turn the live inventory rows (as produced by
`routes.dashboard._inventory_rows`) into the analytical report structures: the
family-coverage-by-order grid, the deepest genera, the monotypic-genus set, the
native-region grouping, and the threatened-taxa list.

These were previously computed inline in the diversity / scorecard routes.
They are lifted here so the web routes and the offline viewer export
(`export_viewer.py`) share one source of truth - the phone reports always match
the web app. No DB, no I/O, no templates.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Iterable
from pathlib import Path

from garden_inventory.taxonomy import _TDWG_LEVEL1

_APG_ORDERS_PATH = Path(__file__).resolve().parent / "data" / "apg_orders.json"

# IUCN categories that count as threatened, most-threatened last (severity order).
THREATENED_IUCN = ("NT", "VU", "EN", "CR", "EW", "EX")
IUCN_LABEL = {
    "NT": "Near Threatened", "VU": "Vulnerable", "EN": "Endangered",
    "CR": "Critically Endangered", "EW": "Extinct in the Wild", "EX": "Extinct",
}


@functools.lru_cache(maxsize=1)
def apg_orders() -> list[dict]:
    """The APG IV order -> family reference, loaded once (REQ-063)."""
    return json.loads(_APG_ORDERS_PATH.read_text())["orders"]


@functools.lru_cache(maxsize=1)
def _family_to_order() -> dict[str, str]:
    """Map each reference family to its APG IV order name."""
    return {fam: o["name"] for o in apg_orders() for fam in o["families"]}


def order_for_family(family: str | None) -> str | None:
    """The APG IV order a family belongs to, or None if unknown/unset."""
    if not family:
        return None
    return _family_to_order().get(family)


def order_coverage(family_counts: dict[str, int]) -> tuple[list[dict], list[dict]]:
    """Group the reference families by order, shaded by plants held (REQ-063).

    Returns (held_orders, gap_orders): orders the collection reaches (>=1 family
    with plants), each with its families and per-family held count and bar
    percentage; and orders it holds nothing in. A held family the reference does
    not know about is folded into an "Other / unplaced" order, never dropped.
    """
    known = {fam for o in apg_orders() for fam in o["families"]}
    max_held = max(family_counts.values(), default=1) or 1

    held_orders: list[dict] = []
    gap_orders: list[dict] = []
    for o in apg_orders():
        fams = [
            {
                "label": fam,
                "count": family_counts.get(fam, 0),
                "pct": round(100 * family_counts.get(fam, 0) / max_held),
            }
            for fam in o["families"]
        ]
        order_held = sum(f["count"] for f in fams)
        entry = {
            "name": o["name"],
            "clade": o["clade"],
            "families": fams,
            "held": order_held,
            "n_held_families": sum(1 for f in fams if f["count"]),
        }
        (held_orders if order_held else gap_orders).append(entry)

    extra = sorted(f for f in family_counts if f not in known)
    if extra:
        held_orders.append({
            "name": "Other / unplaced",
            "clade": "",
            "families": [
                {"label": fam, "count": family_counts[fam],
                 "pct": round(100 * family_counts[fam] / max_held)}
                for fam in extra
            ],
            "held": sum(family_counts[f] for f in extra),
            "n_held_families": len(extra),
        })

    held_orders.sort(key=lambda e: (-e["held"], e["name"]))
    return held_orders, gap_orders


def taxonomy_breakdown(rows: Iterable[dict]) -> dict:
    """Families-by-order coverage, deepest genera, and monotypic genera (REQ-063).

    Returns a dict with `held_orders`, `gap_orders`, `n_families_held`,
    `deep_genera` (2+ species held, each with the species list), and
    `monotypic_plants` (one entry per plant, genus monotypic worldwide) plus its
    `n_monotypic_genera`. Callers add per-plant frame refs / image flags.
    """
    families: dict[str, set[int]] = {}
    genus_species: dict[str, set[str]] = {}
    monotypic: dict[int, dict] = {}

    for r in rows:
        if r["family"]:
            families.setdefault(r["family"], set()).add(r["plant_id"])
        genus = r["genus"]
        if genus and genus != "Unidentified" and r["species"]:
            genus_species.setdefault(genus, set()).add(r["species"])
        if r.get("genus_species_count") == 1 and r["plant_id"] not in monotypic:
            monotypic[r["plant_id"]] = r

    family_counts = {fam: len(ids) for fam, ids in families.items()}
    held_orders, gap_orders = order_coverage(family_counts)
    deep_genera = [
        {"label": genus, "species": sorted(species)}
        for genus, species in sorted(
            genus_species.items(), key=lambda kv: (-len(kv[1]), kv[0])
        )
        if len(species) >= 2
    ]
    monotypic_plants = sorted(
        monotypic.values(), key=lambda p: (p["genus"], p["display_name"])
    )
    return {
        "held_orders": held_orders,
        "gap_orders": gap_orders,
        "n_families_held": len(family_counts),
        "deep_genera": deep_genera,
        "monotypic_plants": monotypic_plants,
        "n_monotypic_genera": len({p["genus"] for p in monotypic_plants}),
    }


def region_groups(rows: Iterable[dict]) -> list[dict]:
    """The 9 TDWG botanical continents, plants from each, and which are absent.

    Each entry: `label`, `plants` (deduped per plant, sorted by name),
    `missing` (True for continents the collection does not reach). Callers add
    frame refs to the plant dicts before use.
    """
    groups: dict[str, dict[int, dict]] = {}
    for r in rows:
        for region in r["native_regions"] or []:
            groups.setdefault(region, {})[r["plant_id"]] = r

    members = [
        {
            "label": region,
            "plants": sorted(plants.values(), key=lambda p: p["display_name"]),
            "missing": False,
        }
        for region, plants in sorted(groups.items())
    ]
    for code in sorted(_TDWG_LEVEL1):
        if code not in groups:
            members.append({"label": code, "plants": [], "missing": True})
    return members


def threatened_plants(rows: Iterable[dict]) -> list[dict]:
    """Live plants in a threatened IUCN category, most-threatened first (REQ-042).

    Deduped per plant. Each entry: `plant_id`, `display_name`, `common_name`,
    `category`, `category_label`. Callers add frame refs / image flags.
    """
    severity = {c: i for i, c in enumerate(reversed(THREATENED_IUCN))}
    seen: set[int] = set()
    out: list[dict] = []
    for r in rows:
        cat = (r.get("iucn_category") or "").upper()
        if cat not in THREATENED_IUCN or r["plant_id"] in seen:
            continue
        seen.add(r["plant_id"])
        out.append({
            "plant_id": r["plant_id"],
            "display_name": r["display_name"],
            "common_name": r.get("common_name"),
            "category": cat,
            "category_label": IUCN_LABEL.get(cat, cat),
        })
    out.sort(key=lambda p: severity.get(p["category"], 0))
    return out

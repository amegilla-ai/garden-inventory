"""Taxonomy enrichment for the curatorial diversity metrics + scorecard.

Three pieces of data the resolver does not collect but the dashboard and
scorecard need:

  - **family** (REQ-012) - the botanical family, for the Taxonomic Breadth
    metric. Source: GBIF `species/match`, whose result carries `family`.
    Keyed on genus (genus -> family is a stable 1:1 mapping).

  - **native_regions** (REQ-012) - the TDWG Level-1 native regions (the 9
    botanical continents), for the Geographical Span metric. Source: POWO
    (Plants of the World Online, Kew's database), whose taxon distribution
    record separates `natives` from `introduced`. GBIF and Wikidata were
    rejected for this - see journal 2026-05-17.

  - **iucn_category** (REQ-042) - the IUCN Red List category, for the
    Threatened Taxa benchmark. Source: GBIF, which mirrors IUCN Red List
    status at `/species/{key}/iucnRedListCategory` - no API token needed.

Results are cached forever in `lookup_cache` (channels `gbif` / `powo` /
`iucn`), so re-running enrichment costs no network calls. POWO has no
official public API; the `/api/2/` endpoints used here are the unofficial
ones `pykew` relies on, scoped to these non-critical metrics.
"""

from __future__ import annotations

import json
import sqlite3

import httpx

_GBIF_MATCH_URL = "https://api.gbif.org/v1/species/match"
_POWO_SEARCH_URL = "https://powo.science.kew.org/api/2/search"
_POWO_TAXON_URL = "https://powo.science.kew.org/api/2/taxon"
_UA = "garden-inventory/0.1 (https://github.com/garden-inventory)"

# TDWG Level-1 botanical continents - the 9 coarsest regions in the World
# Geographical Scheme. POWO's per-location `locationTree` is an unordered flat
# set of all TDWG codes the location belongs to at every level; the Level-1
# region is whichever of these names appears in it.
_TDWG_LEVEL1 = frozenset({
    "AFRICA", "ANTARCTIC", "ASIA_TEMPERATE", "ASIA_TROPICAL", "AUSTRALASIA",
    "EUROPE", "NORTHERN_AMERICA", "PACIFIC", "SOUTHERN_AMERICA",
})


def _cache_get(conn: sqlite3.Connection, channel: str, query: str) -> dict | None:
    row = conn.execute(
        "SELECT response FROM lookup_cache WHERE channel = ? AND query = ?",
        (channel, query),
    ).fetchone()
    return json.loads(row["response"]) if row else None


def _cache_put(conn: sqlite3.Connection, channel: str, query: str, value: dict) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO lookup_cache(channel, query, response, fetched_at) "
        "VALUES (?, ?, ?, datetime('now'))",
        (channel, query, json.dumps(value)),
    )


def gbif_family(conn: sqlite3.Connection, client: httpx.Client, genus: str) -> str | None:
    """Botanical family for a genus, via GBIF species/match. Cached per genus."""
    genus = (genus or "").strip()
    if not genus:
        return None
    cached = _cache_get(conn, "gbif", f"family:{genus.lower()}")
    if cached is not None:
        return cached.get("family")
    family = None
    try:
        r = client.get(
            _GBIF_MATCH_URL,
            params={"name": genus, "kingdom": "Plantae", "rank": "GENUS"},
            timeout=20,
        )
        r.raise_for_status()
        family = r.json().get("family") or None
    except httpx.HTTPError:
        return None
    _cache_put(conn, "gbif", f"family:{genus.lower()}", {"family": family})
    return family


def powo_native_regions(
    conn: sqlite3.Connection, client: httpx.Client, name: str
) -> list[str]:
    """TDWG Level-1 native regions for a taxon, via POWO. Cached per name.

    `name` is the scientific name (`Genus species`, or just `Genus`). Returns
    the distinct Level-1 regions of the taxon's `natives` distribution, e.g.
    `['AUSTRALASIA']`. An empty list means POWO had no taxon, no distribution,
    or only introduced range - all indistinguishable and all "no contribution
    to the span".
    """
    name = (name or "").strip()
    if not name:
        return []
    cached = _cache_get(conn, "powo", name.lower())
    if cached is not None:
        return cached.get("native_regions", [])

    regions: set[str] = set()
    try:
        headers = {"User-Agent": _UA}
        s = client.get(
            _POWO_SEARCH_URL,
            params={"q": name, "f": "species_f"},
            timeout=25,
            headers=headers,
            follow_redirects=True,
        )
        s.raise_for_status()
        results = s.json().get("results", [])
        if results:
            fq_id = results[0].get("fqId")
            if fq_id:
                t = client.get(
                    f"{_POWO_TAXON_URL}/{fq_id}",
                    params={"fields": "distribution"},
                    timeout=25,
                    headers=headers,
                    follow_redirects=True,
                )
                t.raise_for_status()
                # `distribution` may be absent or JSON null (POWO has the
                # taxon but no range record) - both mean no native regions.
                dist = t.json().get("distribution") or {}
                for rec in dist.get("natives") or []:
                    # locationTree is an unordered flat set of every TDWG code
                    # the location belongs to at all levels; the Level-1
                    # botanical continent is whichever _TDWG_LEVEL1 name is in it.
                    for code in rec.get("locationTree") or []:
                        if code in _TDWG_LEVEL1:
                            regions.add(code)
    except httpx.HTTPError:
        # A network failure is transient - do not cache it, so a re-run retries.
        return []
    out = sorted(regions)
    # Cache the result including an empty list (taxon not in POWO, or no native
    # range) so a re-run does not re-query a name POWO simply has nothing for.
    _cache_put(conn, "powo", name.lower(), {"native_regions": out})
    return out


def powo_genus_species_count(
    conn: sqlite3.Connection, client: httpx.Client, genus: str
) -> int | None:
    """Accepted species in a genus worldwide, via POWO. Cached per genus.

    A genus is monotypic when this returns 1. Source: the POWO genus taxon
    record's `childNameUsages`, counting entries of rank SPECIES with
    `taxonomicStatus == Accepted`. Returns None when POWO has no accepted
    genus, no taxon record, or no child usages - all "count unknown",
    distinct from a real count. The sentinel -1 is cached for "looked up,
    nothing found" so a re-run does not re-query.
    """
    genus = (genus or "").strip()
    if not genus:
        return None
    cached = _cache_get(conn, "powo_genus", genus.lower())
    if cached is not None:
        count = cached.get("species_count")
        return count if count and count >= 0 else None

    count: int | None = None
    try:
        headers = {"User-Agent": _UA}
        s = client.get(
            _POWO_SEARCH_URL,
            params={"q": genus, "f": "genus_f"},
            timeout=25,
            headers=headers,
            follow_redirects=True,
        )
        s.raise_for_status()
        results = [
            r for r in s.json().get("results", [])
            if r.get("rank") == "Genus" and r.get("accepted")
        ]
        if results:
            fq_id = results[0].get("fqId")
            if fq_id:
                t = client.get(
                    f"{_POWO_TAXON_URL}/{fq_id}",
                    timeout=25,
                    headers=headers,
                    follow_redirects=True,
                )
                t.raise_for_status()
                usages = t.json().get("childNameUsages") or []
                count = sum(
                    1 for u in usages
                    if u.get("rank") == "SPECIES"
                    and u.get("taxonomicStatus") == "Accepted"
                )
    except httpx.HTTPError:
        # Transient network failure - do not cache, so a re-run retries.
        return None
    # Cache including a 0 result (genus found, no accepted species) and a
    # not-found as -1, both so a re-run does not re-query.
    _cache_put(conn, "powo_genus", genus.lower(),
               {"species_count": count if count is not None else -1})
    return count if count else None


# GBIF reports IUCN status as full-word categories; the scorecard and the
# rest of the system use the standard 2-letter Red List codes.
_GBIF_IUCN_TO_CODE = {
    "EXTINCT": "EX",
    "EXTINCT_IN_THE_WILD": "EW",
    "CRITICALLY_ENDANGERED": "CR",
    "ENDANGERED": "EN",
    "VULNERABLE": "VU",
    "NEAR_THREATENED": "NT",
    "LEAST_CONCERN": "LC",
    "DATA_DEFICIENT": "DD",
}


def iucn_category(
    conn: sqlite3.Connection, client: httpx.Client, genus: str, species: str,
) -> str | None:
    """IUCN Red List category for a species, via GBIF. Cached per binomial.

    GBIF mirrors IUCN Red List status and exposes it at
    `/species/{usageKey}/iucnRedListCategory` - no API token needed, and the
    `species/match` call is one the resolver already makes. Returns the
    standard 2-letter code (LC, NT, VU, EN, CR, ...), or None when GBIF has
    no IUCN status for the taxon. The empty-string sentinel '' is cached for
    "looked up, nothing found" so a re-run does not re-query.
    """
    genus = (genus or "").strip()
    species = (species or "").strip()
    if not genus or not species:
        return None
    key = f"{genus} {species}".lower()
    cached = _cache_get(conn, "iucn", key)
    if cached is not None:
        return cached.get("category") or None

    category = None
    try:
        m = client.get(
            _GBIF_MATCH_URL,
            params={"name": key, "kingdom": "Plantae"},
            timeout=20,
        )
        m.raise_for_status()
        usage_key = m.json().get("usageKey")
        if usage_key:
            r = client.get(
                f"https://api.gbif.org/v1/species/{usage_key}/iucnRedListCategory",
                timeout=20,
            )
            if r.status_code == 200:
                word = (r.json().get("category") or "").upper()
                # NOT_EVALUATED and unknown words map to no category.
                category = _GBIF_IUCN_TO_CODE.get(word)
    except httpx.HTTPError:
        # Transient network failure - do not cache, so a re-run retries.
        return None
    _cache_put(conn, "iucn", key, {"category": category or ""})
    return category


def enrich_plant(
    conn: sqlite3.Connection, client: httpx.Client, plant_id: int
) -> None:
    """Fill `family`, `native_regions`, `iucn_category` on a plant if unset.

    Idempotent: an already-enriched column is left alone, and the underlying
    GBIF/POWO results are cached, so re-running is cheap. `native_regions` is
    stored as a JSON array; '[]' (looked up, none found) counts as set. IUCN
    needs a species binomial - it is skipped for genus-only plants.
    """
    row = conn.execute(
        "SELECT genus, species, family, native_regions, iucn_category, "
        "genus_species_count "
        "FROM plants WHERE id = ?",
        (plant_id,),
    ).fetchone()
    if row is None:
        return

    if not row["family"]:
        family = gbif_family(conn, client, row["genus"])
        if family:
            conn.execute(
                "UPDATE plants SET family = ? WHERE id = ?", (family, plant_id)
            )

    if row["genus_species_count"] is None:
        count = powo_genus_species_count(conn, client, row["genus"])
        if count is not None:
            conn.execute(
                "UPDATE plants SET genus_species_count = ? WHERE id = ?",
                (count, plant_id),
            )

    if row["native_regions"] is None:
        sci = row["genus"]
        if row["species"]:
            sci = f"{row['genus']} {row['species']}"
        regions = powo_native_regions(conn, client, sci)
        conn.execute(
            "UPDATE plants SET native_regions = ? WHERE id = ?",
            (json.dumps(regions), plant_id),
        )

    # IUCN needs a species binomial. The column stores '' for "looked up,
    # nothing found" so it counts as set and is not re-queried.
    if row["iucn_category"] is None and row["species"]:
        cat = iucn_category(conn, client, row["genus"], row["species"])
        conn.execute(
            "UPDATE plants SET iucn_category = ? WHERE id = ?",
            (cat or "", plant_id),
        )


def enrich_all(conn: sqlite3.Connection) -> dict:
    """Enrich every plant missing family, native_regions, or IUCN status.

    The one-off populate path - run after a migration or to backfill. New
    plants are also enriched at write_inventory time via enrich_plant.
    """
    missing = ("family IS NULL OR native_regions IS NULL "
               "OR (iucn_category IS NULL AND species IS NOT NULL) "
               "OR genus_species_count IS NULL")
    ids = [
        r["id"]
        for r in conn.execute(f"SELECT id FROM plants WHERE {missing}").fetchall()
    ]
    with httpx.Client() as client:
        for plant_id in ids:
            enrich_plant(conn, client, plant_id)
    conn.commit()
    with_family = conn.execute(
        "SELECT COUNT(*) FROM plants WHERE family IS NOT NULL"
    ).fetchone()[0]
    with_regions = conn.execute(
        "SELECT COUNT(*) FROM plants "
        "WHERE native_regions IS NOT NULL AND native_regions != '[]'"
    ).fetchone()[0]
    with_iucn = conn.execute(
        "SELECT COUNT(*) FROM plants "
        "WHERE iucn_category IS NOT NULL AND iucn_category != ''"
    ).fetchone()[0]
    with_genus_count = conn.execute(
        "SELECT COUNT(*) FROM plants WHERE genus_species_count IS NOT NULL"
    ).fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM plants").fetchone()[0]
    return {
        "enriched": len(ids),
        "with_family": with_family,
        "with_regions": with_regions,
        "with_iucn": with_iucn,
        "with_genus_count": with_genus_count,
        "total": total,
    }

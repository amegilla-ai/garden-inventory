"""Curatorial diversity metrics (REQ-012).

This garden is a cultivated collection - a greenhouse and a bonsai collection,
one specimen per species. It is an *ex-situ* botanical archive, not a wild
ecosystem. The ecological indices the dashboard used to show (Shannon H',
Simpson D) need population *evenness* to be meaningful; with one individual
per species they collapse to a noisy function of richness alone. They are
replaced (journal 2026-05-17) by the three metrics botanical institutions use
for collections:

  - **Taxonomic Breadth** - distinct families and distinct genera. The wider
    the family spread, the more evolutionary lineages the collection keeps.
  - **Geographical Span** - distinct TDWG Level-1 native regions (the 9
    botanical continents) the collection draws from.
  - **Anthropogenic Density** - distinct species per square metre of garden.

Input is a list of observation records, each a mapping with `genus`,
`species`, `family`, `native_regions` (list), and `identification_confidence`.
A plant counts once toward breadth/span regardless of how many observations
or individuals it has - these are collection metrics, not abundance metrics.

Pure functions - no DB, no I/O. The route layer queries the rows and supplies
the garden area.
"""

from __future__ import annotations

from collections.abc import Iterable

from pipeline.resolve import UNIDENTIFIED_GENUS


def _kept(observations: Iterable[dict], min_confidence: float) -> list[dict]:
    """Observations clearing the confidence filter."""
    kept = []
    for obs in observations:
        conf = obs.get("identification_confidence")
        if conf is not None and conf < min_confidence:
            continue
        kept.append(obs)
    return kept


def _identified(observations: Iterable[dict]) -> list[dict]:
    """Observations with a real taxon - the `Unidentified` sentinel excluded.

    The sentinel is a placeholder for a plant the speaker did not identify; it
    is not a taxon and must not count toward families / genera / species /
    density / the scorecard benchmarks. It still counts as an individual plant
    in the zone (`total_individuals`), so the filter is applied only to the
    taxonomic sets, not to `_kept` wholesale."""
    return [o for o in observations if o.get("genus") != UNIDENTIFIED_GENUS]


def _species_key(obs: dict) -> tuple[str, str]:
    """Species-level identity: (genus, species). NULL species -> '' so a
    genus-only plant is its own species bucket, distinct from named species."""
    return (obs.get("genus") or "", obs.get("species") or "")


def metrics(observations: Iterable[dict], min_confidence: float = 0.0,
            garden_area_sqm: float = 0.0) -> dict:
    """The three curatorial metrics for a set of observations.

    Returns:
      families            - count of distinct botanical families
      genera              - count of distinct genera
      regions             - count of distinct TDWG L1 native regions
      region_names        - the distinct region names themselves (sorted)
      species             - count of distinct species (the density numerator)
      density_per_sqm     - species / garden_area_sqm, or None when area unset
      garden_area_sqm     - echoed back for display
    """
    kept = _kept(observations, min_confidence)
    identified = _identified(kept)

    families = {o["family"] for o in identified if o.get("family")}
    genera = {o["genus"] for o in identified if o.get("genus")}
    species = {_species_key(o) for o in identified if o.get("genus")}

    regions: set[str] = set()
    for o in identified:
        for r in o.get("native_regions") or []:
            regions.add(r)

    density = (
        len(species) / garden_area_sqm
        if garden_area_sqm and garden_area_sqm > 0
        else None
    )

    return {
        "families": len(families),
        "genera": len(genera),
        "regions": len(regions),
        "region_names": sorted(regions),
        "species": len(species),
        "density_per_sqm": density,
        "garden_area_sqm": garden_area_sqm,
    }


def zone_counts(observations: Iterable[dict], min_confidence: float = 0.0) -> dict:
    """Per-zone breakdown in the same vocabulary as the collection count tiles.

    Returns distinct `families`, `genera`, `species`, `cultivars`, and `plants`
    (summed individuals, NULL count -> 1). `total_individuals` is kept as an
    alias of `plants` for callers that have not migrated. No density - the
    garden area is garden-wide, there is no per-zone area.
    """
    kept = _kept(observations, min_confidence)
    identified = _identified(kept)
    total = sum((o.get("count") or 1) for o in kept)
    families = {o["family"] for o in identified if o.get("family")}
    genera = {o["genus"] for o in identified if o.get("genus")}
    species = {_species_key(o) for o in identified if o.get("genus")}
    cultivars = {o.get("display_name") or id(o) for o in identified if o.get("cultivar")}
    return {
        "families": len(families),
        "genera": len(genera),
        "species": len(species),
        "cultivars": len(cultivars),
        "plants": total,
        "total_individuals": total,
    }


# IUCN Red List categories that count as "threatened" for the scorecard.
# NT (Near Threatened) is included alongside the three threatened classes and
# the two extinct-in/from-wild classes - all are conservation-significant.
_THREATENED_IUCN = frozenset({"NT", "VU", "EN", "CR", "EW", "EX"})


def _density_row(n_species: int, garden_area_sqm: float) -> dict:
    """The species-density benchmark row (REQ-052). Informational only -
    `met` is None so the scorecard renders a neutral em-dash, not a verdict.
    A domestic ex-situ collection's density is mechanically higher than an
    institutional botanical garden's because cultivated area is much smaller,
    so a met/below comparison would be misleading.
    """
    if garden_area_sqm and garden_area_sqm > 0:
        value = f"{n_species / garden_area_sqm:.2f}"
        note = ("Distinct species per square metre of cultivated area. "
                "Higher in dense ex-situ collections by design, lower in "
                "institutional gardens that span hectares including paths "
                "and lawns.")
    else:
        value = "-"
        note = ("Distinct species per square metre. Set the garden area on "
                "Settings to compute this.")
    return {
        "key": "density",
        "label": "Species per m²",
        "value": value,
        "met": None,
        "target": "-",
        "institutional": (
            "Kew ~0.04, Edinburgh ~0.05, Cambridge ~0.05 species/m² "
            "(institutional ex-situ figures over their cultivated grounds)."
        ),
        "note": note,
    }


def scorecard(observations, min_confidence: float = 0.0,
              garden_area_sqm: float = 0.0) -> dict:
    """Score the collection against botanical-institution benchmarks (REQ-042).

    Returns a dict with `benchmarks` - a list of one dict per scored row, each
    with: key, label, value (display string), met (bool, or None when the
    figure is undefined), target (home-collector target string), institutional
    (world-class benchmark string), note. Also returns the raw figures the
    dashboard summary uses.

    `garden_area_sqm` drives the species-density row (REQ-052). When 0 (the
    unset case) the row's value is `"-"` and the note invites the user to
    set the area on the Settings page.
    """
    kept = _kept(observations, min_confidence)
    # `total_plants` counts every individual, the `Unidentified` sentinel
    # included - an unidentified plant is still a plant in the collection, and
    # it correctly drags the taxa-to-plant ratio up until identified. Every
    # taxon-derived figure below excludes the sentinel (it is not a taxon).
    identified = _identified(kept)

    total_plants = sum((o.get("count") or 1) for o in kept)
    species = {_species_key(o) for o in identified if o.get("genus")}
    n_species = len(species)
    families = {o["family"] for o in identified if o.get("family")}
    n_families = len(families)

    # Taxa-to-plant ratio: total individuals per distinct species. Lower is a
    # more efficient living library. Undefined with no species.
    ratio = total_plants / n_species if n_species else None

    # Pure species: a plant with a known species and no cultivar. Counted over
    # distinct plants (display_name), not observations.
    plants_seen = {}
    for o in identified:
        plants_seen[o.get("display_name") or id(o)] = o
    distinct_plants = list(plants_seen.values())
    pure = [o for o in distinct_plants if o.get("species") and not o.get("cultivar")]
    pure_pct = (100.0 * len(pure) / len(distinct_plants)
                if distinct_plants else None)

    # Threatened taxa: distinct plants in a threatened IUCN category.
    threatened = {
        o.get("display_name")
        for o in distinct_plants
        if (o.get("iucn_category") or "").upper() in _THREATENED_IUCN
    }
    n_threatened = len(threatened)

    benchmarks = [
        {
            "key": "ratio",
            "label": "Taxa-to-plant ratio",
            "value": f"{ratio:.2f}" if ratio is not None else "-",
            "met": (ratio < 2.0) if ratio is not None else None,
            "target": "< 2.0",
            "institutional": "1.7-2.5 (Cambridge ~1.75, RBG Edinburgh ~2.6)",
            "note": "Individuals per distinct species. Lower is a more "
                    "efficient living library - fewer redundant duplicates.",
        },
        {
            "key": "families",
            "label": "Phylogenetic families",
            "value": str(n_families),
            "met": n_families >= 20,
            "target": ">= 20",
            "institutional": "100+ (Arnold Arboretum)",
            "note": "Distinct botanical families - how many separate branches "
                    "of the plant tree the collection spans.",
        },
        {
            "key": "pure_species",
            "label": "Pure species share",
            "value": f"{pure_pct:.0f}%" if pure_pct is not None else "-",
            "met": (pure_pct >= 40.0) if pure_pct is not None else None,
            "target": ">= 40%",
            "institutional": "50-80% wild-sourced",
            "note": "Share of plants that are true species, not cultivars or "
                    "hybrids. A proxy for wild provenance, which the system "
                    "cannot verify directly.",
        },
        {
            "key": "threatened",
            "label": "Threatened taxa",
            "value": str(n_threatened),
            "met": n_threatened >= 3,
            "target": ">= 3",
            "institutional": "1000+ threatened species",
            "note": "Plants in an IUCN Red List threatened category "
                    "(NT/VU/EN/CR/EW/EX), via GBIF.",
        },
        # Species density (REQ-052). Informational: domestic ex-situ
        # collections are not directly comparable to institutional gardens
        # (the institutional figures count taxa over hectares of cultivated
        # grounds including paths, lawns, large-canopy trees, so the
        # species/m² number is always far lower). The row shows the figure
        # and the institutional reference but has no met/below verdict.
        _density_row(n_species, garden_area_sqm),
    ]

    met = [b for b in benchmarks if b["met"] is True]
    return {
        "benchmarks": benchmarks,
        "total_plants": total_plants,
        "species": n_species,
        "families": n_families,
        "ratio": ratio,
        "pure_pct": pure_pct,
        "threatened": n_threatened,
        "met_count": len(met),
        "scored_count": sum(1 for b in benchmarks if b["met"] is not None),
    }

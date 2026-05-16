"""Biodiversity indices (REQ-012): Shannon H' and Simpson D.

Computed at two granularities (REQ-012):
  - species level: group by (genus, species); NULL species folds genus-only
    plants into one species group, distinct species are distinct buckets.
  - cultivar level: group by `display_name`; each cultivar is its own bucket.

Input is a list of observation records, each a mapping with `genus`,
`species`, `cultivar`, `count`, and `identification_confidence`. An optional
confidence threshold excludes low-confidence observations from the indices.

Pure functions - no DB, no I/O. The route layer queries observations and the
dashboard picks the granularity.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable

from garden_inventory.models import Plant


def species_key(obs: dict) -> tuple[str, str]:
    """Species-level bucket key. NULL species -> empty string, so a genus-only
    plant and a species-level plant of the same genus stay distinct buckets
    only when the species is actually known."""
    return (obs.get("genus") or "", obs.get("species") or "")


def cultivar_key(obs: dict) -> str:
    """Cultivar-level bucket key: the plant's display name."""
    return Plant(
        genus=obs.get("genus") or "",
        species=obs.get("species"),
        cultivar=obs.get("cultivar"),
    ).display_name


def _abundances(
    observations: Iterable[dict],
    key,
    min_confidence: float = 0.0,
) -> list[int]:
    """Sum counts per bucket, after dropping observations below the confidence
    threshold. Returns the abundance of each bucket (order irrelevant)."""
    buckets: Counter = Counter()
    for obs in observations:
        conf = obs.get("identification_confidence")
        if conf is not None and conf < min_confidence:
            continue
        count = obs.get("count")
        if not count or count <= 0:
            continue
        buckets[key(obs)] += count
    return [n for n in buckets.values() if n > 0]


def shannon(abundances: list[int]) -> float:
    """Shannon diversity index H' = -sum(p_i * ln p_i).

    0.0 for a single bucket (or empty); ln(N) for N equally-abundant buckets.
    """
    total = sum(abundances)
    if total == 0:
        return 0.0
    h = 0.0
    for n in abundances:
        p = n / total
        h -= p * math.log(p)
    return h


def simpson(abundances: list[int]) -> float:
    """Simpson diversity index D = 1 - sum(p_i^2).

    The probability two random individuals are different buckets. 0.0 for a
    single bucket; approaches 1 as diversity rises.
    """
    total = sum(abundances)
    if total == 0:
        return 0.0
    return 1.0 - sum((n / total) ** 2 for n in abundances)


def indices(
    observations: Iterable[dict],
    granularity: str = "species",
    min_confidence: float = 0.0,
) -> dict:
    """Shannon + Simpson for a set of observations at the given granularity.

    `granularity` is 'species' or 'cultivar'. Returns
    {shannon, simpson, bucket_count, total_individuals}.
    """
    observations = list(observations)
    key = species_key if granularity == "species" else cultivar_key
    abundances = _abundances(observations, key, min_confidence)
    return {
        "shannon": shannon(abundances),
        "simpson": simpson(abundances),
        "bucket_count": len(abundances),
        "total_individuals": sum(abundances),
    }

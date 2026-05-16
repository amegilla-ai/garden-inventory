"""Discourse memory for E-11.

Tracks resolved mentions during a walk so that later mentions can leverage
earlier successful resolutions of phonetically-similar surface forms as
contextual evidence. This is the "local discourse continuity" channel ChatGPT
recommended across 13/5/26-5 through 13/5/26-10.

Three concerns:

1. **Surface-form clustering** (upstream of LLM, deterministic).
   Phonetic similarity via Double Metaphone after stripping leading articles,
   numbers and deictics. Two surface forms share a cluster when their
   metaphone codes match. Conservative: false merges are catastrophic
   (Callistemon vs Callitris), missed merges are tolerable.

2. **Anchor-strength categorisation** (after each resolution).
   `tentative` / `supported` / `stable` / `canonical`. Only `stable` and
   `canonical` are surfaced to the LLM as prior_local_resolutions evidence.
   Anchor poisoning guard.

3. **prior_local_resolutions exposure** (input to LLM).
   For each cluster, expose the most-evidenced resolution member (genus +
   anchor_strength + anchor_basis), the surface-form family, but not
   per-mention details. Categorical strings, no float arithmetic.

Module is pure-Python and self-contained. No LLM dependencies. The cluster
state is mutated by resolve.py as each mention completes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from metaphone import doublemetaphone

AnchorStrength = Literal["tentative", "supported", "stable", "canonical"]


# Leading words that should be stripped before computing the metaphone of a
# surface form. Articles, numerals, deictics, count phrases. The stripping
# runs repeatedly until the prefix stops matching, so "one more" / "another
# one of these" peel off cleanly.
_LEADING_GLUE_TOKENS = {
    "a", "an", "the", "this", "that", "these", "those", "some", "any",
    "one", "two", "three", "four", "five", "six", "seven", "eight",
    "nine", "ten", "eleven", "twelve",
    "another", "more", "few", "several", "many", "multiple",
    "of", "is", "are", "was", "were", "be",
    "here", "there", "yeah",
}
_TRAILING_GLUE_TOKENS = {
    "there", "here", "yeah",
    "on", "in", "at",
}


def _tokens(s: str) -> list[str]:
    return [t for t in re.split(r"[^\w']+", s.strip().lower()) if t]


def normalise_surface_form(s: str | None) -> str:
    """Strip leading and trailing glue tokens so phonetically-equivalent
    surface forms collapse to the same string. Empty/None returns ''."""
    if not s:
        return ""
    toks = _tokens(s)
    # Peel leading glue tokens.
    while toks and toks[0] in _LEADING_GLUE_TOKENS:
        toks.pop(0)
    # Peel trailing glue (rare but seen in "another bottle tree there").
    while toks and toks[-1] in _TRAILING_GLUE_TOKENS:
        toks.pop()
    return " ".join(toks)


def metaphone_code(s: str) -> str:
    """Single-string Double Metaphone code. Returns the primary code; the
    secondary code is dropped (would create more false merges than wins on
    our transcript shape)."""
    if not s:
        return ""
    primary, _secondary = doublemetaphone(s)
    return primary


@dataclass
class ClusterMember:
    """One resolved mention's contribution to a discourse cluster."""
    mention_id: str
    surface_form: str
    resolved_genus: str | None
    resolved_species: str | None
    confidence: float
    # Why this resolution earned its anchor strength. Used for transparency
    # in prior_local_resolutions output to the LLM.
    basis: list[str] = field(default_factory=list)


@dataclass
class Cluster:
    """A phonetically-similar surface-form family across the walk."""
    code: str  # metaphone code shared across members
    members: list[ClusterMember] = field(default_factory=list)

    @property
    def surface_form_family(self) -> list[str]:
        """Deduplicated normalised surface forms used by members."""
        seen: set[str] = set()
        out: list[str] = []
        for m in self.members:
            nf = m.surface_form
            if nf and nf not in seen:
                seen.add(nf)
                out.append(nf)
        return out

    def dominant_resolution(self) -> tuple[str | None, str | None, list[str]]:
        """Pick the cluster's representative resolution. Strategy:

          1. If multiple members agree on (genus, species), take that.
          2. Otherwise the highest-confidence resolved member.
          3. Returns (genus, species, basis_tags).

        basis_tags accumulates qualitative reasons - 'repeated_resolution',
        'high_confidence' - used later in anchor_strength.
        """
        resolved = [m for m in self.members if m.resolved_genus]
        if not resolved:
            return None, None, []

        # Count (genus, species) agreement
        counts: dict[tuple[str | None, str | None], int] = {}
        for m in resolved:
            key = (m.resolved_genus, m.resolved_species)
            counts[key] = counts.get(key, 0) + 1
        # Most-agreed key; tie-break by highest confidence
        best_key = max(counts.keys(), key=lambda k: (counts[k], max(
            m.confidence for m in resolved if (m.resolved_genus, m.resolved_species) == k
        )))
        basis: list[str] = []
        if counts[best_key] >= 2:
            basis.append("repeated_resolution")
        if any(
            m.confidence >= 0.85
            for m in resolved
            if (m.resolved_genus, m.resolved_species) == best_key
        ):
            basis.append("high_confidence")
        return best_key[0], best_key[1], basis


class DiscourseMemory:
    """Cluster store for one walk. Mutated incrementally as resolve.py
    processes mentions in order."""

    def __init__(self) -> None:
        self._clusters: dict[str, Cluster] = {}

    # ---- cluster identification ----

    def _form_code(self, form_value: str | None) -> str:
        """Return the metaphone code for a single form-slot value, or ''."""
        norm = normalise_surface_form(form_value)
        return metaphone_code(norm)

    def codes_for_mention(self, forms: dict) -> list[tuple[str, str]]:
        """For a mention's forms dict, yield (code, normalised_surface_form)
        pairs for each populated slot. Only the slots that carry actual
        identifier content - skip empty values."""
        out: list[tuple[str, str]] = []
        seen_codes: set[str] = set()
        for slot in ("binomial_phrase", "single_token_phrase",
                     "common_name_phrase", "cultivar_phrase"):
            val = forms.get(slot)
            if not val:
                continue
            norm = normalise_surface_form(val)
            if not norm:
                continue
            code = metaphone_code(norm)
            if not code or code in seen_codes:
                continue
            seen_codes.add(code)
            out.append((code, norm))
        return out

    # ---- writing: record a resolution ----

    def record_resolution(
        self,
        mention_id: str,
        forms: dict,
        resolved_genus: str | None,
        resolved_species: str | None,
        confidence: float,
        evidence_basis: list[str] | None = None,
    ) -> None:
        """Update the cluster store with this mention's resolved taxa.
        evidence_basis is what the resolver knows about this specific
        resolution (e.g. ['structured_match', 'explicit_binomial'])."""
        for code, norm in self.codes_for_mention(forms):
            cluster = self._clusters.setdefault(code, Cluster(code=code))
            cluster.members.append(ClusterMember(
                mention_id=mention_id,
                surface_form=norm,
                resolved_genus=resolved_genus,
                resolved_species=resolved_species,
                confidence=float(confidence or 0.0),
                basis=list(evidence_basis or []),
            ))

    # ---- reading: surface anchors for a future mention ----

    def anchors_for_forms(self, forms: dict) -> list[dict]:
        """Return prior_local_resolutions entries that should be surfaced to
        the LLM for a mention with these forms. Only stable/canonical
        anchors are returned (anchor-poisoning guard).
        """
        out: list[dict] = []
        for code, _norm in self.codes_for_mention(forms):
            cluster = self._clusters.get(code)
            if not cluster or not cluster.members:
                continue
            strength, basis = self._anchor_strength(cluster)
            # Surface supported anchors too. Mode C in extract.md treats
            # supported as moderate evidence, weaker than stable/canonical -
            # the strength label itself is the anchor-poisoning safeguard,
            # not the surfacing filter.
            if strength not in ("supported", "stable", "canonical"):
                continue
            genus, species, _dom_basis = cluster.dominant_resolution()
            if not genus:
                continue
            out.append({
                "surface_form_family": cluster.surface_form_family,
                "resolved_genus": genus,
                "resolved_species": species,
                "anchor_strength": strength,
                "anchor_basis": basis,
            })
        return out

    def _anchor_strength(self, cluster: Cluster) -> tuple[AnchorStrength, list[str]]:
        """Decide the anchor strength for a cluster + the basis tags.

        Rules (per ChatGPT 13/5/26-10):
          - canonical: speaker uttered an explicit binomial that resolved,
            OR a GBIF EXACT / Wikipedia P225 direct mapping was applied,
            for any member of the cluster.
          - stable: repeated independent convergence on the same (genus, species)
            across 2+ members AND a member with confidence >= 0.75,
            OR strong convergent multimodal evidence (structured + PlantNet
            + linguistic - tracked via evidence_basis tags).
          - supported: one clean resolution with structured support (basis
            contains 'structured_match' or 'wikipedia_match') and confidence
            >= 0.7.
          - tentative: anything else with a non-null resolution.
        """
        if not cluster.members:
            return "tentative", []

        resolved = [m for m in cluster.members if m.resolved_genus]
        if not resolved:
            return "tentative", []

        basis: list[str] = []

        # canonical
        canonical_signals = {"explicit_binomial", "gbif_exact", "wikipedia_p225"}
        if any(canonical_signals & set(m.basis) for m in resolved):
            basis.append("canonical_structured")
            return "canonical", basis

        # stable: repeated convergence + at least one high-conf member
        genus, species, dom_basis = cluster.dominant_resolution()
        agreeing = [m for m in resolved
                    if m.resolved_genus == genus and m.resolved_species == species]
        # Repeated independent convergence is the load-bearing signal for
        # "stable". Confidence is a tiebreaker, not a primary gate: in practice
        # vernacular-only resolutions sit at 0.6-0.7. Require:
        #   2 agreeing members AND at least one >= 0.7, OR
        #   3+ agreeing members at any confidence above 0.5 (more votes lowers
        #   the per-member confidence requirement).
        if "repeated_resolution" in dom_basis:
            n_agree = len(agreeing)
            if n_agree >= 3 and any(m.confidence >= 0.5 for m in agreeing):
                basis.append("repeated_resolution")
                return "stable", basis
            if n_agree >= 2 and any(m.confidence >= 0.7 for m in agreeing):
                basis.append("repeated_resolution")
                return "stable", basis

        # stable via convergent multimodal: structured + plantnet + linguistic for same member
        strong_multi = {"structured_match", "plantnet_strong"}
        if any(strong_multi.issubset(set(m.basis)) for m in resolved):
            basis.append("convergent_multimodal")
            return "stable", basis

        # supported: at least one resolved member with confidence >= 0.7.
        # "Reasonable local evidence" per ChatGPT 13/5/26-10 - not necessarily
        # structured-DB backed. The LLM is told supported is moderate, so
        # contradicting current evidence can override it.
        if any(m.confidence >= 0.7 for m in resolved):
            if any(("structured_match" in m.basis or "wikipedia_match" in m.basis)
                   for m in resolved):
                basis.append("structured_support")
            else:
                basis.append("confident_resolution")
            return "supported", basis

        return "tentative", basis

    # ---- diagnostics ----

    def dump(self) -> list[dict]:
        """Return a JSON-serialisable snapshot of the cluster state. For
        per-run debugging - written alongside resolve outputs."""
        out: list[dict] = []
        for code, cluster in sorted(self._clusters.items()):
            strength, basis = self._anchor_strength(cluster)
            genus, species, _ = cluster.dominant_resolution()
            out.append({
                "code": code,
                "surface_form_family": cluster.surface_form_family,
                "members": [{
                    "mention_id": m.mention_id,
                    "surface_form": m.surface_form,
                    "resolved_genus": m.resolved_genus,
                    "resolved_species": m.resolved_species,
                    "confidence": m.confidence,
                    "basis": m.basis,
                } for m in cluster.members],
                "dominant_resolution": {"genus": genus, "species": species},
                "anchor_strength": strength,
                "anchor_basis": basis,
            })
        return out

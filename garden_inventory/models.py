"""Pydantic types passed between app-layer stages and persisted to the DB.

Two groups:
  - Parse output: Forms, Reference, Mention, LocationEvent - mirror the shapes
    pipeline.parse emits (verbatim speaker wording, additive forms).
  - Resolver output: Candidate, DiscourseCluster - mirror the persisted
    `candidates` / `discourse_clusters` rows (see migrations/0001_initial.sql).

The resolver in pipeline/ works in plain dicts; the T-08 stage wrappers
translate those into these typed rows before writing them.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


def _mmss(seconds: float) -> str:
    total = int(seconds)
    return f"{total // 60:02d}:{total % 60:02d}"


# ---------- Parse output ----------


class Forms(BaseModel):
    """Additive linguistic forms - the speaker's exact wording, no normalisation.

    Any combination may be set; a mention is not one form but several at once.
    """

    binomial_phrase: str | None = None
    single_token_phrase: str | None = None
    common_name_phrase: str | None = None
    cultivar_phrase: str | None = None


class Reference(BaseModel):
    """Discourse-continuation flags from the parse step."""

    is_deictic: bool = False
    attach_to_previous: bool = False


class Mention(BaseModel):
    """One parsed plant mention. `extraction_confidence` is set at parse time
    from the speaker's hedging language (REQ-018)."""

    spoken_text: str
    forms: Forms
    reference: Reference
    contains_identity_claim: bool
    count: int | None = None
    hedging_text: str | None = None
    notes: str | None = None
    extraction_confidence: float = Field(ge=0.0, le=1.0)
    video_ts_s: float | None = None
    ordinal: int


class LocationEvent(BaseModel):
    """A spoken event where the speaker named a zone. The parser emits one only
    when a zone is explicitly named, so `name` is set and `kind` is
    `name_only` in practice; `movement_cue` is reserved (see design.md 5.3)."""

    spoken_text: str
    name: str | None = None
    hedging_text: str | None = None
    kind: str = "name_only"  # 'movement_cue' | 'name_only' | 'both'
    video_ts_s: float | None = None
    ordinal: int


# ---------- Resolver output ----------


class Candidate(BaseModel):
    """One ranked identification candidate for a mention. `status` is populated
    on the top (ordinal=1) candidate only (REQ-033)."""

    ordinal: int
    genus: str
    species: str | None = None
    cultivar: str | None = None
    common_name: str | None = None
    score: float
    slots_hit: dict[str, bool] = Field(
        default_factory=lambda: {"text": False, "image": False, "garden_context": False}
    )
    channel_evidence: dict[str, float] = Field(default_factory=dict)
    status: str | None = None  # 'auto_confirm' | 'needs_review' | 'needs_id'


class DiscourseCluster(BaseModel):
    """A per-run cluster of phonetically-related surface forms (REQ-036)."""

    anchor_genus: str | None = None
    anchor_species: str | None = None
    anchor_cultivar: str | None = None
    member_mention_ids: list[int] = Field(default_factory=list)
    normalised_forms: list[str] = Field(default_factory=list)
    phonetic_codes: list[str] = Field(default_factory=list)
    anchor_strength: str  # 'tentative' | 'supported' | 'stable' | 'canonical'


# ---------- Plant + display helpers ----------


class Plant(BaseModel):
    """A taxon row. genus/species/cultivar triple; species and cultivar
    nullable when not identified."""

    genus: str
    species: str | None = None
    cultivar: str | None = None
    common_name: str | None = None
    # GBIF-derived botanical family and POWO-derived TDWG Level-1 native
    # regions, for the curatorial diversity metrics (REQ-012); IUCN Red List
    # category for the scorecard (REQ-042). All nullable - populated by
    # garden_inventory/taxonomy.py, not by the resolver.
    family: str | None = None
    native_regions: list[str] = []
    iucn_category: str | None = None
    # Accepted species in the genus worldwide; 1 = monotypic genus (REQ-062).
    genus_species_count: int | None = None
    # Free-text notes about the plant itself, edited in the UI (REQ-013).
    notes: str | None = None

    @property
    def rank(self) -> str:
        """The most specific level identified."""
        if self.cultivar:
            return "cultivar"
        if self.species:
            return "species"
        return "genus"

    @property
    def display_name(self) -> str:
        """Botanical display form per design.md section 3.

        cultivar: Genus species 'Cultivar'  (Genus 'Cultivar' if no species)
        species:  Genus species
        genus:    Genus sp.

        The unidentified sentinel reads plainly as "Unidentified", not
        "Unidentified sp." (the canonical constant is
        pipeline.resolve.UNIDENTIFIED_GENUS; the literal is repeated here to
        keep this core model free of the resolver's heavy imports).
        """
        if self.genus == "Unidentified" and not self.species \
                and not self.cultivar:
            return "Unidentified"
        if self.cultivar:
            if self.species:
                return f"{self.genus} {self.species} '{self.cultivar}'"
            return f"{self.genus} '{self.cultivar}'"
        if self.species:
            return f"{self.genus} {self.species}"
        return f"{self.genus} sp."


def forms_label(forms: Forms) -> str:
    """Compact one-line label of which forms a mention carries, for UI display.

    Empty when no form is set (the speaker named nothing identifiable)."""
    parts: list[str] = []
    if forms.binomial_phrase:
        parts.append(f"binomial: {forms.binomial_phrase}")
    if forms.single_token_phrase:
        parts.append(f"single: {forms.single_token_phrase}")
    if forms.common_name_phrase:
        parts.append(f"common: {forms.common_name_phrase}")
    if forms.cultivar_phrase:
        parts.append(f"cultivar: {forms.cultivar_phrase}")
    return " / ".join(parts)


def segment_placeholder(ordinal: int, start_s: float) -> str:
    """Display label for a location_segments row with no linked location
    (location_id IS NULL). Per design.md section 3."""
    return f"Location {ordinal} @ {_mmss(start_s)}"

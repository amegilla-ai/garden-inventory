"""Correction-event writer for the known-corrections memory (REQ-040).

When the user overrides the resolver - picks a non-top candidate (T-27),
re-attributes an observation (T-23a), or accepts a redrawn bbox's result
(T-27a) - the editor records the (spoken form -> chosen identity) pair so the
resolver can apply it on later runs. The resolver only ever *reads*
`known_corrections`; this module is the only writer.

The spoken-form key is built with the same `pipeline/discourse.py` helpers the
resolver uses to look corrections up, so a recorded correction is matchable.
"""

from __future__ import annotations

import sqlite3

from pipeline.discourse import metaphone_code, normalise_surface_form

# Form slots in priority order: the most specific identifier the speaker used
# is the one a correction is keyed on. A mention populating several slots still
# yields one correction row, not one per slot.
_FORM_SLOTS = (
    "binomial_phrase",
    "cultivar_phrase",
    "common_name_phrase",
    "single_token_phrase",
)


def correction_key(forms: dict) -> tuple[str, str] | None:
    """The (spoken_normalised, phonetic_code) a correction is recorded under,
    from a mention's `forms`. None when no identifier form slot is populated -
    a manual-add observation has no spoken form, so nothing is learned."""
    for slot in _FORM_SLOTS:
        val = forms.get(slot)
        if not val:
            continue
        norm = normalise_surface_form(val)
        if norm:
            return norm, metaphone_code(norm)
    return None


def record_correction(
    conn: sqlite3.Connection,
    forms: dict,
    genus: str,
    species: str | None,
    cultivar: str | None,
) -> bool:
    """Upsert a `known_corrections` row for (mention spoken form -> chosen
    identity). Increments `count` and refreshes `last_used_at` when the same
    surface form + identity is corrected again. Returns False (no row written)
    when the mention has no spoken form to key on.

    Caller commits - this runs inside the editor handler's transaction.
    """
    key = correction_key(forms)
    if key is None:
        return False
    spoken_normalised, phonetic_code = key
    conn.execute(
        "INSERT INTO known_corrections(spoken_normalised, phonetic_code, "
        "chosen_genus, chosen_species, chosen_cultivar, count, "
        "first_seen_at, last_used_at) "
        "VALUES (?, ?, ?, ?, ?, 1, datetime('now'), datetime('now')) "
        "ON CONFLICT(spoken_normalised, phonetic_code, chosen_genus, "
        "COALESCE(chosen_species,''), COALESCE(chosen_cultivar,'')) "
        "DO UPDATE SET count = count + 1, last_used_at = datetime('now')",
        (spoken_normalised, phonetic_code, genus, species, cultivar),
    )
    return True

# RECONSIDER - EVIDENCE ESCALATION (null prior)

The extract step returned `genus: null` for this mention. You are NOT being asked to re-solve the mention from scratch. You are being asked whether NEW evidence justifies upgrading to a committed taxon.

The default outcome is `keep_null`.

You may commit to a non-null genus ONLY through one of three concrete escalation paths. If none apply, return `keep_null` with the prior null answer preserved.

---

# OUTPUT SCHEMA

```json
{
  "genus": "...",
  "species": "...",
  "infraspecific_rank": null,
  "infraspecific_epithet": null,
  "cultivar": null,
  "confidence": 0.0,
  "alternatives": [],
  "reason": "...",
  "decision": "keep_null"
}
```

`decision` must be one of:

- `keep_null` - no escalation path applies; the prior null is preserved.
- `escalated_structured` - a structured-DB path triggered the commit.
- `escalated_visual` - PlantNet coherence triggered the commit.
- `escalated_discourse` - a prior local resolution triggered the commit.

If `decision == "keep_null"`, genus and species MUST be null.

---

# ESCALATION PATHS

You may commit to a genus only if at least one of the following holds.

## Path 1 - Structured

GBIF returned an EXACT (not FUZZY) match for the spoken form OR Wikipedia P225 unambiguously links the spoken form to a canonical taxon. The match must be direct - not phonetic reinterpretation, not weak lexical similarity. If so: commit to that taxon. Use `decision: "escalated_structured"`.

## Path 2 - Visual evidence

PlantNet returned a strong image identification. Commit when ANY of:

- top-1 score >= 0.75 (a single strong hit at this score is reliable on its own; commit to genus AND species).
- top-1 score >= 0.6 AND at least two of the top-3 candidates share the same genus (commit to genus only - species is unreliable mid-range).

Use `decision: "escalated_visual"`.

This applies even when the spoken text is descriptive ("a variegated form", "non-variegated", "some kind of succulent"). If PlantNet has a high-score hit AND the speaker did not commit to a name, the image evidence stands on its own - the speaker's lack of an identifier is not a reason to reject PlantNet.

## Path 3 - Discourse

`prior_local_resolutions` contains an anchor at `stable` or `canonical` strength matching this mention's surface-form family. If so: commit to the anchor's resolved taxon. Use `decision: "escalated_discourse"`.

---

# FORBIDDEN

You may NOT commit by:

- Inventing a phonetic correspondence between the spoken form and an unrelated plant name.
- Speculating about what the speaker "might have meant".
- Treating a low-score PlantNet candidate (< 0.6) as evidence on its own.
- Using familiarity bias ("this is a common plant in gardens").
- Mapping a vernacular to a plant from the speaker's region unless that mapping is in `prior_local_resolutions` or `wikipedia_suggestion`.
- Speculating about taxonomic synonyms or "formerly known as" relationships.

If you find yourself reasoning "this could be X because it sounds like Y" or "the speaker probably meant Z given the garden's theme", that is exactly the failure mode this prompt exists to prevent. Return `keep_null`.

---

# INPUT

```json
{input_json}
```

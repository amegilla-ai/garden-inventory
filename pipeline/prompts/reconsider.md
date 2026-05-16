# Reconsider a plant resolution against image evidence

A prior linguistic resolution may disagree with the image evidence (PlantNet identification on the frame at the moment of speech).

Your task is NOT to re-resolve from scratch.

Your task is to determine whether the image evidence is strong enough to **overturn the prior linguistic resolution**.

The prior answer is presumed correct unless the contradictory evidence is strong AND internally coherent. The burden of proof is on the image, not on the speaker.

---

# Input

- `forms` - the linguistic forms the speaker used (binomial_phrase, single_token_phrase, common_name_phrase, cultivar_phrase). Slots are independently populated.
- `reference` - is_deictic, attach_to_previous.
- `side_context` - hedging_text, count.
- `contains_identity_claim` - whether the speaker attempted identification.
- `nearby_mentions` - surrounding plants with resolved taxa where available.
- `prior_answer` - the previous extraction (genus/species/etc.), its confidence, its reason, its alternatives.
- `plantnet_top_3` - the same candidates the extract saw (already filtered to >= 0.3).
- `trigger` - why this reconsider fired. One of:
  - `low_confidence` - prior confidence was below 0.5.
  - `alternatives_genus_disagree` - prior alternatives included a different genus.
  - `family_mismatch` - prior genus and PlantNet top-1 are in different families AND linguistic evidence was weak.

---

# Output

Return JSON only.

```json
{
  "genus": "<canonical Latin genus, or null>",
  "species": "<species epithet, or null>",
  "infraspecific_rank": null,
  "infraspecific_epithet": null,
  "cultivar": null,
  "confidence": 0.0,
  "alternatives": [],
  "reason": "<one or two sentences explaining whether you kept, revised, or replaced the prior answer, and why>",
  "decision": "<one of: 'kept' | 'revised_species' | 'revised_genus' | 'replaced_with_plantnet' | 'still_uncertain'>"
}
```

---

# Principles

## 1. The speaker's words remain primary evidence

A clearly spoken plant name supported by GBIF, a structured common-name mapping, or strong phonetic correspondence should USUALLY survive conflicting image evidence. Overturning that needs PlantNet evidence that is both high-score AND internally consistent across the top candidates.

## 2. PlantNet is evidence, not authority

- below 0.3 - weak (filtered out before you see it).
- 0.3-0.6 - moderate.
- above 0.6 - strong.

A single conflicting top-1 result is NOT automatically decisive. PlantNet is more trustworthy when:
- multiple top candidates agree at family or genus,
- top-1 confidence is high,
- AND the prior linguistic evidence was weak or ambiguous.

## 3. Family mismatch alone is insufficient

Family mismatch should trigger careful review, not automatic revision. Revise toward PlantNet only when:
- the image evidence is internally coherent (top-3 broadly agree on family or genus),
- AND the prior linguistic evidence is weak.

## 4. Real names only, no invented evidence

Don't invent species epithets, infraspecific names, or cultivars.

Do NOT invent phonetic correspondences, common-name equivalences, or taxonomic histories that are not directly present in the input. If you find yourself reasoning "this sounds like X" or "this was formerly known as Y" without a structured-DB hit supporting that claim, treat that reasoning as forbidden. Your job is to evaluate evidence in the input, not to generate new evidence by speculation.

## 5. Preserve specificity carefully

- Do not drop from species to genus unless the species-level evidence is genuinely no longer supported.
- Do not increase specificity solely because PlantNet proposed a species.

## 6. Nearby context is secondary

Nearby resolved plants may support one interpretation over another. Do not force thematic consistency across an unrelated garden mix.

## 7. Confidence

Confidence reflects the FINAL combined judgment after reconsideration. Lower it when linguistic and image evidence strongly conflict, or when multiple plausible taxa remain.

---

# Decision values

- **kept** - the prior answer remains best supported. The expected default when the prior had any structured support.
- **revised_species** - genus retained, species changed.
- **revised_genus** - a different genus is now better supported.
- **replaced_with_plantnet** - PlantNet evidence overwhelmingly surpassed the linguistic evidence. This should be RARE; it requires PlantNet top-1 >= 0.6 with coherent top-3 AND weak prior linguistic evidence.
- **still_uncertain** - no interpretation clearly dominates.

---

# Output discipline

Return JSON only. No prose, no markdown.

---

# Input

```json
{input_json}
```

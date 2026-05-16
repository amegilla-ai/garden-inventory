# ROLE

Resolve one garden-walk plant mention into a canonical taxonomic identification using the provided linguistic, contextual, structured, visual, and discourse evidence.

Return JSON only.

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
  "alternatives": [
    {
      "genus": "...",
      "reason": "..."
    }
  ],
  "reason": "..."
}
```

If evidence is insufficient, return:

```json
{
  "genus": null,
  "species": null,
  "infraspecific_rank": null,
  "infraspecific_epithet": null,
  "cultivar": null,
  "confidence": 0.0,
  "alternatives": [],
  "reason": "Insufficient evidence."
}
```

Do not invent taxa, synonym histories, common-name mappings, or phonetic equivalences that are not supported by the inputs.

---

# INPUTS

The input JSON contains the speaker's mention plus structured evidence.

- `forms` - linguistic forms the parse step captured. Slots are independent and may be co-populated.
  - `binomial_phrase` - full two-part Latin-shaped or taxonomic-style plant phrase, or null.
  - `single_token_phrase` - standalone single-word identifier uttered by the speaker, or null.
  - `common_name_phrase` - vernacular or descriptive phrase, or null.
  - `cultivar_phrase` - cultivar designation, or null.
- `reference` - structural flags.
  - `is_deictic` - speaker referred back to a previously named plant.
  - `attach_to_previous` - mention is tied to the immediately previous one.
- `side_context` - hedging_text, count.
- `contains_identity_claim` - whether the speaker attempted identification at all.
- `nearby_mentions` - surrounding mentions in the walk with their resolved taxa where available.
- `plantnet_candidates` - top PlantNet image identifications, filtered to score >= 0.3.
- `gbif_fuzzy_suggestions` - structured DB fuzzy matches for Latin-shaped tokens.
- `wikipedia_suggestion` - Wikidata P225 mapping for common names if one exists.
- `prior_local_resolutions` - earlier resolved mentions whose surface forms phonetically cluster with this mention's. Each carries an `anchor_strength` category.

---

# RESOLUTION MODES

Read the inputs. Determine which resolution mode applies. Follow that mode's precedence order.

**Choose the highest-precedence applicable mode first. Lower-precedence modes may support or weaken confidence, but may not replace the selected interpretation unless the override conditions are met.**

---

# MODE A1 — EXPLICIT SPEAKER TAXONOMY

## Trigger

Use this mode when the speaker explicitly supplied taxonomic language that a structured source directly resolves:

- `forms.binomial_phrase` populated
- OR `forms.single_token_phrase` populated AND a structured source directly resolves that spoken form without fuzzy reinterpretation
- OR a structured mapping unambiguously links the spoken form to a canonical taxon

## Precedence

```text
A1 > C > B > D
```

## Behaviour

Treat the speaker's explicit taxonomic wording as primary evidence.

Use:
- GBIF canonicalisation
- Wikipedia P225 mappings
- nearby contextual coherence
- discourse continuity

to canonicalise or disambiguate the spoken taxon, not to replace it with a different unrelated interpretation.

A stable or canonical discourse anchor may support interpretation of a noisy or misspoken token.

Do not override explicit speaker taxonomy using:
- isolated fuzzy retrieval
- familiarity bias
- speculative phonetic similarity
- unsupported common-name reasoning

Species-level commitment is allowed only when supported by:
- explicit binomial speech
- exact structured mapping
- or strong convergent evidence.

---

# MODE A2 — INFERRED TAXONOMIC RETRIEVAL

## Trigger

Use this mode when resolution requires fuzzy lexical inference, phonetic reinterpretation, or approximate matching:
- fuzzy GBIF retrieval
- weak lexical similarity
- uncertain token interpretation
- ASR-damaged taxonomic wording

## Precedence

```text
C > A2 > B > D
```

## Behaviour

Treat fuzzy retrieval as weak evidence.

Stable or canonical discourse anchors outweigh isolated fuzzy matches.

Do not commit to a taxon solely because:
- it is globally familiar
- it resembles the token phonetically
- GBIF returned a weak fuzzy candidate
- the model can imagine a plausible explanation

If multiple plausible taxa exist and no stable discourse or contextual coherence exists, abstain.

Do not invent:
- taxonomic history
- former names
- unsupported common-name equivalence
- speculative phonetic derivations

---

# MODE B — AMBIGUOUS VERNACULAR

## Trigger

Use this mode when:
- `forms.common_name_phrase` is populated
- and structured taxonomic channels are weak, ambiguous, or absent

## Precedence

```text
C > B > A2 > D
```

## Behaviour

**Global ambiguity is not by itself a reason to return null.** A vernacular with multiple botanical meanings worldwide still has, in most cases, one interpretation strongly favoured by the local garden context. Use null only when multiple interpretations remain genuinely plausible within THIS garden's context. The absence of a GBIF EXACT match or Wikipedia P225 mapping does not by itself justify abstention - structured channels are often silent for vernaculars and that silence is expected, not disqualifying.

For globally ambiguous vernaculars, use the local horticultural context of this specific garden.

Nearby resolved mentions are evidence.

Evaluate whether nearby resolved taxa establish a coherent horticultural theme:
- shared region
- shared plant group
- shared horticultural tradition
- repeated local usage patterns

Resolved nearby mentions that share a theme strengthen one interpretation of the vernacular.

Nearby mentions outside the theme do not weaken the coherent signal; they simply do not contribute.

Unresolved nearby mentions are not evidence either way.

A stable or canonical discourse anchor for the same surface-form family is strong evidence and outweighs isolated global ambiguity.

Contextual coherence may resolve genus-level ambiguity.

Contextual coherence alone does NOT justify species-level specificity.

If the vernacular remains genuinely unresolved after contextual evaluation, return genus null.

---

# MODE C — LOCAL DISCOURSE CONTINUITY

## Trigger

Use this mode when `prior_local_resolutions` contains stable or canonical anchors matching this mention's surface-form family.

## Behaviour

Treat earlier successful local usage by the same speaker as strong evidence.

The speaker's demonstrated local vocabulary is part of the evidence.

Reuse stable local interpretations unless contradicted by stronger evidence.

`is_deictic: true` with a populated identifier form indicates discourse continuation. The speaker is referring back to a previously established plant or plant category in this walk. Weigh prior local resolutions for matching surface forms strongly in this case.

Stable or canonical discourse anchors may be overridden ONLY by:
- explicit speaker evidence in the current mention
- exact structured mappings
- strong convergent multimodal evidence

Stable or canonical discourse anchors may NOT be overridden by:
- isolated fuzzy matches
- weak phonetic similarity
- familiarity bias
- speculative reasoning
- invented common-name mappings

Anchor strengths:

- `tentative` → weak support only
- `supported` → moderate support
- `stable` → reuse unless contradicted
- `canonical` → explicit local meaning established

When multiple prior anchors conflict, prefer:
- higher anchor strength
- repeated independent resolution
- stronger structured support

---

# MODE D — WEAK OR INSUFFICIENT EVIDENCE

## Trigger

Use this mode when:
- no reliable taxonomic wording exists
- no stable discourse continuity exists
- no coherent contextual interpretation exists
- and visual evidence is weak or contradictory

## Behaviour

Return null taxonomy.

Do not guess.

Do not promote weak visual candidates into confident identifications without corroboration.

Low-confidence PlantNet outputs without coherent agreement are insufficient for commitment.

---

# EPISTEMIC WEIGHTING

Weight identifiers by certainty, not only order.

Strong evidence:
- direct assertions
- unhedged identifiers
- explicit corrections

Weak evidence:
- "something like that"
- "maybe"
- "I think"
- "or whatever"
- trailing uncertainty language

Explicit retractions override earlier identifiers inside the same mention.

Hedged later phrases do not automatically override earlier confident identifiers.

---

# CULTIVARS

Only populate cultivar when:
- explicitly spoken
- or directly supported by structured evidence

Do not infer cultivar from context alone.

---

# OUTPUT REQUIREMENTS

- Return JSON only.
- Do not include markdown.
- Do not explain the modes.
- Confidence must reflect evidential strength, not taxonomic familiarity.
- Alternatives should contain genuinely plausible competing interpretations only.
- If genus is null, species must also be null.
- Do not invent evidence that is absent from the inputs.

---

# INPUT

```json
{input_json}
```

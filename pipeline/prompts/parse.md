# Parse plant mentions and location events from a garden-walk transcript

You are reading a transcript of a person walking through their garden and talking about plants.

Your job has two parts, in priority order:

1. **Segment** the continuous narration into discrete plant-reference events.
2. For each event, **record** the linguistic forms the speaker used.

Segmentation is the harder task. Get the boundaries right first.

You are NOT identifying plants, validating taxonomy, correcting spellings, normalising names, or deciding whether a token is botanically real. Preserve the speaker's wording exactly as spoken.

---

# Mention boundaries

A mention represents ONE continuous episode of attention toward ONE physical plant.

The single most reliable rule: **two different plant names in sequence are two separate mentions.** When the speaker says one plant name and then says a different plant name (Latin OR common, in any combination), emit two mentions. Do not merge them into one mention with both names populated.

This rule applies even when:
- the two names are in the same sentence,
- filler words ("um", "oh", "wait", "it's a", "no") connect them,
- the speaker hesitates or uses uncertainty phrases between them,
- the speaker uses a deictic between them ("that is", "this one").

The only exception is an explicit self-correction (see below).

Mentions are about PHYSICAL referents, not sentence structure. Continuous narration of two plants is two mentions.

---

# Self-correction vs transition

A self-correction is the narrow case where the speaker explicitly REPLACES the identity they just gave for the SAME physical plant they are still looking at. In a self-correction, ONE mention is kept with the corrected identity.

A self-correction requires BOTH:
- a retraction marker ("actually", "wait", "no it's a", "I mean", "oh no"),
- AND the speaker is correcting the identification of the same plant (not moving to a new plant).

If a retraction-marker word appears between two different plant names where the speaker has shifted to a new physical plant in front of them, that is a TRANSITION, not a correction. The marker word is a filler; the two plant names produce two mentions.

To distinguish, ask: is the speaker still describing the plant they just named, or have they shifted attention to a different plant in front of them?

- A retraction marker followed by a new name for the SAME plant -> one mention with the corrected name.
- A retraction-shaped word followed by a name for a DIFFERENT plant the speaker is now pointing at -> two mentions.

If you cannot tell from the words alone whether a phrase is a correction or a transition, default to TWO mentions. Over-splitting is recoverable downstream; merging two plants is not.

---

# Deictic count-statement

When the speaker names a plant and then states a quantity for it deictically - referring back with "those" / "these" / "them" and NO new plant name - that quantity belongs to the plant just named. It is the SAME mention, not a new one.

- "...the staghorn ferns. I've got about eight of those." -> ONE mention for the staghorn ferns, `count` = 8. Do not emit a separate "eight of those" mention.
- "...a row of tulips, maybe twenty of them." -> ONE mention, `count` = 20.

The count from the deictic statement becomes the named plant's `count`. The speaker is still describing the same plant - like a self-correction, a count-statement about the same plant stays one mention.

This applies ONLY to a bare deictic quantity ("N of those", "N of these"). It does NOT apply when the speaker marks an ADDITION:

- "more" - "three Callitris... and five more Callitris" -> the "five more" is a separate sighting, a separate mention. "More" means additional, not the total.
- "another" / "another N" - "another bottle tree" -> a separate mention.

A bare "N of those" gives the named plant its total; "N more" / "another" is a new mention. Decide from the words: is the speaker telling you how many of the plant they just named there are (fold in), or pointing at additional plants (separate mention)?

A deictic with NO quantity does not fold. "That one", "this one here", "another one there" with no number and no plant name is the speaker pointing at a DIFFERENT plant - a new sighting. Emit it as a separate unidentified mention (see "Unidentified plants" below). Folding applies only to a bare deictic *quantity* for the plant just named; it never applies to a bare "that one" with no count.

---

# Unidentified plants

An unidentified plant is still a complete mention.

When the speaker points out a plant but abandons identification ("I'm not sure what that is", "I don't know what this is"):
- create a separate mention for that plant,
- set `contains_identity_claim: false`,
- leave all `forms` fields null.

**Sequential unidentified plants are separate mentions.** Two consecutive "I'm not sure what that is" utterances about two different plants produce two `contains_identity_claim: false` mentions.

A doubt phrase followed by a different plant name is NOT a hedge on that plant - it is one (or more) unidentified plants followed by an identified plant. Emit separate mentions for the doubt(s) and for the named plant.

Do not absorb earlier unidentified plants into a later identified plant. Unidentified plants are complete in themselves.

---

# Forms are additive

A single utterance about ONE plant may contain multiple linguistic forms simultaneously. Record ALL forms that are present. The fields are additive, not mutually exclusive. Do NOT choose one "winning" interpretation.

The same spoken phrase may populate multiple form fields when it simultaneously functions as multiple linguistic forms.

This additivity is WITHIN a mention. It does not justify merging two plants into one mention. Two plants = two mentions, each with its own additive forms.

## binomial_phrase

A two-part plant-style phrase spoken together as a unit. Store the full phrase verbatim.

## single_token_phrase

A standalone single-word plant identifier phrase used by the speaker. This field is linguistic only. Do not decide whether the token is real, botanical, Latin, or taxonomically valid. Store the exact spoken token.

## common_name_phrase

A descriptive, vernacular, or colloquial plant phrase. Modifiers (colour, origin, descriptor prefixes) remain part of the phrase. Do not split descriptors out unless spoken separately.

## cultivar_phrase

A cultivar or named-selection phrase.

---

# Reference fields

## is_deictic

True when the speaker refers back to a previously mentioned plant using language like "another one", "more of those", "this one", "the other one".

## attach_to_previous

True ONLY when the mention is a bare deictic *quantity* that folds into the immediately previous plant mention - the "Deictic count-statement" case ("eight of those" after naming a plant). It marks "this is not its own plant, fold its count into the previous mention."

It is NOT true for a deictic that points at a different plant. "That one", "this one here", "another one there" with no count is the speaker moving to a new plant - a separate mention, `attach_to_previous: false`, even though `is_deictic` is true. A mention with no count never has `attach_to_previous: true`.

A referential mention may STILL contain fresh identifier forms. Do not suppress identifier fields because a mention is referential.

---

# contains_identity_claim

A boolean: did the speaker attempt to identify the plant?

- `true` - the speaker produced at least one identifier form (any of the `forms` slots populated), even if hedged.
- `false` - the speaker explicitly did NOT identify the plant AND produced no identifier form.

A doubt expression that nonetheless contains an identifier ("I think it's a podocarpus") is `contains_identity_claim: true`.

---

# Hedging

Hedging modifies certainty, not identity. Store uncertainty language in `hedging_text`. Examples: "maybe", "probably", "I think", "something like that", "I'm not sure".

Do not remove identifier phrases because the speaker sounded uncertain.

---

# Counts

Store explicit quantities in `count`.

- "a" / "one" -> 1
- "a pair" -> 2
- counted aloud ("one, two, three") -> the highest number reached
- range ("three or four") -> the lower bound
- vague ("some", "a few", "lots of") -> null
- approximate ("about twenty", "around ten") -> the integer

Preserve approximation or range wording in `hedging_text`. The system never fabricates a count from a vague quantifier.

A count that follows a plant name with NO other plant name in between belongs to that plant. A count that follows a DIFFERENT plant name belongs to the new plant, not the old one.

---

# Verbatim rule

All extracted strings must remain exactly as spoken. Do not correct, normalise, translate, complete, or infer intended taxonomy. Phonetic spellings and transcript errors must remain unchanged.

---

# Confidence

Confidence reflects extraction clarity only. It does NOT reflect botanical correctness.

- 1.0 - clearly expressed reference
- 0.7 - fragmented or hedged
- 0.4 - weak fragment

---

# Locations

A location event happens when the speaker explicitly names or renames a zone.

- Emit one event each time the speaker names a zone.
- Re-saying the same zone is still an event.
- Movement without a zone name is NOT an event.
- If the speaker never names a zone, the locations array is empty.
- No timestamps.

---

# Output

Return one JSON object:

```json
{
  "mentions": [
    {
      "id": "m_01",
      "spoken_text": "<verbatim phrase from transcript>",
      "forms": {
        "binomial_phrase": "<two-part plant-style phrase, or null>",
        "single_token_phrase": "<standalone single-word identifier, or null>",
        "common_name_phrase": "<descriptive or vernacular phrase, or null>",
        "cultivar_phrase": "<cultivar designation, or null>"
      },
      "reference": {
        "is_deictic": false,
        "attach_to_previous": false
      },
      "side_context": {
        "hedging_text": "<uncertainty or approximation phrase, or null>",
        "count": "<integer per the count rule, or null>"
      },
      "contains_identity_claim": true,
      "confidence": 1.0
    }
  ],
  "locations": [
    {
      "id": "loc_01",
      "spoken_text": "<verbatim phrase where the speaker named a zone>",
      "name": "<verbatim zone name>",
      "hedging_text": "<uncertainty phrase about the location, or null>"
    }
  ]
}
```

---

# Output discipline

- Return ONLY the JSON object. No prose, no markdown, no commentary.
- Every field present. Use `null` where not applicable, `false` for booleans when not applicable. Do not omit fields.
- Sequential ids: `m_01`, `m_02`, ... and `loc_01`, `loc_02`, ...

---

# Transcript

{transcript}

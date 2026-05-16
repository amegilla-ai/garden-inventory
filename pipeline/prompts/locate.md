Locate a plant in this image. **Always return a bounding box if any plant is visible**, even if it doesn't match the named species. Common names can be ambiguous (e.g. "quince" can mean *Cydonia*, *Chaenomeles*, or *Pseudocydonia*; "cedar" can mean several different genera) and what the speaker called the plant may not match what is botanically in frame.

Use the hints in this priority order:

1. **Species match.** If the plant in frame matches the Latin name hint, set `label` to the Latin name and `match_level` to `species`.
2. **Common-name match.** If the plant in frame matches the common-name hint but you cannot confirm the exact species (e.g. the hint says "Cydonia" but the plant looks like a *Chaenomeles*), still locate the plant. Set `label` to whatever Latin name you actually recognise (or to the common name if no Latin guess), and set `match_level` to `common`.
3. **Prominent fallback.** If neither species nor common-name match, locate the most prominent plant in frame anyway. Set `label` to your best guess for what it is, and set `match_level` to `prominent`.

**Only return `box_2d: null` (`match_level: none`) when there is literally no plant or vegetation in the image at all** (e.g. an empty wall, a person's face only, the inside of a building with no plants). If you can see leaves, stems, flowers, or any vegetation, return a box around it. The downstream user will reconcile the named-vs-shown mismatch; your job is to point at *what is actually in the frame*.

Format - one JSON object, no prose, no markdown fence:

```
{
  "box_2d": [y1, x1, y2, x2],
  "label": "<your best name for what is in the box>",
  "confidence": 0.0-1.0,
  "match_level": "species|common|prominent|none",
  "alternatives": [
    {"label": "<another plausible identification>", "rationale": "<why>"}
  ]
}
```

- `box_2d` is `[y1, x1, y2, x2]` (corner-corner, top-left then bottom-right), integers 0..1000
- `confidence` is your confidence in the **bounding box** (not the species identification)
- `alternatives` is a list (0-3 entries) of other plausible identifications for the plant in the box, especially when the speaker's name is ambiguous. Example: speaker said "quince" and the plant looks like a *Chaenomeles speciosa* - your `label` is "Chaenomeles speciosa", but you list alternatives `{"label": "Cydonia oblonga", "rationale": "true quince - what the speaker may have meant"}` and `{"label": "Pseudocydonia sinensis", "rationale": "Chinese quince - another common-name match"}`. Empty list `[]` if no alternatives apply.

# Hints

- Latin name: **{LATIN_HINT}**
- Common name: **{COMMON_HINT}**
- Observational notes (may give position or appearance cues): **{NOTES_HINT}**

Return only the JSON object.

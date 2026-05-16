-- 0002 - capture the VLM's own identification fields on placements.
--
-- The locate stage's VLM call returns `label`, `match_level`, and
-- `alternatives` alongside the bounding box (see pipeline/prompts/locate.md).
-- The stage previously kept only the box and confidence and discarded the
-- rest. These columns preserve that output. Capture only - no stage or
-- resolver behaviour depends on them yet.
--
--   vlm_label        the VLM's best name for the boxed plant
--   vlm_match_level  species | common | prominent | none - how the box was
--                    chosen. 'prominent' means the VLM could not match the
--                    named plant and boxed the most prominent plant instead.
--   vlm_alternatives JSON list of other plausible identifications.

ALTER TABLE placements ADD COLUMN vlm_label        TEXT NULL;
ALTER TABLE placements ADD COLUMN vlm_match_level  TEXT NULL;
ALTER TABLE placements ADD COLUMN vlm_alternatives TEXT NULL;

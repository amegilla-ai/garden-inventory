-- 0005 - plant-level free-text notes (REQ-013, T-24).
--
--   notes   free-form text about the plant itself - condition, history,
--           provenance, anything the pipeline never captured. Distinct from
--           plant_observations.notes, which is per-observation / per-run;
--           this note is "about this plant", persistent across runs.
--           Edited from the plant detail page and the mention detail page.

ALTER TABLE plants ADD COLUMN notes TEXT NULL;

-- 0006 - drop the render-only tables (render pipeline dropped 2026-05-17).
--
-- The rendered/annotated-video output is no longer wanted. The render and
-- compile pipelines (REQ-008/019/029/031) are cut; these four tables only
-- ever served them and are now dead schema. See journal 2026-05-17.
--
-- The `placements` table is NOT dropped - it holds the bounding boxes the
-- locate stage produces, which are kept for PlantNet re-identification
-- (redraw a box, re-run PlantNet on the crop).
--
-- Drop order respects the foreign keys:
--   compilation_items -> compilations, renders
--   render_labels     -> renders
-- so dependents go first. DROP TABLE also drops each table's own indexes.

DROP TABLE IF EXISTS compilation_items;
DROP TABLE IF EXISTS compilations;
DROP TABLE IF EXISTS render_labels;
DROP TABLE IF EXISTS renders;

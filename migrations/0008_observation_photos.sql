-- 0008 - user-uploaded photos attached to plant observations (T-61, REQ-049).
--
-- Each row is one user-uploaded image bound to one plant_observations row.
-- The schema does not model individual plants - see journal 2026-05-20. The
-- across-seasons gallery on the plant detail page is reconstructed by
-- joining observation_photos -> plant_observations on plant_id.
--
--   observation_id          FK to plant_observations(id).
--   file_path               relative path under data/uploads/observation_photos/.
--   captured_at             EXIF DateTimeOriginal when present, else uploaded_at.
--   uploaded_at             ISO-8601 timestamp of upload.
--   is_pinned_for_plant     1 = this photo is the plant's snapshot. The
--                           single-pin-per-plant invariant is enforced by the
--                           pin route (SQLite cannot express a unique index
--                           that joins photos -> observations -> plant_id).

CREATE TABLE observation_photos (
    id                   INTEGER PRIMARY KEY,
    observation_id       INTEGER NOT NULL REFERENCES plant_observations(id),
    file_path            TEXT NOT NULL,
    captured_at          TEXT NOT NULL,
    uploaded_at          TEXT NOT NULL,
    is_pinned_for_plant  INTEGER NOT NULL DEFAULT 0
                         CHECK (is_pinned_for_plant IN (0, 1))
);

CREATE INDEX idx_obs_photos_observation ON observation_photos(observation_id);
CREATE INDEX idx_obs_photos_pinned ON observation_photos(is_pinned_for_plant)
    WHERE is_pinned_for_plant = 1;

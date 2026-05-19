-- 0007 - chosen thumbnail per plant and per zone (T-60).
--
--   thumbnail_observation_id   the observation whose frame is used as this
--                              plant's / zone's thumbnail. NULL = use the
--                              default pick (the most recent framed
--                              observation). Set by the "shuffle photo"
--                              button, which picks a random framed
--                              observation. Nullable FK; if the chosen
--                              observation is later superseded or deleted
--                              the thumbnail query falls back to the default.

ALTER TABLE plants ADD COLUMN thumbnail_observation_id INTEGER NULL
  REFERENCES plant_observations(id);
ALTER TABLE locations ADD COLUMN thumbnail_observation_id INTEGER NULL
  REFERENCES plant_observations(id);

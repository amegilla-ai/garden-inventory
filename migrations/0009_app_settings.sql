-- 0009 - app_settings table for per-installation values (T-63, REQ-051).
--
-- Currently holds:
--   garden_area_sqm   total cultivated area for the species-density metric
--   plantnet_api_key  optional PlantNet API key
--
-- One row per setting key. Values are stored as text and parsed by their
-- accessor in garden_inventory/settings_store.py (the only reader/writer).
-- Replaces the env vars GARDEN_AREA_SQM and PLANTNET_API_KEY - those are
-- removed from config.py; the first run after this migration copies any
-- existing env value into the table.

CREATE TABLE app_settings (
    key        TEXT PRIMARY KEY,
    value      TEXT,
    updated_at TEXT NOT NULL
);

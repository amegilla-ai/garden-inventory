-- 0004 - IUCN Red List status for the collection scorecard (REQ-042).
--
--   iucn_category   the IUCN Red List category code for the taxon, e.g.
--                   LC (Least Concern), NT, VU, EN, CR, EW, EX, DD.
--                   NULL = not looked up; '' = looked up, GBIF had no IUCN
--                   status. Populated by garden_inventory/taxonomy.py from
--                   GBIF (which mirrors IUCN Red List status - no token).
--                   Drives the Threatened Taxa benchmark (REQ-042).
--
-- The lookup_cache.channel CHECK is widened again to allow the 'iucn'
-- channel. SQLite cannot ALTER a CHECK, so the table is rebuilt; cached
-- rows are preserved.

ALTER TABLE plants ADD COLUMN iucn_category TEXT NULL;

CREATE TABLE lookup_cache_new (
    channel    TEXT NOT NULL CHECK (channel IN ('gbif','wikipedia','powo','iucn')),
    query      TEXT NOT NULL,
    response   TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (channel, query)
);
INSERT INTO lookup_cache_new SELECT * FROM lookup_cache;
DROP TABLE lookup_cache;
ALTER TABLE lookup_cache_new RENAME TO lookup_cache;

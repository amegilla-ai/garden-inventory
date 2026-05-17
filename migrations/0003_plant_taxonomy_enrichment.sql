-- 0003 - taxonomy enrichment for the curatorial diversity metrics (REQ-012).
--
-- The dashboard's biodiversity view was changed from Shannon/Simpson to a
-- curatorial framework (journal 2026-05-17). Two of its metrics need data
-- not previously stored on the plant:
--
--   family          the botanical family, derived from genus via a GBIF
--                   species/match lookup. Drives the Taxonomic Breadth
--                   metric (distinct families).
--   native_regions  JSON array of TDWG Level-1 native regions (the 9
--                   botanical continents), from POWO's taxon distribution
--                   `natives` list. Drives the Geographical Span metric.
--                   NULL = not yet looked up; '[]' = looked up, none found.
--
-- Both are populated by garden_inventory/taxonomy.py and cached in
-- lookup_cache. Capture only - the resolver does not read either column.

ALTER TABLE plants ADD COLUMN family         TEXT NULL;
ALTER TABLE plants ADD COLUMN native_regions TEXT NULL;

-- lookup_cache.channel had a CHECK constraint allowing only gbif/wikipedia.
-- The taxonomy enrichment adds a 'powo' channel (Plants of the World Online,
-- for native distribution). SQLite cannot ALTER a CHECK constraint, so the
-- table is rebuilt with the widened constraint; cached rows are preserved.

CREATE TABLE lookup_cache_new (
    channel    TEXT NOT NULL CHECK (channel IN ('gbif','wikipedia','powo')),
    query      TEXT NOT NULL,
    response   TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (channel, query)
);
INSERT INTO lookup_cache_new SELECT * FROM lookup_cache;
DROP TABLE lookup_cache;
ALTER TABLE lookup_cache_new RENAME TO lookup_cache;

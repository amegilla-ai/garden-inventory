-- 0010 - Genus world species count for the monotypic-genera view (REQ-062).
--
--   genus_species_count   the number of accepted species in the plant's genus
--                         worldwide. NULL = not looked up / POWO had no
--                         accepted-species data; 1 = monotypic genus.
--                         Populated by garden_inventory/taxonomy.py from the
--                         POWO genus taxon record (childNameUsages, rank
--                         SPECIES, taxonomicStatus Accepted). Drives the
--                         /diversity/monotypic page (REQ-062).
--
-- The lookup_cache.channel CHECK is widened to allow the 'powo_genus' channel.
-- SQLite cannot ALTER a CHECK, so the table is rebuilt; cached rows are
-- preserved.

ALTER TABLE plants ADD COLUMN genus_species_count INTEGER NULL;

CREATE TABLE lookup_cache_new (
    channel    TEXT NOT NULL CHECK (channel IN ('gbif','wikipedia','powo','iucn','powo_genus')),
    query      TEXT NOT NULL,
    response   TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (channel, query)
);
INSERT INTO lookup_cache_new SELECT * FROM lookup_cache;
DROP TABLE lookup_cache;
ALTER TABLE lookup_cache_new RENAME TO lookup_cache;

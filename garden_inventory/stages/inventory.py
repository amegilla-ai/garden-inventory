"""Inventory stage (REQ-009, REQ-010, REQ-011, REQ-017).

Three functions:
  - `write_inventory` - turn a run's resolved candidates into `plant_observations`
    rows (resolving each top candidate to a `plants` row), and back-fill
    `placements.observation_id`. This is the orchestrator's `writing` stage.
  - `recompute_inventory` - rebuild the materialised `inventory_state` for a set
    of locations by replaying live runs in completed_at order (design.md 4).
  - `recompute_presence` - recompute each (plant, location) presence from
    `last_seen` age. User-tagged states (`dormant`, `archived`) are sticky.

The resolver sets `auto_confirm|needs_review|needs_id` on observations; the
inventory layer sets `not_seen_this_run|superseded`. The two never overwrite
each other's states.
"""

from __future__ import annotations

import sqlite3

# Inventory-layer status values (set here); the rest are resolver-set.
_INVENTORY_STATUSES = ("not_seen_this_run", "superseded")


def get_or_create_plant(
    conn: sqlite3.Connection,
    genus: str,
    species: str | None,
    cultivar: str | None,
    common_name: str | None = None,
) -> int:
    """Look up a `plants` row by the genus/species/cultivar triple, creating it
    if absent. NULL species/cultivar participate in the key (COALESCE index)."""
    row = conn.execute(
        "SELECT id, common_name FROM plants WHERE genus = ? "
        "AND COALESCE(species,'') = COALESCE(?,'') "
        "AND COALESCE(cultivar,'') = COALESCE(?,'')",
        (genus, species, cultivar),
    ).fetchone()
    if row:
        # Back-fill a common name onto an existing plant that lacks one - a
        # re-resolve reuses the plant row, so a name found this time would
        # otherwise never land.
        if common_name and not row["common_name"]:
            conn.execute(
                "UPDATE plants SET common_name = ? WHERE id = ?",
                (common_name, row["id"]),
            )
        return row["id"]
    cur = conn.execute(
        "INSERT INTO plants(genus, species, cultivar, common_name, created_at) "
        "VALUES (?, ?, ?, ?, datetime('now'))",
        (genus, species, cultivar, common_name),
    )
    return cur.lastrowid


def write_inventory(conn: sqlite3.Connection, run_id: int) -> dict:
    """Create `plant_observations` for a run from its top candidates.

    One observation per mention that has a rank-1 candidate. The candidate gives
    the plant identity and resolver `status`; the mention gives count, timestamp,
    location, and `extraction_confidence`. `placements.observation_id` and
    `plantnet_candidates.observation_id` are back-filled here - both the locate
    and validate stages ran on mentions before observations existed and so
    keyed their rows on `mention_id`.
    """
    rows = conn.execute(
        "SELECT m.id AS mention_id, m.count, m.video_ts_s, m.extraction_confidence, "
        "m.hedging_text, s.location_id AS location_id, "
        "c.genus, c.species, c.cultivar, c.common_name, c.score, c.status "
        "FROM mentions m "
        "JOIN candidates c ON c.mention_id = m.id AND c.ordinal = 1 "
        "LEFT JOIN location_segments s ON m.segment_id = s.id "
        "WHERE m.run_id = ? ORDER BY m.ordinal",
        (run_id,),
    ).fetchall()

    written = 0
    for r in rows:
        # An unidentified pure-deictic mention carries the UNIDENTIFIED_GENUS
        # sentinel as its rank-1 candidate genus (the resolver sets it; both
        # candidates.genus and plants.genus are NOT NULL). get_or_create_plant
        # resolves it to the one shared sentinel plant row, no special case.
        plant_id = get_or_create_plant(
            conn, r["genus"], r["species"], r["cultivar"], r["common_name"]
        )
        count = r["count"] if r["count"] is not None else 1
        cur = conn.execute(
            "INSERT INTO plant_observations(run_id, mention_id, plant_id, "
            "location_id, count, timestamp_s, source, status, "
            "extraction_confidence, identification_confidence, hedging_text, "
            "created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'transcript', ?, ?, ?, ?, datetime('now'))",
            (
                run_id, r["mention_id"], plant_id, r["location_id"], count,
                r["video_ts_s"], r["status"], r["extraction_confidence"],
                r["score"], r["hedging_text"],
            ),
        )
        observation_id = cur.lastrowid
        # Back-fill the placement the locate stage keyed on this mention.
        conn.execute(
            "UPDATE placements SET observation_id = ?, updated_at = datetime('now') "
            "WHERE mention_id = ? AND observation_id IS NULL",
            (observation_id, r["mention_id"]),
        )
        # Back-fill the PlantNet candidates the validate stage keyed on this
        # mention, so editor views can reach them by observation_id.
        conn.execute(
            "UPDATE plantnet_candidates SET observation_id = ? "
            "WHERE mention_id = ? AND observation_id IS NULL",
            (observation_id, r["mention_id"]),
        )
        written += 1

    return {"observations_written": written}


def _live_runs_touching(conn: sqlite3.Connection, location_id: int) -> list[sqlite3.Row]:
    """Live runs with at least one observation in `location_id`, oldest first."""
    return conn.execute(
        "SELECT DISTINCT r.id, r.mode, r.completed_at FROM runs r "
        "JOIN plant_observations o ON o.run_id = r.id "
        "WHERE r.status = 'live' AND o.location_id = ? "
        "ORDER BY r.completed_at",
        (location_id,),
    ).fetchall()


def recompute_inventory(
    conn: sqlite3.Connection,
    location_ids: list[int],
    not_visible_days: int = 90,
    possibly_gone_days: int = 365,
) -> dict:
    """Rebuild `inventory_state` for the given locations (design.md section 4).

    For each location: clear its state, then replay live runs in completed_at
    order. full_survey replaces the location's counts; add_or_update inserts new
    (plant, location) pairs, refreshes last_seen for unchanged repeats, and files
    a `count_conflicts` row when a count differs. Then recompute presence with
    the supplied thresholds.
    """
    for location_id in location_ids:
        conn.execute(
            "DELETE FROM inventory_state WHERE location_id = ?", (location_id,)
        )
        for run in _live_runs_touching(conn, location_id):
            # Sum this run's observation counts per plant. A walkthrough
            # enumerates groups - "three Callitris" here, "five more" there -
            # and each mention is its own observation; they add up (REQ-011).
            # A null observation count counts as 1.
            # confidence: MAX of the run's observation identification_confidence
            # for the plant - the strongest evidence that the plant is there.
            # TODO (see STATUS): this should be the WINNING CHANNEL's confidence
            # (whichever of text/image/garden-context decided the identity),
            # not the resolver's blended score. That needs write_inventory to
            # read the candidate's channel_evidence - a separate task.
            run_totals = conn.execute(
                "SELECT plant_id, SUM(COALESCE(count, 1)) AS total, "
                "MAX(identification_confidence) AS confidence "
                "FROM plant_observations "
                "WHERE run_id = ? AND location_id = ? AND status != 'superseded' "
                "GROUP BY plant_id",
                (run["id"], location_id),
            ).fetchall()

            if run["mode"] == "full_survey":
                # This run is authoritative for the location: replace counts.
                seen_now = {r["plant_id"] for r in run_totals}
                # Plants previously in this location but absent from this
                # survey are flagged not_seen_this_run on their observations
                # (REQ-011). Only resolver-confirmed statuses are touched -
                # never an already needs_review/needs_id row.
                prior_plant_ids = {
                    row[0] for row in conn.execute(
                        "SELECT plant_id FROM inventory_state WHERE location_id = ?",
                        (location_id,),
                    ).fetchall()
                }
                for plant_id in prior_plant_ids - seen_now:
                    conn.execute(
                        "UPDATE plant_observations SET status = 'not_seen_this_run' "
                        "WHERE location_id = ? AND plant_id = ? "
                        "AND status = 'auto_confirm'",
                        (location_id, plant_id),
                    )
                conn.execute(
                    "DELETE FROM inventory_state WHERE location_id = ?",
                    (location_id,),
                )
                for r in run_totals:
                    conn.execute(
                        "INSERT INTO inventory_state(location_id, plant_id, count, "
                        "confidence, source_run_id, manual_override) "
                        "VALUES (?, ?, ?, ?, ?, 0)",
                        (location_id, r["plant_id"], r["total"], r["confidence"],
                         run["id"]),
                    )
            else:  # add_or_update
                # Additive: ADD each (plant, location) total to any earlier
                # run's total. Each add_or_update run is a partial survey - a
                # separate video of a different part of the zone - so its
                # plants add, they do not replace. Re-surveying the same
                # plants is full_survey, not add_or_update (REQ-011; changed
                # 2026-05-17, see journal - was "latest run wins").
                # confidence / source_run_id track the most recent run that
                # contributed to the pair.
                for r in run_totals:
                    conn.execute(
                        "INSERT INTO inventory_state(location_id, plant_id, "
                        "count, confidence, source_run_id, manual_override) "
                        "VALUES (?, ?, ?, ?, ?, 0) "
                        "ON CONFLICT(location_id, plant_id) DO UPDATE SET "
                        "count = inventory_state.count + excluded.count, "
                        "confidence = excluded.confidence, "
                        "source_run_id = excluded.source_run_id",
                        (location_id, r["plant_id"], r["total"], r["confidence"],
                         run["id"]),
                    )

    recompute_presence(conn, location_ids, not_visible_days, possibly_gone_days)
    return {"locations_recomputed": len(location_ids)}


def recompute_presence(
    conn: sqlite3.Connection,
    location_ids: list[int],
    not_visible_days: int = 90,
    possibly_gone_days: int = 365,
) -> dict:
    """Recompute `plant_presence` for the given locations from `last_seen` age.

    `first_seen` / `last_seen` are the min / max observation timestamps for the
    (plant, location). Computed presence: `visible` if last_seen is within
    `not_visible_days`, `not_visible_this_season` up to `possibly_gone_days`,
    `possibly_gone` beyond. User-tagged `dormant` / `archived` are sticky -
    `recompute_presence` leaves their `presence` and flags alone (REQ-017).
    """
    updated = 0
    for location_id in location_ids:
        pairs = conn.execute(
            "SELECT plant_id, MIN(created_at) AS first_seen, "
            "MAX(created_at) AS last_seen, "
            "(SELECT run_id FROM plant_observations o2 "
            " WHERE o2.location_id = o.location_id AND o2.plant_id = o.plant_id "
            " ORDER BY created_at DESC LIMIT 1) AS last_run "
            "FROM plant_observations o "
            "WHERE location_id = ? AND status != 'superseded' "
            "GROUP BY plant_id",
            (location_id,),
        ).fetchall()

        for p in pairs:
            existing = conn.execute(
                "SELECT is_dormant_tagged, is_archived_tagged FROM plant_presence "
                "WHERE plant_id = ? AND location_id = ?",
                (p["plant_id"], location_id),
            ).fetchone()
            # Sticky: a user-tagged dormant/archived pair is not auto-demoted.
            if existing and (existing["is_dormant_tagged"]
                             or existing["is_archived_tagged"]):
                conn.execute(
                    "UPDATE plant_presence SET first_seen = ?, last_seen = ?, "
                    "last_seen_run_id = ? WHERE plant_id = ? AND location_id = ?",
                    (p["first_seen"], p["last_seen"], p["last_run"],
                     p["plant_id"], location_id),
                )
                updated += 1
                continue

            age_days = conn.execute(
                "SELECT julianday('now') - julianday(?)", (p["last_seen"],)
            ).fetchone()[0]
            if age_days <= not_visible_days:
                presence = "visible"
            elif age_days <= possibly_gone_days:
                presence = "not_visible_this_season"
            else:
                presence = "possibly_gone"

            conn.execute(
                "INSERT INTO plant_presence(plant_id, location_id, first_seen, "
                "last_seen, last_seen_run_id, presence, is_dormant_tagged, "
                "is_archived_tagged, removed_on) "
                "VALUES (?, ?, ?, ?, ?, ?, 0, 0, NULL) "
                "ON CONFLICT(plant_id, location_id) DO UPDATE SET "
                "first_seen = excluded.first_seen, last_seen = excluded.last_seen, "
                "last_seen_run_id = excluded.last_seen_run_id, "
                "presence = excluded.presence",
                (p["plant_id"], location_id, p["first_seen"], p["last_seen"],
                 p["last_run"], presence),
            )
            updated += 1

    return {"presence_rows_updated": updated}

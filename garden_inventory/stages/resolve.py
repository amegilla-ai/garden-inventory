"""Resolve stage (REQ-033, REQ-034, REQ-036).

One stage. Calls `pipeline.resolve.run()` over a run's mentions, then persists:
  - `candidates` - top-N per mention, with score, slots_hit, channel_evidence;
    the rank-1 row carries the status that routes the editor tiers.
  - `discourse_clusters` - the run's discourse-memory dump.
  - `mentions.reconsider_raw` - the literal reconsider LLM output, when it fired.

Resolve and discourse are not separate stages: `pipeline.resolve.run()` walks
mentions with a shared DiscourseMemory (see journal 2026-05-15). This wrapper
only translates that walk's output into DB rows.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pipeline.resolve as pipeline_resolve
from pipeline.resolve import run as resolve_run

DEFAULT_TOP_N = 3


def _load_lookup_cache(conn: sqlite3.Connection) -> None:
    """Pre-load the resolver's GBIF/Wikipedia caches from `lookup_cache`.

    `pipeline.resolve` keeps GBIF/Wikipedia results in process-level dicts.
    Seeding them from the DB before a run makes the cache survive across runs,
    so a repeated lookup is a cache hit instead of a fresh API call (design
    5.5, REQ-032). Cache keys are the lowercased query string.
    """
    pipeline_resolve.GBIF_CACHE.clear()
    pipeline_resolve.WIKI_CACHE.clear()
    for channel, cache in (
        ("gbif", pipeline_resolve.GBIF_CACHE),
        ("wikipedia", pipeline_resolve.WIKI_CACHE),
    ):
        for row in conn.execute(
            "SELECT query, response FROM lookup_cache WHERE channel = ?",
            (channel,),
        ).fetchall():
            cache[row["query"]] = json.loads(row["response"])


def _save_lookup_cache(conn: sqlite3.Connection) -> None:
    """Write the resolver's GBIF/Wikipedia caches back to `lookup_cache`.

    Run after resolving: any lookup the resolver made this run is persisted so
    the next run short-circuits to it. Idempotent per (channel, query).
    """
    for channel, cache in (
        ("gbif", pipeline_resolve.GBIF_CACHE),
        ("wikipedia", pipeline_resolve.WIKI_CACHE),
    ):
        for query, response in cache.items():
            conn.execute(
                "INSERT INTO lookup_cache(channel, query, response, fetched_at) "
                "VALUES (?, ?, ?, datetime('now')) "
                "ON CONFLICT(channel, query) DO UPDATE SET "
                "response = excluded.response, fetched_at = excluded.fetched_at",
                (channel, query, json.dumps(response)),
            )


def _channel_evidence(candidate: dict) -> dict[str, float]:
    """Flatten a candidate's evidence list to {channel: value}.

    A channel can appear more than once (same taxon, multiple hits); keep the
    strongest value, matching how the resolver scores within a slot.
    """
    out: dict[str, float] = {}
    for ev in candidate.get("evidence", []):
        channel = ev.get("channel")
        value = float(ev.get("value") or 0.0)
        if channel and value > out.get(channel, 0.0):
            out[channel] = value
    return out


def _slots_hit(candidate: dict) -> dict[str, bool]:
    """Which of the three resolver slots a candidate has evidence in."""
    scores = candidate.get("slot_scores", {})
    return {
        slot: scores.get(slot, 0.0) > 0.0
        for slot in ("text", "image", "garden_context")
    }


def _reconsider_raw(result: dict) -> str | None:
    """The literal reconsider LLM output for a mention, if reconsider fired.

    `resolution_path` records each step; the `llm_reconsider` step holds the
    reconsider result. Returned as a JSON string for `mentions.reconsider_raw`.
    """
    for step in result.get("resolution_path", []):
        if step.get("step") == "llm_reconsider":
            return json.dumps(step.get("result"))
    return None


def _persist_candidates(
    conn: sqlite3.Connection, mention_id: int, result: dict, top_n: int
) -> None:
    """Write up to `top_n` `candidates` rows for one mention.

    `result["candidates"]` is already score-sorted by the resolver. The rank-1
    row carries `result["status"]`; the rest carry NULL status.
    """
    candidates = result.get("candidates", [])[:top_n]
    for ordinal, cand in enumerate(candidates, start=1):
        conn.execute(
            "INSERT INTO candidates(mention_id, ordinal, genus, species, cultivar, "
            "common_name, score, slots_hit, channel_evidence, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))",
            (
                mention_id,
                ordinal,
                cand.get("genus"),
                cand.get("species"),
                cand.get("cultivar"),
                cand.get("common_name"),
                cand.get("score", 0.0),
                json.dumps(_slots_hit(cand)),
                json.dumps(_channel_evidence(cand)),
                result["status"] if ordinal == 1 else None,
            ),
        )


def _persist_discourse(
    conn: sqlite3.Connection, run_id: int, discourse_dump: list[dict]
) -> None:
    """Write `discourse_clusters` rows from `DiscourseMemory.dump()`.

    The dump keys a cluster by a single phonetic `code`, holds a `members` list
    and a `dominant_resolution`. Map those onto the table's columns: the anchor
    genus/species are the dominant resolution (discourse tracks no cultivar);
    `phonetic_codes` is the single code as a one-element list.
    """
    for cluster in discourse_dump:
        members = cluster.get("members", [])
        dominant = cluster.get("dominant_resolution", {})
        conn.execute(
            "INSERT INTO discourse_clusters(run_id, anchor_genus, anchor_species, "
            "anchor_cultivar, member_mention_ids, normalised_forms, phonetic_codes, "
            "anchor_strength, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))",
            (
                run_id,
                dominant.get("genus"),
                dominant.get("species"),
                None,  # discourse memory does not track cultivar
                json.dumps([m["mention_id"] for m in members]),
                json.dumps([m["surface_form"] for m in members]),
                json.dumps([cluster["code"]] if cluster.get("code") else []),
                cluster.get("anchor_strength", "tentative"),
            ),
        )


def _fetch_plantnet_by_mention(
    conn: sqlite3.Connection, run_id: int
) -> dict[int, list[dict]]:
    """PlantNet candidates per mention, from the `plantnet_candidates` table.

    The validate stage writes one row per PlantNet result keyed on `mention_id`.
    The resolver consumes each candidate as `{rank, scientific_name,
    common_name, score}`; the table's `latin_name` is the scientific name.
    Returns {mention_id: [candidate dicts]}, each list rank-ordered.
    """
    rows = conn.execute(
        "SELECT pc.mention_id, pc.rank, pc.latin_name, pc.common_name, pc.score "
        "FROM plantnet_candidates pc "
        "JOIN mentions m ON m.id = pc.mention_id "
        "WHERE m.run_id = ? "
        "ORDER BY pc.mention_id, pc.rank",
        (run_id,),
    ).fetchall()
    by_mention: dict[int, list[dict]] = {}
    for r in rows:
        by_mention.setdefault(r["mention_id"], []).append({
            "rank": r["rank"],
            "scientific_name": r["latin_name"],
            "common_name": r["common_name"],
            "score": r["score"],
        })
    return by_mention


def _fetch_known_genera(conn: sqlite3.Connection) -> set[str]:
    """Genera in the user's live inventory - the `known_genera` view (REQ-039)."""
    rows = conn.execute("SELECT genus FROM known_genera").fetchall()
    return {r[0] for r in rows}


def _fetch_known_corrections(conn: sqlite3.Connection) -> list[dict]:
    """All recorded user corrections - the `known_corrections` table (REQ-040)."""
    rows = conn.execute(
        "SELECT spoken_normalised, phonetic_code, chosen_genus, chosen_species, "
        "chosen_cultivar, count FROM known_corrections"
    ).fetchall()
    return [dict(r) for r in rows]


def resolve_and_persist(
    conn: sqlite3.Connection,
    run_id: int,
    out_root: Path,
    model: str,
    base_url: str,
    top_n: int = DEFAULT_TOP_N,
) -> dict:
    """Resolve a run's mentions and persist candidates + discourse clusters.

    Mentions are read from the DB in `ordinal` order and passed to
    `pipeline.resolve.run()`. The `mention_id` in each result dict is the
    resolver's own string id; it is matched back to the DB row by ordinal.

    PlantNet evidence is read from the `plantnet_candidates` table (written by
    the validate stage) and attached to each mention dict. The resolver never
    reads files - the DB is the only source. There is no `e03_dir` path here.
    """
    rows = conn.execute(
        "SELECT id, spoken_text, forms, reference, count, hedging_text, "
        "contains_identity_claim, video_ts_s, ordinal "
        "FROM mentions WHERE run_id = ? ORDER BY ordinal",
        (run_id,),
    ).fetchall()

    plantnet_by_mention = _fetch_plantnet_by_mention(conn, run_id)

    # Build the mention dicts the resolver expects. The resolver keys mentions
    # by a string `id`; use the DB row id so results map straight back. Each
    # mention carries its PlantNet candidate list (empty list when validate
    # found none, or when the run had no PlantNet key) - never None, so the
    # resolver always takes the DB-supplied path.
    mentions: list[dict] = []
    for r in rows:
        mentions.append({
            "id": str(r["id"]),
            "spoken_text": r["spoken_text"],
            "forms": json.loads(r["forms"]),
            "reference": json.loads(r["reference"]),
            "side_context": {"count": r["count"], "hedging_text": r["hedging_text"]},
            "contains_identity_claim": bool(r["contains_identity_claim"]),
            "ts": r["video_ts_s"],
            "plantnet_candidates": plantnet_by_mention.get(r["id"], []),
        })

    # Seed the resolver's GBIF/Wikipedia caches from lookup_cache so repeated
    # lookups across runs are cache hits, not fresh API calls (REQ-032).
    _load_lookup_cache(conn)

    results, discourse_dump = resolve_run(
        mentions, out_root, model, base_url, None,
        known_genera=_fetch_known_genera(conn),
        known_corrections=_fetch_known_corrections(conn),
    )

    # Persist any lookups this run made back to lookup_cache.
    _save_lookup_cache(conn)

    for result in results:
        mention_id = int(result["mention_id"])
        _persist_candidates(conn, mention_id, result, top_n)
        raw = _reconsider_raw(result)
        if raw is not None:
            conn.execute(
                "UPDATE mentions SET reconsider_raw = ? WHERE id = ?",
                (raw, mention_id),
            )

    _persist_discourse(conn, run_id, discourse_dump)

    return {
        "mentions_resolved": len(results),
        "discourse_clusters": len(discourse_dump),
    }

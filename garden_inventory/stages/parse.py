"""Parse stage (REQ-003, REQ-004, REQ-035).

Thin wrapper around `pipeline.parse.run()`. Calls the LLM parse, then persists
its output to the DB: `mentions`, `location_events`, and the `location_segments`
built from the event stream. `locations` rows are looked up / created by
normalised name.

`pipeline.parse` is the source of truth for the parse output shape. This module
only translates that shape into DB rows. It does not identify plants or emit
timestamps - the resolver and the forward-cursor alignment own those.
"""

from __future__ import annotations

import json
import sqlite3

from pipeline.parse import run as parse_run


def normalise_location_name(name: str) -> str:
    """Lowercase, trim, strip a leading article. The dedup key for `locations`."""
    n = name.strip().lower()
    for article in ("the ", "a ", "an "):
        if n.startswith(article):
            n = n[len(article):]
            break
    return n.strip()


def _get_or_create_location(conn: sqlite3.Connection, spoken_name: str) -> int:
    """Look up a `locations` row by normalised name, creating it if absent."""
    norm = normalise_location_name(spoken_name)
    row = conn.execute(
        "SELECT id FROM locations WHERE normalised_name = ?", (norm,)
    ).fetchone()
    if row:
        return row[0]
    cur = conn.execute(
        "INSERT INTO locations(name, normalised_name, created_at) "
        "VALUES (?, ?, datetime('now'))",
        (spoken_name.strip().title(), norm),
    )
    return cur.lastrowid


def _build_segments(
    conn: sqlite3.Connection, run_id: int, events: list, video_duration_s: float
) -> list[tuple[int, float, float]]:
    """Create `location_segments` rows from the location-event stream.

    Segments are owned by named zones - there is no leading or between-zone
    unnamed gap (changed 2026-05-17, see design.md 5.3). The first named
    event's segment starts at `0.0`, so the opening span before the speaker
    names anything folds into the first zone (the camera has not moved yet).
    Each subsequent named event's `ts` starts its segment, running to the
    next event's `ts` (or video end) - so a between-zone span already belongs
    to the earlier zone. Only when NO zone is ever named is the whole run a
    single unnamed segment (location_id NULL).

    Returns [(segment_id, start_s, end_s), ...] in time order, for back-filling
    `segment_id` onto mentions and events.
    """
    # Events with a usable timestamp, in time order. Events that failed
    # alignment (ts is None) cannot bound a segment; they are skipped here and
    # left with segment_id NULL when back-filled.
    timed = sorted(
        ((e, float(e.ts)) for e in events if e.ts is not None),
        key=lambda pair: pair[1],
    )

    boundaries: list[tuple[int | None, float]] = []  # (location_id, start_s)
    if not timed:
        boundaries.append((None, 0.0))  # no zone ever named -> one unnamed run
    for i, (event, ts) in enumerate(timed):
        location_id = _get_or_create_location(conn, event.name) if event.name else None
        # The first named zone starts at 0.0 - the opening span folds into it.
        boundaries.append((location_id, 0.0 if i == 0 else ts))

    segments: list[tuple[int, float, float]] = []
    for i, (location_id, start_s) in enumerate(boundaries):
        end_s = boundaries[i + 1][1] if i + 1 < len(boundaries) else video_duration_s
        cur = conn.execute(
            "INSERT INTO location_segments(run_id, start_s, end_s, ordinal, location_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (run_id, start_s, end_s, i + 1, location_id),
        )
        segments.append((cur.lastrowid, start_s, end_s))
    return segments


def _segment_for_ts(
    segments: list[tuple[int, float, float]], ts: float | None
) -> int | None:
    """The segment whose [start_s, end_s) half-open interval contains `ts`."""
    if ts is None:
        return None
    for segment_id, start_s, end_s in segments:
        if start_s <= ts < end_s:
            return segment_id
    # ts at or past the last segment's end -> last segment.
    return segments[-1][0] if segments else None


def parse_and_persist(
    conn: sqlite3.Connection,
    run_id: int,
    transcript_doc: dict,
    model: str,
    base_url: str,
) -> dict:
    """Run the LLM parse over `transcript_doc` and persist the result.

    Writes `mentions`, `location_events`, `location_segments`, and any new
    `locations` rows, all inside the caller's transaction. Returns a small
    summary dict.
    """
    result, llm_response = parse_run(transcript_doc, model, base_url)

    video_duration_s = float(transcript_doc.get("duration_s") or 0.0)
    segments = _build_segments(conn, run_id, result.locations, video_duration_s)

    for ordinal, ev in enumerate(result.locations, start=1):
        conn.execute(
            "INSERT INTO location_events(run_id, segment_id, spoken_text, name, "
            "hedging_text, kind, video_ts_s, ordinal, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'name_only', ?, ?, datetime('now'))",
            (
                run_id,
                _segment_for_ts(segments, ev.ts),
                ev.spoken_text,
                ev.name,
                ev.hedging_text,
                ev.ts,
                ordinal,
            ),
        )

    for ordinal, m in enumerate(result.mentions, start=1):
        # `notes` is not part of the parse output (the prompt does not emit it);
        # it stays NULL until the editor sets it.
        conn.execute(
            "INSERT INTO mentions(run_id, segment_id, spoken_text, forms, count, "
            "hedging_text, notes, reference, contains_identity_claim, "
            "extraction_confidence, video_ts_s, ordinal, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, datetime('now'))",
            (
                run_id,
                _segment_for_ts(segments, m.ts),
                m.spoken_text,
                json.dumps(m.forms.model_dump()),
                m.side_context.count,
                m.side_context.hedging_text,
                json.dumps(m.reference.model_dump()),
                int(m.contains_identity_claim),
                m.confidence,
                m.ts,
                ordinal,
            ),
        )

    return {
        "mentions": len(result.mentions),
        "location_events": len(result.locations),
        "location_segments": len(segments),
        "llm_elapsed_s": llm_response.get("_elapsed_s"),
    }

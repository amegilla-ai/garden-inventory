#!/usr/bin/env python3
"""Carry canonical truth values across to a new parse run.

The canonical truth file at pipeline/truth/ground_truth.md is anchored to
a particular parse's mention IDs and spoken text. When a new parse run
produces different IDs / boundaries, this script joins them back together,
writing a carried template to <parse_dir>/truth_carried.md with the same
mention IDs as the new parse but the TRUTH values from canonical.

Carry-step matching is FORGIVING. Three tiers, tried in order:
  1. Exact normalised spoken_text equality.
  2. Substring containment in either direction.
  3. Shared distinctive tokens: at least 2 tokens of length >= 6 in common.
     Catches drift like "that is um oh it's a tasmanian conifer ... franklin
     lagostrobius or so" (canonical) vs "it's a tasmanian conifer ... franklin
     lagostrobius or something like that" (new parse), where head and tail
     differ but the diagnostic content overlaps.

Ambiguous matches at tier 2 or 3 are flagged but resolved to the longest
candidate. Eval-step matching (separate script) is STRICT: mention_id only,
no fuzzy fallback. Eval refuses to score rows whose TRUTH column is empty.

Exit non-zero when any new mention has no carry source and --allow-unmatched
is not set. The intent is to force a human to update canonical truth before
eval runs.

Usage:
  python carry_truth.py --parse <parse_dir>
  python carry_truth.py --parse <parse_dir> --canonical <path>
  python carry_truth.py --parse <parse_dir> --allow-unmatched
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
PIPELINE_ROOT = HERE.parent
DEFAULT_CANONICAL = PIPELINE_ROOT / "truth" / "ground_truth.md"


def normspace(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


# Distinctive-token tier: tokens >= this length are considered diagnostic.
# Six characters skips most fillers ("another", "i'm not", "we have") while
# keeping plant names, descriptors and structural words ("tasmanian",
# "lagostrobius", "variegated", "conifer", "succulent", "behind") that
# anchor a mention regardless of head/tail drift.
DISTINCTIVE_MIN_LEN = 6
DISTINCTIVE_MIN_SHARED = 2


def distinctive_tokens(s: str) -> set[str]:
    return {t for t in re.findall(r"[\w']+", s.lower()) if len(t) >= DISTINCTIVE_MIN_LEN}


def _mention_label(m: dict) -> str:
    """Display string for the 'level'/'form' column of the carried template.
    Supports both the legacy schema (`level` field) and the E-09 schema
    (`forms` object + `contains_identity_claim` boolean). Just used for
    display in the carried template - eval scores against TRUTH only."""
    if "level" in m:
        return m["level"]
    forms = m.get("forms") or {}
    populated = [k.replace("_phrase", "") for k in (
        "binomial_phrase", "single_token_phrase",
        "common_name_phrase", "cultivar_phrase",
    ) if forms.get(k)]
    if populated:
        return "+".join(populated)
    if not m.get("contains_identity_claim", True):
        return "no_id"
    return "?"


def parse_canonical(path: Path) -> list[dict]:
    """Read canonical truth rows. Header text above the table is ignored;
    rows start with the first '| m_' line."""
    rows: list[dict] = []
    for line in path.read_text().splitlines():
        if not line.startswith("| m_"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 4:
            continue
        rows.append({
            "id": cells[0],
            "level": cells[1],
            "spoken": cells[2],
            "truth": cells[3],
            "norm": normspace(cells[2]),
            "distinctive": distinctive_tokens(cells[2]),
        })
    return rows


def carry(
    canonical_rows: list[dict], new_mentions: list[dict]
) -> tuple[list[dict], list[tuple], list[dict]]:
    """Returns (carried_rows, ambiguous, unmatched_new).

    carried_rows entries:
      new_id, new_level, new_spoken, truth, method, old_id

    ambiguous entries: (new_id, new_spoken, [candidate_old_ids])
    unmatched_new entries: full carried-row dict with method='NO_MATCH' and empty truth
    """
    by_norm = {r["norm"]: r for r in canonical_rows}
    carried: list[dict] = []
    ambiguous: list[tuple] = []
    unmatched: list[dict] = []

    for m in new_mentions:
        nst = normspace(m["spoken_text"])
        new_distinctive = distinctive_tokens(m["spoken_text"])
        match = None
        method = "NO_MATCH"

        if nst in by_norm:
            match = by_norm[nst]
            method = "exact"
        else:
            candidates = [r for r in canonical_rows
                          if nst in r["norm"] or r["norm"] in nst]
            if len(candidates) == 1:
                match = candidates[0]
                method = "substring"
            elif len(candidates) > 1:
                candidates.sort(key=lambda r: -len(r["spoken"]))
                match = candidates[0]
                method = "substring (ambiguous)"
                ambiguous.append((m["id"], m["spoken_text"],
                                  [c["id"] for c in candidates]))
            else:
                # Tier 3: shared distinctive tokens.
                scored = []
                for r in canonical_rows:
                    shared = new_distinctive & r["distinctive"]
                    if len(shared) >= DISTINCTIVE_MIN_SHARED:
                        scored.append((len(shared), r))
                if scored:
                    scored.sort(key=lambda x: -x[0])
                    top_score = scored[0][0]
                    top_candidates = [r for s, r in scored if s == top_score]
                    if len(top_candidates) == 1:
                        match = top_candidates[0]
                        method = "distinctive_tokens"
                    else:
                        # Multiple canonical rows share the same number of
                        # distinctive tokens. Pick the longest spoken to be
                        # consistent with substring tier, and flag ambiguous.
                        top_candidates.sort(key=lambda r: -len(r["spoken"]))
                        match = top_candidates[0]
                        method = "distinctive_tokens (ambiguous)"
                        ambiguous.append((m["id"], m["spoken_text"],
                                          [c["id"] for c in top_candidates]))

        row = {
            "new_id": m["id"],
            "new_level": _mention_label(m),
            "new_spoken": m["spoken_text"],
            "truth": match["truth"] if match else "",
            "method": method,
            "old_id": match["id"] if match else "",
        }
        carried.append(row)
        if not match:
            unmatched.append(row)

    return carried, ambiguous, unmatched


def write_carried(out_path: Path, canonical_path: Path, parse_dir: Path,
                  carried: list[dict]) -> None:
    lines: list[str] = [
        f"# Truth carried for {parse_dir.name}",
        "",
        f"Canonical source: `{canonical_path}`",
        f"Parse source:     `{parse_dir / '02_mentions.json'}`",
        "",
        "This file is regenerated by `eval_tools/carry_truth.py`. Do not hand-edit;",
        "edit the canonical file instead, then re-run carry.",
        "",
        "| id | level | spoken | TRUTH | carry-method | canonical_id |",
        "|---|---|---|---|---|---|",
    ]
    for r in carried:
        lines.append(
            f"| {r['new_id']} | {r['new_level']} | {r['new_spoken']} | "
            f"{r['truth']} | {r['method']} | {r['old_id']} |"
        )
    out_path.write_text("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--parse", required=True, type=Path,
                    help="Parse run dir containing 02_mentions.json")
    ap.add_argument("--canonical", type=Path, default=DEFAULT_CANONICAL,
                    help=f"Canonical truth file (default: {DEFAULT_CANONICAL})")
    ap.add_argument("--allow-unmatched", action="store_true",
                    help="Do not exit non-zero if there are NO_MATCH rows")
    args = ap.parse_args()

    parse_dir = args.parse.resolve()
    canonical_path = args.canonical.resolve()
    if not (parse_dir / "02_mentions.json").exists():
        print(f"parse dir missing 02_mentions.json: {parse_dir}", file=sys.stderr)
        return 2
    if not canonical_path.exists():
        print(f"canonical truth not found: {canonical_path}", file=sys.stderr)
        return 2

    mentions = json.loads((parse_dir / "02_mentions.json").read_text())["mentions"]
    canonical = parse_canonical(canonical_path)

    carried, ambiguous, unmatched = carry(canonical, mentions)

    out_path = parse_dir / "truth_carried.md"
    write_carried(out_path, canonical_path, parse_dir, carried)

    n = len(carried)
    n_exact = sum(1 for r in carried if r["method"] == "exact")
    n_sub = sum(1 for r in carried if r["method"] == "substring")
    n_sub_amb = sum(1 for r in carried if r["method"] == "substring (ambiguous)")
    n_dist = sum(1 for r in carried if r["method"] == "distinctive_tokens")
    n_dist_amb = sum(1 for r in carried if r["method"] == "distinctive_tokens (ambiguous)")
    n_unmatched = len(unmatched)

    used_old = {r["old_id"] for r in carried if r["old_id"]}
    orphan_old = [r for r in canonical if r["id"] not in used_old]

    print(f"Canonical: {canonical_path}", file=sys.stderr)
    print(f"Parse:     {parse_dir}", file=sys.stderr)
    print(f"Wrote:     {out_path}", file=sys.stderr)
    print("", file=sys.stderr)
    print(f"Carried {n}/{n} new mentions:", file=sys.stderr)
    print(f"  exact:                  {n_exact}", file=sys.stderr)
    print(f"  substring:              {n_sub}", file=sys.stderr)
    print(f"  substring (ambig):      {n_sub_amb}", file=sys.stderr)
    print(f"  distinctive tokens:     {n_dist}", file=sys.stderr)
    print(f"  distinctive (ambig):    {n_dist_amb}", file=sys.stderr)
    print(f"  NO_MATCH:               {n_unmatched}", file=sys.stderr)
    print(f"  orphan canonical:       {len(orphan_old)}", file=sys.stderr)
    print("", file=sys.stderr)

    if ambiguous:
        print("AMBIGUOUS (eyeball that the carry picked the right canonical row):",
              file=sys.stderr)
        for nid, st, cands in ambiguous:
            print(f"  {nid}  candidates={cands}  '{st[:80]}'", file=sys.stderr)
        print("", file=sys.stderr)

    if unmatched:
        print("NO_MATCH (add a row to canonical truth, then re-run):",
              file=sys.stderr)
        for r in unmatched:
            print(f"  {r['new_id']} ({r['new_level']})  '{r['new_spoken'][:80]}'",
                  file=sys.stderr)
        print("", file=sys.stderr)

    if orphan_old:
        print("ORPHAN canonical rows (no new mention claimed them; may indicate parse drift):",
              file=sys.stderr)
        for r in orphan_old:
            print(f"  {r['id']}  truth={r['truth']!r}  '{r['spoken'][:80]}'",
                  file=sys.stderr)
        print("", file=sys.stderr)

    if unmatched and not args.allow_unmatched:
        print("FAIL: unmatched rows present and --allow-unmatched not set.",
              file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())

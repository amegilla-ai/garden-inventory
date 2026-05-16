#!/usr/bin/env python3
"""Score a resolve run against a carried truth file.

Reads:
  <parse_dir>/truth_carried.md     (produced by carry_truth.py)
  <resolve_dir>/05_final_ids.json  (produced by resolve.py)

Writes:
  <resolve_dir>/08_accuracy.csv    per-mention scoring detail
  <resolve_dir>/06_report.md       prepended with an Accuracy block

Join is STRICTLY by mention_id. No fuzzy fallback. Truth cells that are empty
are recorded as 'unscored' and excluded from accuracy percentages.

Per-mention outcome categories:
  - correct_at_species  truth has species, predicted genus + species both match
  - correct_at_genus    truth genus matches predicted genus, predicted has no species
                        or truth has no species and predicted genus matches
  - over_specific       truth is genus-only, predicted gives a species (genus right)
  - under_specific      truth has species, predicted only got genus right
  - wrong_genus         predicted genus differs from truth genus
  - missing             nothing predicted at all
  - unscored            truth cell empty

Usage:
  python eval.py --parse <parse_dir> --resolve <resolve_dir>
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path


def parse_carried(path: Path) -> dict[str, dict]:
    rows: dict[str, dict] = {}
    for line in path.read_text().splitlines():
        if not line.startswith("| m_"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 4:
            continue
        rows[cells[0]] = {
            "id": cells[0],
            "level": cells[1],
            "spoken": cells[2],
            "truth": cells[3],
        }
    return rows


CULTIVAR_RE = re.compile(r"'([^']+)'")
INFRA_MARKERS = {"subsp.", "ssp.", "var.", "f."}


def split_truth(truth: str) -> dict:
    """Parse a TRUTH cell into genus / species / cultivar tokens.
    Examples:
      'Callitris'                              -> genus only
      'Citrus australasica'                    -> genus + species
      "Eucalyptus caesia 'Silver Princess'"    -> genus + species + cultivar
      'Portulacaria afra'                      -> genus + species
      ''                                       -> empty
    """
    truth = (truth or "").strip()
    if not truth:
        return {"genus": None, "species": None, "cultivar": None}
    cultivar_match = CULTIVAR_RE.search(truth)
    cultivar = cultivar_match.group(1) if cultivar_match else None
    if cultivar:
        truth = truth[:cultivar_match.start()].strip()
    tokens = truth.split()
    genus = tokens[0] if tokens else None
    species = None
    if len(tokens) >= 2:
        # Skip infraspecific markers when picking species token
        candidate = tokens[1]
        if candidate.lower() not in INFRA_MARKERS:
            species = candidate
    return {"genus": genus, "species": species, "cultivar": cultivar}


def classify(truth: dict, pred: dict) -> str:
    if not truth["genus"]:
        return "unscored"
    if not pred["genus"]:
        return "missing"
    if pred["genus"] != truth["genus"]:
        return "wrong_genus"
    # Genus matches.
    if truth["species"]:
        if pred["species"] == truth["species"]:
            return "correct_at_species"
        return "under_specific"
    # Truth is genus-only.
    if pred["species"]:
        return "over_specific"
    return "correct_at_genus"


def best_top_k_match(truth: dict, candidates: list[dict], k: int = 3) -> str:
    """E-12: scan the top-k candidates and return the BEST classification any
    candidate achieves against the truth. Lets us measure 'would the user have
    seen the right answer in a 3-item dropdown' as a separate metric to top-1
    accuracy.

    Returns one of the same classify() values. Picks the best by rank:
    correct_at_species > correct_at_genus > over_specific > under_specific
    > wrong_genus > missing > unscored.
    """
    if not truth["genus"]:
        return "unscored"
    if not candidates:
        return "missing"
    rank = {"correct_at_species": 5, "correct_at_genus": 4, "over_specific": 3,
            "under_specific": 2, "wrong_genus": 1, "missing": 0, "unscored": -1}
    best = "missing"
    for c in candidates[:k]:
        cand_pred = {
            "genus": c.get("genus") or None,
            "species": c.get("species") or None,
            "cultivar": c.get("cultivar") or None,
        }
        cat = classify(truth, cand_pred)
        if rank[cat] > rank[best]:
            best = cat
    return best


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--parse", required=True, type=Path,
                    help="Parse dir containing truth_carried.md")
    ap.add_argument("--resolve", required=True, type=Path,
                    help="Resolve dir containing 05_final_ids.json")
    args = ap.parse_args()

    parse_dir = args.parse.resolve()
    resolve_dir = args.resolve.resolve()
    carried_path = parse_dir / "truth_carried.md"
    final_path = resolve_dir / "05_final_ids.json"

    if not carried_path.exists():
        print(f"missing carried truth: {carried_path}", file=sys.stderr)
        return 2
    if not final_path.exists():
        print(f"missing resolve results: {final_path}", file=sys.stderr)
        return 2

    carried = parse_carried(carried_path)
    results = json.loads(final_path.read_text())["results"]

    rows = []
    cat_counts: dict[str, int] = {
        "correct_at_species": 0, "correct_at_genus": 0,
        "over_specific": 0, "under_specific": 0,
        "wrong_genus": 0, "missing": 0, "unscored": 0,
    }
    # E-12: top-3 metric and status (auto_confirm/needs_review/needs_id) counts
    top3_cat_counts: dict[str, int] = {k: 0 for k in cat_counts}
    status_counts: dict[str, int] = {
        "auto_confirm": 0, "needs_review": 0, "needs_id": 0, "absent": 0,
    }
    missing_truth_ids = []

    for r in results:
        mid = r["mention_id"]
        truth_row = carried.get(mid)
        status = r.get("status", "absent")
        if status in status_counts:
            status_counts[status] += 1
        else:
            status_counts["absent"] += 1
        candidates = r.get("candidates") or []
        if truth_row is None:
            missing_truth_ids.append(mid)
            cat_counts["unscored"] += 1
            top3_cat_counts["unscored"] += 1
            rows.append({
                "mention_id": mid,
                "spoken_text": r.get("spoken_text", ""),
                "truth_raw": "(no carried row)",
                "truth_genus": "", "truth_species": "", "truth_cultivar": "",
                "predicted_genus": r.get("confirmed_genus") or "",
                "predicted_species": r.get("confirmed_species") or "",
                "predicted_cultivar": r.get("confirmed_cultivar") or "",
                "category": "unscored",
                "top3_category": "unscored",
                "status": status,
                "top3_summary": "",
            })
            continue
        truth = split_truth(truth_row["truth"])
        pred = {
            "genus": r.get("confirmed_genus") or None,
            "species": r.get("confirmed_species") or None,
            "cultivar": r.get("confirmed_cultivar") or None,
        }
        cat = classify(truth, pred)
        cat_counts[cat] += 1
        top3_cat = best_top_k_match(truth, candidates, k=3)
        top3_cat_counts[top3_cat] += 1
        top3_summary = "; ".join(
            f"{(c.get('genus') or '?')}"
            + (" " + c["species"] if c.get("species") else "")
            + f"({c.get('score', 0):.2f})"
            for c in candidates[:3]
        )
        rows.append({
            "mention_id": mid,
            "spoken_text": r.get("spoken_text", ""),
            "truth_raw": truth_row["truth"],
            "truth_genus": truth["genus"] or "",
            "truth_species": truth["species"] or "",
            "truth_cultivar": truth["cultivar"] or "",
            "predicted_genus": pred["genus"] or "",
            "predicted_species": pred["species"] or "",
            "predicted_cultivar": pred["cultivar"] or "",
            "category": cat,
            "top3_category": top3_cat,
            "status": status,
            "top3_summary": top3_summary,
        })

    csv_path = resolve_dir / "08_accuracy.csv"
    with open(csv_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else [
            "mention_id", "spoken_text", "truth_raw",
            "truth_genus", "truth_species", "truth_cultivar",
            "predicted_genus", "predicted_species", "predicted_cultivar",
            "category",
        ])
        w.writeheader()
        for row in rows:
            w.writerow(row)

    n_total = len(rows)
    n_scored = n_total - cat_counts["unscored"]
    n_correct_species = cat_counts["correct_at_species"]
    n_correct_genus = cat_counts["correct_at_genus"]
    n_any_correct = n_correct_species + n_correct_genus
    n_over = cat_counts["over_specific"]
    n_under = cat_counts["under_specific"]
    n_wrong = cat_counts["wrong_genus"]
    n_missing = cat_counts["missing"]

    def pct(x: int, denom: int) -> str:
        return f"{100 * x / denom:.1f}%" if denom else "-"

    # E-12: top-3 metrics and status counts
    t3_species = top3_cat_counts["correct_at_species"]
    t3_genus = top3_cat_counts["correct_at_genus"]
    t3_any = t3_species + t3_genus

    block = [
        "## Accuracy",
        "",
        f"Scored against `{carried_path}` ({n_scored}/{n_total} mentions had carried truth).",
        "",
        "### Top-1 (auto-confirmed/needs_review predicted answer)",
        "",
        "| Outcome | Count | % of scored |",
        "|---|---|---|",
        f"| Correct at species | {n_correct_species} | {pct(n_correct_species, n_scored)} |",
        f"| Correct at genus | {n_correct_genus} | {pct(n_correct_genus, n_scored)} |",
        f"| Over-specific (genus right, predicted a species not in truth) | {n_over} |"
        f" {pct(n_over, n_scored)} |",
        f"| Under-specific (genus right, species missed) | {n_under} | {pct(n_under, n_scored)} |",
        f"| Wrong genus | {n_wrong} | {pct(n_wrong, n_scored)} |",
        f"| Missing (no prediction) | {n_missing} | {pct(n_missing, n_scored)} |",
        f"| Unscored (no truth) | {cat_counts['unscored']} | - |",
        "",
        f"Top-1 any-correct: **{n_any_correct} / {n_scored}** ({pct(n_any_correct, n_scored)})",
        "",
        "### Top-3 (any candidate in the top 3)",
        "",
        "| Outcome | Count | % of scored |",
        "|---|---|---|",
        f"| Correct at species (best in top-3) | {t3_species} | {pct(t3_species, n_scored)} |",
        f"| Correct at genus (best in top-3) | {t3_genus} | {pct(t3_genus, n_scored)} |",
        f"| Wrong / missing across top-3 |"
        f" {top3_cat_counts['wrong_genus'] + top3_cat_counts['missing']} |"
        f" {pct(top3_cat_counts['wrong_genus'] + top3_cat_counts['missing'], n_scored)} |",
        "",
        f"Top-3 any-correct: **{t3_any} / {n_scored}** ({pct(t3_any, n_scored)})",
        "",
        "### Pipeline status distribution",
        "",
        "| Status | Count | % of total |",
        "|---|---|---|",
        f"| auto_confirm (written to inventory directly) | {status_counts['auto_confirm']} |"
        f" {pct(status_counts['auto_confirm'], n_total)} |",
        f"| needs_review (surfaced for user one-click confirm) | {status_counts['needs_review']} |"
        f" {pct(status_counts['needs_review'], n_total)} |",
        f"| needs_id (user must type a name) | {status_counts['needs_id']} |"
        f" {pct(status_counts['needs_id'], n_total)} |",
        "",
        f"Per-mention detail: `{csv_path.name}`.",
        "",
        "---",
        "",
    ]

    report_path = resolve_dir / "06_report.md"
    existing = report_path.read_text() if report_path.exists() else ""
    if existing.startswith("## Accuracy"):
        # Replace the existing Accuracy block (everything up to the first '---').
        sep = "\n---\n\n"
        idx = existing.find(sep)
        if idx >= 0:
            existing = existing[idx + len(sep):]
    report_path.write_text("\n".join(block) + existing)

    print(f"Wrote {csv_path}", file=sys.stderr)
    print(f"Updated {report_path} (Accuracy block prepended)", file=sys.stderr)
    print("", file=sys.stderr)
    print("Top-1 summary:", file=sys.stderr)
    for k, v in cat_counts.items():
        print(f"  {k:22s} {v}", file=sys.stderr)
    print("Top-3 summary:", file=sys.stderr)
    for k, v in top3_cat_counts.items():
        print(f"  {k:22s} {v}", file=sys.stderr)
    print("Status:", file=sys.stderr)
    for k, v in status_counts.items():
        print(f"  {k:18s} {v}", file=sys.stderr)
    if missing_truth_ids:
        print("", file=sys.stderr)
        print(
            f"WARNING: {len(missing_truth_ids)} resolve rows had no carried truth:"
            f" {missing_truth_ids}",
            file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

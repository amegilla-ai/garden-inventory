#!/usr/bin/env python3
"""Runner for the pipeline: end-to-end parse + E-03 PlantNet + resolve + carry + eval.

Default (no flags + --run): runs pipeline parse against the latest E-01 transcript,
then E-03 PlantNet against that fresh parse, then pipeline resolve, then carries
canonical truth across to the new parse, then scores the resolve against the
carried truth.

Modes:
  python test.py                            # dry-run plan (default)
  python test.py --run                      # parse + e03 + resolve + carry + eval
  python test.py --run --resolve-only       # skip parse + e03; reuse latest
  python test.py --run --no-e03             # skip PlantNet, still carry + eval
  python test.py --run --no-eval            # skip carry + eval
  python test.py --run --strict-truth       # halt if carry has NO_MATCH rows (default: continue)
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).parent
PROJECT_ROOT = HERE.parent  # garden-apps/inventory
# Legacy: transcripts and PlantNet outputs still live under experiments/
# until we cut over to a project-root data/ directory. Pipeline reads them
# read-only; it writes its own outputs under pipeline/outputs/.
EXPERIMENTS = PROJECT_ROOT / "experiments"


def load_project_env() -> None:
    """Load KEY=VALUE pairs from <project>/.env into os.environ. Existing
    environment values win (so an explicit export in the shell overrides .env).
    No dependency - a real dotenv would be overkill here."""
    env_file = PROJECT_ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


load_project_env()


E01_OUTPUTS = EXPERIMENTS / "E-01" / "outputs"            # transcripts (legacy location)
E03_RUN_PY = HERE / "plantnet" / "run.py"                 # PlantNet stage runner
E03_OUTPUTS = HERE / "plantnet" / "outputs"               # PlantNet output dir
PARSE_OUTPUTS = HERE / "outputs" / "parse"
RESOLVE_OUTPUTS = HERE / "outputs" / "resolve"

PARSE_PY = HERE / "parse.py"
RESOLVE_PY = HERE / "resolve.py"

CARRY_PY = HERE / "eval" / "carry_truth.py"
EVAL_PY = HERE / "eval" / "eval.py"
CANONICAL_TRUTH = HERE / "truth" / "ground_truth.md"


def latest_subdir(parent: Path) -> Path:
    if not parent.exists():
        raise SystemExit(f"no parent dir {parent}")
    candidates = [d for d in parent.iterdir() if d.is_dir() and d.name != "tmp"]
    if not candidates:
        raise SystemExit(f"no subdirs in {parent}")
    return max(candidates, key=lambda d: d.stat().st_mtime)


def run_step(label: str, cmd: list[str]) -> None:
    print(f"\n>>> {label}", flush=True)
    print("    " + " ".join(cmd), flush=True)
    rc = subprocess.call(cmd)
    if rc != 0:
        raise SystemExit(f"{label} failed (rc={rc})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true",
                    help="execute (default is dry-run print)")
    ap.add_argument("--resolve-only", action="store_true",
                    help="skip parse + e03; reuse the latest pipeline parse and latest E-03")
    ap.add_argument("--e01", default=None,
                    help="E-01 transcript dir (default: latest)")
    ap.add_argument("--mentions", default=None,
                    help="explicit pipeline parse dir (implies --resolve-only)")
    ap.add_argument("--e03", default=None,
                    help="explicit E-03 PlantNet dir (default: latest in resolve-only; "
                         "freshly generated otherwise)")
    ap.add_argument("--no-e03", action="store_true",
                    help="skip PlantNet evidence entirely")
    ap.add_argument("--no-eval", action="store_true",
                    help="skip carry + eval steps after resolve")
    ap.add_argument("--strict-truth", action="store_true",
                    help="halt eval if carry has any NO_MATCH rows "
                         "(default: continue, score gaps as 'unscored')")
    ap.add_argument("--canonical-truth", type=Path, default=CANONICAL_TRUTH,
                    help=f"Canonical truth file (default: {CANONICAL_TRUTH})")
    ap.add_argument("--model", default="google/gemma-4-26B-A4B-it")
    ap.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
    args = ap.parse_args()

    if args.mentions:
        args.resolve_only = True

    if not args.resolve_only and not args.no_e03 and not os.environ.get("PLANTNET_API_KEY"):
        print(f"PLANTNET_API_KEY is not set. Add it to {PROJECT_ROOT}/.env "
              f"or export it, or pass --no-e03 to skip PlantNet entirely.",
              file=sys.stderr)
        return 2

    # E-01 source (only needed when parsing)
    e01_dir = None
    if not args.resolve_only:
        e01_dir = Path(args.e01).resolve() if args.e01 else latest_subdir(E01_OUTPUTS).resolve()

    # pipeline parse dir
    if args.resolve_only:
        parse_dir = (
            Path(args.mentions).resolve()
            if args.mentions
            else latest_subdir(PARSE_OUTPUTS).resolve()
        )
    else:
        parse_dir = (PARSE_OUTPUTS / datetime.now().strftime("%Y%m%d-%H%M%S")).resolve()

    # E-03 dir
    e03_dir: Path | None = None
    e03_will_run = False
    if not args.no_e03:
        if args.e03:
            e03_dir = Path(args.e03).resolve()
        elif args.resolve_only:
            e03_dir = latest_subdir(E03_OUTPUTS).resolve()
        else:
            # We'll run E-03 fresh; its output dir is timestamped at run time
            # inside E-03/run.py and we pick it up afterwards.
            e03_will_run = True

    resolve_out_dir = (RESOLVE_OUTPUTS / datetime.now().strftime("%Y%m%d-%H%M%S")).resolve()

    parse_cmd = [
        sys.executable, str(PARSE_PY),
        "--e01", str(e01_dir) if e01_dir else "",
        "--out", str(parse_dir),
        "--model", args.model, "--base-url", args.base_url,
    ]
    e03_cmd = [
        sys.executable, str(E03_RUN_PY),
        "--from-parse", str(parse_dir),
    ]
    resolve_cmd = [
        sys.executable, str(RESOLVE_PY),
        "--mentions", str(parse_dir),
        "--out", str(resolve_out_dir),
        "--model", args.model, "--base-url", args.base_url,
    ]
    # In --run mode with e03_will_run we append --e03 after E-03 finishes
    # (we don't know the timestamped output dir until then).

    carry_cmd = [
        sys.executable, str(CARRY_PY),
        "--parse", str(parse_dir),
        "--canonical", str(args.canonical_truth.resolve()),
    ]
    # Default: tolerate NO_MATCH rows so the pipeline runs end-to-end. Eval
    # marks unmatched rows as 'unscored' and excludes them from accuracy
    # percentages, which is what we want for descriptor fragments that have
    # no canonical entry. Pass --strict-truth to opt back into hard-halt.
    if not args.strict_truth:
        carry_cmd.append("--allow-unmatched")
    eval_cmd = [
        sys.executable, str(EVAL_PY),
        "--parse", str(parse_dir),
        "--resolve", str(resolve_out_dir),
    ]

    # Build the ordered step list for printing and running.
    steps: list[tuple[str, list[str]]] = []
    if not args.resolve_only:
        steps.append(("pipeline parse", parse_cmd))
        if e03_will_run:
            steps.append(("E-03 PlantNet (--from-parse)", e03_cmd))
    # resolve cmd may need --e03 appended later; print only the static portion
    steps.append(("pipeline resolve", resolve_cmd))
    if not args.no_eval:
        steps.append(("carry canonical truth", carry_cmd))
        steps.append(("eval", eval_cmd))

    print("=" * 70)
    print("pipeline plan: parse + E-03 PlantNet + resolve + carry + eval")
    print("=" * 70)
    print(f"Mode:                 {'resolve-only' if args.resolve_only else 'full end-to-end'}")
    if not args.resolve_only:
        print(f"E-01 transcript:      {e01_dir}")
        print(f"pipeline parse out:       {parse_dir}  (will be created)")
        print(
            f"E-03 PlantNet:        "
            f"{'freshly generated' if e03_will_run else (e03_dir or '(skipped)')}"
        )
    else:
        print(f"pipeline parse dir:       {parse_dir}  (existing)")
        print(f"E-03 PlantNet:        {e03_dir or '(skipped)'}")
    print(f"pipeline resolve out:     {resolve_out_dir}")
    print(f"Canonical truth:      {args.canonical_truth}")
    print(f"Eval:                 {'skipped' if args.no_eval else 'enabled'}")
    print(f"Model:                {args.model} at {args.base_url}")
    print()
    for i, (label, cmd) in enumerate(steps, start=1):
        print(f"step {i} - {label}:")
        for token in cmd:
            print(f"  {token}")
        if label == "pipeline resolve" and e03_dir and not e03_will_run:
            print(f"  --e03 {e03_dir}")
        print()

    if not args.run:
        print("[dry run] re-invoke with --run to execute")
        return 0

    if not args.resolve_only:
        run_step("pipeline parse", parse_cmd)

    if e03_will_run:
        run_step("E-03 PlantNet (--from-parse)", e03_cmd)
        e03_dir = latest_subdir(E03_OUTPUTS).resolve()
        print(f"    -> using E-03 output: {e03_dir}", flush=True)

    if e03_dir:
        resolve_cmd += ["--e03", str(e03_dir)]

    run_step("pipeline resolve", resolve_cmd)

    if not args.no_eval:
        run_step("carry canonical truth", carry_cmd)
        run_step("eval", eval_cmd)

    print(f"\nDone. Results: {resolve_out_dir}")
    print(f"  Report:    {resolve_out_dir}/06_report.md")
    print(f"  Per-mtn:   {resolve_out_dir}/07_per_mention.csv")
    if not args.no_eval:
        print(f"  Accuracy:  {resolve_out_dir}/08_accuracy.csv")
        print(f"  Carried:   {parse_dir}/truth_carried.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())

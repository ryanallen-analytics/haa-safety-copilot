"""Run the eval set against a system and save the answers to reports/runs/.

Examples:
    uv run python scripts/run_eval.py --system always_decline
    uv run python scripts/run_eval.py --system always_decline --ids REG-001 OOS-002
    uv run python scripts/run_eval.py --system always_decline --limit 3
"""

import argparse
import sys
from pathlib import Path

from haa_safety_copilot.eval_runner import (
    ItemResult,
    always_decline,
    file_sha256,
    run_eval,
    save_run,
    select_items,
)
from haa_safety_copilot.eval_set import Category, EvalSetError, load_eval_set

REPO = Path(__file__).resolve().parent.parent
SYSTEMS = {
    "always_decline": always_decline,
}


def print_result(result: ItemResult) -> None:
    status = "ERROR " + result.error if result.error else "ok"
    print(f"{result.item_id}  {result.seconds:6.2f}s  {status}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--system", required=True, choices=sorted(SYSTEMS))
    parser.add_argument(
        "--eval-set", type=Path, default=REPO / "evals" / "eval_set.yaml"
    )
    parser.add_argument("--out", type=Path, default=REPO / "reports" / "runs")
    parser.add_argument("--ids", nargs="+", help="only these item ids")
    parser.add_argument(
        "--category", nargs="+", choices=[c.value for c in Category], help="only these"
    )
    parser.add_argument("--limit", type=int, help="stop after this many items")
    args = parser.parse_args()

    try:
        items = load_eval_set(args.eval_set)
        selected = select_items(
            items,
            ids=args.ids,
            categories=[Category(c) for c in args.category] if args.category else None,
            limit=args.limit,
        )
    except (EvalSetError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    if not selected:
        print("error: no items selected", file=sys.stderr)
        return 2

    print(f"Running {len(selected)} of {len(items)} items on {args.system}")
    run = run_eval(
        selected,
        SYSTEMS[args.system],
        system_name=args.system,
        eval_set_sha256=file_sha256(args.eval_set),
        on_result=print_result,
    )
    path = save_run(run, args.out)
    print(f"{len(run.results)} items, {len(run.errors)} errors -> {path}")
    return 1 if run.errors else 0


if __name__ == "__main__":
    sys.exit(main())

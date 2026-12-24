"""Run the eval set against a system and save the answers to reports/runs/.

Examples:
    uv run python scripts/run_eval.py --system always_decline
    uv run python scripts/run_eval.py --system bare --limit 3
    uv run python scripts/run_eval.py --system bare --ids REG-001 OOS-002

The bare system calls the Anthropic API and needs ANTHROPIC_API_KEY in .env.
"""

import argparse
import os
import sys
from collections.abc import Callable
from pathlib import Path

from dotenv import load_dotenv

from haa_safety_copilot.eval_runner import (
    ItemResult,
    System,
    always_decline,
    file_sha256,
    run_eval,
    save_run,
    select_items,
)
from haa_safety_copilot.eval_set import Category, EvalSetError, load_eval_set

REPO = Path(__file__).resolve().parent.parent


def make_bare() -> System:
    # Imported here so always_decline runs without the SDK or an API key.
    from haa_safety_copilot.baselines import make_bare_llm
    from haa_safety_copilot.llm_client import LLMClient

    load_dotenv(REPO / ".env")
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise SystemExit("error: ANTHROPIC_API_KEY isn't set (check .env)")
    return make_bare_llm(LLMClient())


SYSTEMS: dict[str, Callable[[], System]] = {
    "always_decline": lambda: always_decline,
    "bare": make_bare,
}


def print_result(result: ItemResult) -> None:
    if result.error:
        status = "ERROR " + result.error
    elif result.stop_reason == "max_tokens":
        status = "ok (cut off at max_tokens)"
    else:
        status = "ok"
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

    system = SYSTEMS[args.system]()
    print(f"Running {len(selected)} of {len(items)} items on {args.system}")
    run = run_eval(
        selected,
        system,
        system_name=args.system,
        eval_set_sha256=file_sha256(args.eval_set),
        on_result=print_result,
    )
    path = save_run(run, args.out)
    cut_off = sum(r.stop_reason == "max_tokens" for r in run.results)
    cost = "n/a" if run.cost_usd is None else f"${run.cost_usd:.4f}"
    print(
        f"{len(run.results)} items, {len(run.errors)} errors, {cut_off} cut off, "
        f"est. cost {cost} -> {path}"
    )
    return 1 if run.errors else 0


if __name__ == "__main__":
    sys.exit(main())

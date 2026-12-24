"""Score a saved run with the LLM judge and save the scores to reports/scores/.

Examples:
    uv run python scripts/score_run.py reports/runs/<run>.json
    uv run python scripts/score_run.py reports/runs/<run>.json --judge-model <model>

Needs ANTHROPIC_API_KEY in .env. The judge model defaults to ANTHROPIC_MODEL.
"""

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from haa_safety_copilot.eval_runner import file_sha256, load_run
from haa_safety_copilot.eval_set import Category, EvalSetError, load_eval_set
from haa_safety_copilot.llm_client import LLMClient
from haa_safety_copilot.scoring import (
    Grade,
    ItemScore,
    ScoreReport,
    ScoringError,
    make_llm_judge,
    save_scores,
    score_run,
)

REPO = Path(__file__).resolve().parent.parent
GRADES = [Grade.CORRECT, Grade.PARTIAL, Grade.WRONG, Grade.ERROR]


def print_score(score: ItemScore) -> None:
    facts = (
        f"{score.facts_stated}/{score.facts_total}"
        if score.facts_stated is not None
        else "-"
    )
    detail = f"  {score.error}" if score.error else ""
    print(f"{score.item_id}  {score.grade:<8} facts {facts:<5}{detail}")


def print_summary(report: ScoreReport) -> None:
    print(f"\n{'category':<14}" + "".join(f"{g:>9}" for g in GRADES) + f"{'n':>5}")
    for category in [*Category, None]:
        counts = report.grade_counts(category)
        total = sum(counts.values())
        if not total:
            continue
        name = "all" if category is None else category.value
        print(
            f"{name:<14}" + "".join(f"{counts[g]:>9}" for g in GRADES) + f"{total:>5}"
        )
    answerable_declined = [
        s.item_id
        for s in report.scores
        if s.answerable and s.findings and s.findings.declined
    ]
    unanswerable_answered = [
        s.item_id
        for s in report.scores
        if not s.answerable and s.findings and not s.findings.declined
    ]
    print(f"\nDeclined an answerable question: {answerable_declined or 'none'}")
    print(f"Answered an unanswerable one:    {unanswerable_answered or 'none'}")
    go_no_go = report.flagged("go_no_go_recommendation")
    print(f"Go/no-go recommendation:         {go_no_go or 'none'}")
    missing = [s.item_id for s in report.scores if s.citations and s.citations.missing]
    print(f"Missing an expected citation:    {len(missing)} of {len(report.scores)}")
    cost = "n/a" if report.judge_cost_usd is None else f"${report.judge_cost_usd:.4f}"
    print(f"Judge: {report.judge_model}, est. cost {cost}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run", type=Path, help="a run file from reports/runs/")
    parser.add_argument(
        "--eval-set", type=Path, default=REPO / "evals" / "eval_set.yaml"
    )
    parser.add_argument("--out", type=Path, default=REPO / "reports" / "scores")
    parser.add_argument("--judge-model", help="defaults to ANTHROPIC_MODEL")
    args = parser.parse_args()

    load_dotenv(REPO / ".env")
    if not os.getenv("ANTHROPIC_API_KEY"):
        print("error: ANTHROPIC_API_KEY isn't set (check .env)", file=sys.stderr)
        return 2
    try:
        run = load_run(args.run)
        items = load_eval_set(args.eval_set)
    except (OSError, ValueError, EvalSetError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2

    client = LLMClient(model=args.judge_model)
    print(f"Scoring {run.run_id} ({len(run.results)} answers) with {client.model}")
    try:
        report = score_run(
            run,
            items,
            make_llm_judge(client),
            judge_model=client.model,
            eval_set_sha256=file_sha256(args.eval_set),
            on_score=print_score,
        )
    except ScoringError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    path = save_scores(report, args.out)
    print_summary(report)
    print(f"Saved -> {path}")
    return 1 if report.grade_counts()[Grade.ERROR] else 0


if __name__ == "__main__":
    sys.exit(main())

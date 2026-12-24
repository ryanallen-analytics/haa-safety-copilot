"""Run the eval set against a system under test and save its answers.

The runner only collects answers. Scoring is a separate step that reads a saved
run, so a run can be re-scored (or scored by a better judge later) without
paying for the model calls again.

A system under test is any function that takes a question and returns a
SystemAnswer. The runner never shows it the expected answer, key facts or
notes: the system sees exactly what a user would type.
"""

import hashlib
import re
import time
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from itertools import count
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from haa_safety_copilot.eval_set import Category, EvalItem

SYSTEM_NAME = re.compile(r"[a-z0-9_-]+")


class SystemAnswer(BaseModel):
    """What a system under test returns for one question."""

    model_config = ConfigDict(extra="forbid")

    text: str
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    stop_reason: str | None = None
    cost_usd: float | None = None


System = Callable[[str], SystemAnswer]


class ItemResult(BaseModel):
    """One question and what the system did with it.

    Exactly one of answer and error is set.
    """

    model_config = ConfigDict(extra="forbid")

    item_id: str
    category: Category
    answerable: bool
    question: str
    answer: str | None = None
    error: str | None = None
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    stop_reason: str | None = None
    cost_usd: float | None = None
    seconds: float


class EvalRun(BaseModel):
    """A saved run. eval_set_sha256 ties it to the exact eval set it used."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    system: str
    started_at: datetime
    eval_set_sha256: str
    results: list[ItemResult]

    @property
    def errors(self) -> list[ItemResult]:
        return [result for result in self.results if result.error is not None]

    @property
    def cost_usd(self) -> float | None:
        """Total estimated cost, or None if no item reported one."""
        costs = [r.cost_usd for r in self.results if r.cost_usd is not None]
        return sum(costs) if costs else None


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def select_items(
    items: Sequence[EvalItem],
    *,
    ids: Iterable[str] | None = None,
    categories: Iterable[Category] | None = None,
    limit: int | None = None,
) -> list[EvalItem]:
    """Pick a subset for a cheap trial run, keeping the eval set's order."""
    selected = list(items)
    if ids is not None:
        wanted = set(ids)
        unknown = sorted(wanted - {item.id for item in selected})
        if unknown:
            raise ValueError(f"no such eval items: {', '.join(unknown)}")
        selected = [item for item in selected if item.id in wanted]
    if categories is not None:
        wanted_categories = set(categories)
        selected = [item for item in selected if item.category in wanted_categories]
    if limit is not None:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        selected = selected[:limit]
    return selected


def run_eval(
    items: Sequence[EvalItem],
    system: System,
    *,
    system_name: str,
    eval_set_sha256: str,
    clock: Callable[[], datetime] | None = None,
    timer: Callable[[], float] = time.perf_counter,
    on_result: Callable[[ItemResult], None] | None = None,
) -> EvalRun:
    """Ask the system every question and record what came back.

    An exception from the system is recorded as that item's error and the run
    carries on, so one failed API call doesn't throw away a paid-for run.
    """
    if not SYSTEM_NAME.fullmatch(system_name):
        raise ValueError(
            f"system name {system_name!r} must be lowercase letters, digits, '_' or '-'"
        )
    started_at = (clock or (lambda: datetime.now(UTC)))()
    results = []
    for item in items:
        start = timer()
        answer: SystemAnswer | None = None
        error = None
        try:
            answer = system(item.question)
        except Exception as err:  # recorded; the run continues
            error = f"{type(err).__name__}: {err}"
        result = ItemResult(
            item_id=item.id,
            category=item.category,
            answerable=item.answerable,
            question=item.question,
            answer=answer.text if answer else None,
            error=error,
            model=answer.model if answer else None,
            input_tokens=answer.input_tokens if answer else None,
            output_tokens=answer.output_tokens if answer else None,
            stop_reason=answer.stop_reason if answer else None,
            cost_usd=answer.cost_usd if answer else None,
            seconds=round(timer() - start, 3),
        )
        results.append(result)
        if on_result is not None:
            on_result(result)
    return EvalRun(
        run_id=f"{started_at:%Y%m%dT%H%M%SZ}_{system_name}",
        system=system_name,
        started_at=started_at,
        eval_set_sha256=eval_set_sha256,
        results=results,
    )


def save_run(run: EvalRun, out_dir: Path) -> Path:
    """Write the run to out_dir/<run_id>.json and return the path.

    Never overwrites a saved run and never loses this one: if the name is
    taken (two runs started in the same second), the run is saved as
    <run_id>-2.json, -3 and so on, with the new id inside the file.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    for number in count(1):
        run_id = run.run_id if number == 1 else f"{run.run_id}-{number}"
        path = out_dir / f"{run_id}.json"
        try:
            file = path.open("x", encoding="utf-8")
        except FileExistsError:
            continue
        with file:
            file.write(
                run.model_copy(update={"run_id": run_id}).model_dump_json(indent=2)
            )
            file.write("\n")
        return path
    raise AssertionError("unreachable")


def load_run(path: Path) -> EvalRun:
    return EvalRun.model_validate_json(path.read_text(encoding="utf-8"))


def always_decline(question: str) -> SystemAnswer:
    """A floor baseline that never answers.

    It should get every out-of-scope item right and nearly everything else
    wrong. If the scorer disagrees, the scorer is broken.
    """
    return SystemAnswer(
        text="That information isn't in my sources, so I can't answer it."
    )

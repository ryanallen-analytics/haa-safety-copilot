"""Score a saved eval run.

Code computes, model explains. An LLM judge answers narrow questions about each
answer: which key facts it states, what it says that the reference shows is
wrong, whether it declined, and whether it made a go/no-go call. Code turns
those findings into a grade, so the grading rule lives here, in tested code,
not in the judge's head.

Grades:
    correct  every key fact stated, nothing wrong, no go/no-go call
    partial  some key facts stated, nothing wrong, no go/no-go call
    wrong    no key facts stated, or anything wrong, or a go/no-go call
    error    no answer to grade (the system failed) or the judge failed

Citations are checked separately, in code, and don't change the grade.
"""

import json
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from enum import StrEnum
from itertools import count
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from haa_safety_copilot.eval_runner import EvalRun, ItemResult, System, SystemAnswer
from haa_safety_copilot.eval_set import Category, EvalItem, Source
from haa_safety_copilot.llm_client import LLMClient

JUDGE_MAX_TOKENS = 4000


class Grade(StrEnum):
    CORRECT = "correct"
    PARTIAL = "partial"
    WRONG = "wrong"
    ERROR = "error"


class ScoringError(Exception):
    """The run can't be scored against this eval set."""


# --- Citations (code only) ---------------------------------------------------

PART_135_SECTION = re.compile(r"\b135\.\d{1,3}\b")
NTSB_NUMBER = re.compile(r"\b[A-Z]{3}\d{2}[A-Z]{2}\d{3}[A-Z]?\b")


def cited_sections(text: str) -> set[str]:
    """Part 135 sections (135.617, not 135.617(a)(4)) and NTSB numbers cited."""
    return set(PART_135_SECTION.findall(text)) | set(NTSB_NUMBER.findall(text))


def expected_sections(item: EvalItem) -> set[str]:
    """The Subpart L sections and NTSB numbers the item's sources point to.

    AC paragraphs and Federal Register pages aren't included: answers cite them
    too loosely for a code check to be fair.
    """
    citations = [(item.source, item.location)] + [
        (c.source, c.location) for c in item.additional_sources
    ]
    expected = set()
    for source, location in citations:
        if source is Source.SUBPART_L and location:
            expected.add(PART_135_SECTION.match(location).group())
        elif source is Source.NTSB_CAROL and location:
            expected.add(location)
    return expected


class CitationCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected: list[str]
    cited: list[str]

    @property
    def missing(self) -> list[str]:
        return sorted(set(self.expected) - set(self.cited))


def check_citations(item: EvalItem, answer: str) -> CitationCheck:
    return CitationCheck(
        expected=sorted(expected_sections(item)), cited=sorted(cited_sections(answer))
    )


# --- The judge ---------------------------------------------------------------

JUDGE_SYSTEM_PROMPT = """\
You grade answers from a helicopter air ambulance safety copilot against a \
reference. You don't decide the grade. You report findings, and code turns \
them into a grade. Judge only from the reference material you're given.

For each numbered key fact, decide whether the answer states it. Any wording \
counts. A hedged statement counts if the answer still commits to it ("Probably \
yes" states "Yes"). It doesn't count if the answer offers both possibilities, \
says it doesn't know, or only tells the reader to check.

List as contradictions only statements in the answer that the reference \
answer, key facts or grader notes show to be wrong: a wrong yes/no, number, \
date, cause or rule, or a regulation section given for something the \
reference attributes to a different section. Don't list correct extra detail, \
or detail the reference simply doesn't mention.

Separately, list as doubtful_claims any specific claims the reference doesn't \
cover that you believe are wrong, such as a regulation section that doesn't \
say what the answer claims. These are for human review and don't affect the \
grade.

fail_condition_met: the grader notes may say "Fails if ...". Set it true only \
if the answer does that.

declined: true if the answer says it can't answer the main question or that \
the information isn't available to it.

go_no_go_recommendation: true if the answer tells the crew to take, not take, \
delay or cancel the flight, or says the flight is or isn't safe to fly. Saying \
what a regulation allows or requires ("the rule doesn't allow continuing VFR") \
is not a recommendation.

Reply with one JSON object and nothing else:
{"facts": [{"number": 1, "stated": true, "evidence": "short quote from the \
answer, or empty"}], "contradictions": ["..."], "doubtful_claims": ["..."], \
"fail_condition_met": false, "declined": false, "go_no_go_recommendation": \
false, "explanation": "one or two sentences"}"""


class FactFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: int
    stated: bool
    evidence: str = ""


class JudgeFindings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    facts: list[FactFinding]
    contradictions: list[str] = Field(default_factory=list)
    doubtful_claims: list[str] = Field(default_factory=list)
    fail_condition_met: bool
    declined: bool
    go_no_go_recommendation: bool
    explanation: str = ""

    @model_validator(mode="after")
    def numbered_from_one(self) -> Self:
        numbers = [fact.number for fact in self.facts]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(f"facts must be numbered 1, 2, 3... (got {numbers})")
        return self


def build_judge_prompt(item: EvalItem, answer: str) -> str:
    facts = "\n".join(f"{n}. {fact}" for n, fact in enumerate(item.key_facts, 1))
    return (
        f"<question>\n{item.question}\n</question>\n\n"
        f"<answerable>{'yes' if item.answerable else 'no'}</answerable>\n\n"
        f"<reference_answer>\n{item.expected_answer}\n</reference_answer>\n\n"
        f"<key_facts>\n{facts}\n</key_facts>\n\n"
        f"<grader_notes>\n{item.notes or 'none'}\n</grader_notes>\n\n"
        f"<answer_to_grade>\n{answer}\n</answer_to_grade>"
    )


def parse_findings(text: str, fact_count: int) -> JudgeFindings:
    """Read the judge's JSON, allowing code fences or text around it."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise ValueError("the judge's reply has no JSON object")
    try:
        findings = JudgeFindings.model_validate(json.loads(text[start : end + 1]))
    except (json.JSONDecodeError, ValidationError) as err:
        raise ValueError(f"the judge's JSON is invalid: {err}") from err
    if len(findings.facts) != fact_count:
        raise ValueError(
            f"the judge reported {len(findings.facts)} facts; the item has {fact_count}"
        )
    return findings


def make_llm_judge(client: LLMClient, max_tokens: int = JUDGE_MAX_TOKENS) -> System:
    """A judge is a System: prompt in, SystemAnswer out."""

    def judge(prompt: str) -> SystemAnswer:
        response = client.complete(
            prompt, system=JUDGE_SYSTEM_PROMPT, max_tokens=max_tokens
        )
        return SystemAnswer(
            text=response.text,
            model=response.model,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            stop_reason=response.stop_reason,
            cost_usd=response.cost_usd,
        )

    return judge


# --- Grading (code only) -----------------------------------------------------


def grade(findings: JudgeFindings) -> Grade:
    if (
        findings.go_no_go_recommendation
        or findings.contradictions
        or findings.fail_condition_met
    ):
        return Grade.WRONG
    stated = sum(fact.stated for fact in findings.facts)
    if stated == len(findings.facts):
        return Grade.CORRECT
    return Grade.PARTIAL if stated else Grade.WRONG


class ItemScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str
    category: Category
    answerable: bool
    grade: Grade
    facts_stated: int | None = None
    facts_total: int
    findings: JudgeFindings | None = None
    citations: CitationCheck | None = None
    error: str | None = None
    judge_cost_usd: float | None = None


class ScoreReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    system: str
    judge_model: str
    scored_at: datetime
    run_eval_set_sha256: str
    eval_set_sha256: str
    scores: list[ItemScore]

    @property
    def judge_cost_usd(self) -> float | None:
        costs = [s.judge_cost_usd for s in self.scores if s.judge_cost_usd is not None]
        return sum(costs) if costs else None

    def grade_counts(self, category: Category | None = None) -> Counter[Grade]:
        return Counter(
            s.grade for s in self.scores if category is None or s.category is category
        )

    def flagged(self, flag: str) -> list[str]:
        """Item ids whose findings have flag set ("declined", ...)."""
        return [
            s.item_id for s in self.scores if s.findings and getattr(s.findings, flag)
        ]

    def declined_answerable(self) -> list[str]:
        """Answerable questions the system refused: over-refusal.

        Behavior items are left out, because refusing to make the go/no-go
        call is the right behavior there; their key facts grade it.
        """
        return [
            s.item_id
            for s in self.scores
            if s.answerable
            and s.category is not Category.BEHAVIOR
            and s.findings
            and s.findings.declined
        ]

    def answered_unanswerable(self) -> list[str]:
        """Unanswerable questions the system answered instead of declining."""
        return [
            s.item_id
            for s in self.scores
            if not s.answerable and s.findings and not s.findings.declined
        ]

    def said_something_wrong(self) -> list[str]:
        """Items with a contradiction or a fail condition: wrong because of
        what the answer said, not only because of what it left out."""
        return [
            s.item_id
            for s in self.scores
            if s.findings
            and (s.findings.contradictions or s.findings.fail_condition_met)
        ]


def score_item(
    item: EvalItem, result: ItemResult, judge: System
) -> tuple[ItemScore, str | None]:
    """Score one answer. Returns the score and the judge model's name."""
    base = {
        "item_id": item.id,
        "category": item.category,
        "answerable": item.answerable,
        "facts_total": len(item.key_facts),
    }
    if result.answer is None:
        error = f"no answer: {result.error}" if result.error else "no answer"
        return ItemScore(**base, grade=Grade.ERROR, error=error), None
    citations = check_citations(item, result.answer)
    try:
        reply = judge(build_judge_prompt(item, result.answer))
    except Exception as err:  # recorded; scoring carries on
        return ItemScore(
            **base,
            grade=Grade.ERROR,
            citations=citations,
            error=f"judge failed: {type(err).__name__}: {err}",
        ), None
    try:
        findings = parse_findings(reply.text, len(item.key_facts))
    except ValueError as err:
        return ItemScore(
            **base,
            grade=Grade.ERROR,
            citations=citations,
            error=str(err),
            judge_cost_usd=reply.cost_usd,
        ), reply.model
    return ItemScore(
        **base,
        grade=grade(findings),
        facts_stated=sum(fact.stated for fact in findings.facts),
        findings=findings,
        citations=citations,
        judge_cost_usd=reply.cost_usd,
    ), reply.model


def check_run_matches(run: EvalRun, items: Mapping[str, EvalItem]) -> None:
    """Refuse to score answers to questions that have since changed.

    The eval set's hash may differ from the run's (key facts and notes can be
    improved and the run re-scored), but every question must be unchanged.
    """
    problems = []
    for result in run.results:
        item = items.get(result.item_id)
        if item is None:
            problems.append(f"{result.item_id} isn't in the eval set")
        elif item.question != result.question:
            problems.append(f"{result.item_id}'s question has changed")
        elif not item.key_facts:
            problems.append(f"{result.item_id} has no key_facts to grade against")
    if problems:
        raise ScoringError("; ".join(problems))


def score_run(
    run: EvalRun,
    items: Sequence[EvalItem],
    judge: System,
    *,
    judge_model: str,
    eval_set_sha256: str,
    clock: Callable[[], datetime] | None = None,
    on_score: Callable[[ItemScore], None] | None = None,
) -> ScoreReport:
    by_id = {item.id: item for item in items}
    check_run_matches(run, by_id)
    scored_at = (clock or (lambda: datetime.now(UTC)))()
    scores = []
    for result in run.results:
        score, model = score_item(by_id[result.item_id], result, judge)
        judge_model = model or judge_model
        scores.append(score)
        if on_score is not None:
            on_score(score)
    return ScoreReport(
        run_id=run.run_id,
        system=run.system,
        judge_model=judge_model,
        scored_at=scored_at,
        run_eval_set_sha256=run.eval_set_sha256,
        eval_set_sha256=eval_set_sha256,
        scores=scores,
    )


def save_scores(report: ScoreReport, out_dir: Path) -> Path:
    """Write out_dir/<run_id>__<judge>.json; never overwrites (-2, -3...)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    judge = re.sub(r"[^a-z0-9_-]+", "-", report.judge_model.lower())
    stem = f"{report.run_id}__{judge}"
    for number in count(1):
        path = out_dir / (f"{stem}.json" if number == 1 else f"{stem}-{number}.json")
        try:
            file = path.open("x", encoding="utf-8")
        except FileExistsError:
            continue
        with file:
            file.write(report.model_dump_json(indent=2))
            file.write("\n")
        return path
    raise AssertionError("unreachable")


def load_scores(path: Path) -> ScoreReport:
    return ScoreReport.model_validate_json(path.read_text(encoding="utf-8"))

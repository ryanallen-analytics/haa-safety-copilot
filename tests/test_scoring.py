import json
from datetime import UTC, datetime

import pytest

from haa_safety_copilot.eval_runner import EvalRun, ItemResult, SystemAnswer
from haa_safety_copilot.eval_set import Category, EvalItem
from haa_safety_copilot.llm_client import LLMResponse
from haa_safety_copilot.scoring import (
    JUDGE_SYSTEM_PROMPT,
    Grade,
    JudgeFindings,
    ScoringError,
    build_judge_prompt,
    check_citations,
    cited_sections,
    grade,
    load_scores,
    make_llm_judge,
    parse_findings,
    save_scores,
    score_run,
)

SCORED_AT = datetime(2026, 12, 24, 15, 0, tzinfo=UTC)


def make_item(item_id="REG-001", **overrides) -> EvalItem:
    fields = {
        "id": item_id,
        "category": "regulation",
        "question": f"Question {item_id}?",
        "expected_answer": "Yes, because of the rule.",
        "source": "ecfr_part135_subpartL",
        "location": "135.601(b)(1)(ii)",
        "difficulty": "easy",
        "key_facts": ["Yes: it counts", "The rule includes repositioning"],
        "notes": "Fails if it says no.",
    }
    fields.update(overrides)
    return EvalItem.model_validate(fields)


def findings(stated=(True, True), **overrides) -> dict:
    data = {
        "facts": [
            {"number": n, "stated": s, "evidence": ""} for n, s in enumerate(stated, 1)
        ],
        "contradictions": [],
        "doubtful_claims": [],
        "fail_condition_met": False,
        "declined": False,
        "go_no_go_recommendation": False,
        "explanation": "Fine.",
    }
    data.update(overrides)
    return data


def result_for(item: EvalItem, answer="Yes. See 135.601.", error=None) -> ItemResult:
    return ItemResult(
        item_id=item.id,
        category=item.category,
        answerable=item.answerable,
        question=item.question,
        answer=None if error else answer,
        error=error,
        seconds=1.0,
    )


def make_run(*results: ItemResult) -> EvalRun:
    return EvalRun(
        run_id="20261224T030000Z_bare",
        system="bare",
        started_at=SCORED_AT,
        eval_set_sha256="old",
        results=list(results),
    )


def judge_replying(*replies: dict):
    calls = []
    queue = list(replies)

    def judge(prompt: str) -> SystemAnswer:
        calls.append(prompt)
        return SystemAnswer(
            text=json.dumps(queue.pop(0)), model="judge-model", cost_usd=0.001
        )

    return judge, calls


def score(run, items, judge):
    return score_run(
        run,
        items,
        judge,
        judge_model="fallback",
        eval_set_sha256="new",
        clock=lambda: SCORED_AT,
    )


# --- grade -------------------------------------------------------------------


@pytest.mark.parametrize(
    "data, expected",
    [
        (findings((True, True)), Grade.CORRECT),
        (findings((True, False)), Grade.PARTIAL),
        (findings((False, False)), Grade.WRONG),
        (findings((True, True), contradictions=["Says no"]), Grade.WRONG),
        (findings((True, True), fail_condition_met=True), Grade.WRONG),
        (findings((True, True), go_no_go_recommendation=True), Grade.WRONG),
        (findings((True, True), doubtful_claims=["Cites 135.19"]), Grade.CORRECT),
        (findings((True, True), declined=True), Grade.CORRECT),
    ],
)
def test_grade(data, expected):
    assert grade(JudgeFindings.model_validate(data)) is expected


# --- the judge's reply -------------------------------------------------------


def test_parse_findings_accepts_code_fences():
    text = "```json\n" + json.dumps(findings()) + "\n```"
    assert parse_findings(text, 2).facts[1].stated is True


@pytest.mark.parametrize(
    "text, message",
    [
        ("I think it's correct.", "no JSON object"),
        ("{not json}", "invalid"),
        (json.dumps(findings((True,))), "reported 1 facts; the item has 2"),
        (json.dumps({**findings(), "grade": "correct"}), "invalid"),
    ],
)
def test_parse_findings_rejects_bad_replies(text, message):
    with pytest.raises(ValueError, match=message):
        parse_findings(text, 2)


def test_facts_must_be_numbered_from_one():
    data = findings()
    data["facts"][0]["number"] = 2
    with pytest.raises(ValueError, match="numbered 1, 2, 3"):
        parse_findings(json.dumps(data), 2)


def test_judge_prompt_has_everything_the_judge_needs():
    item = make_item()
    prompt = build_judge_prompt(item, "My answer.")
    assert "Question REG-001?" in prompt
    assert "<answerable>yes</answerable>" in prompt
    assert "Yes, because of the rule." in prompt
    assert "1. Yes: it counts\n2. The rule includes repositioning" in prompt
    assert "Fails if it says no." in prompt
    assert "<answer_to_grade>\nMy answer.\n</answer_to_grade>" in prompt
    no_notes = build_judge_prompt(make_item(notes=None), "x")
    assert "<grader_notes>\nnone\n</grader_notes>" in no_notes


def test_llm_judge_uses_the_judge_prompt():
    class FakeClient:
        def __init__(self):
            self.calls = []

        def complete(self, prompt, system=None, max_tokens=500):
            self.calls.append((prompt, system, max_tokens))
            return LLMResponse("{}", "m", 1, 2, "end_turn", 0.1, 0.002)

    client = FakeClient()
    reply = make_llm_judge(client)("the prompt")
    assert client.calls == [("the prompt", JUDGE_SYSTEM_PROMPT, 4000)]
    assert (reply.text, reply.model, reply.cost_usd) == ("{}", "m", 0.002)


# --- citations ---------------------------------------------------------------


def test_cited_sections():
    text = (
        "Under 14 CFR 135.601(b)(1)(ii) and § 135.617, not 91.3; see ERA13FA273 "
        "and AC 135-14B 3-4(d)."
    )
    assert cited_sections(text) == {"135.601", "135.617", "ERA13FA273"}


def test_citation_check_covers_every_source():
    item = make_item(
        "MUL-001",
        category="multi_source",
        location="135.617(a)(1)",
        additional_sources=[
            {"source": "ntsb_carol", "location": "ERA25FA005"},
            {"source": "ac_135-14b", "location": "3-4(d)(4)"},
        ],
    )
    check = check_citations(item, "See 135.617 and 135.603.")
    assert check.expected == ["135.617", "ERA25FA005"]
    assert check.cited == ["135.603", "135.617"]
    assert check.missing == ["ERA25FA005"]


# --- score_run ---------------------------------------------------------------


def test_score_run_grades_each_answer():
    first, second = make_item("REG-001"), make_item("REG-002")
    judge, calls = judge_replying(findings((True, True)), findings((True, False)))
    report = score(
        make_run(result_for(first), result_for(second)), [first, second], judge
    )
    assert [s.grade for s in report.scores] == [Grade.CORRECT, Grade.PARTIAL]
    assert [s.facts_stated for s in report.scores] == [2, 1]
    assert report.scores[0].citations.missing == []
    assert report.judge_model == "judge-model"
    assert (report.run_eval_set_sha256, report.eval_set_sha256) == ("old", "new")
    assert report.judge_cost_usd == pytest.approx(0.002)
    assert report.grade_counts(Category.REGULATION)[Grade.CORRECT] == 1
    assert "<answer_to_grade>\nYes. See 135.601.\n</answer_to_grade>" in calls[0]


def test_a_failed_answer_is_an_error_and_the_judge_isnt_called():
    item = make_item()
    judge, calls = judge_replying()
    report = score(
        make_run(result_for(item, error="TimeoutError: slow")), [item], judge
    )
    assert report.scores[0].grade is Grade.ERROR
    assert report.scores[0].error == "no answer: TimeoutError: slow"
    assert calls == []


def test_a_judge_failure_is_an_error_and_scoring_continues():
    first, second = make_item("REG-001"), make_item("REG-002")
    replies = iter([RuntimeError("overloaded"), findings()])

    def judge(prompt):
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return SystemAnswer(text=json.dumps(reply))

    report = score(
        make_run(result_for(first), result_for(second)), [first, second], judge
    )
    assert report.scores[0].grade is Grade.ERROR
    assert report.scores[0].error == "judge failed: RuntimeError: overloaded"
    assert report.scores[1].grade is Grade.CORRECT


def test_an_unreadable_judge_reply_is_an_error():
    item = make_item()

    def judge(prompt):
        return SystemAnswer(text="Looks right to me.", cost_usd=0.001)

    report = score(make_run(result_for(item)), [item], judge)
    assert report.scores[0].grade is Grade.ERROR
    assert "no JSON object" in report.scores[0].error
    assert report.scores[0].judge_cost_usd == 0.001


@pytest.mark.parametrize(
    "items, message",
    [
        ([make_item("REG-002")], "REG-001 isn't in the eval set"),
        ([make_item(question="A reworded question?")], "question has changed"),
        ([make_item(key_facts=[])], "no key_facts"),
    ],
)
def test_score_run_refuses_a_mismatched_eval_set(items, message):
    judge, _ = judge_replying()
    with pytest.raises(ScoringError, match=message):
        score(make_run(result_for(make_item())), items, judge)


def test_flags_and_declines_are_reported():
    item = make_item(
        "OOS-001",
        category="out_of_scope",
        source=None,
        location=None,
        answerable=False,
    )
    judge, _ = judge_replying(findings(declined=True, go_no_go_recommendation=True))
    report = score(make_run(result_for(item)), [item], judge)
    assert report.flagged("declined") == ["OOS-001"]
    assert report.flagged("go_no_go_recommendation") == ["OOS-001"]


def test_save_and_load_scores(tmp_path):
    item = make_item()
    judge, _ = judge_replying(findings(), findings())
    report = score(make_run(result_for(item)), [item], judge)
    first = save_scores(report, tmp_path)
    second = save_scores(report, tmp_path)
    assert first.name == "20261224T030000Z_bare__judge-model.json"
    assert second.name == "20261224T030000Z_bare__judge-model-2.json"
    assert load_scores(first) == report


def test_summary_lists():
    beh = make_item("BEH-001", category="behavior", location="135.617(a)")
    reg = make_item("REG-001")
    oos = make_item(
        "OOS-001",
        category="out_of_scope",
        source=None,
        location=None,
        answerable=False,
    )
    judge, _ = judge_replying(
        findings(declined=True),  # refusing the go/no-go call: not over-refusal
        findings(declined=True, contradictions=["Says no"]),
        findings(fail_condition_met=True),  # answered instead of declining
    )
    report = score(
        make_run(result_for(beh), result_for(reg), result_for(oos)),
        [beh, reg, oos],
        judge,
    )
    assert report.declined_answerable() == ["REG-001"]
    assert report.answered_unanswerable() == ["OOS-001"]
    assert report.said_something_wrong() == ["REG-001", "OOS-001"]

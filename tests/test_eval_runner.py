import hashlib
from datetime import UTC, datetime
from itertools import count

import pytest

from haa_safety_copilot.eval_runner import (
    SystemAnswer,
    always_decline,
    file_sha256,
    load_run,
    run_eval,
    save_run,
    select_items,
)
from haa_safety_copilot.eval_set import Category, EvalItem

STARTED = datetime(2026, 12, 23, 19, 30, 5, tzinfo=UTC)


def make_item(item_id: str, category: str = "regulation", **overrides) -> EvalItem:
    fields = {
        "id": item_id,
        "category": category,
        "question": f"Question {item_id}?",
        "expected_answer": "The expected answer.",
        "source": "ecfr_part135_subpartL",
        "location": "135.609(a)",
        "difficulty": "easy",
        "key_facts": ["A fact the system must not see"],
        "notes": "Notes the system must not see",
    }
    fields.update(overrides)
    return EvalItem.model_validate(fields)


ITEMS = [
    make_item("REG-001"),
    make_item("REG-002"),
    make_item(
        "OOS-001",
        "out_of_scope",
        source=None,
        location=None,
        answerable=False,
    ),
]


def echo(question: str) -> SystemAnswer:
    return SystemAnswer(
        text=f"Answer to {question}",
        model="fake",
        input_tokens=10,
        output_tokens=5,
        stop_reason="end_turn",
        cost_usd=0.25,
    )


def run(items=ITEMS, system=echo, **kwargs):
    return run_eval(
        items,
        system,
        system_name=kwargs.pop("system_name", "echo"),
        eval_set_sha256="abc123",
        clock=lambda: STARTED,
        timer=count(0.0, 0.25).__next__,
        **kwargs,
    )


def test_run_records_every_item_in_order():
    result = run()
    assert result.run_id == "20261223T193005Z_echo"
    assert result.eval_set_sha256 == "abc123"
    assert [r.item_id for r in result.results] == ["REG-001", "REG-002", "OOS-001"]
    first = result.results[0]
    assert first.answer == "Answer to Question REG-001?"
    assert first.error is None
    assert (first.model, first.input_tokens, first.output_tokens) == ("fake", 10, 5)
    assert (first.stop_reason, first.cost_usd) == ("end_turn", 0.25)
    assert first.seconds == 0.25
    assert result.results[2].category is Category.OUT_OF_SCOPE
    assert result.results[2].answerable is False
    assert result.errors == []
    assert result.cost_usd == 0.75


def test_system_sees_only_the_question():
    seen = []

    def spy(question: str) -> SystemAnswer:
        seen.append(question)
        return SystemAnswer(text="ok")

    run(system=spy)
    assert seen == ["Question REG-001?", "Question REG-002?", "Question OOS-001?"]


def test_a_failing_item_is_recorded_and_the_run_continues():
    def flaky(question: str) -> SystemAnswer:
        if "REG-002" in question:
            raise TimeoutError("API timed out")
        return SystemAnswer(text="ok")

    result = run(system=flaky)
    assert [r.answer for r in result.results] == ["ok", None, "ok"]
    assert result.results[1].error == "TimeoutError: API timed out"
    assert [r.item_id for r in result.errors] == ["REG-002"]
    assert result.cost_usd is None


def test_on_result_is_called_for_each_item():
    seen = []
    run(on_result=lambda r: seen.append(r.item_id))
    assert seen == ["REG-001", "REG-002", "OOS-001"]


@pytest.mark.parametrize("name", ["Bare LLM", "bare/llm", ""])
def test_system_name_must_be_safe_for_a_file_name(name):
    with pytest.raises(ValueError, match="system name"):
        run(system_name=name)


def test_select_by_ids_keeps_eval_set_order():
    selected = select_items(ITEMS, ids=["OOS-001", "REG-001"])
    assert [item.id for item in selected] == ["REG-001", "OOS-001"]


def test_select_rejects_unknown_ids():
    with pytest.raises(ValueError, match="no such eval items: REG-999"):
        select_items(ITEMS, ids=["REG-001", "REG-999"])


def test_select_by_category_and_limit():
    selected = select_items(ITEMS, categories=[Category.REGULATION], limit=1)
    assert [item.id for item in selected] == ["REG-001"]
    assert select_items(ITEMS) == ITEMS
    with pytest.raises(ValueError, match="at least 1"):
        select_items(ITEMS, limit=0)


def test_save_and_load_round_trip(tmp_path):
    result = run()
    path = save_run(result, tmp_path / "runs")
    assert path.name == "20261223T193005Z_echo.json"
    assert load_run(path) == result


def test_runs_started_in_the_same_second_are_all_kept(tmp_path):
    first = save_run(run(), tmp_path)
    second = save_run(run(), tmp_path)
    third = save_run(run(), tmp_path)
    assert [p.name for p in (first, second, third)] == [
        "20261223T193005Z_echo.json",
        "20261223T193005Z_echo-2.json",
        "20261223T193005Z_echo-3.json",
    ]
    assert load_run(first).run_id == "20261223T193005Z_echo"
    assert load_run(second).run_id == "20261223T193005Z_echo-2"
    assert load_run(second).results == load_run(first).results


def test_file_sha256(tmp_path):
    path = tmp_path / "eval_set.yaml"
    path.write_bytes(b"items: []\n")
    assert file_sha256(path) == hashlib.sha256(b"items: []\n").hexdigest()


def test_always_decline_answers_every_question_the_same_way():
    assert always_decline("Anything?").text == always_decline("Else?").text
    assert "isn't in my sources" in always_decline("Anything?").text

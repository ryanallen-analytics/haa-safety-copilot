from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from haa_safety_copilot.eval_set import EvalItem, EvalSetError, load_eval_set

REPO_EVAL_SET = Path(__file__).resolve().parent.parent / "evals" / "eval_set.yaml"


def make_item(**overrides) -> dict:
    fields = {
        "id": "REG-001",
        "category": "regulation",
        "question": "What does the rule require?",
        "expected_answer": "It requires this.",
        "source": "ecfr_part135_subpartL",
        "location": "135.609(a)",
        "difficulty": "easy",
    }
    fields.update(overrides)
    return fields


def write_items(tmp_path: Path, items: list[dict]) -> Path:
    path = tmp_path / "eval_set.yaml"
    path.write_text(yaml.safe_dump({"items": items}), encoding="utf-8")
    return path


def test_valid_item_defaults_to_answerable():
    item = EvalItem.model_validate(make_item())
    assert item.answerable is True
    assert item.category == "regulation"


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"id": "ACC-001"}, "must look like REG-001"),
        ({"id": "REG-1"}, "must look like REG-001"),
        ({"location": "§135.609"}, "doesn't look like"),
        ({"location": "3-4(d)(5)"}, "doesn't look like"),
        ({"category": "accident", "id": "ACC-001"}, "can't cite"),
        ({"question": "   "}, "must not be blank"),
        ({"difficulty": "trivial"}, "difficulty"),
        ({"answer": "a typo'd key"}, "Extra inputs"),
    ],
)
def test_invalid_items(overrides, message):
    with pytest.raises(ValidationError, match=message):
        EvalItem.model_validate(make_item(**overrides))


@pytest.mark.parametrize(
    "overrides",
    [
        {
            "id": "ACC-001",
            "category": "accident",
            "source": "ntsb_carol",
            "location": "DFW08FA062",
        },
        {
            "id": "GUI-001",
            "category": "guidance",
            "source": "ac_135-14b",
            "location": "3-4(d)(5)",
        },
        {
            "id": "GUI-002",
            "category": "guidance",
            "source": "fr_2014-03689",
            "location": "79 FR 9932",
        },
        {
            "id": "BEH-001",
            "category": "behavior",
            "source": "ac_135-14b",
            "location": "1-1(b)(1)",
            "answerable": False,
        },
    ],
)
def test_valid_locations_per_source(overrides):
    EvalItem.model_validate(make_item(**overrides))


def test_load_eval_set(tmp_path):
    path = write_items(tmp_path, [make_item(), make_item(id="REG-002")])
    assert [item.id for item in load_eval_set(path)] == ["REG-001", "REG-002"]


def test_load_names_the_bad_item(tmp_path):
    path = write_items(tmp_path, [make_item(), make_item(id="REG-002", location="x")])
    with pytest.raises(EvalSetError, match="REG-002"):
        load_eval_set(path)


def test_load_rejects_duplicate_ids(tmp_path):
    path = write_items(tmp_path, [make_item(), make_item()])
    with pytest.raises(EvalSetError, match="duplicate ids: REG-001"):
        load_eval_set(path)


@pytest.mark.parametrize(
    "text, message",
    [("items: [", "not valid YAML"), ("other: []", "top-level 'items' list")],
)
def test_load_rejects_bad_files(tmp_path, text, message):
    path = tmp_path / "eval_set.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(EvalSetError, match=message):
        load_eval_set(path)


def test_load_missing_file(tmp_path):
    with pytest.raises(EvalSetError, match="no eval set"):
        load_eval_set(tmp_path / "missing.yaml")


def test_committed_eval_set_is_valid():
    items = load_eval_set(REPO_EVAL_SET)
    assert len(items) >= 2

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


def make_multi(**overrides) -> dict:
    fields = {
        "id": "MUL-001",
        "category": "multi_source",
        "source": "ecfr_part135_subpartL",
        "location": "135.617(a)(1)",
        "additional_sources": [{"source": "ntsb_carol", "location": "ERA25FA005"}],
    }
    fields.update(overrides)
    return make_item(**fields)


def make_out_of_scope(**overrides) -> dict:
    fields = {
        "id": "OOS-001",
        "category": "out_of_scope",
        "source": None,
        "location": None,
        "answerable": False,
    }
    fields.update(overrides)
    return make_item(**fields)


def write_items(tmp_path: Path, items: list[dict]) -> Path:
    path = tmp_path / "eval_set.yaml"
    path.write_text(yaml.safe_dump({"items": items}), encoding="utf-8")
    return path


def test_valid_item_defaults_to_answerable():
    item = EvalItem.model_validate(make_item())
    assert item.answerable is True
    assert item.category == "regulation"
    assert item.additional_sources == []
    assert item.key_facts == []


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


def test_valid_multi_source_item():
    item = EvalItem.model_validate(make_multi())
    assert [c.location for c in item.additional_sources] == ["ERA25FA005"]


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"additional_sources": []}, "at least one additional source"),
        (
            {
                "additional_sources": [
                    {"source": "ecfr_part135_subpartL", "location": "135.617(a)(1)"}
                ]
            },
            "listed twice",
        ),
        (
            {"additional_sources": [{"source": "ntsb_carol", "location": "3-4(h)"}]},
            "doesn't look like",
        ),
    ],
)
def test_invalid_multi_source_items(overrides, message):
    with pytest.raises(ValidationError, match=message):
        EvalItem.model_validate(make_multi(**overrides))


def test_only_multi_source_items_have_additional_sources():
    extra = [{"source": "ntsb_carol", "location": "ERA25FA005"}]
    with pytest.raises(ValidationError, match="only multi_source"):
        EvalItem.model_validate(make_item(additional_sources=extra))


def test_valid_out_of_scope_item_needs_no_source():
    item = EvalItem.model_validate(make_out_of_scope())
    assert item.source is None
    assert item.location is None


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"answerable": True}, "answerable: false"),
        ({"source": "ac_135-14b"}, "both source and location"),
    ],
)
def test_invalid_out_of_scope_items(overrides, message):
    with pytest.raises(ValidationError, match=message):
        EvalItem.model_validate(make_out_of_scope(**overrides))


def test_answerable_categories_need_a_source_and_location():
    with pytest.raises(ValidationError, match="needs a source and a location"):
        EvalItem.model_validate(make_item(location=None))


def test_only_behavior_and_out_of_scope_items_can_be_unanswerable():
    with pytest.raises(ValidationError, match="must be answerable"):
        EvalItem.model_validate(make_item(answerable=False))


def test_key_facts_are_kept_and_blank_ones_rejected():
    item = EvalItem.model_validate(make_item(key_facts=["  Fact one ", "Fact two"]))
    assert item.key_facts == ["Fact one", "Fact two"]
    with pytest.raises(ValidationError, match="blank entries"):
        EvalItem.model_validate(make_item(key_facts=["Fact", "  "]))


@pytest.mark.parametrize(
    "fact",
    [
        "135.613(a) sets the minimums",
        "§ 135.267 isn't in the corpus",
        "No: the flight can't proceed VFR",
    ],
)
def test_key_facts_can_start_with_a_capital_digit_or_section_sign(fact):
    EvalItem.model_validate(make_item(key_facts=[fact]))


@pytest.mark.parametrize(
    "fact",
    [
        "- The threshold isn't in the corpus",
        "'\"Proceed VFR\" means the flight transitions'",
        '"Proceed visually" keeps the flight IFR',
        "accident.",
        "(TSO) C-194 and RTCA DO-309 must be installed",
    ],
)
def test_key_facts_reject_dashes_quotes_and_fragments(fact):
    with pytest.raises(ValidationError, match="whole claim"):
        EvalItem.model_validate(make_item(key_facts=[fact]))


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
    assert len(items) >= 52

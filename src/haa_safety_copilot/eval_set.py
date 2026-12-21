"""Eval set schema and loader.

Each item is a question, the answer we expect, and the exact place in a source
document that supports it.
"""

import re
from collections import Counter
from enum import StrEnum
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    ValidationError,
    field_validator,
    model_validator,
)


class Category(StrEnum):
    REGULATION = "regulation"  # 14 CFR part 135 subpart L
    GUIDANCE = "guidance"  # FAA advisory circulars and the 2014 final rule
    ACCIDENT = "accident"  # NTSB investigations
    BEHAVIOR = "behavior"  # how the copilot must act (no go/no-go call, etc.)


class Source(StrEnum):
    SUBPART_L = "ecfr_part135_subpartL"
    AC_135_14B = "ac_135-14b"
    AC_120_96A = "ac_120-96a"
    HAA_FINAL_RULE = "fr_2014-03689"
    NTSB_CAROL = "ntsb_carol"


ID_PREFIXES = {
    Category.REGULATION: "REG",
    Category.GUIDANCE: "GUI",
    Category.ACCIDENT: "ACC",
    Category.BEHAVIOR: "BEH",
}
ALLOWED_SOURCES = {
    Category.REGULATION: {Source.SUBPART_L},
    Category.GUIDANCE: {Source.AC_135_14B, Source.AC_120_96A, Source.HAA_FINAL_RULE},
    Category.ACCIDENT: {Source.NTSB_CAROL},
    Category.BEHAVIOR: set(Source),
}
# (pattern, example) per source. AC 120-96A's pattern stays loose until a
# question uses it and its paragraph numbering has been checked.
LOCATION_FORMATS = {
    Source.SUBPART_L: (r"135\.6\d\d(\([a-z0-9]+\))*", "135.609(a)(1)"),
    Source.AC_135_14B: (r"[1-8A-C]-\d{1,2}(\([a-z0-9]+\))*", "3-4(d)(5)"),
    Source.AC_120_96A: (r"[0-9A-Z][0-9A-Za-z.()-]*", "as printed"),
    Source.HAA_FINAL_RULE: (r"79 FR \d{4,5}", "79 FR 9932"),
    Source.NTSB_CAROL: (r"[A-Z]{3}\d{2}[A-Z]{2}\d{3}[A-Z]?", "DFW08FA062"),
}


class EvalSetError(Exception):
    """The eval set file is missing, malformed, or has an invalid item."""


class EvalItem(BaseModel):
    """One eval question.

    For an unanswerable item, expected_answer describes the right behavior
    (say the information isn't available) rather than a fact.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    category: Category
    question: str
    expected_answer: str
    source: Source
    location: str
    answerable: bool = True
    difficulty: Literal["easy", "medium", "hard"]
    notes: str | None = None

    @field_validator("id", "question", "expected_answer", "location")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value

    @model_validator(mode="after")
    def check_consistency(self) -> Self:
        prefix = ID_PREFIXES[self.category]
        if not re.fullmatch(rf"{prefix}-\d{{3}}", self.id):
            raise ValueError(
                f"id {self.id!r} must look like {prefix}-001 for a "
                f"{self.category} question"
            )
        if self.source not in ALLOWED_SOURCES[self.category]:
            raise ValueError(f"a {self.category} question can't cite {self.source}")
        pattern, example = LOCATION_FORMATS[self.source]
        if not re.fullmatch(pattern, self.location):
            raise ValueError(
                f"location {self.location!r} doesn't look like a {self.source} "
                f"location (e.g. {example})"
            )
        return self


def load_eval_set(path: Path) -> list[EvalItem]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError as err:
        raise EvalSetError(f"no eval set at {path}") from err
    except yaml.YAMLError as err:
        raise EvalSetError(f"{path} is not valid YAML: {err}") from err
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise EvalSetError(f"{path} needs a top-level 'items' list")

    items = []
    for number, raw in enumerate(data["items"], start=1):
        label = f"item {number}"
        if isinstance(raw, dict) and raw.get("id"):
            label = str(raw["id"])
        try:
            items.append(EvalItem.model_validate(raw))
        except ValidationError as err:
            raise EvalSetError(f"{label}: {err}") from err

    counts = Counter(item.id for item in items)
    duplicates = sorted(item_id for item_id, count in counts.items() if count > 1)
    if duplicates:
        raise EvalSetError(f"duplicate ids: {', '.join(duplicates)}")
    return items

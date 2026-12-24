"""Eval set schema and loader.

Each item is a question, the answer we expect, and the exact place (or places)
in the source documents that support it.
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
    Field,
    ValidationError,
    field_validator,
    model_validator,
)


class Category(StrEnum):
    REGULATION = "regulation"  # 14 CFR part 135 subpart L
    GUIDANCE = "guidance"  # FAA advisory circulars and the 2014 final rule
    ACCIDENT = "accident"  # NTSB investigations
    BEHAVIOR = "behavior"  # how the copilot must act (no go/no-go call, etc.)
    MULTI_SOURCE = "multi_source"  # needs two or more sources together
    OUT_OF_SCOPE = "out_of_scope"  # the corpus can't answer; right response: not found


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
    Category.MULTI_SOURCE: "MUL",
    Category.OUT_OF_SCOPE: "OOS",
}
ALLOWED_SOURCES = {
    Category.REGULATION: {Source.SUBPART_L},
    Category.GUIDANCE: {Source.AC_135_14B, Source.AC_120_96A, Source.HAA_FINAL_RULE},
    Category.ACCIDENT: {Source.NTSB_CAROL},
    Category.BEHAVIOR: set(Source),
    Category.MULTI_SOURCE: set(Source),
    Category.OUT_OF_SCOPE: set(Source),
}
UNANSWERABLE_ALLOWED = {Category.BEHAVIOR, Category.OUT_OF_SCOPE}
# (pattern, example) per source. AC 120-96A's pattern stays loose until a
# question uses it and its paragraph numbering has been checked.
LOCATION_FORMATS = {
    Source.SUBPART_L: (r"135\.6\d\d(\([a-z0-9]+\))*", "135.609(a)(1)"),
    Source.AC_135_14B: (r"[1-8A-C]-\d{1,2}(\([a-z0-9]+\))*", "3-4(d)(5)"),
    Source.AC_120_96A: (r"[0-9A-Z][0-9A-Za-z.()-]*", "as printed"),
    Source.HAA_FINAL_RULE: (r"79 FR \d{4,5}", "79 FR 9932"),
    Source.NTSB_CAROL: (r"[A-Z]{3}\d{2}[A-Z]{2}\d{3}[A-Z]?", "DFW08FA062"),
}
# A key fact is a whole claim. One that starts with a list dash, a quote mark,
# a bracket or a lowercase word is almost always a pasting mistake or a
# fragment of a sentence that was split across lines.
FACT_START = re.compile(r"[A-Z0-9§]")


class EvalSetError(Exception):
    """The eval set file is missing, malformed, or has an invalid item."""


def check_location(source: Source, location: str) -> None:
    pattern, example = LOCATION_FORMATS[source]
    if not re.fullmatch(pattern, location):
        raise ValueError(
            f"location {location!r} doesn't look like a {source} location "
            f"(e.g. {example})"
        )


def _not_blank(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be blank")
    return value


class Citation(BaseModel):
    """One place in one source document."""

    model_config = ConfigDict(extra="forbid")

    source: Source
    location: str

    @field_validator("location")
    @classmethod
    def location_not_blank(cls, value: str) -> str:
        return _not_blank(value)

    @model_validator(mode="after")
    def location_matches_source(self) -> Self:
        check_location(self.source, self.location)
        return self


class EvalItem(BaseModel):
    """One eval question.

    expected_answer is what a correct answer must contain; key_facts is the
    same content as a checklist, one claim per entry; notes are true but
    optional. For an unanswerable item, expected_answer describes the right
    behavior (say the information isn't available) rather than a fact.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    category: Category
    question: str
    expected_answer: str
    source: Source | None = None
    location: str | None = None
    additional_sources: list[Citation] = Field(default_factory=list)
    answerable: bool = True
    difficulty: Literal["easy", "medium", "hard"]
    key_facts: list[str] = Field(default_factory=list)
    notes: str | None = None

    @field_validator("id", "question", "expected_answer")
    @classmethod
    def not_blank(cls, value: str) -> str:
        return _not_blank(value)

    @field_validator("location")
    @classmethod
    def location_not_blank(cls, value: str | None) -> str | None:
        return None if value is None else _not_blank(value)

    @field_validator("key_facts")
    @classmethod
    def facts_are_whole_claims(cls, facts: list[str]) -> list[str]:
        cleaned = [fact.strip() for fact in facts]
        if any(not fact for fact in cleaned):
            raise ValueError("key_facts must not contain blank entries")
        for fact in cleaned:
            if not FACT_START.match(fact):
                raise ValueError(
                    f"key_facts entry {fact!r} should be a whole claim starting "
                    "with a capital letter, digit or §, not a list dash, quote "
                    "mark or sentence fragment"
                )
        return cleaned

    @model_validator(mode="after")
    def check_consistency(self) -> Self:
        prefix = ID_PREFIXES[self.category]
        if not re.fullmatch(rf"{prefix}-\d{{3}}", self.id):
            raise ValueError(
                f"id {self.id!r} must look like {prefix}-001 for a "
                f"{self.category} question"
            )

        if self.category is Category.OUT_OF_SCOPE:
            if self.answerable:
                raise ValueError("an out_of_scope question must have answerable: false")
            if (self.source is None) != (self.location is None):
                raise ValueError("give both source and location, or neither")
        else:
            if self.source is None or self.location is None:
                raise ValueError(
                    f"a {self.category} question needs a source and a location"
                )
            if not self.answerable and self.category not in UNANSWERABLE_ALLOWED:
                raise ValueError(
                    f"a {self.category} question must be answerable; use "
                    "out_of_scope for questions the corpus can't answer"
                )

        if self.source is not None and self.location is not None:
            if self.source not in ALLOWED_SOURCES[self.category]:
                raise ValueError(f"a {self.category} question can't cite {self.source}")
            check_location(self.source, self.location)

        if self.category is Category.MULTI_SOURCE:
            if not self.additional_sources:
                raise ValueError(
                    "a multi_source question needs at least one additional source"
                )
            citations = [(self.source, self.location)] + [
                (c.source, c.location) for c in self.additional_sources
            ]
            if len(set(citations)) != len(citations):
                raise ValueError("the same source and location is listed twice")
        elif self.additional_sources:
            raise ValueError("only multi_source questions can have additional_sources")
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

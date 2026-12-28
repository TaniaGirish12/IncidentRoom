"""Typed input and output of each agent. Anything that does not fit is refused."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .knowledge import CATEGORIES

Category = Literal[tuple(CATEGORIES)]  # type: ignore[valid-type]
Confidence = Literal["low", "medium", "high"]
Verdict = Literal["plausible", "needs_evidence", "rejected"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Line(Strict):
    """One log line as an agent sees it: sanitised text plus its exact address."""
    line_no: int
    time: str | None
    service: str | None
    level: str | None
    text: str
    duplicate: bool = False
    injection: bool = False
    context: bool = False  # another block's line: background, never support


class TriageInput(Strict):
    case_id: int
    sequence_ids: list[int]


class TriageOutput(Strict):
    focus_lines: list[int]
    linked_sequence_ids: list[int]
    findings: list[str]
    basis: list[str]
    caution: str = "An anomaly means the sequence is unusual. It does not show a cause."


class SearchRequest(Strict):
    strategy: str
    params: dict = {}
    reason: str


class SearchResult(Strict):
    strategy: str
    signature: str
    found: list[int]
    new: list[int]


class Draft(Strict):
    category: Category
    statement: str = Field(min_length=10, max_length=600)
    supporting: list[int] = Field(max_length=60)
    contradicting: list[int] = Field(default=[], max_length=60)
    confidence: Confidence
    uncertainty: str = Field(min_length=5, max_length=600)


class HypothesisInput(Strict):
    evidence: list[Line]
    excluded_categories: list[str] = []
    objections: list[str] = []


class HypothesisOutput(Strict):
    hypotheses: list[Draft] = Field(max_length=3)


class Objection(Strict):
    code: str
    message: str
    lines: list[int] = []


class ReviewInput(Strict):
    draft: Draft
    evidence: list[Line]
    affected_services: list[str] = []  # empty when unknown, as for HDFS blocks


class ReviewOutput(Strict):
    verdict: Verdict
    objections: list[Objection]
    confidence_cap: Confidence = "medium"
    next_searches: list[SearchRequest] = []


class Critique(Strict):
    """What the model reviewer may return. It can object, but it cannot approve."""
    category: Category
    has_problem: bool
    problem: str = Field(default="", max_length=600)
    lines: list[int] = Field(default=[], max_length=30)


class CritiqueOutput(Strict):
    critiques: list[Critique] = Field(max_length=3)

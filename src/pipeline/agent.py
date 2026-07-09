"""AgentStep — minimal extensible interface for AIDA pipeline steps.

Each step in the edit pipeline implements AgentStep.run().  The interface is
intentionally synchronous in Phase 2; it is designed to be promoted to
async (asyncio) in a future phase when the router and LLM clients are also
made async.

Extensibility notes:
- StepInput.extra / StepOutput.extra carry per-step data without widening
  the base interface.
- A full agent loop (multiple run() calls per step, tool use, etc.) can be
  added by subclassing AgentStep without changing the orchestrator contract.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class StepInput:
    """Data passed into every AgentStep."""

    user_request: str
    target_unit: dict
    context_units: list[dict]
    document_summary: str
    extra: dict = field(default_factory=dict)  # extensible for future steps


@dataclass
class StepOutput:
    """Data returned by every AgentStep."""

    reasoning: str        # LLM analysis result (Step 1) or patch reasoning (Step 2)
    patch: Any            # EditPatch or None
    valid: bool
    error: str | None = None
    extra: dict = field(default_factory=dict)  # e.g. {"retry_count": 2, "edit_instruction": "..."}


@dataclass
class SectionInvariant:
    """Structural descriptor for a single heading in the document."""

    section_id: str       # heading unit id
    heading_title: str    # display title of the heading
    role: str             # inferred purpose — empty now, LLM-inferred in future
    depth: int            # heading depth (1 = top-level)


@dataclass
class DocumentInvariants:
    """Document-level structural facts extracted once at upload time.

    Cached in DocumentEditor._invariants_cache and passed to AnalyseStep on
    every call so the LLM has full structural context without rebuilding it.
    """

    document_id: str                       # collection_name
    summary: str                           # document-level summary
    section_index: list[SectionInvariant]  # all headings in document order
    style_rules: list[str]                 # inferred tone/style rules (empty for now)
    global_forbidden: list[str]            # expressions to avoid globally (empty for now)


@dataclass
class SectionPlan:
    """Structured generation brief produced by AnalyseStep for use by EditStep."""

    section_id: str          # parent heading id or "document"
    goal: str                # what this section should accomplish
    tone: str                # writing style / formality
    must_include: list[str]  # key points that must appear
    forbidden: list[str]     # expressions / topics to avoid
    length_policy: str       # "keep" | "expand" | "compress"
    edit_instruction: str    # specific instruction for target unit


@dataclass
class MultiEditResult:
    """Result of a multi-unit edit pass."""

    patches: list[StepOutput]  # one StepOutput per successfully edited unit
    summary: str               # document-level summary


class AgentStep(ABC):
    """Abstract base for a single pipeline step."""

    @abstractmethod
    def run(self, inp: StepInput) -> StepOutput:
        """Execute this step synchronously and return a StepOutput."""

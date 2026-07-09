"""Concrete AgentStep implementations for the 2-step AIDA edit pipeline.

Pipeline:
  AnalyseStep  →  identifies what needs to change and why (LLM 1, short output)
  EditStep     →  generates the validated EditPatch (LLM 2, with retry logic)

Both steps are synchronous; they call the LLMClient.complete() interface directly.
"""

from __future__ import annotations

import json
import logging

from src.ir.schema import WRITABLE_FIELDS_MAP as _WRITABLE_FIELDS_MAP
from src.llm.base import LLMClient
from src.pipeline.agent import AgentStep, SectionPlan, StepInput, StepOutput
from src.pipeline.models import EditPatch
from src.pipeline.prompt_builder import (
    build_analysis_prompt,
    build_edit_prompt,
    get_analysis_schema,
    get_response_schema,
)
from src.pipeline.validator import validate_patch

_log = logging.getLogger(__name__)

MAX_RETRIES = 3

# Derive FIELD_MAP from the single source of truth in src/ir/schema.py.
# Code determines unit_id and field before the LLM call — the LLM never decides.
FIELD_MAP: dict[str, str] = {k: v[0] for k, v in _WRITABLE_FIELDS_MAP.items()}


class AnalyseStep(AgentStep):
    """Step 1 — identify what needs to change and produce a concrete edit instruction.

    Calls LLM once with a short analysis prompt.  The result feeds into EditStep
    as additional context so LLM 2 has explicit guidance on what to generate.
    """

    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    def run(self, inp: StepInput) -> StepOutput:
        invariants = inp.extra.get("invariants")
        messages = build_analysis_prompt(
            inp.target_unit,
            inp.context_units,
            inp.document_summary,
            inp.user_request,
            invariants=invariants,
        )
        raw = self._llm.complete(messages, response_schema=get_analysis_schema())

        try:
            data = json.loads(raw)
            reasoning = str(data.get("reasoning", ""))
            no_change = bool(data.get("no_change", False))

            plan_data = data.get("section_plan") or {}
            section_plan = SectionPlan(
                section_id=inp.target_unit.get("parent_heading_id") or "document",
                goal=str(plan_data.get("goal", "")),
                tone=str(plan_data.get("tone", "")),
                must_include=list(plan_data.get("must_include") or []),
                forbidden=list(plan_data.get("forbidden") or []),
                length_policy=str(plan_data.get("length_policy", "keep")),
                edit_instruction=str(plan_data.get("edit_instruction", "")),
            )
        except (json.JSONDecodeError, KeyError):
            # Fallback: use raw response as reasoning, request as instruction
            _log.warning("AnalyseStep: could not parse LLM response as JSON — using fallback.")
            reasoning = raw
            section_plan = SectionPlan(
                section_id="document",
                goal="",
                tone="",
                must_include=[],
                forbidden=[],
                length_policy="keep",
                edit_instruction=inp.user_request,
            )
            no_change = False

        return StepOutput(
            reasoning=reasoning,
            patch=None,
            valid=True,
            extra={
                "edit_instruction": section_plan.edit_instruction,  # backwards compat
                "no_change": no_change,
                "section_plan": section_plan,
            },
        )


class EditStep(AgentStep):
    """Step 2 — generate and validate an EditPatch with up to MAX_RETRIES attempts.

    Reads reasoning and edit_instruction from inp.extra (set by AnalyseStep).
    Applies the unit_id override guard and validate_patch before accepting a patch.
    """

    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    def run(self, inp: StepInput) -> StepOutput:
        reasoning_ctx = inp.extra.get("reasoning", "")
        edit_instruction = inp.extra.get("edit_instruction", "")
        section_plan = inp.extra.get("section_plan")
        ir = inp.extra.get("ir")

        # Code determines unit_id and field — the LLM only generates value + reasoning.
        target_id = inp.target_unit.get("id", "")
        field = FIELD_MAP.get(inp.target_unit.get("$type", ""), "text")

        messages = build_edit_prompt(
            inp.user_request,
            inp.target_unit,
            inp.context_units,
            inp.document_summary,
            reasoning=reasoning_ctx,
            edit_instruction=edit_instruction,
            section_plan=section_plan,
        )
        schema = get_response_schema()

        patch: EditPatch | None = None
        valid = False
        error: str | None = None
        _last_raw = ""
        retry_count = 0

        for attempt in range(MAX_RETRIES):
            if attempt > 0:
                retry_count += 1
                messages = messages + [
                    {"role": "assistant", "content": _last_raw},
                    {
                        "role": "user",
                        "content": (
                            f"Your previous response failed validation: {error}. "
                            "Please fix the issue and return a valid JSON with value and reasoning."
                        ),
                    },
                ]

            raw = self._llm.complete(messages, response_schema=schema)
            _last_raw = raw

            try:
                data = json.loads(raw)
                required = ("value", "reasoning")
                missing = [k for k in required if k not in data]
                if missing:
                    raise ValueError(f"LLM response missing fields: {missing}")
                patch = EditPatch(
                    unit_id=target_id,
                    field=field,
                    value=str(data["value"]),
                    reasoning=str(data["reasoning"]),
                )
            except (json.JSONDecodeError, ValueError) as exc:
                error = str(exc)
                continue

            if ir is not None:
                valid, error = validate_patch(patch, ir)
            else:
                valid, error = True, None

            if valid:
                break

        return StepOutput(
            reasoning=patch.reasoning if patch else "",
            patch=patch if valid else None,
            valid=valid,
            error=error,
            extra={"retry_count": retry_count},
        )

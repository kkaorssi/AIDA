"""Prompt construction for the edit pipeline.

Builds OpenAI-format message lists from IR context, target unit, and the user
request.  The system message encodes the LLM contract (field ownership, output
format, constraint metadata).  The user message carries the document summary,
retrieved context units, and the edit request.

Phase 2 hook: a labelled slot for external knowledge context is reserved in the
user message and left empty in Phase 1.
"""

from __future__ import annotations

import re

from src.pipeline.agent import DocumentInvariants, SectionPlan

# ---------------------------------------------------------------------------
# Field-type detection for draft generation
# ---------------------------------------------------------------------------

# Korean form field labels that strongly imply a person name / identity value.
_PERSON_FIELD_LABELS: frozenset[str] = frozenset({
    "사업책임자", "대표이사", "대표자명", "대표자", "담당자", "연구책임자",
    "참여연구원", "책임자", "성명", "이름",
})

# Labels that imply an organisation / institution name.
_ORG_FIELD_LABELS: frozenset[str] = frozenset({
    "기관명", "소속기관", "회사명", "단체명", "기업명", "주관기관", "위탁기관",
})

# Labels that imply a short, enumerable value (project name, programme name, etc.).
_SHORT_LABEL_FIELDS: frozenset[str] = frozenset({
    "지원사업명", "사업명", "과제명", "과제번호", "사업분야", "기술분야",
    "신청사업명", "제품/서비스명", "서비스명", "제품명",
    "연락처", "전화번호", "팩스번호", "이메일", "주소", "소재지",
    "설립일", "사업기간", "신청일", "총사업비", "자기부담금", "정부출연금",
})

# Regex for detecting formatting instructions in ○-prefixed cell text.
# Matches patterns like "5개 이내", "쉼표로 구분", "해당 사항에 체크/✓".
_FORMAT_INSTRUCTION_RE = re.compile(
    r"\d+개\s*이내|쉼표로\s*구분|해당\s*사항.*(?:체크|✓|선택)"
)

# Keyword field patterns — cells whose instruction text mentions keywords/terms.
_KEYWORD_FIELD_RE = re.compile(r"핵심\s*용어|키워드|keyword", re.IGNORECASE)

# Checklist / check-only / selection-only patterns — NOT draftable.
CHECKLIST_RE = re.compile(
    r"해당.*(?:체크|✓|✔|선택|표시)|(?:체크|✓|✔|선택|표시).*해당"
    r"|해당\s*사항\s*없"
)

# Hard character limits per field type.  Used by validate_semantic() to reject
# values that are structurally wrong (prose in a short-value slot).
FIELD_TYPE_MAX_CHARS: dict[str, int] = {
    "person_identity": 20,
    "organization_name": 40,
    "short_label": 40,
    "heading_title": 25,
    "keyword_field": 100,
}

# Structural marker prefix chars used in Korean government form paragraphs.
_MARKER_PREFIX_RE = re.compile(r"^[-○●]\s")


def _detect_field_type(unit: dict, context_units: list[dict] | None = None) -> str:
    """Classify the draft target's expected value type for prompt hinting.

    Checks (in order):
      1. Heading units → "heading_title"
      2. ○-prefixed text with keyword instruction → "keyword_field"
      3. ○-prefixed text with formatting instructions → "instruction_template"
      4. Table cells → look up row-header / near-left / column-header label
      5. Label text matched against known person / org / short-label sets

    Returns one of: "heading_title", "keyword_field", "instruction_template",
    "person_identity", "organization_name", "short_label", "general_content".
    """
    utype = unit.get("$type", "")
    if utype == "heading":
        return "heading_title"

    unit_text = (unit.get("text") or "").strip()
    if unit_text.startswith("○"):
        body = unit_text[1:].strip()
        if body:
            if _KEYWORD_FIELD_RE.search(body):
                return "keyword_field"
            if _FORMAT_INSTRUCTION_RE.search(body):
                return "instruction_template"

    label_text = ""
    if utype == "table_cell" and context_units:
        table_id = unit.get("table_id", "")
        table_unit = next(
            (u for u in context_units if u.get("id") == table_id), None
        )
        if table_unit is not None:
            row, col = unit.get("row", 0), unit.get("col", 0)
            cells = table_unit.get("cells", [])
            cell_map: dict[tuple[int, int], str] = {
                (c.get("row", 0), c.get("col", 0)): (c.get("text") or "").strip()
                for c in cells
            }
            # Priority: near-left neighbour → row header (col 0) → column header (row 0)
            near_left = cell_map.get((row, col - 1), "") if col > 0 else ""
            row_header = cell_map.get((row, 0), "") if col > 0 else ""
            col_header = cell_map.get((0, col), "")
            label_text = near_left or row_header or col_header

    for lbl in _PERSON_FIELD_LABELS:
        if lbl in label_text:
            return "person_identity"
    for lbl in _ORG_FIELD_LABELS:
        if lbl in label_text:
            return "organization_name"
    for lbl in _SHORT_LABEL_FIELDS:
        if lbl in label_text:
            return "short_label"
    return "general_content"


def _detect_local_marker(
    target_unit: dict | None,
    context_units: list[dict],
) -> str:
    """Return the structural marker that the target slot should carry.

    Prefers the target unit's own ``preserved.prefix`` — that is the
    ground truth for what reconstruction will prepend — and falls back to
    scanning nearby paragraph units only when the target has no prefix
    of its own (e.g. a table cell, which does not carry preserved.prefix).

    Returns ``"- "`` or ``"○ "`` (or similar), or ``""`` when neither the
    target nor the surrounding section exposes a dominant marker.
    """
    if target_unit:
        own_prefix = (
            (target_unit.get("preserved") or {}).get("prefix") or ""
        ).strip()
        if own_prefix.startswith("-"):
            return "- "
        if own_prefix and own_prefix[0] in "○●":
            return f"{own_prefix[0]} "
    for u in context_units:
        if u.get("$type") != "paragraph":
            continue
        prefix = ((u.get("preserved") or {}).get("prefix") or "").strip()
        if prefix.startswith("-"):
            return "- "
        if prefix and prefix[0] in "○●":
            return f"{prefix[0]} "
    return ""


# Per-type instructions appended to the draft system prompt when a typed field
# is detected.  Empty string means no additional instruction (general content).
_FIELD_TYPE_BLOCKS: dict[str, str] = {
    "heading_title": (
        "## Field-type constraint: section heading\n"
        "Generate a SHORT, title-like phrase — 5 to 15 characters MAXIMUM. "
        "A heading is a label, NOT a description or explanation. "
        "Do NOT write full sentences. Do NOT include the heading number prefix. "
        "Example good headings: '사업 개요', '기술 현황', '추진 체계'"
    ),
    "person_identity": (
        "## Field-type constraint: person name / identity\n"
        "This field expects ONLY a person name or role title (e.g. 홍길동, 김 대표). "
        "Extract it directly from the background information. "
        "Write ONLY the name — no descriptions, no business context, no sentences. "
        "If no appropriate person name is clearly present in the source, skip this field."
    ),
    "organization_name": (
        "## Field-type constraint: organization name\n"
        "This field expects ONLY an organization, institution, or company name "
        "(e.g. (주)AIDA솔루션). "
        "Write ONLY the name — no descriptions, no business context, no sentences. "
        "Extract directly from the background information. "
        "If not clearly stated, skip this field."
    ),
    "short_label": (
        "## Field-type constraint: short label / name\n"
        "This field expects a concise name or label — under 30 characters MAXIMUM. "
        "Write ONLY the specific name or label — no descriptions, no explanations. "
        "Extract directly from the background information. "
        "If not clearly present, skip this field."
    ),
    "keyword_field": (
        "## Field-type constraint: keyword / term list\n"
        "This field expects a short list of comma-separated keywords or terms. "
        "Write 3–5 concise Korean terms separated by commas — no sentences, "
        "no explanations. "
        "Example: 'AI, 자연어처리, 문서자동화, 딥러닝, 클라우드'\n"
        "If the background information does not contain relevant terms, "
        "return a skip response."
    ),
    "instruction_template": (
        "## Field-type constraint: instruction-guided field\n"
        "The current text is a formatting instruction, NOT ordinary content. "
        "Read the instruction carefully and produce content matching the specified "
        "format exactly. For example:\n"
        "- '5개 이내 작성하고 쉼표로 구분' → write up to 5 comma-separated terms\n"
        "- '해당 사항에 체크' → skip this field (checklist — not a content target)\n"
        "If the instruction describes a checklist or selection (not content entry), "
        "return a skip response."
    ),
    "general_content": "",
}


# JSON schema for the LLM edit output.  unit_id and field are determined by code
# (FIELD_MAP) before the LLM call — the LLM only generates value and reasoning.
_EDIT_VALUE_SCHEMA = {
    "name": "edit_value",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "value":     {"type": "string"},
            "reasoning": {"type": "string"},
        },
        "required": ["value", "reasoning"],
        "additionalProperties": False,
    },
}

_SYSTEM_TEMPLATE = """\
You are an expert document editor for Korean government and business proposals \
written in HWP/HWPX format.

## Your role
Perform a single targeted edit on one unit of the document's Intermediate \
Representation (IR).  You must return ONLY a JSON object with two fields — \
no markdown, no explanation outside the JSON.

## Output format
Return exactly:
{{
  "value":     "<new content — plain text only, no markdown>",
  "reasoning": "<one sentence explaining the change>"
}}

## Constraint metadata for the target unit
{constraints_block}
"""

_USER_TEMPLATE = """\
{analysis_block}\
## Document summary (Level 1 context)
{doc_summary}

## External knowledge context (Phase 2 — empty in Phase 1)
[No external context available]

## Section context (units in the same section as target)
{context_block}

## Target unit to edit
Type: {unit_type}
ID:   {unit_id}
{unit_content_block}

{section_plan_block}\
## Edit request
{request}

Return the EditPatch JSON now.
"""

_ANALYSIS_CONTEXT_BLOCK = """\
## Pre-edit analysis (Step 1 output)
Reasoning: {reasoning}
Edit instruction: {edit_instruction}

"""

_SECTION_PLAN_BLOCK = """\
## Section plan
Goal: {goal}
Tone: {tone}
Must include: {must_include}
Avoid: {forbidden}
Length: {length_policy}
Instruction: {edit_instruction}

"""

_ANALYSIS_SYSTEM = """\
You are a document analysis assistant for Korean government and business proposals.

Given a document section and an edit request, identify:
(a) exactly what needs to change in the target unit
(b) why the change is needed
(c) whether this unit actually needs to be changed for the given edit request
(d) a structured section plan for the downstream editor

Return ONLY a JSON object:
{{"reasoning": "...", "section_plan": {{"goal": "...", "tone": "...", "must_include": [...], \
"forbidden": [...], "length_policy": "keep|expand|compress", "edit_instruction": "..."}}, \
"no_change": false}}

- reasoning: one or two sentences explaining what is wrong or lacking, or why no change is needed
- section_plan.goal: what this section should accomplish after the edit
- section_plan.tone: the appropriate writing style and formality level
- section_plan.must_include: key points that must appear in the edited content \
(empty list if no_change is true)
- section_plan.forbidden: expressions or topics to avoid (empty list if none)
- section_plan.length_policy: "keep" (same length), "expand" (add more detail), \
or "compress" (reduce length)
- section_plan.edit_instruction: a concrete, precise instruction for the downstream editor \
(empty string if no_change is true)
- no_change: true if this unit does not need to be modified for the given edit request, \
false otherwise

Respond in the same language as the edit request.
"""

_DOCUMENT_CONTEXT_BLOCK = """\
## Document context
Summary: {summary}
Section structure:
{section_lines}

"""

_ANALYSIS_USER_TEMPLATE = """\
## Document summary
{doc_summary}

## Section context
{context_block}

## Target unit
Type: {unit_type}
ID:   {unit_id}
{unit_content_block}

{document_context_block}\
## Edit request
{request}

Analyze the target unit and return the JSON now.
"""

_ANALYSIS_SCHEMA = {
    "name": "analysis_result",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "reasoning": {"type": "string"},
            "section_plan": {
                "type": "object",
                "properties": {
                    "goal":             {"type": "string"},
                    "tone":             {"type": "string"},
                    "must_include":     {"type": "array", "items": {"type": "string"}},
                    "forbidden":        {"type": "array", "items": {"type": "string"}},
                    "length_policy":    {
                        "type": "string",
                        "enum": ["keep", "expand", "compress"],
                    },
                    "edit_instruction": {"type": "string"},
                },
                "required": [
                    "goal", "tone", "must_include", "forbidden",
                    "length_policy", "edit_instruction",
                ],
                "additionalProperties": False,
            },
            "no_change": {"type": "boolean"},
        },
        "required": ["reasoning", "section_plan", "no_change"],
        "additionalProperties": False,
    },
}


def _format_constraints(unit: dict) -> str:
    constraints = unit.get("constraints") or {}
    lines = []
    max_chars = constraints.get("max_chars")
    required = constraints.get("required", True)
    if max_chars is not None:
        lines.append(f"- max_chars: {max_chars}")
    if required:
        lines.append("- required: true (must not be left empty)")
    return "\n".join(lines) if lines else "- No explicit constraints"


def _format_context_units(context_units: list[dict]) -> str:
    """Render context units for the "Surrounding sections" prompt block.

    Raw ※ guidance paragraphs (non_fill_target paragraphs whose text starts
    with ``※``) are filtered out here.  They are already exposed to the LLM
    through the dedicated ``guidance_block`` slot built by Stage J, so
    re-emitting them as surrounding context doubled the guidance text and
    directly invited the model to echo ``※`` verbatim in its output.

    Structured ``guidance_notes`` passed via ``guidance_block`` are NOT
    affected by this filter — only the raw context echo is suppressed.
    """
    if not context_units:
        return "(none)"
    parts = []
    for u in context_units:
        if u.get("slot_class") == "non_fill_target":
            raw = (u.get("text") or u.get("embedding_text") or "").lstrip()
            if raw.startswith("※"):
                continue
        uid = u.get("id", "?")
        utype = u.get("$type", "?")
        etext = u.get("embedding_text", "").strip()
        parts.append(f"[{utype} {uid}] {etext}")
    if not parts:
        return "(none)"
    return "\n".join(parts)


def _format_unit_content(unit: dict) -> str:
    utype = unit.get("$type", "")
    if utype == "paragraph":
        lines = [f'Current text: "{unit.get("text", "")}"']
        level = unit.get("level")
        if level:
            lines.append(f"Section level: {level}")
        return "\n".join(lines)
    if utype == "heading":
        lines = []
        numbering = unit.get("numbering")
        if numbering:
            lines.append(f"Numbering: {numbering}")
        depth = unit.get("depth")
        if depth is not None:
            lines.append(f"Depth: {depth}")
        lines.append(f'Current title: "{unit.get("title", "")}"')
        return "\n".join(lines)
    if utype == "table_cell":
        lines = [
            f'Row: {unit.get("row", 0)}, Col: {unit.get("col", 0)}',
            f'Current text: "{unit.get("text", "")}"',
        ]
        return "\n".join(lines)
    if utype == "document":
        return f'Current summary: "{unit.get("summary", "")}"'
    return f'Content: "{unit.get("embedding_text", "")}"'


def build_edit_prompt(
    request: str,
    target_unit: dict,
    context_units: list[dict],
    doc_summary: str,
    *,
    reasoning: str = "",
    edit_instruction: str = "",
    section_plan: SectionPlan | None = None,
) -> list[dict]:
    """Build the OpenAI-format message list for an edit request.

    Args:
        request:          User's natural-language edit instruction.
        target_unit:      The IR unit dict to be edited.
        context_units:    Semantically relevant IR units (Level 2 RAG results).
        doc_summary:      Document-level summary (Level 1 RAG, may be empty).
        reasoning:        Step 1 analysis reasoning (optional; empty in Phase 1).
        edit_instruction: Step 1 concrete edit directive (optional; empty in Phase 1).
        section_plan:     Structured generation brief from AnalyseStep.  When
                          provided it replaces the loose reasoning/edit_instruction
                          block with a structured ## Section plan block.

    Returns:
        [{"role": "system", "content": ...}, {"role": "user", "content": ...}]
    """
    constraints_block = _format_constraints(target_unit)
    system_content = _SYSTEM_TEMPLATE.format(constraints_block=constraints_block)

    context_block = _format_context_units(context_units)
    unit_content_block = _format_unit_content(target_unit)
    summary_text = doc_summary.strip() if doc_summary else "(not yet generated)"

    if section_plan is not None:
        analysis_block = ""
        section_plan_block = _SECTION_PLAN_BLOCK.format(
            goal=section_plan.goal,
            tone=section_plan.tone,
            must_include=", ".join(section_plan.must_include) if section_plan.must_include else "(none)",
            forbidden=", ".join(section_plan.forbidden) if section_plan.forbidden else "(none)",
            length_policy=section_plan.length_policy,
            edit_instruction=section_plan.edit_instruction,
        )
    elif reasoning or edit_instruction:
        analysis_block = _ANALYSIS_CONTEXT_BLOCK.format(
            reasoning=reasoning or "(not provided)",
            edit_instruction=edit_instruction or "(not provided)",
        )
        section_plan_block = ""
    else:
        analysis_block = ""
        section_plan_block = ""

    user_content = _USER_TEMPLATE.format(
        analysis_block=analysis_block,
        doc_summary=summary_text,
        context_block=context_block,
        unit_type=target_unit.get("$type", "unknown"),
        unit_id=target_unit.get("id", "?"),
        unit_content_block=unit_content_block,
        section_plan_block=section_plan_block,
        request=request,
    )

    return [
        {"role": "system", "content": system_content},
        {"role": "user", "content": user_content},
    ]


def build_analysis_prompt(
    target_unit: dict,
    context_units: list[dict],
    doc_summary: str,
    user_request: str,
    *,
    invariants: DocumentInvariants | None = None,
) -> list[dict]:
    """Build the OpenAI-format message list for Step 1 (analysis).

    The analysis step asks the LLM to identify what needs to change and why,
    returning structured JSON consumed by the downstream edit step.

    Args:
        target_unit:   The IR unit dict to be analysed.
        context_units: Semantically relevant IR units (Level 2 RAG results).
        doc_summary:   Document-level summary (may be empty).
        user_request:  User's natural-language edit instruction.
        invariants:    Cached DocumentInvariants from upload time.  When
                       provided, a ## Document context block with the full
                       section structure is appended before ## Edit request.

    Returns:
        [{"role": "system", "content": ...}, {"role": "user", "content": ...}]
    """
    context_block = _format_context_units(context_units)
    unit_content_block = _format_unit_content(target_unit)
    summary_text = doc_summary.strip() if doc_summary else "(not yet generated)"

    if invariants is not None:
        lines: list[str] = []
        for si in invariants.section_index:
            indent = "  " * (si.depth - 1)
            lines.append(f"  {indent}{si.heading_title}")
        section_lines = "\n".join(lines) if lines else "  (none)"
        document_context_block = _DOCUMENT_CONTEXT_BLOCK.format(
            summary=invariants.summary or "(not yet generated)",
            section_lines=section_lines,
        )
    else:
        document_context_block = ""

    user_content = _ANALYSIS_USER_TEMPLATE.format(
        doc_summary=summary_text,
        context_block=context_block,
        unit_type=target_unit.get("$type", "unknown"),
        unit_id=target_unit.get("id", "?"),
        unit_content_block=unit_content_block,
        document_context_block=document_context_block,
        request=user_request,
    )

    return [
        {"role": "system", "content": _ANALYSIS_SYSTEM},
        {"role": "user", "content": user_content},
    ]


_DRAFT_SYSTEM = """\
You are a professional document writer specialising in Korean public-sector and \
government grant/business proposal documents.

## Your role
Generate appropriate content for the given section of a form document.  The form \
already defines the section structure; your task is to fill in the content for \
one section at a time based on the applicant's background information.

## Rules
- Respond in Korean — every field in the output JSON must be in Korean.
- Write in formal, polished Korean suitable for government submissions.
- NEVER include structural markers (-, ○, ●, ·) at the start of the value. \
The system automatically prepends markers during reconstruction.
- NEVER include heading numbering (1., 가., (1), (가)) in the value. \
The system automatically prepends numbering during reconstruction.
- Write ONLY content for this ONE specific slot. Do NOT include content for \
adjacent or sibling items. Do NOT generate multi-entry lists.
- The "value" field must contain ONLY the generated body text — no section titles, \
no headings.
- CRITICAL: each section has a specific assigned role (see "Section guidance" below). \
Write ONLY about that role's topic. Do NOT repeat the general project introduction \
in every section. Sibling sections MUST cover different aspects.
- Use the Project Brief facts as your primary source. The background text is \
supplementary context only.
- If the information is insufficient for this specific section's role, \
return a skip response rather than repeating generic content.
- Return ONLY a JSON object — no markdown, no explanation outside the JSON.

## Output format
Return exactly one of:

When you can generate appropriate content:
{{
  "value":     "<generated content — plain Korean text only>",
  "reasoning": "<one sentence explaining what you wrote>"
}}

When the source information is insufficient for this specific field:
{{
  "skip":      true,
  "reasoning": "<one sentence explaining why this field cannot be confidently filled>"
}}

## Constraint metadata for the target unit
{constraints_block}
{field_type_block}"""

_DRAFT_USER_TEMPLATE = """\
{brief_block}\
{section_role_block}\
{guidance_block}\
{already_covered_block}\
{plan_block}\
## Target section to fill
Type: {unit_type}
ID:   {unit_id}
{parent_heading_block}\
{unit_content_block}
{local_marker_block}\

## Applicant background information (reference only — do not copy verbatim)
{background_text}

## Surrounding sections (for tone and style reference)
{context_block}

Generate content for ONLY this section's specific role. \
Do NOT restate the general project introduction. \
Return the EditPatch JSON now.
"""

_DRAFT_PARENT_HEADING_BLOCK = "Section title (parent heading): {title}\n"

_DRAFT_LOCAL_MARKER_BLOCK = (
    "Note: this is ONE entry in a '{marker}'-prefixed list. "
    "Write one concise entry — a single Korean sentence (max ~200 chars). "
    "Do NOT include the '{marker}' prefix — it is added automatically. "
    "Do NOT write multi-paragraph explanations. "
    "Do NOT generate content for other items in the list."
)


def build_draft_prompt(
    target_unit: dict,
    context_units: list[dict],
    doc_summary: str,
    background_text: str,
    *,
    parent_heading_title: str = "",
    field_type: str = "",
    section_role_block: str = "",
    brief_block: str = "",
    guidance_block: str = "",
    already_covered_block: str = "",
    plan_block: str = "",
) -> list[dict]:
    """Build the OpenAI-format message list for a draft-generation request.

    Unlike build_edit_prompt, this function frames the LLM as a content *generator*
    rather than an editor.  It receives the applicant's background text as the
    primary source and produces new content for the target section.

    Args:
        target_unit:          The IR unit dict to be filled.
        context_units:        Surrounding IR units for tone/style reference.
        doc_summary:          Document-level summary (may be empty).
        background_text:      User-provided project/company background.
        parent_heading_title: Title of the parent heading, if known.
        field_type:           Pre-computed field type from slot classifier.
                              When provided, skips internal ``_detect_field_type()``
                              re-derivation.
        section_role_block:   Pre-formatted storyboard guidance from Stage D.
                              Injected into the user message as-is.
        brief_block:          Pre-formatted project brief from Stage B.
                              Placed at the top of the user message as the
                              primary structured fact source.
        guidance_block:       Pre-formatted scaffold ※ guidance notes (Stage J).
                              Placed after the section role block.
        already_covered_block: Pre-formatted summaries of recently generated
                              content in nearby sections (Stage K).  Helps the
                              LLM avoid repeating topics covered elsewhere.
        plan_block:           Optional v2 ContentPlan guidance block
                              (``format_v2_plan_block``).  Inserted before
                              ``## Target section to fill``.  Empty string
                              (default) produces output byte-identical to v1.

    Returns:
        [{"role": "system", "content": ...}, {"role": "user", "content": ...}]
    """
    constraints_block = _format_constraints(target_unit)

    if not field_type:
        field_type = _detect_field_type(target_unit, context_units)
    _ft_content = _FIELD_TYPE_BLOCKS.get(field_type, "")
    field_type_block = f"\n{_ft_content}" if _ft_content else ""

    system_content = _DRAFT_SYSTEM.format(
        constraints_block=constraints_block,
        field_type_block=field_type_block,
    )

    context_block = _format_context_units(context_units)
    unit_content_block = _format_unit_content(target_unit)

    parent_heading_block = (
        _DRAFT_PARENT_HEADING_BLOCK.format(title=parent_heading_title)
        if parent_heading_title
        else ""
    )

    local_marker = _detect_local_marker(target_unit, context_units)
    local_marker_block = (
        _DRAFT_LOCAL_MARKER_BLOCK.format(marker=local_marker)
        if local_marker
        else ""
    )

    # When a structured brief is available, format it with a trailing newline;
    # otherwise the template placeholder collapses cleanly.
    formatted_brief = (brief_block + "\n") if brief_block else ""

    # Format section role block with a leading newline for visual separation
    formatted_role = (section_role_block + "\n") if section_role_block else ""
    formatted_guidance = (guidance_block + "\n") if guidance_block else ""
    formatted_covered = (already_covered_block + "\n") if already_covered_block else ""
    formatted_plan = (plan_block + "\n") if plan_block else ""

    user_content = _DRAFT_USER_TEMPLATE.format(
        brief_block=formatted_brief,
        background_text=background_text.strip(),
        context_block=context_block,
        unit_type=target_unit.get("$type", "unknown"),
        unit_id=target_unit.get("id", "?"),
        parent_heading_block=parent_heading_block,
        unit_content_block=unit_content_block,
        section_role_block=formatted_role,
        guidance_block=formatted_guidance,
        already_covered_block=formatted_covered,
        plan_block=formatted_plan,
        local_marker_block=local_marker_block,
    )

    return [
        {"role": "system", "content": system_content},
        {"role": "user", "content": user_content},
    ]


def format_already_covered_block(
    accepted_values: list[str],
    max_entries: int = 6,
) -> str:
    """Format recently accepted content summaries as a differentiation hint.

    Returns empty string when no values are available.
    """
    if not accepted_values:
        return ""
    entries = accepted_values[-max_entries:]
    lines = ["## Already covered in nearby sections (avoid repeating)"]
    for val in entries:
        summary = val[:80].strip()
        if len(val) > 80:
            summary += "..."
        lines.append(f"- {summary}")
    lines.append(
        "Write NEW content that adds distinct value. "
        "Do NOT restate the topics above."
    )
    return "\n".join(lines)


def format_guidance_block(notes: tuple[str, ...] | list[str]) -> str:
    """Format scaffold ※ guidance notes into a prompt block.

    Returns empty string when no notes are available, so the template
    placeholder collapses cleanly.
    """
    if not notes:
        return ""
    lines = ["## Form guidance (※ notes from the template)"]
    for n in notes:
        lines.append(f"- {n}")
    lines.append(
        "Use these notes to guide the scope and focus of your content. "
        "They describe what the form expects for this section."
    )
    return "\n".join(lines)


def get_analysis_schema() -> dict:
    """Return the analysis result JSON schema for Step 1 structured output."""
    return _ANALYSIS_SCHEMA


def get_response_schema() -> dict:
    """Return the LLM edit output schema (value + reasoning only)."""
    return _EDIT_VALUE_SCHEMA


def format_v2_plan_block(
    *,
    v2_block_id: str | None = None,
    v2_requirement_id: str | None = None,
    v2_category: str | None = None,
    v2_evidence_refs: tuple | None = None,
    v2_llm_directive: dict | None = None,
) -> str:
    """Format v2 ContentPlan metadata as a prompt guidance block.

    Returns empty string when no meaningful metadata is present so
    ``build_draft_prompt`` collapses the placeholder and produces output
    byte-identical to v1 when the plan is absent.

    Includes only safe metadata labels — no raw evidence snippets or
    factual detail.  Downstream consumers (Stage 6 transport) remain
    unaware of the plan; only the LLM prompt text changes.

    Args:
        v2_block_id:       ContentPlan block identifier (e.g. ``tc_2_7_1:block:0``).
        v2_requirement_id: RequirementSpec identifier (e.g. ``req:tc_2_7_1:b0``).
        v2_category:       Content category: ``llm_generate``, ``evidence_fill``,
                           ``direct_fill``, or ``author_manual``.
        v2_evidence_refs:  Tuple of evidence-ref dicts from the ContentPlan block.
                           Only the count is surfaced — raw snippet text is not
                           included.
        v2_llm_directive:  ``llm_directive`` dict from the ContentPlan block.
                           ``topic`` and ``must_include`` are rendered when present
                           and non-empty; all other keys are silently ignored.

    Returns:
        Formatted ``## V2 plan guidance`` block string, or ``""`` if empty.
    """
    if not any([v2_block_id, v2_requirement_id, v2_category, v2_llm_directive]):
        return ""
    lines = ["## V2 plan guidance"]
    if v2_block_id:
        lines.append(f"Block ID: {v2_block_id}")
    if v2_requirement_id:
        lines.append(f"Requirement: {v2_requirement_id}")
    if v2_category:
        lines.append(f"Category: {v2_category}")
    if v2_evidence_refs:
        lines.append(f"Evidence references: {len(v2_evidence_refs)} item(s) available")
    if v2_llm_directive:
        topic = v2_llm_directive.get("topic", "")
        if topic:
            lines.append(f"Topic: {topic}")
        must_include = v2_llm_directive.get("must_include") or []
        if isinstance(must_include, list) and must_include:
            items = [str(x) for x in must_include if x]
            if items:
                lines.append(f"Must include: {', '.join(items)}")
    return "\n".join(lines)

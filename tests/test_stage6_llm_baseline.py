"""Stage 6 LLM-generation baseline — regression guard.

This file is the **single authoritative contract** for Stage 6 (the LLM
transport layer inside ``DocumentEditor.stream_draft``) on the MVP
fixture ``uploads/사업계획서_양식.hwpx``.  Every behavior documented in
``docs/STAGE6_LLM_BASELINE.md`` is pinned here so a future agent can
regression-check by running::

    pytest tests/test_stage6_llm_baseline.py -v

Before moving to Stage 7+ (normalize, review, reconstruct) these tests
must be green.  If a test here fails, the regression lives at Stage 6
(or its upstream baselines).  Do not infer normalize / review problems
from a broken Stage-6 transport.

Test names carry the invariant number (S6-I1 … S6-I8) matching the doc.
No real LLM is called — Stage 6 is exercised through a stub that
records every prompt and yields a fixed canned response in three
deterministic chunks, exactly as a real backend would stream.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import src.pipeline.editor as ed_mod
from src.ir.converter import HwpxToIR
from src.pipeline.debug_export import DebugExporter
from src.pipeline.editor import DocumentEditor
from src.pipeline.invariants import InvariantExtractor

_REPO_ROOT = Path(__file__).resolve().parent.parent
_REAL_FIXTURE = _REPO_ROOT / "uploads" / "사업계획서_양식.hwpx"

# Mirrors the Stage 4 / Stage 5 baseline background.  Pinned so the
# extracted brief and downstream prompt are deterministic across runs.
_DEFAULT_BG = (
    "당사는 지앤티솔루션으로, AI 기반 문서 작성 도구인 AIDA"
    "(AI powered Document Assistant)의 상용화를 제안하고자 합니다. "
    "핵심 기술은 LLM, MLOps, RAG, IR입니다."
)

# Canned response carries deliberately-leading structural markers
# (``-``, ``○``, ``1.``) so any Stage-6 mutation would be visible: the
# raw value reaching Stage 7 must equal this string byte-for-byte.
_CANNED_VALUE = "- ○ 1. 마커 포함 테스트 항목 — Stage 6 must not mutate this"
_CANNED_RESPONSE = json.dumps(
    {"value": _CANNED_VALUE, "reasoning": "stage6 baseline canned text"},
    ensure_ascii=False,
)


# ---------------------------------------------------------------------------
# Test doubles
# ---------------------------------------------------------------------------

class _StubLLM:
    """Records every ``stream`` invocation and yields the canned response
    in three deterministic chunks.  Mirrors ``LLMClient.stream``'s
    contract (`Iterator[str]`)."""

    backend_name = "stub"

    def __init__(self) -> None:
        self.calls: list[dict] = []

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def stream(self, messages):
        n = len(_CANNED_RESPONSE)
        chunks = [
            _CANNED_RESPONSE[: n // 3],
            _CANNED_RESPONSE[n // 3 : 2 * n // 3],
            _CANNED_RESPONSE[2 * n // 3 :],
        ]
        self.calls.append({"messages": messages, "chunks": chunks})
        for c in chunks:
            yield c

    def complete(self, messages, response_schema=None):
        return _CANNED_RESPONSE


# ---------------------------------------------------------------------------
# Module-scope fixture — run the LLM_GENERATE branch end-to-end once.
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def baseline_run(tmp_path_factory):
    """Drive ``stream_draft`` once with a stub LLM + a real
    ``DebugExporter`` writing to a tmp dir, while recording the order
    of ``dump_llm_output`` and ``normalize_draft_value`` calls.

    Mirrors ``DocumentEditor.stream_draft``'s LLM branch exactly —
    Stage 1 IR + Stage 2 classification + Stage 3 scaffold + Stage 4
    `WritingSpec` per unit + (for ``LLM_GENERATE`` only) Stage 5
    prompt build → stream → raw capture → Stage 7 entry.
    """
    if not _REAL_FIXTURE.exists():
        pytest.skip(f"real template not present: {_REAL_FIXTURE}")

    tmp_root = tmp_path_factory.mktemp("stage6_baseline")
    ir = HwpxToIR().convert(str(_REAL_FIXTURE))

    stub_llm = _StubLLM()
    captured_prompts: list[tuple[str, list]] = []
    normalize_calls: list[tuple[str, str]] = []
    # Interleaved log of (kind, unit_id) where kind ∈ {"dump", "norm"}.
    # Used to verify dump_llm_output happens before normalize_draft_value
    # for the same unit (S6-I5).
    event_log: list[tuple[str, str]] = []

    real_build = ed_mod.build_draft_prompt
    real_normalize = ed_mod.normalize_draft_value

    def recording_build(target_unit, *args, **kwargs):
        msgs = real_build(target_unit, *args, **kwargs)
        captured_prompts.append((target_unit.get("id", ""), msgs))
        return msgs

    def recording_normalize(value, unit):
        uid = unit.get("id", "")
        normalize_calls.append((uid, value))
        event_log.append(("norm", uid))
        return real_normalize(value, unit)

    def make_recording_exporter(name):
        exp = DebugExporter(name, root=tmp_root)
        real_dump = exp.dump_llm_output

        def wrapped_dump(unit_id: str, raw: str) -> None:
            event_log.append(("dump", unit_id))
            real_dump(unit_id, raw)

        exp.dump_llm_output = wrapped_dump  # type: ignore[method-assign]
        return exp

    mp = pytest.MonkeyPatch()
    try:
        mp.setattr("src.pipeline.editor.make_exporter", make_recording_exporter)
        mp.setattr("src.pipeline.editor.build_draft_prompt", recording_build)
        mp.setattr("src.pipeline.editor.normalize_draft_value", recording_normalize)

        store = MagicMock()
        store.get_document_summary.return_value = ""
        store.get_units_by_section.return_value = []

        editor = DocumentEditor(llm_client=stub_llm, vector_store=store)
        editor._ir_cache["mvp"] = ir
        editor._invariants_cache["mvp"] = InvariantExtractor.extract(ir, "mvp")
        editor._scaffold_cache["mvp"] = InvariantExtractor.extract_scaffold(ir)

        events = list(editor.stream_draft("mvp", _DEFAULT_BG))
    finally:
        mp.undo()

    # Locate the DebugExporter run dir and read every 06_llm_output/*.txt.
    run_dirs = [p for p in tmp_root.iterdir() if p.is_dir()]
    assert len(run_dirs) == 1, f"expected 1 debug run dir, got {run_dirs}"
    run_dir = run_dirs[0]

    llm_output_dir = run_dir / "06_llm_output"
    llm_files: dict[str, str] = {
        txt.stem: txt.read_text(encoding="utf-8")
        for txt in sorted(llm_output_dir.glob("*.txt"))
    }

    # Map call index → unit_id.  build_draft_prompt is called immediately
    # before _llm.stream inside the LLM_GENERATE branch, so captured_prompts
    # and stub_llm.calls share the same order.
    call_uids = [uid for uid, _ in captured_prompts]

    fill_modes_seen: dict[str, int] = {}
    for e in events:
        if e.get("event") == "unit_done":
            d = json.loads(e["data"])
            fm = d.get("fill_mode", "")
            if fm:
                fill_modes_seen[fm] = fill_modes_seen.get(fm, 0) + 1

    return {
        "stub_llm": stub_llm,
        "captured_prompts": captured_prompts,
        "call_uids": call_uids,
        "normalize_calls": normalize_calls,
        "event_log": event_log,
        "events": events,
        "fill_modes_seen": fill_modes_seen,
        "llm_files": llm_files,
        "run_dir": run_dir,
    }


# ═══════════════════════════════════════════════════════════════════════════
# S6-I1 — LLM call count equals llm_generate spec count
# ═══════════════════════════════════════════════════════════════════════════

def test_S6_I1_llm_call_count(baseline_run):
    """``self._llm.stream`` is invoked exactly once per ``LLM_GENERATE``
    spec.  Pinned at 99 — matches the Stage 5 baseline (S5-I1) prompt
    count, which itself matches Stage 4 (S4-I2) ``LLM_GENERATE`` count."""
    stub = baseline_run["stub_llm"]
    fill_modes = baseline_run["fill_modes_seen"]
    assert stub.call_count == 99
    assert fill_modes.get("llm_generate", 0) == 99
    assert stub.call_count == fill_modes["llm_generate"]


# ═══════════════════════════════════════════════════════════════════════════
# S6-I2 — No other fill_mode reaches the LLM
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize(
    "excluded_mode", ["skip", "direct_fill", "template_fill", "author_manual"],
)
def test_S6_I2_other_modes_do_not_call_llm(baseline_run, excluded_mode):
    """``skip`` / ``direct_fill`` / ``template_fill`` / ``author_manual``
    branches must short-circuit before ``self._llm.stream``.  Sanity:
    each of these modes appears at least once in the unit_done stream
    on the MVP fixture."""
    fill_modes = baseline_run["fill_modes_seen"]
    assert fill_modes.get(excluded_mode, 0) > 0, (
        f"sanity: at least one {excluded_mode} unit_done should exist on MVP"
    )
    # The strong invariant — the LLM call count equals the LLM_GENERATE
    # count, so by pigeonhole no non-LLM mode reached the stream call.
    stub = baseline_run["stub_llm"]
    assert stub.call_count == fill_modes["llm_generate"]


def test_S6_I2_total_unit_done_breakdown(baseline_run):
    """Total unit_done events = sum across all five fill modes.  Exactly
    one ``unit_done`` per scheduled draftable unit, no LLM call leakage
    to non-LLM modes."""
    fill_modes = baseline_run["fill_modes_seen"]
    # Pinned breakdown for the MVP fixture: 99 LLM + 2 direct + 3
    # template + 4 manual + 16 skip (the 16 SKIPs are draftables that
    # Stage 4 demotes — see Stage 6 diagnosis report).
    assert fill_modes == {
        "llm_generate": 99,
        "direct_fill": 2,
        "template_fill": 3,
        "author_manual": 4,
        "skip": 16,
    }


# ═══════════════════════════════════════════════════════════════════════════
# S6-I3 — full_text is the exact concatenation of stream chunks
# ═══════════════════════════════════════════════════════════════════════════

def test_S6_I3_full_text_is_chunk_concatenation(baseline_run):
    """For every LLM call, the ``full_text`` that Stage 6 produces (and
    hands to ``dump_llm_output`` / ``json.loads``) is byte-identical to
    ``"".join(chunks)`` from the stream.  No trimming, no JSON repair,
    no chunk merging tweaks."""
    stub = baseline_run["stub_llm"]
    call_uids = baseline_run["call_uids"]
    llm_files = baseline_run["llm_files"]
    assert len(stub.calls) == len(call_uids) == len(llm_files)
    for i, uid in enumerate(call_uids):
        expected = "".join(stub.calls[i]["chunks"])
        assert llm_files[uid] == expected, (
            f"unit {uid}: stage-6 full_text diverged from chunk concatenation"
        )


def test_S6_I3_full_text_equals_canned_response(baseline_run):
    """Strong form of S6-I3: every captured ``full_text`` equals the
    canned response byte-for-byte.  Stage 6 must not mutate the wire
    bytes between the stream iterator and disk."""
    llm_files = baseline_run["llm_files"]
    for uid, raw in llm_files.items():
        assert raw == _CANNED_RESPONSE, (
            f"unit {uid}: full_text deviates from canned LLM response"
        )


# ═══════════════════════════════════════════════════════════════════════════
# S6-I4 — Stage 6 output is a raw string (no JSON parsing yet)
# ═══════════════════════════════════════════════════════════════════════════

def test_S6_I4_full_text_is_string_not_dict(baseline_run):
    """``dump_llm_output`` receives the raw model bytes as a ``str``,
    not a parsed dict.  JSON parsing is Stage 7's first action."""
    llm_files = baseline_run["llm_files"]
    assert llm_files, "sanity: at least one LLM output should be captured"
    for uid, raw in llm_files.items():
        assert isinstance(raw, str), (
            f"unit {uid}: stage-6 raw output is not a string ({type(raw).__name__})"
        )
        # Sanity: the raw string is JSON-shaped (the prompt asks for JSON)
        # but Stage 6 itself does NOT parse it.
        assert raw.lstrip().startswith("{"), (
            f"unit {uid}: stage-6 raw output is not JSON-shaped — "
            f"prompt contract regression?"
        )


# ═══════════════════════════════════════════════════════════════════════════
# S6-I5 — normalize_draft_value runs strictly after raw-text capture
# ═══════════════════════════════════════════════════════════════════════════

def test_S6_I5_dump_precedes_normalize_per_unit(baseline_run):
    """For every unit that reaches Stage 7 (normalize_draft_value), the
    Stage-6 dump_llm_output call MUST have happened earlier in event
    order.  Otherwise Stage 6 would be observing already-normalized
    text, which would mean Stage 7 logic had been pulled into the
    transport layer."""
    event_log = baseline_run["event_log"]
    seq_dump: dict[str, int] = {}
    seq_norm: dict[str, int] = {}
    for i, (kind, uid) in enumerate(event_log):
        if kind == "dump":
            seq_dump.setdefault(uid, i)
        else:
            seq_norm.setdefault(uid, i)
    assert seq_norm, "sanity: at least one normalize call should be recorded"
    for uid, norm_i in seq_norm.items():
        assert uid in seq_dump, (
            f"unit {uid}: normalize_draft_value ran but dump_llm_output never did "
            f"— Stage 6 transport was bypassed"
        )
        assert seq_dump[uid] < norm_i, (
            f"unit {uid}: normalize_draft_value ran before dump_llm_output "
            f"(dump@{seq_dump[uid]} vs norm@{norm_i}) — Stage 7 leaked into Stage 6"
        )


def test_S6_I5_normalize_receives_extracted_value_not_raw(baseline_run):
    """The first argument to ``normalize_draft_value`` is the JSON-extracted
    ``value`` field (Stage 7 has done ``json.loads`` already), not the raw
    ``full_text`` from Stage 6.  Pinned by checking that what Stage 7
    received equals the canned ``value`` field exactly — proving Stage 6
    did NOT pre-extract / pre-mutate before Stage 7's JSON parse."""
    normalize_calls = baseline_run["normalize_calls"]
    assert normalize_calls, "sanity: at least one normalize call expected"
    for uid, raw_value in normalize_calls:
        assert raw_value == _CANNED_VALUE, (
            f"unit {uid}: normalize received {raw_value!r}, expected the "
            f"unaltered canned value"
        )


# ═══════════════════════════════════════════════════════════════════════════
# S6-I6 — Debug dump (when enabled) matches raw_text exactly
# ═══════════════════════════════════════════════════════════════════════════

def test_S6_I6_debug_dump_file_matches_raw_text(baseline_run):
    """Disk-side check.  The on-disk artifact at
    ``debug_runs/<run_id>/06_llm_output/<uid>.txt`` is byte-identical to
    the canned response for every LLM call.  This pins the debug-export
    contract: the dump path is a passive copy, not a normalisation
    surface."""
    run_dir = baseline_run["run_dir"]
    call_uids = baseline_run["call_uids"]
    stage_dir = run_dir / "06_llm_output"
    assert stage_dir.is_dir()
    assert sorted(p.stem for p in stage_dir.glob("*.txt")) == sorted(call_uids)
    for uid in call_uids:
        path = stage_dir / f"{uid}.txt"
        assert path.read_text(encoding="utf-8") == _CANNED_RESPONSE, (
            f"unit {uid}: on-disk LLM output diverged from canned response"
        )


def test_S6_I6_one_dump_per_llm_call(baseline_run):
    """No double-dump.  Every LLM call produces exactly one debug-dump
    event.  A regression here would imply the editor calls
    ``dump_llm_output`` more than once per unit (or skips one)."""
    event_log = baseline_run["event_log"]
    dumps_per_uid: dict[str, int] = {}
    for kind, uid in event_log:
        if kind == "dump":
            dumps_per_uid[uid] = dumps_per_uid.get(uid, 0) + 1
    stub = baseline_run["stub_llm"]
    assert sum(dumps_per_uid.values()) == stub.call_count
    for uid, n in dumps_per_uid.items():
        assert n == 1, f"unit {uid}: dump_llm_output ran {n} times"


# ═══════════════════════════════════════════════════════════════════════════
# S6-I7 — Messages reaching the LLM are identical to Stage 5 output
# ═══════════════════════════════════════════════════════════════════════════

def test_S6_I7_llm_messages_equal_build_draft_prompt_output(baseline_run):
    """For every LLM call, the ``messages`` list passed to ``_llm.stream``
    is byte-equal to what ``build_draft_prompt`` returned moments
    earlier.  No re-templating, no role swap, no header injection
    between Stage 5 and Stage 6."""
    stub = baseline_run["stub_llm"]
    captured_prompts = baseline_run["captured_prompts"]
    assert len(stub.calls) == len(captured_prompts) == 99
    for i, (uid, expected_msgs) in enumerate(captured_prompts):
        actual_msgs = stub.calls[i]["messages"]
        assert actual_msgs == expected_msgs, (
            f"unit {uid}: messages reaching LLM diverged from Stage 5 output"
        )


def test_S6_I7_llm_messages_shape(baseline_run):
    """Every LLM call receives exactly two messages: ``[system, user]``.
    Pinned to lock the prompt-shape contract — a Stage-6 change that
    appended an assistant priming message (or stripped the system
    role) would silently shift the prompt model."""
    stub = baseline_run["stub_llm"]
    for i, call in enumerate(stub.calls):
        msgs = call["messages"]
        assert isinstance(msgs, list) and len(msgs) == 2, (
            f"call {i}: expected 2 messages, got {len(msgs)}"
        )
        assert msgs[0]["role"] == "system"
        assert msgs[1]["role"] == "user"


# ═══════════════════════════════════════════════════════════════════════════
# S6-I8 — Stage 6 mutates nothing (no prefix restore / no marker /
#          no numbering injection)
# ═══════════════════════════════════════════════════════════════════════════

def test_S6_I8_canned_markers_pass_through_to_stage7(baseline_run):
    """Stage 6 must not strip or rewrite the structural markers
    (``-``, ``○``, ``1.``) that the model emitted.  The canned
    response value carries all three deliberately; the value reaching
    Stage 7 (``normalize_draft_value``) must equal the canned value
    byte-for-byte.  Marker stripping / numbering removal is Stage 7's
    contract (see ``content_normalizer.py``), not Stage 6's."""
    normalize_calls = baseline_run["normalize_calls"]
    for uid, raw_value in normalize_calls:
        # The leading "- " marker, the "○ " marker, AND the "1. "
        # numbering must all survive the Stage-6 transport unmodified.
        assert raw_value.startswith("- ○ 1. "), (
            f"unit {uid}: Stage 6 mutated leading markers — got "
            f"{raw_value[:20]!r}"
        )
        assert raw_value == _CANNED_VALUE


def test_S6_I8_raw_text_carries_unmutated_markers(baseline_run):
    """Same invariant at the Stage-6 boundary: the on-disk LLM output
    txt also carries the markers verbatim.  This rules out any
    silent mutation between the stream iterator and the dump path."""
    llm_files = baseline_run["llm_files"]
    for uid, raw in llm_files.items():
        # Inside the JSON envelope the value field is intact.
        assert _CANNED_VALUE in raw, (
            f"unit {uid}: canned value missing from raw stage-6 text"
        )


def test_S6_I8_stage6_does_not_touch_preserved_prefix(baseline_run):
    """Sanity: the IR unit dict entering Stage 7 still carries its
    ``preserved.prefix`` (set at Stage 1).  Stage 6 must never have
    consumed / re-emitted it.  We re-check via the events stream
    rather than mutating IR — a defensive cross-check."""
    # The strongest guard is that all 99 raw_value entries equal the
    # canned value verbatim.  If Stage 6 had restored a prefix into
    # the value, raw_value would start with the unit's preserved
    # prefix, not "- ○ 1. ".
    normalize_calls = baseline_run["normalize_calls"]
    for uid, raw_value in normalize_calls:
        assert raw_value == _CANNED_VALUE, (
            f"unit {uid}: raw_value diverged from canned — Stage 6 may "
            f"have restored a preserved prefix"
        )


# ═══════════════════════════════════════════════════════════════════════════
# Stage-6 baseline self-check
# ═══════════════════════════════════════════════════════════════════════════

def test_S6_baseline_summary(baseline_run):
    """Aggregate check — failing this means at least one S6-I* invariant
    regressed.  Use the individual numbered tests to localise."""
    stub = baseline_run["stub_llm"]
    captured_prompts = baseline_run["captured_prompts"]
    normalize_calls = baseline_run["normalize_calls"]
    llm_files = baseline_run["llm_files"]
    fill_modes = baseline_run["fill_modes_seen"]

    # S6-I1
    assert stub.call_count == 99
    # S6-I2 — exact fill_mode breakdown
    assert fill_modes == {
        "llm_generate": 99,
        "direct_fill": 2,
        "template_fill": 3,
        "author_manual": 4,
        "skip": 16,
    }
    # S6-I3 / S6-I4 / S6-I6 — raw text capture
    assert len(llm_files) == 99
    assert all(v == _CANNED_RESPONSE for v in llm_files.values())
    # S6-I5 — every LLM call produced one normalize call
    assert len(normalize_calls) == 99
    # S6-I7 — captured prompts ≡ stub.calls messages
    assert len(captured_prompts) == 99
    for i, (uid, msgs) in enumerate(captured_prompts):
        assert stub.calls[i]["messages"] == msgs
    # S6-I8 — canned markers pass through
    for _uid, raw_value in normalize_calls:
        assert raw_value == _CANNED_VALUE

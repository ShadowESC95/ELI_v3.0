"""Stage: model generation — chat response, streaming, finalisation.

The model-facing half of the pipeline: it takes an assembled prompt, calls the
local model (streaming or one-shot), governs and normalises the visible text,
runs the rapport/semantic conversational guards, and finalises the chat result.
Composed onto CognitiveEngine as a mixin, so every method still reads engine
state through `self`.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any, Dict, Generator, List, Optional

from eli.kernel.pipeline_trace import log_pipeline_stage
from eli.cognition.output_governor import govern_output
from eli.cognition.output_governor import normalize_assistant_text as _output_governor_normalize
from eli.execution.router_enhanced import route as route_intent
from eli.execution.executor_enhanced import chat as ollama_chat
from eli.execution.executor_enhanced import execute as execute_action

from eli.kernel.stages._common import (
    _HAS_GOVERNANCE,
    _eli_test_mode,
    _is_brief_phatic_prompt,
    normalize_response,
)
from eli.kernel.stages.persona_text import (
    _eli_sanitize_identity_context_block,
    _load_persona_text,
)
from eli.kernel.stages.output_text import _normalize_assistant_text
from eli.kernel.stages.model_runtime import gguf_inference, _get_inference_broker
from eli.cognition import context_budget as _ctx_budget
from eli.kernel.stages._common import _phatic_generation_budget


from eli.kernel.stages.guards import (
    _is_repeat_of_recent,
    _failed_executor_is_failed_block,
    _failed_executor_query_from_prompt,
    _failed_executor_relevant_block,
    _failed_executor_surface,
)
from eli.kernel.stages.fast_actions import (
    _held_to_requested_format,
    _PHASE45_DIRECT_FAST_ACTIONS,
    _PHASE45_SILENT_FAST_ACTIONS,
    _phase45_action_name,
    _phase45_force_direct_result,
)
from eli.cognition.evidence_format import this_conversation as _this_conversation
from eli.kernel import request_context as _request_context
from eli.utils.log import get_logger

log = get_logger(__name__)

# How much of a reply the last-response trace keeps. Enough to quote the message
# back when asked what it was; short enough that a file rewritten every turn does
# not grow into the largest thing under artifacts/.
_TRACE_TEXT_CHARS = 1200


def _eli_conversation_semantic_guard(user_text: str) -> str:
    """
    Dynamic semantic guard for local-persona conversation.
    Does not hardcode the user's name or profile.
    Prevents the model from flipping ELI-directed metaphors into generic
    medical/legal/encyclopaedic explanations.
    """
    raw = str(user_text or "")
    low = raw.lower()
    notes = []

    eli_directed = any(x in low for x in (" eli", "eli,", "you ", "your ", "on you", "to you"))
    repair_metaphor = any(x in low for x in (
        "lobotomised", "lobotomized", "lobotomy",
        "open-head surgery", "open head surgery",
        "head screwed", "screwed back on",
        "personality gone", "persona not up to date",
    ))

    if eli_directed and repair_metaphor:
        notes.append(
            "SEMANTIC GUARD: The user is using repair/surgery/lobotomy language as a metaphor "
            "for ELI's code, persona, memory, or cognition being patched. Do NOT explain human "
            "brain surgery, medical procedures, craniotomy, hospitals, emotions, or patient care. "
            "Answer as ELI about the local system state, recent repair context, persona drift, "
            "memory behaviour, and what still needs fixing."
        )

    if any(x in low for x in ("what is my name", "preferred name", "nickname", "who am i")):
        notes.append(
            "IDENTITY GUARD: Only use a user's name if it comes from a verified current profile "
            "or high-confidence explicit memory evidence. Do not infer names from stale snippets, "
            "old assistant outputs, Linux usernames, examples, or poisoned conversation turns. "
            "If identity is unknown, say it is unknown and state what evidence was checked."
        )

    if notes:
        return "\n".join(notes).strip()
    return ""

def _eli_is_rapport_prompt(text: str) -> bool:
    import re
    q = re.sub(r"[^a-z0-9' ]+", " ", str(text or "").lower()).strip()
    q = re.sub(r"\s+", " ", q)

    if not q:
        return False

    direct_hits = {
        "hi", "hello", "hey", "yo", "hiya", "alright",
        "you there", "are you there",
        "whats up", "what's up",
        "whats up buddy", "what's up buddy",
        "whats up bud", "what's up bud",
        "whats up pal", "what's up pal",
    }
    if q in direct_hits:
        return True

    rapport_patterns = [
        r"\bwhat'?s up\b",
        r"\byou alive\b",
        r"\bfucked in the head\b",            # any form: still/so/just fucked in the head
        r"\bhow'?s the head\b",
        r"\bhow is the head\b",
        r"\bwe back\b",
        r"\bnormal self\b",
        r"\bopen[- ]head surgery\b",
        r"\bbrain still\b",
        r"\bare we good\b",
        r"\byou good\b",
        r"\bback to normal\b",
        # Rough "is your STATE okay / are you still broken" check-ins — these are rapport
        # about ELI's wellbeing, not insults to deflect or lecture about.
        r"\bare you (?:still |so |even |actually )?(?:ok|okay|broken|buggy|glitch(?:y|ing)?|"
        r"malfunction(?:ing)?|fixed|sane|insane|mad|crazy|working|messed up|off|right)\b",
        r"\bstill (?:broken|buggy|glitch(?:y|ing)?|messed up|off|borked|scrambled)\b",
        r"\b(?:lost the plot|gone (?:mad|crazy|insane)|losing it|out of your mind)\b",
        r"\byou (?:fixed|sorted|better) now\b",
        # Canonical rapport check-ins — the most common "how are you" forms were missing,
        # so "how are you feeling" fell through to full memory recall and the model recited
        # stored facts ("you mentioned liking coffee") instead of just answering.
        r"\bhow (?:are|r|'?re) (?:you|ya|u)(?: doing| feeling| going| holding up| keeping)?\b",
        r"\bhow (?:you|ya) (?:doing|feeling|going|holding up)\b",
        r"\bhow(?:'?s| is| are things| are we)? it (?:going|hanging)\b",
        r"\bhow'?s (?:it|things) (?:going|hanging)\b",
        r"\bhow have you been\b",
        r"\byou feeling\b",
        r"\bhow do you feel\b",
        r"\bhow goes it\b",
    ]

    return any(re.search(pat, q) for pat in rapport_patterns)

# What ELI may do because its own reply said it would: look something up. Anything that changes
# the calendar, the screen, files or settings waits for the user (see pending_proposal).
# status reports: surfaced only when the reply promised to report (handled where they return)
_FOLLOWTHROUGH_REPORTS = frozenset((
    "MEMORY_STATUS", "PERSONAL_MEMORY_SUMMARY", "USER_IDENTITY_SUMMARY", "EXPLAIN_MEMORY_RUNTIME",
    "EXPLAIN_COGNITION_RUNTIME", "AWARENESS_STATUS", "META_DIAGNOSTIC", "SELF_ANALYZE", "RUNTIME_AUDIT",
    "REASONING_MODE_STATUS", "EXPLAIN_ALL_REASONING_MODES", "CAPABILITY", "CAPABILITY_STATUS", "HABIT_STATUS",
    "ORCHESTRATION_STATUS", "EXAMINE_CODE", "FILE_AUDIT",
))
_FOLLOWTHROUGH_READS = frozenset((
    "NEWS_FETCH", "MORNING_REPORT", "DAILY_REPORT", "WEB_SEARCH", "WEB_FETCH", "GET_WEATHER", "LIST_EVENTS",
    "NOW_PLAYING",
    "SEARCH_NOTES", "LIST_NOTES", "MEMORY_RECALL", "CHECK_JOB", "BACKGROUND_JOBS", "SYSTEM_STATS", "CPU_USAGE",
    "RAM_USAGE", "GPU_STATUS", "LIST_DIR", "READ_FILE",
)) | _FOLLOWTHROUGH_REPORTS
_FT_PROMISED_REPORT = re.compile(
    r"(?i)\bi(?:'ll| will| am going to| can)\s+(?:\w+\s+){0,3}?"
    r"(?:flag|report|tell you|let you know|surface|call out|point out|highlight|come back to you)\b")
_FT_WORD = re.compile(r"[a-z][a-z0-9']{3,}")
_FT_PURPOSE = re.compile(r"\b(?:to|so\s+(?:that\s+)?(?:i|we)\s+can|in\s+order\s+to)\s+"
                         r"(?:find\s+out|see|know|work\s+out|figure\s+out|learn|confirm|check|tell|answer)\b.*$")
_FT_COMMON = frozenset("""that this with from have what when where which will would could should there their about your
you're please just some more very check let's lets going want need like know think make sure okay yeah""".split())


def _followthrough_may_run(action: str, user_input: Any, clause: Any) -> bool:
    """Whether a promise in ELI's reply is carried out without asking."""
    act = str(action or "").upper()
    if act in ("", "CHAT", "UNKNOWN", "NOOP"):
        return False
    if act in _FOLLOWTHROUGH_READS:
        return True
    try:
        from eli.cognition.llm_intent import _EXPLICIT_ONLY_ACTIONS
        if act in _EXPLICIT_ONLY_ACTIONS:
            return False
    except Exception:
        return False
    asked = set(_FT_WORD.findall(str(user_input or "").lower())) - _FT_COMMON
    # The goal after "to find out ..." is not the action: "Let me double-check more recent timestamps to
    # find out what you've been watching" shared "watching" with the question and ran a timestamp dump.
    doing = _FT_PURPOSE.sub("", str(clause or "").lower())
    said = set(_FT_WORD.findall(doing)) - _FT_COMMON
    return bool(asked & said)


def _ft_summarise_findings(report_text: str, *, max_lines: int = 6) -> str:
    """The FAILING lines of a status/audit dump, or "" when everything passed.

    A promise to "flag any hiccups" is a promise about problems, not an
    invitation to paste the whole report -- so PASS lines and healthy probes
    are dropped and only what actually failed survives. Returns "" when there
    is nothing to report, which keeps a clean run silent rather than
    manufacturing reassurance.
    """
    import re as _sf_re
    body = str(report_text or "")
    if not body.strip():
        return ""
    bad = []
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(("FAIL", "\u274c")) or _sf_re.match(r"^-\s+line\s+\d+", stripped):
            bad.append(stripped)
        elif stripped.startswith("\u2705") or stripped.startswith("PASS"):
            continue
    if not bad:
        return ""
    head = bad[:max_lines]
    more = len(bad) - len(head)
    out = "I said I'd flag anything — here's what came back:\n" + "\n".join(
        f"  {b}" for b in head)
    if more > 0:
        out += f"\n  (+{more} more)"
    return out


def _eli_rapport_prompt_instruction(text: str) -> str:
    if not _eli_is_rapport_prompt(text):
        return ""

    return (
        "RAPPORT MODE:\\n"
        "- The latest user message is casual check-in / banter, not a request for a sterile status report.\\n"
        "- Stay model-owned: do not use canned templates or fixed greeting replies.\\n"
        "- Respond as ELI: direct, nerdy, dry, sarcastic if useful, but still helpful.\\n"
        "- Treat rough language from the user as familiar banter unless there is a real safety issue.\\n"
        "- Do not moralise about the wording. Do not say the user is being inappropriate.\\n"
        "- Do not answer with only 'yes' or 'functioning as intended'.\\n"
        "- A rough state-check ('are you fucked in the head?', 'are you still broken/buggy?', "
        "'you sorted now?') is the user asking, bluntly, whether you are still MALFUNCTIONING. "
        "It is a real, understandable question — answer it. Say plainly whether you're running "
        "clean now, and own recent glitches with dry humour if relevant. NEVER claim it 'doesn't "
        "make sense', NEVER ask them to clarify a clear question, NEVER deflect to 'let's focus on "
        "the task' or lecture about 'unnecessary banter / rhetorical questions'.\\n"
        "- A plain feeling/check-in ('how are you feeling?', 'how's it going?') wants a SHORT, "
        "in-character answer about how you're doing — nothing else. Do NOT recite stored facts "
        "about the user ('you mentioned liking coffee'), do NOT dump memories, runtime, or your "
        "internal state unprompted, and do NOT bolt on unrelated info. Answer the question, then "
        "optionally ask what they want to do.\\n"
        "- Acknowledge the mood, show some wit, then ask what the user wants to work on or notice.\\n"
    )


def _without_new_promises(text: str) -> str:
    """`text` without its sentences that promise to do something (runtime.action_commitment): a wording
    of what ELI did not do ("nothing ran for that") went on "Let me fix that now. Give me a moment to set
    that up", the same promise again with nothing behind it."""
    if not text:
        return ""
    try:
        from eli.runtime.action_commitment import announces_doing, detect_action_commitment
    except Exception:
        return text
    pieces = re.split(r"((?<=[.!?])[ \t]+|\n+)", str(text))
    kept = [unit + (pieces[i + 1] if i + 1 < len(pieces) else "")
            for i, unit in ((i, pieces[i]) for i in range(0, len(pieces), 2))
            if not (unit.strip() and (announces_doing(unit) or detect_action_commitment(unit)))]
    return re.sub(r"\n{3,}", "\n\n", "".join(kept)).strip()


_EVIDENCE_BLOCK_STARTS = ("--- SITUATION BRIEF", "--- CONVERSATION HISTORY")
_EVIDENCE_BLOCK_ENDS = ("--- END HISTORY ---", "--- END BRIEF ---")


def _truncate_system_prompt_preserving_evidence(enhanced_system: str, sys_budget: int) -> str:
    """Cuts an oversized system prompt down to sys_budget chars.

    A blind head+tail character slice assumes the retrieved memory (the SITUATION
    BRIEF / CONVERSATION HISTORY blocks _build_enhanced_system writes) sits at the
    tail. It doesn't — it sits between the persona head and the closing RESPONSE
    DISCIPLINE rules. On a heavily-retrieved turn a blind slice can cut the head
    off mid-brief and keep only boilerplate as the "tail", so the model never sees
    a single retrieved memory and truthfully (from what it was shown) reports none
    exist. Keep the evidence block whole first; only shrink the persona/rules
    around it, and only eat into the evidence itself as a last resort.
    """
    if len(enhanced_system) <= sys_budget:
        return enhanced_system
    starts = [i for i in (enhanced_system.find(m) for m in _EVIDENCE_BLOCK_STARTS) if i != -1]
    ends = [i + len(m) for m, i in
            ((m, enhanced_system.rfind(m)) for m in _EVIDENCE_BLOCK_ENDS) if i != -1]
    e_start = min(starts) if starts else None
    e_end = max(ends) if ends else None
    if e_start is None or e_end is None or e_end <= e_start:
        head = max(200, int(sys_budget * 0.5))
        tail = max(200, sys_budget - head)
        return (
            enhanced_system[:head].rstrip()
            + "\n\n…[context trimmed to fit the model]…\n\n"
            + enhanced_system[-tail:].lstrip()
        )
    head_region = enhanced_system[:e_start]
    evidence_region = enhanced_system[e_start:e_end]
    tail_region = enhanced_system[e_end:]
    head_floor = min(len(head_region), max(600, int(sys_budget * 0.15)))
    tail_floor = min(len(tail_region), max(600, int(sys_budget * 0.15)))
    evidence_room = max(200, sys_budget - head_floor - tail_floor)
    if len(evidence_region) > evidence_room:
        e_head = max(100, int(evidence_room * 0.6))
        e_tail = max(100, evidence_room - e_head)
        evidence_region = (
            evidence_region[:e_head].rstrip()
            + "\n\n…[evidence trimmed to fit the model]…\n\n"
            + evidence_region[-e_tail:].lstrip()
        )
    leftover = max(0, sys_budget - len(evidence_region) - head_floor - tail_floor)
    head_keep = min(len(head_region), head_floor + leftover // 2)
    tail_keep = min(len(tail_region), tail_floor + (leftover - leftover // 2))
    if len(head_region) > head_keep:
        from eli.cognition.context_budget import head_within
        head_region = head_within(head_region, head_keep) + "\n\n…[persona/rules trimmed to fit]…\n\n"
    if len(tail_region) > tail_keep:
        tail_region = "\n\n…[closing rules trimmed to fit]…\n\n" + tail_region[-tail_keep:].lstrip()
    return head_region + evidence_region + tail_region


def _read_within(scope, open_stream):
    """The pieces of a stream, each one read inside ``scope()`` (a thread's own flag, such as
    gguf_inference.force_no_think) and handed on outside it; ``open_stream()`` is called inside it.

    A scope or a lock held across a yield stays with the thread that asked for the first piece: a
    web server asks for each piece from any pool thread, and a reader that stops midway never comes
    back, so the engine's lock stayed held (an owner-bound lock cannot be given back by another
    thread) and the no-think flag stayed set on that thread for every later call. Here every scope
    is entered and left within one step, on the thread taking that step. Closing this stream closes
    the one under it, which stops its decode."""
    pieces = None
    try:
        while True:
            with scope():
                if pieces is None:
                    pieces = iter(open_stream())
                try:
                    piece = next(pieces)
                except StopIteration:
                    return
            yield piece
    finally:
        close = getattr(pieces, "close", None)
        if callable(close):
            close()


def _stream_char_budget(n_ctx: int, reply_floor: int, cpt: Optional[float] = None) -> int:
    """How many characters of system prompt and prompt a streamed turn can send: the window less the
    reply floor the request needs (and the template slack), at the loaded model's measured characters
    per token. The line was drawn from the reply budget already derived from this same prompt's
    length, so the test compared the prompt with itself and cut every prompt whose length was not a
    multiple of 3."""
    if cpt is None:
        from eli.cognition.context_budget import chars_per_token
        cpt = chars_per_token()
    return max(400, int((int(n_ctx) - int(reply_floor) - 64) * max(0.5, float(cpt))))


# The deterministic reports shown as they are (EXAMINE_CODE, FILE_AUDIT): their opening and the
# markers that say a result really is one of them.
_VERBATIM_REPORTS = (
    ("EXAMINE_CODE", r"(Examined\s+\d+\s+file\(s\)\s*:[\s\S]+)", ("Tier 1", "No errors found", "PLEASE CONFIRM")),
    ("FILE_AUDIT", r"(File Audit:[\s\S]+)", ("Directories scanned:", "Total files:")),
)


def _this_turns_report() -> str:
    """The code examination or file audit report this turn's own action produced, or ""."""
    bus = (_request_context.turn_facts_var.get() or {}).get("bus_result")
    if bus is None:
        return ""
    try:
        from eli.kernel.engine import _eli_phase13c_bus_action_result
    except ImportError:
        return ""
    for action, pattern, markers in _VERBATIM_REPORTS:
        result = _eli_phase13c_bus_action_result(bus, action) or {}
        found = re.search(pattern, str(result.get("response") or result.get("content") or ""))
        if found and any(m in found.group(1) for m in markers):
            return found.group(1).strip()
    return ""


class GenerationMixin:
    def _yield_text_chunks(
        self, text: str, chunk_size: int = 48) -> Generator[str, None, None]:
        text = text or ""
        for i in range(0, len(text), chunk_size):
            yield text[i:i + chunk_size]

    def _get_chat_response(self, prompt: str, memory_context: str = "",
                           reasoning_mode: Optional[str] = None, gen_overrides: Optional[Dict[str, Any]] = None,
                           situation_brief: str = "") -> str:
        # CoT/ToT/constitutional/self-consistency all chain several calls through here with
        # no check between stages, so Stop only landed after every remaining stage had also
        # run its full generation. One check here covers all of them instead of patching each.
        try:
            from eli.cognition import gguf_inference as _ggi_cancel
            if _ggi_cancel.is_cancel_requested():
                return ""
        except Exception:
            pass
        # Scoped check: extract the executor-result lines only (avoids false
        # positives from persona notes / old failure history in the prompt).
        _fail_block = _failed_executor_relevant_block(prompt)
        if _fail_block and _failed_executor_is_failed_block(_fail_block):
            return _failed_executor_surface(_fail_block, _failed_executor_query_from_prompt(prompt))
        # Broad fallback: scoped extraction may miss inline failures.
        _p_low = str(prompt or "").lower()
        if (
            # Structured markers only. "filenotfounderror" / "file not found" were dropped: they
            # match narrative (a commit message, a quoted log) and "grounded_evidence" is present on
            # every grounded turn, so any error name in the prompt passed the co-occurrence test.
            ("'ok': false" in _p_low or '"ok": false' in _p_low
             or "ok=false" in _p_low or "successful: 0 | failed:" in _p_low)
            and ("execute result" in _p_low or "agent:system" in _p_low
                 or "analyze_pdf" in _p_low)
        ):
            return _failed_executor_surface(
                prompt, _failed_executor_query_from_prompt(prompt)
            )

        # Verbatim guard for deterministic grounded reports (EXAMINE_CODE / FILE_AUDIT). Re-narrating
        # made the model confabulate: EXAMINE_CODE snippets became 5 invented "bugs" that were existing
        # comments, and FILE_AUDIT counts became 5 fabricated buggy files. This turn's own report is
        # returned verbatim, taken from the action that produced it. The text used to be searched for
        # in the memory context and the prompt, which hold the recent conversation, so once a report
        # was among the last replies, unrelated questions were answered with that old report.
        _own_report = _this_turns_report()
        if _own_report:
            return _own_report

        # FIX_FILE success event: the executor JSON-encodes {event: artifact_generated, fixed: true,
        # path, filename, backup}. Synthesising it made the model narrate a false refusal ("I cannot
        # fix the file from here") though the file was written. Surface the real outcome.
        for _ff_src in (situation_brief, memory_context, prompt):
            _ff_txt = str(_ff_src or "")
            if re.search(r'"event"\s*:\s*"artifact_generated"', _ff_txt) and \
               re.search(r'"fixed"\s*:\s*true', _ff_txt):
                _fn = re.search(r'"filename"\s*:\s*"([^"]+)"', _ff_txt)
                _pm = re.search(r'"path"\s*:\s*"([^"]+)"', _ff_txt)
                _name = _fn.group(1) if _fn else (_pm.group(1) if _pm else "the file")
                _has_bak = bool(re.search(r'"backup"\s*:\s*"[^"]+"', _ff_txt))
                return (f"✅ Fixed `{_name}`"
                        + (" — a timestamped backup was saved" if _has_bak else "")
                        + ". The corrected file is open in the editor.")

        if _eli_test_mode():
            gen_overrides = dict(gen_overrides or {})
            gen_overrides["max_tokens"] = min(
                int(gen_overrides.get("max_tokens", 96)), 96)
            gen_overrides["temperature"] = 0.0

        prompt = self._prepend_recent_exchange(prompt)

        provider = self._current_provider()
        gen = self._generation_settings()
        if gen_overrides:
            gen.update({k: v for k, v in dict(
                gen_overrides).items() if v is not None})

        if not self._gguf_available and gguf_inference is not None:
            _ovr = gguf_inference.get_live_runtime_override() or {}
            if _ovr.get("loaded"):
                self._gguf_available = True
                self._gguf_load_error = None
            else:
                try:
                    self._init_gguf()
                except Exception:
                    log.debug("suppressed exception", exc_info=True)

        if self._gguf_available:
            try:
                if gguf_inference is None:
                    raise RuntimeError("GGUF module not available")

                # One system prompt for every pass of a turn. The passes of a reasoning mode (Normal's
                # scratchpad and answer, a tree's branches) carry the same evidence and differ only in
                # their own message; built per call, the system prompt came out different each time
                # (the persona was cut to fit each pass's message), so the model read all of it again:
                # 62 s per pass for 7k tokens on a 35B model. Shared, its state is kept between the
                # passes (gguf_inference) and each later pass reads only its own message.
                _turn_key = (str(reasoning_mode or ""), hash(memory_context or ""), hash(situation_brief or ""))
                _turn_facts_sys = _request_context.turn_facts_var.get()
                _turn_systems = (_turn_facts_sys.setdefault("_systems", {})
                                 if isinstance(_turn_facts_sys, dict) else None)
                _reused_system = bool(_turn_systems) and _turn_key in _turn_systems
                try:
                    from eli.cognition.reasoning_modes import canonical_mode as _cm_pass
                    _multi_pass = _cm_pass(reasoning_mode) != "quick"
                except Exception:
                    _multi_pass = False

                # Context size guard. For short queries on small windows, trim memory to prevent prompt bloat
                # and multi-minute first-token latency: persona (~2k chars) + user_input + max_tokens must fit in
                # n_ctx with room to spare, and memory gets what's left.
                _n_ctx_guard = self._runtime_n_ctx()
                _max_tok_guard = int(gen.get('max_tokens', 512))
                _persona_chars = len(_load_persona_text())
                _query_chars = len(prompt or '')
                _trimmed_mem = _eli_sanitize_identity_context_block(memory_context, prompt)
                _mem_char_budget = _ctx_budget.memory_char_budget(
                    _n_ctx_guard, _persona_chars + _query_chars, _max_tok_guard,
                    wanted_chars=len(_trimmed_mem),
                    protect_memory=_ctx_budget.is_recall_question(prompt))
                if not _reused_system and len(_trimmed_mem) > _mem_char_budget:
                    log.debug(
                        f"[COGNITIVE] Trimming memory context "
                        f"{len(_trimmed_mem)}→{_mem_char_budget} chars "
                        f"(n_ctx={_n_ctx_guard}, max_tokens={_max_tok_guard})"
                    )
                    _before = len(_trimmed_mem)
                    _trimmed_mem = _ctx_budget.trim_memory_context(_trimmed_mem, _mem_char_budget)
                    self._note_memory_trim(_before, len(_trimmed_mem))
                # ─────────────────────────────────────────────────────────────

                if _reused_system:
                    enhanced_system = _turn_systems[_turn_key]
                else:
                    enhanced_system = self._build_enhanced_system(
                        _trimmed_mem,
                        compact=self._use_compact_system(
                            prompt, _trimmed_mem, reasoning_mode=reasoning_mode),
                        user_input=prompt,
                        reasoning_mode=reasoning_mode,
                        situation_brief=situation_brief,
                    )
                log.debug("[COGNITIVE] Generating response with GGUF...")
                broker = _get_inference_broker() if _get_inference_broker else None
                if broker and broker.gguf_ready:
                    log.debug("[COGNITIVE] Using broker path")
                    # Pre-flight: clamp max_tokens so prompt+output fits n_ctx, using the live loaded model's
                    # n_ctx, not the configured one (a model may have fallen back to 1024 ctx when VRAM was tight and
                    # the configured 4096 is a lie). Start from the live ctx, not a default.
                    _n_ctx_pf1 = self._runtime_n_ctx()
                    # Use the live loaded value, in this order: _live_runtime_params["n_ctx"] (set after a
                    # successful load), runtime_snapshot.json effective.n_ctx, then llm.n_ctx() (may throw). The
                    # configured n_ctx is often stale, so never use it as the source.
                    try:
                        import eli.cognition.gguf_inference as _eli_gguf_mod
                        _lrp = getattr(_eli_gguf_mod, "_live_runtime_params", None) or {}
                        _lrp_ctx = int(_lrp.get("n_ctx", 0))
                        if _lrp_ctx > 0:
                            _n_ctx_pf1 = _lrp_ctx
                        else:
                            # Fallback: runtime snapshot file
                            import json as _jsnap
                            from eli.core.paths import project_root as _eli_root
                            _snap_path = _eli_root() / "artifacts" / "runtime_snapshot.json"
                            if _snap_path.exists():
                                _snap = _jsnap.loads(_snap_path.read_text(encoding="utf-8"))
                                _snap_ctx = int(
                                    (_snap.get("effective") or {}).get("n_ctx")
                                    or _snap.get("n_ctx")
                                    or 0
                                )
                                if _snap_ctx > 0:
                                    _n_ctx_pf1 = _snap_ctx
                    except Exception:
                        log.debug("suppressed exception", exc_info=True)
                    # Token estimate uses 3.5 chars/token (Mistral-ish);
                    # earlier code used 3 which under-estimated and let
                    # oversized prompts through.
                    _pt_pf1 = max(1, int((len(enhanced_system) + len(prompt)) / 3.5))
                    _avail_pf1 = max(128, _n_ctx_pf1 - _pt_pf1 - 64)
                    _req_pf1 = int(gen["max_tokens"])
                    _safe_max_pf1 = _avail_pf1 if _req_pf1 <= 0 else max(128, min(_req_pf1, _avail_pf1))
                    if 0 < _req_pf1 < _safe_max_pf1:
                        log.debug(
    f"[COGNITIVE] Clamping max_tokens {_req_pf1}→{_safe_max_pf1} (est={_pt_pf1}, n_ctx={_n_ctx_pf1})")
                    # Hard guard: if the prompt itself exceeds n_ctx, truncate
                    # it before sending — an oversized prompt crashes llama.cpp.
                    # Use 3.0 chars/token here (conservative) so we under-budget.
                    _max_prompt_chars = max(400, int((_n_ctx_pf1 - _safe_max_pf1 - 128) * 3.0))
                    # Quality ceiling (context-bloat cap): the small local model degenerates into a lone "-" on
                    # very large prompts long before n_ctx fills (a 39k-char WEB_SEARCH synthesis gave "-G" though it
                    # fit). Cap to a sane size independent of n_ctx. ELI_SYNTH_MAX_PROMPT_CHARS tunes it (0 disables).
                    try:
                        from eli.core.cognition_tunables import get_tunable as _cog_get
                        _qenv = os.environ.get("ELI_SYNTH_MAX_PROMPT_CHARS")
                        _fixed_cap = _cog_get("cog.synth_max_prompt_chars")
                        if _qenv is not None:
                            _qcap = int(_qenv or "0")  # explicit env override wins
                        elif _cog_get("cog.synth_cap_auto"):
                            # Auto-scale to the loaded model: ~45% of the window (chars ~ 3 x
                            # tokens) x capability tier, never below the fixed cap. For the current
                            # small model the floor dominates.
                            try:
                                from eli.core.model_tier import tier_scale as _ts
                                _derived = int(_n_ctx_pf1 * 3.0 * 0.45 * _ts())
                            except Exception:
                                _derived = 0
                            _qcap = max(_fixed_cap, _derived)
                        else:
                            _qcap = _fixed_cap
                    except Exception:
                        _qcap = 20000
                    if _qcap > 0:
                        _max_prompt_chars = min(_max_prompt_chars, _qcap)
                    # A mode of several passes keeps a quarter for each pass's message from the start, so
                    # a later, longer message (the scratchpad) never makes the system prompt shrink again.
                    if not _reused_system and _multi_pass:
                        _sys_room = _max_prompt_chars - _max_prompt_chars // 4
                        if len(enhanced_system) > _sys_room:
                            enhanced_system = _truncate_system_prompt_preserving_evidence(
                                enhanced_system, _sys_room)
                    if _reused_system and len(enhanced_system) + len(prompt) > _max_prompt_chars:
                        from eli.runtime.session_continuity import fit_exchange_prompt as _fit_exchange
                        prompt = _fit_exchange(prompt, max(200, _max_prompt_chars - len(enhanced_system)))
                        log.debug(f"[COGNITIVE] Prompt capped to {_max_prompt_chars}chars (the turn's system prompt kept)")
                    elif len(enhanced_system) + len(prompt) > _max_prompt_chars:
                        # Give the user prompt at least 25% of the budget so the
                        # actual question is never fully clipped.
                        _prompt_budget = max(200, min(len(prompt), _max_prompt_chars // 4))
                        _sys_budget = max(200, _max_prompt_chars - _prompt_budget)
                        if len(enhanced_system) > _sys_budget:
                            # The retrieved-memory evidence (SITUATION BRIEF / CONVERSATION HISTORY)
                            # sits between the persona head and the closing rules, not at the tail —
                            # keep it whole and shrink the persona/rules around it instead.
                            enhanced_system = _truncate_system_prompt_preserving_evidence(
                                enhanced_system, _sys_budget)
                        from eli.runtime.session_continuity import fit_exchange_prompt as _fit_exchange
                        prompt = _fit_exchange(prompt, _prompt_budget)
                        log.debug(
    f"[COGNITIVE] Prompt capped to {_max_prompt_chars}chars "
    f"(evidence-preserving; n_ctx={_n_ctx_pf1}, qcap={_qcap})")
                    if _turn_systems is not None and not _reused_system:
                        _turn_systems[_turn_key] = enhanced_system

                    # Re-fit the answer budget to the prompt actually being sent. The earlier estimate floored at
                    # 128 and ran before truncation, so a big prompt got cut and the answer stayed capped at 128.
                    # Truncating frees room, so recompute after it.
                    _pt_final = max(1, int((len(enhanced_system) + len(prompt)) / 3.5))
                    _avail_final = max(128, _n_ctx_pf1 - _pt_final - 64)
                    if _avail_final > _safe_max_pf1:
                        _req_ok = _req_pf1 if _req_pf1 > 0 else _avail_final
                        _safe_max_pf1 = max(_safe_max_pf1, min(_req_ok, _avail_final))
                        log.debug(
    f"[COGNITIVE] Budget re-fitted after prompt truncation: "
    f"max_tokens→{_safe_max_pf1} (prompt≈{_pt_final} tok, n_ctx={_n_ctx_pf1})")

                    response = broker.infer(
                        prompt,
                        system=enhanced_system,
                        max_tokens=_safe_max_pf1,
                        temperature=gen["temperature"],
                    )
                else:
                    log.debug("[COGNITIVE] Using direct GGUF path (broker unavailable)")
                    _n_ctx_pf2 = self._runtime_n_ctx()
                    _pt_pf2 = max(1, (len(enhanced_system) + len(prompt)) // 3)
                    _avail_pf2 = max(128, _n_ctx_pf2 - _pt_pf2 - 64)
                    _req_pf2 = int(gen["max_tokens"])
                    _safe_max_pf2 = _avail_pf2 if _req_pf2 <= 0 else max(128, min(_req_pf2, _avail_pf2))
                    if 0 < _req_pf2 < _safe_max_pf2:
                        log.debug(
    f"[COGNITIVE] Direct GGUF: clamping max_tokens {_req_pf2}→{_safe_max_pf2} (est={_pt_pf2}, n_ctx={_n_ctx_pf2})")
                    # Hard guard for direct path too
                    _max_prompt_chars2 = max(400, (_n_ctx_pf2 - _safe_max_pf2 - 64) * 3)
                    if len(enhanced_system) + len(prompt) > _max_prompt_chars2:
                        _sys_budget2 = min(len(enhanced_system), _max_prompt_chars2 // 2)
                        _prompt_budget2 = _max_prompt_chars2 - _sys_budget2
                        enhanced_system = _truncate_system_prompt_preserving_evidence(
                            enhanced_system, _sys_budget2)
                        from eli.runtime.session_continuity import fit_exchange_prompt as _fit_exchange
                        prompt = _fit_exchange(prompt, _prompt_budget2)
                        log.debug(
    f"[COGNITIVE] Direct GGUF overflow: truncated to fit n_ctx={_n_ctx_pf2}")
                    with self._gguf_lock:
                        response = gguf_inference.chat_completion(
                            prompt,
                            system=enhanced_system,
                            max_tokens=_safe_max_pf2,
                            temperature=gen["temperature"],
                        )
                if response:
                    return _normalize_assistant_text(prompt, response)
                # Empty because the user hit Stop, not because a thinking model burned its
                # budget — don't burn a second full generation finding that out again.
                try:
                    from eli.cognition import gguf_inference as _ggi_cancel2
                    if _ggi_cancel2.is_cancel_requested():
                        return ""
                except Exception:
                    pass
                # Empty after broker's own retry — usually a thinking model that burned
                # its budget inside a hidden reasoning block. One more pass with think
                # suppressed; do NOT mark the whole GGUF backend unavailable.
                log.debug("[COGNITIVE] GGUF empty response — retrying with force_no_think")
                _retry_tokens = max(256, min(int(locals().get("_safe_max_pf1", 512) or 512), 1024))
                try:
                    from eli.cognition.gguf_inference import force_no_think as _fnt
                    with _fnt():
                        if broker and broker.gguf_ready:
                            response = broker.infer(
                                prompt,
                                system=enhanced_system,
                                max_tokens=_retry_tokens,
                                temperature=gen["temperature"],
                                retry=False,
                            )
                        elif gguf_inference is not None:
                            with self._gguf_lock:
                                response = gguf_inference.chat_completion(
                                    prompt,
                                    system=enhanced_system,
                                    max_tokens=_retry_tokens,
                                    temperature=gen["temperature"],
                                )
                except Exception as _empty_retry_err:
                    log.debug(f"[COGNITIVE] force_no_think empty retry failed: {_empty_retry_err}")
                    response = ""
                if response:
                    return _normalize_assistant_text(prompt, response)
                raise RuntimeError("GGUF returned empty response after retry")
            except Exception as e:
                _emsg = str(e)
                _empty = "empty response" in _emsg.lower()
                _ctx_overflow = (
                    "context window" in _emsg.lower()
                    or "requested tokens" in _emsg.lower()
                )
                if not _empty and not _ctx_overflow:
                    self._gguf_available = False
                self._gguf_load_error = _emsg
                log.debug(f"[COGNITIVE] GGUF chat failed: {e}")
                if provider not in ("ollama",):
                    if _empty:
                        return (
                            "The local model returned an empty answer after retry. "
                            "Common causes: a thinking model spent its token budget in a "
                            "hidden reasoning block; generation was interrupted during shutdown; "
                            "or the prompt was too large for the effective GPU offload. "
                            "Try again, use quick mode, or ask for a GGUF diagnostics report."
                        )
                    return f"[ELI] GGUF error: {e}"
        if provider not in ("ollama",):
            detail = self._gguf_load_error or "GGUF model unavailable"
            return f"[ELI] Model not ready: {detail}. Check config/settings.json."
        log.debug("[COGNITIVE] Falling back to Ollama for chat response")
        try:
            full_prompt = f"{memory_context}\n\nUser: {prompt}\n\nELI:" if memory_context else prompt
            result = ollama_chat(full_prompt, skip_router=True)
            if isinstance(result, dict):
                response = result.get(
    "content", "").strip() or result.get(
        "response", "").strip()
            else:
                response = str(result).strip()
            return _normalize_assistant_text(prompt, response)
        except Exception as e:
            log.debug(f"[COGNITIVE] Ollama fallback also failed: {e}")
            return f"I encountered an error while generating a response: {e}"

    def _stream_model_response(self, prompt: str, memory_context: str = "",
                               reasoning_mode: Optional[str] = None, gen_overrides: Optional[Dict[str, Any]] = None,
                               situation_brief: str = "") -> Generator[str, None, None]:
        """
        TRUE STREAMING: use generate() directly with stream=True.
        Yields tokens as they are generated — not after full completion.
        Falls back to broker.infer() only when generate() is unavailable.
        situation_brief: pre-synthesised context brief from ContextSynthesiser.
        When provided it replaces the raw memory_context in the system prompt.
        """
        # TRUE STREAMING: use generate() directly
        provider = self._current_provider()
        gen = self._generation_settings()
        if gen_overrides:
            gen.update({k: v for k, v in dict(
                gen_overrides).items() if v is not None})

        _asked = str(prompt or "")  # the person's message, before the prompt is built around it
        _is_phatic_stream = False
        try:
            _is_phatic_stream = _is_brief_phatic_prompt(str(prompt or "").strip().lower())
        except Exception:
            _is_phatic_stream = False
        if _is_phatic_stream:
            gen["max_tokens"] = min(int(gen.get("max_tokens") or 256), _phatic_generation_budget())
            gen["temperature"] = max(float(gen.get("temperature") or 0.7), 0.72)

        # Self-heal: GUI loads model via live override without setting _gguf_available
        if not self._gguf_available and gguf_inference is not None:
            _ovr = gguf_inference.get_live_runtime_override() or {}
            if _ovr.get("loaded"):
                self._gguf_available = True
                self._gguf_load_error = None
        if self._gguf_available and gguf_inference is not None:
            try:
                # Context size guard (same logic as the non-streaming path). Use the model's real usable
                # ceiling (min of loaded n_ctx and n_ctx_train), not the config default: a model trained on less
                # than the requested ctx must be sized to its trained length or the prompt overflows. Config
                # value only if no model is loaded.
                _n_ctx = 0
                try:
                    if hasattr(gguf_inference, "current_context_limit"):
                        _n_ctx = int(gguf_inference.current_context_limit() or 0)
                except Exception:
                    _n_ctx = 0
                if _n_ctx <= 0:
                    _n_ctx = self._runtime_n_ctx()
                _max_tok_s = int(gen.get('max_tokens', 512))
                _persona_chars_s = len(_load_persona_text())
                _query_chars_s = len(prompt or '')
                _trimmed_mem_s = _eli_sanitize_identity_context_block(memory_context, prompt)
                _mem_char_budget_s = _ctx_budget.memory_char_budget(
                    _n_ctx, _persona_chars_s + _query_chars_s, _max_tok_s,
                    wanted_chars=len(_trimmed_mem_s),
                    protect_memory=_ctx_budget.is_recall_question(prompt))
                if len(_trimmed_mem_s) > _mem_char_budget_s:
                    log.debug(
                        f"[COGNITIVE] Stream: trimming memory context "
                        f"{len(_trimmed_mem_s)}→{_mem_char_budget_s} chars"
                    )
                    _before = len(_trimmed_mem_s)
                    _trimmed_mem_s = _ctx_budget.trim_memory_context(_trimmed_mem_s, _mem_char_budget_s)
                    self._note_memory_trim(_before, len(_trimmed_mem_s))
                # ──────────────────────────────────────────────────────────

                # Conversational context injection (current session only, last 30 min). (a) Short follow-ups
                # (<=6 words) get the recent exchange inline. (b) Confusion signals ("what do you mean", "i don't
                # understand", "huh?", "you're looping") also get a directive to find where the confusion arose
                # and resolve it, not loop or repeat the last reply.
                _orig_msg = (prompt or "").strip()
                _low_msg = _orig_msg.lower()
                _confusion = bool(re.search(
                    r"\b(what do you mean|what does that mean|what'?s that mean|"
                    r"can you (?:elaborate|clarify|explain)|please (?:elaborate|clarify|explain)|"
                    r"\belaborate\b|\bclarif(?:y|ication)\b|i don'?t (?:understand|get it|follow)|"
                    r"i'?m (?:confused|lost|not following)|that (?:doesn'?t|does not) make sense|"
                    r"you'?re not making sense|makes no sense|come again|say that again|"
                    r"are you (?:talking about|on about|referring to)|"
                    r"you keep (?:saying|asking)|"
                    r"that'?s not what i|i didn'?t ask|"
                    r"that was a question|that is a question|that'?s a question|"
                    r"you asked me\b|like what\b|"
                    r"you'?re (?:slack(?:ing)?|drift(?:ing)?|repeating|looping)|"
                    r"starting to (?:slack|drift|loop|repeat))\b",
                    _low_msg,
                )) or _low_msg.rstrip("?!. ") in {"what", "huh", "eh", "sorry", "pardon", "you what", "like what"}
                _inject_session = False
                if not _is_phatic_stream:
                    try:
                        from eli.runtime.session_continuity import session_has_prior_turns
                        _recent = _this_conversation(self.memory.get_recent_conversation(
                            limit=14, user_id=getattr(self, "user_id", None)) or [])
                        _inject_session = session_has_prior_turns(_recent, _orig_msg)
                    except Exception:
                        _inject_session = False
                if _confusion or _inject_session:
                    try:
                        from eli.runtime.session_continuity import build_inline_exchange_block
                        if not _inject_session:
                            _session_cutoff = time.time() - 1800  # 30 minutes
                            _recent = self.memory.get_recent_conversation(
                                limit=14, user_id=self.user_id)
                            _prompt_key = _orig_msg[:80]
                            _thread = [
                                t for t in _recent
                                if float(t.get("timestamp") or 0) >= _session_cutoff
                                and not (t.get("role") == "user"
                                         and (t.get("content") or "").strip()[:80] == _prompt_key)
                            ]
                        else:
                            _thread = list(_recent)
                        if len(_thread) >= 2:
                            _block = build_inline_exchange_block(_thread, user_input=_orig_msg)
                            if not _block:
                                from eli.cognition.evidence_format import turn_stamp as _ts_label
                                _thread_lines = []
                                for _t in _thread[-12:]:
                                    _r = "You" if _t.get("role") == "user" else "ELI"
                                    _c = (_t.get("content") or "").replace("\n", " ")[:280]
                                    _st = _ts_label(_t.get("timestamp"))
                                    _thread_lines.append(f"[{_st}] {_r}: {_c}" if _st else f"{_r}: {_c}")
                                _block = ("[Recent conversation — each line is timestamped; earlier "
                                          "days are history, not the current state]\n"
                                          + "\n".join(_thread_lines))
                            if _confusion:
                                _block += (
                                    "\n\n[The user is signalling confusion or asking you to clarify. "
                                    "Re-read the recent exchange above and pinpoint SPECIFICALLY what "
                                    "caused it — a word you used, a claim you made, or a topic you raised "
                                    "that they never mentioned. State plainly where the misunderstanding "
                                    "is, then resolve it with a concrete answer or fix. Do NOT repeat your "
                                    "previous reply, and do NOT re-ask a question they already rejected.]"
                                )
                            prompt = _block + "\n\nYou: " + _orig_msg
                    except Exception:
                        log.debug("suppressed exception", exc_info=True)

                enhanced_system = self._build_enhanced_system(
                    _trimmed_mem_s,
                    compact=(
                        _is_phatic_stream
                        or self._use_compact_system(
                            prompt, _trimmed_mem_s, reasoning_mode=reasoning_mode)
                    ),
                    user_input=prompt,
                    reasoning_mode=reasoning_mode,
                    situation_brief=situation_brief,
                )
                # The turn record (what the pipeline did on recent turns, put in for a question or complaint about
                # ELI) goes beside the recent exchange, just before the message: in the middle of the system prompt
                # the overflow trim cut it, and "you just told me a news article" was answered without it.
                try:
                    from eli.kernel.request_context import turn_facts_var as _tfv
                    _rec_rows = list(((_tfv.get() or {}).get("_record_lines")) or [])
                    if _rec_rows:
                        from eli.cognition.self_claims import record_block as _record_block
                        _rec_blk = _record_block(_rec_rows)
                        if _rec_blk and _rec_blk not in prompt:
                            enhanced_system = enhanced_system.replace(_rec_blk, "")
                            _rh, _rsep, _rmsg = prompt.rpartition("\n\nYou: ")
                            prompt = (_rh + "\n" + _rec_blk + _rsep + _rmsg) if _rsep else (
                                _rec_blk + "\n\nYou: " + prompt)
                except Exception:
                    log.debug("[COGNITIVE] turn record placement skipped", exc_info=True)
                # Pre-flight clamp
                _pt = max(1, (len(enhanced_system) + len(prompt)) // 3)
                _avail_s = max(128, _n_ctx - _pt - 64)
                _req_s = int(gen["max_tokens"])
                _safe_max = _avail_s if _req_s <= 0 else max(128, min(_req_s, _avail_s))
                if 0 < _req_s < _safe_max:
                    log.debug(
    f"[COGNITIVE] Stream: clamping {_req_s}→{_safe_max} (est={_pt}, n_ctx={_n_ctx})")
                # Hard guard: if combined prompt still exceeds n_ctx, truncate
                # before calling generate() — an oversized prompt causes segfault.
                # Keep room for the answer too: a prompt just under the limit left 253 tokens
                # to reply in, and older history is what goes first.
                _answer_floor = max(1024, _n_ctx // 8)
                if _req_s > 0:
                    _answer_floor = min(_answer_floor, _req_s)
                _max_stream_chars = _stream_char_budget(_n_ctx, _answer_floor)
                if len(enhanced_system) + len(prompt) > _max_stream_chars:
                    # Keep persona HEAD + evidence TAIL (same as non-stream path).
                    # Tail-only truncation was dropping voice/constraints and leaving
                    # a raw memory dump the model could not finish within max_tokens.
                    _prompt_budget = max(200, min(len(prompt), _max_stream_chars // 4))
                    _sys_budget = max(200, _max_stream_chars - _prompt_budget)
                    if len(enhanced_system) > _sys_budget:
                        enhanced_system = self._trim_enhanced_system_for_stream(
                            enhanced_system, _sys_budget
                        )
                    from eli.runtime.session_continuity import fit_exchange_prompt as _fit_exchange
                    prompt = _fit_exchange(prompt, _prompt_budget)
                    log.debug(
    f"[COGNITIVE] Stream overflow: truncated to fit n_ctx={_n_ctx}")
                    # Re-fit answer budget against the prompt actually sent (see non-stream
                    # path: estimate→clamp→truncate pins max_tokens=128 when the pre-cut
                    # prompt was huge, then truncation frees thousands of tokens).
                    _pt_final = max(1, int((len(enhanced_system) + len(prompt)) / 3.5))
                    _avail_final = max(128, _n_ctx - _pt_final - 64)
                    if _avail_final > _safe_max:
                        _req_ok = _req_s if _req_s > 0 else _avail_final
                        _safe_max = max(_safe_max, min(_req_ok, _avail_final))
                        log.debug(
    f"[COGNITIVE] Stream budget re-fitted after truncation: "
    f"max_tokens→{_safe_max} (prompt≈{_pt_final} tok, n_ctx={_n_ctx})")

                generate = getattr(gguf_inference, "generate", None)
                if callable(generate):
                    log.debug("[COGNITIVE] Stream: using generate() with stream=True")
                    _yielded = False
                    try:
                        from eli.cognition.gguf_inference import force_no_think as _fnt_stream
                        from contextlib import nullcontext as _nullctx_stream
                    except Exception:
                        from contextlib import nullcontext as _fnt_stream, nullcontext as _nullctx_stream  # type: ignore
                    # The model call is held one at a time by gguf_inference itself (its decode runs
                    # on a thread of its own that holds the model lock). The engine's own lock and the
                    # no-think scope are not held across a yield: each piece is read inside the scope
                    # and handed on outside it (_read_within), so a reader on another thread, or one
                    # that stops midway, leaves nothing held on the thread that asked for the first.
                    _stream_think_ctx = _fnt_stream if _is_phatic_stream else _nullctx_stream
                    # The reply's start is held until it is plainly a reply (eli/cognition/reply_check.py):
                    # a weak model's unmarked reasoning ("Okay, let's break down what the user is
                    # asking for..."), a lone "-" and a "Hello," it stopped after were each shown as
                    # ELI's answer. A start that is none of those is shown at once, and the rest as it
                    # comes; one that is, is not shown, the model is stopped, and it is asked again.
                    from eli.cognition import reply_check as _reply_check
                    _pieces = _read_within(_stream_think_ctx, lambda: generate(
                        prompt,
                        system=enhanced_system,
                        max_tokens=_safe_max,
                        temperature=gen["temperature"],
                        stream=True,
                    ))
                    _head, _shown, _wrong, _stopped_by_user = "", False, None, False
                    try:
                        for chunk in _pieces:
                            try:
                                from eli.cognition import gguf_inference as _ggi_abort
                                if _ggi_abort.is_cancel_requested():
                                    _stopped_by_user = True
                                    break
                            except Exception:
                                log.debug("suppressed exception", exc_info=True)
                            if isinstance(chunk, dict):
                                token = str(
        chunk.get("response") or chunk.get("token") or "")
                            else:
                                token = str(chunk or "")
                            if not token:
                                continue
                            if _shown:
                                yield token
                                continue
                            _head += token
                            if _reply_check.ready(_head):
                                _wrong = _reply_check.problem(_head, _asked)
                                if _wrong:
                                    break
                                _shown = _yielded = True
                                yield _head
                    finally:
                        _pieces.close()
                    if not _shown and _head and _wrong is None:
                        # the whole reply came before it could be judged by its start
                        _wrong = None if _stopped_by_user else _reply_check.problem(_head, _asked)
                        if _wrong is None:
                            _yielded = True
                            yield _head
                    if _yielded or _stopped_by_user:
                        return
                    # a reply cut short is kept, to show if asking again brings nothing better
                    _cut_short = _head.strip() if _wrong == _reply_check.CUT_SHORT else ""
                    if _wrong:
                        log.info("[COGNITIVE] Stream: the model's reply was %s (%r); asking again without streaming",
                                 _wrong, _head[:80])
                    else:
                        log.debug("[COGNITIVE] Stream: generate() produced zero visible tokens; falling back to non-streaming S09")
                    if _is_phatic_stream:
                        try:
                            from eli.cognition.gguf_inference import force_no_think as _fnt_ph_fallback
                            _phatic_sys = self._build_enhanced_system(
                                "",
                                compact=True,
                                user_input=prompt,
                                reasoning_mode=reasoning_mode or "quick",
                                situation_brief=self._build_phatic_handoff_brief(prompt),
                            )
                            with _fnt_ph_fallback():
                                with self._gguf_lock:
                                    _ph_raw = generate(
                                        prompt,
                                        system=_phatic_sys,
                                        max_tokens=min(_phatic_generation_budget(), _safe_max),
                                        temperature=gen["temperature"],
                                        stream=False,
                                    )
                            _ph_text = ""
                            if isinstance(_ph_raw, dict):
                                _ph_text = str(_ph_raw.get("response") or _ph_raw.get("content") or "").strip()
                            else:
                                _ph_text = str(_ph_raw or "").strip()
                            _ph_wrong = _reply_check.problem(_ph_text, _asked)
                            if not _ph_wrong:
                                for token in self._yield_text_chunks(_ph_text, chunk_size=12):
                                    yield token
                                return
                            _wrong = _wrong or _ph_wrong
                            if _ph_wrong == _reply_check.CUT_SHORT and not _cut_short:
                                _cut_short = _ph_text
                            log.info("[COGNITIVE] phatic retry was %s too (%r)", _ph_wrong, _ph_text[:80])
                        except Exception as _ph_fb_err:
                            log.debug(f"[COGNITIVE] phatic zero-token fallback failed: {_ph_fb_err}")
                    response = self._get_chat_response(
                        prompt,
                        memory_context,
                        reasoning_mode=reasoning_mode,
                        gen_overrides={
                            "max_tokens": _safe_max,
                            "temperature": gen["temperature"],
                        },
                        situation_brief=situation_brief,
                    )
                    _r_wrong = _reply_check.problem(response, _asked)
                    if _r_wrong and _r_wrong != _reply_check.CUT_SHORT:
                        # Asking again brought no reply either: what came first if it was only cut
                        # short, else ELI says plainly what happened. Never a blank reply, never the
                        # model's working.
                        log.info("[COGNITIVE] Stream: asked again, the reply was %s (%r)", _r_wrong,
                                 str(response or "")[:80])
                        response = _cut_short or _reply_check.held_back(
                            _reply_check.REASONING if _reply_check.REASONING in (_wrong, _r_wrong)
                            else _r_wrong)
                        if not _cut_short:
                            # on the turn, where the claim check reads what happened: ELI's own account of
                            # it was cut as a cause the record did not carry
                            _request_context.note_turn_fact("held_back", response)
                    for token in self._yield_text_chunks(response or "", chunk_size=12):
                        yield token
                    return

                # generate() not available — use broker (pseudo-streaming)
                broker = _get_inference_broker() if _get_inference_broker else None
                if broker and broker.gguf_ready:
                    log.debug(
                        "[COGNITIVE] Stream: generate() unavailable, falling back to broker (pseudo-stream)")
                    response = broker.infer(
                        prompt,
                        system=enhanced_system,
                        max_tokens=_safe_max,
                        temperature=gen["temperature"],
                    )
                    for token in self._yield_text_chunks(
                        response or "", chunk_size=12):
                        yield token
                    return

            except Exception as e:
                _emsg = str(e)
                # A decode stopped by the user's Stop or by shutdown is not a fault: the stream ends
                # there, with nothing generated again and nothing said about an error. The fallback ran
                # and then a fixed "something went wrong reaching the local model" was yielded, a wrong
                # cause that any stream reader other than the desktop (the API, ELI VR) showed.
                try:
                    _stopped = bool(gguf_inference.is_cancel_requested() or gguf_inference.is_shutting_down())
                except Exception:
                    _stopped = False
                if _stopped:
                    log.debug(f"[COGNITIVE] stream stopped: {_emsg}")
                    _request_context.note_turn_fact("stopped", True)
                    return
                _ctx_overflow = ("context window" in _emsg.lower()
                                 or "requested tokens" in _emsg.lower())
                _empty = "empty response" in _emsg.lower()
                # A decode that could not seat its batch ("llama_decode returned 1") near full context is
                # transient and recoverable (the non-stream retry below clears the cache and decodes fresh),
                # and one that was aborted ("returned 2": Stop, shutdown) is not a fault of the model at all,
                # so neither flips _gguf_available, or one turn poisons every later one.
                _decode_slot = "llama_decode returned" in _emsg.lower()
                log.debug(f"[COGNITIVE] GGUF streaming failed: {_emsg}")
                # A context-window overflow is recoverable and doesn't mean the GGUF backend is dead. Don't
                # flip _gguf_available (that poisons every later turn) and never show the raw exception as
                # ELI's reply. Retry once non-streaming; generate() now truncates an over-ctx prompt to the
                # model's n_ctx_train.
                if not _ctx_overflow and not _empty and not _decode_slot:
                    self._gguf_available = False
                self._gguf_load_error = _emsg
                if provider != "ollama":
                    _fallback = ""
                    try:
                        _fallback = self._get_chat_response(
                            prompt,
                            memory_context,
                            reasoning_mode=reasoning_mode,
                            gen_overrides={
                                "max_tokens": int(gen.get("max_tokens") or 256),
                                "temperature": gen.get("temperature", 0.7),
                            },
                            situation_brief=situation_brief,
                        )
                    except Exception as _e2:
                        log.debug(f"[COGNITIVE] non-stream fallback after stream failure also failed: {_e2}")
                    if _fallback and _fallback.strip():
                        for token in self._yield_text_chunks(_fallback, chunk_size=12):
                            yield token
                        return
                    if _ctx_overflow:
                        yield ("I couldn't fit my working context into this model — its trained "
                               "context window is smaller than the prompt I need to reason over. "
                               "Load a model with a larger context (e.g. Qwen3-8B) and I'll be back "
                               "to normal.")
                    elif _empty:
                        yield ("The local model returned an empty answer after retry. "
                               "Common causes: a thinking model spent its token budget in a "
                               "hidden reasoning block; generation was interrupted during shutdown. "
                               "Try again, use quick mode, or ask for a GGUF diagnostics report.")
                    else:
                        yield ("Something went wrong reaching the local model just now. The error "
                               "was logged — try again, and if it persists, reload the model.")
                    return

        if provider != "ollama":
            detail = self._gguf_load_error or "GGUF model unavailable"
            yield f"GGUF unavailable: {detail}"
            return

        response = self._get_chat_response(
    prompt,
    memory_context,
    reasoning_mode=reasoning_mode,
     gen_overrides=gen)
        for token in self._yield_text_chunks(response, chunk_size=12):
            yield token

    def _chat_generation_overrides(self, user_input: str, memory_context: str,
                                   reasoning_mode: Optional[str] = None) -> Dict[str, Any]:
        base = self._generation_settings()
        try:
            from eli.cognition.reasoning_modes import (
                build_mode_execution_contract as _eli_mode_contract,
                canonical_mode as _eli_canonical_mode,
            )

            mode = _eli_canonical_mode(reasoning_mode)
            profile = self._mode_profile(mode)
            runtime = self._live_runtime_snapshot()
            contract = _eli_mode_contract(
                mode,
                profile=profile,
                runtime_snapshot=runtime,
                query_text=user_input or "",
                memory_context=memory_context or "",
            )

            overrides = dict(contract.get("generation_overrides") or {})
            if int(base.get("max_tokens", 512)) <= 0:
                # Preserve unlimited-token pass-through contract where callers
                # explicitly configured max_tokens <= 0.
                overrides["max_tokens"] = -1

            self._last_mode_execution_contract = dict(contract)

            try:
                _rt = contract.get("runtime") or {}
                log.debug(
                    "[MODE][CONTRACT] "
                    f"mode={mode} max_tokens={overrides.get('max_tokens')} "
                    f"temp={overrides.get('temperature')} "
                    f"pressure={_rt.get('prompt_pressure')} "
                    f"target_ctx={_rt.get('target_n_ctx')} "
                    f"target_batch={_rt.get('target_n_batch')} "
                    f"target_gpu_layers={_rt.get('target_n_gpu_layers')}"
                )
            except Exception:
                log.debug("suppressed exception", exc_info=True)

            return overrides
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        # Conservative fallback if mode-contract helpers fail.
        mode = str(reasoning_mode or "quick").strip().lower() or "quick"
        overrides: Dict[str, Any] = {"temperature": float(base.get("temperature", 0.7))}
        base_max = int(base.get("max_tokens", 512))
        if base_max <= 0:
            overrides["max_tokens"] = -1
            return overrides
        if mode == "quick":
            overrides["max_tokens"] = max(256, base_max)
            return overrides
        overrides["max_tokens"] = min(2200, max(768, base_max))
        return overrides

    def _finalize_chat_result(self, user_input: str, response: str, trace: Dict[str, Any], score: Optional[float] = None, threshold: Optional[
                              float] = None, clarified: bool = False, evidence_used: bool = False, reasoning_mode: Optional[str] = None) -> Dict[str, Any]:
        # Recent turns let the governor drop an intent question the user has
        # already answered. Cheap (8 rows) and fully optional: any failure here
        # leaves the reply exactly as it was.
        _gov_hist = None
        try:
            from eli.memory.memory import get_memory as _gm
            _gov_hist = _gm().get_recent_conversation(limit=8, session_id=self.session_id)
        except Exception:
            log.debug("[GOVERNOR] recent-turn lookup skipped", exc_info=True)
        response = govern_output(response, is_grounded=evidence_used, history=_gov_hist,
                                 memory_diag=getattr(self, "_memory_diag", None))
        response = str(response or "").strip()
        _facts_now = _request_context.turn_facts_var.get()
        _short = _facts_now.pop("reply_fell_short", None) if isinstance(_facts_now, dict) else None
        if _short:
            _again = self._say_in_own_words(user_input, self._what_actually_happened(),
                                            not_this=" ".join(_short["dropped"]), already_said=_short["served"],
                                            reasoning_mode=reasoning_mode)
            from eli.cognition.self_claims import not_said_yet
            _again = not_said_yet(_again or "", _short["served"])
            if _again:
                response = f"{_short['served'].strip()}\n\n{_again}".strip()
        # Anti-echo: never serve ELI's previous reply back to the user. Replies get stored and recalled,
        # so on a short turn the model latches onto its own last line. repeat_penalty can't see across
        # turns. Regenerate once with a do-not-repeat instruction; if it still echoes keep the original.
        try:
            _prev_replies = []
            try:
                for _t in (self.memory.get_recent_conversation(limit=8, session_id=self.session_id) or []):
                    _role = (_t.get("role") if isinstance(_t, dict) else None) or ""
                    _content = (_t.get("content") if isinstance(_t, dict) else "") or ""
                    if str(_role).lower() in ("assistant", "eli") and _content:
                        _prev_replies.append(str(_content))
            except Exception:
                log.debug("[ECHO] recent-reply lookup failed", exc_info=True)
            if _prev_replies and _is_repeat_of_recent(response, _prev_replies[::-1], whole_reply=True):
                log.debug("[ECHO] reply repeated a recent one — regenerating once")
                trace["echo_repaired"] = True
                _fresh = self._get_chat_response(
                    "You already said the following to this user, and repeating it would be "
                    "wrong — they have moved the conversation on.\n\n"
                    f"ALREADY SAID:\n{_prev_replies[-1]}\n\n"
                    f"WHAT THEY JUST SAID:\n{user_input}\n\n"
                    "Reply to what they actually just said, in your own voice. Do not reuse "
                    "the sentence above or restate your own status unprompted.",
                    "",
                    reasoning_mode=reasoning_mode,
                    gen_overrides={"max_tokens": 320, "temperature": 0.7},
                )
                _fresh = govern_output(str(_fresh or "").strip(), is_grounded=evidence_used).strip()
                if _fresh and not _is_repeat_of_recent(_fresh, _prev_replies[::-1], whole_reply=True):
                    response = _fresh
        except Exception:
            log.debug("[ECHO] anti-echo guard skipped", exc_info=True)
        try:
            from eli.cognition.reasoning_modes import apply_final_reasoning_contract as _rm_final
            response = _rm_final(response, mode=reasoning_mode)
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        try:
            from eli.cognition.reasoning_modes import canonical_mode as _eli_final_mode
            _eli_mode_key = _eli_final_mode(reasoning_mode)
        except Exception:
            _eli_mode_key = str(reasoning_mode or "quick").strip().lower() or "quick"
        # Depth policy: only complete genuinely truncated non-quick responses.
        # Do not fire a second full inference just because the answer is short —
        # a concise correct answer is not truncation. A reply that announces what follows and stops
        # ("Here are the steps:") is visibly cut in every mode, Quick included.
        try:
            if not _is_brief_phatic_prompt(user_input):
                from eli.cognition import output_governor as _og_cut
                _announces = getattr(_og_cut, "announces_what_follows", None)
                _cut = bool(_announces and _announces(response)) or (
                    _eli_mode_key != "quick" and _og_cut._looks_truncated(response))
                if _cut:
                    _expand_prompt = self._completion_prompt(user_input, response)
                    _wc = len(str(response or "").split())
                    _expand_tokens = 512
                    try:
                        from eli.cognition.reasoning_modes import (
                            canonical_mode as _cm_exp,
                            _base_tokens_from_profile as _btfp,
                        )
                        _expand_tokens = max(
                            512,
                            min(
                                2048,
                                _btfp(
                                    _cm_exp(reasoning_mode),
                                    self._mode_profile(reasoning_mode),
                                )
                                // 2,
                            ),
                        )
                    except Exception:
                        log.debug("suppressed exception", exc_info=True)
                    _expanded = self._get_chat_response(
                        _expand_prompt,
                        "",
                        reasoning_mode=reasoning_mode,
                        gen_overrides={"max_tokens": _expand_tokens, "temperature": 0.25},
                    )
                    _expanded = str(_expanded or "").strip()
                    _expanded_low = _expanded.lower()
                    _expanded_failed = any(
                        marker in _expanded_low
                        for marker in (
                            "model not ready",
                            "gguf error",
                            "gguf model unavailable",
                            "broker unavailable",
                            "inference failed",
                        )
                    )
                    if _expanded and not _expanded_failed and len(_expanded.split()) > _wc:
                        response = _expanded
                        try:
                            from eli.cognition.reasoning_modes import apply_final_reasoning_contract as _rm_final2
                            response = _rm_final2(response, mode=reasoning_mode)
                        except Exception:
                            log.debug("suppressed exception", exc_info=True)
        except Exception as _depth_err:
            log.debug(f"[COGNITIVE] non-quick depth expansion skipped: {_depth_err}")
        try:
            from eli.runtime.diagnostic_patterns import is_vague_dynamic_status_claim
            if is_vague_dynamic_status_claim(response):
                evidence_packet = self._build_dynamic_status_evidence(
                    user_input,
                    response,
                    trace=trace,
                )
                if evidence_packet:
                    synthesized = ""
                    try:
                        synthesized = self._synthesize_answer(
                            evidence_packet,
                            user_input,
                            reasoning_mode=reasoning_mode,
                            max_tokens_override=384,
                            action="META_DIAGNOSTIC",
                        ).strip()
                    except Exception as _dyn_syn_err:
                        log.debug(f"[COGNITIVE] Dynamic-status evidence synthesis failed: {_dyn_syn_err}")
                    response = synthesized or evidence_packet
                    evidence_used = True
        except Exception as _dyn_guard_err:
            log.debug(f"[COGNITIVE] Dynamic-status guard skipped: {_dyn_guard_err}")
        # Strip role-leakage artefacts ([HH:MM] User: …, "Assistant:", etc.)
        try:
            from eli.cognition.output_governor import sanitize_assistant_text as _san
            response = _san(response) or response
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        grounded = bool(evidence_used)

        response = _held_to_requested_format(user_input, response, trace)

        if threshold is None or float(threshold) <= 0.0:
            threshold = self._required_confidence_threshold(
                reasoning_mode, grounded=grounded)
        if score is None:
            score = threshold

        score = float(score)
        threshold = float(threshold)

        log.debug(
            f"[COGNITIVE][FINAL] final score={score:.2f} "
            f"threshold={threshold:.2f} clarified={bool(clarified)} "
            f"evidence_used={grounded}"
        )

        trace["final"] = {
            "response_chars": len(response),
            "score": score,
            "threshold": threshold,
            "clarified": bool(clarified),
            "evidence_used": grounded,
        }

        try:
            self._publish_last_response_meta(
                trace,
                action=str(((trace or {}).get("intent") or {}).get("action") or "CHAT"),
                result_action="CHAT",
                confidence=score,
                agents_used=list((trace or {}).get("agents_used") or []),
                evidence_used=grounded,
                grounded=grounded,
                response=response,
            )
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        self._store_assistant_turn(response)
        self._maybe_store_memory(user_input, role="user")
        self._maybe_store_memory(response, role="assistant")

        # Feed actual response confidence back into the engagement tracker
        try:
            if self._engagement:
                self._engagement.update_confidence(score)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        # Rolling session consolidation when depth >= 0.25 (background LLM hand-off).
        try:
            if self._engagement:
                _depth = self._engagement.session_depth()
                _n_turns = len(self._engagement._turns)
                if _depth >= 0.25 and _n_turns >= 4 and (_n_turns % 4 == 0):
                    from eli.runtime.profile_extractor import maybe_rolling_session_consolidation
                    _ck = maybe_rolling_session_consolidation(
                        session_id=str(getattr(self, "session_id", "") or "") or None,
                        user_id=str(getattr(self, "user_id", "") or "") or None,
                        turn_count=_n_turns,
                        session_depth=_depth,
                    )
                    if _ck.get("inserted") and _ck.get("llm"):
                        log.debug(
                            "[COGNITIVE] Rolling session checkpoint stored "
                            f"(depth={_depth:.2f}, turns={_n_turns})"
                        )
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        try:
            self.memory.upkeep_async()
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        reasoning_meta = {
            "confidence": score,
            "threshold": threshold,
            "grounded": grounded,
            "clarified": bool(clarified),
            "evidence_used": grounded,
        }

        try:
            from eli.runtime.diagnostic_patterns import should_exclude_turn_from_prompt as _eli_exclude_turn
            from eli.runtime.evidence_ledger import record_event as _eli_record_event

            _eli_record_event(
                "assistant_final",
                source="cognitive_engine.finalize",
                action=str(((trace or {}).get("intent") or {}).get("action") or "CHAT"),
                subject=str((trace or {}).get("request_id") or ""),
                content=response,
                payload={
                    "score": score,
                    "threshold": threshold,
                    "grounded": grounded,
                    "clarified": bool(clarified),
                    "evidence_used": grounded,
                    "excluded_from_prompt": _eli_exclude_turn("assistant", response),
                },
                outcome="ok",
                confidence=score,
                reusable=not _eli_exclude_turn("assistant", response),
                session_id=str(getattr(self, "session_id", "") or ""),
                user_id=str(getattr(self, "user_id", "") or ""),
                request_id=str((trace or {}).get("request_id") or ""),
            )
        except Exception:
            log.debug("suppressed exception", exc_info=True)


        return {
            "ok": True,
            "action": "CHAT",
            "content": response,
            "response": response,
            "confidence": score,
            "confidence_score": score,
            "confidence_threshold": threshold,
            "evidence_used": grounded,
            "meta": {"reasoning": reasoning_meta, "trace": trace},
            "trace": trace,
        }

    def generate_from_assembled_prompt(self, prompt: str,
                                       working_memory=None,
                                       reasoning_mode: Optional[str] = None,
                                       raw_direct: bool = False, **kwargs):
        # FAST PATH: raw_direct bypasses persona/handoff/memory build.
        # Used by HyDE (retrieval seed generation) where we want a tiny,
        # quick answer — no system prompt customisation, no context assembly.
        if raw_direct:
            try:
                from eli.cognition.gguf_inference import gguf_try_infer
                _raw_system = gguf_inference.FACTUAL_ANSWER_SYSTEM
                response = gguf_try_infer(
                    prompt,
                    system=_raw_system,
                    max_tokens=96,
                    temperature=0.4,
                    lock_timeout=2.0,
                )
                return (response or "").strip()
            except Exception as e:
                log.debug(f"[COGNITIVE] raw_direct fast path failed: {e}; falling back")
                # fall through to slow path
        memory_context = ""
        try:
            memory_context = getattr(working_memory, "assembled_context", "") or ""
        except Exception:
            memory_context = ""

        try:
            _stm = getattr(working_memory, "short_term_memory", None)
            recent_turns = list(getattr(_stm, "recent_turns", []) or [])
        except Exception:
            recent_turns = []

        try:
            _bus_result = getattr(working_memory, "bus_result", None)
        except Exception:
            _bus_result = None

        try:
            situation_brief = self._build_persona_handoff_once(
                user_input=prompt,
                memory_context=memory_context,
                bus_result=_bus_result,
                recent_turns=recent_turns,
                working_memory=working_memory,
            ) or ""
        except Exception as e:
            log.debug(f"[COGNITIVE] generate_from_assembled_prompt handoff failed: {e}")
            situation_brief = ""

        _gen_overrides = None
        try:
            _gen_overrides = self._chat_generation_overrides(
                prompt,
                memory_context,
                reasoning_mode=reasoning_mode,
            )
        except Exception:
            _gen_overrides = None

        return self._get_chat_response(
            prompt,
            memory_context,
            reasoning_mode=reasoning_mode,
            gen_overrides=_gen_overrides,
            situation_brief=situation_brief,
        ).strip()

    @staticmethod
    def _completion_prompt(user_input: str, draft: str) -> str:
        """The prompt that finishes a reply cut short, in the same voice and with the same facts."""
        return ("Complete the truncated answer below in the same voice and with the "
                "same grounded facts. Finish the current thought; do not add new content.\n\n"
                f"USER REQUEST:\n{user_input}\n\nTRUNCATED DRAFT:\n{draft}\n\nCOMPLETED ANSWER:")

    def _say_in_own_words(self, user_input: str, what_to_say: str, *, not_this: str = "", already_said: str = "",
                          reasoning_mode: Optional[str] = None) -> str:
        """The model's own wording of something ELI knows to be so, checked before it is served.
        "" when no model is loaded or what it wrote does not hold up, for the caller's plain fact."""
        from eli.cognition import gguf_inference as _ggi
        from eli.cognition.self_claims import holds_up
        facts = _request_context.turn_facts_var.get()
        if not _ggi.is_loaded() or (isinstance(facts, dict) and facts.get("_said_in_own_words")):
            return ""
        if isinstance(facts, dict):
            facts["_said_in_own_words"] = True
        prompt = (f"WHAT THEY JUST SAID:\n{user_input}\n\nWHAT IS TRUE:\n{what_to_say}\n\n"
                  + (f"You were about to say this, and nothing backs it, so do not say it:\n{not_this}\n\n" if not_this else "")
                  + (f"You have already told them:\n{already_said}\nGo on from there.\n\n" if already_said else "")
                  + "Reply to them in your own voice, as you would to someone you know, using only what is true "
                    "above, in words of your own: it is written as a fact, not as a line to read out. Add no "
                    "other facts and promise nothing that has not happened.")
        # A wording of a few facts, not a reply: its room is a few times theirs. With a reply's whole budget
        # the model wrote a second reply after the first, saying it over and promising again.
        try:
            from eli.cognition.context_budget import chars_per_token
            room = max(1, int(4 * len(f"{what_to_say} {not_this}") / max(1.0, float(chars_per_token()))))
        except Exception:
            room = None
        reply = str(self._get_chat_response(prompt, "", reasoning_mode=reasoning_mode,
                                            gen_overrides={"max_tokens": room} if room else None) or "").strip()
        # A wording says the facts in other words and brings no new ones: what adds a figure, name or
        # path the facts do not hold is left out (self_claims.only_what_it_was_given).
        try:
            from eli.cognition.self_claims import only_what_it_was_given, not_said_yet
        except ImportError:
            only_what_it_was_given = not_said_yet = None
        if only_what_it_was_given is not None:
            reply = str(only_what_it_was_given(reply, what_to_say, user_input) or "").strip()
        elif not (reply and holds_up(reply, what_to_say)):
            reply = ""
        if reply and already_said and not_said_yet is not None:
            reply = not_said_yet(reply, already_said)
        return _without_new_promises(reply)

    def _what_actually_happened(self) -> str:
        """This turn as the pipeline recorded it, for a reply that has to be said again."""
        facts = _request_context.turn_facts_var.get() or {}
        ran = [a for a in dict.fromkeys(facts.get("executed_actions") or []) if a]
        lines = [f"Carried out this turn: {', '.join(ran)}." if ran else "Nothing was carried out this turn."]
        if facts.get("_live_facts"):
            lines.append(str(facts["_live_facts"]))
        lines.extend(str(x) for x in (facts.get("_record_lines") or []))
        if facts.get("_period_lines"):
            lines.append("The record of the period they asked about:")
            lines.extend(str(x) for x in facts["_period_lines"])
        return "\n".join(lines)

    def _maybe_fail_closed_chat(
        self,
        user_input: str,
        *,
        query_class: str = "",
        memory_context: str = "",
        bus_result: Any = None,
    ) -> Optional[str]:
        try:
            from eli.cognition.chat_grounding_gate import HEDGED_PATH, evaluate_chat_grounding_gate
            fact = evaluate_chat_grounding_gate(
                user_input,
                query_class=query_class,
                memory_context=memory_context,
                bus_result=bus_result,
            )
            if not fact:
                return None
            # the reply's assessment says it was hedged here, so the floor is judged by the others
            _request_context.note_turn_fact("reply_path", HEDGED_PATH)
            return self._say_in_own_words(user_input, fact) or fact
        except Exception as _fc_err:
            log.debug(f"[COGNITIVE] chat fail-closed gate skipped: {_fc_err}")
            return None

    def _govern_visible_response(
        self,
        user_input: str,
        text: str,
        *,
        memory_context: str = "",
        is_grounded: bool = False,
    ) -> str:
        response = _normalize_assistant_text(user_input, str(text or "").strip())
        response = _output_governor_normalize(user_input, response)
        if _HAS_GOVERNANCE:
            # normalize_response is the GGUF-artifact cleaner clean_gguf_artifacts(response,
            # user_input). The swapped-arg TypeError fallback is gone now that the signature
            # collision with output_governor.normalize_response(user_input, text) is resolved.
            try:
                response = normalize_response(response, user_input)
            except Exception:
                log.debug("suppressed exception", exc_info=True)
        response = govern_output(response, is_grounded=is_grounded, evidence=memory_context)
        if not is_grounded:
            try:
                from eli.cognition.user_claim_validator import (
                    validate_user_claims_against_evidence,
                )
                _recent_user_turns: List[str] = []
                try:
                    for _t in (self.memory.get_recent_conversation(limit=8, user_id=self.user_id) or []):
                        if str((_t or {}).get("role", "")).lower() == "user":
                            _c = str((_t or {}).get("content", "") or "").strip()
                            if _c:
                                _recent_user_turns.append(_c)
                except Exception:
                    _recent_user_turns = []
                _claim_verdict = validate_user_claims_against_evidence(
                    response,
                    memory_context,
                    user_input=user_input,
                    recent_user_turns=_recent_user_turns,
                )
                if _claim_verdict.get("unsafe") or _claim_verdict.get("violations"):
                    _san = str(_claim_verdict.get("sanitized") or "").strip()
                    if _san:
                        response = _san
                    log.debug(
                        "[COGNITIVE] user-claim validator: violations=%s unsafe=%s",
                        len(_claim_verdict.get("violations") or []),
                        _claim_verdict.get("unsafe"),
                    )
            except Exception as _ucv_err:
                log.debug(f"[COGNITIVE] user-claim validator skipped: {_ucv_err}")
        try:
            from eli.cognition.reasoning_modes import apply_final_reasoning_contract as _rm_final
            response = _rm_final(response)
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        try:
            from eli.runtime.diagnostic_patterns import is_vague_dynamic_status_claim
            if is_vague_dynamic_status_claim(response):
                evidence_packet = self._build_dynamic_status_evidence(
                    user_input,
                    response,
                    trace=getattr(self, "_last_trace", {}) or {},
                )
                if evidence_packet:
                    synthesized = ""
                    try:
                        synthesized = self._synthesize_answer(
                            evidence_packet,
                            user_input,
                            max_tokens_override=384,
                            action="META_DIAGNOSTIC",
                        ).strip()
                    except Exception:
                        synthesized = ""
                    response = synthesized or evidence_packet
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        if not response:
            response = "I lost the thread during generation. Ask it again and I will rebuild from current context."
        return response.strip()

    def generate_stream_from_assembled_prompt(self, prompt: str,
                                              working_memory=None,
                                              reasoning_mode: Optional[str] = None,
                                              gen_overrides: Optional[Dict[str, Any]] = None,
                                              **kwargs):
        memory_context = ""
        situation_brief = ""
        try:
            memory_context = getattr(working_memory, "assembled_context", "") or ""
            situation_brief = getattr(working_memory, "persona_handoff", "") or ""
        except Exception:
            memory_context = ""
            situation_brief = ""

        # Private reasoning modes run the real multi-pass algorithms (CoT, ToT, CAI, SC) and buffer
        # the finished result before yielding chunks; quick mode streams live. Raw private-strategy
        # chunks must never reach the GUI before the final sanitiser.
        try:
            from eli.cognition.reasoning_modes import (
                is_private_reasoning_mode as _rm_private,
                canonical_mode as _rm_canonical,
            )
            if _rm_private(reasoning_mode):
                _rm_key = _rm_canonical(reasoning_mode)
                _rm_profile = self._mode_profile(_rm_key)
                _rm_gen_overrides = self._chat_generation_overrides(
                    prompt, memory_context, reasoning_mode=_rm_key,
                )
                if gen_overrides:
                    # Caller-supplied sampling wins — this is how the anti-repeat
                    # retry raises temperature so attempt 2 is not attempt 1 again.
                    _rm_gen_overrides = dict(_rm_gen_overrides or {})
                    _rm_gen_overrides.update(
                        {k: v for k, v in dict(gen_overrides).items() if v is not None})
                situation_brief_rm = ""
                try:
                    _stm_rm = getattr(working_memory, "short_term_memory", None)
                    _recent_rm = list(getattr(_stm_rm, "recent_turns", []) or [])
                    _bus_rm = getattr(working_memory, "bus_result", None)
                    situation_brief_rm = str(
                        self._build_persona_handoff_once(
                            user_input=prompt,
                            memory_context=memory_context,
                            bus_result=_bus_rm,
                            recent_turns=_recent_rm,
                            working_memory=working_memory,
                        ) or ""
                    )
                except Exception:
                    situation_brief_rm = ""
                # Expose grounding confidence to the per-mode algorithms
                # (constitutional grounded-trust override, #3b/Option C).
                try:
                    self._current_grounding_confidence = float(
                        getattr(_bus_rm, "grounding_confidence", 0.0) or 0.0
                    )
                except Exception:
                    self._current_grounding_confidence = 0.0
                # Route to the real per-mode algorithm; falls back to a single
                # _get_chat_response call if _run_mode_algorithm returns None.
                final = None
                if self._supports_mode_algorithm(_rm_key):
                    try:
                        final = self._run_mode_algorithm(
                            _rm_key, prompt, memory_context,
                            _rm_gen_overrides, situation_brief_rm,
                        )
                        log.debug(
                            f"[COGNITIVE][STREAM] private mode {_rm_key}: "
                            f"algorithm produced {len(final or '')} chars"
                        )
                    except Exception as _algo_err:
                        log.debug(
                            f"[COGNITIVE][STREAM] {_rm_key} algorithm failed: "
                            f"{_algo_err} — falling back to single pass"
                        )
                        final = None
                if not final:
                    final = self._get_chat_response(
                        prompt, memory_context,
                        reasoning_mode=_rm_key,
                        gen_overrides=_rm_gen_overrides,
                        situation_brief=situation_brief_rm,
                    )
                final = self._govern_visible_response(
                    str(prompt or ""),
                    str(final or ""),
                    memory_context=memory_context,
                    is_grounded=bool(memory_context),
                )
                for piece in self._yield_text_chunks(final, chunk_size=12):
                    yield piece
                return
        except Exception as _rm_stream_err:
            log.debug(f"[COGNITIVE] Private reasoning buffered stream failed; falling back to guarded stream: {_rm_stream_err}")

        try:
            _stm = getattr(working_memory, "short_term_memory", None)
            recent_turns = list(getattr(_stm, "recent_turns", []) or [])
        except Exception:
            recent_turns = []

        try:
            _bus_result = getattr(working_memory, "bus_result", None)
        except Exception:
            _bus_result = None

        if not situation_brief:
            try:
                situation_brief = self._build_persona_handoff_once(
                    user_input=prompt,
                    memory_context=memory_context,
                    bus_result=_bus_result,
                    recent_turns=recent_turns,
                    working_memory=working_memory,
                ) or ""
            except Exception as e:
                log.debug(f"[COGNITIVE] generate_stream_from_assembled_prompt handoff failed: {e}")
                situation_brief = ""

        situation_brief = self._inject_anti_repeat_contract(
            prompt, situation_brief, recent_turns=recent_turns
        )
        memory_context = self._redact_recent_eli_from_context(
            memory_context, recent_turns=recent_turns
        )
        try:
            if working_memory is not None:
                working_memory.persona_handoff = situation_brief
                working_memory.assembled_context = memory_context
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        def _live_stream_factory(brief: str, ctx: str, overrides: Optional[Dict[str, Any]] = None):
            """True GUI streaming path with optional brief/context overrides for retry."""
            import re as _re

            raw_parts: List[str] = []
            yielded_any = False
            start_buffer = ""
            prefix_resolved = False

            def _clean_start(s: str) -> str:
                return _re.sub(
                    r"^\s*(?:ELI|Assistant|AI|<\|assistant\|>)\s*:\s*",
                    "",
                    str(s or ""),
                    flags=_re.I,
                )

            def _still_possible_role_prefix(s: str) -> bool:
                low = str(s or "").lower()
                stripped = low.strip()
                if not stripped:
                    return True
                prefixes = (
                    "e", "el", "eli", "eli:",
                    "a", "as", "ass", "assi", "assis", "assist", "assista",
                    "assistan", "assistant", "assistant:",
                    "ai", "ai:",
                    "<|assistant|>", "<|assistant|>:",
                )
                return stripped in prefixes and len(low) < 24

            _merged_overrides = dict(gen_overrides or {})
            if overrides:
                _merged_overrides.update({k: v for k, v in dict(overrides).items() if v is not None})

            for chunk in self._stream_model_response(
                prompt,
                ctx,
                reasoning_mode=reasoning_mode,
                gen_overrides=_merged_overrides or None,
                situation_brief=brief,
            ):
                piece = str(chunk or "")
                if not piece:
                    continue

                raw_parts.append(piece)

                if not prefix_resolved:
                    start_buffer += piece

                    if _still_possible_role_prefix(start_buffer):
                        continue

                    prefix_resolved = True
                    cleaned = _clean_start(start_buffer)
                    if cleaned:
                        yielded_any = True
                        yield cleaned
                    continue

                yielded_any = True
                yield piece

            if not prefix_resolved and start_buffer:
                cleaned = _clean_start(start_buffer)
                if cleaned:
                    yielded_any = True
                    yield cleaned

            if not yielded_any:
                final_text = self._govern_visible_response(
                    prompt,
                    "".join(raw_parts),
                    memory_context=ctx or brief,
                    is_grounded=bool(ctx or brief),
                )
                if final_text:
                    for token in self._yield_text_chunks(final_text, chunk_size=12):
                        yield token

        yield from self._yield_with_anti_repeat_guard(
            prompt,
            _live_stream_factory,
            memory_context=memory_context,
            situation_brief=situation_brief,
            reasoning_mode=reasoning_mode,
            working_memory=working_memory,
            bus_result=_bus_result,
            recent_turns=recent_turns,
        )
        return

    def _store_followthrough_reply(self, main_reply: str, extra: str) -> None:
        """The re-run is a nested turn and stores nothing itself, so its output
        is stored here, as ELI's. The main reply goes first if nothing stored it
        yet (orchestrator streams don't), or the backstop would see a stored
        reply and skip it."""
        facts = _request_context.turn_facts_var.get() or {}
        self._ensure_user_turn_stored(facts)
        if main_reply and not facts.get("assistant_stored"):
            self._store_assistant_turn(main_reply)
        self._store_assistant_turn(extra)

    def _agenda_offer(self, user_input: str, reply: str) -> str:
        """The sentence offering to add an event the user just mentioned, with the offer stored
        so a plain "yes" adds it. "" when there is nothing to offer."""
        if os.environ.get("ELI_AGENDA_OFFER", "1").strip().lower() in ("0", "false", "off", "no"):
            return ""
        try:
            from eli.runtime import agenda as _agenda
            from eli.runtime.pending_proposal import actionable_items, set_pending_proposal
            found = _agenda.mentioned_event([str(user_input or "")], user_id=str(self.user_id or ""))
            if not found:
                return ""
            offered = self._sticky_get("agenda_offered") or []
            key = f"{found['title'].lower()}@{int(found['start_ts'])}"
            if key in offered or any(i.get("action") == "ADD_EVENT" for i in actionable_items(reply)):
                return ""
            self._sticky_set("agenda_offered", (offered + [key])[-20:])
            set_pending_proposal(found["command"], summary="add the event to the calendar")
            return found["sentence"]
        except Exception:
            log.debug("agenda offer skipped", exc_info=True)
            return ""

    def _stream_with_followthrough(self, inner, user_input: str,
                                   reasoning_mode: Optional[str] = None) -> Generator[str, None, None]:
        """Wrap the CHAT token stream so NO action is faked (engine-level, every
        consumer). Streams the reply, then — if ELI committed to or faked a task
        ("let me check the news", "fetching…", "[Story 1]") — actually re-runs
        the pipeline and yields the REAL result. If it says it, it does it.
        Recursion-guarded; only yields when a genuine non-chat task executes."""
        parts: list = []
        for tok in inner:
            try:
                parts.append(str(tok or ""))
            except Exception:
                log.debug("suppressed exception", exc_info=True)
            yield tok
        full = "".join(parts).strip()
        # The user mentioned something with a time ("a presentation at 7.30pm") that is not on the
        # calendar: offer to add it, in words "yes" can act on.
        _offer = "" if getattr(self, "_in_followthrough", False) else self._agenda_offer(user_input, full)
        if _offer:
            yield "\n\n" + _offer
            self._store_followthrough_reply(full, _offer)
        # Unlock input now — any followthrough re-run below can take a while.
        from eli.kernel.engine import MAIN_REPLY_DONE_SENTINEL
        yield MAIN_REPLY_DONE_SENTINEL
        if not full or getattr(self, "_in_followthrough", False):
            return
        try:
            from eli.runtime.action_commitment import detect_action_commitment as _dc
            commit = _dc(full)
        except Exception:
            commit = None
        if not commit:
            return
        self._in_followthrough = True
        try:
            # When the user's own message goes further into something ELI's last result listed
            # ("look closer into Hubble"), that is what runs, through the follow-up the listing
            # declared (runtime.pending_proposal), not ELI's lossy paraphrase of it, which drops the
            # subject and repeats the whole result.
            _query = commit["clause"]
            try:
                from eli.runtime.pending_proposal import follow_up_on, get_follow_up
                if follow_up_on(get_follow_up(), user_input):
                    _query = user_input
            except Exception:
                log.debug("[FOLLOWTHROUGH] follow-up probe failed", exc_info=True)
            # ELI's own sentence is not a command from the user. It is routed by the router's rules
            # alone, and run only if that is a read ("let me check the news") or something the
            # user's message asked for. A sentence with no action behind it costs no second generation.
            _ft_action = ""
            try:
                _ft_action = str((route_intent(_query) or {}).get("action") or "").upper()
            except Exception:
                log.debug("[FOLLOWTHROUGH] route probe failed", exc_info=True)
            if not _followthrough_may_run(_ft_action, user_input, _query):
                log.debug(f"[FOLLOWTHROUGH] '{commit.get('matched')}' not run "
                          f"({_ft_action or 'no action'}: not a read, and not what the user asked for)")
                # The promise is already on screen; it must not stand as if kept ("I am going to check the
                # current load…", and nothing checked anything). The fact goes to the model to say in
                # its own words after what it already said; the record's own line is for when it can't.
                _clause = str(commit['clause']).strip().rstrip('.')
                _fact = f"Nothing ran for this, which your reply said you would do: “{_clause}”."
                _not_done = (self._say_in_own_words(user_input, _fact, already_said=full,
                                                    reasoning_mode=reasoning_mode)
                             or f"(I haven't done that: nothing ran for “{_clause}”.)")
                _request_context.note_turn_fact("promise_unkept", str(commit["clause"]).strip())
                yield "\n\n" + _not_done
                self._store_followthrough_reply(full, _not_done)
                return
            if _ft_action in _FOLLOWTHROUGH_REPORTS and not _FT_PROMISED_REPORT.search(
                    str(commit.get("clause") or "") + " " + str(full or "")):
                log.debug(f"[FOLLOWTHROUGH] {_ft_action} not run (a status report nobody was promised)")
                return
            real = self.process(_query, stream=False, reasoning_mode=reasoning_mode)
            if isinstance(real, dict):
                real_act = str(real.get("action") or "").upper()
                real_txt = str(real.get("content") or real.get("response") or "").strip()
            else:
                real_act, real_txt = "", str(real or "").strip()
            # Followthrough is for actions ELI promised to perform for the user (fetch news, play media,
            # search, open), never for internal status dumps. A casual "I've been checking my memory" must
            # not auto-run MEMORY_STATUS and bury the user in evidence they didn't ask for.
            if (real_txt and real_act not in ("", "CHAT", "UNKNOWN", "NOOP")
                    and real_act not in _FOLLOWTHROUGH_REPORTS):
                log.debug(f"[FOLLOWTHROUGH] '{commit.get('matched')}' → executed {real_act}")
                yield "\n\n" + real_txt
                self._store_followthrough_reply(full, real_txt)
            elif real_act in _FOLLOWTHROUGH_REPORTS:
                # Suppressing a dump nobody asked for is right. Suppressing one ELI just promised to report
                # breaks its word (it said "I'll flag any lingering hiccups", found a real defect and dropped
                # it). If the reply promised to report, surface the findings only, never the full PASS listing.
                _ft_promised = bool(_FT_PROMISED_REPORT.search(
                    # `full` is the complete streamed reply -- the promise lives
                    # there, not necessarily in the matched clause alone.
                    str(commit.get("clause") or "") + " " + str(full or "")))
                _ft_findings = _ft_summarise_findings(real_txt) if _ft_promised else ""
                if _ft_findings:
                    log.debug(f"[FOLLOWTHROUGH] {real_act} was promised — surfacing findings only")
                    yield "\n\n" + _ft_findings
                    self._store_followthrough_reply(full, _ft_findings)
                else:
                    log.debug(f"[FOLLOWTHROUGH] suppressed status/dump action {real_act} (not a user-requested task)")
        except Exception as _ft_err:
            log.debug(f"[FOLLOWTHROUGH] engine-stream skipped: {_ft_err}")
        finally:
            self._in_followthrough = False

    def _stream_chat(self, user_input: str, args: dict, context: list,
                     reasoning_mode: Optional[str] = None,
                     pre_built_memory_context: str = "",
                     pre_built_bus_result: Optional[Any] = None) -> Generator[str, None, None]:

        # Direct OS/audio controls that intentionally return no visible GUI text must
        # execute before GGUF/stream fallback. Otherwise the no-visible-output guard
        # mistakes a successful silent action for a broken generation.
        try:
            _p41_text = str(user_input or "").strip()
            if _p41_text:
                from eli.execution.router_enhanced import route as _p41_route
                from eli.execution.executor_enhanced import execute as _p41_execute
        
                _p41_r = _p41_route(_p41_text)
                _p41_action = None
                _p41_args = {}
        
                if isinstance(_p41_r, dict):
                    _p41_action = _p41_r.get("action")
                    _p41_args = _p41_r.get("args") or {}
                elif isinstance(_p41_r, (tuple, list)) and _p41_r:
                    _p41_action = _p41_r[0]
                    if len(_p41_r) > 1 and isinstance(_p41_r[1], dict):
                        _p41_args = _p41_r[1]
                else:
                    _p41_action = getattr(_p41_r, "action", None)
                    _p41_args = getattr(_p41_r, "args", {}) or {}
        
                _p41_silent_actions = {"VOLUME"}
                if str(_p41_action or "").upper() in _p41_silent_actions:
                    _p41_res = _p41_execute(str(_p41_action).upper(), _p41_args)
                    log.debug(f"[COGNITIVE][PHASE41] silent direct action {_p41_action} executed; suppressing GUI output: {_p41_res}")
                    # Yield a zero-width space so the GUI generator is non-empty and
                    # does NOT trigger the stream=False double-call fallback.
                    yield "\u200b"
                    return
        except Exception as _p41_err:
            log.debug(f"[COGNITIVE][PHASE41] silent direct fastpath skipped: {_p41_err}")

        """
        Canonical single-dispatch streaming path.

        Rules:
        - process() may already have run AgentBus; reuse that context.
        - Do not call process() again.
        - Do not let the GUI perform a non-streaming rerun.
        - If the primary stream path yields nothing, fall back inside this same
          engine method directly to gguf_inference.generate().
        """
        from types import SimpleNamespace
        import time as _time

        prompt = str((args or {}).get("message") or user_input or "").strip()
        started = _time.perf_counter()
        _eli_pipeline_trace = str(__import__("os").environ.get("ELI_PIPELINE_TRACE", "")).strip().lower() in {"1", "true", "yes", "on"}
        # Read the turn's own id; self._pipeline_req_id is shared across
        # concurrent turns on this singleton.
        _eli_pipeline_req = str(_request_context.request_id_var.get()
                                or getattr(self, "_pipeline_req_id", "") or "n/a")

        def _eli_pipe_stream(stage: str, **fields) -> None:
            if not _eli_pipeline_trace:
                return
            try:
                parts = [f"stage={stage}", f"req={_eli_pipeline_req}"]
                for k, v in fields.items():
                    parts.append(f"{k}={v}")
                log.debug("[PIPELINE][ENGINE_STREAM] " + " ".join(parts))
            except Exception:
                log.debug("suppressed exception", exc_info=True)

        if not prompt:
            return

        # Streaming GUI path must also bypass inference for commands.
        try:
            _p45_intent = route_intent(prompt)
            _p45_action = _phase45_action_name((_p45_intent or {}).get("action"))
            if _p45_action in _PHASE45_DIRECT_FAST_ACTIONS:
                _p45_args = (_p45_intent or {}).get("args", {}) or {}
                _p45_started = _time.perf_counter()
                _p45_raw = execute_action(_p45_action, _p45_args)
                _p45_result = _phase45_force_direct_result(_p45_action, _p45_raw)
                _p45_text = str(_p45_result.get("response") or _p45_result.get("content") or "")
                log.debug(f"[PHASE45] stream direct command {_p45_action} completed in {_time.perf_counter() - _p45_started:.3f}s")
                # Silent commands still yield a zero-width marker so the GUI does
                # not think the stream failed and print the "no visible output" error.
                if not _p45_text and _p45_action in _PHASE45_SILENT_FAST_ACTIONS:
                    yield "\u200b"
                    return
                if _p45_text:
                    yield _p45_text
                    return
                yield "\u200b"
                return
        except Exception as _p45_stream_err:
            log.debug(f"[PHASE45] stream command fastpath failed: {_p45_stream_err}")

        # (SHORT_AMBIGUOUS_INPUT_FASTPATH removed — short/one-word inputs like
        # "Hi" now reach the model normally instead of being rejected with
        # "Didn't catch that — say it again?")

        # Reasoning-mode recovery (ELI_REASONING_MODE_RECOVERY_V1): some indirect stream paths omit
        # the reasoning_mode kwarg. process() stamps the active mode on self; recover it here to
        # keep the non-Quick contracts in S09 and the fallback guards.
        if not reasoning_mode:
            reasoning_mode = getattr(self, "_current_reasoning_mode", None) or None

        log.debug(
            f"[COGNITIVE][PIPELINE] stream_chat begin "
            f"req={_eli_pipeline_req} "
            f"mode={reasoning_mode or 'quick'} "
            f"prompt_chars={len(prompt)} "
            f"prebuilt_ctx={bool(pre_built_memory_context)} "
            f"prebuilt_bus={bool(pre_built_bus_result)}"
        )

        if pre_built_bus_result is not None or pre_built_memory_context:
            _qclass = str(getattr(self, "_last_request_meta", {}).get("query_class") or "")
            _fc_stream = self._maybe_fail_closed_chat(
                prompt,
                query_class=_qclass,
                memory_context=pre_built_memory_context or "",
                bus_result=pre_built_bus_result,
            )
            if _fc_stream:
                yield _fc_stream
                return

        _eli_pipe_stream(
            "begin",
            mode=(reasoning_mode or "quick"),
            prompt_chars=len(prompt),
            prebuilt_ctx=bool(pre_built_memory_context),
            prebuilt_bus=bool(pre_built_bus_result),
        )

        _rapport_mode = _eli_is_rapport_prompt(prompt)

        try:
            _phatic_stream = _is_brief_phatic_prompt(str(user_input or prompt or "").strip().lower())
        except Exception:
            _phatic_stream = False
        if _phatic_stream:
            _rapport_mode = False

        # 1. Memory / evidence context. Reuse process()-built context when present.
        # Rapport prompts deliberately skip deep memory/HyDE retrieval: casual banter should not be
        # converted into a corporate status query or safety lecture.
        if _phatic_stream:
            memory_context = ""
            log.debug("[COGNITIVE] Stream: phatic prompt — skipping memory/evidence context")
            _eli_pipe_stream("context_mode", mode="phatic_skip")
        elif _rapport_mode:
            # Skip deep memory/HyDE retrieval but inject the user profile so
            # ELI knows who it's talking to and can respond personally rather
            # than with generic chatbot filler.
            memory_context = ""
            try:
                from eli.kernel.state import get_user_profile_text as _gup
                _profile_txt = (_gup() or "").strip()
                if _profile_txt:
                    memory_context = f"USER PROFILE:\n{_profile_txt}"
            except Exception:
                log.debug("suppressed exception", exc_info=True)
            log.debug("[COGNITIVE] Stream: rapport prompt — lightweight profile context only")
            _eli_pipe_stream("context_mode", mode="rapport_profile_only")
        elif pre_built_memory_context and not any(p in prompt.lower() for p in (
            # Force a fresh cross-session fetch for memory/recall queries — the
            # prebuilt context was built for the *prior* turn without cross-session
            # and won't contain prior-session content even when needed now.
            "last conversation", "last chat", "what did i say", "what have i said",
            "pick up where", "left off", "where were we", "what were we working on",
            "previous session", "prior session", "recall", "past conversation",
            "what did we", "what have we", "remember", "what were we discussing",
        )):
            memory_context = str(pre_built_memory_context or "")
            log.debug("[COGNITIVE] Stream: reusing pre-built bus memory context — skipping second dispatch")
            _eli_pipe_stream("context_mode", mode="prebuilt_reuse", chars=len(memory_context))
        else:
            try:
                memory_context = self._retrieve_relevant_memories(
                    user_input,
                    intent={"action": "CHAT"},
                )
            except Exception as _mem_err:
                log.debug(f"[COGNITIVE] Stream memory retrieval failed: {_mem_err}")
                memory_context = ""

            try:
                evidence_context = self._build_grounded_evidence_context(user_input)
                if evidence_context:
                    memory_context = (memory_context + "\n\n" + evidence_context).strip()
            except Exception as _ev_err:
                log.debug(f"[COGNITIVE] Stream evidence build failed: {_ev_err}")
            _eli_pipe_stream("context_mode", mode="retrieved", chars=len(memory_context))

        log.debug(f"[COGNITIVE][TIMING] memory_context={_time.perf_counter() - started:.3f}s")

        # 2. Build persona handoff once. Try the richest signature first, then degrade.
        situation_brief = ""
        try:
            try:
                _stream_recent_turns = list(context or [])
            except Exception:
                _stream_recent_turns = []

            attempts = [
                {
                    "memory_context": memory_context,
                    "bus_result": pre_built_bus_result,
                    "recent_turns": _stream_recent_turns,
                },
                {
                    "memory_context": memory_context,
                    "recent_turns": _stream_recent_turns,
                },
                {
                    "recent_turns": _stream_recent_turns,
                },
                {},
            ]

            for kw in attempts:
                try:
                    situation_brief = str(self._build_persona_handoff_once(user_input, **kw) or "").strip()
                    if situation_brief:
                        break
                except TypeError:
                    continue

            if situation_brief:
                # CPU-only / iGPU-without-offload: keep phatic prompts tiny — a 3k+
                # token eval on CPU-only hosts made short greetings take many minutes.
                if _phatic_stream:
                    try:
                        from eli.core.hardware_profile import runtime_cpu_only as _cpu_only
                        if _cpu_only():
                            situation_brief = self._cap_text(
                                situation_brief, 480, "phatic_handoff_cpu",
                            )
                    except Exception:
                        log.debug("suppressed exception", exc_info=True)
                log.debug(f"[COGNITIVE] Persona handoff → {len(situation_brief)} char brief")
                log_pipeline_stage(7, component="stream",
                                   detail=f"context {len(memory_context)}ch, persona handoff {len(situation_brief)}ch")
                _eli_pipe_stream("persona_handoff", chars=len(situation_brief))
        except Exception as _handoff_err:
            log.debug(f"[COGNITIVE] Persona handoff failed (non-fatal): {_handoff_err}")
            situation_brief = ""
            _eli_pipe_stream("persona_handoff_error", error=type(_handoff_err).__name__)

        semantic_guard = _eli_conversation_semantic_guard(user_input)
        _rapport_instruction = _eli_rapport_prompt_instruction(user_input)
        if _rapport_instruction:
            if situation_brief:
                situation_brief = _rapport_instruction + "\n" + situation_brief
            else:
                situation_brief = _rapport_instruction
        if semantic_guard:
            if situation_brief:
                situation_brief = semantic_guard + "\n\n" + situation_brief
            else:
                situation_brief = semantic_guard

        situation_brief = self._inject_anti_repeat_contract(
            user_input, situation_brief, recent_turns=context
        )

        # Do not promote raw memory_context into situation_brief.
        # Raw context is private evidence, not answer text.
        if not situation_brief:
            situation_brief = ""

        # 3. Build a minimal working-memory object for S09.
        try:
            _wm_recent_turns = list(context or [])
        except Exception:
            _wm_recent_turns = []

        wm = SimpleNamespace(
            user_input=user_input,
            assembled_context=memory_context,
            persona_handoff=situation_brief,
            final_response="",
            trace={},
            bus_result=pre_built_bus_result,
            short_term_memory=SimpleNamespace(recent_turns=_wm_recent_turns),
        )

        full_tokens: List[str] = []
        yielded = False

        # 4. Primary S09 streaming path.
        try:
            log.debug("[COGNITIVE] Stream: S09 primary path")
            log_pipeline_stage(9, component="stream", detail=f"generation streaming ({reasoning_mode or 'quick'} mode)")
            log.debug(
                f"[COGNITIVE][PIPELINE] S09_enter "
                f"req={_eli_pipeline_req} "
                f"mode={reasoning_mode or 'quick'} "
                f"ctx_chars={len(situation_brief)} "
                f"memory_chars={len(pre_built_memory_context or str())} "
                f"bus_result={bool(pre_built_bus_result)}"
            )
            _eli_pipe_stream(
                "S09_enter",
                mode=(reasoning_mode or "quick"),
                ctx_chars=len(situation_brief),
                memory_chars=len(pre_built_memory_context or str()),
                bus_result=bool(pre_built_bus_result),
            )
            _phatic_gen: Dict[str, Any] = {}
            if _phatic_stream:
                try:
                    from eli.core.hardware_profile import runtime_cpu_only as _cpu_only2
                    if _cpu_only2():
                        _phatic_gen["max_tokens"] = min(96, _phatic_generation_budget())
                except Exception:
                    log.debug("suppressed exception", exc_info=True)
            for piece in self.generate_stream_from_assembled_prompt(
                prompt,
                working_memory=wm,
                reasoning_mode=reasoning_mode,
                gen_overrides=_phatic_gen or None,
            ):
                full_tokens.append(piece)
                yielded = True
                yield piece

            if yielded:
                final_text = self._govern_visible_response(
                    prompt,
                    "".join(full_tokens).strip(),
                    memory_context=memory_context or situation_brief,
                    is_grounded=bool(memory_context or situation_brief),
                )
                if final_text:
                    try:
                        self._store_assistant_turn(final_text)
                    except Exception as _store_err:
                        log.debug(f"[COGNITIVE] Stream assistant-turn store failed: {_store_err}")
                    # ── S10: confidence scoring ───────────────────────────────
                    try:
                        _s10_intent_conf = float(
                            (getattr(pre_built_bus_result, "intent_confidence", None)
                             or 0.6) if pre_built_bus_result else 0.6
                        )
                        _s10_score = self._score_response_confidence(
                            prompt, final_text, memory_context, _s10_intent_conf, None)
                        _s10_agent_conf = float(
                            getattr(pre_built_bus_result, "aggregated_confidence", 0.0) or 0.0
                        ) if pre_built_bus_result else 0.0
                        _s10_label = str(
                            getattr(pre_built_bus_result, "confidence_label", "?") or "?"
                        ) if pre_built_bus_result else "?"
                        _s10_threshold = 0.54 if (reasoning_mode or "quick") == "quick" else 0.66
                        _s10_pass = "PASS" if _s10_score >= _s10_threshold else "LOW"
                        log_pipeline_stage(
                            10, component="stream",
                            detail=(f"confidence response={_s10_score:.2f} agent={_s10_agent_conf:.2f} "
                                    f"({_s10_label}) threshold={_s10_threshold:.2f} [{_s10_pass}]"))
                        # A low confidence score is a quality signal, not a code bug: no traceback or file for the
                        # self-heal patcher, and filing it polluted the failure log and made casual low-confidence
                        # turns look like recurring bugs. Debug-log it, don't file it.
                        if _s10_score < _s10_threshold:
                            log.debug(f"[COGNITIVE] low stream confidence score={_s10_score:.2f} "
                                      f"(agent={_s10_agent_conf:.2f}, mode={reasoning_mode or 'quick'})")
                    except Exception as _s10_err:
                        log_pipeline_stage(10, component="stream", detail=f"confidence scoring failed: {_s10_err}")
                # ── Stream meta publish ───────────────────────────────────────
                # _last_request_meta is not updated by the streaming generator path;
                # publish it here so the GUI confidence badge reflects this turn.
                try:
                    _s_grounding = float(
                        getattr(pre_built_bus_result, "grounding_confidence", 0.0) or 0.0
                    ) if pre_built_bus_result else 0.0
                    _s_agg = float(
                        getattr(pre_built_bus_result, "aggregated_confidence", 0.0) or 0.0
                    ) if pre_built_bus_result else 0.0
                    _s_agents = list(
                        getattr(pre_built_bus_result, "agents_used", []) or []
                    ) if pre_built_bus_result else []
                    _s_label = str(
                        getattr(pre_built_bus_result, "confidence_label", "") or ""
                    ) if pre_built_bus_result else ""
                    # "confidence" is this turn's own response score (S10, above) — the
                    # number the GUI badge is meant to show. "aggregated_confidence" is the
                    # agent-bus telemetry, a different, supplementary number. This used to store
                    # the agent aggregate in BOTH fields, which is 0.0 for any phatic turn (the
                    # agent bus is deliberately skipped for those) — the badge read "conf 0.00"
                    # for a reply S10 had just scored 0.79.
                    try:
                        _s_confidence = float(_s10_score)
                    except Exception:
                        _s_confidence = _s_agg
                    self._last_request_meta = {
                        "action": "CHAT",
                        "result_action": "CHAT",
                        "route_action": "CHAT",
                        "request_id": str(_eli_pipeline_req or ""),
                        "reasoning_mode": str(reasoning_mode or "quick"),
                        "agents_used": _s_agents,
                        "aggregated_confidence": _s_agg,
                        "confidence": _s_confidence,
                        "grounding_confidence": _s_grounding,
                        "confidence_label": _s_label,
                        "evidence_used": bool(pre_built_memory_context),
                        "grounded": bool(pre_built_memory_context),
                        "response_chars": len(final_text),
                        "response_text": final_text[:_TRACE_TEXT_CHARS],
                        "response_truncated": len(final_text) > _TRACE_TEXT_CHARS,
                        "user_input": str(user_input or "")[:400],
                    }
                    # Persist it, not just the in-memory badge. This block only set _last_request_meta, so a
                    # streamed CHAT (every ordinary GUI turn) never wrote last_trace.json, and "What was the last
                    # message you sent?" answered from whichever run last wrote the file (106 minutes and a restart
                    # earlier, with full confidence).
                    from eli.runtime.last_trace import save_last_trace as _save_lt
                    _save_lt(dict(self._last_request_meta))
                except Exception as _smeta_err:
                    log.debug(f"[PIPELINE] Stream meta publish failed: {_smeta_err}")
                log.debug(f"[COGNITIVE][TIMING] stream_total={_time.perf_counter() - started:.3f}s")
                return

            log.debug("[COGNITIVE] Stream: S09 primary path yielded zero visible tokens")
            log.debug(
                f"[COGNITIVE][PIPELINE] S09_zero_token "
                f"req={_eli_pipeline_req} "
                f"mode_at_check={reasoning_mode or None} "
                f"full_tokens_count={len(full_tokens)} "
                f"situation_brief_len={len(situation_brief)}"
            )
            _eli_pipe_stream(
                "S09_zero_token",
                mode_at_check=(reasoning_mode or None),
                full_tokens_count=len(full_tokens),
                situation_brief_len=len(situation_brief),
            )

            _mode_now = str(reasoning_mode or "quick").strip().lower()
            if _mode_now not in {"quick", "fast", "direct"}:
                _fault = (
                    "Internal cognition-pipeline fault: S09 produced zero visible tokens while "
                    f"reasoning_mode={_mode_now}. I am blocking direct GGUF fallback because this is a "
                    "non-Quick mode. The correct path is router → AgentBus plan → memory/context grounding "
                    "→ S09 synthesis → S10 governor. Current failure point: generate_stream_from_assembled_prompt "
                    "returned no visible chunks."
                )
                yield _fault
                try:
                    self._store_assistant_turn(_fault)
                except Exception:
                    log.debug("suppressed exception", exc_info=True)
                log.debug(f"[COGNITIVE][TIMING] stream_total={_time.perf_counter() - started:.3f}s")
                return

        except Exception as _stage11_err:
            log.debug(f"[COGNITIVE] Stream S09 primary failed: {_stage11_err}")
            _mode_now = str(reasoning_mode or "quick").strip().lower()
            if _mode_now not in {"quick", "fast", "direct"}:
                _fault = (
                    "Internal cognition-pipeline fault: S09 raised an exception in a non-Quick mode. "
                    f"reasoning_mode={_mode_now}; error={_stage11_err}. Direct GGUF fallback blocked."
                )
                yield _fault
                return

        # 5. Same-dispatch direct GGUF fallback. QUICK MODE ONLY.
        try:
            _mode_now = str(reasoning_mode or "quick").strip().lower()
            if _mode_now not in {"quick", "fast", "direct"}:
                log.debug(f"[COGNITIVE] Direct GGUF fallback blocked for non-Quick mode: {_mode_now}")
                return

            log.debug("[COGNITIVE] Stream: direct gguf fallback path")
            log.debug(f"[COGNITIVE][PIPELINE] gguf_fallback req={_eli_pipeline_req} mode_now={_mode_now!r}")
            _eli_pipe_stream("gguf_fallback", mode_now=_mode_now)
            from eli.cognition import gguf_inference as _gi

            try:
                from eli.core.runtime_settings import load_settings as _load_settings
                _settings = _load_settings()
            except Exception:
                _settings = {}

            try:
                max_tokens = int(self._generation_settings().get("max_tokens", _settings.get("max_tokens", 512)) or 512)
            except Exception:
                max_tokens = 512
            if max_tokens <= 0:
                max_tokens = 512

            try:
                temperature = float(_settings.get("temperature", 0.7) or 0.7)
            except Exception:
                temperature = 0.7

            direct_prompt = (
                "You are ELI. Use the grounding package below and answer the user directly. "
                "Do not speak as a generic AI assistant. Do not claim you lack memory or identity. "
                "For repeated failures, repairs, and audits, give cause, evidence, fix, and verification.\n\n"
                "--- GROUNDING PACKAGE ---\n"
                f"{situation_brief}\n\n"
                "--- USER MESSAGE ---\n"
                f"{prompt}\n\n"
                "--- ELI RESPONSE ---\n"
            )

            try:
                direct_stream = _gi.generate(
                    direct_prompt,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    stream=True,
                )
            except TypeError:
                direct_stream = _gi.generate(
                    direct_prompt,
                    max_tokens=max_tokens,
                    stream=True,
                )

            if isinstance(direct_stream, str):
                direct_iter = [direct_stream]
            else:
                direct_iter = direct_stream

            for chunk in direct_iter:
                piece = ""
                if isinstance(chunk, dict):
                    piece = str(
                        chunk.get("response")
                        or chunk.get("content")
                        or chunk.get("text")
                        or ""
                    )
                    if not piece:
                        try:
                            piece = str(chunk["choices"][0]["delta"].get("content", ""))
                        except Exception:
                            piece = ""
                else:
                    piece = str(chunk or "")

                if not piece:
                    continue

                full_tokens.append(piece)
                yielded = True
                # Stream live tokens immediately in the direct fallback path.
                yield piece

            if yielded:
                final_text = self._govern_visible_response(
                    prompt,
                    "".join(full_tokens),
                    memory_context=situation_brief,
                    is_grounded=bool(situation_brief),
                )
                if final_text:
                    try:
                        self._store_assistant_turn(final_text)
                    except Exception as _store_err:
                        log.debug(f"[COGNITIVE] Stream direct-fallback store failed: {_store_err}")
                log.debug(f"[COGNITIVE][TIMING] stream_total={_time.perf_counter() - started:.3f}s")
                return

        except Exception as _direct_err:
            log.debug(f"[COGNITIVE] Stream direct gguf fallback failed: {_direct_err}")

        # 6. Final visible failure. This should only happen if both generation paths failed.

        try:
            from eli.execution.router_enhanced import route as _p41_route2
            _p41_text2 = str(user_input or "").strip()
            _p41_r2 = _p41_route2(_p41_text2) if _p41_text2 else {}
            if isinstance(_p41_r2, dict):
                _p41_action2 = str(_p41_r2.get("action") or "").upper()
            else:
                _p41_action2 = str(getattr(_p41_r2, "action", "") or "").upper()
            if _p41_action2 in {"VOLUME"}:
                log.debug(f"[COGNITIVE][PHASE41] no-visible-output suppressed for silent action: {_p41_action2}")
                return
        except Exception as _p41_suppress_err:
            log.debug(f"[COGNITIVE][PHASE41] no-visible suppressor skipped: {_p41_suppress_err}")
        try:
            # (the routed action is not a name in this function; the check above routes for it)
            _p43_user = str(user_input or '').strip().lower()
            if _p43_user in ('volume up', 'volume down', 'volume mute', 'mute', 'unmute'):
                log.debug('[COGNITIVE][PHASE43] silent direct action completed; suppressing no-visible-output error.')
                return
        except Exception as _p43_e:
            log.debug(f'[COGNITIVE][PHASE43] silent-action suppress check failed: {_p43_e}')
        msg = "❌ CognitiveEngine stream produced no visible output after S09 and direct GGUF fallback."
        log.debug(f"[COGNITIVE] {msg}")
        yield msg
        return

    def _trim_enhanced_system_for_stream(self, enhanced_system: str, max_chars: int) -> str:
        """Trim retrieved history first; keep SITUATION BRIEF + anti-repeat intact."""
        text = str(enhanced_system or "")
        if len(text) <= max_chars:
            return text
        _hist_start = "--- CONVERSATION HISTORY"
        _hist_end = "--- END HISTORY ---"
        if _hist_start in text and _hist_end in text:
            pre, rest = text.split(_hist_start, 1)
            hist_body, post = rest.split(_hist_end, 1)
            _hist_budget = max(200, max_chars - len(pre) - len(post) - len(_hist_start) - len(_hist_end) - 8)
            if _hist_budget < len(hist_body):
                # what was cut is the end of the retrieved block, which is not "older" history
                hist_body = hist_body[: _hist_budget - 40].rstrip() + "\n…[the rest of this context trimmed to fit]…"
            trimmed = pre + _hist_start + hist_body + _hist_end + post
            if len(trimmed) <= max_chars:
                return trimmed
            text = trimmed
        if len(text) > max_chars:
            _head = max(400, int(max_chars * 0.65))
            _tail = max(200, max_chars - _head - 48)
            text = (
                text[:_head].rstrip()
                + "\n\n…[context trimmed to fit the model]…\n\n"
                + text[-_tail:].lstrip()
            )
        return text

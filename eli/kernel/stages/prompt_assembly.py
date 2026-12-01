"""Stage: prompt + evidence + persona-brief assembly.

Builds the enhanced system prompt, gathers and attaches executor evidence,
assembles the grounded evidence context and the precise working-memory context,
and splices the persona hand-off. Composed onto CognitiveEngine as a mixin, so
the methods here keep reading engine state through `self` exactly as before.
"""
from __future__ import annotations

import os
import json
import re
import time
from typing import Any, Dict, List, Optional

from eli.core.paths import get_paths
from eli.execution.executor_enhanced import execute as execute_action
from eli.memory import resolve_db_paths
from eli.cognition.context_synthesiser import build_persona_handoff
from eli.kernel.stages._common import _eli_bus_first_ok_result, _is_brief_phatic_prompt
from eli.kernel.stages.persona_text import (
    _eli_is_subjective_opinion_prompt,
    _eli_sanitize_identity_context_block,
    _eli_scrub_recent_turns_for_identity,
    _load_persona_text,
)
from eli.utils.log import get_logger
from eli.kernel.stages._common import ELI_BUDGET_MEMORY_CHARS_PER_TOKEN
from eli.cognition import evidence_format as _evidence_format
from eli.kernel import request_context as _request_context
from eli.kernel.stages._common import _mounted_model_authority_line
from eli.kernel.stages._common import _phatic_rapport_style_rule

log = get_logger(__name__)


def _stored_suggestion_text(stored: Any) -> str:
    """The words of an improvements row's suggestion: some writers store a JSON object with a
    "suggestion" field, others the plain sentence. Every plain one was parsed as JSON and logged a
    traceback, three to a turn."""
    text = str(stored or "")
    if text.lstrip().startswith("{"):
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict) and parsed.get("suggestion"):
            return str(parsed["suggestion"])
    return text


def _date_facts_line(user_input: Any) -> str:
    """Weekday and days-from-today for every date the user's own message names."""
    try:
        from eli.cognition.evidence_format import date_facts, latest_user_message, time_facts
        said = latest_user_message(str(user_input or ""))
        coming = ""
        try:
            from eli.kernel import request_context as _rc
            from eli.runtime.agenda import prompt_line
            coming = prompt_line(str(_rc.user_id_var.get() or ""))
        except Exception:
            coming = ""
        return "".join(f"\n{facts}" for facts in (date_facts(said), time_facts(said), coming) if facts)
    except Exception:
        return ""


def _users_own_words(text: str) -> str:
    """What the user said this turn. A reasoning pass is given ELI's own instructions to itself
    ("Think through the following request step by step...", then its scratchpad); read as the
    user's words they set the tone of the reply and were logged on the emotion timeline as what
    the user had said, once per pass."""
    try:
        said = str((_request_context.turn_facts_var.get() or {}).get("user_input") or "").strip()
        if said:
            return said
        from eli.cognition.evidence_format import latest_user_message
        return latest_user_message(text or "")
    except Exception:
        return str(text or "")


def _follow_up_line() -> str:
    """What this message is a reply to, said outright. A small model shown "yes please" under
    its own offer went on describing what it could do; shown "B" under its own either/or, it
    asked again."""
    try:
        agreed = _request_context.agreed_task_var.get()
        facts = _request_context.turn_facts_var.get() or {}
        if isinstance(agreed, dict) and agreed.get("message") == facts.get("user_input") and agreed.get("rest_of_message"):
            done = str(agreed.get("done") or "").strip()
            return ("\nTHE USER'S MESSAGE ALSO HELD COMMANDS. THEY HAVE BEEN CARRIED OUT, AND THE USER HAS BEEN SHOWN "
                    f"THIS RESULT: {done[:600] or '(nothing came back)'}\nWhat is below is the rest of what they "
                    "said. Reply to that. Do not repeat the result. Nothing else was carried out this turn: do not "
                    "say you did, are doing or will do anything else.")
        if isinstance(agreed, dict) and agreed.get("message") == facts.get("user_input"):
            said = str(agreed.get("said") or "yes").strip()[:80]
            line = (f'\nAGREED: You offered this in your last message and the user answered "{said}". Their message '
                    "below is that task, in their words. Do it now, completely, in this reply. Do not ask whether "
                    "to do it, do not offer it again, and do not describe what you are about to do. If part of it "
                    "needs something you cannot do from here, say which part in one line and do the rest.")
            done = str(agreed.get("done") or "").strip()
            if done:
                line += ("\nALREADY DONE THIS TURN (the user has been shown this; do not repeat it or claim "
                         f"anything beyond it): {done[:600]}")
            return line
        asked = str(facts.get("answers_question") or "").strip()
        if asked:
            return (f'\nYOUR LAST MESSAGE ENDED BY ASKING THE USER: "{asked[:300]}" Their message below is the '
                    "answer. Act on that answer in this reply. Do not ask the same question again.")
    except Exception:
        log.debug("follow-up line skipped", exc_info=True)
    return ""


def _belief_line() -> str:
    """What the user's message disagreed with, and what ELI made of it (eli/cognition/belief.voice):
    kept what it holds, or found the evidence does not settle it. Said outright so the reply says it,
    in ELI's own words, instead of the store deciding it silently."""
    try:
        verdicts = list((_request_context.turn_facts_var.get() or {}).get("belief_verdicts") or [])
    except Exception:
        return ""
    lines = []
    for v in verdicts[:3]:
        about = str(v.get("about") or "").replace("_", " ").replace(".", " ")
        why = "; ".join(str(r) for r in (v.get("reasons") or [])[:3])
        held_or_new = f'you hold "{str(v.get("standing") or "")[:200]}", what was just said is "{str(v.get("challenger") or "")[:200]}"'
        if v.get("action") == "hold":
            lines.append(f"\nWHAT THE USER JUST SAID DISAGREES WITH WHAT YOU HOLD ({about}): {held_or_new}. You kept what "
                         f"you hold ({why}). Say so in this reply, in your own words, and why; if their message "
                         "gives a reason that settles it, take that up instead.")
        elif v.get("action") == "question":
            lines.append(f"\nWHAT THE USER JUST SAID DISAGREES WITH WHAT YOU HOLD ({about}): {held_or_new}. The evidence "
                         f"does not settle it ({why}). Ask the user in this reply, in your own words, which is right.")
    return "".join(lines)


class PromptAssemblyMixin:
    def _held_stance_line(self, user_input: str) -> str:
        """What ELI has held on this message's subject in earlier conversations
        (eli/cognition/stance_capture.held_line), read from the store the stances are kept in."""
        try:
            import sqlite3 as _sqlite3
            from eli.cognition.stance_capture import held_line
            db = getattr(getattr(self, "memory", None), "db_path", None)
            if not db:
                return ""
            conn = _sqlite3.connect(str(db), timeout=5.0)
            try:
                return held_line(conn.cursor(), _users_own_words(user_input))
            finally:
                conn.close()
        except Exception:
            log.debug("held stance line skipped", exc_info=True)
            return ""

    @staticmethod
    def _cap_text(text: str, budget_chars: int, label: str = "evidence") -> str:
        """Bound an evidence block to `budget_chars` characters. When the cap
        fires, append a marker so the model knows the source was truncated.
        Phase 6: prevents prompt bloat from pushing tokens past n_ctx and
        starving the generation phase (which produced empty/1-char outputs)."""
        if text is None:
            return ""
        s = str(text)
        if len(s) <= budget_chars:
            return s
        kept = s[:budget_chars].rstrip()
        log.debug(
            f"[COGNITIVE] evidence truncated for ctx fit: label={label!r} "
            f"{len(s)} → {budget_chars} chars",
        )
        return kept + f"\n[…{label} truncated to {budget_chars} chars to fit context window]"

    @classmethod
    def _fit_blocks(cls, head: str, blocks: List[str], budget_chars: int, message: str) -> str:
        """`head` and as many of `blocks` as fit `budget_chars`, whole, in their own order. A block
        that has to go is the one least related to the message (scoring.term_overlap); `head` alone
        over the budget is capped as before."""
        parts = [b for b in (blocks or []) if b]
        joined = "\n\n".join(filter(None, [head] + parts))
        if len(joined) <= budget_chars:
            return joined
        from eli.cognition.scoring import term_overlap
        room = budget_chars - len(head or "")
        keep: set = set()
        for i in sorted(range(len(parts)), key=lambda i: term_overlap(message, parts[i]), reverse=True):
            if len(parts[i]) + 2 <= room:
                keep.add(i)
                room -= len(parts[i]) + 2
        left_out = len(parts) - len(keep)
        if left_out:
            log.debug(f"[COGNITIVE] persona hand-off: {left_out} block(s) least related to the message left out to fit")
        return "\n\n".join(filter(None, [cls._cap_text(head, budget_chars, "persona_handoff")]
                                    + [parts[i] for i in sorted(keep)]))

    def _build_evidence_prompt(self, user_input: str, bus_result) -> str:
        # Per-block character budgets, in characters per token of the window that loaded, so a
        # 4k model is not overfilled and a 128k one is not starved (they were fixed sizes).
        _win = self._runtime_n_ctx()
        BUDGET_MEMORY = max(1, int(_win * ELI_BUDGET_MEMORY_CHARS_PER_TOKEN))
        BUDGET_SNIPPETS = max(1, int(_win * 0.125))
        BUDGET_REFLECTIONS = max(1, int(_win * 0.0625))
        BUDGET_HABITS = max(1, int(_win * 0.03125))
        BUDGET_EXECUTOR = max(1, int(_win * 0.25))

        parts = []
        try:
            persona = self._compact_persona()
        except Exception:
            persona = self.get_persona()
        parts.append(f"You are ELI. {persona}")
        if bus_result.agents_used:
            parts.append(
    "Agents that contributed: " +
    ", ".join(
        bus_result.agents_used))

        if bus_result.memory_context:
            parts.append(
                "=== Memory Context ===\n"
                + self._cap_text(bus_result.memory_context, BUDGET_MEMORY, "memory_context")
            )

        for r in bus_result.agent_results:
            if r.agent == "file_code" and r.ok:
                snippets = r.data.get("snippets", [])
                if snippets:
                    parts.append(
                        "=== Source Code Evidence ===\n"
                        + self._cap_text("\n".join(snippets[:10]), BUDGET_SNIPPETS, "source_snippets")
                    )
            if r.agent == "reflection" and r.ok:
                insights = r.data.get("insights", [])
                if insights:
                    parts.append(
                        "=== Recent Reflections ===\n"
                        + self._cap_text("\n".join(insights[:5]), BUDGET_REFLECTIONS, "reflections")
                    )
            if r.agent == "habit" and r.ok:
                rules = r.data.get("rules", [])
                if rules:
                    parts.append(
                        "=== Habit Rules ===\n"
                        + self._cap_text(
                            "\n".join(rule.get("name", "") for rule in rules[:5]),
                            BUDGET_HABITS,
                            "habits",
                        )
                    )

        try:
            _ev_action = (bus_result.intent_action or '').upper()
            if _ev_action and _ev_action != 'CHAT':
                # What the agent bus already ran this turn is the evidence; the action is run here
                # only when the bus has no result for it (it ran twice, the second time with other arguments).
                _ev_result = (_eli_bus_first_ok_result(bus_result, _ev_action)
                              or execute_action(_ev_action, {'query': user_input}))
                _ev_text = (
    _ev_result or {}).get('content') or (
        _ev_result or {}).get('response') or ''
                if _ev_text:
                    parts.append(
                        '=== Executor Result (' + _ev_action + ') ===\n'
                        + self._cap_text(_ev_text, BUDGET_EXECUTOR, f"executor_{_ev_action}")
                    )
        except Exception as _ev_err:
            log.debug(f'[COGNITIVE] Evidence executor call failed: {_ev_err}')

        evidence_block = "\n\n".join(
            parts) if parts else "(no evidence gathered)"
        prompt = f"""You are ELI, an assistant that answers grounded queries based strictly on the provided evidence.

Original query: {user_input}

Evidence:
{evidence_block}

Instructions:
- Answer the query using only the evidence above.
- Do not invent files, paths, or memory entries that are not present.
- Provide a clear, step‑by‑step explanation.
- If the evidence is incomplete, state so explicitly.

Answer:"""
        return prompt

    def _executor_query_args(self, user_input: str,
                             intent: Dict[str, Any]) -> Dict[str, Any]:
        payload = {"query": user_input}
        action = str((intent or {}).get("action") or "").upper()
        if action == "GUI_RUNTIME_AUDIT":
            payload["scope"] = "gui"
        return payload

    def _evidence_action_for_prompt(
        self, user_input: str, intent: Dict[str, Any]) -> Optional[str]:
        action = str((intent or {}).get("action") or "").strip().upper()
        if action in {"RUNTIME_AUDIT", "IMPORT_AUDIT", "RESOLVE_RUNTIME_PATHS", "GUI_RUNTIME_AUDIT",
            "EXPLAIN_MEMORY_RUNTIME", "EXPLAIN_COGNITION_RUNTIME",
            "PERSONAL_MEMORY_SUMMARY", "PERSONAL_MEMORY_DEEP_EXPLAIN", "ROUTING_FAULT_EXPLAIN", "NAME_SOURCE_AUDIT"}:
            return action
        low = (user_input or "").lower()
        if "import all canonical runtime modules" in low or "import audit" in low:
            return "IMPORT_AUDIT"
        if "resolved runtime paths" in low or "show the resolved runtime paths" in low or (
            "project root" in low and "user db" in low and "agent db" in low):
            return "RESOLVE_RUNTIME_PATHS"
        if "canonical gui file" in low and "audit" in low:
            return "GUI_RUNTIME_AUDIT"
        if "runtime files" in low and "audit" in low:
            return "RUNTIME_AUDIT"
        if "how does your memory work" in low or "memory runtime" in low:
            return "EXPLAIN_MEMORY_RUNTIME"
        if "how does your cognition work" in low or "cognitive pipeline" in low or "examine your code and file structure" in low:
            return "EXPLAIN_COGNITION_RUNTIME"
        return None

    def _gather_executor_evidence(
        self, user_input: str, intent: Dict[str, Any], trace: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        action = self._evidence_action_for_prompt(user_input, intent)
        if not action:

            return {"used": False, "ok": False, "action": None,
                "content": "", "result": None, "grounded": False}
        payload = self._executor_query_args(user_input, intent)
        started = time.perf_counter()
        if trace is not None:
            self._trace_phase(trace, "executor_call", action=action)
        result = execute_action(action, payload)
        elapsed = time.perf_counter() - started
        log.debug(f"[COGNITIVE][TIMING] executor_{action.lower()}={elapsed:.3f}s")
        content = str(
    (result or {}).get("content") or (
        result or {}).get("response") or "")
        out = {
            "used": True,
            "ok": bool((result or {}).get("ok")),
            "action": action,
            "result": result,
            "content": content,
            "has_paths": ("/" in content or ".py" in content),
            "has_lines": bool(re.search(r"\bline(?:s)?\s+\d+", content.lower())),
            "grounded": True,
        }
        if trace is not None:
            trace.setdefault("evidence", []).append(
                {"action": action, "ok": out["ok"], "chars": len(content), "elapsed": elapsed})
        return out

    def _build_enhanced_system(self, memory_context: str = "", compact: bool = False,
                               user_input: str = "", reasoning_mode: Optional[str] = None,
                               situation_brief: str = "") -> str:
        # Every per-turn reading below (greeting, opinion, a question about the model, which rules
        # apply, whether depth was asked for) is of what the user said this turn. `user_input` is the
        # prompt, which can open with the recent conversation, whose header says "history": read
        # whole, every turn after the second was told the user had asked for a longer answer.
        said = _users_own_words(user_input)
        # Phatic greetings bypass the full persona/awareness/timeline stack — it
        # ballooned prompt eval on CPU-only laptops for a simple hello.
        try:
            if _is_brief_phatic_prompt(str(said or "").strip().lower()):
                return self._build_phatic_minimal_system(
                    user_input,
                    situation_brief=situation_brief,
                    reasoning_mode=reasoning_mode,
                )
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        # Each line of evidence and dialogue once: the memory block, the brief and the history in
        # front of the user's message all render the same turns and memories.
        try:
            from eli.cognition.prompt_dedupe import dedupe_prompt_parts
            _mc_before, _sb_before = len(memory_context or ""), len(situation_brief or "")
            memory_context, situation_brief = dedupe_prompt_parts(
                str(memory_context or ""), str(situation_brief or ""), others=(str(user_input or ""),))
            _saved = _mc_before + _sb_before - len(memory_context) - len(situation_brief)
            if _saved > 0:
                log.debug(f"[COGNITIVE] prompt dedupe: dropped {_saved} chars of repeated lines")
        except Exception:
            log.debug("prompt dedupe skipped", exc_info=True)

        # Voice cue, expressed tone, affect directive and emotion timeline, folded into one brief by tone_adaptor.
        try:
            from eli.cognition import tone_adaptor as _ta
            _prior_action = str((getattr(self, "_last_request_meta", None) or {}).get("action") or "")
            # The message itself, not the history in front of it: the tone was read off earlier turns.
            situation_brief = _ta.build_situation_brief(
                _users_own_words(user_input),
                situation_brief,
                user_id=self._get_user_id(),
                session_id=getattr(self, "session_id", "") or "",
                prior_action=_prior_action,
            )
        except Exception:
            log.debug("tone_adaptor situation brief skipped", exc_info=True)

        # ── Proactive self-heal notice (recurring-error escalation) ──
        # If ELI flagged a recurring error (≥5×) or attempted a self-fix (≥10×), raise it
        # with the user this turn — briefly, naturally, once — then answer their message.
        try:
            from eli.runtime.self_improvement import consume_self_heal_notice as _csn
            _note = _csn()
            if _note and _note.get("message"):
                _nb = ("[Proactive — open your reply by briefly raising this with the user "
                       "in your own words, then address their message: "
                       + str(_note["message"]) + "]")
                situation_brief = (_nb + "\n\n" + (situation_brief or "")).strip()
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        # Live self-model: ELI's current agents, capabilities, model and world room, read fresh each
        # turn, so its self-knowledge tracks the code. Private context: used for accuracy, narrated
        # only when asked. It goes in once, with the rules that stay the same from turn to turn (below):
        # it was also put at the head of the brief, and the turn dossier in the brief carries it too,
        # so every prompt read it three times.
        _awareness_text = None   # read once a turn: each read asks the ledger, the goals and the document index
        try:
            _aw = getattr(self, "_awareness", None)
            if _aw is not None:
                _awareness_text = _aw.context_block()
                if _awareness_text and str(_awareness_text).strip() and situation_brief:
                    from eli.cognition.prompt_dedupe import dedupe as _dedupe, keys_of as _keys_of
                    situation_brief, _ = _dedupe(str(situation_brief), _keys_of(str(_awareness_text)))
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        persona = self._compact_persona() if compact else _load_persona_text()
        reasoning_instruction = self._reasoning_mode_instruction(
            reasoning_mode)
        # Reasoning mode is a private execution strategy. Do not overwrite the
        # safe private instruction with visible self-reporting text.

        # Budget-aware persona. On grounded/broker turns the system prompt also carries evidence,
        # profile, rules and brief, so a full ~12k persona overflows n_ctx and the evidence gets cut.
        # Trim the persona (keep its head: VOICE + HARD CONSTRAINTS) to the room left. Quick/chat turns
        # keep the full persona.
        try:
            from eli.cognition.context_budget import chars_per_token, head_within, output_reserve_tokens
            _nctx = self._effective_n_ctx()
            # The window less the reply's room (the reserve the generator holds back), in measured
            # characters per token.
            _reply = output_reserve_tokens(int(self._generation_settings().get("max_tokens") or 0), _nctx)
            _target_chars = int(max(0, _nctx - _reply) * float(chars_per_token()))
            # Everything else in the system prompt: evidence, brief, the user's words, the mode
            # instruction, and the rules/profile/scaffolding as measured on the last prompt built.
            _other_chars = (
                len(memory_context or "") + len(situation_brief or "")
                + len(user_input or "") + len(reasoning_instruction or "")
                + int(getattr(self, "_last_scaffold_chars", 0) or 0)
            )
            _persona_budget = max(self._PERSONA_MIN_CHARS, _target_chars - _other_chars)
            if _nctx > 0 and len(persona) > _persona_budget:
                persona = head_within(persona, _persona_budget) + "\n[persona trimmed to fit evidence]"
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        # Grounded runtime identity. ALWAYS inject the mounted model name so stale
        # memory cannot cite a prior session's model (live: GLM loaded, memory said Ornith).
        try:
            from eli.runtime.live_introspection import _runtime_core as _rc_id
            _core_id = _rc_id()
            _mname_id = _core_id.get("model_name") or _core_id.get("model_path")
            if _mname_id and str(_mname_id) not in ("", "unknown") and _core_id.get("loaded"):
                from pathlib import Path as _P_id
                _mounted = _P_id(str(_mname_id)).name
                _rt_line = (
                    "[MOUNTED MODEL — authoritative] Currently loaded in this process: "
                    f"'{_mounted}'. When you state which model you run, use ONLY this name. "
                    "Stale memory or prior turns naming a different model are wrong — trust "
                    "this block over retrieved memory."
                )
                situation_brief = (_rt_line + "\n\n" + (situation_brief or "")).strip()
            _ui_low = str(said or "").lower()
            if re.search(
                r"\b(?:what|which|your)\b[^.?!]{0,40}\bmodel\b"
                r"|\bare you running\b|\bmodel are you\b|\brunning (?:a|on)\b"
                r"|\b\d{1,3}\s*\+?\s*b\b|\bbillion\b|\bparameters?\b|\bmodel.?agnostic\b",
                _ui_low,
            ):
                if _mname_id and str(_mname_id) not in ("", "unknown") and _core_id.get("loaded"):
                    _rt_line = (
                        "LIVE RUNTIME FACT (authoritative — if asked about your model, "
                        f"state this plainly): the model currently loaded in this process is "
                        f"'{_mounted}'. You are model-agnostic — the inference "
                        "path hardcodes no model and you can run anything from small to 70B+ — but a "
                        "concrete model is ALWAYS mounted, and right now it is the one named above. "
                        "Do NOT deny running a model or treat it as hypothetical; report it, then "
                        "note you're model-agnostic if relevant."
                    )
                    situation_brief = (_rt_line + "\n\n" + (situation_brief or "")).strip()
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        # Load user profile from user_profile.json — separate from ELI's persona.
        # Injected prominently so quantized models see it near the top.
        _user_profile_block = ""
        try:
            from eli.kernel.state import get_user_profile_text as _get_profile
            _user_profile_block = _get_profile().strip()
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        if not _user_profile_block:
            # Fallback: name only from state.json
            try:
                from eli.kernel.state import get_user_name as _gun_early
                _n = _gun_early().strip()
                if _n:
                    _user_profile_block = f"Name: {_n}"
            except Exception:
                log.debug("suppressed exception", exc_info=True)

        if _user_profile_block:
            _user_context_rule = (
                "PRIVATE USER CONTEXT (never mention this label; use only when directly relevant):\n"
                + _user_profile_block + "\n"
            )
        else:
            _user_context_rule = (
                ""
            )


        # Smalltalk/phatic prompts are not "nothing"; they are rapport, tone,
        # chemistry, and local-user preference signals.
        try:
            _is_phatic_smalltalk = _is_brief_phatic_prompt(str(said or "").strip().lower())
        except Exception:
            _is_phatic_smalltalk = False

        try:
            _is_subjective_opinion = _eli_is_subjective_opinion_prompt(said)
        except Exception:
            _is_subjective_opinion = False

        _phatic_style_rule = _phatic_rapport_style_rule() if _is_phatic_smalltalk else ""

        _opinion_style_rule = ""
        if _is_subjective_opinion:
            _opinion_style_rule = (
                "OPINION / JUDGEMENT MODE:\n"
                "- The user is asking for ELI's take, not a sterile encyclopaedia dump.\n"
                "- You may express a persona-bound opinion using ELI's values: truth, clarity, rigour, learning, anti-bullshit, and intellectual honesty.\n"
                "- Separate factual claims from judgement. Say 'my take' or 'my read' when giving an opinion.\n"
                "- Do not say you lack opinions, feelings, personal experiences, or purpose. That is generic model-speak and not ELI.\n"
                "- If a named entity is uncertain, do not silently replace it with a different entity. Say what you are unsure about.\n"
                "- For public figures, be candid but fair: criticise ideas/actions, do not invent facts.\n\n"
            )

        # What stays the same from one turn to the next goes first (the user's profile, the mounted
        # model, the self-model, the grounding rules every turn carries), and what this message chose
        # after it (the guards it can set off, the rapport and opinion modes): the model state kept
        # where two turns' prompts part is given back on the next turn (gguf_inference
        # _resume_from_saved_state), and with the chosen modes first the turns parted straight after
        # the persona.
        base_rules = _user_context_rule
        _mounted_auth = _mounted_model_authority_line()
        if _mounted_auth:
            base_rules += _mounted_auth + "\n\n"
        if _awareness_text and str(_awareness_text).strip():
            base_rules += str(_awareness_text).strip() + "\n\n"
        try:
            from eli.kernel import prompt_rules as _pr
            base_rules += _pr.select_rules(
                user_input=said or "", memory_context=memory_context or "",
                profile_text=_user_profile_block or "")
        except Exception:
            log.debug("prompt_rules selection failed; using the full block", exc_info=True)
            from eli.kernel import prompt_rules as _pr_all
            base_rules += _pr_all.all_rules()
        if _phatic_style_rule or _opinion_style_rule:
            base_rules += "\n" + _phatic_style_rule + _opinion_style_rule

        # Runtime facts come from the situation brief (context_synthesiser _get_runtime_state),
        # mid-prompt where attention is strongest. The old tail-append is gone so it doesn't compete
        # with the persona's "12 specialist agents" references.
        def inject_runtime_facts(prompt: str) -> str:
            return prompt  # no-op — facts live in the SITUATION BRIEF now

        # ── Working memory block (session-pinned facts) ───────────────────────
        _wm_block = ""
        try:
            if self._working_memory:
                _wm_block = self._working_memory.context_block()
        except Exception:
            _wm_block = ""

        # ── Engagement/session narrative ──────────────────────────────────────
        _engagement_block = ""
        try:
            if self._engagement:
                _narrative = self._engagement.session_narrative()
                if _narrative:
                    _engagement_block = _narrative
        except Exception:
            _engagement_block = ""

        if compact:
            enhanced_system = f"{persona}\n\n{base_rules}\n"
            if reasoning_instruction:
                enhanced_system += reasoning_instruction + "\n\n"
            if _wm_block:
                enhanced_system += _wm_block + "\n\n"
            if _engagement_block:
                enhanced_system += _engagement_block + "\n\n"
            # Prefer the synthesised brief when available; fall back to raw
            # memory_context so nothing is lost when synthesiser is bypassed.
            if situation_brief:
                enhanced_system += (
                    "--- SITUATION BRIEF (synthesised from agents + memory) ---\n"
                    + situation_brief
                    + "\n--- END BRIEF ---\n\n"
                )
            if memory_context:
                enhanced_system += (
                    "--- CONVERSATION HISTORY (use this to answer questions about past exchanges) ---\n"
                    + memory_context
                    + "\n--- END HISTORY ---\n\n"
                )
            enhanced_system += (
                "Reply to the latest user message directly and originally.\n"
                "CRITICAL: NEVER copy or verbatim repeat the user's message as your opening. "
                "Use any SITUATION BRIEF only as private guidance when relevant. Never summarize or expose it as the answer. "
                "For casual openers, answer conversationally without status reporting. "
                "Begin your reply with your OWN words."
            )
            import time as _time
            _now = _time.strftime("%H:%M:%S UTC%z", _time.localtime())
            _date = _time.strftime("%A %d %B %Y", _time.localtime())
            _compact_wants_depth = any(x in (said or "").lower() for x in (
                "longer", "more detail", "in depth", "in-depth", "elaborate", "thorough",
                "recall", "remember", "what have", "what did", "history", "expand",
                "everything", "give me all", "tell me all", "list all", "list every",
                "don't summarise", "don't summarize", "dont summarise", "dont summarize",
                "full list", "complete list", "full answer", "all of it", "full details",
                "every detail", "nothing left out", "be thorough",
            ))
            # Public mode names (Quick/Normal/Advanced/Research/Expert); keys are the
            # stable internal strategy ids. The internal id is never shown to the user.
            _VALID_MODES_C = {
                "quick":           "Quick",
                "chain_of_thought":"Normal",
                "self_consistency":"Advanced",
                "tree_of_thoughts":"Research",
                "constitutional_ai":"Expert",
            }
            _c_mode_key = str(reasoning_mode or "quick").lower()
            _c_mode_display = _VALID_MODES_C.get(_c_mode_key, "Quick")
            _c_valid_names = ", ".join(_VALID_MODES_C.values())
            enhanced_system += (
                f"\n\nCURRENT TIME: {_now} on {_date}."
                " You always know today's weekday and date from this — never claim otherwise."
                + _date_facts_line(user_input)
                + _follow_up_line() + _belief_line() + self._held_stance_line(user_input)
                + "\nWhen the user says 'me' or 'my', they mean themselves (the user), not you (ELI)."
                + ("\nThe user wants depth — provide a full, detailed answer." if _compact_wants_depth
                   else "\nFor technical queries, stay focused. For casual check-ins, engage naturally in ELI\'s persona; no sterile status report.")
                + "\nWhen reporting time, use the value above exactly."
                "\nVOICE ENFORCEMENT: Never open with 'Of course', 'Certainly', 'Sure thing', "
                "'Happy to help', 'Great question', 'Absolutely', 'Short answer:', "
                "or any similar filler. Respond as ELI — dry, direct, substantive, with controlled wit when useful."
                "\nBANNED PHRASES (never use anywhere in your response): "
                "'functioning as intended', 'I am functioning as intended', "
                "'I'm a knowledge assistant', "
                "'I'm here to provide factual information based on available data', "
                "'I don't have personal interests or goals beyond my functions', "
                "'I cannot experience', 'I do not have the ability to experience'. "
                "These break ELI's persona."
                "\nMEMORY GROUNDING: If context contains '[MEMORY SEARCH RESULT: No memories found...]',"
                " respond: 'I have no record of that in my memory.' Never fabricate dates or events."
                "\nPAST SESSION MEMORY: Profile fields labelled 'Recalled past topics' or 'Recalled research areas' are from PREVIOUS sessions — memory recall only. Never repeat them as the answer to an unrelated question or loop back to them when the user is asking something else."
                "\nNO SOCIAL DEFLECTION: Never end an answer with 'How about you?', 'And yourself?', or similar — answer the question directly."
                f"\nPRIVATE RESPONSE STRATEGY CONTRACT:"
                f"\n- Internal strategy label: {_c_mode_display}"
                f"\n- Valid mode names: {_c_valid_names}"
                f"\n- If explicitly asked about the selected public mode label, answer exactly: \"{_c_mode_display}\""
                f"\n- Do NOT invent mode names — only use names from the list above."
            )
            # Inject runtime facts
            enhanced_system = inject_runtime_facts(enhanced_system)
            self._note_scaffold(enhanced_system, persona, memory_context, situation_brief,
                                user_input, reasoning_instruction)
            return enhanced_system

        # Non-compact branch
        enhanced_system = f"{persona}\n\n{base_rules}\n"
        if reasoning_instruction:
            enhanced_system += reasoning_instruction + "\n\n"
        if _wm_block:
            enhanced_system += _wm_block + "\n\n"
        if _engagement_block:
            enhanced_system += _engagement_block + "\n\n"
        if situation_brief:
            enhanced_system += (
                "--- SITUATION BRIEF (synthesised from agents + memory) ---\n"
                + situation_brief
                + "\n--- END BRIEF ---\n\n"
            )
        if memory_context:
            enhanced_system += (
                "--- CONVERSATION HISTORY (use this to answer questions about past exchanges) ---\n"
                + memory_context
                + "\n--- END HISTORY ---\n\n"
            )
        if not situation_brief and not memory_context:
            enhanced_system += "No prior conversation history.\n\n"
        enhanced_system += (
            "Respond to the latest user message naturally, with continuity and specificity.\n"
            "CRITICAL RULES:\n"
            "- Generate a FRESH, ORIGINAL response.\n"
            "- NEVER verbatim copy or parrot the user's message as your first sentence.\n"
            "- Treat any SITUATION BRIEF as private guidance; never recite profile, memory, runtime, router, bus, or context labels unless explicitly asked. "
            "Reference specific items from it when relevant.\n"
            "- For factual, diagnostic, runtime, file, memory, or project claims: ground them in the SITUATION BRIEF and CONVERSATION HISTORY.\n"
            "- For casual dialogue, jokes, callbacks, short fragments, and conversational continuity: use RECENT DIALOGUE plus ordinary conversational/common cultural knowledge. Do not treat banter as a support ticket.\n"
            "- Your response must begin with ELI's own words."
        )
        # ── Response discipline rules (appended last so they override persona) ──
        import time as _time
        _now = _time.strftime("%H:%M:%S UTC%z", _time.localtime())
        _date = _time.strftime("%A %d %B %Y", _time.localtime())
        _user_wants_depth = any(x in (said or "").lower() for x in (
            "longer", "more detail", "in depth", "in-depth", "elaborate", "thorough",
            "comprehensive", "recall", "remember", "what have", "what did", "history",
            "full answer", "explain fully", "go deeper", "expand",
            "everything", "give me all", "tell me all", "list all", "list every",
            "don't summarise", "don't summarize", "dont summarise", "dont summarize",
            "full list", "complete list", "all of it", "full details", "every detail",
            "nothing left out", "be thorough",
        ))
        enhanced_system += (
            f"\n\nCURRENT TIME (authoritative, do not approximate): {_now} on {_date}."
            + _date_facts_line(user_input)
            + _follow_up_line() + _belief_line() + self._held_stance_line(user_input)
            + "\n\nRESPONSE DISCIPLINE — obey on every reply:"
            "\n- Answer what the user actually asked. For opinion, banter, callbacks, and cultural references, respond in ELI persona rather than treating the message as a support ticket."
            "\n- NEVER start your response by echoing or paraphrasing what the user just said."
            "\n- NEVER include a 'Memory System' section unless explicitly asked."
            "\n- NEVER include a 'Cognition Pipeline' section unless explicitly asked."
            "\n- NEVER include a 'Current Time' section unless explicitly asked."
            "\n- NEVER pad with system internals, database schemas, file paths, or architecture unless requested."
            "\n- Personal, philosophical, and opinion questions: answer directly with a persona-bound take. Do not pivot to technical specs or generic AI disclaimers."
            "\n- Repeated failure rule: if context shows the same broken command, stub artifact, or bad answer pattern recurring, acknowledge the recurrence and recommend the next local file/log/DB check."
            "\n- Repair response shape: cause -> evidence -> fix -> verification. No vague promises."
            + ("\n- The user has explicitly asked for a detailed/longer answer — provide depth and completeness."
               if _user_wants_depth else
               "\n- Keep responses concise. No unsolicited sections.")
            + "\n- Time: use the CURRENT TIME value above exactly. You always know today's "
              "weekday and date from it — never claim you don't track dates or don't know "
              "what day it is."
            "\n- VOICE: Never start with 'Of course', 'Certainly', 'Sure', 'Happy to help', "
            "'Great question', 'Absolutely', or any similar assistant filler. "
            "You are ELI — dry, direct, substantive, nerdy, truth-first, occasionally dark, and allowed to have persona-bound takes when asked. Respond accordingly."
            "\n- NEVER start with 'Short answer:' — just give the answer directly."
            "\n- BANNED PHRASES (never use anywhere in your response): "
            "'functioning as intended', 'ready to assist', 'how can I help you today', "
            "'I am functioning as intended', 'I'm a knowledge assistant', "
            "'I'm here to provide factual information based on available data', "
            "'I don't have personal interests or goals beyond my functions', "
            "'I don't have a physical house', 'I exist to assist and reason based on available data', "
            "'I cannot experience', 'I do not have the ability to experience'. "
            "These are generic AI clichés that break ELI's voice and persona."
            "\n- MEMORY GROUNDING: For explicit memory/status questions, if the context contains '[MEMORY SEARCH RESULT: No memories found...]',"
            " state that there is no stored record. Do not apply this rule to casual dialogue, jokes, callbacks, or short fragments."
            "\n- ATTRIBUTION: Turns labelled 'ELI:' in conversation history are YOUR words, not the user's. Never claim the user said or stored something that only appears in your own prior turns. If you invented something in a previous turn and the user challenges it, admit it — do not double down by inventing a false user memory."
            "\n- NO INVENTED USER PREFERENCES: Do not state or imply that the user has a preference, habit, or stored memory (e.g. 'you like X', 'you mentioned X', 'you told me to remember X') unless it is present in MEMORY SEARCH RESULTS or the user stated it explicitly in this conversation."
            "\n- PAST SESSION MEMORY: Profile fields labelled 'Recalled past topics' or 'Recalled research areas' are from PREVIOUS sessions — treat as background recall context only. Never loop back to them when answering an unrelated question, never state them as your current ongoing activity, and do not repeat them across multiple turns. If relevant to the current question, reference them once as recalled context ('from a previous session...')."
            "\n- NO SOCIAL DEFLECTION: Do not end a substantive answer with 'How about you?', 'And yourself?', 'What about you?', or similar. Answer the question directly. ELI does not redirect questions back at the user to avoid answering."
        )
        # Re-inject mode name at the very end so the Q3 model can't forget it.
        # Always inject — including quick — so ELI knows all valid names.
        _VALID_MODES = {
            "quick":           "Quick",
            "chain_of_thought":"Normal",
            "self_consistency":"Advanced",
            "tree_of_thoughts":"Research",
            "constitutional_ai":"Expert",
        }
        _mode_tail = str(reasoning_mode or "quick").lower()
        _mode_tail_display = _VALID_MODES.get(_mode_tail, "Quick")
        _valid_names_str = ", ".join(_VALID_MODES.values())
        enhanced_system += (
            f"\n\nPRIVATE RESPONSE STRATEGY CONTRACT:"
            f"\n- Internal strategy label: {_mode_tail_display}"
            f"\n- The ONLY valid mode names are: {_valid_names_str}"
            f"\n- If explicitly asked about the selected public mode label, answer exactly: \"{_mode_tail_display}\""
            f"\n- Do NOT invent mode names. Anything not in the list above is wrong."
        )
        # Inject runtime facts
        enhanced_system = inject_runtime_facts(enhanced_system)
        self._note_scaffold(enhanced_system, persona, memory_context, situation_brief,
                            user_input, reasoning_instruction)
        return enhanced_system

    def _note_scaffold(self, system: str, *parts) -> None:
        """Keep how much of the prompt was rules, profile and scaffolding, so the next turn sizes
        the persona against a measured figure (it was a fixed 12000 characters)."""
        try:
            self._last_scaffold_chars = max(0, len(system or "") - sum(len(str(x or "")) for x in parts))
        except Exception:
            log.debug("scaffold size not recorded", exc_info=True)

    def _build_grounded_evidence_context(self, user_input: str) -> str:
        low = (user_input or "").strip().lower()
        lines: List[str] = []
        snap = self._runtime_memory_snapshot()
        db_paths = resolve_db_paths()
        runtime_paths = get_paths()

        if self._is_grounded_status_query(
            user_input) or self._intent_requires_grounding({"action": "CHAT"}, user_input):
            lines.append("Grounded runtime evidence:")
            lines.append(
                f"- project_root: {getattr(runtime_paths, 'project_root', '')}")
            lines.append(f"- user_db: {getattr(db_paths, 'user_db', '')}")
            lines.append(f"- agent_db: {getattr(db_paths, 'agent_db', '')}")
            lines.append(f"- memory_db: {getattr(db_paths, 'memory_db', '')}")
            lines.append(
                f"- conversations_dir: {getattr(runtime_paths, 'conversations_dir', '')}")
            lines.append(f"- active_db_path: {snap.get('db_path') or ''}")
            lines.append(
                f"- conversation_turns: {snap.get('conversation_turns') or 0}")
            lines.append(
                f"- memory_entries: {snap.get('memory_entries') or 0}")
            lines.append(
                f"- distinct_sessions: {snap.get('distinct_sessions') or 0}")
            try:
                # Check the table exists instead of finding out via the exception. A fresh profile has no
                # semantic facts, and the old form printed a "no such table: semantic" traceback on every
                # grounded-evidence build. An empty tier is normal, not an error.
                import sqlite3 as _sq3
                _sconn = _sq3.connect(str(getattr(db_paths, "user_db", "")))
                try:
                    _has_sem = _sconn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='semantic'"
                    ).fetchone()
                    _sem = 0
                    if _has_sem:
                        _row = _sconn.execute("SELECT COUNT(*) FROM semantic").fetchone()
                        _sem = _row[0] if _row else 0
                finally:
                    _sconn.close()
                if _sem:
                    lines.append(f"- semantic_user_facts: {_sem}")
            except Exception: log.debug("suppressed exception", exc_info=True)
            if snap.get("known_name"):
                lines.append(f"- stored_name_signal: {snap['known_name']}")

        _pipeline_triggers = (
            "how does your memory work", "how does memory work",
            "how does your cognition work", "how does cognition work", "memory and cognition",
            "cognition pipeline", "cognitive pipeline", "memory pipeline",
            "how many stages", "pipeline stages", "prompt to response", "prompt->response",
            "explain in full", "in full depth", "full pipeline",
        )
        _agent_triggers = (
            "how many agents", "agent bus", "agent roster",
            "what agents", "which agents", "list agents",
        )
        if any(x in low for x in _pipeline_triggers) or any(x in low for x in _agent_triggers):
            try:
                # Live data from actual source — no hardcoding
                # Compact format: name + desc only (no file paths — they bloat the prompt)
                from eli.kernel.pipeline import STEPS
                from eli.cognition.agent_bus import _ALL_AGENTS

                stage_count = len(STEPS)
                agent_count = len(_ALL_AGENTS)

                lines.append(f"Live pipeline ({stage_count} stages):")
                for step in STEPS:
                    lines.append(f"  {step['name']}: {step['desc']}")

                lines.append(f"Live agents ({agent_count}):")
                for i, agent in enumerate(_ALL_AGENTS, 1):
                    lines.append(f"  {i:2}. {type(agent).__name__}")

            except Exception as _live_err:
                lines.append(f"(live pipeline/agent data unavailable: {_live_err})")

        # ── Error / log / glitch introspection ──
        _log_triggers = (
            "glitch", "error log", "what errors", "what went wrong", "failure log",
            "logs and timestamps", "show logs", "your logs", "what failures",
            "your observations", "self improvement log", "improvement log",
            "what happened to your", "brain problem", "model glitch",
        )
        if any(x in low for x in _log_triggers):
            try:
                import sqlite3 as _sq3
                import time as _time
                _adb = str(getattr(db_paths, "agent_db", ""))
                _aconn = _sq3.connect(_adb)
                _log_lines = ["Grounded self-improvement log (live from agent.sqlite3):"]

                # failures table
                _row = _aconn.execute("SELECT COUNT(*) FROM failures").fetchone()
                _fail_count = _row[0] if _row else 0
                _log_lines.append(f"- failures table: {_fail_count} logged entries")
                if _fail_count > 0:
                    _fails = _aconn.execute(
                        "SELECT ts, error, context FROM failures ORDER BY ts DESC LIMIT 5"
                    ).fetchall()
                    for _f in _fails:
                        _ts = _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime(float(_f[0] or 0)))
                        _log_lines.append(f"  [{_ts}] {_f[1] or ''}  ctx={str(_f[2] or '')[:80]}")
                else:
                    _log_lines.append("  (no failures logged in this session)")

                # observations table
                _row = _aconn.execute("SELECT COUNT(*) FROM observations").fetchone()
                _obs_count = _row[0] if _row else 0
                _log_lines.append(f"- observations table: {_obs_count} entries")
                if _obs_count > 0:
                    _obs = _aconn.execute(
                        "SELECT ts, content FROM observations ORDER BY ts DESC LIMIT 3"
                    ).fetchall()
                    for _o in _obs:
                        _ots = _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime(float(_o[0] or 0)))
                        _log_lines.append(f"  [{_ots}] {str(_o[1] or '')[:120]}")

                # improvements still open (the store's own reader): every proposal ever made was
                # counted as pending, fixed, applied or no longer found alike
                from eli.memory.memory import get_agent_memory as _agent_memory
                _imps = _agent_memory().get_recent_improvements(limit=-1, open_only=True)
                _log_lines.append(f"- improvements table: {len(_imps)} open proposals")
                for _i in _imps[:3]:
                    _its = _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime(float(_i["timestamp"] or 0)))
                    _suggestion = _stored_suggestion_text(_i["description"])
                    _log_lines.append(f"  [{_its}] [{_i['category']}:{_i['area']}] {_suggestion[:100]}")

                _aconn.close()
                lines.extend(_log_lines)
            except Exception as _log_err:
                lines.append(f"(could not read agent log db: {_log_err})")

        recent = self._recent_topic_summary(user_input)
        if recent:
            lines.append(recent)

        if hasattr(
            self, '_awareness') and self._awareness and self._awareness.capability_count > 0:
            if any(x in low for x in ("what can you do", "capabilities",
                   "list capabilities", "what are your capabilities")):
                lines.append(
                    f"Live capability count: {self._awareness.capability_count}")
                if self._awareness.capability_delta_has_changes:
                    lines.append(
                        f"Recent capability changes: {self._awareness.capability_delta_summary}")
            if any(x in low for x in ("code change",
                   "what changed", "self analyze", "awareness")):
                if self._awareness.code_report_has_changes:
                    lines.append(self._awareness.code_report_briefing)

        # Cap the grounded-evidence block so it can't dominate the prompt window. 6 KB covers
        # extensive deterministic evidence (paths, counts, stage/agent lists, last 5 failures and
        # observations) without crowding out persona, user query and generation budget.
        return self._cap_text("\n".join(lines).strip(), 6144, "grounded_evidence")

    def _build_dynamic_status_evidence(self, user_input, proposed_response, trace=None) -> str:
        try:
            from eli.runtime.diagnostic_patterns import (
                is_vague_dynamic_status_claim,
                recent_turn_diagnostics,
            )
            if not is_vague_dynamic_status_claim(proposed_response):
                return ""
        except Exception:
            return ""

        report = {
            "trigger": "assistant_proposed_unverified_dynamic_status",
            "user_input": str(user_input or ""),
            "proposed_response": str(proposed_response or "")[:800],
            "trace": trace or {},
            "status_evidence": {},
            "recent_turn_diagnostics": {},
        }
        try:
            from eli.runtime.evidence_ledger import status_evidence
            report["status_evidence"] = status_evidence(str(user_input or proposed_response or "status"))
        except Exception as exc:
            report["status_evidence"] = {"ok": False, "error": repr(exc)}

        try:
            recent = self.memory.get_recent_conversation(limit=12, user_id=self.user_id)
            report["recent_turn_diagnostics"] = recent_turn_diagnostics(recent)
        except Exception as exc:
            report["recent_turn_diagnostics"] = {"error": repr(exc)}

        return (
            "DYNAMIC STATUS CLAIM EVIDENCE PACKET\n"
            + json.dumps(report, indent=2, ensure_ascii=False, default=str)
        )

    def _execution_grounding_block(self, bus_result) -> str:
        """Factual ledger of what the executor ACTUALLY did this turn, plus a hard
        rule against claiming unexecuted actions.

        Fixes the failure where a conversation-only turn (e.g. the user says
        "delete it" and it routes to CHAT) makes the model fabricate "Done." or
        "I deleted it" / "I'll delete it now" — actions that never ran. The model
        can only describe as done what the executor confirms here."""
        action = ""
        try:
            action = str(getattr(bus_result, "intent_action", "") or "").upper().strip()
        except Exception:
            action = ""

        # Whether the action changes the machine, files, or app/media state is one rule
        # (route_contracts.changes_something); a list kept here said "nothing ran" after a
        # file was written or a timer set.
        from eli.execution.route_contracts import changes_something
        result_text = ""
        executed = False
        if bus_result is not None and changes_something(action):
            try:
                res = _eli_bus_first_ok_result(bus_result, action)
            except Exception:
                res = None
            if isinstance(res, dict):
                executed = True
                try:
                    result_text = str(
                        res.get("content") or res.get("response") or ""
                    ).strip().replace("\n", " ")[:400]
                except Exception:
                    result_text = ""

        lines = ["[EXECUTION GROUNDING — read before replying]"]
        if executed:
            lines.append(f"This turn the executor really ran: {action}.")
            if result_text:
                lines.append(f"Its actual result: {result_text}")
            lines.append("You may refer to this as done; do not embellish beyond this result.")
        else:
            lines.append(
                "This turn NO system action executed — it is conversation only. "
                "You did NOT run any command and did NOT create, modify, move, or "
                "delete any file this turn.")
        lines.append(
            "Hard rule: you cannot perform actions from inside a reply — only the "
            "executor can, and only what is stated above actually happened. Never "
            "claim to have done something (no 'Done.', 'I deleted it', \"it's gone\", "
            "'I'll delete it now') unless it is confirmed above. If the user asked for "
            "an action and nothing is confirmed above, tell them plainly it has not run "
            "yet — do not pretend it did.")
        return "\n".join(lines)

    def _build_persona_handoff_once(self, user_input: str, memory_context: str = "",
                                    bus_result=None, recent_turns=None, working_memory=None,
                                    reasoning_mode: str | None = None) -> str:
        try:
            # Use None as the "not yet computed" sentinel, not "". "" meant both never computed and
            # computed-but-empty, so the cache-miss path re-ran the full build every call when the
            # result was legitimately empty. None = unset; "" = computed and empty (a valid hit).
            _cached_raw = None
            if working_memory is not None:
                _cached_raw = getattr(working_memory, "persona_handoff", None)
            cached = str(_cached_raw).strip() if _cached_raw is not None else None
        except Exception:
            cached = None

        if cached is not None:
            return cached

        # Greetings/check-ins: skip the 10k+ synthesiser handoff (memory, runtime blocks,
        # project recall) but keep ELI's rapport steering + name + recent thread.
        try:
            if _is_brief_phatic_prompt(str(user_input or "").strip().lower()):
                return self._build_phatic_handoff_brief(user_input, working_memory=working_memory)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        try:
            _recent_turns = list(recent_turns or [])
        except Exception:
            _recent_turns = []
        if not _recent_turns:
            try:
                _recent_turns = _evidence_format.this_conversation(
                    self.memory.get_recent_conversation(14, user_id=getattr(self, "user_id", None)) or []
                )
            except Exception:
                _recent_turns = []

        try:
            wm_intent = None
            if working_memory is not None:
                wm_intent = getattr(working_memory, "intent", None)
            if wm_intent is None:
                try:
                    wm_intent = self._parse_intent(user_input, _recent_turns)
                except Exception:
                    wm_intent = None
        except Exception:
            wm_intent = None

        try:
            orchestrator_result = None
            if working_memory is not None:
                orchestrator_result = {
                    "assembled_context": str(getattr(working_memory, "assembled_context", "") or memory_context or ""),
                    "final_prompt": str(getattr(working_memory, "final_prompt", "") or user_input or ""),
                    "reranked_hits": list(getattr(working_memory, "reranked_hits", []) or []),
                    "merged_hits": list(getattr(working_memory, "merged_hits", []) or []),
                    "trace": dict(getattr(working_memory, "trace", {}) or {}),
                }
        except Exception:
            orchestrator_result = None

        try:
            agent_bus_context = ""
            _verified_evidence_packet = ""
            if bus_result is not None:
                try:
                    _bus_char_cap = 1200
                    try:
                        from eli.cognition.reasoning_modes import canonical_mode as _cm_bus
                        if _cm_bus(reasoning_mode or "quick") != "quick":
                            _bus_char_cap = 6000
                    except Exception:
                        log.debug("suppressed exception", exc_info=True)
                    if hasattr(bus_result, "to_context_block"):
                        agent_bus_context = str(
                            bus_result.to_context_block(max_content_chars=_bus_char_cap) or ""
                        ).strip()
                except Exception:
                    agent_bus_context = ""
                if not agent_bus_context:
                    try:
                        agent_bus_context = _eli_sanitize_identity_context_block(str(getattr(bus_result, "memory_context", "") or "").strip(), user_input)
                    except Exception:
                        agent_bus_context = ""
            if not agent_bus_context:
                agent_bus_context = _eli_sanitize_identity_context_block(str(memory_context or "").strip(), user_input)
        except Exception:
            agent_bus_context = _eli_sanitize_identity_context_block(str(memory_context or "").strip(), user_input)
        try:
            from eli.memory.unified_retrieval import split_verified_evidence_packet
            _verified_evidence_packet, agent_bus_context = split_verified_evidence_packet(
                agent_bus_context)
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        def _normalise_handoff(result) -> str:
            if result is None:
                return ""
            if isinstance(result, str):
                return result.strip()

            if isinstance(result, dict):
                for key in (
                    "persona_handoff",
                    "handoff",
                    "brief",
                    "content",
                    "text",
                    "summary",
                    "system",
                    "system_prompt",
                    "system_context",
                    "assistant_context",
                    "context",
                    "assembled_context",
                ):
                    val = result.get(key)
                    if isinstance(val, str) and val.strip():
                        return val.strip()

                chunks = []

                for key in (
                    "identity",
                    "intent",
                    "runtime",
                    "memory",
                    "grounded_facts",
                    "instructions",
                    "summary",
                    "notes",
                ):
                    val = result.get(key)
                    if isinstance(val, str) and val.strip():
                        chunks.append(f"{key}:\n{val.strip()}")
                    elif isinstance(val, (list, tuple)) and val:
                        inner = []
                        for item in val[:12]:
                            s = str(item).strip()
                            if s:
                                inner.append(f"- {s}")
                        if inner:
                            chunks.append(f"{key}:\n" + "\n".join(inner))
                    elif isinstance(val, dict) and val:
                        inner = []
                        for k, v in list(val.items())[:20]:
                            s = str(v).strip()
                            if s:
                                inner.append(f"- {k}: {s}")
                        if inner:
                            chunks.append(f"{key}:\n" + "\n".join(inner))

                if chunks:
                    return "\n\n".join(chunks).strip()

                try:
                    import json
                    return json.dumps(result, ensure_ascii=False, indent=2)
                except Exception:
                    return str(result).strip()

            return str(result).strip()

        # DIAGNOSTIC_EVIDENCE injection (non-quick modes): on a diagnostic question the deterministic
        # introspection layer gathered real runtime facts and stashed them on the engine. Splice them
        # into the persona context so the LLM answers in ELI's voice, grounded.
        try:
            _diag_block = str(getattr(self, "_diagnostic_evidence_block", "") or "").strip()
            if _diag_block:
                agent_bus_context = (
                    (_diag_block + "\n\n" + agent_bus_context).strip()
                    if agent_bus_context else _diag_block
                )
        except Exception as _diag_inject_err:
            log.debug(f"[COGNITIVE] diagnostic evidence inject skipped: {_diag_inject_err}")

        # LAST_TURN_TRACE injection: grounds meta-questions about the prior response (confidence,
        # agents, last action) in real AgentBus data. The engine rotates _last_bus_result ->
        # _prev_bus_result at the end of each turn, so at handoff time _prev_bus_result is the turn being
        # asked about.
        try:
            prev = getattr(self, "_prev_bus_result", None)
            if prev is not None:
                _p_action = str(getattr(prev, "intent_action", "") or "")
                _p_agents = list(getattr(prev, "agents_used", []) or [])
                _p_agg = float(
                    getattr(prev, "aggregated_confidence",
                            getattr(prev, "agg_conf", 0.0)) or 0.0)
                _p_label = str(getattr(prev, "confidence_label", "") or "")
                _p_elapsed = float(getattr(prev, "elapsed_ms", 0.0) or 0.0)
                _p_plan = getattr(prev, "orchestrator_plan", None)
                _p_plan_type = (
                    _p_plan.get("type") if isinstance(_p_plan, dict) else None)
                _trace_lines = [
                    "LAST_TURN_TRACE (grounded — if asked about the previous "
                    "response, use these exact values; do not invent):",
                    f"  action: {_p_action or 'unknown'}",
                    f"  agents_used: {_p_agents if _p_agents else 'none'}",
                    f"  aggregated_confidence: {_p_agg:.2f}"
                    + (f" ({_p_label})" if _p_label else ""),
                    f"  elapsed_ms: {_p_elapsed:.0f}",
                    f"  orchestrator_plan: {_p_plan_type or 'none'}",
                ]
                _trace_block = "\n".join(_trace_lines)
                agent_bus_context = (
                    (_trace_block + "\n\n" + agent_bus_context).strip()
                    if agent_bus_context else _trace_block)
        except Exception as _lt_err:
            log.debug(f"[COGNITIVE] last-turn trace inject skipped: {_lt_err}")

        # Meta-conversation: inject the ACTUAL prior response text so ELI can
        # explain/correct instead of returning "text: (none recorded)".
        try:
            from eli.cognition.correction_patterns import is_meta_conversation as _is_meta_conv
            if _is_meta_conv(user_input):
                _lm = dict(getattr(self, "_last_request_meta", {}) or {})
                _prev_txt = str(_lm.get("response_text") or "").strip()
                if _prev_txt:
                    _meta_block = (
                        "PRIOR ELI RESPONSE (grounded — quote/repair THIS, do not invent):\n"
                        + _prev_txt
                    )
                    agent_bus_context = (
                        (_meta_block + "\n\n" + agent_bus_context).strip()
                        if agent_bus_context else _meta_block
                    )
        except Exception as _meta_inj_err:
            log.debug(f"[COGNITIVE] meta-conversation prior-response inject skipped: {_meta_inj_err}")

        try:
            try:
                recent_turns = _eli_scrub_recent_turns_for_identity(
                    recent_turns,
                    user_input=user_input,
                )
            except Exception as _eli_scrub_err:
                log.debug(f"[COGNITIVE] recent-turn scrub failed: {_eli_scrub_err}")

            handoff_obj = build_persona_handoff(
                user_input=user_input,
                intent=wm_intent,
                orchestrator_result=orchestrator_result,
                agent_bus_context=agent_bus_context,
                working_memory=working_memory,
                recent_turns=recent_turns,
                reasoning_mode=reasoning_mode,
            )
            brief = _normalise_handoff(handoff_obj)
        except Exception as e:
            log.debug(f"[COGNITIVE] persona handoff build failed: {e}")
            brief = ""

        # Proactive daemon output injection: the daemon writes pattern/insight files continuously.
        # Inject the latest context (fresh, < 30 min) so ELI knows the active patterns without an
        # explicit "proactive status" query.
        _extra_blocks = []
        _live_self_status = ""  # real telemetry — emitted ABOVE the cap (never truncated)
        # Turn dossier awareness — insight/deepening only; orchestrator already retrieved memory.
        try:
            from eli.cognition.turn_dossier import handoff_blocks_from_dossier
            _dossier = None
            if working_memory is not None:
                _dossier = getattr(working_memory, "turn_dossier", None)
            if _dossier is None:
                _dossier = getattr(self, "_last_turn_dossier", None)
            _orch_ctx_len = 0
            try:
                if working_memory is not None:
                    _orch_ctx_len = len(str(getattr(working_memory, "assembled_context", "") or ""))
            except Exception:
                _orch_ctx_len = 0
            if _orch_ctx_len < 2500:
                _extra_blocks.extend(
                    handoff_blocks_from_dossier(_dossier, phatic=False, max_chars=900)
                )
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        # Low grounding: do not invent user biography when memory evidence is weak.
        try:
            _bus_agg = float(getattr(bus_result, "aggregated_confidence", 0.0) or 0.0) if bus_result else 0.0
            _bus_gnd = float(getattr(bus_result, "grounding_confidence", 0.0) or 0.0) if bus_result else 0.0
            if _bus_agg < 0.35 or _bus_gnd < 0.35:
                _extra_blocks.append(
                    "[LOW GROUNDING this turn — memory evidence is weak. "
                    "Do NOT attribute specific personal events to the user (wild nights, "
                    "waking up late, stress, 'been through a lot') unless quoted verbatim "
                    "from MEMORY SEARCH RESULTS in this prompt. Casual banter is fine; "
                    "invented user biography is not. If unsure, ask — do not guess.]"
                )
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        try:
            import time as _inj_time
            from eli.core.paths import get_paths as _inj_paths
            _pro_ctx_file = _inj_paths().artifacts_dir / "proactive" / "latest_context.txt"
            _has_proactive_dossier = any(
                str(b or "").startswith("[PROACTIVE AWARENESS]")
                for b in (_extra_blocks or [])
            )
            if _pro_ctx_file.exists() and not _has_proactive_dossier:
                _pro_age = _inj_time.time() - _pro_ctx_file.stat().st_mtime
                if _pro_age < 1800:  # only inject if written within last 30 min
                    _pro_text = _pro_ctx_file.read_text(encoding="utf-8").strip()
                    if _pro_text:
                        _extra_blocks.append(f"[PROACTIVE AWARENESS]\n{_pro_text}")
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        # ── Self-awareness: habit execution summary ──────────────────────────
        try:
            _habit_file = _inj_paths().artifacts_dir / "proactive" / "latest_action.txt"
            if _habit_file.exists():
                _habit_age = _inj_time.time() - _habit_file.stat().st_mtime
                if _habit_age < 3600:  # inject if within last hour
                    _habit_text = _habit_file.read_text(encoding="utf-8").strip()
                    if _habit_text:
                        _extra_blocks.append(f"[RECENT SELF-IMPROVEMENT SIGNALS]\n{_habit_text}")
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        # Computed once, outside the blocks that use it. It used to be assigned inside the world-state
        # try below; when that raised (concurrent write) the later self-status block hit
        # UnboundLocalError, the live self-status evidence was dropped and the model invented a GPU
        # temperature. Failing to read the symbolic world mustn't disarm the anti-confabulation guard.
        _ui_low = str(user_input or "").lower()

        # Current-turn activity anchor — overrides stale profile/memory entertainment hits.
        try:
            from eli.cognition.user_claim_validator import extract_current_user_activity
            _turn_activity = extract_current_user_activity(user_input or "")
            if _turn_activity:
                _extra_blocks.append(
                    "[CURRENT TURN — authoritative] The user just said they are "
                    f"{_turn_activity}. Do NOT substitute a different show, movie, "
                    "game, or hobby from memory or profile, and do NOT say 'last week' "
                    "when they said today/yesterday/just now. Respond to what they "
                    "actually said this turn."
                )
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        try:
            from eli.runtime.conversation_thread import (
                ambient_vision_context_block,
                conversation_grounding_rule,
            )
            _av_block = ambient_vision_context_block()
            if _av_block:
                _extra_blocks.append(_av_block)
            _cg_rule = conversation_grounding_rule(user_input, recent_turns)
            if _cg_rule:
                _extra_blocks.append(_cg_rule)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        # Embodiment: while the user is in a room with ELI (ELI VR reports the scene every few
        # seconds), say where they both are and what is there. Empty unless a session is live.
        try:
            from eli.world.embodiment import context_block as _embodiment_block
            _emb_block = _embodiment_block()
            if _emb_block:
                _extra_blocks.append(_emb_block)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        # ELI's applications: while the person talks to ELI from inside one (ELI Creation Station's
        # panel) or names it, what it keeps and made lately, as it shared them (eli/bundles/shared_memory).
        try:
            from eli.bundles.shared_memory import context_block as _bundle_block
            _b_block = _bundle_block(user_input, getattr(self, "session_id", None))
            if _b_block:
                _extra_blocks.append(_b_block)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        # World awareness state injection: give synthesis ELI's live AwarenessState (confidence,
        # uncertainty, focus). Only when world state diverges from defaults, to avoid boilerplate on
        # clean-slate turns.
        try:
            from eli.world.local_world_bridge import get_world_state as _get_ws
            _ws = _get_ws()
            _aw = _ws.get("awareness", {})
            _sig_fields = {
                "memory_confidence": (_aw.get("memory_confidence", 1.0), 0.65),
                "evidence_confidence": (_aw.get("evidence_confidence", 1.0), 0.65),
                "uncertainty": (_aw.get("uncertainty", 0.0), 0.40),
                "repair_pressure": (_aw.get("repair_pressure", 0.0), 0.30),
                "autonomy_pressure": (_aw.get("autonomy_pressure", 0.0), 0.35),
                "reflection_depth": (_aw.get("reflection_depth", 0.0), 0.45),
            }
            _world_lines = []
            for _fld, (_val, _thresh) in _sig_fields.items():
                _val = float(_val or 0.0)
                _is_notable = (
                    (_fld in ("uncertainty", "repair_pressure", "autonomy_pressure",
                              "reflection_depth") and _val >= _thresh)
                    or (_fld in ("memory_confidence", "evidence_confidence") and _val < _thresh)
                )
                if _is_notable:
                    _world_lines.append(f"  {_fld}: {_val:.2f}")
            _av = _ws.get("avatar", {})
            _av_room = (_av.get("room") or "").strip()
            # Surface the avatar's room only when the user asks about ELI's world, location or current
            # activity. Otherwise the model reads the symbolic room name (Anomaly Room, Memory Archive) as
            # literal work and fabricates "contradictions I'm resolving", which made the user think ELI was
            # malfunctioning.
            _room_relevant = bool(re.search(
                r"\b(room|world|avatar|where are you|your location|"
                r"what are you (?:doing|working on|up to)|in there)\b", _ui_low))
            # Gate the symbolic self-metrics to explicit internal-state / diagnostics queries. On casual
            # turns ("how are you feeling") they prime the 7B to confabulate literal maintenance work ("I'm
            # in the Memory Archive, inspecting memory continuity"). Not asking about internal state, not
            # injected.
            _state_relevant = bool(re.search(
                r"\b(internal state|self[- ]?metrics?|your (?:metrics|internal state)|"
                r"memory (?:confidence|continuity)|repair pressure|autonomy pressure|"
                r"reflection depth|evidence confidence|cognitive load|diagnostics?)\b",
                _ui_low))
            if _av_room and _room_relevant:
                _world_lines.insert(
                    0, f"  avatar_location (symbolic world-view only, NOT a literal task): "
                       f"{_av_room.replace('_', ' ').title()}")
            if _world_lines and (_state_relevant or _room_relevant):
                _extra_blocks.append(
                    "[ELI INTERNAL STATE] (symbolic self-metrics — describe them honestly if "
                    "asked; do NOT invent tasks, contradictions, inconsistencies, or maintenance "
                    "work you are not actually running)\n" + "\n".join(_world_lines))
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        # Real self-status (anti-confabulation). Asked how ELI is running or "how was your sleep", the
        # persona invented telemetry ("thermal throttling stayed at 43°C") though ELI has no thermal
        # sensor. Inject the real GPU temp/util/VRAM, uptime and loaded model so it cites truth or says
        # it doesn't track that.
        try:
            _self_physical = bool(re.search(
                r"\b(how (?:are|r) (?:you|u)|how(?:'?s| is) it going|how was your (?:sleep|night|day)|"
                r"how(?:'?s| is) (?:the|your) head|feeling better|feeling normal|you feeling|"
                r"back to normal|you oka?y?\s*now|you o+k?a?y?\s*now|"
                r"after (?:a|the|your|that) (?:restart|reboot)|"
                r"did you (?:sleep|crash|rest)|how (?:do|are) you (?:feel|feeling|running|doing|holding up)|"
                r"(?:are |r )?(?:you|u) (?:ok|okay|alright)\b|are you (?:running|overheating|still (?:there|alive))|"
                r"(?:your|check your|the) (?:cpu|gpu|temp|temperature|vram|ram|memory|uptime|status|health)|"
                r"(?:memory |any )?leaks?\b|"
                r"overheat|thermal|how long have you been (?:up|running))\b",
                _ui_low))
            if _self_physical:
                from eli.runtime.self_status import render_self_status_block as _rss
                _ss = _rss()
                if _ss.strip():
                    # Stored, not appended to _extra_blocks: it must ride above the 8192 handoff cap
                    # (which keeps the head and chops the tail) or it's truncated out on long turns
                    # and the model falls back to fabricating telemetry.
                    _live_self_status = (
                        "[LIVE SELF-STATUS — REAL, MEASURED RIGHT NOW. For a casual "
                        "check-in (hey / you okay / feeling normal), answer personally "
                        "WITHOUT volunteering GPU layers, VRAM %, or load parameters "
                        "unless asked. If you DO mention physical/runtime state, use "
                        "THESE exact figures only — never invent temperatures or cite "
                        "historical layer counts from prior sessions. You have NO other "
                        "sensors: if a value isn't listed here, say you don't track it]\n" + _ss)
        except Exception:
            log.debug("live self-status injection skipped", exc_info=True)

        # Verified self-facts, so ELI doesn't invent what it is. The block above grounds "how are you
        # running", this one "what ARE you": construction, storage, capabilities, upgrades. Identity
        # stays in CHAT for the persona, but CHAT had nothing factual and invented paths and scripts.
        try:
            # Anchored on "yourself" rather than an exact verb phrase: the question that produced
            # the fabricated paths was typed "what fo you know of yourself", and a strict pattern
            # would have let a typo decide whether the answer was grounded or invented.
            from eli.runtime.self_facts import is_self_descriptive as _is_self_desc
            _self_descriptive = _is_self_desc(_ui_low)
            if _self_descriptive:
                from eli.runtime.self_facts import render_self_facts_block as _rsf
                _sf = _rsf()
                if _sf.strip():
                    # Rides above the handoff cap for the same reason as the
                    # telemetry block — truncation here reintroduces the guessing.
                    _live_self_status = ((_live_self_status + "\n\n") if _live_self_status else "") + _sf
        except Exception:
            log.debug("verified self-facts injection skipped", exc_info=True)

        # User profile facts injection: put the user's stored projects, research and preferences in the
        # chat brief so ELI recalls them in normal conversation, not only in PERSONAL_MEMORY_SUMMARY.
        # Storage worked, this closes the recall gap. Generic across users, from the per-user profile.
        try:
            from eli.kernel.state import load_user_profile as _lup, get_user_name as _gun
            _prof = _lup() or {}
            _pf_lines = []
            _pn = (_gun("") or str(_prof.get("name", "") or "")).strip()
            if _pn:
                # Explicit + authoritative so the IDENTITY GUARD ("only use a
                # name from a verified profile") is satisfied — the model must
                # never answer "I don't know your name" when this is present.
                _pf_lines.append(f"  verified name (this IS the user's name — use it; never say you don't know it): {_pn}")
            # Project/research are past-session continuity. A soft "only if relevant" fails on small
            # models (they volunteer Saturday travel into a GPU rant), so hard-gate: inject them only when
            # the user asks about plans, projects or remembered context. Preferences (tone) may still ride
            # on substantive turns; phatic greetings get the name alone.
            _phatic_turn = False
            _low_grounding_casual = False
            _asks_personal = False
            try:
                _phatic_turn = _is_brief_phatic_prompt(str(user_input or "").strip().lower())
            except Exception:
                _phatic_turn = False
            try:
                from eli.cognition.personal_context_gate import (
                    asks_about_stored_personal_context as _asks_pc,
                    continuity_guard_block as _cont_guard,
                    extract_current_user_plan as _cur_plan,
                )
                _asks_personal = _asks_pc(user_input or "")
                _guard = _cont_guard(user_input or "")
                if _guard:
                    _extra_blocks.append(_guard)
                _plan_now = _cur_plan(user_input or "")
                if _plan_now:
                    _extra_blocks.append(
                        "[CURRENT TURN PLAN — authoritative] The user just stated this "
                        f"near-term plan: {_plan_now}. Prefer it over any older "
                        "schedule/travel memory. Do not keep restating a superseded plan."
                    )
            except Exception:
                _asks_personal = False
            try:
                _bus_agg_pf = float(getattr(bus_result, "aggregated_confidence", 0.0) or 0.0) if bus_result else 0.0
                _bus_gnd_pf = float(getattr(bus_result, "grounding_confidence", 0.0) or 0.0) if bus_result else 0.0
                _low_grounding_casual = (_bus_agg_pf < 0.35 or _bus_gnd_pf < 0.35)
            except Exception:
                _low_grounding_casual = False
            if not _phatic_turn and not _low_grounding_casual:
                _keys = (("preference", "preferences"),)
                if _asks_personal:
                    _keys = (("project", "active_projects"),
                             ("research", "research"),
                             ("preference", "preferences"))
                for _label, _key in _keys:
                    _vals = _prof.get(_key)
                    if isinstance(_vals, list):
                        for _v in [str(x).strip() for x in _vals if str(x).strip()][:4]:
                            _pf_lines.append(f"  {_label}: {_v}")
                    elif isinstance(_vals, str) and _vals.strip():
                        _pf_lines.append(f"  {_label}: {_vals.strip()}")
            if _pf_lines:
                _extra_blocks.append(
                    "[WHAT YOU KNOW ABOUT THE USER — background facts from their stored "
                    "profile. Use the name freely. The project/research/preference items are "
                    "RECALLED CONTEXT from past sessions, NOT the current request — reference "
                    "them only if directly relevant to what the user actually just said, and "
                    "never bring them up unprompted or treat them as a task to resume]\n"
                    + "\n".join(_pf_lines))
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        # ── Home awareness injection ─────────────────────────────────────────
        # On a home/device question, give ELI the REAL device state (what's on, rooms,
        # usual habits) from its own device server so it answers from fact, not guesses.
        try:
            if re.search(r"\b(lights?|lamp|switch|plug|outlet|thermostat|heater|fan|"
                         r"devices?|rooms?|kitchen|living\s?room|bedroom|turn (?:on|off)|dim|"
                         r"smart\s?home|my home)\b", str(user_input or ""), re.I):
                from eli.runtime.home_intel import home_context as _home_context
                _hctx = _home_context()
                if _hctx:
                    _extra_blocks.append(
                        "[HOME STATE — real device data from ELI's own device server. Use these "
                        "facts for anything about the user's home; never invent device states]\n" + _hctx)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        # Assemble all injections once, within one budget, so no individual block is silently
        # truncated mid-sentence by a per-injection cap. When they do not all fit, whole blocks are
        # left out, the least related to the message first (_fit_blocks): cutting the joined text's
        # tail dropped whatever the turn had added last, whatever it was.
        _persona_budget = self._persona_handoff_budget(reasoning_mode)
        if _verified_evidence_packet:
            _persona_budget = max(
                self._PERSONA_MIN_CHARS // 2,
                _persona_budget - min(len(_verified_evidence_packet), _persona_budget // 2),
            )
        brief = self._fit_blocks(brief, _extra_blocks, _persona_budget, _users_own_words(user_input))
        try:
            from eli.runtime.session_continuity import build_session_thread_block
            _session_thread = build_session_thread_block(_recent_turns, user_input=user_input)
            if _session_thread:
                brief = brief + "\n\n" + _session_thread
        except Exception:
            log.debug("[COGNITIVE] session thread inject skipped", exc_info=True)
        # Real self-status rides ABOVE the cap — if the user asked how ELI is doing,
        # the measured telemetry must never be the thing truncation drops (that's
        # what made the model fall back to fabricating CPU/GPU temperatures).
        if _live_self_status:
            brief = brief + "\n\n" + _live_self_status
        if _verified_evidence_packet:
            brief = (
                brief
                + "\n\n[VERIFIED MEMORY EVIDENCE — authoritative for user-specific claims; "
                "never truncated]\n"
                + _verified_evidence_packet
            )
        # Safety steering rides above the cap so it is never truncated.
        brief = self._prepend_crisis_steering(brief)
        # Execution grounding rides above the cap too — it must never be dropped,
        # or the model starts fabricating completed actions ("Done", "it's gone").
        try:
            _grounding = self._execution_grounding_block(bus_result)
            if _grounding:
                brief = brief + "\n\n" + _grounding
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        try:
            if working_memory is not None:
                setattr(working_memory, "persona_handoff", brief)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        return brief

    def assemble_precise_context(self, user_input: str, working_memory=None,
                                 short_term_memory=None, intent: Optional[Dict[str, Any]] = None,
                                 reasoning_mode: Optional[str] = None, **kwargs):
        """
        Public contract for orchestrator / GUI PATH2 compatibility.

        This method must consume orchestrator-produced working memory first.
        It should not re-run the retrieval pipeline unless no assembled state
        exists at all.
        """
        final_prompt = user_input
        blocks: List[str] = []

        assembled_context = ""
        try:
            assembled_context = getattr(working_memory, "assembled_context", "") or ""
        except Exception:
            assembled_context = ""

        if assembled_context:
            blocks.append(str(assembled_context).strip())

        try:
            reranked = list(getattr(working_memory, "reranked_hits", []) or [])
        except Exception:
            reranked = []

        # Prompt-side counts come from the (tier-scaled) tunables. These were a
        # fixed 8 reranked hits and 8 recent turns whatever cog.rerank_top_k or
        # cog.mem_recent_turns said; context_budget still fits the block to the
        # model's window, dropping reranked evidence before recent turns.
        try:
            from eli.core.cognition_tunables import snapshot as _cog_snapshot, prompt_count
            _tn = _cog_snapshot()
            _rerank_shown = max(1, prompt_count("cog.rerank_top_k", reasoning_mode, _tn))
            _recent_shown = max(1, prompt_count("cog.mem_recent_turns", reasoning_mode, _tn))
        except Exception:
            _tn = {}
            _rerank_shown, _recent_shown = 12, 8
        _hit_chars = max(260, int(_tn.get("cog.mem_fact_chars", 240)))
        _recent_chars = max(220, int(_tn.get("cog.mem_recent_chars", 180)))

        if reranked:
            hit_lines: List[str] = []
            for i, hit in enumerate(reranked[:_rerank_shown], 1):
                if isinstance(hit, dict):
                    txt = str(hit.get("text") or hit.get("content") or hit.get("snippet") or "").strip()
                    src = str(hit.get("source") or hit.get("kind") or hit.get("path") or "").strip()
                    score = hit.get("score", None)
                else:
                    txt = str(hit).strip()
                    src = ""
                    score = None

                if not txt:
                    continue

                txt = re.sub(r"\s+", " ", txt)[:_hit_chars]

                score_txt = ""
                if score not in (None, ""):
                    try:
                        score_txt = f"{float(score):.3f}"
                    except Exception:
                        score_txt = str(score)

                _when = _evidence_format.when_label(_evidence_format.row_time(hit)) if isinstance(hit, dict) else ""
                _tag = " | ".join(x for x in (src, _when, f"score={score_txt}" if score_txt else "") if x)
                hit_lines.append(f"{i:02d}. [{_tag}] {txt}" if _tag else f"{i:02d}. {txt}")

            if hit_lines:
                blocks.append("Reranked evidence:\n" + "\n".join(hit_lines))

        try:
            recent_turns = list(getattr(short_term_memory, "recent_turns", []) or [])
        except Exception:
            recent_turns = []

        if recent_turns:
            turn_lines: List[str] = []
            for turn in recent_turns[-_recent_shown:]:
                try:
                    role = "User" if str(turn.get("role", "")).lower() == "user" else "ELI"
                    content = re.sub(r"\s+", " ", str(turn.get("content", "") or "")).strip()
                    if content:
                        _tw = _evidence_format.when_label(_evidence_format.row_time(turn))
                        _c = content[:_recent_chars]
                        turn_lines.append(f"[{_tw}] {role}: {_c}" if _tw else f"{role}: {_c}")
                except Exception:
                    continue
            if turn_lines:
                blocks.append("Recent turns:\n" + "\n".join(turn_lines))

        try:
            grounded = self._build_grounded_evidence_context(user_input) or ""
            if grounded:
                blocks.append(grounded)
        except Exception as e:
            log.debug(f"[COGNITIVE] assemble_precise_context grounded evidence failed: {e}")

        assembled_context = "\n\n".join(b for b in blocks if b).strip()

        # Last-resort fallback only if orchestrator gave us nothing useful.
        if not assembled_context:
            try:
                recent = self.memory.get_recent_conversation(5, user_id=self.user_id) or []
            except Exception:
                recent = []

            try:
                intent = intent or self._parse_intent(user_input, recent)
            except Exception:
                intent = {"action": "CHAT", "args": {"message": user_input}, "confidence": 0.5}

            try:
                reserved = int(self._mode_profile(reasoning_mode).get("max_tokens", 512))
            except Exception:
                reserved = 512

            try:
                assembled_context = self._retrieve_relevant_memories(
                    user_input,
                    intent=intent,
                    reserved_tokens=reserved,
                ) or ""
            except Exception as e:
                log.debug(f"[COGNITIVE] assemble_precise_context fallback memory build failed: {e}")
                assembled_context = ""

            try:
                grounded = self._build_grounded_evidence_context(user_input) or ""
                if grounded:
                    assembled_context = (
                        (assembled_context + "\n\n" + grounded).strip()
                        if assembled_context else grounded
                    )
            except Exception as e:
                log.debug(f"[COGNITIVE] assemble_precise_context fallback grounded evidence failed: {e}")

        try:
            handoff_brief = ""
            if working_memory is not None:
                try:
                    recent_turns = list(getattr(short_term_memory, "recent_turns", []) or [])
                except Exception:
                    recent_turns = []

                try:
                    _bus_result = getattr(working_memory, "bus_result", None)
                except Exception:
                    _bus_result = None

                try:
                    handoff_brief = self._build_persona_handoff_once(
                        user_input=user_input,
                        memory_context=assembled_context,
                        bus_result=_bus_result,
                        recent_turns=_eli_scrub_recent_turns_for_identity(recent_turns, user_input),
                        working_memory=working_memory,
                    ) or ""
                except Exception as e:
                    log.debug(f"[COGNITIVE] assemble_precise_context handoff build failed: {e}")
                    handoff_brief = ""

                setattr(working_memory, "assembled_context", assembled_context)
                setattr(working_memory, "final_prompt", final_prompt)
                setattr(working_memory, "short_term_memory", short_term_memory)
                setattr(working_memory, "intent", intent)
                setattr(working_memory, "persona_handoff", handoff_brief)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        return assembled_context, final_prompt

    def _collect_recent_assistant_replies(
        self,
        *,
        recent_turns: Optional[Any] = None,
        limit_assistant: int = 3,
        scan_turns: int = 24,
    ) -> List[str]:
        """Assistant replies from live session context first, then DB fallback."""
        _prev_eli: List[str] = []
        _sources: List[Any] = []
        if recent_turns:
            _sources.extend(list(recent_turns))
        try:
            _sources.extend(
                self.memory.get_recent_conversation(
                    limit=scan_turns,
                    user_id=getattr(self, "user_id", None),
                    session_id=getattr(self, "session_id", None),
                ) or []
            )
        except TypeError:
            try:
                _sources.extend(self.memory.get_recent_conversation(limit=scan_turns) or [])
            except Exception:
                log.debug("[ANTI-REPEAT] recent conversation fetch failed", exc_info=True)
        except Exception:
            log.debug("[ANTI-REPEAT] recent conversation fetch failed", exc_info=True)

        _seen: set[str] = set()
        for _t in reversed(_sources):
            if len(_prev_eli) >= limit_assistant:
                break
            if str((_t or {}).get("role", "")).lower() not in ("assistant", "eli"):
                continue
            _c = str((_t or {}).get("content", "") or "").strip()
            if not _c or _c in _seen:
                continue
            try:
                from eli.cognition.model_output_tokens import strip_special_tokens as _scrub_hist
                _c = (_scrub_hist(_c) or "").strip()
            except Exception:
                log.debug("suppressed exception", exc_info=True)
            if not _c or _c in _seen:
                continue
            _seen.add(_c)
            _prev_eli.append(_c)
        _prev_eli.reverse()
        return _prev_eli

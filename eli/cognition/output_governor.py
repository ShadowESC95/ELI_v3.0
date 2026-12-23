from __future__ import annotations
from eli.cognition import memory_diag as _memory_diag
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from eli.cognition.reasoning_modes import apply_final_reasoning_contract
except Exception:  # pragma: no cover - fallback during partial imports
    def apply_final_reasoning_contract(text, mode=None):
        return str(text or "")

# Strip chat-template role leaks from the start of output only (a mid-sentence "user" is another issue).
_ROLE_PREFIX_RE = re.compile(
    r"^\s*[\"“‘']?\s*(?:"
    r"As\s+ELI(?:\s*[,:\-—])?\s*"
    r"|As\s+(?:an?\s+)?(?:AI\s+(?:assistant|model)|Assistant|AI|model|system|local\s+assistant|language\s+model|LLM)(?:\s*[,:\-—])?\s*"
    r"|Speaking\s+as\s+ELI(?:\s*[,:\-—])?\s*"
    r"|In\s+(?:my|ELI(?:'s)?)\s+(?:role|persona|voice)(?:\s+as\s+ELI)?(?:\s*[,:\-—])?\s*"
    r"|ELI\s*[:\-—]\s*"
    r"|Assistant\s*[:\-—]\s*"
    r"|AI\s*[:\-—]\s*"
    r"|<\|assistant\|>\s*"
    r"|User\s*[:\-—]\s*"
    r"|User\s+[A-Za-z]{2,20}(?:\s+[A-Za-z]{2,20})?\s*[,:]\s+"
    r"|User\s*,\s+"
    r")",
    re.IGNORECASE,
)
_OUTER_FENCE_RE = re.compile(
    r"^```(?P<lang>[a-zA-Z0-9_\-+]*)\n(?P<body>.+)\n```\s*$", re.DOTALL
)

_PLACEHOLDER_IDENTITY_RE = re.compile(
    r"(?i)"
    r"\[(?:user|name|username)\]"
    r"|<(?:local_user|username|name|redacted_name|redacted|stored_name)>"
)


def _strip_placeholder_identity(text: str) -> str:
    result = (text or "").strip()
    if not result:
        return ""

    result = _PLACEHOLDER_IDENTITY_RE.sub("unknown", result)
    result = re.sub(r"(?i)<REDACTED_NAME>", "unknown", result)
    result = re.sub(r"(?i)<REDACTED>", "unknown", result)
    result = re.sub(r"(?i)User\s*--\s*\[has_name\]\s*-->\s*unknown", "unknown", result)
    result = re.sub(r"(?i)\bunknown(?:\s+unknown)+\b", "unknown", result)
    result = re.sub(r"\s{2,}", " ", result).strip(" ,:-")
    return result

def normalize_assistant_text(user_input: str, text: str) -> str:
    result = (text or "").strip()
    if not result:
        return ""
    result = apply_final_reasoning_contract(result).strip()
    result = _ROLE_PREFIX_RE.sub("", result).strip()
    result = _strip_placeholder_identity(result).strip()
    if user_input:
        first_line = result.split("\n", 1)[0].strip()
        if first_line.lower() == user_input.strip().lower():
            result = result[len(first_line):].strip()
    result = _strip_placeholder_identity(result).strip()
    try:
        result = repair_local_persona_drift(result, user_input=user_input).strip()
    except Exception:
        pass
    return result


# No fake actions: a bracketed pseudo-confirmation of a command is fabrication; real source tags ("[BBC — 14:23]") are untouched.
_FAKE_TOOL_CONFIRMATION_RE = re.compile(
    r"\s*\[[^\]\n]*?(?:"
    r"\bexecut(?:ed|ing|ion|es)\b"
    r"|\bcommand\b[^\]\n]*?\b(?:success\w*|complet\w*|done|ran)\b"
    r"|\b(?:success\w*|complet\w*|done|ran)\b[^\]\n]*?\bcommand\b"
    r")[^\]\n]*?\]",
    re.IGNORECASE,
)


def strip_fabricated_action_claims(text: str) -> str:
    """Remove model-fabricated tool/command confirmations (No-Fake-Actions). Model-agnostic."""
    return _FAKE_TOOL_CONFIRMATION_RE.sub("", str(text or ""))


# A sentence with what follows it (spaces after its stop, or the line breaks).
_UNIT_SPLIT = re.compile(r"((?<=[.!?])[ \t]+|\n+)")


def _without_sentences(text: str, drops) -> Tuple[str, List[str]]:
    """`text` without the sentences `drops(sentence)` picks out, each taken whole, never a phrase
    of one: "I don't have emotions in the way humans do." cut by its phrase left "in the way humans
    do". Line breaks stay where they were. Returns (what is left, the sentences dropped)."""
    pieces = _UNIT_SPLIT.split(str(text or ""))
    kept: List[str] = []
    dropped: List[str] = []
    for i in range(0, len(pieces), 2):
        unit = pieces[i]
        sep = pieces[i + 1] if i + 1 < len(pieces) else ""
        if unit.strip() and drops(unit):
            dropped.append(unit.strip())
            if "\n" in sep and kept and not kept[-1].endswith("\n"):
                kept.append("\n")
            continue
        kept.append(unit + sep)
    left = re.sub(r"[ \t]+\n", "\n", "".join(kept))
    return re.sub(r"\n{3,}", "\n\n", left).strip(), dropped


def _short_of_a_reply(dropped: List[str], left: str, original: str, *, words: int) -> str:
    """When dropping left fewer than `words` words, the reply is asked for again from what actually
    happened (self_claims.ask_again, which the engine reads), never answered with a note of the
    governor's own. What is served meanwhile is what is left, or the model's reply as it came."""
    if not dropped or len(left.split()) >= words:
        return left
    try:
        from eli.cognition.self_claims import ask_again
        ask_again(dropped, left)
    except ImportError:
        pass
    return left or original


_DIAG_SHELL_CMD_RE = re.compile(
    r"\b(journalctl|systemctl|grep\s+-[a-z]*i\b|/var/log|~/?\.eli/logs)\b",
    re.I,
)
_CODE_FENCE_RE = re.compile(r"```(?:[\w+-]*)\n[\s\S]*?```", re.MULTILINE)


def strip_fabricated_diagnostic_shell(text: str) -> str:
    """Drop invented bash blocks (journalctl/grep) on conversational turns."""
    body = str(text or "")
    if "```" not in body:
        return body
    stripped_any = False

    def _repl(m: re.Match[str]) -> str:
        nonlocal stripped_any
        block = m.group(0)
        if _DIAG_SHELL_CMD_RE.search(block):
            stripped_any = True
            return ""
        return block

    blocks = [m.group(0) for m in _CODE_FENCE_RE.finditer(body) if _DIAG_SHELL_CMD_RE.search(m.group(0))]
    cleaned = _CODE_FENCE_RE.sub(_repl, body)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if not stripped_any:
        return body
    if len(cleaned.split()) >= 3:
        return cleaned
    # Too little left: the reply is asked for again, and the invented block is not served.
    cleaned, lead = _without_sentences(cleaned, lambda u: bool(_PROMISES_A_CHECK.search(u)))
    return _short_of_a_reply(blocks + lead, cleaned, cleaned or body, words=3)


_PROMISES_A_CHECK = re.compile(r"(?i)let me check|i'll (?:check|run|look at)|check the actual")


# Repeated clarification: if ELI already asked for the user's intent and they have answered since, the repeat sentence goes.

# Phrases asking the user to restate their intent, matched per sentence so only that sentence goes.
_CLARIFY_PHRASES = re.compile(
    r"(?i)\b(?:"
    r"what (?:exactly )?(?:are|were) you (?:trying|hoping|aiming) to"
    r"|what (?:exactly )?(?:do|did) you (?:mean|want|need)"
    r"|what (?:exactly )?(?:is|was) (?:it )?you(?:'re| are)"
    r"|what (?:exactly )?are you (?:doing|after|looking for)"
    r"|(?:could|can) you (?:please )?(?:clarify|explain|tell me) what"
    r"|what (?:would|do) you (?:like|want) me to do"
    r"|let me know what (?:you|exactly)"
    r"|what (?:exactly )?(?:did|do) you (?:actually )?(?:say|ask)"
    r"|tell me what you (?:actually )?(?:meant|mean|want)"
    r")\b"
)

# A sentence with its ending and following space, a line with no ending, or blank lines: dropping one sentence keeps the rest whole.
_SENTENCE_RE = re.compile(r"[^.!?\n]*[.!?]+\s*|[^.!?\n]+\n*\s*|\n+")
_SENTENCE_PARTS = _SENTENCE_RE   # shared by the self-status guard


def asks_user_to_restate(text: str) -> bool:
    """True when the reply asks the user what they are trying to do."""
    return bool(_CLARIFY_PHRASES.search(str(text or "")))


def _user_answered_since_last_ask(history) -> bool:
    """True when ELI already asked for intent and the user has spoken since.

    `history` is the recent turn list, oldest first, each item either a
    (role, text) pair or a mapping with 'role'/'content'. Anything else is
    ignored rather than guessed at.
    """
    asked = False
    answered_after_ask = False
    for turn in (history or []):
        if isinstance(turn, dict):
            role = str(turn.get("role") or turn.get("speaker") or "").lower()
            text = str(turn.get("content") or turn.get("text") or "")
        elif isinstance(turn, (list, tuple)) and len(turn) >= 2:
            role, text = str(turn[0]).lower(), str(turn[1])
        else:
            continue
        if role.startswith(("assistant", "eli", "ai")):
            if asks_user_to_restate(text):
                asked = True
        elif role.startswith("user"):
            # A substantive reply, not "ok" / "yes".
            if asked and len(text.split()) >= 3:
                answered_after_ask = True
    return asked and answered_after_ask


def drop_repeated_clarification(text: str, history=None) -> str:
    """Remove an intent question the user has already answered.

    Only ever removes the offending SENTENCE. If that empties the reply the
    original is returned untouched -- suppressing the whole answer would be a
    worse failure than repeating the question.
    """
    body = str(text or "")
    if not body.strip() or not _user_answered_since_last_ask(history):
        return body
    kept = [s for s in _SENTENCE_RE.findall(body) if not _CLARIFY_PHRASES.search(s)]
    stripped = re.sub(r"\s{2,}", " ", "".join(kept))
    stripped = re.sub(r"\n{3,}", "\n\n", stripped).strip()
    if len(stripped.split()) < 3:
        return body
    return stripped


# Unverified self-status claims: a health claim is checkable, so an unchecked one is dropped, never replaced.

_SELF_STATUS_CLAIM = re.compile(
    r"(?i)\b(?:"
    r"all (?:systems|subsystems) (?:are )?(?:nominal|operational|green|fine|healthy)"
    r"|(?:no|zero) (?:glitches|errors|faults|issues|problems|anomalies|failures)"
    r"\s+(?:were\s+|have\s+been\s+)?(?:detected|found|logged|recorded|reported|observed)"
    r"|everything(?:'s| is) (?:running )?(?:fine|smooth|smoothly|nominal|green|healthy)"
    r"|(?:diagnostics|self[- ]tests?|health checks?) (?:show|report|came back|are)\b"
    r"|(?:my )?(?:systems|subsystems) (?:are )?(?:all )?(?:running )?(?:fine|clean|nominal)"
    r"|running (?:at )?(?:full|peak|optimal) (?:capacity|performance|efficiency)"
    r"|no (?:issues|problems|errors) (?:in|over|during) the (?:last|past)\b"
    r")"
)

# ELI telling the user to run a self-diagnostic ELI has itself; only self-diagnostics, so "run your backup" is untouched.
_SELF_DIAGNOSTIC_DEFLECTION = re.compile(
    r"(?i)\b(?:you (?:should|can|could|might want to)\s+)?"
    r"(?:re-?)?run(?:ning)?\s+(?:the\s+|a\s+|your\s+|full\s+)*"
    r"(?:\w+\s+){0,2}?"
    r"(?:diagnostics?|self[- ]tests?|runtime audits?|health checks?|system checks?)\b"
)


# ELI asserting its own runtime state (accelerator, offload, layers) without evidence; a grounded turn (GPU_STATUS) may say it.
_SELF_RUNTIME_CLAIM = re.compile(
    r"(?i)\b(?:"
    r"(?:the )?gpu(?:'s| is)?\s+(?:back (?:to|on)|now (?:at|on)|at)\s+full\b"
    r"|back to full (?:gpu )?offload\w*"
    r"|full(?:y)?[- ]offload(?:ed|ing)\b"
    r"|(?:is |are )?fully offloaded\b"
    r"|all (?:my |the )?layers (?:are )?(?:on|loaded on|running on) the gpu"
    r"|(?:i(?:'m| am)) (?:now )?(?:fully )?(?:running|offloading) (?:on|to) (?:the )?gpu"
    r"|offload(?:ing)? is (?:back|full|fine|working|restored)"
    r")"
)


# ELI explaining its own internals: routing never reaches the prompt, so any account is invented; grounded turns are exempt.
_SELF_MECHANISM_CLAIM = re.compile(
    r"(?i)(?:"
    r"(?:my|the)\s+(?:\w+\s+){0,3}?"
    r"(?:guard|guardrail|filter|router|routing|classifier|heuristic|matcher|threshold)\b"
    r"[^.?!]{0,60}?"
    r"(?:did\s?n[o']?t|failed to|was\s?n[o']?t|never|has\s?n[o']?t)\s+"
    r"(?:fire|fired|trigger|triggered|kick(?:ed)? in|activate|activated|apply|applied|catch|caught|run)"
    r"|\bi\s+(?:did\s?n[o']?t|never)\s+(?:have\s+(?:a|the)\s+chance\s+to\s+)?"
    r"(?:activate|trigger|apply|engage|run)\s+(?:the|my)\s+(?:\w+\s+){0,2}?"
    r"(?:guard|filter|check|router)"
    r"|\b(?:i'?m|i am)\s+still\s+(?:figuring out|trying to work out|not sure)\s+why\s+"
    r"(?:it|that|the\s+\w+)\s+(?:is\s?n[o']?t|did\s?n[o']?t|was\s?n[o']?t)\s*"
    r"(?:trigger\w*|fir\w+|kick\w*|work\w*|catch\w*)"
    r")"
)


# ELI saying what was changed in itself on the strength of being told: without a recent-changes record it has no such knowledge.
_SELF_CHANGE_CLAIM = re.compile(
    r"(?i)(?:"
    r"\b(?:fixes|patches|updates|changes|upgrades)\b[^.?!]{0,40}?\b(?:have\s+been|has\s+been|were|are|got)\s+"
    r"(?:applied|installed|deployed|made|merged|rolled\s+out)\b"
    r"|\bleaks?\b[^.?!]{0,30}?\b(?:plugged|patched|fixed|closed|contained)\b"
    r"|\bfilters?\b[^.?!]{0,30}?\btightened\b"
    r"|\bi(?:'ve|\s+have)\s+been\s+(?:patched|fixed|upgraded|updated|repaired)\b"
    r")"
)


# What a measurable part of this machine is doing now (idle, busy, a percentage, hot), in any phrasing; model numbers name it too.
_HARDWARE_PART = re.compile(
    r"(?i)\b(?:gpus?|graphics\s+cards?|cards?|vram|video\s+memory|cpus?|processors?|cores?|ram|memory\s+usage|"
    r"disks?|drives?|fans?)\b")
_HARDWARE_STATE = re.compile(
    r"(?i)\b(?:idl(?:e|ing)|unused|gathering\s+dust|doing\s+nothing|not\s+(?:being\s+)?used|"
    r"under-?(?:used|utili[sz]ed)|maxed(?:\s+out)?|pegged|saturated|running\s+hot|overheat\w*|"
    r"\d{1,3}\s?%\s+(?:load|usage|utili[sz]ation|busy|free|full))\b")


def _card_names() -> List[str]:
    """This machine's GPU names."""
    try:
        from eli.core.hardware_profile import detect_hardware
        return [str(g.get("name") or "") for g in (detect_hardware().gpus or [])]
    except Exception:
        return []


def _card_model_numbers(cards: Optional[List[str]] = None) -> List[str]:
    """The model numbers in the GPU names (`cards`; this machine's when None): "RTX 4070" gives 4070."""
    names = " ".join(_card_names() if cards is None else cards)
    return sorted({w for w in re.findall(r"[A-Za-z]*\d+[A-Za-z0-9]*", names) if len(w) >= 3})


def _hardware_state_claim(sentence: str, cards: Optional[List[str]] = None) -> bool:
    if not _HARDWARE_STATE.search(sentence):
        return False
    return bool(_HARDWARE_PART.search(sentence)
                or any(re.search(rf"(?i)\b{re.escape(m)}(?:'?s)?\b", sentence) for m in _card_model_numbers(cards)))


# The runtime claims that say the model is wholly on the GPU.
_WHOLLY_ON_GPU_CLAIM = re.compile(
    r"(?i)\b(?:(?:the )?gpu(?:'s| is)?\s+(?:back (?:to|on)|now (?:at|on)|at)\s+full\b"
    r"|back to full (?:gpu )?offload\w*"
    r"|full(?:y)?[- ](?:gpu[- ])?offload(?:ed|ing)?\b"
    r"|fully offloaded\b"
    r"|all (?:my |the )?layers (?:are )?(?:on|loaded on|running on) the gpus?"
    r"|(?:running|loaded|sitting) (?:entirely|fully|completely|wholly) on (?:the )?gpus?)"
)


def _loaded_report() -> Dict[str, Any]:
    """The loader's report of what is loaded here; {} when there is none to read."""
    try:
        from eli.cognition.gguf_inference import get_runtime_snapshot
        return get_runtime_snapshot() or {}
    except Exception:
        return {}


def contradicts_the_loaded_placement(sentence: str, loaded: Optional[Dict[str, Any]] = None) -> bool:
    """True for a claim that the model is wholly on the GPU while the loaded model keeps part of it off
    the GPU (some layers' experts in RAM) or none of it on one. Judged from the loader's report of what
    loaded (`loaded`; the live one when None), so it holds in a grounded turn too: memories of earlier
    sessions say nothing about this load."""
    if not _WHOLLY_ON_GPU_CLAIM.search(str(sentence or "")):
        return False
    snap = _loaded_report() if loaded is None else loaded
    if not snap or str(snap.get("provider") or "gguf") != "gguf" or not snap.get("loaded", True):
        return False                 # no report, another backend, or nothing loaded: nothing to judge by
    return (snap.get("gpu_offload_supported") is False or int(snap.get("n_gpu_layers") or 0) <= 0
            or int(snap.get("moe_experts_in_ram_layers") or 0) > 0)


def claims_unverified_self_status(text: str, *, cards: Optional[List[str]] = None) -> bool:
    """True when the reply asserts ELI's own operational health or runtime state, or the hardware's
    (`cards`: the GPU names; this machine's when None)."""
    body = str(text or "")
    return bool(_SELF_STATUS_CLAIM.search(body) or _SELF_RUNTIME_CLAIM.search(body)
                or _SELF_MECHANISM_CLAIM.search(body) or _SELF_CHANGE_CLAIM.search(body)
                or any(_hardware_state_claim(x, cards) for x in _SENTENCE_PARTS.findall(body)))


def defers_own_diagnostic_to_user(text: str) -> bool:
    """True when the reply tells the user to run a self-check ELI can run."""
    return bool(_SELF_DIAGNOSTIC_DEFLECTION.search(str(text or "")))


def drop_unverified_self_status(text: str, *, is_grounded: bool = False, cards: Optional[List[str]] = None,
                                loaded: Optional[Dict[str, Any]] = None) -> str:
    """Strip self-status claims made without evidence behind them.

    `is_grounded`: this turn gathered evidence, so a status claim may stand, unless the loader's report
    (`loaded`) contradicts it. `cards`: the GPU names. Both are this machine's when None.
    """
    body = str(text or "")
    if not body.strip():
        return body
    if is_grounded:
        # Evidence for the turn is not evidence about the load: a claim the loader's report contradicts goes even in a grounded turn.
        if loaded is None:
            loaded = _loaded_report()
        if not any(contradicts_the_loaded_placement(s, loaded) for s in _SENTENCE_PARTS.findall(body)):
            return body
        kept = [s for s in _SENTENCE_PARTS.findall(body) if not contradicts_the_loaded_placement(s, loaded)]
    elif not (claims_unverified_self_status(body, cards=cards) or defers_own_diagnostic_to_user(body)):
        return body
    else:
        kept = [
            s for s in _SENTENCE_PARTS.findall(body)
            if not (_SELF_STATUS_CLAIM.search(s) or _SELF_DIAGNOSTIC_DEFLECTION.search(s)
                    or _SELF_RUNTIME_CLAIM.search(s) or _SELF_MECHANISM_CLAIM.search(s) or _SELF_CHANGE_CLAIM.search(s)
                    or _hardware_state_claim(s, cards))
        ]
    stripped = re.sub(r"\s{2,}", " ", "".join(kept))
    stripped = re.sub(r"\n{3,}", "\n\n", stripped).strip()
    # Never empty the reply: silence is worse than an over-claim.
    if len(stripped.split()) < 3:
        return body
    return stripped


# ELI claiming the user's physical life as its own (consume, ingest, sleep); jokes, opinions and "I'll play music" are untouched.

_EMBODIED_PLAN = re.compile(
    r"(?i)\b(?:"
    # a stated intention ...
    r"(?:my |the )?plan (?:for (?:the |this )?(?:evening|night|day|weekend)\s*)?is to"
    r"|i(?:'m| am) (?:going to|gonna|planning to|off to)"
    # No trailing literal space here: the shared `\s+` below supplies it.
    r"|i(?:'ll| will)(?:\s+(?:probably|maybe|just|only|then|later))*"
    r")\s+(?:\w+[, ]+){0,6}?"
    # ... to do something only a body can do
    r"(?:smoke|vape|get (?:some )?(?:weed|beer|booze|food)|buy (?:some )?(?:weed|beer)"
    r"|eat|drink|sleep|nap|lie down|crash out|get (?:some )?(?:sleep|rest))\b"
)

# Bodily states ELI does not have: the same confusion in the present tense.
_EMBODIED_STATE = re.compile(
    r"(?i)\bmy (?:head|headache|hands?|eyes|stomach|body|legs?|back)\s+"
    r"(?:is|are|'s|feels?|hurts?|aches?)\b"
)


def claims_embodied_activity(text: str) -> bool:
    """True when the reply claims ELI will do, or is doing, something physical."""
    body = str(text or "")
    return bool(_EMBODIED_PLAN.search(body) or _EMBODIED_STATE.search(body))


def repair_embodied_self_claims(text: str) -> str:
    """Drop first-person claims of physical activity ELI cannot perform.

    Removes only the offending sentence, and never empties the reply -- the
    same rule the other governor guards follow, because a silent turn is a
    worse failure than an odd one.
    """
    body = str(text or "")
    if not body.strip() or not claims_embodied_activity(body):
        return body
    kept = [
        s for s in _SENTENCE_PARTS.findall(body)
        if not (_EMBODIED_PLAN.search(s) or _EMBODIED_STATE.search(s))
    ]
    stripped = re.sub(r"\s{2,}", " ", "".join(kept))
    stripped = re.sub(r"\n{3,}", "\n\n", stripped).strip()
    if len(stripped.split()) < 3:
        return body
    return stripped


# Questions asking the user for the current local time/date; "What time do you want the alarm" must survive.
_ASKS_FOR_CLOCK = re.compile(
    r"(?i)\b(?:"
    r"what(?:'s|s| is) the (?:current |right )?time"
    r"|what time is it(?: (?:now|there|over there))?"
    r"|do you know what (?:the )?time it is"
    r"|what(?:'s|s| is) (?:today'?s |the )?date"
    r"|what day is it(?: today)?"
    r")\b[^.?!]*\?"
)


def drop_questions_for_facts_already_held(text: str) -> str:
    """Drop questions asking the user for the time or date.

    ELI is given the wall clock on every turn, so asking the user for it hands back work it already
    has. Only the offending sentence is removed, never the whole reply.
    """
    body = str(text or "")
    if not body.strip() or not _ASKS_FOR_CLOCK.search(body):
        return body
    kept = [s for s in _SENTENCE_PARTS.findall(body) if not _ASKS_FOR_CLOCK.search(s)]
    stripped = re.sub(r"\s{2,}", " ", "".join(kept))
    stripped = re.sub(r"\n{3,}", "\n\n", stripped).strip()
    if len(stripped.split()) < 3:
        return body
    return stripped


def govern_output(text: str, is_grounded: bool = False,
                  evidence: Optional[str] = None, history=None, memory_diag=None) -> str:
    result = apply_final_reasoning_contract(text).strip()
    result = _memory_diag.drop_false_diagnosis(result, memory_diag).strip()
    # Drop an intent question the user already answered; a no-op without history.
    result = drop_repeated_clarification(result, history).strip()
    # An invented health report is the same fault as a fabricated action claim, governed at the same choke point.
    result = drop_unverified_self_status(result, is_grounded=is_grounded).strip()
    # A setting or table ELI doesn't have, or "logging is now active" when nothing ran.
    try:
        from eli.cognition.self_claims import drop_invented_self_claims
        result = drop_invented_self_claims(result, evidence or "").strip()
    except Exception:
        import logging
        logging.getLogger(__name__).debug("self-claim check skipped", exc_info=True)
    result = repair_embodied_self_claims(result).strip()
    # ELI holds the clock; asking the user for it is handing back work it had.
    result = drop_questions_for_facts_already_held(result).strip()
    result = _strip_placeholder_identity(result).strip()
    if not result:
        return ""
    result = _ROLE_PREFIX_RE.sub("", result).strip()
    # Strip any inline second occurrence ("…\n\nAs ELI: …" etc.)
    result = re.sub(
        r"(?im)^\s*(?:as\s+eli|as\s+(?:an?\s+)?assistant|eli|assistant|ai)\s*[:\-—]\s*",
        "",
        result,
    ).strip()
    result = strip_generic_ai_identity_drift(result).strip()
    result = repair_self_user_confusion(result).strip()
    result = clean_response_style(result).strip()
    # No fake actions: drop fabricated "[… command executed …]" confirmations for actions that never ran.
    result = strip_fabricated_action_claims(result).strip()
    result = strip_fabricated_diagnostic_shell(result).strip()
    # A token-capped answer must not end on an empty bullet; cheap, so trimmed in every mode.
    result = trim_dangling_fragment(result).strip()
    m = _OUTER_FENCE_RE.match(result)
    if m:
        body = m.group("body")
        if "```" not in body:
            result = body.strip()
    return result


_GENERIC_AI_IDENTITY_RE = re.compile(
    r"(?is)^\s*(?:"
    r"i[' ]?m an artificial intelligence[^.?!]*(?:[.?!]\s*)?"
    r"|i am an artificial intelligence[^.?!]*(?:[.?!]\s*)?"
    r"|as an artificial intelligence[^.?!]*(?:[.?!]\s*)?"
    r"|as an ai(?: assistant| model)?[^.?!]*(?:[.?!]\s*)?"
    r"|i do(?:n't| not) have a head[^.?!]*(?:[.?!]\s*)?"
    r"|i do(?:n't| not) have a physical body[^.?!]*(?:[.?!]\s*)?"
    r")+"
)

def strip_generic_ai_identity_drift(text: str) -> str:
    result = (text or "").strip()
    if not result:
        return ""

    lead = _GENERIC_AI_IDENTITY_RE.match(result)
    if not lead or not lead.group(0).strip():
        return result
    # Disclaimer sentences at the start go whole; a reply left with too little is asked for again.
    opening = lead.group(0)
    cleaned, dropped = _without_sentences(opening, lambda u: True)
    cleaned = result[len(opening):].strip()
    return _short_of_a_reply(dropped, cleaned, result, words=3)


_MEDICAL_METAPHOR_DRIFT_RE = re.compile(
    r"(?is)"
    r"(open[- ]head surgery|open[- ]brain surgery|craniotomy|bone flap|brain tumor|epilepsy|"
    r"scalp|skull|surgeon|post-surgery|rehabilitation)"
)

_LOCAL_REPAIR_FRAME_RE = re.compile(
    r"(?is)"
    r"(open[- ](?:head|brain)\s+surgery|"
    r"performed\s+open[- ](?:head|brain)\s+surgery\s+on\s+(?:you|eli)|"
    r"(?:persona|memory|cognition|runtime|code)\s+(?:repair|surgery|update|drift))"
)

_GENERIC_MEMORY_IDENTITY_DRIFT_RE = re.compile(
    r"(?is)"
    r"(i do(?:n't| not) have personal memories|"
    r"i do(?:n't| not) have emotions|"
    r"i do(?:n't| not) have the ability to sense emotions|"
    r"i do(?:n't| not) have (?:a )?physical (?:brain|body|head)"
    r"(?:\s+or\s+(?:brain|body|head))?[^.?!]*(?:[.?!]\s*)?|"
    r"i (?:cannot|can't) remember any surgical procedure"
    r"(?:\s+in\s+(?:this|that)\s+context)?(?:[.?!]\s*)?|"
    r"beyond what is programmed|"
    r"i am an artificial intelligence)"
)


_TONE_PERSONA_REQUEST_RE = re.compile(
    r"(?i)\b(persona|tone|humou?r|speak to me|talk to me|your (?:voice|style|persona)|"
    r"how you (?:speak|talk)|be (?:more |less )?(?:funny|funnier|blunt|formal|casual|serious)|"
    r"respond (?:as|like))\b"
)


def repair_local_persona_drift(text: str, user_input: str = "") -> str:
    result = str(text or "").strip()
    if not result:
        return ""

    # If the user explicitly asked about tone, persona or style, a persona-flavoured reply is on-topic.
    if _TONE_PERSONA_REQUEST_RE.search(str(user_input or "")):
        return result

    # Only emit the corrective "Wrong frame" reply when the user's prompt itself carries the repair/surgery metaphor.
    _eli_phase13_repair_prompt = str(user_input or "")
    _eli_phase13_repair_context = bool(
        _LOCAL_REPAIR_FRAME_RE.search(_eli_phase13_repair_prompt)
    )
    if _eli_phase13_repair_context and (
        _MEDICAL_METAPHOR_DRIFT_RE.search(result)
        or _GENERIC_MEMORY_IDENTITY_DRIFT_RE.search(result)
    ):
        # The reply took the repair for human surgery: those sentences go, and the reply is asked for again.
        left, dropped = _without_sentences(result, lambda u: bool(
            _MEDICAL_METAPHOR_DRIFT_RE.search(u) or _GENERIC_MEMORY_IDENTITY_DRIFT_RE.search(u)))
        return _short_of_a_reply(dropped, left, result, words=len(result.split()) + 1)
    if _GENERIC_MEMORY_IDENTITY_DRIFT_RE.search(result) or _LITERAL_HEDGE_RE.search(result):
        left, dropped = _without_sentences(result, lambda u: bool(
            _GENERIC_MEMORY_IDENTITY_DRIFT_RE.search(u) or _LITERAL_HEDGE_RE.search(u)))
        return _short_of_a_reply(dropped, left, result, words=4)

    return result


# What a generic disclaimer comes wrapped in ("However, if we are speaking literally, ...").
_LITERAL_HEDGE_RE = re.compile(
    r"(?is)\b(?:however,\s+)?if\s+we\s+are\s+speaking\s+literally\b"
    r"|\bif\s+you\s+meant\s+something\s+else,\s+please\s+clarify\b")


# Style polish (HR-ish phrasing), applied via clean_response_style(); role prefixes are _ROLE_PREFIX_RE's job.

_HR_PHRASE_REPLACEMENTS = (
    (re.compile(r"\bI'd be pleased to delve deeper into\b", re.I), "Here is the useful version of"),
    (re.compile(r"\bI'd be happy to provide more details about\b", re.I), "Here is more detail on"),
    # Strip the entire "feel free to ask [...]" clause, not just the phrase.
    (re.compile(r"[^.!?\n]*\bfeel free to ask\b[^.!?\n]*[.!?]?\s*", re.I), ""),
    # Strip "I'd be happy/pleased to [do X]." — whole closing clause.
    (re.compile(r"[^.!?\n]*\bI(?:'d| would) be (?:happy|pleased|glad) to\b[^.!?\n]*[.!?]?\s*", re.I), ""),
    # Strip "Don't hesitate to ask [...]."
    (re.compile(r"[^.!?\n]*\bdon'?t hesitate to ask\b[^.!?\n]*[.!?]?\s*", re.I), ""),
    # Strip "Let me know if [you need anything]."; an offer of a particular thing ("let me know if you'd like me to draft it") stays.
    (re.compile(r"[^.!?\n]*\blet me know if (?!you(?:'d| would)? (?:like|want|need) me to\b)(?:you|there)[^.!?\n]*[.!?]?\s*",
                re.I), ""),
    # Strip "Is there anything else I can [help/assist] [you with]?"
    (re.compile(r"[^.!?\n]*\bis there anything else I can\b[^.!?\n]*[.!?]?\s*", re.I), ""),
    (re.compile(r"\ba wealth of information\b", re.I), "stored information"),
    (re.compile(r"\breadily accessible\b", re.I), "available"),
    (re.compile(r"\bplease note that\b", re.I), "note:"),
    (re.compile(r"\bI hope this helps\b[^.!?\n]*[.!?]?\s*", re.I), ""),
    (re.compile(r"\bHope this helps\b[^.!?\n]*[.!?]?\s*", re.I), ""),
)


def clean_response_style(text: str) -> str:
    """Replace HR-ish stock phrases without touching technical content."""
    if not isinstance(text, str):
        return text
    out = text.strip()
    for pat, rep in _HR_PHRASE_REPLACEMENTS:
        out = pat.sub(rep, out)
    return out.strip()


# Self/user confusion repair: "my X is <user-fact>" is attributed to the user; identity comes from runtime state.

_USER_FACT_KEYS = (
    "github_handle", "github", "handle", "username",
    "research_focus", "research", "occupation", "role", "project",
    "first_name", "last_name", "full_name",
)


def _runtime_user_facts() -> Dict[str, str]:
    """Best-effort fetch of stored facts about the local user.

    Reads from eli.kernel.state.get_user_name() and the user_profile table if
    available. Returns {} on any failure — repair becomes a no-op.
    """
    facts: Dict[str, str] = {}
    try:
        from eli.kernel.state import get_user_name as _gun
        name = (_gun("") or "").strip()
        if name:
            facts["full_name"] = name
            parts = name.split()
            if parts:
                facts["first_name"] = parts[0]
            if len(parts) > 1:
                facts["last_name"] = parts[-1]
    except Exception:
        pass
    try:
        from eli.kernel.state import load_user_profile as _lup
        prof = _lup() or {}
        # Map preferred_name → first_name if set
        pref = (prof.get("preferred_name") or "").strip()
        if pref:
            facts["first_name"] = pref
        full = (prof.get("name") or "").strip()
        if full and "full_name" not in facts:
            facts["full_name"] = full
        for k, v in (prof or {}).items():
            if k in _USER_FACT_KEYS and v:
                facts[k] = str(v).strip()
    except Exception:
        pass
    return facts


_PRONOUN_OWNER_RE = re.compile(
    r"\b(?:I\s+(?:have|use|am|work\s+on)|my)\b",
    re.IGNORECASE,
)


def repair_self_user_confusion(text: str) -> str:
    """Catch first-person framings of facts that belong to the user.

    Example: model says "my GitHub handle is <handle>" while the runtime
    profile records that handle for the user. Rewrites to attribute the fact
    to the user by stored name, so ELI does not impersonate the operator.
    """
    result = str(text or "").strip()
    if not result:
        return ""
    facts = _runtime_user_facts()
    if not facts:
        return result

    name = facts.get("first_name") or facts.get("full_name") or "the user"

    for key in ("github_handle", "github", "handle", "username"):
        val = facts.get(key)
        if not val:
            continue
        val_re = re.escape(val)
        result = re.sub(
            rf"\bI\s+(?:have|use)\s+(?:a|the|an)?\s*(?:GitHub\s+)?handle\s+(?:of\s+|is\s+)?{val_re}\b",
            f"{name}'s GitHub handle is {val}",
            result,
            flags=re.IGNORECASE,
        )
        result = re.sub(
            rf"\bmy\s+(?:GitHub\s+)?handle\s+is\s+{val_re}\b",
            f"{name}'s GitHub handle is {val}",
            result,
            flags=re.IGNORECASE,
        )
        # Bare "I am <handle>" / "I'm <handle>": self-as-user impersonation
        result = re.sub(
            rf"\bI\s*['’]?\s*m\s+{val_re}\b|\bI\s+am\s+{val_re}\b",
            f"the user is {name} (GitHub: {val})",
            result,
            flags=re.IGNORECASE,
        )

    research = facts.get("research_focus") or facts.get("research")
    if research:
        result = re.sub(
            rf"\bI\s+work\s+on\s+{re.escape(research)}\b",
            f"{name} works on {research}",
            result,
            flags=re.IGNORECASE,
        )

    return result


# Evidence validator: invented paths, figures, scaffolding, fake PASS/FAIL lines and truncation.

# The path body ends in a word/slash/hyphen character so trailing punctuation is not captured.
_PATH_BODY = r"[\w./\-]*[\w/\-]"
_FAB_PATH_PREFIXES_RX = re.compile(
    r"(?<![\w/])"
    r"(?:/home/" + _PATH_BODY +
    r"|/usr/local/lib/" + _PATH_BODY +
    r"|/usr/" + _PATH_BODY +
    r"|/etc/" + _PATH_BODY +
    r"|/var/" + _PATH_BODY +
    r"|/tmp/" + _PATH_BODY +
    r"|/opt/" + _PATH_BODY + r")"
)

_FILENAME_RX = re.compile(
    r"(?<![\w/.\-])"
    r"([A-Za-z_][\w\-]*\.(?:py|json|sqlite3|gguf|md|yaml|yml|so|sh|toml|cfg|ini))"
    r"(?![\w])"
)

_RUNTIME_NUM_RX = re.compile(
    r"\b(n_ctx|context\s*size|gpu[_\s]?layers|n_gpu_layers|"
    r"batch[_\s]?size|n_batch|cpu[_\s]?threads|n_threads|max[_\s]?tokens)"
    r"\s*[:=]\s*"
    r"(\d{2,7})\b",
    re.IGNORECASE,
)

# Concrete figures and model designations stated without support in the evidence; no name lists.
_FIG_RX = re.compile(
    r"(?<![\w./-])(\d[\d,]*(?:\.\d+)?)\s*"
    r"(kib|kb|k|mib|mb|gib|gb|tib|tb|%|cores?|threads?|layers?|tokens?|ghz|mhz)?(?![\w])",
    re.I,
)
_DESIGNATION_RX = re.compile(r"\b([A-Za-z][A-Za-z-]*\d[\w-]*)\b")
_CAPS_MODEL_RX = re.compile(r"\b[A-Z]{2,}\s+(\d{3,5})[A-Za-z]{0,2}\b")
_EV_NUM_RX = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)")
_SMALL_BARE_INT = 12
_FIG_TOLERANCE = 0.02


def _figure_supported(val: float, unit: str, ev_nums: List[float]) -> bool:
    u = (unit or "").lower()
    candidates = {val}
    if u.startswith("k"):
        candidates |= {val * 1000, val * 1024}
    if u in ("gb", "gib", "tb", "tib"):
        candidates |= {val * 1024, val * 1000, val * 1024 * 1024, val * 1000 * 1000}
    if u in ("mb", "mib"):
        candidates |= {val / 1024, val / 1000, val * 1024}
    return any(e == c or (c and abs(e - c) / abs(c) <= _FIG_TOLERANCE)
               for c in candidates for e in ev_nums)


def numbers_in(text: str) -> List[float]:
    """The numbers a text states, in order."""
    return [float(m.group(1).replace(",", "")) for m in _EV_NUM_RX.finditer(str(text or ""))]


def plain_number(value: float) -> str:
    """A number as a person writes it: 378, not 378.0, and 0.3, not 0.30000000000000004."""
    return str(int(value)) if float(value).is_integer() else repr(round(float(value), 10))


def worked_out(sum_said: str, known: Optional[List[float]] = None) -> Optional[float]:
    """What a sum comes to, None when it is no sum or, given what is `known`, does not rest on it: what is added or
    taken away has to be known, and only a factor (a count, an hour's minutes) may come from elsewhere."""
    import ast
    try:
        tree = ast.parse(str(sum_said or "").strip(), mode="eval").body
    except (SyntaxError, ValueError):
        return None

    def value(node, factor: bool = False):
        """(what it comes to, whether a known number is in it)"""
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            is_known = known is None or node.value in known
            if not (is_known or factor):
                raise ValueError("not known")
            return node.value, is_known
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            inner, rests = value(node.operand, factor)
            return -inner if isinstance(node.op, ast.USub) else inner, rests
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            scaled = isinstance(node.op, (ast.Mult, ast.Div))
            (a, one), (b, other) = value(node.left, scaled), value(node.right, scaled)
            if scaled and not factor and not (one or other):
                raise ValueError("rests on nothing known")
            return {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b,
                    ast.Div: lambda: a / b}[type(node.op)](), one or other
        raise ValueError("no sum")
    try:
        comes_to, rests = value(tree)
        return comes_to if rests else None
    except (ValueError, ArithmeticError, RecursionError):
        return None


def _unsupported_figures(out: str, ev: str) -> List[str]:
    """Figures/designations in ``out`` absent from ``ev`` after unit conversion.

    Small unitless integers are ignored; two or more unexplained bare numbers
    count as a claim.
    """
    ev_low = ev.lower()
    ev_nums = numbers_in(ev)
    bad = [m.group(1) for m in _DESIGNATION_RX.finditer(out) if m.group(1).lower() not in ev_low]
    for m in _CAPS_MODEL_RX.finditer(out):
        if not _figure_supported(float(m.group(1)), "", ev_nums):
            bad.append(m.group(0))
    bare: List[str] = []
    for m in _FIG_RX.finditer(out):
        raw, unit = m.group(1), m.group(2) or ""
        try:
            val = float(raw.replace(",", ""))
        except ValueError:
            continue
        if (not unit and val <= _SMALL_BARE_INT) or _figure_supported(val, unit, ev_nums):
            continue
        if any(raw in b for b in bad):
            continue
        (bad if unit else bare).append(f"{raw} {unit}".strip())
    if len(bare) >= 2:
        bad.extend(bare)
    return bad


_TOT_SCAFFOLDING_RXES = (
    re.compile(r"^\s*\d+\.\s+[A-Z][\w\s\-/&]+?\s*\n\s*Core\s+Idea\s*:", re.MULTILINE),
    re.compile(r"\bFeasibility\s*:\s*\d+\s*/\s*10\b", re.IGNORECASE),
    re.compile(r"\bP\d+\s*:\s*(?:PASS|FAIL)\s*\|\s*(?:PASS|FAIL)", re.IGNORECASE),
    re.compile(r"\b(?:Tree of Thoughts|ToT|Self[-\s]Consistency|Constitutional AI)\s+(?:proposed|developed|generated)\s+\d+", re.IGNORECASE),
    re.compile(r"^\s*The\s+highest[-\s]?scoring\s+approach\s+is\b", re.IGNORECASE | re.MULTILINE),
)

# Section labels the context synthesiser writes (keep in step with context_synthesiser.py); only an echoed label line goes.
_PROMPT_SECTION_LABELS = (
    "AGENT BUS NOTES",
    "FINAL INSTRUCTION",
    "GROUNDED FACTS",
    "ORCHESTRATOR OBSERVATIONS",
    "RECENT DIALOGUE",
    "RERANKED HITS",
)
_PROMPT_SECTION_LABEL_RX = re.compile(
    # \r is matched explicitly: with CRLF text it sits between the colon and the line end.
    r"^[ \t]*(?:%s)[ \t]*:[ \t\r]*$\r?\n?"
    % "|".join(re.escape(_l) for _l in _PROMPT_SECTION_LABELS),
    re.MULTILINE,
)

_PASS_FAIL_AUDIT_RX = re.compile(
    r"(?:^|\n)\s*(PASS|FAIL)\s+([\w./\-]+\.(?:py|json|sqlite3|so|sh))",
    re.IGNORECASE,
)

# Generic fabrication signatures; other users' home paths are _check_cross_user_home_paths's, resolved at runtime.
_FAB_VERBATIM_SIGNATURES = (
    "/usr/local/lib/eli/",
    "gpu_status.so",
)

_HOME_USER_PATH_RX = re.compile(r"/home/([\w\-]+)/[\w./\-]*[\w/\-]")


def _live_user_home_name() -> Optional[str]:
    """Live user's home directory name, resolved at runtime."""
    try:
        return Path.home().name or None
    except Exception:
        return None


def _check_cross_user_home_paths(out: str, ev: str) -> List[Dict[str, str]]:
    """Catch paths under another user's home directory not present in evidence.

    Any output reference to a home-directory path whose username segment
    differs from the live user (and which is not in the evidence packet)
    is treated as a catastrophic fabrication signature — runtime answers
    must never quote cross-user home paths the live system has no way
    to verify.
    """
    live = _live_user_home_name()
    if not live:
        return []
    found: List[Dict[str, str]] = []
    seen = set()
    for match in _HOME_USER_PATH_RX.finditer(out):
        path = match.group(0)
        user = match.group(1)
        if user == live:
            continue
        if path in ev:
            continue
        if path in seen:
            continue
        seen.add(path)
        found.append({
            "kind": "fabricated_signature",
            "value": path,
            "reason": f"path references different user (live user is '{live}') and is not in evidence",
        })
    return found

_EVASIVE_PHRASES = (
    "what specific information were you looking for",
    "what specific aspect",
    "please clarify",
    "feel free to ask",
    "let me know if",
    "how can i assist you today",
    "i'd be happy to",
    "i'll report back",
    "once the audit is complete",
    # Canned filler against the persona's no-HR-voice rule, scrubbed here in case the persona rules were truncated out.
    "that's an interesting question",
    "i apologize for the incomplete response",
    "i'd be pleased",
    "delve deeper",
    "a wealth of information",
    "readily accessible",
    "i appreciate your patience",
    "i appreciate your interest",
    "here's a brief overview",
    "based on the provided evidence",
    "based on the data you've provided",
    "based on the data provided",
    "based on the information provided",
    "as an ai language model",
    "as a language model",
    "i'm here to assist",
    "i'm here to help",
    "i cannot provide an answer to that question",
)


# A last sentence that only announces what comes next ("Here's why."): with nothing after it, the answer never started.
_ANNOUNCES_MORE = re.compile(
    r"(?i)^\W*(?:(?:so|and|ok(?:ay)?|well|yes|yeah|yep|right|sure|alright|fine|look)[,.!\s]+)*"
    r"(?:here(?:['’]s|\s+is|\s+are)\s+(?:why|how|what|where|when|who|the\s+(?:thing|deal|reason|reasons|problem|"
    r"plan|breakdown|list|short\s+version|long\s+version|answer|story|catch|rundown)|a\s+(?:few|couple)|some|my|our)\b"
    r"[^.!?\n:;]{0,40}"
    r"|let\s+me\s+(?:explain|break\s+(?:it|that|this)\s+down|walk\s+you\s+through\s+(?:it|this|that)|spell\s+(?:it|that)\s+out)"
    r"|(?:it|this|that)\s+(?:all\s+)?(?:comes|boils)\s+down\s+to\s+(?:this|(?:two|three|four|five|a\s+few|several)\s+\w+)"
    r"|(?:there\s+are\s+)?(?:two|three|four|five|a\s+few|several)\s+(?:reasons?|things|points|ways|steps|options|"
    r"problems|issues|causes)(?:\s+(?:why|here|really))?"
    r"|[^.!?\n]*\b(?:as\s+follows|the\s+following(?:\s+\w+)?|(?:see|listed|shown|set\s+out|laid\s+out|given|"
    r"written|summed\s+up)\s+below)"
    r")\W*$")


def announces_what_follows(text: str) -> bool:
    """Whether a reply ends on a sentence that only announces what follows (or on a line ending in a
    colon), with nothing after it."""
    t = str(text or "").rstrip()
    if not t or t.endswith("```"):
        return False
    last_line = t.splitlines()[-1].strip()
    if last_line.endswith(":") and len(last_line.split()) >= 2:
        return True
    last = [u for u in re.split(r"(?<=[.!?])\s+|\n+", last_line) if u.strip()]
    return bool(last) and bool(_ANNOUNCES_MORE.match(last[-1].strip(" *_")))


def _looks_truncated(text: str) -> bool:
    t = (text or "").rstrip()
    if not t:
        return False
    # Announcing what follows and stopping there is a cut-off answer however it is punctuated.
    if announces_what_follows(t):
        return True
    # A dangling list marker (the cap hit as the next bullet opened), checked before the terminator test.
    _last_line = t.splitlines()[-1].strip() if t.splitlines() else ""
    if _last_line and re.fullmatch(r"(?:[-*+•]|\d+[.)]|#{1,6})", _last_line):
        return True
    last_char = t[-1]
    if last_char in ".!?\"')]>}…":
        return False
    # Mid-word cut with substantive prior content
    if t[-1].isalnum() and len(t.split()) > 8:
        return True
    return False


def trim_dangling_fragment(text: str) -> str:
    """Drop a trailing orphan list marker / bare heading so a token-capped answer
    ends on its last COMPLETE line instead of an empty bullet."""
    t = (text or "").rstrip()
    if not t:
        return text
    lines = t.splitlines()
    while lines:
        tail = lines[-1].strip()
        if tail and re.fullmatch(r"(?:[-*+•]|\d+[.)]|#{1,6})", tail):
            lines.pop()
            continue
        break
    return "\n".join(lines).rstrip() or t


def _strip_violating_lines(text: str, needle: str) -> str:
    """Remove every line that contains `needle`: path/filename/audit artifacts usually sit on their
    own line, and a sentence-level strip leaves orphan suffixes after the dots in filenames."""
    if not needle or not text:
        return text
    return "\n".join(line for line in text.split("\n") if needle not in line)


_ELI_PHASE19_GOV_LINE_CLAIM_RX = re.compile(
    r"\blines?\s+((?:\d+\s*(?:(?:,|/|-|and|or)\s*)?)+)",
    re.IGNORECASE,
)
_ELI_PHASE19_GOV_MUTATION_CLAIM_RX = re.compile(
    r"\b(?:"
    r"i(?:'|’)?ll\s+(?:delete|remove|fix|patch|edit|change|apply)"
    r"|i\s+will\s+(?:delete|remove|fix|patch|edit|change|apply)"
    r"|i(?:'|’)?ve\s+(?:deleted|removed|fixed|patched|edited|changed|applied)"
    r"|i\s+have\s+(?:deleted|removed|fixed|patched|edited|changed|applied)"
    r"|i\s+(?:deleted|removed|fixed|patched|edited|changed|applied)"
    r"|already\s+(?:deleted|removed|fixed|patched|edited|changed|applied)"
    r")\b",
    re.IGNORECASE,
)

def _eli_phase19_gov_line_claims(text: str) -> List[Dict[str, Any]]:
    claims: List[Dict[str, Any]] = []
    for match in _ELI_PHASE19_GOV_LINE_CLAIM_RX.finditer(str(text or "")):
        numbers = re.findall(r"\d+", match.group(1) or "")
        if numbers:
            claims.append({"raw": match.group(0), "numbers": numbers})
    return claims

def validate_against_evidence(
    text: Any,
    evidence: Any = "",
    *,
    mode: str = "strip_silent",
    project_root: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate model output against the supplied evidence packet.

    Args:
      text: The model's synthesized output.
      evidence: The evidence packet the model was given (deterministic
        executor output, runtime snapshot, etc.).
      mode: Sanitization mode. "strip_silent" removes violating sentences
        (cleaner output, default for control actions). "mark_inline" wraps
        violators as <unverified: …> (preserves shape, better for chat).
      project_root: Optional project root for filesystem existence checks.

    Returns:
      {
        "ok": bool,            # No violations at all
        "unsafe": bool,        # Output is fundamentally compromised; caller
                               # should fall back to deterministic evidence
        "sanitized": str,      # Output with violations addressed per `mode`
        "violations": [{"kind": str, "value": str, "reason": str}, ...],
        "stats": {
          "claims_total": int,
          "claims_unverified": int,
          "ratio": float,      # unverified / total (0.0 if no claims)
        },
      }
    """
    out = str(text or "")
    ev = str(evidence or "")
    # What the user said this turn is a source too: a figure they gave is theirs, not invented.
    try:
        from eli.kernel.request_context import turn_facts_var
        _said = str((turn_facts_var.get() or {}).get("user_input") or "")
        if _said:
            ev = f"{ev}\n{_said}"
    except Exception:
        import logging
        logging.getLogger(__name__).debug("user message not added to the evidence", exc_info=True)
    if not out.strip():
        return {
            "ok": False,
            "unsafe": True,
            "sanitized": "",
            "violations": [{"kind": "empty", "value": "", "reason": "no output"}],
            "stats": {"claims_total": 0, "claims_unverified": 0, "ratio": 0.0},
        }

    violations: List[Dict[str, str]] = []
    sanitized = out
    claims_total = 0
    claims_unverified = 0
    catastrophic = False

    ev_lower = ev.lower()
    out_lower = out.lower()

    # 1. Catastrophic verbatim fabrication signatures
    for sig in _FAB_VERBATIM_SIGNATURES:
        if sig in out and sig not in ev:
            violations.append({
                "kind": "fabricated_signature",
                "value": sig,
                "reason": "verbatim hallucination signature observed in past failures",
            })
            catastrophic = True

    # 1b. Cross-user home-directory paths not in evidence, resolved at runtime.
    for v in _check_cross_user_home_paths(out, ev):
        violations.append(v)
        catastrophic = True

    # 2. ToT / critique scaffolding leakage
    for rx in _TOT_SCAFFOLDING_RXES:
        m = rx.search(out)
        if m:
            violations.append({
                "kind": "scaffolding_leakage",
                "value": m.group(0)[:80],
                "reason": "planning/critique scaffold leaked into final answer",
            })
            sanitized = rx.sub("", sanitized)
            catastrophic = True

    # 2b. Prompt SECTION LABELS echoed back verbatim
    _label_m = _PROMPT_SECTION_LABEL_RX.search(out)
    if _label_m:
        violations.append({
            "kind": "prompt_label_leakage",
            "value": _label_m.group(0).strip()[:80],
            "reason": "a context-synthesiser section label was spoken as output",
        })
        sanitized = _PROMPT_SECTION_LABEL_RX.sub("", sanitized).lstrip()

    # 3. Filesystem paths
    seen_paths = set()
    for match in _FAB_PATH_PREFIXES_RX.findall(out):
        if match in seen_paths:
            continue
        seen_paths.add(match)
        claims_total += 1
        if match in ev:
            continue
        try:
            if Path(match).exists():
                continue
        except Exception:
            pass
        # Allow a project-rooted prefix match (paths under project_root that exist).
        claims_unverified += 1
        violations.append({
            "kind": "fabricated_path",
            "value": match,
            "reason": "path not in evidence and not on filesystem",
        })

    # 4. Numeric runtime parameter values
    for key, val in _RUNTIME_NUM_RX.findall(out):
        claims_total += 1
        val_str = str(val)
        if val_str in ev:
            continue
        claims_unverified += 1
        violations.append({
            "kind": "fabricated_runtime_value",
            "value": f"{key.strip()}={val_str}",
            "reason": "runtime parameter value not present in evidence",
        })

    # 4b. Figures and model designations the evidence does not contain.
    for fig in _unsupported_figures(out, ev):
        claims_total += 1
        claims_unverified += 1
        violations.append({
            "kind": "fabricated_figure",
            "value": fig,
            "reason": "figure or model designation not present in evidence",
        })
        catastrophic = True

    # 5. PASS/FAIL audit lines for specific files
    for status, fname in _PASS_FAIL_AUDIT_RX.findall(out):
        claims_total += 1
        if fname in ev:
            continue
        claims_unverified += 1
        violations.append({
            "kind": "fabricated_audit_line",
            "value": f"{status} {fname}",
            "reason": "audit line for file not in evidence audit results",
        })

    # 5b. Line numbers only if every one appears in the evidence packet.
    for claim in _eli_phase19_gov_line_claims(out):
        claims_total += 1
        missing = [num for num in claim.get("numbers", []) if str(num) not in ev]
        if not missing:
            continue
        claims_unverified += 1
        violations.append({
            "kind": "fabricated_line_reference",
            "value": str(claim.get("raw") or ""),
            "reason": "line number reference not present in evidence",
        })

    # 5c. A claim that a code edit was or will be applied must be evidenced.
    mutation_match = _ELI_PHASE19_GOV_MUTATION_CLAIM_RX.search(out)
    if mutation_match:
        claims_total += 1
        mutation_phrase = re.sub(r"\s+", " ", mutation_match.group(0).lower()).strip()
        if mutation_phrase not in ev_lower:
            claims_unverified += 1
            violations.append({
                "kind": "unsupported_mutation_claim",
                "value": mutation_match.group(0),
                "reason": "code mutation claim not present in evidence",
            })
            catastrophic = True

    # 6. Truncated mid-thought
    if _looks_truncated(out):
        violations.append({
            "kind": "truncated",
            "value": out[-40:],
            "reason": "output appears cut off mid-thought",
        })

    # 7. Evasive / clarifying-question patterns in answer position
    for phrase in _EVASIVE_PHRASES:
        if phrase in out_lower:
            violations.append({
                "kind": "evasive_phrase",
                "value": phrase,
                "reason": "evasive/clarifying-question pattern stands in for grounded answer",
            })
            catastrophic = True
            break

    # 7b. Fabricated template placeholders ("[Story 1]", "[TBD]") never reach the user; real source tags do not match.
    _placeholder_rx = re.compile(
        r"\[\s*(?:story|item|headline|insert[^\]]*|placeholder|details?|tbd|todo|xxx)\s*\d*\s*\]",
        re.I,
    )
    _ph_match = _placeholder_rx.search(out)
    if _ph_match:
        violations.append({
            "kind": "fabricated_placeholder",
            "value": _ph_match.group(0),
            "reason": "template placeholder stands in for real content (fake/fabricated output)",
        })
        catastrophic = True

    # Apply sanitization mode
    if mode == "strip_silent":
        for v in violations:
            kind = v["kind"]
            if kind in ("fabricated_path", "fabricated_signature", "fabricated_audit_line", "fabricated_line_reference", "unsupported_mutation_claim", "fabricated_figure"):
                sanitized = _strip_violating_lines(sanitized, v["value"])
            elif kind == "fabricated_runtime_value":
                key_part = v["value"].split("=", 1)[0].strip()
                num_part = v["value"].split("=", 1)[1].strip() if "=" in v["value"] else ""
                # Strip lines containing both the parameter name AND the value
                if num_part:
                    sanitized = "\n".join(
                        line for line in sanitized.split("\n")
                        if not (key_part.lower() in line.lower() and num_part in line)
                    )
        sanitized = re.sub(r"\n{3,}", "\n\n", sanitized).strip()
    elif mode == "mark_inline":
        for v in violations:
            kind = v["kind"]
            if kind in ("fabricated_path", "fabricated_signature", "fabricated_audit_line", "fabricated_line_reference", "unsupported_mutation_claim", "fabricated_figure"):
                sanitized = sanitized.replace(v["value"], f"<unverified: {v['value']}>")
            elif kind == "fabricated_runtime_value":
                # mark inline near the key
                sanitized = sanitized.replace(v["value"], f"<unverified: {v['value']}>")

    ratio = (claims_unverified / claims_total) if claims_total else 0.0
    unsafe = bool(
        catastrophic
        or ratio >= 0.4
        or (claims_total >= 3 and claims_unverified >= 2)
        or not sanitized.strip()
    )
    ok = not violations

    return {
        "ok": ok,
        "unsafe": unsafe,
        "sanitized": sanitized,
        "violations": violations,
        "stats": {
            "claims_total": claims_total,
            "claims_unverified": claims_unverified,
            "ratio": ratio,
        },
    }


# Low-level sanitizer
_STAGE_PREFIX_RE = re.compile(
    r'^\s*(?:eli|assistant|calmly|quietly|softly|gently|warmly|plainly|dryly)\s*:\s*["\']?',
    re.IGNORECASE,
)
_PLACEHOLDER_RE = re.compile(
    r'(?i)(?:\[(?:user|username|name)\]|<(?:user|local_user|username|name)>)'
)
# Generic assistant-speak openers, stripped only as the full opening clause.
_FILLER_OPENER_RE = re.compile(
    r'^\s*(?:'
    r'of course[,!.]?\s*'
    r'|certainly[,!.]?\s*'
    r'|sure(?:\s+thing)?[,!.]?\s*'
    r'|absolutely[,!.]?\s*'
    r'|happy\s+to\s+help[,!.]?\s*'
    r'|great\s+question[,!.]?\s*'
    r'|excellent\s+question[,!.]?\s*'
    r'|good\s+question[,!.]?\s*'
    r'|that\'s\s+a\s+great\s+(?:question|point)[,!.]?\s*'
    r'|i\'d\s+be\s+happy\s+to[,!.]?\s*'
    r'|i\'m\s+glad\s+you\s+asked[,!.]?\s*'
    r'|short\s+answer\s*:\s*'
    r')',
    re.IGNORECASE,
)

def sanitize_assistant_text(text: Any) -> str:
    out = apply_final_reasoning_contract(text)
    out = _STAGE_PREFIX_RE.sub("", out)
    out = _FILLER_OPENER_RE.sub("", out)
    out = _PLACEHOLDER_RE.sub("", out)
    out = re.sub(r"^[\s\"']+|[\s\"']+$", "", out)
    out = re.sub(r'\s{2,}', ' ', out)
    out = re.sub(r'\s+([,.:;!?])', r'\1', out)
    out = out.strip()
    return out or "..."

# Error strings that should never appear in user-facing responses
_ERROR_LEAKAGE_PATTERNS = [
    re.compile(r"(?:Traceback|File \"|ModuleNotFoundError|ImportError|NameError|KeyError|TypeError|ValueError)", re.I),
    re.compile(r"gguf\s+(?:streaming\s+)?failed", re.I),
    re.compile(r"context\s+window\s+(?:exceeded|overflow)", re.I),
    re.compile(r"broker\s+unavailable", re.I),
    re.compile(r"requested\s+tokens.*exceed", re.I),
    re.compile(r"model\s+not\s+(?:ready|loaded)", re.I),
]

# No canned hedge/decline phrases: confidence is flagged in the governance result for the engine to act on.


# Memory storage filter

def should_store_as_memory(text: str, role: str = "user") -> bool:
    """
    Decide whether a text should be stored in long-term memory.
    Filters out questions, commands, error strings, and ELI's own patterns.
    """
    if not text or not text.strip():
        return False

    low = text.strip().lower()

    if any(p.search(text) for p in _ERROR_LEAKAGE_PATTERNS):
        return False

    if role == "user":
        # Don't store questions as facts
        if low.rstrip("?!.").endswith("?") or low.endswith("?"):
            return False
        question_starts = (
            "who ", "what ", "where ", "when ", "why ", "how ", "which ",
            "can you", "could you", "would you", "do you", "does ",
            "is there", "are there", "tell me", "give me", "show me",
            "list ", "explain ", "describe ", "search ", "find ",
            "open ", "close ", "play ", "pause ", "stop ", "run ",
        )
        stripped = low.rstrip("?!.")
        if any(stripped.startswith(q) for q in question_starts):
            return False
        if len(low.split()) < 4:
            return False

    elif role == "assistant":
        trivial = {"ok", "ok.", "got it", "got it.", "i'm here", "i'm here.",
                    "sure", "sure.", "done", "done.", "understood"}
        if low in trivial:
            return False
        if len(low.split()) < 4:
            return False
        # Don't store ELI's own meta-patterns
        eli_patterns = (
            "i am eli", "i'm eli", "my current reasoning mode",
            "### memory system", "current time (authoritative",
            "gguf streaming",
        )
        if any(p in low for p in eli_patterns):
            return False

    return True


# Response normalization

def clean_gguf_artifacts(response: str, user_input: str = "") -> str:
    """
    Clean up common GGUF response artifacts:
    - Remove repeated sections
    - Strip markdown header spam
    - Remove "Current Time" hallucinations when not asked
    """
    if not response:
        return response

    # Remove "Current Time" sections when user didn't ask about time
    time_keywords = ("time", "clock", "hour", "when")
    if not any(k in user_input.lower() for k in time_keywords):
        response = re.sub(
            r"###?\s*Current\s+Time.*?(?=###|\n\n|\Z)",
            "",
            response,
            flags=re.DOTALL | re.I,
        )

    # Remove duplicate paragraphs (GGUF sometimes repeats itself)
    paragraphs = response.split("\n\n")
    seen = set()
    deduped = []
    for para in paragraphs:
        normalized = para.strip().lower()
        if normalized and normalized not in seen:
            seen.add(normalized)
            deduped.append(para)
    response = "\n\n".join(deduped)

    response = response.strip()

    return response

"""Cached, background-synthesised reflection insight.

The reflection + proactive bus agents must surface SYNTHESISED, actionable insight — not a raw
dump of recent observations. LLM synthesis on every turn would add latency, so it is computed in
the BACKGROUND (proactive daemon tick), gated on a resident model + throttled to once per window,
and cached to disk; the agents read the cache for free.

100% local (inference broker / GGUF), model-agnostic. Never raises into callers.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from eli.utils.log import get_logger

log = get_logger(__name__)

_MIN_REFRESH_INTERVAL = 1800.0

from eli.core.self_provenance import observation_text as _observation_text  # noqa: F401


def _cache_path() -> Path:
    from eli.core.paths import get_paths
    return Path(get_paths().artifacts_dir) / "runtime" / "reflection_insight.json"


_INSIGHT_MAX_AGE_S = 4 * 3600


def cached_insight_record(max_age_s: float = _INSIGHT_MAX_AGE_S) -> dict:
    """The most recently synthesised insight with when it was made (fast, no LLM): {"insight", "ts"};
    {} if there is none, or it is older than max_age_s (0: of any age)."""
    try:
        p = _cache_path()
        if p.exists():
            d = json.loads(p.read_text(encoding="utf-8"))
            ts = float(d.get("ts") or 0)
            if max_age_s and ts and (time.time() - ts) > float(max_age_s):
                return {}
            insight = str(d.get("insight") or "").strip()
            return {"insight": insight, "ts": ts} if insight else {}
    except Exception:
        pass
    return {}


def get_cached_insight(max_age_s: float = _INSIGHT_MAX_AGE_S) -> str:
    """Return the most recently synthesised insight (fast, no LLM). '' if none/stale."""
    return str(cached_insight_record(max_age_s).get("insight") or "")


def refresh_insight(memory: Any = None, force: bool = False) -> str:
    """LLM-synthesise recent observations + session summaries into 1-2 concrete, actionable
    insight sentences; cache + return. Throttled to _MIN_REFRESH_INTERVAL and gated on a
    resident model so the background daemon never thrashes the GGUF. Never raises."""
    try:
        p = _cache_path()
        if not force and p.exists():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                if time.time() - float(d.get("ts", 0)) < _MIN_REFRESH_INTERVAL:
                    return str(d.get("insight") or "")
            except Exception:
                pass
        if not force:
            try:
                from eli.cognition.inference_broker import foreground_recently_active
                if foreground_recently_active():
                    return get_cached_insight()
            except Exception:
                pass
        try:
            import eli.cognition.gguf_inference as _gi
            if not getattr(_gi, "is_loaded", lambda: False)():
                return get_cached_insight()
        except Exception:
            return get_cached_insight()
        from eli.cognition.inference_broker import get_inference_broker
        broker = get_inference_broker()
        if broker is None or not getattr(broker, "gguf_ready", False):
            return get_cached_insight()

        if memory is None:
            from eli.memory import get_memory
            memory = get_memory()
        try:
            obs = [_observation_text(r)
                   for r in (memory.get_recent_observations(limit=40) or [])]
        except Exception:
            obs = []
        obs = [o for o in obs if o][:10]
        try:
            from eli.cognition.evidence_format import dated
            sums = [dated(str(r.get("summary")).strip(), r.get("ended_at") or r.get("started_at"))
                    for r in (memory.get_session_summaries(limit=3) or []) if str((r or {}).get("summary") or "").strip()]
        except Exception:
            sums = []
        sums = [s for s in sums if s][:3]
        if not obs and not sums:
            return get_cached_insight()

        material = "OBSERVATIONS:\n" + "\n".join(f"- {o[:200]}" for o in obs)
        if sums:
            material += "\n\nRECENT SESSIONS:\n" + "\n".join(f"- {s[:200]}" for s in sums)
        system = (
            "You are ELI reflecting on your OWN recent activity and how the user works. "
            "Synthesise 1-2 SHORT, concrete, actionable insights — a pattern worth noting or "
            "something to do differently. No preamble, no raw event list, invent nothing."
        )
        out = (broker.infer(
            "From the material below, give your synthesised reflection.\n\n" + material,
            system=system, max_tokens=160, temperature=0.4, background=True) or "").strip()
        if len(out) < 15:
            return get_cached_insight()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({"insight": out, "ts": time.time()}, indent=2),
                         encoding="utf-8")
        except Exception:
            pass
        try:
            from eli.world.agency.reflection_bridge import send_reflection_to_world
            send_reflection_to_world(out, depth=0.7, source="insight_synthesis")
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        return out
    except Exception:
        return get_cached_insight()


HELP_TOKENS = 200
"""The most a suggestion can take to write: one sentence and a time."""


def _help_grammar():
    """The request in the user's words ("" for none), and when it is done."""
    try:
        from llama_cpp import LlamaGrammar
        from eli.cognition.gguf_inference import json_object
        grammar = LlamaGrammar.from_string(
            'root   ::= "{" ws "\\"ask\\":" ws string "," ws "\\"at\\":" ws at ws "}"\n'
            'at     ::= "\\"" (([01] [0-9] | "2" [0-3]) ":" [0-5] [0-9] | "start") "\\""\n'
            'string ::= "\\"" [^"\\\\\\n]* "\\""\n'
            'ws     ::= " "?\n', verbose=False)
        grammar.json_schema = json_object(ask={"type": "string"}, at={"type": "string"})
        return grammar
    except Exception:
        log.debug("no grammar for a suggestion: read from free text", exc_info=True)
        return None


_nothing_came_of: set = set()
"""What ELI knows that the model found nothing to do about: not asked about again in this run."""


def suggest_what_would_help(memory: Any) -> int:
    """Put one thing forward ELI could do for the user by itself, for one thing it knows about them (their goals first),
    as a suggested habit (habits.suggest_habit). The rule's id, 0 when there is nothing to put forward now: one is
    waiting already, it is too soon by how they answered the earlier ones, ELI is not free (world/urges.free), or the
    model's request names nothing of what it is for or is nothing ELI does. Nothing known is used for a second one."""
    from eli.cognition.inference_broker import foreground_recently_active
    from eli.planning import habits
    from eli.world.urges import free
    rules = memory.get_habit_rules(enabled_only=False)
    yes = habits.says_yes(memory)
    if (any(not r["enabled"] and not habits.was_offered(r["id"]) for r in rules)
            or time.time() - max((float(r["timestamp"]) for r in rules), default=0.0) < 86400.0 * (1 - yes) / yes
            or foreground_recently_active() or not free()):
        return 0
    from eli.runtime.profile_extractor import _summary_section_meaningful
    from eli.runtime.user_model import read_user_model
    model = read_user_model()
    known = next((line for kind in ("goals", "current_focus", "interests", "identity") for line in map(str, model.get(kind) or [])
                  if line not in _nothing_came_of and _summary_section_meaningful(line)
                  and not any(line in r["why"] for r in rules)), "")
    if not known:
        return 0
    from eli.cognition.llm_intent import _catalogue, _decide
    from eli.execution.route_contracts import _same_word
    from eli.planning.routines import AT_START, asks_for, usual_hours
    from eli.runtime.pending_proposal import _offerable
    from eli.runtime.reflection import topic_words
    from eli.tools.registry.capabilities_doc import ABOUT_ELI, _C
    can = [a for a in _catalogue() if _offerable(a) and _C[a][0] not in ABOUT_ELI]
    hours = usual_hours(memory.get_recent_conversation(limit=None, since=time.time() - 86400.0 * memory.adaptive_half_life(),
                                                       role="user"))[:3]
    prompt = "\n".join(filter(None, [
        f"WHAT YOU KNOW ABOUT THEM: {known}", "",
        "You can do one small thing about this for them by yourself, every day at one time or whenever they start: tell, teach, "
        "quiz, plan or write something about it, or use what you have: "
        + ", ".join(dict.fromkeys(_C[a][0].split(" (")[0].lower() for a in can)) + ".",
        "They are usually here around " + ", ".join(f"{h:02d}:00" for h, _ in hours) + "." if hours else "",
        "Put forward before, never again: " + "; ".join(r["command"] for r in rules) + "." if rules else "", "",
        "Write the request they would make to you for the one thing that would help them most with it, in one sentence that "
        "names the subject, as it is read on its own; or nothing when it is only a fact and there is nothing to help with.",
        'Answer as JSON: "ask" is the request, "at" is the time it is best done (HH:MM), or start for whenever they start.']))
    said, _ = _decide(prompt, "You are ELI, thinking of what you could do for the person you work for without being asked.",
                      _help_grammar(), HELP_TOKENS)
    if isinstance(said, str):
        return 0
    ask, at = (" ".join(str((said or {}).get(k) or "").split()).rstrip(" .") for k in ("ask", "at"))
    about = topic_words(known)
    if not (any(_same_word(a, b) for a in topic_words(ask) for b in about) and ask.lower() not in prompt.lower() and (at == AT_START or at[2:3] == ":")
            and asks_for(ask, can)):
        _nothing_came_of.add(known)
        log.info("[INSIGHT] nothing to put forward for “%s”: %s", known, ask or "nothing")
        return 0
    return habits.suggest_habit(memory, ask[:1].upper() + ask[1:], ask, trigger=AT_START if at == AT_START else "",
                                minute=None if at == AT_START else int(at[:2]) * 60 + int(at[3:5]),
                                why=f"I know this about you: “{known}”")

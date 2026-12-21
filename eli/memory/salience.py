"""
How much a memory matters: its importance, from what can be measured about it.

Importance is the chance the memory will be wanted again, kept as the mean of a Beta posterior over
the evidence for it, as a claim's sureness is (eli/memory/policy.claim_confidence). Each piece of
evidence counts at its source's weight (eli/cognition/belief.PROVENANCE_WEIGHT):

  asked to keep    a "remember that…" request, the MEMORY_STORE action, a correction, an onboarding
                   answer (eli/memory/policy.is_explicit): user_explicit
  stated about     a first-person statement about themselves (states_about_user). A fact of a kind
  themselves       ELI's readers read (stated_facts) is user_explicit, counted by its novelty: one
                   less the chance ELI already gave it (a Rescorla–Wagner prediction error). Any
                   other statement is user_passing.
  what became of   the answers it went into, endorsed or corrected (Memory.record_recall_outcome),
  it               folded in by the day's upkeep (Memory.promote_used).

    importance = (1 + evidence for) / (2 + evidence for)       Beta(1, 1)'s mean; nothing stated: 0.5

A later surprise (note_surprise) raises the memory that holds the news by the size of the prediction
error; the memories that held the failed belief are not raised.

    importance_of(text, source, kind, tags, ...)   a new memory's importance, and the evidence for it
    states_about_user(text)                        the user states something about themselves
    said_of_eli(text)                              what the user tells ELI it is or has, in ELI's name
    stated_facts(text)                             the facts ELI's readers read from it
    is_question(text)                              it asks rather than states
    note_surprise(kind, magnitude, ...)            a prediction missed: the memories that hold the news
                                                   matter more, and a thought of it is kept
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

from eli.utils.log import get_logger

log = get_logger(__name__)

GAIN = 0.25                 # the learning rate: the share of the remaining distance to one a full surprise covers


def _weight(provenance: str) -> float:
    from eli.cognition.belief import PROVENANCE_WEIGHT
    return float(PROVENANCE_WEIGHT.get(provenance, PROVENANCE_WEIGHT["unknown"]))


def beta_mean(evidence_for: float, evidence_against: float = 0.0) -> float:
    """The mean of Beta(1 + for, 1 + against): 0.5 with nothing known either way, never 0 or 1."""
    from eli.memory.policy import claim_confidence
    return claim_confidence([max(0.0, float(evidence_for))], [max(0.0, float(evidence_against))])


# What a message states: the words below are English statement grammar, never topics.

# A question to ELI: it ends asking, or opens the way an English question does.
_ASKS = re.compile(r"^(?:what|who|whom|whose|when|where|why|how|which|whether|is|are|was|were|am|do|does|did|"
                   r"can|could|will|would|should|shall|may|might|have|has|had|tell\s+me)\b", re.I)
# Words that only open a sentence ("by the way, I'm…", "oh and my…"): taken off before the speaker is read.
_OPENER = re.compile(r"^(?:(?:by\s+the\s+way|btw|fyi|well|so|also|oh|and|but|anyway|actually|honestly|ok|okay|yeah|"
                     r"yes|no|hey|hi|right|just\s+so\s+you\s+know|for\s+the\s+record)\b[\s,:-]*)+", re.I)
# The user speaking of themselves: the clause's subject is the first person.
_FIRST_PERSON = re.compile(r"^(?:i|i['’]m|im|i['’]ve|i['’]d|i['’]ll|we|we['’]re|we['’]ve|my|our|mine)\b", re.I)
# A clause put to ELI ("I want you to…", "I need you…"): about the exchange, not the user's life.
_TO_ELI = re.compile(r"\b(?:you|your|yours|u)\b", re.I)
# A past negation ("I didn't have time") tells of an episode that did not happen; a standing one ("I don't eat meat") is a fact.
_PAST_NEGATION = re.compile(r"\b(?:didn['’]?t|did\s+not|wasn['’]?t|was\s+not|weren['’]?t|were\s+not|hadn['’]?t|"
                            r"had\s+not|couldn['’]?t|could\s+not)\b", re.I)
# A question inside a statement ("I don't know if…"): what follows is something the user does not know.
_EMBEDDED_QUESTION = re.compile(r"\b(?:what|where|when|why|how|which|who|whom|whose|whether|if)\b", re.I)


def _clauses(text: str) -> List[str]:
    return [c.strip() for c in re.split(r"(?<=[.!?])\s+|\n+|;\s*|,\s+(?=(?:and|but)\s)", str(text or "")) if c.strip()]


def is_question(text: str) -> bool:
    """The text asks rather than states: it ends with a question mark or opens as a question does."""
    t = _OPENER.sub("", str(text or "").strip()).strip()
    return bool(t) and (t.endswith("?") or bool(_ASKS.match(t)))


def _hedged(text: str) -> bool:
    from eli.memory.claims import _HEDGED
    return bool(_HEDGED.search(str(text or "")))


def stated_facts(text: str) -> List[Dict[str, Any]]:
    """The facts about the user the message states, as ELI's two readers read them: the claims reader
    (eli/memory/claims.extract: where they live and work, their pets, what they are doing) and the
    knowledge graph's (eli/memory/knowledge_graph.read_triples: tastes, kinds, possessions, names).
    Each {"relation", "value", "store"}; [] for a question, a hedge or anything about someone else."""
    out: List[Dict[str, Any]] = []
    try:
        from eli.memory import claims as _claims
        out.extend({"relation": c["relation"], "value": c["value"], "store": "claims"}
                   for c in _claims.extract(text) if not c.get("retire"))
    except (ImportError, ValueError, TypeError, KeyError) as failure:
        log.debug("claims reader unavailable: %s", failure)
    try:
        from eli.memory.knowledge_graph import read_triples
        seen = {(f["relation"], str(f["value"]).lower()) for f in out}
        for subject, predicate, obj in read_triples(text, source="user"):
            if str(subject).lower() == "user" and (predicate, str(obj).lower()) not in seen:
                seen.add((predicate, str(obj).lower()))
                out.append({"relation": predicate, "value": obj, "store": "graph"})
    except (ImportError, ValueError, TypeError) as failure:
        log.debug("graph reader unavailable: %s", failure)
    return out


def _states_nothing_known(clause: str) -> bool:
    """A negated clause that tells of what did not happen, or of what the user does not know."""
    from eli.memory.knowledge_graph import _NEGATION
    negated = _NEGATION.search(clause)
    if not negated:
        return False
    return bool(_PAST_NEGATION.search(clause) or _EMBEDDED_QUESTION.search(clause, negated.end()))


def states_about_user(text: str) -> bool:
    """The user states something about themselves: a fact one of ELI's readers reads (stated_facts),
    or a clause whose subject is the first person that is not a question, a hedge or a wish, is not
    put to ELI ("I want you to…"), does not tell of what did not happen or of what they do not know
    ("I didn't have time to…", "I can't remember where…"), and says something of something (two
    content words at least: a statement relates the speaker to what it is about). Questions ("what
    is my dog's name?"), requests ("remind me…") and chit-chat are not."""
    t = str(text or "").strip()
    if not t or is_question(t):
        return False
    if stated_facts(t):
        return True
    from eli.cognition.scoring import tokenize
    for clause in _clauses(t):
        body = _OPENER.sub("", clause).strip()
        if (_FIRST_PERSON.match(body) and not is_question(body) and not _hedged(body)
                and not _TO_ELI.search(body) and not _states_nothing_known(body) and len(tokenize(body)) >= 2):
            return True
    return False


# Said to ELI of ELI: the clause's subject is the second person ("your birthday is…", "you were set up in…"), or ELI
# by name, said of again as kept. What it says ELI is or has runs to the clause's first comma.
_OF_ELI = re.compile(r"^(?:(?:your|eli['’]s)\s+(?P<what>[a-z][\w'’ -]{0,40}?)\s+(?P<be>is|was|are|were)"
                     r"|(?:you|eli)\s+(?P<be2>are|is|were|was)|you['’](?P<re>re))\s+(?P<value>[^,;]+)", re.I)


def said_of_eli(text: str) -> List[str]:
    """What the user tells ELI it is or has, each clause in ELI's name: "your birthday is the 3rd of May 2025" is
    "ELI's birthday is the 3rd of May 2025". Kept only where what is said is a date, a number or a name: "your answer
    is wrong" is what the user thinks of a reply, not what ELI is. A question or a hedge tells nothing. It was never
    kept: a fact was a memory only when the user said it of themselves (states_about_user)."""
    t = str(text or "").strip()
    out: List[str] = []
    for clause in _clauses(t):
        body = _OPENER.sub("", clause).strip()
        m = _OF_ELI.match(body)
        if not m or is_question(body) or _hedged(body):
            continue
        value = m.group("value").strip(" .!")
        if not _names_something(value, shouting=body.isupper()):
            continue
        if m.group("what"):
            be = m.group("be").lower()
            out.append(f"ELI's {m.group('what').strip()} {be} {value}")
        else:
            be = (m.group("be2") or "are").lower()
            out.append(f"ELI {'is' if be in ('are', 'is') else 'was'} {value}")
    return out


def _names_something(value: str, *, shouting: bool) -> bool:
    """A date, a number, or a name (a capitalised word past the first, where the words are not all capitals)."""
    from datetime import datetime
    from eli.cognition.query_planner import _explicit_dates
    if re.search(r"\d", value) or _explicit_dates(value.lower(), datetime.now()):
        return True
    words = value.split()
    return not shouting and any(w[:1].isupper() for w in words[1:] or words) and not value.isupper()


# Novelty: what the statement tells ELI that it did not already hold

def _held_chance(fact: Dict[str, Any], held_claims: List[Dict[str, Any]], graph_holds) -> float:
    """The chance ELI already gave this fact: the sureness of the same value standing as a claim, 1 for a
    relation the graph already holds live, 0 for a fact ELI did not hold (or held otherwise: a change)."""
    if fact.get("store") == "claims":
        from eli.memory.claims import _same
        for c in held_claims:
            if c.get("relation") == fact["relation"] and _same(c.get("value"), fact["value"]):
                return max(0.0, min(1.0, float(c.get("confidence") or 0.0)))
        return 0.0
    try:
        return 1.0 if graph_holds and graph_holds(fact["relation"], fact["value"]) else 0.0
    except (OSError, ValueError, TypeError) as failure:
        log.debug("graph not read for novelty: %s", failure)
        return 0.0


def novelty(text: str, *, held_claims: Optional[List[Dict[str, Any]]] = None, graph_holds=None) -> Optional[float]:
    """How much of what the text states ELI did not already hold, 0..1: one less the chance ELI gave
    its least-known fact (the statement's prediction error). None when its readers read no fact (ELI
    holds nothing of the kind to compare it with)."""
    facts = stated_facts(text)
    if not facts:
        return None
    return max(1.0 - _held_chance(f, list(held_claims or []), graph_holds) for f in facts)


def importance_of(text: str, *, source: str = "user", kind: str = "memory", tags=None, origin: str = "",
                  held_claims: Optional[List[Dict[str, Any]]] = None, graph_holds=None) -> Dict[str, Any]:
    """A new memory's importance from the evidence for it (module docstring): {"importance", "asked",
    "stated", "novelty"}. Only what the user said is evidence of what matters to them; any other
    origin starts at nothing known (0.5) and is moved by what becomes of it."""
    from eli.memory import policy as _policy
    origin = origin or _policy.classify_origin(source, kind, tags, text)
    out: Dict[str, Any] = {"asked": False, "stated": False, "novelty": None}
    evidence = 0.0
    if origin == _policy.ORIGIN_USER:
        asked = _policy.is_explicit(source, tags)
        if asked:
            out["asked"] = True
            evidence += _weight("user_explicit")
        # A fact of a kind ELI's readers read is the user's word (user_explicit); any other statement of theirs is user_passing.
        if asked or states_about_user(text) or said_of_eli(text) or _policy.is_read_from_user(source):
            out["stated"] = True
            new = novelty(text, held_claims=held_claims, graph_holds=graph_holds)
            if new is None and _policy.is_read_from_user(source):
                new = 1.0          # written down by one of ELI's readers: a fact of a kind it reads
            out["novelty"] = new
            evidence += (_weight("user_passing") if new is None else _weight("user_explicit") * new)
    out["importance"] = round(beta_mean(evidence), 4)
    return out


# Surprise

def importance_gain(magnitude: float) -> float:
    """The importance a surprise of this size adds: GAIN times the error, 0..GAIN."""
    return GAIN * max(0.0, min(1.0, float(magnitude or 0.0)))


def note_surprise(kind: str, magnitude: float, *, subjects: Iterable[str], why: str, user_id: str = "",
                  request_id: str = "", now: Optional[float] = None, db_path=None,
                  memory_ids: Iterable[Any] = (), exclude: Iterable[Any] = (), about: str = "") -> Dict[str, Any]:
    """Something did not fit what ELI believed. The memories that hold the news (`memory_ids`: the
    correction, the changed fact) matter more by the surprise, never one in `exclude` (the memories
    the same correction just counted against: a correction does not demote and raise one memory);
    `subjects` are what it was about, for ELI's curiosity and the thought kept in the Anomaly Room,
    under the ref surprise:<request_id>:<kind>[:<about>] so it can be settled: `request_id` is the
    turn it was had in, the turn's own (request_context) when none is given, and the next message
    settles it with that turn's other thoughts (kernel/engine._settle_pending); `about` tells apart
    two of one kind in a turn (two corrected claims). Nothing is looked up by subject: the memories
    that merely name it are not what was learned. {"touched": ids, "gain": the gain}."""
    if not request_id:
        try:
            from eli.kernel.request_context import request_id_var
            request_id = str(request_id_var.get() or "")
        except ImportError:                 # no turn to have it in: kept without a ref
            request_id = ""
    gain = importance_gain(magnitude)
    named = [str(s).strip() for s in (subjects or []) if str(s).strip()]
    left_out = {str(i) for i in (exclude or ())}
    touched: List[int] = sorted({int(i) for i in (memory_ids or ())
                                 if str(i).isdigit() and int(i) > 0 and str(i) not in left_out})
    if gain <= 0.0:
        return {"touched": [], "gain": gain}
    if touched:
        try:
            from eli.memory.memory import get_memory
            mem = get_memory(db_path) if db_path else get_memory()
            if not mem.raise_importance(touched, gain, reason=f"surprise: {kind}"):
                touched = []
        except Exception as failure:  # noqa: BLE001 - the store refusing the raise leaves the thought
            log.debug("importance not raised: %s", failure)
            touched = []
    try:
        # ELI's world hears it: curiosity is the mean size of the sitting's surprises (autonomy_engine).
        from eli.world.world_event_bus import fire_world_event
        fire_world_event("surprise", "salience", str(why or kind)[:200],
                         {"magnitude": max(0.0, min(1.0, float(magnitude or 0.0))), "subjects": named[:3]})
    except (OSError, ValueError, TypeError, ImportError, RuntimeError) as failure:  # noqa: BLE001 - the world is never in the way of the signal
        log.debug("surprise not heard by the world: %s", failure)
    try:
        from eli.cognition.thoughts import record
        record("surprise", f"{str(why or kind).strip()}", why=[f"{kind} did not fit", f"surprise {float(magnitude):.0%}"],
               chance=max(0.0, min(1.0, float(magnitude or 0.0))), decision="raised" if touched else "noted",
               reason=(f"{len(touched)} memor{'y' if len(touched) == 1 else 'ies'} holding it "
                       f"matter {gain:.0%} more") if touched else "kept as something to be curious about",
               subject=", ".join(named[:3]), request_id=request_id, user_id=user_id, now=now, db_path=db_path,
               **({"ref": surprise_ref(request_id, kind, about)} if request_id else {}))
    except (OSError, ValueError, TypeError, ImportError) as failure:  # noqa: BLE001 - the thought store is never in the way of the signal
        log.debug("surprise thought not kept: %s", failure)
    return {"touched": touched, "gain": gain}


def surprise_ref(request_id: str, kind: str = "", about: str = "") -> str:
    """The ref a surprise had in turn `request_id` is kept under (note_surprise): with no kind, the
    prefix of every surprise of that turn; with a kind and no `about`, of every one of that kind."""
    ref = f"surprise:{request_id}:"
    if kind:
        ref += str(kind) + (f":{about}" if about else "")
    return ref


__all__ = ["GAIN", "beta_mean", "importance_gain", "importance_of", "is_question", "note_surprise", "novelty",
           "said_of_eli", "stated_facts", "states_about_user", "surprise_ref"]

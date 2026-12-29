"""Readings: what this user's requests turned out to mean, and what that says of the next one.

Every request leaves one row (learning_replay, event "request"): what was said, what came before it, the action it was
read as and by which reader (a rule, the parser, the model, experience), whether that worked, and what the user made of
it. The right reading of a request is told from what followed: it worked and nobody objected, or it was put right by the
request that came after it (_meant).

experience(said) reads a new request from the ones like it. Each past request speaks for its own right reading, by how
alike the two are (the embedding model's likeness, or shared words without one) and whether the same thing came just
before. How much likeness and context count is not set: it is what would have read this user's own past best, each request
left out in turn (_fit). The same test says how often a reading this sure was right of what no rule read, and read() takes
experience's word for such a sentence when the loaded model is shown to do worse. Otherwise the model reads it, shown how
the like went (alike). So a strong model reads for itself, and a small one is carried by experience as far as it is better.

review(), when ELI is idle and in its reflection, keeps the wording of what the model or a correction got right as a way to
say it, with what may vary left open (eli/runtime/ways.py), when reading the user's past requests by it breaks none that
was right. Such a wording also corrects a rule that reads it as something else.
"""
from __future__ import annotations

import json
import math
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from eli.utils.log import get_logger

log = get_logger(__name__)

REQUEST = "request"
SAID = "what you say"
HALF_ALIKE = 0.5   # on _likeness's scale, where 1 is the same request
RESOLVER = "llm_intent.resolver"
BY_WAY, BY_LIKENESS = "experience.way", "experience.alike"
_DID = ("ok", "started")
_WHOLE_TASKS = frozenset({"MULTI_COMMAND", "EXECUTE_GOAL", "SEQUENCE", "UNKNOWN", "NOOP", ""})
# For each memory and user: "rows" (past), "fit" (_fit), "seen" (what review has weighed), "queued" (a review waits its turn).
_state: Dict[Tuple[str, str], Dict[str, Any]] = {}
_rows_lock = threading.Lock()   # a review reading the rows while a turn adds one held a list without it until ELI was started again
_review_lock = threading.Lock()   # the idle worker and ELI's reflection both review: a wording is counted once


def _of(memory: Any) -> Tuple[Any, str, Dict[str, Any]]:
    """(the memory, whose rows, what is held of them) for the turn's user."""
    from eli.memory.policy import owner_key
    if memory is None:
        from eli.memory.memory import get_memory
        memory = get_memory()
    who = owner_key()
    return memory, who, _state.setdefault((str(getattr(memory, "db_path", "")), who), {})


def read_afresh() -> None:
    """Hold nothing read before: the user had something forgotten (Memory.forget)."""
    _state.clear()


def keep(facts: Dict[str, Any], memory: Any) -> None:
    """The row of a request, once its turn is over (engine._record_turn_audit_row), and a review when ELI is next idle."""
    reading, said = facts.get("reading"), str(facts.get("user_input") or "").strip()
    if not isinstance(reading, dict) or not said or facts.get("autonomous") or facts.get("parent_request_id"):
        return
    ran = [r for r in facts.get("action_results") or [] if isinstance(r, dict)]
    ran = [r for r in ran if r.get("action") == reading["action"]] or ran
    outcomes = [str(r.get("outcome") or "") for r in ran]
    outcome = next((o for o in outcomes if o not in _DID), outcomes[0] if outcomes else "")
    meta = {**{k: reading.get(k) for k in ("args", "via", "model", "way")}, "session": str(facts.get("conversation") or "")}
    made = {"input_text": said, "action": reading["action"], "outcome": outcome, "request_id": str(facts.get("request_id") or "")}
    with _rows_lock:
        row_id = memory.log_learning_event(REQUEST, metadata=meta, **made)
        rows = _of(memory)[2].get("rows")
        if rows is not None:
            row = _row({**made, "id": row_id, "ts": time.time()}, meta, rows)
            rows.append(row)
            row["meant"] = _meant(rows, len(rows) - 1)
    _review_when_idle(memory)


def reacted(request_id: str, right: bool, memory: Any) -> None:
    """The user's next message said the reading, or what came of it, was right or wrong."""
    with _rows_lock:
        memory.settle_learning_event(request_id, 1.0 if right else -1.0)
        rows = _of(memory)[2].get("rows") or []
        for n in [n for n, row in enumerate(rows) if row["request"] == request_id]:
            rows[n]["reward"] = 1.0 if right else -1.0
            rows[n]["meant"] = _meant(rows, n)
    _review_when_idle(memory)


def _review_when_idle(memory: Any) -> None:
    from eli.cognition.inference_broker import when_idle
    state = _of(memory)[2]
    if not state.get("queued"):
        state["queued"] = True
        when_idle(lambda: review(memory))


def _just_before(rows: List[Dict[str, Any]], session: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The last of `rows` when it is of the same conversation (this turn's unless given), None when it is of another."""
    if session is None:
        from eli.kernel.request_context import turn_facts_var
        session = str((turn_facts_var.get() or {}).get("conversation") or "")
    return rows[-1] if rows and rows[-1]["session"] == session else None


def _row(kept: Dict[str, Any], meta: Dict[str, Any], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """A request as it is held, `rows` being those before it."""
    session = str(meta.get("session") or "")
    last = _just_before(rows, session)
    return {"id": kept["id"], "request": kept["request_id"], "at": kept["ts"], "said": kept["input_text"],
            "action": str(kept["action"] or "").upper(), "outcome": kept["outcome"], "reward": kept.get("reward"),
            "vector": kept.get("vector"), "args": meta.get("args") or {}, "via": meta.get("via") or "", "model": meta.get("model") or "",
            "way": meta.get("way"), "session": session, "before": last["action"] if last else ""}


def past(memory: Any = None) -> List[Dict[str, Any]]:
    """This user's requests, oldest first, each with what came just before it and the right reading of it ("meant":
    (action, arguments), or None when nothing shows it)."""
    from eli.cognition.epistemics import DAYS
    memory, who, state = _of(memory)
    with _rows_lock:
        rows: Optional[List[Dict[str, Any]]] = state.get("rows")
        if rows is None:
            rows = []
            for kept in memory.learning_events(REQUEST, user_id=who, since=time.time() - DAYS * 86400.0):
                try:
                    rows.append(_row(kept, json.loads(kept.get("metadata") or "{}"), rows))
                except (TypeError, ValueError):
                    continue
            for n, row in enumerate(rows):
                row["meant"] = _meant(rows, n)
            state["rows"] = rows
        return list(rows)


def _disputed(row: Dict[str, Any]) -> bool:
    return row["reward"] is not None and row["reward"] < 0


def _did(row: Dict[str, Any]) -> bool:
    return row["outcome"] in _DID and not _disputed(row)


def _meant(rows: List[Dict[str, Any]], n: int) -> Optional[Tuple[str, Dict[str, Any]]]:
    """The right reading of request `n`: its own when it was carried out, or answered, and the user did not object; the one that
    put it right when it was asked again (_asked_again); None when nothing shows it."""
    row = rows[n]
    if row["action"] in _WHOLE_TASKS:
        return None
    if _did(row) or (row["reward"] or 0) > 0:
        return row["action"], row["args"]
    again = _asked_again(rows, n)
    if again is not None:
        return again
    return ("CHAT", {}) if row["action"] == "CHAT" and not _disputed(row) else None


def _asked_again(rows: List[Dict[str, Any]], n: int) -> Optional[Tuple[str, Dict[str, Any]]]:
    """The reading that did what request `n` had asked for and not been given: the next thing done in the conversation, with
    nothing answered to the user's liking in between, when what it was done to is named in request `n`, or when the user said
    by it that they had been misread ("no, pause it")."""
    from eli.cognition.correction_patterns import is_answer_correction
    from eli.execution.route_contracts import fits
    row = rows[n]
    for later in rows[n + 1:]:
        if later["session"] != row["session"] or (later["reward"] or 0) > 0 and not _did(later):
            return None
        if not _did(later) or later["action"] == "CHAT" or later["action"] in _WHOLE_TASKS:
            continue
        if later["action"] == row["action"] and later["args"] == row["args"]:
            return None
        meant = {"action": later["action"], "args": later["args"]}
        said = row["said"].lower()
        named = [k for k in _open(later["action"], later["args"]) if str(later["args"][k]).lower() in said]
        if named and fits(row["said"], meant) or not later["args"] and _disputed(row) and is_answer_correction(later["said"]):
            return later["action"], later["args"]
        return None
    return None


def _open(action: str, args: Dict[str, Any]) -> List[str]:
    """The arguments that say what one request is about, which the next like it may say otherwise. One of the choices the
    action itself names ("up, down or mute") is part of what is asked for, not such an argument."""
    from eli.execution.effectors.registry import facets_of
    takes = facets_of(action).get("takes") or {}
    choices = {k: {w.strip(" ,.;").lower() for w in str(v).replace("/", " ").split()} for k, v in takes.items()}
    return [k for k, v in args.items() if isinstance(v, (str, int, float)) and not isinstance(v, bool) and str(v).strip()
            and str(v).strip().lower() not in choices.get(k, set())]


def _words(text: str) -> frozenset:
    import re
    return frozenset(re.findall(r"[^\W_]+", str(text or "").lower()))


def _embedder() -> str:
    """The embedding model in use, "" with none: a vector is only compared with those of the model that made it."""
    from eli.runtime.research_corpus import _made_by
    return _made_by()[0]


def _vector(said: str):
    import numpy as np
    from eli.runtime.research_corpus import _embed
    made = _embed(said)
    return None if made is None else np.asarray(made, dtype="float32")


def _likeness(rows: List[Dict[str, Any]], said: Optional[str] = None):
    """How alike requests are, 1 for the same: every pair of `rows`, or `said` against each. By the embedding model, less what
    all of them have in common; by the words they share, the rarer the more, for a row it has not read."""
    import numpy as np
    bags = [_words(r["said"]) for r in rows]
    asked = _words(said or "")
    seen: Dict[str, int] = {}
    for bag in bags + [asked]:
        for word in bag:
            seen[word] = seen.get(word, 0) + 1
    rare = {w: math.log(1.0 + (len(bags) + 1.0) / n) for w, n in seen.items()}   # even among few requests a word all of them hold counts
    size = [math.sqrt(sum(rare[w] ** 2 for w in bag)) or 1.0 for bag in bags]
    if said is not None:
        whole = math.sqrt(sum(rare[w] ** 2 for w in asked)) or 1.0
        out = np.array([sum(rare[w] ** 2 for w in bag & asked) / (n * whole) for bag, n in zip(bags, size)], dtype="float32")
    else:
        column = {w: n for n, w in enumerate(seen)}
        by_word = np.zeros((len(bags), len(column)), dtype="float32")
        for n, bag in enumerate(bags):
            for word in bag:
                by_word[n, column[word]] = rare[word] / size[n]
        out = by_word @ by_word.T
    name = _embedder()
    mine = _vector(said) if name and said is not None else None
    vectors = [_read_vector(r["vector"], name) for r in rows]
    has = [n for n, v in enumerate(vectors) if v is not None]
    if len(has) > 1 and (said is None or mine is not None):
        block = np.stack([_unit(vectors[n]) for n in has])
        middle = block.mean(axis=0)
        block = _unit(block - middle)
        if said is None:
            out[np.ix_(has, has)] = block @ block.T
        else:
            out[has] = block @ _unit(_unit(mine) - middle)
    return out


def _unit(block):
    import numpy as np
    return block / (np.linalg.norm(block, axis=-1, keepdims=True) + 1e-9)


def _read_vector(blob: Any, name: str):
    import numpy as np
    if not blob or not name:
        return None
    of, _, raw = bytes(blob).partition(b"\0")
    return np.frombuffer(raw, dtype="float32") if of.decode("utf-8", "replace") == name else None


def _shares(likeness, rows: List[Dict[str, Any]], before: List[str], width: float, context: float):
    """For each request (a row of `likeness`), how much each past reading has for it: {action: weight}, by nearness and by
    whether the same thing came just before."""
    import numpy as np
    weight = np.exp((likeness - 1.0) / width)
    same = np.array([[r["before"] == b for r in rows] for b in before], dtype="float32")
    return weight * (1.0 + context * same)


def _chances(shares, actions: List[str], width: float, prior: Dict[str, float]):
    """The chance of each reading for each request: its share of the weight, over what is asked anyway. As much weight as
    one request half as alike counts for the latter, so that with nothing alike the usual is all there is."""
    import numpy as np
    names = sorted(prior)
    at = {a: n for n, a in enumerate(names)}
    base = np.array([prior[a] for a in names], dtype="float32")
    unknown = math.exp((HALF_ALIKE - 1.0) / width)
    out = np.tile(base * unknown, (shares.shape[0], 1))
    for column, action in enumerate(actions):
        out[:, at[action]] += shares[:, column]
    total = shares.sum(axis=1, keepdims=True) + unknown
    return names, np.divide(out, total, out=np.tile(base, (len(out), 1)), where=total > 0)


def _known(rows: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[str], Dict[str, float]]:
    from eli.cognition.epistemics import recency_weight
    known = [r for r in rows if r["meant"]]
    actions = [r["meant"][0] for r in known]
    now = max((r["at"] for r in known), default=0.0)
    usual: Dict[str, float] = {}
    for row, action in zip(known, actions):
        usual[action] = usual.get(action, 0.0) + recency_weight(row["at"], now)
    total = sum(usual.values()) or 1.0
    return known, actions, {a: w / total for a, w in usual.items()}


def _fit(rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """How this user's requests are best read from one another: the likeness and context that give each past request its right
    reading most surely with that request left out, and, for each that no rule read, how sure it was and whether it was
    right. None when there are not two readings to tell apart. Every pair is compared, so of a long past the latest that fit
    in a hundredth of the memory free."""
    import numpy as np
    import psutil
    known, actions, prior = _known(rows)
    most = int(math.sqrt(psutil.virtual_memory().available / 100.0 / 16.0))   # four tables of four-byte numbers
    if len(known) > most:
        known, actions, prior = _known(known[-most:])
    if len(prior) < 2:
        return None
    fit: Dict[str, Any] = {}
    likeness = _likeness(known)
    before, unruled = [r["before"] for r in known], np.array([_no_rule(r) for r in known])
    nearest = np.where(np.eye(len(known), dtype=bool), -1.0, likeness).max(axis=1)
    spread = max(1.0 - float(np.median(nearest)), 1e-2)
    for width in (spread / 4.0, spread / 2.0, spread, spread * 2.0):
        for context in (0.0, 1.0, 3.0):
            shares = _shares(likeness, known, before, width, context)
            np.fill_diagonal(shares, 0.0)
            names, chance = _chances(shares, actions, width, prior)
            of = np.array([names.index(a) for a in actions])
            told = float(np.log(chance[np.arange(len(known)), of] + 1e-9).mean())
            if not fit or told > fit["told"]:
                fit = {"told": told, "width": width, "context": context, "sure": chance.max(axis=1)[unruled],
                       "right": (chance.argmax(axis=1) == of)[unruled]}
    return fit


def by_wording(said: str, memory: Any = None) -> Dict[str, Any]:
    """What `said` means by a wording kept for this user (review), first one kept for after what came before it; {} for none."""
    from eli.cognition.epistemics import shrunk_rate
    rows, (right, n) = past(memory), _record("", memory)
    way = _way_for(said, (_just_before(rows) or {"action": ""})["action"])
    if not way:
        return {}
    args = dict(way["steps"][0])
    mine = [r for r in rows if r["way"] == way["id"]]
    return {"action": args.pop("action"), "args": args if None not in args.values() else None, "way": way["id"],
            "right": shrunk_rate(sum(map(_did, mine)) + 1.0, len(mine) + 1.0, (right + 1.0) / (n + 2.0), 1.0)}


def _after(before: str) -> str:
    return f"{SAID} after {before}"


def _way_for(said: str, before: str) -> Dict[str, Any]:
    """The way kept for `said` when the action `before` came before it, else the one kept for anywhere; {} for neither."""
    from eli.runtime import ways
    return (before and ways.known(_after(before), said)) or ways.known(SAID, said)


def experience(said: str, memory: Any = None) -> Dict[str, Any]:
    """What this user's past says `said` means: {"action", "right": how often a reading this sure was right, "of": (right,
    all) of those, "args": what it is done to, or None when that has to be read from the words, "way": the wording it was
    read by}. {} when nothing says."""
    found = by_wording(said, memory)
    fit = _of(memory)[2].get("fit")
    if found or not fit:
        return found
    rows = past(memory)
    known, actions, prior = _known(rows)
    shares = _shares(_likeness(known, said)[None, :], known, [(_just_before(rows) or {"action": ""})["action"]], fit["width"], fit["context"])
    names, chance = _chances(shares, actions, fit["width"], prior)
    sure, action = float(chance.max()), names[int(chance.argmax())]
    right, n = _as_sure(fit, sure)
    best = max((n for n, a in enumerate(actions) if a == action), key=lambda n: shares[0, n])
    return {"action": action, "args": {} if not known[best]["meant"][1] or action == "CHAT" else None, "way": None, "of": (right, n),
            "right": (right + 1.0) / (n + 2.0)}


def _as_sure(fit: Dict[str, Any], sure: float) -> Tuple[float, float]:
    """(right, all) of the past readings a reading this sure is judged by: those as sure, and as many of the less sure as make
    its rate the firmest, for a surer reading is right at least as often."""
    import numpy as np
    from eli.cognition.epistemics import Z_SIG
    if not len(fit["right"]):
        return 0.0, 0.0
    right = np.cumsum(fit["right"][np.argsort(-fit["sure"])]).astype(float)
    n = np.arange(1.0, len(right) + 1.0)
    rate = (right + 1.0) / (n + 2.0)
    at_least = rate - Z_SIG * np.sqrt(rate * (1.0 - rate) / (n + 3.0))
    first = min(max(int((fit["sure"] >= sure).sum()), 1), len(right)) - 1
    k = first + int(at_least[first:].argmax())
    return float(right[k]), float(n[k])


def read(said: str, by_rule: Optional[Dict[str, Any]] = None, *, model: str = "", memory: Any = None) -> Optional[Dict[str, Any]]:
    """The intent this user's past gives `said`, when it is to be taken. In place of a rule's reading: only by a wording kept
    for something else. With no rule's: by such a wording, or when the model loaded (`model`) is shown to read worse."""
    from eli.cognition.epistemics import compare
    if by_rule is not None:
        found = by_wording(said, memory)
        return intent_of(found, said) if found and found["action"] != str(by_rule.get("action") or "").upper() else None
    found = experience(said, memory)
    if not found or not found["way"] and compare(_record(model, memory), found["of"]) is not True:
        return None
    return intent_of(found, said)


def intent_of(read: Dict[str, Any], said: str) -> Optional[Dict[str, Any]]:
    """The intent experience stands for, None when it cannot be carried out as it is: what it is done to is not known, the
    message does not ask for it, or it is something only the user's own explicit words may start."""
    from eli.cognition.llm_intent import _EXPLICIT_ONLY_ACTIONS, _INTERNAL_ACTIONS, normalize_args
    from eli.execution.route_contracts import fits, has_what_it_needs
    action = str(read.get("action") or "")
    meta = {"matched_by": BY_WAY if read.get("way") else BY_LIKENESS, "way": read.get("way")}
    if action == "CHAT":
        return {"action": "CHAT", "args": {"message": said}, "confidence": read["right"], "meta": meta}
    if not action or read.get("args") is None or action in _EXPLICIT_ONLY_ACTIONS or action in _INTERNAL_ACTIONS:
        return None
    intent = {"action": action, "args": normalize_args(read["args"]), "confidence": read["right"], "meta": meta}
    return intent if fits(said, intent) and has_what_it_needs(said, intent) else None


def _no_rule(row: Dict[str, Any]) -> bool:
    """Whether no rule read the request: the model did, or experience, or it was taken for talk."""
    return row["via"].startswith(("llm_intent.", "fallback.")) or row["via"] == BY_LIKENESS


def _record(model: str, memory: Any = None) -> Tuple[float, float]:
    """(read right, settled) of what no rule read with this model loaded ("" for any), talk as talk too."""
    settled = [r for r in past(memory) if _no_rule(r) and r["via"] != BY_LIKENESS and (not model or r["model"] == model)
               and (r["meant"] or r["outcome"] or _disputed(r))]
    return float(sum(bool(r["meant"]) and r["meant"][0] == r["action"] for r in settled)), float(len(settled))


def alike(said: str, memory: Any = None, *, limit: int = 3) -> str:
    """How the requests most like `said` were to be read, and what came just before it, as lines for the model that reads it."""
    rows = past(memory)
    known = [r for r in rows if r["meant"]]
    if not known:
        return ""
    likeness = _likeness(known, said)
    near: List[Dict[str, Any]] = []
    for n in sorted(range(len(known)), key=lambda n: -float(likeness[n])):
        if len(near) == limit or likeness[n] <= HALF_ALIKE:   # one less alike than that misleads
            break
        if all(_words(r["said"]) != _words(known[n]["said"]) for r in near):
            near.append(known[n])
    line = lambda r: f"- \"{' '.join(r['said'].split())}\": {(r['meant'] or (r['action'],))[0]}"
    out = [line(r) for r in near]
    last = _just_before(rows) if near else None   # alone it misleads a small model
    if last and last["action"] not in _WHOLE_TASKS:
        out.append(f"- just before this, \"{' '.join(last['said'].split())}\": {last['action']}")
    return "\n".join(out)


def review(memory: Any = None) -> int:
    """ELI's reflection on how it read this user: a wording is kept for each reading the model, or a correction, got right
    (_kept_as_way), one the user objected to is dropped, and what is learnt from likeness is worked out again (_fit). How
    many wordings were kept."""
    with _review_lock:
        return _reviewed(memory)


def _reviewed(memory: Any) -> int:
    import numpy as np
    from eli.runtime import ways
    memory, _who, state = _of(memory)
    state["queued"] = False
    state.pop("rows", None)   # read afresh: what a request meant can show only later
    kept, seen, rows = 0, state.setdefault("seen", set()), past(memory)
    weigh = lambda r: (r["id"], r["meant"] and r["meant"][0], _disputed(r))
    new = [r for r in rows if weigh(r) not in seen]
    seen.update(map(weigh, new))
    for row in list(new):
        wrong = row["way"] if row["way"] and (_disputed(row) or row["outcome"] == "failed") else None
        if wrong is None and row["meant"] and (way := _way_for(row["said"], row["before"])):
            wrong = way["id"] if way["steps"][0]["action"] != row["meant"][0] else None
        if wrong is not None:
            ways.stopped_working(wrong, f"\"{row['said'][:80]}\" was not that")
            new = rows   # what taught it may still hold after what came before it
    for row in new:
        by_model = row["via"] == RESOLVER and _did(row) and row["action"] != "CHAT"
        put_right = bool(row["meant"]) and row["meant"][0] not in (row["action"], "CHAT")
        kept += (by_model or put_right) and _kept_as_way(rows, row)
    name = _embedder()
    for row in rows if name else []:
        if _read_vector(row["vector"], name) is None and (made := _vector(row["said"])) is not None:
            row["vector"] = name.encode("utf-8") + b"\0" + np.asarray(made, dtype="float32").tobytes()
            memory.keep_learning_vector(row["id"], row["vector"])
    state["fit"] = _fit(rows)
    return kept


def _kept_as_way(rows: List[Dict[str, Any]], row: Dict[str, Any]) -> bool:
    """Keep the wording of `row` as a way to ask for what it meant, when that reads none of the user's requests, nor any of the
    wordings the actions are known by, as something else. One that would is kept for after what came before it only, when
    that sets the two apart."""
    from eli.execution.effectors.registry import declared_wordings
    from eli.runtime import ways
    action, args = row["meant"]
    if not row["said"] or intent_of({"action": action, "args": args, "right": 1.0}, row["said"]) is None:
        return False
    step = {"args": {"action": action, **args}, "open": _open(action, args)}
    shape = ways.shape_of(row["said"], [step])
    if shape is None:
        return False
    others = [r for r in rows if (r["meant"][0] != action if r["meant"] else _disputed(r) and r["action"] == action)
              and ways.says_it(shape, r["said"])]
    if any(ways.says_it(shape, wording) for name, wording in declared_wordings() if name != action):
        return False
    where = SAID
    if others or ways.retired(SAID, shape):
        if not row["before"] or any(r["before"] == row["before"] for r in others):
            return False
        where = _after(row["before"])
    if ways.known(where, row["said"]) or ways.retired(where, shape):
        return False
    return ways.keep(where, row["said"], [step], [action.replace("_", " ").lower()]) is not None


__all__ = ["alike", "experience", "keep", "past", "reacted", "read", "review"]

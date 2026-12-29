"""Ways: how ELI got something done before, so that it does the like again that way.

A way is the steps that did one thing, and the request it did with what may be said otherwise left open: "reply to … saying …".
It is kept in the lessons table (kind WAY), for one user and one place (`where`: an app's screen, or a task of ELI's own).
A request of the same shape takes the same steps, with its own words in the open places, and needs no model to choose them.

A way is used while it works. The first time a step of it cannot be taken it is retired, and what then does the thing is
kept in its place. One not used for as long as any lesson lives (lessons.DEFAULT_TTL_DAYS) expires.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from eli.utils.log import get_logger

log = get_logger(__name__)

WAY = "WAY"
_OPEN = "…"


def _plain(text: Any) -> str:
    return " ".join(str(text or "").split()).strip(" .!?")


def _says_something(text: str) -> bool:
    from eli.execution.route_contracts import _GRAMMAR
    return any(w not in _GRAMMAR for w in re.findall(r"[^\W_]+", text.lower()))


def _said_in(request: str, value: str) -> Optional[Tuple[int, int]]:
    """Where in the request the longest run of its words stands that is also in `value`; None when only small words are.
    The word the request starts with says what to do, so it is never one."""
    words = [(m.start(), m.end()) for m in re.finditer(r"[^\s,;:\"“”]+", request)][1:]
    for size in range(len(words), 0, -1):
        for first in range(len(words) - size + 1):
            at, end = words[first][0], words[first + size - 1][1]
            said = request[at:end].rstrip(".!?'’")
            if _says_something(said) and re.search(rf"(?<!\w){re.escape(said)}(?!\w)", value, re.I):
                return at, at + len(said)
    return None


def _opened(request: str, steps: List[Dict[str, Any]]) -> Optional[Tuple[List[Any], List[Dict[str, Any]]]]:
    """(the request as its fixed words and the numbers of its open places, the steps with those numbers in them). Each step
    is {"args", "open": the arguments that say what this one request is about, "part": whether the request may name only a
    part of one ("Dana" of "Dana: Lunch"), "or_as_it_is": one it names all of or nothing of stays as it is}. An open
    argument that is not in the request's words is None: it has to be worked out each time. None when nothing fixed is
    left to know the request by."""
    places: List[Tuple[int, int]] = []
    found: List[Dict[str, Any]] = []
    for step in steps:
        args = dict(step["args"])
        for key in step.get("open") or []:
            value = _plain(args.get(key))
            whole = re.search(re.escape(value), request, re.I) if value else None
            place = whole.span() if whole and whole.start() else _said_in(request, value) if step.get("part") else None
            if place and place not in places and any(place[0] <= b and a <= place[1] for a, b in places):
                place = None
            if step.get("or_as_it_is") and (not place or place[1] - place[0] == len(value)):
                continue
            if place and place not in places:
                places.append(place)
            args[key] = {"place": place} if place else None
        found.append(args)
    places.sort()
    shape: List[Any] = []
    at = 0
    for n, (start, end) in enumerate(places):
        shape += [request[at:start], n]
        at = end
    shape.append(request[at:])
    if not _says_something(" ".join(p for p in shape if isinstance(p, str))):
        return None
    for args in found:
        for key, value in args.items():
            if isinstance(value, dict) and value.get("place"):
                args[key] = {"place": places.index(value["place"])}
    return shape, found


def _filled(shape: List[Any], request: str) -> Optional[List[str]]:
    """What the request says in each open place of the shape, None when it is not of that shape."""
    same = re.fullmatch("".join("(.+?)" if isinstance(p, int) else re.escape(p) for p in shape), request, re.I)
    return list(same.groups()) if same else None


def _rows(where: str, conn, now: float) -> List[Tuple[int, str, Dict[str, Any]]]:
    from eli.runtime.action_outcomes import _current_owner
    return [(int(r[0]), str(r[1]), json.loads(r[2])) for r in conn.execute(
        "SELECT id, trigger_text, lever_args FROM lessons WHERE kind = ? AND unit = ? AND scope = ? AND status = 'active' "
        "AND expires_at > ? ORDER BY last_checked DESC, id DESC", (WAY, where, json.dumps([_current_owner()]), now))]


def shape_of(request: str, steps: List[Dict[str, Any]]) -> Optional[List[Any]]:
    """The shape a request would be kept under: its fixed words, and numbers where it is left open (_opened)."""
    opened = _opened(_plain(request), steps)
    return opened[0] if opened else None


def says_it(shape: List[Any], request: str) -> bool:
    """Whether a request is of that shape."""
    return _filled(shape, _plain(request)) is not None


def _in_words(shape: List[Any]) -> str:
    return "".join(_OPEN if isinstance(p, int) else p for p in shape)


def _key(where: str, said: str) -> Tuple[str, str]:
    """(the lesson's key, whose it is) for a way of the turn's user."""
    from eli.runtime import lessons
    from eli.runtime.action_outcomes import _current_owner
    owner = json.dumps([_current_owner()])
    return lessons._key(f"{WAY} {where} {owner}", said), owner


def retired(where: str, shape: List[Any]) -> bool:
    """Whether a way of that shape was kept and stopped working."""
    from eli.runtime import lessons
    conn = lessons._connect()
    try:
        row = conn.execute("SELECT status FROM lessons WHERE lesson_key = ?", (_key(where, _in_words(shape))[0],)).fetchone()
    finally:
        conn.close()
    return bool(row) and row[0] == "retired"


def keep(where: str, request: str, steps: List[Dict[str, Any]], in_words: List[str], *, now: Optional[float] = None) -> Optional[int]:
    """Keep the steps that did `request` in `where` (_opened), in the place of any other way to do the like there."""
    from eli.runtime import lessons
    request, now = _plain(request), time.time() if now is None else now
    opened = _opened(request, steps) if request and steps else None
    if opened is None:
        return None
    shape, found = opened
    said = _in_words(shape)
    key, owner = _key(where, said)
    conn = lessons._connect()
    try:
        conn.execute(
            "INSERT INTO lessons (lesson_key, applies_to, trigger_text, evidence, proposed_change, created_at, expires_at, scope, "
            "kind, unit, lever_args, checks, helped, last_checked) VALUES (?,?,?,?,?,?,?,?,?,?,?,1,1,?) "
            "ON CONFLICT(lesson_key) DO UPDATE SET proposed_change = excluded.proposed_change, lever_args = excluded.lever_args, "
            "expires_at = excluded.expires_at, last_checked = excluded.last_checked, status = 'active', retired_reason = NULL, "
            "checks = checks + 1, helped = helped + 1",
            (key, f"{WAY} {where}".upper(), said, "[]",
             f"\"{said}\" is done by: {'; '.join(in_words)}.", now, now + lessons.DEFAULT_TTL_DAYS * 86400.0, owner, WAY, where,
             json.dumps({"shape": shape, "steps": found}, ensure_ascii=False), now))
        conn.commit()
        return int(conn.execute("SELECT id FROM lessons WHERE lesson_key = ?", (key,)).fetchone()[0])
    finally:
        conn.close()


def known(where: str, request: str, *, now: Optional[float] = None) -> Dict[str, Any]:
    """The way ELI does `request` in `where`: {"id", "steps": the arguments of each step, those to be worked out None}; {} when
    it knows none. Of several, the one that has the most of the request's own words fixed."""
    from eli.runtime import lessons
    if not lessons.showing():
        return {}
    request, now = _plain(request), time.time() if now is None else now
    conn = lessons._connect()
    try:
        fits = [(sum(len(p) for p in way["shape"] if isinstance(p, str)), lid, way["steps"], said) for lid, _, way in _rows(where, conn, now)
                if (said := _filled(way["shape"], request)) is not None]
    finally:
        conn.close()
    if not fits:
        return {}
    _, lid, steps, said = max(fits, key=lambda f: f[0])
    return {"id": lid, "steps": [{k: said[v["place"]] if isinstance(v, dict) and "place" in v else v for k, v in args.items()} for args in steps]}


def stopped_working(way_id: int, why: str, *, now: Optional[float] = None) -> None:
    """Retire a way in use: a step of it could not be taken, or it was not what was asked."""
    from eli.runtime import lessons
    conn = lessons._connect()
    try:
        conn.execute("UPDATE lessons SET checks = checks + 1, harmed = harmed + 1, last_checked = ?, status = 'retired', "
                     "retired_reason = ? WHERE id = ? AND status = 'active'",
                     (time.time() if now is None else now, f"it stopped working: {why}", int(way_id)))
        conn.commit()
    finally:
        conn.close()


def alike(where: str, request: str, *, limit: int = 3, now: Optional[float] = None) -> str:
    """How things that share words with `request` were done in `where`, as lines for the model that chooses the steps; ""
    when none were."""
    from eli.cognition.scoring import term_overlap
    from eli.runtime import lessons
    if not lessons.showing():
        return ""
    conn = lessons._connect()
    try:
        done = {lid: said for lid, said, _ in _rows(where, conn, time.time() if now is None else now)}
        words = {r[0]: r[1] for r in conn.execute(
            f"SELECT id, proposed_change FROM lessons WHERE id IN ({','.join('?' * len(done))})", list(done))} if done else {}
    finally:
        conn.close()
    ranked = sorted(((term_overlap(request, said), lid) for lid, said in done.items()), reverse=True)
    return "\n".join(f"- {words[lid]}" for share, lid in ranked[:limit] if share > 0)

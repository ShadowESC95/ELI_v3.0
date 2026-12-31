"""Accessibility-tree UI reading and targeting (Linux / AT-SPI): what a window holds (outline), a widget by its name
(find, invoke) and a field written into (write).

OCR (`screen_locator`) cannot tell a button named "Save" from the word in a changelog, see a disabled
control or an icon-only toolbar, or confirm a click did anything; AT-SPI exposes the real widget tree
(role, name, bounds, state, actions). `screen_locator` tries this first and falls back to OCR, as
coverage is uneven (Electron often needs `--force-renderer-accessibility`, some Qt apps expose almost
nothing). Every entry point degrades to an empty result rather than raising.

Returns the same Box shape `screen_locator` produces (`text/x/y/w/h/cx/cy` plus extras).
"""
from __future__ import annotations

import difflib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from eli.utils.log import get_logger

log = get_logger(__name__)

Box = Dict[str, Any]

ACTIONABLE_ROLES = {
    "push button", "button", "toggle button", "check box", "radio button",
    "menu item", "check menu item", "radio menu item", "menu", "list item",
    "tab", "page tab", "link", "combo box", "entry", "text", "spin button",
    "slider", "tree item", "table cell", "icon",
}

_MAX_NODES = 4000
_MAX_DEPTH = 24

_UNAVAILABLE_REASON = ""


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


_SYSTEM_PYTHON = "/usr/bin/python3"
_INPROC_ENV = "ELI_UI_TREE_INPROC"
_HELPER = r"""
import json, os, sys
sys.path.insert(0, os.environ["ELI_UI_ROOT"])
from eli.perception import ui_tree as u
a = json.loads(sys.argv[1])
if a["op"] == "probe":
    r = {"available": u.available(), "reason": u.unavailable_reason()}
elif a["op"] == "find":
    r = u.public_matches(u.find(a["query"], actionable_only=a["actionable_only"], max_matches=a["max_matches"], min_score=a["min_score"],
                                not_of=a.get("not_of")))
elif a["op"] in ("outline", "write"):
    r = getattr(u, a.pop("op"))(**a)
else:
    boxes = u.find(a["text"], actionable_only=False, max_matches=20, min_score=0.5, not_of=a.get("not_of"))
    want = (a.get("cx"), a.get("cy"))
    boxes = [b for b in boxes if b.get("role") == a.get("role")] or boxes
    boxes.sort(key=lambda b: abs(b.get("cx", 0) - (want[0] or 0)) + abs(b.get("cy", 0) - (want[1] or 0)))
    r = u.invoke(boxes[0]) if boxes else {"ok": False, "error": "the widget is no longer there"}
print("" + json.dumps(r))
"""
_system_probe: Optional[bool] = None


def _no_accessibility_bus() -> str:
    """Why AT-SPI cannot be reached in this session, or "" when it can. Asked before anything touches the
    accessibility bus: with no graphical session or session bus, Atspi.init() aborts the whole process
    (SIGABRT in _atspi_bus)."""
    from eli.utils.platform_compat import freedesktop
    if not freedesktop():
        return "AT-SPI is the freedesktop accessibility bus, which this desktop has not"
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return "no graphical session here (DISPLAY and WAYLAND_DISPLAY are unset)"
    address = os.environ.get("AT_SPI_BUS_ADDRESS") or os.environ.get("DBUS_SESSION_BUS_ADDRESS")
    if not address and os.environ.get("XDG_RUNTIME_DIR"):
        address = "unix:path=" + os.path.join(os.environ["XDG_RUNTIME_DIR"], "bus")
    if not address:
        return "no session bus in this session"
    paths = [kv[len("path="):] for kv in re.split(r"[;,:]", address) if kv.startswith("path=")]
    if paths and not any(os.path.exists(p) for p in paths):
        return f"the session bus is not running ({address})"
    return ""


def _via_system_python(payload: Dict[str, Any], timeout: float = 20.0) -> Any:
    if os.environ.get(_INPROC_ENV) or not os.path.exists(_SYSTEM_PYTHON) or _no_accessibility_bus():
        return None
    env = dict(os.environ, **{_INPROC_ENV: "1", "ELI_UI_ROOT": str(Path(__file__).resolve().parents[2])})
    try:
        proc = subprocess.run([_SYSTEM_PYTHON, "-c", _HELPER, json.dumps(payload)], env=env, capture_output=True,
                              text=True, timeout=timeout)
        marker = proc.stdout.rfind("\x1e")
        return json.loads(proc.stdout[marker + 1:]) if marker >= 0 else None
    except Exception:
        log.debug("ui_tree: system-python helper failed", exc_info=True)
        return None


def _system_available() -> bool:
    global _system_probe
    if _system_probe is None:
        res = _via_system_python({"op": "probe"})
        _system_probe = bool(isinstance(res, dict) and res.get("available"))
    return _system_probe


def available() -> bool:
    """True when the AT-SPI stack can actually be used on this machine."""
    return _atspi() is not None or _system_available()


def unavailable_reason() -> str:
    """Why the backend is unusable, or "" when it is fine (tells "not installed" from "installed but
    broken"). When this Python cannot load the bindings but the system's can, it is usable."""
    if _atspi() is not None or _system_available():
        return ""
    return _UNAVAILABLE_REASON


_SYSTEM_GI_NOTE = ""


def _system_gi_bases() -> tuple:
    ver = f"{sys.version_info.major}.{sys.version_info.minor}"
    return ("/usr/lib/python3/dist-packages",
            f"/usr/lib/python{ver}/site-packages",
            f"/usr/lib64/python{ver}/site-packages")


def _system_gi_path() -> Optional[str]:
    """Where the distro keeps a PyGObject this Python can load, when the venv has no copy (PyGObject
    cannot be pip-installed without gobject-introspection headers). Only a folder whose compiled gi/_gi
    part is built for this interpreter is used. A frozen build never takes it; the system-Python helper
    serves it instead."""
    global _SYSTEM_GI_NOTE
    from importlib.machinery import EXTENSION_SUFFIXES
    from pathlib import Path as _P
    from eli.core.paths import is_frozen
    _SYSTEM_GI_NOTE = ""
    if is_frozen():
        return None
    for base in _system_gi_bases():
        gi_dir = _P(base) / "gi"
        if not gi_dir.is_dir():
            continue
        if any((gi_dir / f"_gi{suffix}").is_file() for suffix in EXTENSION_SUFFIXES):
            return base
        built = sorted({f"{m.group(1)}.{m.group(2)}" for f in gi_dir.glob("_gi.*")
                        for m in [re.match(r"_gi\.cpython-(\d)(\d+)", f.name)] if m})
        if built:
            _SYSTEM_GI_NOTE = (f"the system's PyGObject in {base} is built for Python {', '.join(built)}, "
                               f"not {sys.version_info.major}.{sys.version_info.minor}")
    return None


def _atspi():
    """Import Atspi, or return None with the reason recorded. Never raises."""
    global _UNAVAILABLE_REASON
    _no_bus = _no_accessibility_bus()
    if _no_bus:
        _UNAVAILABLE_REASON = _no_bus
        return None
    try:
        if importlib.util.find_spec("gi") is None:
            extra = _system_gi_path()
            if extra and extra not in sys.path:
                sys.path.append(extra)
                log.debug("ui_tree: added system PyGObject path %s", extra)
        import gi
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi  # type: ignore
        Atspi.init()
        _UNAVAILABLE_REASON = ""
        return Atspi
    except Exception as exc:
        why = f"{type(exc).__name__}: {exc}" + (f" ({_SYSTEM_GI_NOTE})" if _SYSTEM_GI_NOTE else "")
        if why != _UNAVAILABLE_REASON:
            _UNAVAILABLE_REASON = why
            log.debug("ui_tree: other programs' windows are read through the computer's own Python" if _system_available()
                      else f"ui_tree: other programs' windows cannot be read here ({why})")
        return None


_NAMED_SO = 0.80


def _score(query: str, name: str) -> float:
    """Same scoring philosophy as screen_locator: exact > prefix > fuzzy."""
    q, n = _norm(query), _norm(name)
    if not q or not n:
        return 0.0
    if q == n:
        return 1.0
    if n.startswith(q) or q in n.split():
        return 0.92
    if q in n:
        return _NAMED_SO
    return difflib.SequenceMatcher(None, q, n).ratio()


def _node_box(node, score: float, query: str) -> Optional[Box]:
    """Build a Box from an accessible, or None when it has no usable geometry."""
    try:
        comp = node.get_component_iface()
        if comp is None:
            return None
        ext = comp.get_extents(0)
        x, y, w, h = int(ext.x), int(ext.y), int(ext.width), int(ext.height)
    except Exception:
        return None
    if w <= 0 or h <= 0 or x < 0 or y < 0:
        return None
    try:
        role = node.get_role_name() or ""
    except Exception:
        return None
    enabled = _holds(node, "ENABLED")
    return {
        "text": _called(node),
        "x": x, "y": y, "w": w, "h": h,
        "cx": x + w // 2, "cy": y + h // 2,
        "score": round(float(score), 4),
        "role": role,
        "enabled": enabled,
        "checked": True if _holds(node, "CHECKED") else None,
        "states": {"enabled": enabled, "showing": _holds(node, "SHOWING")},
        "source": "atspi",
        "query": query,
        "_node": node,
    }


def _walk(node, query: str, out: List[Box], seen: List[int], depth: int = 0, in_front: bool = False) -> None:
    """Depth-first walk, bounded. Never raises — a broken app must not kill the search."""
    if depth > _MAX_DEPTH or seen[0] >= _MAX_NODES:
        return
    seen[0] += 1
    in_front = in_front or (depth == 1 and _holds(node, "ACTIVE"))
    name = _called(node)
    if name:
        s = _score(query, name)
        if s >= 0.5:
            box = _node_box(node, s, query)
            if box is not None:
                out.append(dict(box, in_front=in_front))
    for child in _children(node):
        _walk(child, query, out, seen, depth + 1, in_front)


def find(query: str, *, actionable_only: bool = True, max_matches: int = 8,
         min_score: float = 0.5, not_of: Optional[int] = None) -> List[Box]:
    """Accessible widgets whose name matches `query`, best first. `actionable_only` keeps the result
    to things a click means something for (a label reading "Save" is not the Save button). One named so in the window in
    front comes before one in a window behind it. The widgets of the program `not_of` (ELI's own, by default) are never
    one: the words asked to be clicked are in its chat."""
    not_of = os.getpid() if not_of is None else int(not_of)
    atspi = _atspi()
    if atspi is None:
        if not _system_available():
            return []
        res = _via_system_python({"op": "find", "query": query, "actionable_only": actionable_only,
                                  "max_matches": max_matches, "min_score": min_score, "not_of": not_of})
        return [dict(b, _via="system-python") for b in res] if isinstance(res, list) else []
    q = _norm(query)
    if not q:
        return []
    found: List[Box] = []
    seen = [0]
    try:
        for app in _children(atspi.get_desktop(0)):
            try:
                own = app.get_process_id() == not_of
            except Exception:
                continue
            if not own:
                _walk(app, query, found, seen)
    except Exception as exc:
        log.debug("ui_tree: desktop walk failed — %s", exc, exc_info=True)
        return []
    if actionable_only:
        found = [b for b in found if str(b.get("role") or "").lower() in ACTIONABLE_ROLES]
    found.sort(key=lambda b: (not (b.get("in_front") and float(b.get("score") or 0) >= _NAMED_SO),
                              -float(b.get("score") or 0),
                              not bool(b.get("enabled")),
                              int(b.get("w") or 0) * int(b.get("h") or 0)))
    return [b for b in found if float(b.get("score") or 0) >= min_score][:max_matches]


def places_are_on_the_screen() -> bool:
    """Whether the places a widget gives are places on the screen. Under Wayland a program is not told where its window
    is, so they are places in the window, and a click there would be a click on something else."""
    return not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland")


def invoke(box: Box) -> Dict[str, Any]:
    """Activate a widget through its OWN action, not a synthetic click at a point: `do_action`
    targets the widget itself and says whether it ran. One with no action of its own (a row of a list) is given the
    cursor ("focused"), so that a key can act on it."""
    node = box.get("_node") if isinstance(box, dict) else None
    if node is None and isinstance(box, dict) and box.get("_via") == "system-python":
        res = _via_system_python({"op": "invoke", "not_of": os.getpid(), "text": box.get("text"), "role": box.get("role"),
                                  "cx": box.get("cx"), "cy": box.get("cy")})
        return res if isinstance(res, dict) else {"ok": False, "error": "the accessibility helper did not answer"}
    if node is None:
        return {"ok": False, "error": "no accessible node on this match"}
    try:
        action = node.get_action_iface()
        if action is None:
            from gi.repository import Atspi  # type: ignore
            row, held = node.get_index_in_parent(), node.get_parent()
            if held is not None and held.get_selection_iface() is not None and row >= 0:
                Atspi.Selection.select_child(held, row)
            focused = node.get_component_iface() is not None and bool(Atspi.Component.grab_focus(node))
            return {"ok": False, "focused": focused, "error": "widget exposes no actions"}
        n = action.get_n_actions()
        for idx in range(n):
            try:
                nm = (action.get_action_name(idx) or "").lower()
            except Exception:
                nm = ""
            if nm in ("click", "press", "activate", "jump", "open"):
                ok = bool(action.do_action(idx))
                return {"ok": ok, "action_used": nm,
                        "error": "" if ok else f"do_action('{nm}') returned false"}
        if n > 0:
            ok = bool(action.do_action(0))
            return {"ok": ok, "action_used": action.get_action_name(0) or "0",
                    "error": "" if ok else "do_action(0) returned false"}
        return {"ok": False, "error": "widget advertises zero actions"}
    except Exception as exc:
        log.debug("ui_tree: invoke failed — %s", exc, exc_info=True)
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _holds(node, *states: str) -> bool:
    """Whether the widget is in all these states ("ACTIVE", "SHOWING", "EDITABLE", ...)."""
    try:
        from gi.repository import Atspi  # type: ignore
        held = node.get_state_set()
        return all(held.contains(getattr(Atspi.StateType, s)) for s in states)
    except Exception:
        return False


def _children(node) -> list:
    out = []
    try:
        for i in range(min(node.get_child_count(), 512)):
            child = node.get_child_at_index(i)
            if child is not None:
                out.append(child)
    except Exception:
        log.debug("ui_tree: a widget's parts could not be read", exc_info=True)
    return out


def _text_in(node) -> str:
    """The words a widget holds, "" where it holds none of its own (U+FFFC stands for a widget inside it)."""
    try:
        from gi.repository import Atspi  # type: ignore
        if node.get_text_iface() is None:
            return ""
        return " ".join(str(Atspi.Text.get_text(node, 0, Atspi.Text.get_character_count(node)) or "").replace("\ufffc", " ").split())
    except Exception:
        return ""


def _called(node) -> str:
    """A widget's name, else that of the label beside it, else what it says to write in it."""
    try:
        from gi.repository import Atspi  # type: ignore
        name = str(node.get_name() or "").strip()
        if name:
            return name
        for relation in node.get_relation_set() or []:
            if relation.get_relation_type() == Atspi.RelationType.LABELLED_BY:
                return str(relation.get_target(0).get_name() or "").strip()
        return str((node.get_attributes() or {}).get("placeholder-text") or node.get_description() or "").strip()
    except Exception:
        return ""


def _windows(atspi, not_of: int) -> List[Dict[str, Any]]:
    """The windows on the screen, those of the program `not_of` left out: the one in front first, then the newest."""
    out: List[Dict[str, Any]] = []
    for app in reversed(_children(atspi.get_desktop(0))):
        try:
            if app.get_process_id() == not_of:
                continue
            named = str(app.get_name() or "")
        except Exception:
            continue
        out += [{"app": named, "title": str(w.get_name() or ""), "in_front": _holds(w, "ACTIVE"), "_node": w}
                for w in reversed(_children(app)) if _holds(w, "SHOWING")]
    return sorted(out, key=lambda w: not w["in_front"])


def _the_window(atspi, app: str, not_of: int) -> tuple:
    """(the window meant, every window): one of `app` when it is named and has one, else the one in front."""
    every = _windows(atspi, not_of)
    named = [w for w in every if app and max(_score(app, w["app"]), _score(app, w["title"])) >= _NAMED_SO]
    return next(iter(named or every), None), every


def outline(app: str = "", not_of: Optional[int] = None) -> Dict[str, Any]:
    """What the window in front (or `app`'s) holds, read from the widgets themselves: {"app", "window", "others" (the
    titles of the other windows), "widgets": [{"role", "name", "text", "can": what may be done with it, "on"}]}, {} when
    no window says anything. What a password field holds is never read. ELI's own window is not one."""
    not_of = os.getpid() if not_of is None else int(not_of)
    atspi = _atspi()
    if atspi is None:
        res = _via_system_python({"op": "outline", "app": app, "not_of": not_of}) if _system_available() else None
        return res if isinstance(res, dict) else {}
    window, every = _the_window(atspi, app, not_of)
    if window is None:
        return {}
    widgets: List[Dict[str, Any]] = []
    seen = [0]

    def read(node, inside: str, depth: int) -> None:
        if depth > _MAX_DEPTH or seen[0] >= _MAX_NODES or not _holds(node, "SHOWING"):
            return
        seen[0] += 1
        try:
            role = str(node.get_role_name() or "")
        except Exception:
            return
        name, writable = _called(node), _holds(node, "EDITABLE")
        text = "" if "password" in role else _text_in(node)
        acts = role.lower() in ACTIONABLE_ROLES
        if writable or (acts and name) or (text and text != inside) or (name and name != inside and not _children(node)):
            widgets.append({"role": role, "name": name, "text": "" if text == name else text,
                            "can": "write" if writable else "click" if acts and _holds(node, "SENSITIVE") else "",
                            "off": acts and not _holds(node, "SENSITIVE"),
                            "on": _holds(node, "CHECKED") or _holds(node, "SELECTED"), "focus": _holds(node, "FOCUSED")})
        for child in _children(node):
            read(child, name or inside, depth + 1)
    for part in _children(window["_node"]):
        read(part, "", 1)
    return {"app": window["app"], "window": window["title"], "widgets": widgets,
            "others": [w["title"] or w["app"] for w in every if w is not window]}


def in_words(seen: Dict[str, Any]) -> str:
    """An outline as lines: 'push button "Send"', 'text "Subject": Re: Lunch (can be written in, has the cursor)'."""
    if not seen:
        return ""
    lines = [f"WINDOW: {seen.get('window') or '(no title)'}" + (f" ({seen['app']})" if seen.get("app") else "")]
    for w in seen.get("widgets") or []:
        marks = [m for m, held in (("can be written in", w["can"] == "write"), ("has the cursor", w["focus"] and w["can"] == "write"),
                                   ("on", w["on"]), ("cannot be clicked now", w["off"])) if held]
        lines.append(w["role"] + (f' "{w["name"]}"' if w["name"] else "") + (f": {w['text']}" if w["text"] else "")
                     + (f" ({', '.join(marks)})" if marks else ""))
    if seen.get("others"):
        lines.append("OTHER WINDOWS: " + "; ".join(seen["others"]))
    return "\n".join(lines)


def write(target: str, text: str, app: str = "", not_of: Optional[int] = None) -> Dict[str, Any]:
    """Write `text` into the field named `target` of the window in front (or `app`'s), with no name the one with the
    cursor or the only one there is, at its cursor, and read it back: {"ok", "field", "error"}. A field that takes no
    text this way is given the cursor instead ("focused"), to be typed into."""
    not_of = os.getpid() if not_of is None else int(not_of)
    atspi = _atspi()
    if atspi is None:
        res = _via_system_python({"op": "write", "target": target, "text": text, "app": app, "not_of": not_of}) if _system_available() else None
        return res if isinstance(res, dict) else {"ok": False, "error": "this window's fields cannot be reached"}
    window, _ = _the_window(atspi, app, not_of)
    fields: List[Any] = []
    seen = [0]

    def look(node, depth: int) -> None:
        if depth > _MAX_DEPTH or seen[0] >= _MAX_NODES or not _holds(node, "SHOWING"):
            return
        seen[0] += 1
        if _holds(node, "EDITABLE"):
            fields.append(node)
        for child in _children(node):
            look(child, depth + 1)
    if window is not None:
        look(window["_node"], 0)
    named = sorted((f for f in fields if target and _score(target, _called(f)) >= _NAMED_SO), key=lambda f: -_score(target, _called(f)))
    field = next(iter(named or [f for f in fields if _holds(f, "FOCUSED")] or (fields if len(fields) == 1 else [])), None)
    if field is None or (target and not named and len(fields) != 1):
        have = ", ".join(filter(None, map(_called, fields)))
        return {"ok": False, "error": f"no field called {target!r} here" + (f": there are {have}" if have else "")}
    out = {"ok": False, "field": _called(field), "error": "", "focused": False}
    try:
        out["focused"] = bool(field.get_component_iface() is not None and atspi.Component.grab_focus(field))
        if field.get_editable_text_iface() is not None:
            at = max(0, atspi.Text.get_caret_offset(field))
            atspi.EditableText.insert_text(field, at, text, len(text.encode("utf-8")))
            out["ok"] = " ".join(text.split()) in _text_in(field)
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
    if not out["ok"]:
        out["error"] = out["error"] or "it did not take the text"
    return out


def describe(box: Box) -> str:
    """One-line human description — used when reporting what was clicked."""
    if not isinstance(box, dict):
        return ""
    role = box.get("role") or "widget"
    name = box.get("text") or "(unnamed)"
    state = "" if box.get("enabled", True) else " [disabled]"
    return f"{role} '{name}'{state} at ({box.get('cx')},{box.get('cy')})"


def public_matches(boxes: List[Box]) -> List[Box]:
    """Strip the live accessible handles so a result can be serialised/logged."""
    return [{k: v for k, v in b.items() if k != "_node"} for b in (boxes or [])]

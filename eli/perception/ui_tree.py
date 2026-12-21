"""Accessibility-tree UI targeting (Linux / AT-SPI).

OCR (`screen_locator`) cannot tell a button named "Save" from the word in a changelog, see a disabled
control or an icon-only toolbar, or confirm a click did anything; AT-SPI exposes the real widget tree
(role, name, bounds, state, actions). `screen_locator` tries this first and falls back to OCR, as
coverage is uneven (Electron often needs `--force-renderer-accessibility`, some Qt apps expose almost
nothing). Every entry point degrades to an empty result rather than raising.

Returns the same Box shape `screen_locator` produces (`text/x/y/w/h/cx/cy` plus extras).
"""
from __future__ import annotations

import difflib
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

# Roles worth treating as "actionable" for a click; deliberately narrow (a label or a panel matched by name is the wrong target).
ACTIONABLE_ROLES = {
    "push button", "button", "toggle button", "check box", "radio button",
    "menu item", "check menu item", "radio menu item", "menu", "list item",
    "tab", "page tab", "link", "combo box", "entry", "text", "spin button",
    "slider", "tree item", "table cell", "icon",
}

# Hard cap on tree walking: a browser exposes every DOM node, and this runs on a user-facing "click X" path.
_MAX_NODES = 4000
_MAX_DEPTH = 24

_UNAVAILABLE_REASON = ""


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


# A bundled Python (the AppImage) cannot load the distro's PyGObject (`_gi` is built for the system interpreter): the system interpreter runs this file and returns JSON.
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
    import sys
    if not sys.platform.startswith("linux"):
        return "AT-SPI is the Linux accessibility bus"
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return "no graphical session here (DISPLAY and WAYLAND_DISPLAY are unset)"
    address = os.environ.get("AT_SPI_BUS_ADDRESS") or os.environ.get("DBUS_SESSION_BUS_ADDRESS")
    if not address and os.environ.get("XDG_RUNTIME_DIR"):
        address = "unix:path=" + os.path.join(os.environ["XDG_RUNTIME_DIR"], "bus")   # where D-Bus looks itself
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


_SYSTEM_GI_NOTE = ""      # why the system's PyGObject was not used, for unavailable_reason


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
        try:
            import gi  # noqa: F401
        except ModuleNotFoundError:
            import sys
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
        _UNAVAILABLE_REASON = f"{type(exc).__name__}: {exc}" + (f" ({_SYSTEM_GI_NOTE})" if _SYSTEM_GI_NOTE else "")
        # a bundled Python cannot load the system's bindings; the system Python is used instead
        log.debug("ui_tree: AT-SPI bindings do not load in this Python (%s)", _UNAVAILABLE_REASON)
        return None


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
        return 0.80
    return difflib.SequenceMatcher(None, q, n).ratio()


def _node_box(node, score: float, query: str) -> Optional[Box]:
    """Build a Box from an accessible, or None when it has no usable geometry."""
    try:
        comp = node.get_component_iface()
        if comp is None:
            return None
        ext = comp.get_extents(0)          # 0 = ATSPI_COORD_TYPE_SCREEN
        x, y, w, h = int(ext.x), int(ext.y), int(ext.width), int(ext.height)
    except Exception:
        return None
    if w <= 0 or h <= 0 or x < 0 or y < 0:
        return None                        # offscreen / not rendered
    try:
        role = node.get_role_name() or ""
        name = node.get_name() or ""
    except Exception:
        return None
    states, enabled, checked = set(), True, None
    try:
        st = node.get_state_set()
        from gi.repository import Atspi  # type: ignore
        enabled = bool(st.contains(Atspi.StateType.ENABLED))
        if st.contains(Atspi.StateType.CHECKED):
            checked = True
        states = {"enabled": enabled, "showing": bool(st.contains(Atspi.StateType.SHOWING))}
    except Exception:
        states = {}
    return {
        "text": name,
        "x": x, "y": y, "w": w, "h": h,
        "cx": x + w // 2, "cy": y + h // 2,
        "score": round(float(score), 4),
        "role": role,
        "enabled": enabled,
        "checked": checked,
        "states": states,
        "source": "atspi",
        "query": query,
        "_node": node,                     # kept for invoke(); never serialised
    }


def _walk(node, query: str, out: List[Box], seen: List[int], depth: int = 0) -> None:
    """Depth-first walk, bounded. Never raises — a broken app must not kill the search."""
    if depth > _MAX_DEPTH or seen[0] >= _MAX_NODES:
        return
    seen[0] += 1
    try:
        name = node.get_name() or ""
    except Exception:
        return
    if name:
        s = _score(query, name)
        if s >= 0.5:
            box = _node_box(node, s, query)
            if box is not None:
                out.append(box)
    try:
        n_children = node.get_child_count()
    except Exception:
        return
    for i in range(min(n_children, 512)):
        try:
            child = node.get_child_at_index(i)
        except Exception:
            continue
        if child is not None:
            _walk(child, query, out, seen, depth + 1)


def find(query: str, *, actionable_only: bool = True, max_matches: int = 8,
         min_score: float = 0.5, not_of: Optional[int] = None) -> List[Box]:
    """Accessible widgets whose name matches `query`, best first. `actionable_only` keeps the result
    to things a click means something for (a label reading "Save" is not the Save button). The widgets of
    the program `not_of` (ELI's own, by default) are never one: the words asked to be clicked are in its chat."""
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
        desktop = atspi.get_desktop(0)
        for i in range(min(desktop.get_child_count(), 64)):
            try:
                app = desktop.get_child_at_index(i)
                if app is not None and app.get_process_id() == not_of:
                    continue
            except Exception:
                continue
            if app is not None:
                _walk(app, query, found, seen)
    except Exception as exc:
        log.debug("ui_tree: desktop walk failed — %s", exc, exc_info=True)
        return []
    if actionable_only:
        found = [b for b in found if str(b.get("role") or "").lower() in ACTIONABLE_ROLES]
    # Prefer higher score, then enabled, then smaller area (a tighter target is the
    # control itself rather than the panel containing it).
    found.sort(key=lambda b: (-float(b.get("score") or 0),
                              not bool(b.get("enabled")),
                              int(b.get("w") or 0) * int(b.get("h") or 0)))
    return [b for b in found if float(b.get("score") or 0) >= min_score][:max_matches]


def invoke(box: Box) -> Dict[str, Any]:
    """Activate a widget through its OWN action, not a synthetic click at a point: `do_action`
    targets the widget itself and says whether it ran."""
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
            return {"ok": False, "error": "widget exposes no actions"}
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

"""Input effector: keyboard, mouse and clipboard."""
from __future__ import annotations

from typing import Any, Dict

from eli.utils.log import get_logger
from eli.plugins.sandbox import entry_point

log = get_logger(__name__)


def _h_keyboard(a: str, args: Dict[str, Any]) -> Dict[str, Any]:
    try:
        from eli.perception.os_controller import press_key, type_text
        if args.get("type"):
            return type_text(str(args["type"]))
        elif args.get("key"):
            return press_key(str(args["key"]))
        return {"ok": False, "action": a, "error": "No key or text specified", "content": "No key or text specified", "response": "No key or text specified"}
    except Exception as e:
        return {"ok": False, "action": a, "error": str(e), "content": str(e), "response": str(e)}


@entry_point("os_control", "move and click the mouse")
def _h_mouse_control(a: str, args: Dict[str, Any]) -> Dict[str, Any]:
    # Nothing below reports success unless a tool actually acted.
    import sys as _sys

    _mc_action = str(args.get("action") or args.get("command") or "").strip().lower()
    _mc_x, _mc_y = args.get("x"), args.get("y")
    _mc_button = str(args.get("button") or "left").strip().lower()
    _mc_double = bool(args.get("double", False))
    _mc_dir = str(args.get("direction") or "").strip().lower()
    try:
        _mc_amount = int(args.get("amount") or args.get("distance") or args.get("pixels") or 0)
    except Exception:
        _mc_amount = 0

    # Keys that land in the button slot ("click enter") go to the keyboard.
    _MC_KEYNAMES = {
        "enter", "return", "escape", "esc", "space", "spacebar", "tab",
        "backspace", "delete", "del", "insert", "home", "end",
        "pageup", "page up", "pagedown", "page down", "capslock",
        "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11", "f12",
    }
    _mc_key = None
    if _mc_button in _MC_KEYNAMES:
        _mc_key = _mc_button
    elif _mc_action in _MC_KEYNAMES:
        _mc_key = _mc_action
    if _mc_key:
        from eli.perception.os_controller import press_key
        _kr = press_key(_mc_key)
        if isinstance(_kr, dict):
            _kr.setdefault("action", "KEYBOARD")
            _kr["rerouted_from"] = "MOUSE_CONTROL"
            if _kr.get("ok"):
                _km = f"Pressed {_mc_key} (that is a key, not a mouse button)."
                _kr["content"] = _kr["response"] = _km
            return _kr

    if _mc_button not in {"left", "right", "middle"}:
        _mm = (f"'{_mc_button}' is not a mouse button. Use left, right or middle — "
               f"or name a key and I will press it instead.")
        return {"ok": False, "action": a, "error": _mm, "content": _mm, "response": _mm}

    if not _mc_action:
        _mc_action = "move" if (_mc_dir or _mc_x is not None) else ""
    if _mc_action in {"move", "click"} and not _mc_dir and _mc_x is None and _mc_action == "move":
        _mm = "Tell me where to move the pointer — coordinates, or a direction like 'right'."
        return {"ok": False, "action": a, "error": _mm, "content": _mm, "response": _mm}
    if _mc_action not in {"move", "click", "scroll"}:
        _mm = (f"I don't have a mouse action called '{_mc_action or 'nothing'}'. "
               f"I can move, click or scroll.")
        return {"ok": False, "action": a, "error": _mm, "content": _mm, "response": _mm}

    # Relative movement: a direction plus a step, defaulting to 100px.
    _mc_step = _mc_amount if _mc_amount > 0 else 100
    _mc_dx = {"right": _mc_step, "left": -_mc_step}.get(_mc_dir, 0)
    _mc_dy = {"down": _mc_step, "up": -_mc_step}.get(_mc_dir, 0)
    if _mc_action == "move" and _mc_x is None and not (_mc_dx or _mc_dy):
        _mm = f"I don't know which way '{_mc_dir}' is — try left, right, up or down."
        return {"ok": False, "action": a, "error": _mm, "content": _mm, "response": _mm}
    if _mc_action == "scroll" and _mc_dir not in {"up", "down"}:
        _mc_dir = "down"
    _mc_scroll_n = _mc_amount if _mc_amount > 0 else 3

    from eli.utils import platform_compat as _pc
    at = _mc_x is not None and _mc_y is not None
    if _pc.pointer(_mc_action, x=_mc_x if at else None, y=_mc_y if at else None, dx=_mc_dx, dy=_mc_dy,
                   button=_mc_button, double=_mc_double, scroll=_mc_scroll_n, direction=_mc_dir):
        where = f" at ({int(_mc_x)}, {int(_mc_y)})" if at else " where the pointer is"
        _msg = {"move": (f"Moved the pointer to ({int(_mc_x)}, {int(_mc_y)})." if at
                         else f"Moved the pointer {_mc_dir} by {_mc_step}px."),
                "click": f"{'Double-c' if _mc_double else 'C'}licked {_mc_button}{where}.",
                }.get(_mc_action, f"Scrolled {_mc_dir} by {_mc_scroll_n}.")
        return {"ok": True, "action": a, "content": _msg, "response": _msg}
    if _pc.input_tool_available():
        _mc_last = {"move": "The pointer did not move.", "click": "The click did not register."}.get(
            _mc_action, "The scroll did not register.")
    else:
        from eli.system.portable_app_control import display_server as _ds
        _mc_last = _pc.no_pointer_tool_advice(_sys.platform, _ds())
    return {"ok": False, "action": a, "error": _mc_last,
            "content": _mc_last, "response": _mc_last}



def _h_set_clipboard(a: str, args: Dict[str, Any]) -> Dict[str, Any]:
    try:
        from eli.perception.os_controller import set_clipboard
        txt = str(args.get("text") or "").strip()
        return set_clipboard(txt)
    except Exception as e:
        return {"ok": False, "action": a, "error": str(e), "content": str(e), "response": str(e)}


def _h_get_clipboard(a: str, args: Dict[str, Any]) -> Dict[str, Any]:
    try:
        from eli.perception.os_controller import get_clipboard
        txt = get_clipboard() or ""
        msg = f"Clipboard: {txt[:200]}" if txt else "Clipboard is empty"
        return {"ok": True, "action": a, "content": msg, "response": msg, "text": txt}
    except Exception as e:
        return {"ok": False, "action": a, "error": str(e), "content": str(e), "response": str(e)}


from eli.execution.effectors.registry import register as _register

for _action, _fn in {
    "KEYBOARD": _h_keyboard,
    "MOUSE_CONTROL": _h_mouse_control,
    "SET_CLIPBOARD": _h_set_clipboard,
    "GET_CLIPBOARD": _h_get_clipboard,
}.items():
    _register(_action, _fn)

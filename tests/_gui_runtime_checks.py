"""Checks on the whole window, each in a child process: the window starts threads and dialogs that would outlive a test.

    python -m tests._gui_runtime_checks names|methods|window|converse|learned <window module>

Prints one JSON line starting with RESULT; {"skip": reason} when Qt cannot load here.
"""
from __future__ import annotations

import ast
import builtins
import faulthandler
import importlib
import inspect
import json
import logging
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
GUARDED = {"_eli_runtime_publish"}


def _annotation_positions(tree: ast.AST) -> set:
    found = set()

    def mark(node):
        for n in ast.walk(node) if node is not None else ():
            if isinstance(n, ast.Name):
                found.add((n.lineno, n.col_offset))

    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            mark(n.returns)
            a = n.args
            for arg in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg]:
                if arg is not None:
                    mark(arg.annotation)
        elif isinstance(n, ast.AnnAssign):
            mark(n.annotation)
    return found


def _module_name(path: pathlib.Path) -> str:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def unresolved_names() -> list:
    """Names pyflakes cannot resolve (it does not follow `import *`) that the imported module
    does not have either."""
    from pyflakes import checker, messages
    missing = []
    for path in sorted((ROOT / "eli").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        annotations = _annotation_positions(tree)
        flagged = []
        for m in checker.Checker(tree, filename=str(path)).messages:
            if isinstance(m, (messages.UndefinedName, messages.ImportStarUsage)):
                name = m.message_args[0]
                if name not in GUARDED and (m.lineno, m.col) not in annotations:
                    flagged.append((name, m.lineno))
        if not flagged:
            continue
        names = vars(importlib.import_module(_module_name(path)))
        missing += [f"{path.relative_to(ROOT)}:{line}: {name}" for name, line in flagged
                    if name not in names and not hasattr(builtins, name)]
    return missing


def missing_attributes() -> list:
    """`module.name` in ELI's code where the module has no such name. A call left behind when a function moved raised
    inside a catch-all, and ELI's stories lost its own doings without a word."""
    missing, code = [], sorted((ROOT / "eli").rglob("*.py"))
    there = {_module_name(path) for path in code}
    for path in [*code, *sorted((ROOT / "api").glob("*.py"))]:
        modules, other, used = {}, set(), []
        for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                for a in n.names:
                    name = a.name if isinstance(n, ast.Import) else f"{n.module}.{a.name}"
                    if name in there and (a.asname or isinstance(n, ast.ImportFrom)):
                        modules.setdefault(a.asname or a.name, set()).add(name)
                    else:
                        other.add((a.asname or a.name).split(".")[0])
            elif isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
                other.add(n.id)
            elif isinstance(n, ast.arg):
                other.add(n.arg)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                other.add(n.name)
            elif isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load) and isinstance(n.value, ast.Name):
                used.append((n.value.id, n.attr, n.lineno))
        for alias, attr, line in used:
            if alias not in other and len(modules.get(alias, ())) == 1:
                [name] = modules[alias]
                if not hasattr(importlib.import_module(name), attr):
                    missing.append(f"{path.relative_to(ROOT)}:{line}: {name} has no {attr}")
    return missing


def _walk_own(cls_node: ast.ClassDef):
    """The class's own code: a class defined inside one of its methods has its own `self`."""
    stack = list(cls_node.body)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.ClassDef):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def missing_methods(window_module: str) -> list:
    """`self.x` the window reads that neither it, its Qt base, nor any of its code assigns."""
    window = importlib.import_module(window_module).EliMainWindow
    used, assigned, guarded = {}, set(), set()
    for cls in window.__mro__:
        if not cls.__module__.startswith("eli."):
            continue
        for n in _walk_own(ast.parse(inspect.getsource(cls).lstrip()).body[0]):
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self":
                if isinstance(n.ctx, ast.Store):
                    assigned.add(n.attr)
                else:
                    used.setdefault(n.attr, f"{cls.__module__}.{cls.__name__}")
            elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                  and n.func.id in ("hasattr", "getattr", "setattr") and len(n.args) >= 2
                  and isinstance(n.args[1], ast.Constant) and isinstance(n.args[1].value, str)):
                (assigned if n.func.id == "setattr" else guarded).add(n.args[1].value)
    return sorted(f"{where}: self.{name}" for name, where in used.items()
                  if not hasattr(window, name) and name not in assigned and name not in guarded)


def build_window(window_module: str) -> dict:
    """Build the main window offscreen; report its tabs and every tab that fell back to its
    'unavailable' page (those failures are only logged)."""
    failed = []

    class _Catch(logging.Handler):
        def emit(self, record):
            text = record.getMessage()
            if "failed to load" in text:
                failed.append(text[:400])

    root = logging.getLogger()
    root.addHandler(_Catch())
    root.setLevel(logging.DEBUG)
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    window = importlib.import_module(window_module).EliMainWindow()
    from eli.perception import audio_stt, mic_resolver
    return {"tabs": [window.tabs.tabText(i) for i in range(window.tabs.count())], "failed": failed,
            "microphone": audio_stt._AUDIO_STT is not None or mic_resolver._CACHED is not None, "window": window,
            "listener_owned": os.environ.get("ELI_WINDOW_LISTENS") == "1"}


def _looks(window) -> dict:
    """The title, whether the mark beside it is ELI's own picture, and the status line after three replies."""
    from types import SimpleNamespace
    from eli.gui import branding, icons
    icon = icons.QPixmap(str(branding.source_icon_path()))
    beside = window.rail.mark
    picture = beside.pixmap()
    said, engine = [], window._cognitive_engine
    for meta in ({"probability": 0.5, "calibration": {"n": 0}, "grounding_confidence": None, "action": "CHAT"},
                 {"probability": 0.5, "calibration": {"n": 0}, "grounding_confidence": 0.0, "evidence_used": True, "action": "CHAT"},
                 {"probability": 0.71, "calibration": {"n": 14}, "grounding_confidence": 0.42, "action": "CHAT"}):
        window._cognitive_engine = SimpleNamespace(_last_request_meta=meta)
        window._update_confidence_meta_label()
        said.append(window._confidence_meta_label.text().strip())
    window._cognitive_engine = engine
    ratio = picture.width() / max(1, picture.height())
    return {"title": window.windowTitle(), "status": said, "mark": abs(ratio - icon.width() / icon.height()) < 0.05}


def _long_output(window) -> dict:
    """What the chat shows of a command that printed far more than fits, then after a click on the line in its middle."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QTextCursor
    from PySide6.QtTest import QTest
    view, printed = window.chat_display, [f"row {n}  <done> & *kept*" for n in range(600)]
    view.setParent(None)
    view.show()
    window._append_chat_response("`list`:\n\n```text\n" + "\n".join(printed) + "\n```\n\nThat is all of them.")
    window._append_chat_response("`short`:\n\n```text\none line\n```")
    before = view.toPlainText().splitlines()
    at = view.document().find("show the other")
    view.setTextCursor(at)
    view.ensureCursorVisible()
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=view.cursorRect(QTextCursor(at)).center())
    after = view.toPlainText().splitlines()
    return {"shown": [ln for ln in before if ln.startswith("row ")], "line": [ln for ln in before if "show the other" in ln],
            "after": [ln for ln in after if ln.startswith("row ")] == printed, "marks": sum("```" in ln for ln in after),
            "rest": "That is all of them." in after and "one line" in after, "line_left": any("show the other" in ln for ln in after),
            "fits": view.viewport().height() // view.fontMetrics().lineSpacing()}


def converse(window_module: str) -> dict:
    """Build the window, then turn conversation mode on and off with its button and by what is
    typed, the listener stood in (no microphone is opened), and report what the window showed."""
    import eli.perception.audio_stt as _stt
    listening = []
    _stt.start_audio_listening = lambda callback=None: listening.append("start") or True
    _stt.stop_audio_listening = lambda: listening.append("stop") or True


    class _Listener:
        on_unclear, is_listening = None, True

        def set_conversing(self, on, on_barge_in=None, on_barge_in_empty=None):
            listening.append(f"conversing {on}")

    _stt.get_audio_stt = lambda: _stt._AUDIO_STT
    built = build_window(window_module)
    _stt._AUDIO_STT = _Listener()
    w = built.pop("window")
    seen = {}
    w.converse_btn.setChecked(True)
    w._on_conversation_state(w._conversation().state)
    seen["on"] = {"state": w._conversation().state, "label": w.conversation_state_label.text(),
                  "label_hidden": w.conversation_state_label.isHidden(), "mic": w.stt_btn.isChecked()}
    w._take_message("speak slower", spoken=False)
    seen["voice_label"] = w.conversation_voice_label.text()
    w._take_message("stop the conversation", spoken=False)
    w._on_conversation_state(w._conversation().state)
    seen["off"] = {"state": w._conversation().state, "button": w.converse_btn.isChecked(),
                   "label_hidden": w.conversation_state_label.isHidden(), "mic": w.stt_btn.isChecked()}
    w._take_message("start a conversation", spoken=False)
    seen["typed_start"] = w._conversation().state
    w._set_conversation_mode(False)
    seen["listening"] = listening
    return {"seen": seen, "failed": built["failed"]}


def learned(window_module: str) -> dict:
    """Put a lesson and a failure on this run's own record, build the window, and report what its Self-Improve tab
    says of them. Read off the tab's own signals as they are sent: going through the window's events would open the
    model picker, which waits for a click."""
    import threading
    from PySide6.QtCore import Qt
    from eli.runtime import lessons
    from eli.runtime.self_improvement import get_self_improvement
    lessons.propose("GET_TIME", "GET_TIME failed with: no clock", ["3 occurrences"], "Check the clock before GET_TIME",
                    baseline=(0.75, 8))
    for _ in range(2):
        get_self_improvement().memory.log_failure(
            "what time is it", error="anomaly (claim): the reply says a file is at {path}, and nothing is there",
            context={"action": "CHAT", "kind": "claim"}, source="anomaly")
    built = build_window(window_module)
    w = built.pop("window")
    said = {}

    def heard(signal, name):
        done = threading.Event()
        signal.connect(lambda text: (said.__setitem__(name, text), done.set()), Qt.ConnectionType.DirectConnection)
        return done
    learned_now = heard(w.self_improve_improvements_signal, "learned")
    w._si_run_cycle(diagnose=False)
    failures_now = heard(w.self_improve_failures_signal, "failures")
    w._si_analyze_failures()
    for done in (learned_now, failures_now):
        done.wait(float(os.environ.get("ELI_GUI_CHECK_SECONDS") or 60))
    return {"said": said, "failed": built["failed"]}


def remove_voice(window_module: str) -> dict:
    """Make a voice from a recording, build the window, pick the voice in Settings and remove it with its button,
    answering the real question the button asks; report what the dropdown and the button showed. There is no model
    here, so the start-up window falls due while the question is open: it has to wait its turn."""
    import wave
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton
    from eli.perception import tts_xtts
    clip = pathlib.Path(os.environ["ELI_DATA_DIR"]) / "clip.wav"
    clip.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(clip), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(22050)
        out.writeframes(b"\0\0" * 22050)
    made = tts_xtts.add_clone("Garden Voice", str(clip))
    built = build_window(window_module)
    w = built.pop("window")
    combo = w._voice_selector
    remove = next(b for b in combo.window().findChildren(QPushButton) if b.text() == "✕ Remove this voice")
    seen = {"listed": combo.findData(made["id"]) >= 0, "enabled_on_another": remove.isEnabled()}
    combo.setCurrentIndex(combo.findData(made["id"]))
    seen["enabled_on_it"] = remove.isEnabled()

    def answer():
        box = QApplication.activeModalWidget()
        if isinstance(box, QMessageBox):
            seen["asked"] = box.text()
            QTimer.singleShot(1500, lambda: yes(box))
        else:
            QTimer.singleShot(10, answer)

    def yes(box):
        seen["alone"] = QApplication.activeModalWidget() is box
        if seen["alone"]:
            box.button(QMessageBox.StandardButton.Yes).click()
        else:
            QApplication.activeModalWidget().close()
            QTimer.singleShot(0, lambda: box.button(QMessageBox.StandardButton.Yes).click())
    QTimer.singleShot(0, answer)
    remove.click()
    seen.update(listed_after=combo.findData(made["id"]) >= 0, enabled_after=remove.isEnabled(),
                clones=[c["id"] for c in tts_xtts.list_clones()])
    return {"seen": seen, "failed": built["failed"]}


def own_numbers(window_module: str) -> dict:
    """Change a reply length and a reasoning mode's temperature in the window, save, let a model load finish, and open
    the window again as the next start does."""
    from eli.core import mode_budgets
    from eli.core.runtime_settings import load_settings
    from eli.core.startup_hardware_optimizer import resize_reply_to_effective_ctx
    built = build_window(window_module)
    w, seen = built.pop("window"), {}

    def shown() -> list:
        w.load_settings()
        return [w.max_tokens_input.value(), load_settings()["max_tokens"],
                mode_budgets.in_effect()["constitutional_ai"]["temperature"]]
    w.save_settings(silent=True)
    resize_reply_to_effective_ctx(20000)
    seen["elis"] = shown()
    w.max_tokens_input.setValue(900)
    w.save_settings(silent=True)
    w._reasoning_preset_fields[("constitutional_ai", "temperature")].setValue(0.85)
    w._save_reasoning_presets()
    resize_reply_to_effective_ctx(40000)
    seen["users"] = shown()
    w.max_tokens_input.setValue(0)
    w.save_settings(silent=True)
    w._rederive_reasoning_presets()
    w._save_reasoning_presets()
    resize_reply_to_effective_ctx(40000)
    seen["elis_again"] = shown()
    return {"seen": seen, "failed": built["failed"]}


def main(argv: list) -> None:
    what, window_module = argv[0], (argv[1] if len(argv) > 1 else "")
    if os.environ.get("ELI_GUI_CHECK_SECONDS"):
        faulthandler.dump_traceback_later(float(os.environ["ELI_GUI_CHECK_SECONDS"]), exit=True,
                                          file=os.fdopen(os.dup(2), "w"))
    try:
        import PySide6.QtWidgets  # noqa: F401
    except Exception as exc:
        result = {"skip": f"Qt does not load here: {exc}"}
    else:
        if what == "names":
            result = {"missing": unresolved_names() + missing_attributes()}
        elif what == "methods":
            result = {"missing": missing_methods(window_module)}
        elif what == "converse":
            result = converse(window_module)
        elif what == "learned":
            result = learned(window_module)
        elif what == "own_numbers":
            result = own_numbers(window_module)
        elif what == "remove_voice":
            result = remove_voice(window_module)
        else:
            result = build_window(window_module)
            window = result.pop("window")
            result["looks"], result["long"] = _looks(window), _long_output(window)
    print("RESULT " + json.dumps(result), flush=True)
    from eli.utils.platform_compat import hard_exit
    hard_exit(0)


if __name__ == "__main__":
    main(sys.argv[1:])

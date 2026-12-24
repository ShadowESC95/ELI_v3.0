"""The installer's work, the same with a window or without one: the platform's install script, then the setup
stages (database, embedder, voice, chat model, menu shortcuts), then ELI started. eli/setup/unified_installer.py
shows it in a window; run_terminal_installer here, in a terminal, where no window can open."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, List, Tuple

from eli.gui.branding import APP_NAME
from eli.setup.install_backend import InstallProgress, install_script_path, run_install_streaming
from eli.setup.install_messages import messages_for_phase, phase_label
from eli.setup.platform_profile import InstallProfile, get_platform_info
from eli.setup.status import (
    has_chat_model, has_desktop_launcher, has_embedder, has_venv, has_voice_assets, project_root, venv_python,
)

STAGE_ORDER = ("database", "embedder", "voice", "chat_model", "desktop")
NEEDED = ("chat_model", "embedder", "voice")


def window_possible() -> bool:
    """Whether a window can open here: Windows, macOS, or a Linux session with an X11 or Wayland display."""
    from eli.perception.desktop_capabilities import display_server
    return display_server() in ("windows", "macos", "x11", "wayland")


def qt_loads(python: str) -> bool:
    """Whether PySide6's widgets load in that Python; a missing toolkit or missing display libraries say no."""
    return subprocess.run([python, "-c", "import PySide6.QtWidgets"], capture_output=True,
                          stdin=subprocess.DEVNULL).returncode == 0


def qt_python() -> str:
    """A Python here whose PySide6 loads, for the installer's window: this one, else the project's own
    environment, its window toolkit installed first when it is missing; "" when there is none."""
    if qt_loads(sys.executable):
        return sys.executable
    py = venv_python()
    if not py.is_file():
        return ""
    if not qt_loads(str(py)):
        root = project_root()
        links = next((["--find-links", str(w), "--prefer-binary"] for w in (root / "wheelhouse", root / "dist" / "wheelhouse")
                      if w.is_dir() and any(w.glob("*.whl"))), [])
        lock = root / "requirements.lock.txt"
        subprocess.run([str(py), "-m", "pip", "install", *links, *(["-c", str(lock)] if lock.is_file() else []),
                        "-r", str(root / "requirements-portable-bootstrap.txt")],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return str(py) if qt_loads(str(py)) else ""


def pending_stages() -> List[str]:
    """The setup stages still to do, in order. Voice is left out on a phone with no speakers to drive and the
    menu shortcuts where there is no desktop to put them on."""
    android = get_platform_info().profile == InstallProfile.ANDROID_HEADLESS
    todo = {"database"} if has_venv() else set()
    if not has_embedder():
        todo.add("embedder")
    if not has_voice_assets() and not android:
        todo.add("voice")
    if not has_chat_model():
        todo.add("chat_model")
    if not has_desktop_launcher() and window_possible():
        todo.add("desktop")
    return [s for s in STAGE_ORDER if s in todo]


def _python() -> Path:
    py = venv_python()
    return py if py.is_file() else Path(sys.executable)


def _run_module(*args: str) -> bool:
    root = project_root()
    env = dict(os.environ, ELI_PROJECT_ROOT=str(root),
               PYTHONPATH=str(root) + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""))
    return subprocess.run([str(_python()), "-m", *args], cwd=str(root), env=env).returncode == 0


def run_stage(stage: str) -> bool:
    if stage == "database":
        return _run_module("eli.core.init_data")
    if stage == "embedder":
        return _run_module("eli.core.model_download", "--aux")
    if stage == "voice":
        return _run_module("eli.runtime.voice_assets")
    if stage == "chat_model":
        return has_chat_model() or _run_module("eli.core.model_download", "--auto")
    if stage == "desktop":
        return _run_module("eli.runtime.desktop_launchers", "install", "--root", str(project_root()))
    raise ValueError(f"no setup stage is called {stage!r}")


def run_stages(stages: List[str], *, said: Callable[[str], None],
               done: Callable[[str], None] = lambda _stage: None) -> Tuple[bool, str]:
    """Each stage in turn; one ELI cannot work without (NEEDED) stops the rest when it fails."""
    for stage in stages:
        said(f"Running: {stage} …")
        ok = run_stage(stage)
        done(stage)
        if not ok and stage in NEEDED:
            return False, f"Stage failed: {stage}"
    return True, "Setup complete."


def core_install_complete(root: Path) -> bool:
    """True when THIS checkout's own environment has ELI and a llama_cpp that starts: a foreign copy on
    PYTHONPATH, or a CUDA build that imports and then dies on its first call, made the installer say done
    while ELI could not start."""
    py = venv_python()
    if not py.is_file():
        return False
    root = Path(root).resolve()
    probe = (
        "import sys\n"
        "from pathlib import Path\n"
        f"root = Path({str(root)!r}).resolve()\n"
        "venv = root / '.venv'\n"
        "import eli, llama_cpp, requests\n"
        "def under(p, base):\n"
        "    try:\n"
        "        Path(p).resolve().relative_to(base.resolve())\n"
        "        return True\n"
        "    except Exception:\n"
        "        return False\n"
        "eli_f = Path(eli.__file__).resolve()\n"
        "llama_f = Path(llama_cpp.__file__).resolve()\n"
        "if not under(eli_f, root):\n"
        "    raise SystemExit('eli outside checkout: ' + str(eli_f))\n"
        "if not under(llama_f, venv):\n"
        "    raise SystemExit('llama_cpp outside .venv: ' + str(llama_f))\n"
        "from llama_cpp import llama_cpp as _lc\n"
        "_lc.llama_backend_init()\n"
    )
    env = dict(os.environ, ELI_PROJECT_ROOT=str(root), PYTHONPATH=str(root), VIRTUAL_ENV=str(root / ".venv"))
    return subprocess.run([str(py), "-c", probe], cwd=str(root), env=env, capture_output=True,
                          stdin=subprocess.DEVNULL).returncode == 0


def launch(module: str) -> Path:
    """Start ELI's `module` from this checkout's own environment, apart from the installer, so closing the
    installer (or its console) leaves it running. Returns the log its output goes to."""
    root = project_root()
    env = dict(os.environ, ELI_PROJECT_ROOT=str(root), PYTHONPATH=str(root))
    env.pop("VIRTUAL_ENV", None)
    env.pop("PYTHONHOME", None)
    log_dir = root / "artifacts" / "startup" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "eli_setup_launch.log"
    apart = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS}
             if os.name == "nt" else {"start_new_session": True})
    with open(log_path, "a", encoding="utf-8") as log_fh:
        subprocess.Popen([str(venv_python()), "-m", module], cwd=str(root), env=env, stdin=subprocess.DEVNULL,
                         stdout=log_fh, stderr=subprocess.STDOUT, **apart)
    return log_path


def launch_module() -> str:
    """What the installer starts: the window where one can open, else the platform's own (a phone's terminal)."""
    return "eli" if window_possible() else get_platform_info().launch_command[-1]


def _render_progress(prog: InstallProgress, *, width: int = 40) -> None:
    pct = max(0, min(100, int(prog.percent or 0)))
    filled = int(width * pct / 100)
    bar = "#" * filled + "-" * (width - filled)
    label = phase_label(prog.phase) if prog.phase else "Working"
    detail = (prog.message or label).strip()
    print(f"\r[{bar}] {pct:3d}%  {label}: {detail[:72]:<72}", end="", flush=True)


def run_terminal_installer(*, launch_after: bool = False) -> int:
    """The install, the setup stages and the launch in a terminal, for a machine where no window can open."""
    info = get_platform_info()
    root = project_root()
    try:
        install_script_path(root)
    except FileNotFoundError as exc:
        print(f"[ERROR] {exc}")
        return 1
    print()
    print("=" * 60)
    print(f"  {APP_NAME} — {info.label}")
    print("=" * 60)
    print(f"  {info.gpu_note}")
    print()
    pool = messages_for_phase("android" if info.profile == InstallProfile.ANDROID_HEADLESS else "welcome")
    if pool:
        print(f"  “{pool[0]}”")
        print()

    def _on_line(line: str) -> None:
        clean = line.strip()
        if not clean:
            return
        if sys.stdout.isatty():
            print(clean, flush=True)
        elif line.startswith(("[ERROR]", "[WARN]")):
            print()
            print(line)

    print("Starting install…")
    try:
        code, log_path = run_install_streaming(root=root, on_line=_on_line, on_progress=_render_progress)
    except OSError as exc:
        print()
        print(f"[ERROR] The install script could not start: {exc}")
        return 1
    print()
    if code != 0:
        print(f"[ERROR] Install failed (exit {code}). Log: {log_path}")
        return code
    if not has_venv():
        print(f"[ERROR] Install reported success but .venv is missing. Log: {log_path}")
        return 1
    print("[OK] Core install complete.")
    print(f"     Log: {log_path}")
    ok, said = run_stages(pending_stages(), said=print)
    print(("[OK] " if ok else "[ERROR] ") + said)
    if not ok:
        return 1
    if launch_after:
        print(f"     Started; its output goes to {launch(launch_module())}")
    else:
        print(f"     Start it with: {venv_python()} -m {launch_module()}")
    return 0

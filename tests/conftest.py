import gc, shutil, subprocess, sys, os, threading, pytest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["ELI_TEST_MODE"] = "1"
os.environ["ELI_FORCE_CPU"] = "1"
_MACHINE_CUDA_DEVICES = os.environ.get("CUDA_VISIBLE_DEVICES")
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")  # the real GPU libraries load; the card stays the app's, as on CI
# A GPU pack installed in this checkout stays the app's too: importing gguf_inference switches it on, and its
# llama_cpp then came before the one a test put first, on this machine and not on CI.
os.environ["ELI_DISABLE_GPU_PACK"] = "1"

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

# Each run starts as a fresh install: what an earlier run left in the throwaway sandbox (its vector
# index, the world's sessions, the databases) is gone before anything below writes or reads it. An
# index copied in once was searched by every later run, and a VR session one run recorded turned up
# in the next run's period log.
# A run still going in this checkout holds the sandbox (a shared lock, kept for the session): then the
# sandbox is left as it is, rather than pulled from under that run's open databases. The lock is in the
# system's temporary folder, one per checkout: beside the sandbox it was a file the run left in the
# checkout outside its sandbox.
_SANDBOX_ROOT = ROOT / "artifacts" / "_pytest"


def _sandbox_lock() -> Path:
    import hashlib
    import tempfile
    key = hashlib.sha1(str(ROOT.resolve()).encode("utf-8")).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / f"eli-pytest-sandbox-{key}.lock"


def _fresh_sandbox() -> None:
    import shutil
    if _SANDBOX_ROOT.parent.parent != ROOT:
        return
    _SANDBOX_ROOT.parent.mkdir(parents=True, exist_ok=True)
    try:
        import fcntl
    except ImportError:                 # Windows: a file another run has open is not deleted anyway
        shutil.rmtree(_SANDBOX_ROOT, ignore_errors=True)
        return
    global _SANDBOX_HOLD
    _SANDBOX_HOLD = open(_sandbox_lock(), "a+")
    try:
        fcntl.flock(_SANDBOX_HOLD, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fcntl.flock(_SANDBOX_HOLD, fcntl.LOCK_SH)         # another run is using it
        return
    shutil.rmtree(_SANDBOX_ROOT, ignore_errors=True)
    fcntl.flock(_SANDBOX_HOLD, fcntl.LOCK_SH)             # this run's, until it ends


_SANDBOX_HOLD = None
_fresh_sandbox()
_SANDBOX_STARTED = __import__("time").time()     # this run's start, for the check that nothing older is in it

# Tests never reach this machine's desktop, as on a CI runner: no session bus (media players,
# notifications) and no display for an app a test launches. A test run once started the real
# Spotify and played a song.
for _desktop_var in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE"):
    os.environ.pop(_desktop_var, None)
os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=" + str(ROOT / "artifacts" / "_pytest" / "no-session-bus")
# Nor is a file opened on it: with no display xdg-open still started LibreOffice on a summary and it
# stayed running after the tests. These launchers do nothing here; a test of one stubs its own.
_no_launchers = ROOT / "artifacts" / "_pytest" / "no-launchers"
_no_launchers.mkdir(parents=True, exist_ok=True)
for _launcher in ("xdg-open", "gio", "gtk-launch", "open"):
    (_no_launchers / _launcher).write_text("#!/bin/sh\nexit 0\n")
    (_no_launchers / _launcher).chmod(0o755)
os.environ["PATH"] = str(_no_launchers) + os.pathsep + os.environ.get("PATH", "")
# Nor its pointer or keyboard: ydotool needs no display, only the ydotoold socket, so point it at none.
os.environ["YDOTOOL_SOCKET"] = str(ROOT / "artifacts" / "_pytest" / "no-ydotool-socket")
# Nor its sound or mixer: the real audio libraries load in tests, so the sound servers are out of
# reach and ALSA knows only a null device (as on a CI runner, PortAudio then does not start). Nor the internet: a request that is not stubbed fails at once.
(ROOT / "artifacts" / "_pytest").mkdir(parents=True, exist_ok=True)
(ROOT / "artifacts" / "_pytest" / "asound.conf").write_text("pcm.!default { type null }\n")
os.environ["ALSA_CONFIG_PATH"] = str(ROOT / "artifacts" / "_pytest" / "asound.conf")
os.environ["PULSE_SERVER"] = "unix:" + str(ROOT / "artifacts" / "_pytest" / "no-sound-server")
os.environ["PIPEWIRE_REMOTE"] = str(ROOT / "artifacts" / "_pytest" / "no-sound-server")
os.environ["JACK_NO_START_SERVER"] = "1"
for _proxy in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
    os.environ[_proxy] = "http://127.0.0.1:9"
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost,::1"
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

# Every place ELI keeps state is a throwaway IN-PROJECT dir for the whole session (in-project, so
# runtime_settings does not strip it as a stale path). data_dir() holds the conversations,
# incidents, runtime state, per-user files and databases; config_dir() the small settings files
# (pomodoro, voice clones); learning_dir() the training runs. Pointing these roots at the sandbox
# covers everything resolved through them, so no test can write into this checkout's own state.
# The config dir starts each run as a fresh install has it: the tracked files and nothing else.
# Which variable puts which store there is tests/_state_env.py's (a module run without this conftest
# uses the same list). Starting an engine regenerates the capabilities table and the manifest into
# the data folder, the sandbox here; only the claims bootstrap (tests/claims/conftest.py) brings the
# checkout's shipped manifest up to date.
SANDBOX = ROOT / "artifacts" / "_pytest"
from tests._state_env import outside as _stores_outside, state_env as _state_env  # noqa: E402
os.environ.update(_state_env(SANDBOX))


def _fresh_config() -> None:
    import shutil
    import subprocess
    target = SANDBOX / "config"
    shutil.rmtree(target, ignore_errors=True)
    try:
        tracked = subprocess.run(["git", "ls-files", "-z", "config"], cwd=ROOT, capture_output=True,
                                 check=True).stdout.decode("utf-8").split("\0")
    except (OSError, subprocess.CalledProcessError):
        tracked = []                    # not a git checkout: start with none, as an empty install would
    for name in filter(None, tracked):
        dest = target / Path(name).relative_to("config")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, dest)
    target.mkdir(parents=True, exist_ok=True)


_fresh_config()
from tests._state_env import seed_identity as _seed_identity  # noqa: E402
_seed_identity(SANDBOX / "config")      # the run's own owner, never this machine's ~/.eli_user_id
os.environ.setdefault("ELI_CPU_PREFLIGHT", "0")  # no smoke subprocess in tests
# Every store is in the sandbox (state_env above): the user and memory DB (user_db_path() honours
# ELI_USER_DB/ELI_MEMORY_DB first: tests once wrote rows into the real user.sqlite3), the agent DB, the
# persona overlay and notebook (a run once replaced the real persona.auto.txt), the world (ELI_WORLD_DIR,
# read at each use), the audit chain and its HMAC key, the agenda and the settings.
_PYTEST_DB = Path(os.environ["ELI_USER_DB"])
_PYTEST_DB.parent.mkdir(parents=True, exist_ok=True)
# The document index stores whatever a turn reads and embeds it on a worker thread. Off by
# default here; the tests for it build their own on a tmp path.
os.environ.setdefault("ELI_DOCUMENT_INDEX", "0")
# Each run starts with no settings file, as a fresh install and CI do: tests read the developer's own
# settings (Net toggle, Full Control, model paths) and some wrote to them; with Full Control on, a
# test's "offline" connect went out to the network.
_PYTEST_SETTINGS = Path(os.environ["ELI_SETTINGS_FILE"])
_PYTEST_SETTINGS.unlink(missing_ok=True)

# Hard isolation guard: fail LOUDLY at collection if any store still resolves outside the sandbox
# (tests/_state_env.stores: the DBs, the persona overlay and persona.py's own constant for it, the
# notebook, the vector index, the world's state file, the settings). This makes "no test can
# change memory" an enforced invariant, not just configuration a future refactor could break.
def _assert_db_isolated() -> None:
    escaped = _stores_outside(ROOT / "artifacts" / "_pytest")
    if escaped:
        raise RuntimeError(
            "TEST ISOLATION BREACH: " + "; ".join(f"{name} resolves to {path}" for name, path in escaped.items())
            + f", outside the throwaway {ROOT / 'artifacts' / '_pytest'}. A test could change this machine's "
            "own records. Check tests/_state_env.py.")


_assert_db_isolated()

@pytest.fixture(autouse=True)
def _licence_state_stays_in_the_test(monkeypatch, tmp_path):
    """The trial's records in their fixed places (found from the account, whatever HOME says) and
    the data that shows earlier use are the test's own folders, never this account's. A source
    checkout now needs a licence unless told otherwise, as every installed copy does: tests run
    unlicensed unless they are about licensing (those clear the bypass themselves). The switch is in
    eli.licensing.activation._OVERRIDES: no copy of ELI reads it from the environment."""
    from eli.licensing import trial as _trial

    monkeypatch.setattr(_trial, "_fixed_marker_dirs", lambda: [tmp_path / "licence-fixed"])
    monkeypatch.setattr(_trial, "_default_data_dirs", lambda: [tmp_path / "licence-data"])
    from eli.licensing import activation as _activation

    monkeypatch.setitem(_activation._OVERRIDES, "ELI_LICENSE_BYPASS", "1")
    from eli.licensing import integrity as _integrity

    _integrity.problems.cache_clear()
    yield
    _integrity.problems.cache_clear()


@pytest.fixture(autouse=True)
def _tests_never_launch_apps(monkeypatch, request):
    """A test that reached the real launcher started Spotify on the developer's machine and played
    a song, and an OPEN_APP test started Firefox; with no display they still spawn the process.
    Tests that need a launch stub the launcher they are about; a test of the launcher itself, which
    runs a harmless program, says so with the launches_apps marker."""
    if request.node.get_closest_marker("launches_apps"):
        return
    monkeypatch.setattr("eli.execution.media_runtime.open_spotify",
                        lambda: "Could not open Spotify: tests never launch it")
    monkeypatch.setattr("eli.execution.effectors.system_helpers.open_app_with_timeout",
                        lambda argv, timeout=30: {"ok": False, "error": "tests never launch apps", "argv": argv})
    monkeypatch.setattr("eli.system.portable_app_control._popen", lambda args: False)


@pytest.fixture(autouse=True)
def _no_repair_offer_from_an_earlier_test():
    """Each test starts with no install offer waiting and no failure on record. The launcher stub
    above makes OPEN_APP fail, and where the app is not installed (a CI runner) that failure left an
    offer waiting for five minutes: a later test's "yes", "no" or "get the news at 7am" was read as
    the answer to it, so those tests passed on a machine that has the apps and failed on the runner.
    Nor with what an earlier test's replies left open (pending_proposal's files: "yes" confirming the
    listed steps left them, and a briefing left its offer) or anyone in ELI's rooms (the world's
    presence file, left by a test of the model waiting for a body): a message is read differently
    while something is open or someone is present. Nor with the proactive daemon's thread an earlier test
    started (the engine's lifecycle and the window start it) still working: it reviewed the lessons on a
    later test's stores and opened the one that test was about to open. The daemon itself keeps its
    state; start_daemon gives it a new thread."""
    pd = sys.modules.get("eli.planning.proactive_daemon")
    if pd is not None and pd._daemon_thread is not None and pd._daemon_thread.is_alive():
        pd._daemon.stop()
        pd._daemon_thread.join()
        pd._daemon_thread = None
    gr = sys.modules.get("eli.runtime.grounded_remediation")
    pp = sys.modules.get("eli.runtime.pending_proposal")
    body = sys.modules.get("eli.world.embodiment")
    if gr is not None:
        gr.clear_pending()
        gr._LAST_FAILURE = None
    if pp is not None:
        pp._path_of(pp._DESKTOP).unlink(missing_ok=True)
        shutil.rmtree(pp._path_of(pp._ELIS_OWN).parent, ignore_errors=True)
    if body is not None:
        body._presence_files()[0].unlink(missing_ok=True)
    if gr is not None or pp is not None or body is not None:
        # Clearing them resolved the data folder before the test chose its own; forget that.
        from tests._state_env import _forget_resolved_paths
        _forget_resolved_paths()


# Python's cycle collector runs on whichever thread is allocating when it falls due. A QTextDocument a
# test laid out on the main thread, kept in a reference cycle by its frame, was freed by a later test's
# worker thread; Qt stops a timer from another thread without a word, so its layout timer stayed on the
# main thread's event loop and the next processEvents fired it at freed memory (the run died at 90%).
# What a collection on another thread finds is kept, and freed on the main thread when the test ends.
_FOUND_OFF_MAIN: list = []           # (generation, objects) of each collection on another thread
_BEFORE_COLLECTING = {"garbage": 0, "debug": 0}


def _kept_for_the_main_thread(phase, info):
    if threading.current_thread() is threading.main_thread():
        return
    if phase == "start":
        _BEFORE_COLLECTING.update(garbage=len(gc.garbage), debug=gc.get_debug())
        gc.set_debug(_BEFORE_COLLECTING["debug"] | gc.DEBUG_SAVEALL)
        return
    gc.set_debug(_BEFORE_COLLECTING["debug"])
    found = gc.garbage[_BEFORE_COLLECTING["garbage"]:]
    del gc.garbage[_BEFORE_COLLECTING["garbage"]:]
    if found:
        _FOUND_OFF_MAIN.append((info["generation"], found))


gc.callbacks.append(_kept_for_the_main_thread)


def free_on_the_main_thread() -> None:
    batches = []
    while _FOUND_OFF_MAIN:
        batches.append(_FOUND_OFF_MAIN.pop())
    if batches:
        oldest = min(2, 1 + max(generation for generation, _ in batches))   # what is kept moves up one
        del batches
        gc.collect(oldest)


@pytest.fixture(autouse=True)
def _what_another_thread_collected_is_freed_on_the_main_thread():
    yield
    free_on_the_main_thread()


@pytest.fixture
def x_display(monkeypatch):
    """A real X server of the test's own (Xvfb) as the display, an X11 session: xdotool and pyautogui act
    on it, never on this machine's desktop. Skipped where Xvfb or xdotool is not installed (CI has both)."""
    if not (shutil.which("Xvfb") and shutil.which("xdotool")):
        pytest.skip("needs Xvfb and xdotool")
    from tests._x_display import XDisplay
    shown = XDisplay()
    monkeypatch.setenv("DISPLAY", shown.name)
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    yield shown
    shown.close()


@pytest.fixture
def session_bus(monkeypatch):
    """A D-Bus session bus of the test's own with MPRIS players on it (`session_bus.player(...)`):
    playerctl and dbus-send reach them, never this machine's players. Skipped without dbus-daemon and
    playerctl (CI has both)."""
    if not (shutil.which("dbus-daemon") and shutil.which("playerctl")):
        pytest.skip("needs dbus-daemon and playerctl")
    pytest.importorskip("dbus_fast")
    from tests._session_bus import SessionBus
    bus = SessionBus()
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", bus.address)
    yield bus
    bus.close()


@pytest.fixture
def running_program(tmp_path):
    """Start a real program under a given name, as an app's process shows to ps and psutil: a Python script
    of that name (a copy of sleep is not sleep where coreutils is one program for every tool). Returned once
    it runs under that name; all are stopped after the test."""
    import psutil
    import time
    started = []

    def run(name: str):
        program = tmp_path / "programs" / name
        program.parent.mkdir(exist_ok=True)
        program.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(600)\n")
        program.chmod(0o755)
        started.append(subprocess.Popen([str(program)]))
        end = time.monotonic() + 30
        while time.monotonic() < end and started[-1].poll() is None:
            try:
                if psutil.Process(started[-1].pid).name() == name:
                    return started[-1]
            except psutil.Error:
                pass
            time.sleep(0.05)
        raise RuntimeError(f"{name} did not start: exit {started[-1].poll()}")
    yield run
    for proc in started:
        proc.kill()
        proc.wait()


class _Programs:
    """What only_programs set up: `bin` (the whole PATH) and what the kept stand-ins were run with."""

    def __init__(self, root):
        self.bin, self.log = root / "bin", root / "ran.log"

    def ran(self) -> list:
        """Each kept stand-in's run, as [name, arg, ...]."""
        return [line.split("\x1f") for line in self.log.read_text().splitlines()] if self.log.exists() else []


@pytest.fixture
def only_programs(tmp_path, monkeypatch):
    """only_programs(real=(...), kept=(...)): PATH holds the real programs named and stand-ins that keep the
    arguments they are run with, and nothing else; HOME and the XDG folders are the test's own, so no app,
    browser or player of this machine can start."""
    def make(*, real=(), kept=()):
        progs = _Programs(tmp_path / "only-programs")
        progs.bin.mkdir(parents=True)
        for name in real:
            found = shutil.which(name)
            if not found:
                pytest.skip(f"needs {name}")
            os.symlink(found, progs.bin / name)
        for name in kept:
            stand_in = progs.bin / name
            stand_in.write_text(f"#!/bin/sh\n{{ printf '%s' '{name}'; for a in \"$@\"; do printf '\\037%s' \"$a\"; done; "
                                f"echo; }} >> '{progs.log}'\n")
            stand_in.chmod(0o755)
        monkeypatch.setenv("PATH", str(progs.bin))
        for var, sub in (("HOME", "home"), ("XDG_DATA_HOME", "home/.local/share"), ("XDG_CONFIG_HOME", "home/.config"),
                         ("XDG_DATA_DIRS", "share")):
            (tmp_path / sub).mkdir(parents=True, exist_ok=True)
            monkeypatch.setenv(var, str(tmp_path / sub))
        return progs
    return make


@pytest.fixture
def x_desktop(x_display, monkeypatch, tmp_path):
    """x_display with a window manager (openbox), so wmctrl and the desktop's window rules work as on a
    real X11 desktop. Installed apps are only the ones a test writes into `x_display.apps`. Skipped where
    openbox or wmctrl is not installed (CI has both)."""
    if not (shutil.which("openbox") and shutil.which("wmctrl")):
        pytest.skip("needs openbox and wmctrl")
    x_display.start_window_manager()
    x_display.apps = tmp_path / "share" / "applications"
    x_display.apps.mkdir(parents=True)
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "share"))
    return x_display


@pytest.fixture
def workspace():
    """A throwaway folder inside the project, for tests of code that only writes inside it (FIX_FILE,
    the patch-set engine and self-repair refuse a path outside it): in this run's sandbox, which is
    in the checkout. It was the checkout's own artifacts/, written by every such test."""
    import shutil
    import tempfile
    SANDBOX.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix="workspace_", dir=str(SANDBOX)))
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def source_tree(workspace, monkeypatch):
    """A throwaway ELI source tree, made ELI's source root for the test (ELI_SOURCE_ROOT, which
    paths.source_root() reads): what examines, patches, imports or runs the tests of ELI's own source
    (the code examiner, self-improvement, the autopilot debugger, the test generator) works on it. Its
    tests wrote their probe modules into the checkout's eli/ and tests/ and removed them after. It has
    what a source tree is known by (eli/ with its cognition and gui folders), a tests/ folder, and a
    pytest.ini of its own, so a test run in it is rooted there and reads none of the checkout's conftests."""
    from eli.core import paths
    for folder in ("eli/cognition", "eli/gui", "tests"):
        (workspace / folder).mkdir(parents=True)
    (workspace / "eli" / "__init__.py").write_text("", encoding="utf-8")
    (workspace / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    monkeypatch.setenv("ELI_SOURCE_ROOT", str(workspace))
    paths.source_root.cache_clear()
    root = paths.source_root()
    assert root == workspace.resolve(), root
    yield root
    monkeypatch.delenv("ELI_SOURCE_ROOT", raising=False)
    paths.source_root.cache_clear()


@pytest.fixture
def temp_db(tmp_path):
    db_path = tmp_path / "test_user.sqlite3"
    yield db_path
    if db_path.exists():
        db_path.unlink()

@pytest.fixture
def memory_instance(temp_db):
    from eli.memory import Memory
    return Memory(db_path=temp_db)

@pytest.fixture
def quiet_gpu_sources(monkeypatch):
    """A machine whose every GPU source (nvidia-smi and the NVIDIA kernel driver, the Linux device
    scan, rocm-smi, DXGI, macOS's registry and system_profiler, llama.cpp's device list) reports
    nothing, with detection's cache cleared. A test then gives one source something to say."""
    import eli.core.hardware_profile as hp
    monkeypatch.setattr(hp, "nvidia_smi_path", lambda: None)
    monkeypatch.setattr(hp, "_nvidia_driver_loaded", lambda: False)
    monkeypatch.setattr(hp, "_linux_drm_gpus", lambda: [])
    monkeypatch.setattr(hp, "_windows_dxgi_adapters", lambda software=False: None)
    monkeypatch.setattr(hp, "_macos_gpus", lambda: [])
    monkeypatch.setattr(hp, "_macos_accelerators", lambda: None)
    monkeypatch.setattr(hp, "_llama_cpp_cards", lambda: None)
    monkeypatch.setattr(hp, "_lspci_name_for_pci_addr", lambda addr: "")
    monkeypatch.setattr(hp.shutil, "which", lambda name: None)
    monkeypatch.setattr(hp, "_DETECT_HW_CACHE", None)
    return hp

@pytest.fixture(scope="session")
def small_chat_model():
    """ELI_MODEL_PATH if set, else the smallest GGUF in models/ that carries a chat template (a chat
    model; projectors and embedders carry none, and a file's name is no guide). None when there is none."""
    import glob
    env = os.environ.get("ELI_MODEL_PATH")
    if env and os.path.exists(env):
        return env
    from eli.cognition.model_load_diagnostics import gguf_metadata
    found = sorted((os.path.getsize(g), g) for g in glob.glob(str(ROOT / "models" / "**" / "*.gguf"), recursive=True)
                   if (gguf_metadata(g) or {}).get("tokenizer.chat_template"))
    return found[0][1] if found else None


@pytest.fixture
def machine_gpu(monkeypatch):
    """This machine's own cards, for a test about them (the installed GPU pack): the run hides them."""
    if _MACHINE_CUDA_DEVICES is None:
        monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    else:
        monkeypatch.setenv("CUDA_VISIBLE_DEVICES", _MACHINE_CUDA_DEVICES)


@pytest.fixture
def gpu_offload_runtime(monkeypatch):
    """A llama.cpp that can offload to a GPU but gives no device list to plan with, so sizing takes the
    fit path. Real llama.cpp answers for the machine running the tests (none on CI, the developer's
    card here), so a sizing test names the runtime it is about."""
    import eli.core.hardware_profile as hp
    from eli.core import load_plan
    monkeypatch.setattr(hp, "_llama_gpu_offload_available", lambda: True)
    monkeypatch.setattr(load_plan, "devices", lambda: [])
    return hp

# FIX: Force persistence gate to allow all memory writes in tests
@pytest.fixture(autouse=True)
def allow_all_persistence():
    with patch("eli.runtime.persistence_gate.should_store_memory_text", return_value=True), \
         patch("eli.runtime.persistence_gate.should_store_conversation_turn", return_value=True):
        yield

# Force persistence gate to allow all memory writes during tests
@pytest.fixture(autouse=True, scope="function")
def force_persistence_gate():
    with patch("eli.memory.memory._eli_should_store_memory_text", None), \
         patch("eli.memory.memory._eli_should_store_conversation_turn", None):
        yield


# Production code writes ELI_* variables straight into os.environ (save_settings pins ELI_MODEL_PATH, for
# one), which monkeypatch cannot see, so they outlived the test that caused them and skewed later ones.
@pytest.fixture(autouse=True, scope="function")
def restore_eli_environment():
    before = {k: v for k, v in os.environ.items() if k.startswith("ELI_")}
    yield
    for k in [k for k in os.environ if k.startswith("ELI_") and k not in before]:
        os.environ.pop(k, None)
    for k, v in before.items():
        if os.environ.get(k) != v:
            os.environ[k] = v
    # Path resolvers are lru_cached; a test that pointed them at a temp tree must not decide for the next one.
    try:
        from eli.core import paths as _paths
        for _fn in vars(_paths).values():
            if hasattr(_fn, "cache_clear"):
                _fn.cache_clear()
    except Exception:
        pass


# gguf_inference keeps the loaded model in module globals; a test that runs the real
# load_model() leaves a Mock there for the whole session. Reset it after every test.
@pytest.fixture(autouse=True, scope="function")
def reset_gguf_inference_globals():
    yield
    try:
        import eli.cognition.gguf_inference as _ggi
        _ggi._llm = None
        _ggi._live_runtime_override = None
        _ggi._load_failed = False
        _ggi._last_error = None
        if "_live_runtime_params" in vars(_ggi):
            _ggi._live_runtime_params = None
    except Exception:
        pass


# Whatever escapes the sandbox anyway (a path built by hand, a new store, a test that rewrites a
# document) is caught: the whole checkout is listed before the session and compared after it, and
# every file created, changed or deleted there, and every folder made there, is named, with the test
# that did it. It fails the run in CI and with ELI_TEST_STRICT_ISOLATION=1; otherwise it is only
# reported, since a copy of ELI running from this checkout (ELI's own RUN_TESTS) writes its state
# while the tests run. Only ELI's state folders (artifacts/, config/, models/ and the like) were
# watched, so a test that wrote the capability manifest at the checkout's root, or rewrote a
# blueprint, passed unseen. Not watched: the run's own sandbox, git's folder, the interpreter's
# bytecode, a Python environment kept in the checkout (a developer's .venv), and what the run was
# asked to write (--junitxml, --basetemp, pytest's cache, a coverage file). The eval's throwaway
# copies of ELI are made in this run's sandbox (tools/eval/eli_driver.sandbox_parent), and one made in
# the checkout's artifacts/_eval_sandbox is removed with its folder, so that folder is watched too.
FOLDER = "folder"


def _own_state() -> dict:
    """Every file (its modification time and size) and folder in this checkout, but what is not watched."""
    seen = {}
    for dirpath, dirnames, filenames in os.walk(ROOT):
        here = Path(dirpath)
        kept = []
        for name in dirnames:
            path = here / name
            if name in (".git", "__pycache__") or path == SANDBOX or (path / "pyvenv.cfg").is_file():
                continue
            kept.append(name)
            seen[path] = FOLDER
        dirnames[:] = kept
        for name in filenames:
            if name == ".git":                          # a worktree's pointer to its repository
                continue
            try:
                info = (here / name).lstat()
            except OSError:
                continue
            seen[here / name] = (info.st_mtime_ns, info.st_size)
    return seen


def _written_since(before: dict, asked=()) -> list:
    """What in this checkout was written, made or deleted since `before` (_own_state), each a path
    relative to the checkout, with the test that did it where the audit hook saw it; and what the hook
    saw written that is as it was by now (written and removed again, opened for writing). `asked`: paths
    the run was asked to write, with what is under them."""
    asked = tuple(Path(a).resolve() for a in ((asked,) if isinstance(asked, (str, Path)) else asked))

    def _not_watched(path: Path) -> bool:
        resolved = path.resolve()
        return any(resolved == a or a in resolved.parents for a in asked) or any(
            (d / "pyvenv.cfg").is_file() or d.name == ".git" for d in path.parents if ROOT in d.parents)

    now = _own_state()
    out, named = [], set()
    for path in sorted(set(before) | set(now)):
        was, is_ = before.get(path), now.get(path)
        if was == is_ or _not_watched(path):
            continue
        rel = str(path.relative_to(ROOT)) + ("/" if FOLDER in (was, is_) else "")
        by = _WRITTEN_BY.get(os.path.realpath(path)) or _WRITTEN_BY.get(os.path.abspath(path))
        named |= {os.path.realpath(path), os.path.abspath(path)}
        what = "deleted" if is_ is None else ("made" if FOLDER in (was, is_) else "written")
        out.append(f"{rel} ({what} by {by})" if by else (f"{rel} (deleted)" if is_ is None else rel))
    root = ROOT.resolve()                              # the hook notes real paths
    for written, by in _WRITTEN_BY.items():
        path = Path(written)
        if written in named or root not in path.parents or _not_watched(path):
            continue
        what = "opened for writing" if os.path.lexists(path) else "written and removed again"
        out.append(f"{path.relative_to(root)} ({what} by {by})")
    return sorted(out)


# Which test first wrote, made, moved or deleted each path in this checkout outside the sandbox (an
# audit hook), so the report names it, and so a write undone before the run ended (a probe module
# written into eli/ and removed again) is named too: comparing the checkout before and after cannot
# see one. The hook sees this process only; what a program a test starts leaves is in the comparison.
_WRITTEN_BY: dict = {}
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_WATCHED = str(ROOT.resolve())


def _note_written(event, args) -> None:
    if event == "open":
        if len(args) < 3 or args[0] is None or isinstance(args[0], int):
            return
        mode, flags = args[1], args[2]
        if isinstance(mode, str):
            if not any(c in mode for c in "wax+"):
                return
        elif not (isinstance(flags, int) and flags & _WRITE_FLAGS):
            return
        targets = [(args[0], None)]
    elif event in ("os.mkdir", "os.remove", "os.rmdir", "shutil.rmtree") and args:
        # (path, [mode,] dir_fd): a name relative to an open folder, as shutil.rmtree removes by
        targets = [(args[0], args[-1] if len(args) > 1 else None)]
    elif event == "os.rename":                         # os.replace too: (src, dst, src_dir_fd, dst_dir_fd)
        targets = [(args[0], args[2] if len(args) > 2 else None), (args[1], args[3] if len(args) > 3 else None)]
    elif event == "sqlite3.connect" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        # a writable connection can write the file and its journal; a read-only one cannot
        database = os.fsdecode(args[0])
        if database.startswith("file:"):
            database, _, query = database[5:].partition("?")
            if "mode=ro" in query or "immutable=1" in query:
                return
        if database in ("", ":memory:"):
            return
        targets = [(database, None)]
    else:
        return
    for target, dir_fd in targets:
        if target is None or isinstance(target, int):
            continue
        try:
            name = os.fsdecode(target)
            if isinstance(dir_fd, int) and not os.path.isabs(name):
                name = os.path.join(os.readlink(f"/proc/self/fd/{dir_fd}"), name)
            path = os.path.realpath(name)
        except (TypeError, ValueError, OSError):
            continue
        if not (path == _WATCHED or path.startswith(_WATCHED + os.sep)):
            continue
        sandbox = str(SANDBOX.resolve())
        if path == sandbox or path.startswith(sandbox + os.sep) or (os.sep + "__pycache__") in path:
            continue
        if event == "os.mkdir" and os.path.isdir(path):
            continue                                   # asking for a folder that is there changes nothing
        if event in ("os.remove", "os.rmdir", "shutil.rmtree") and not os.path.lexists(path):
            continue                                   # nor removing what is not there
        _WRITTEN_BY.setdefault(path, os.environ.get("PYTEST_CURRENT_TEST", "collection").split(" ")[0])


sys.addaudithook(_note_written)
_STATE_BEFORE = _own_state()


@pytest.fixture(autouse=True, scope="function")
def measurements_stay_on_this_machine(monkeypatch, tmp_path):
    """What ELI measured on this machine (GPU headroom, whisper's and the GPU voice's footprints) is never read or written
    by a test: a report test read this machine's 108 MB for Qwen3.6 once a real llama.cpp was loaded.
    Nor what one test measured for the next: a generation's decode speed is kept process-wide
    (model_tier), and a slow one recorded by an earlier test cut a later self-consistency test's
    samples from 3 to 2 in the full run, while the test passed on its own."""
    from eli.core import load_plan, model_tier
    from eli.perception import gpu_room
    monkeypatch.setattr(load_plan, "_headroom_file", lambda: tmp_path / "gpu_headroom.json")
    monkeypatch.setattr(load_plan, "_watch", {})
    monkeypatch.setattr(gpu_room, "_table", lambda name: tmp_path / f"{name}.json")
    monkeypatch.setattr(model_tier, "_speed_ema", 0.0)


# ── What the run wrote outside its sandbox ───────────────────────────────────
# (The results document RUN_TESTS, the scheduled audit and the test review read is written by
# tools/run_test_report.py, not here.)
def pytest_sessionfinish(session, exitstatus):
    asked = [p for p in (session.config.getoption("xmlpath", None),             # --junitxml
                         session.config.getoption("basetemp", None)) if p]
    try:
        asked.append(session.config.rootpath / session.config.getini("cache_dir"))   # pytest's own cache
    except (ValueError, KeyError):
        pass                                                                       # -p no:cacheprovider
    if session.config.pluginmanager.hasplugin("_cov"):                             # --cov's data file
        asked.append(Path(os.environ.get("COVERAGE_FILE") or ".coverage").resolve())
    escaped = _written_since(_STATE_BEFORE, asked)
    if escaped:
        print(f"\n[conftest] TEST ISOLATION BREACH: {len(escaped)} files or folders in this checkout were "
              "written, made or deleted during the run:", *escaped, sep="\n  ")
        if os.environ.get("CI") or os.environ.get("ELI_TEST_STRICT_ISOLATION"):
            session.exitstatus = pytest.ExitCode.TESTS_FAILED

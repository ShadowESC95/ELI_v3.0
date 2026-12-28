"""Regression locks for AppImage/portable install failures (v2.3.94).

Failures observed on fresh Linux portable/AppImage installs (low-RAM laptops):
  - read-only writes under AppImage mount
  - DB at ~/.local/share/eli/ instead of ELI_v3
  - memories.value column missing on upgraded DBs
  - capability snapshot written into the bundle
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path


def test_frozen_data_and_config_dirs_use_eli_v3(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("ELI_DATA_DIR", raising=False)
    monkeypatch.delenv("ELI_CONFIG_DIR", raising=False)
    monkeypatch.delenv("ELI_PROJECT_ROOT", raising=False)
    # the per-path overrides the test run sets would hide the frozen layout
    monkeypatch.delenv("ELI_PERSONA_AUTO_PATH", raising=False)
    monkeypatch.delenv("ELI_NOTEBOOK_DIR", raising=False)

    from eli.core import paths

    paths.data_dir.cache_clear()
    paths.config_dir.cache_clear()

    root = paths.project_root()
    assert root.name == "ELI_v3"
    assert paths.data_dir() == root / "artifacts"
    assert paths.config_dir() == root / "config"
    assert paths.persona_auto_path() == root / "config" / "persona.auto.txt"


def test_frozen_project_root_rejects_read_only_explicit_env(tmp_path, monkeypatch):
    import os

    read_only = tmp_path / "readonly_mount"
    read_only.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("ELI_PROJECT_ROOT", str(read_only))
    monkeypatch.delenv("ELI_DATA_DIR", raising=False)   # ensure_install_env() pins it at import
    os.chmod(read_only, 0o555)

    from eli.core import paths

    paths.data_dir.cache_clear()

    resolved = paths.project_root()
    assert resolved.name == "ELI_v3"
    assert paths.data_dir().is_relative_to(resolved)


def test_capability_sync_state_dir_is_writable_when_frozen(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("ELI_DATA_DIR", str(tmp_path / "artifacts"))

    from eli.core import paths
    from eli.runtime.capability_sync import CapabilitySync

    paths.data_dir.cache_clear()
    sync = CapabilitySync(repo_root=tmp_path / "bundle")
    state = sync._state_dir()
    assert state == tmp_path / "artifacts" / "runtime"
    state.mkdir(parents=True, exist_ok=True)
    probe = state / ".write_probe"
    probe.write_text("ok", encoding="utf-8")
    assert probe.read_text(encoding="utf-8") == "ok"


def test_memory_schema_adds_value_column_on_legacy_db(tmp_path):
    db = tmp_path / "user.sqlite3"
    conn = sqlite3.connect(str(db))
    conn.execute(
        """
        CREATE TABLE memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL,
            text TEXT,
            content TEXT
        )
        """
    )
    conn.commit()

    from eli.memory.memory import _ensure_full_memory_schema, _ensure_profile_schema

    _ensure_full_memory_schema(conn)
    _ensure_profile_schema(conn)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(memories)")}
    assert "value" in cols

    conn.execute(
        "INSERT INTO memories (ts, text, value) VALUES (?, ?, ?)",
        (1.0, "hello", "world"),
    )
    conn.commit()
    row = conn.execute("SELECT value FROM memories WHERE id=1").fetchone()
    assert row[0] == "world"
    conn.close()


# A frozen build copies its eli/ source into the user's data folder and runs it from there. The copy
# was keyed on the version alone, so a second build under the same number (a dry run, a release
# rebuilt under its tag) found the first one's copy and ran the old code.
ROOT = Path(__file__).resolve().parents[1]


def test_the_build_records_its_source():
    spec = (ROOT / "ELI.spec").read_text(encoding="utf-8")
    assert "build_stamp.txt" in spec and '"rev-parse", "HEAD"' in spec


# ---- v3's folders are v3's alone ----------------------------------------------------------------

def test_installed_v3_uses_its_own_folders_not_generic_eli(tmp_path, monkeypatch):
    """An installed (not packaged, not a git checkout) v3 keeps everything under the same ELI_v3 root
    as the packaged app. It used to use ~/.local/share/eli, ~/.config/eli and ~/.cache/eli, which
    other ELI versions use too."""
    from eli.core import paths
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    for k in ("ELI_DATA_DIR", "ELI_CONFIG_DIR", "ELI_CACHE_DIR", "ELI_PROJECT_ROOT"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setattr(paths, "_is_dev_mode", lambda: False)
    for f in (paths.data_dir, paths.config_dir, paths.cache_dir):
        f.cache_clear()
    try:
        root = tmp_path / "share" / "ELI_v3"
        assert paths.data_dir() == root / "artifacts"
        assert paths.config_dir() == root / "config"
        assert paths.cache_dir() == root / "cache"
    finally:
        for f in (paths.data_dir, paths.config_dir, paths.cache_dir):
            f.cache_clear()


def test_adopt_legacy_file_copies_once_and_leaves_the_old_one(tmp_path, monkeypatch):
    from eli.core.paths import adopt_legacy_file
    monkeypatch.setenv("HOME", str(tmp_path))
    old = tmp_path / ".eli" / "labs_notebook.json"
    old.parent.mkdir()
    old.write_text('{"a": 1}', encoding="utf-8")
    own = tmp_path / "ELI_v3" / "artifacts" / "labs" / "labs_notebook.json"
    assert adopt_legacy_file(own, "~/.eli/labs_notebook.json") == own
    assert own.read_text(encoding="utf-8") == '{"a": 1}' and old.exists()
    own.write_text('{"a": 2}', encoding="utf-8")
    adopt_legacy_file(own, "~/.eli/labs_notebook.json")  # never copied over again
    assert own.read_text(encoding="utf-8") == '{"a": 2}'


def test_no_code_writes_to_generic_or_relative_eli_paths():
    """Every file v3 keeps is under its own folders (eli.core.paths). Generic home locations
    (~/.eli, ~/.eli_*, ~/.config/eli, ~/.cache/eli, ~/.local/share/eli) belong to no single version,
    a relative artifacts/... path lands in whatever folder ELI was started from, and an eli_... name
    in the temp folder is shared with every other ELI version running beside it."""
    import re
    root = Path(__file__).resolve().parents[1]
    bad = re.compile(
        r"Path\.home\(\)\s*/\s*[\"']\.eli\b(?!-v3-)|[\"']\.eli_[a-z_]+[\"']|"
        r"Path\.home\(\)\s*/\s*[\"']\.(?:config|cache)[\"']\s*/\s*[\"']eli[\"']|"
        r"[\"']\.(?:config|cache)/eli\b|share/eli[\"'/]|share[\"']\s*/\s*[\"']eli[\"']|"
        r"user_(?:data|config|cache)_dir\(\s*[\"']eli[\"']|"
        r"Path\(\s*[\"']artifacts(?:[\"'/])|"
        r"gettempdir\(\).*[\"']eli[_-]")  # a temp file is named with eli.core.paths.temp_path
    import ast
    found = []
    for base in ("eli", "api"):
        for f in (root / base).rglob("*.py"):
            if "tests" in f.parts:
                continue
            text = f.read_text(encoding="utf-8", errors="ignore")
            doc_lines = set()  # docstrings may describe an old path; only code counts
            try:
                for node in ast.walk(ast.parse(text)):
                    body = getattr(node, "body", None)
                    if isinstance(body, list) and body and isinstance(body[0], ast.Expr) \
                            and isinstance(getattr(body[0], "value", None), ast.Constant) \
                            and isinstance(body[0].value.value, str):
                        doc_lines.update(range(body[0].lineno, body[0].end_lineno + 1))
            except SyntaxError:
                pass
            for i, line in enumerate(text.splitlines(), 1):
                code = line.split("#", 1)[0]
                if i not in doc_lines and bad.search(code) and "adopt_legacy_file(" not in code:
                    found.append(f"{f.relative_to(root)}:{i}: {line.strip()[:100]}")
    assert not found, "generic or relative paths:\n" + "\n".join(found)


def test_the_packaged_apps_path_check_runs_against_the_code_it_ships_with(tmp_path):
    """The frozen app's launch selftest checks every place it writes is outside the read-only bundle.
    It read persona._PERSONA_AUTO_FILE, a constant 3.0.159 replaced with persona.auto_path(), so every
    packaged build failed its launch on all three systems - and nothing outside a frozen build ran the
    check. Here it runs as the packaged app runs it (sys.frozen set, a bundle folder of its own)."""
    import os
    import subprocess
    from tests._state_env import state_env
    repo = Path(__file__).resolve().parents[1]
    entry = repo / "packaging" / "pyinstaller" / "eli_entry.py"
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    code = ("import importlib.util, sys; sys.frozen = True; sys._MEIPASS = sys.argv[2]; "
            "s = importlib.util.spec_from_file_location('eli_entry', sys.argv[1]); "
            "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); m._assert_paths_outside_bundle()")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env.update(state_env(tmp_path / "state"), HOME=str(tmp_path / "home"), QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, "-c", code, str(entry), str(bundle)], cwd=str(repo), env=env,
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    assert out.returncode == 0, (out.stdout + out.stderr)[-2000:]


def test_the_mac_app_leaves_out_yaras_own_openssl():
    """A macOS app built with yara-python (ELI v2.5.40, from the same dependency set) stopped at launch: yara's own
    libcrypto.3.dylib was bound to
    Python's _ssl through OpenCV's libssl ("Symbol not found: _CRYPTO_calloc"). The macOS build
    leaves yara out; the security scan then reports it as not installed."""
    spec = (ROOT / "ELI.spec").read_text(encoding="utf-8")
    darwin = spec.split('if sys.platform == "darwin":\n    # yara-python', 1)
    assert len(darwin) == 2 and 'excludes.append("yara")' in darwin[1].split("\n\n", 1)[0]
    assert spec.index('excludes.append("yara")') < spec.index("a = Analysis("), "added after the list is used"


def _packaging(folder, name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, ROOT / "packaging" / folder / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _mac_plist():
    return _packaging("pyinstaller", "macos_info_plist")


def _mac_program(cpu, macos):
    """The first bytes of a macOS library: its header and the load command that names the macOS it was built for."""
    import struct
    build = struct.pack("<IIIIII", 0x32, 24, 1, macos[0] << 16 | macos[1] << 8, 26 << 16, 0)
    return struct.pack("<IiiIIIII", 0xFEEDFACF, {"x86_64": 0x01000007, "arm64": 0x0100000C}[cpu], 0, 6, 1, len(build), 0, 0) + build


def test_a_mac_app_is_published_only_for_the_macs_it_opens_on(tmp_path, monkeypatch):
    """3.0.199's .dmg: "not supported on this Mac" at the first double-click on an Intel Mac. All 549 programs in it
    were for Apple chips, its engine was built for macOS 26, and it said it ran on macOS 12."""
    import plistlib
    import struct
    check = _packaging("macos", "app_check")
    app = tmp_path / "ELI.app"
    libs = app / "Contents" / "Frameworks"
    (libs / "faiss" / "__dot__dylibs").mkdir(parents=True)
    says = app / "Contents" / "Info.plist"
    monkeypatch.setenv("MACOSX_DEPLOYMENT_TARGET", "15.0")
    says.write_bytes(plistlib.dumps(_mac_plist().info_plist("ELI", "1.2.3")))
    (libs / "faiss" / "__dot__dylibs" / "libomp.dylib").write_bytes(_mac_program("arm64", (15, 0)))
    both = [_mac_program("x86_64", (11, 0)), _mac_program("arm64", (11, 0))]
    (libs / "both.so").write_bytes(struct.pack(">II", 0xCAFEBABE, 2) + b"".join(
        struct.pack(">iiIII", c, 0, 4096 * (i + 1), len(both[i]), 12) for i, c in enumerate((0x01000007, 0x0100000C)))
        .ljust(4088, b"\0") + both[0].ljust(4096, b"\0") + both[1])
    (libs / "Readme.class").write_bytes(b"\xca\xfe\xba\xbe\x00\x00\x00\x41" + b"\0" * 64)
    assert dict(check.programs(app)) == {"Contents/Frameworks/both.so": {"x86_64": (11, 0), "arm64": (11, 0)},
                                         "Contents/Frameworks/faiss/__dot__dylibs/libomp.dylib": {"arm64": (15, 0)}}
    assert "arm64 only, not x86_64" in check.refused(app, "x86_64", (14, 0), {})[0]
    assert "macOS 15.0, newer than 14.0" in check.refused(app, "arm64", (14, 0), {})[0]
    assert check.refused(app, "arm64", (14, 0), {"faiss/.dylibs/libomp.dylib": (14, 0)}) == ["it says it needs macOS 15.0, not 14.0"]
    assert check.main([str(app), "--arch", "x86_64", "--macos", "14.0"]) == 1
    assert check.main([str(app), "--arch", "arm64", "--macos", "15.0"]) == 0
    assert check.refused(tmp_path / "nothing", "arm64", (14, 0), {})


def test_each_kind_of_mac_has_its_app_and_opens_it_before_the_release():
    """No Mac check ran on an Intel Mac, and none had macOS open the .dmg's app."""
    import yaml
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))
    kinds = {job: {m["kind"]: m["runner"] for m in wf["jobs"][job]["strategy"]["matrix"]["include"]} for job in ("build-macos", "open-macos")}
    assert set(kinds["build-macos"]) == set(kinds["open-macos"]) == {"arm64", "intel"}
    assert all(k["intel"].endswith("-intel") and not k["arm64"].endswith("-intel") for k in kinds.values())
    assert {"build-macos", "open-macos"} <= set(wf["jobs"]["release"]["needs"])
    assert "app_check.py" in (ROOT / "packaging" / "macos" / "build-dmg.sh").read_text(encoding="utf-8")
    assert "open -W" in (ROOT / "packaging" / "macos" / "open_check.sh").read_text(encoding="utf-8")
    from packaging.requirements import Requirement
    intel = {"sys_platform": "darwin", "platform_system": "Darwin", "platform_machine": "x86_64", "python_version": "3.12"}
    pins = [Requirement(ln) for ln in (ROOT / "requirements.lock.txt").read_text(encoding="utf-8").splitlines() if "==" in ln and not ln.startswith("#")]
    held = {p.name: str(p.specifier) for p in pins if p.marker is None or p.marker.evaluate(intel)}
    assert (held["onnxruntime"], held["faiss-cpu"]) == ("==1.23.2", "==1.12.0"), "the last ones with an Intel Mac build"


def test_the_mac_app_gives_a_reason_for_every_protected_resource_its_code_reaches(tmp_path):
    """The app's Info.plist had no NSBluetoothAlwaysUsageDescription, and macOS ends a bundled app that
    starts CoreBluetooth without one: the first Bluetooth scan (Bleak) killed ELI. Every resource the
    shipped code reaches needs its reason, and the build stops on one without."""
    plist = _mac_plist()
    reached = plist.reached(ROOT)
    assert any("bleak" in where for where in reached["NSBluetoothAlwaysUsageDescription"])
    assert plist.missing_usage_keys(ROOT) == {}
    assert plist.unneeded_usage_keys(ROOT) == [], "the app asks for what its code never reaches"
    built = plist.info_plist("ELI", "1.2.3")
    assert all(built.get(key) for key in reached)
    spec = (ROOT / "ELI.spec").read_text(encoding="utf-8")
    for package in plist.SHIPPED_CODE:
        assert f'collect_submodules("{package}")' in spec, "the check reads code the app does not ship"
    assert "info_plist=macos_info_plist.info_plist(APP_NAME, APP_VERSION)" in spec
    assert "macos_info_plist.missing_usage_keys(ROOT)" in spec

    # a new use without its reason is found, with where it is
    shipped = tmp_path / "eli"
    shipped.mkdir()
    (shipped / "places.py").write_text("def where():\n    import CoreLocation\n", encoding="utf-8")
    assert plist.missing_usage_keys(tmp_path, ("eli",)) == {
        "NSLocationUsageDescription": ["eli/places.py:2 imports CoreLocation"],
        "NSLocationWhenInUseUsageDescription": ["eli/places.py:2 imports CoreLocation"]}


def test_the_mac_app_shows_the_products_own_name():
    """Finder and the Dock showed the v3 app as "ELI v2.0": the name was typed into the plist."""
    from eli.gui.branding import APP_NAME
    built = _mac_plist().info_plist("ELI", "1.2.3")
    assert built["CFBundleDisplayName"] == APP_NAME
    assert built["CFBundleName"] == "ELI" and built["CFBundleShortVersionString"] == "1.2.3"


def test_v3_never_calls_itself_eli_v2_in_what_it_shows_or_tells_its_model():
    """v3's own model prompt said it ran "inside the ELI v2.0 project", and its setup wizard said
    "ELI v2.0 — First-time setup" and "Launch ELI v2.0": the old name was typed in. The one place that
    may name ELI v2.0 is the launcher code that tells the two products apart."""
    import ast
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    named = set()
    for folder in ("eli", "api"):
        for path in (root / folder).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                          if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                          and node.body and isinstance(node.body[0], ast.Expr)
                          and isinstance(getattr(node.body[0], "value", None), ast.Constant)}
            for node in ast.walk(tree):
                if (isinstance(node, ast.Constant) and isinstance(node.value, str) and "ELI v2.0" in node.value
                        and id(node) not in docstrings):
                    named.add(path.relative_to(root).as_posix())
    assert named == {"eli/runtime/desktop_launchers.py"}, named


# ── the built app used as a session uses it, before a release ────────────────

USE_CHECK = Path(__file__).resolve().parents[1] / "packaging" / "pyinstaller" / "use_check.py"
_BUILT_APPS = {"build-windows": "./dist/ELI/ELI.exe", "build-macos": "./dist/ELI.app/Contents/MacOS/ELI",
               "build-linux": "./dist/ELI/ELI"}


def test_every_release_build_runs_the_built_app_through_a_session_of_use():
    """The release's --selftest imports modules: nothing loaded a model, spoke or listened before a
    release, and a bundled engine running SSE2 code only, an embedding about 15 times slower than the
    processor allowed, passed it. After the selftest each build runs the built app itself on
    use_check.py, with a speech model fetched for it and a bound on its time."""
    import yaml
    wf = yaml.safe_load((Path(__file__).resolve().parents[1] / ".github" / "workflows" / "release.yml")
                        .read_text(encoding="utf-8"))
    for job, app in _BUILT_APPS.items():
        steps = wf["jobs"][job]["steps"]
        runs = [str(step.get("run") or "") for step in steps]
        selftest = max(i for i, run in enumerate(runs) if f"{app} --selftest" in run)
        fetch = [i for i, run in enumerate(runs) if "Systran/faster-whisper-tiny" in run]
        check = [i for i, run in enumerate(runs) if f"{app} -I packaging/pyinstaller/use_check.py" in run]
        assert fetch and check and selftest < fetch[0] < check[0], job
        step = steps[check[0]]
        assert int(step["timeout-minutes"]) > 0, job
        # its data folder is a temporary one: nothing it writes goes into the app that is packed after it
        assert step["env"]["ELI_PROJECT_ROOT"].startswith("${{ runner.temp }}"), job


def test_every_eli_name_the_use_check_calls_is_one_eli_has():
    """The check runs ELI's own code, not copies of it, so a function it names that ELI renames would
    stop a release at its last step: each name it takes from ELI is held to the code here."""
    import ast
    import importlib
    tree = ast.parse(USE_CHECK.read_text(encoding="utf-8"))
    imported = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "eli":
            for alias in node.names:
                module = importlib.import_module(node.module)
                imported[alias.asname or alias.name] = (getattr(module, alias.name, None)
                                                        or importlib.import_module(f"{node.module}.{alias.name}"))
    used = {(node.value.id, node.attr) for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in imported}
    assert imported and used
    assert not [f"{name}.{attr}" for name, attr in sorted(used) if not hasattr(imported[name], attr)]


def test_a_failed_use_check_ends_with_a_status_and_a_report_that_says_where(tmp_path):
    """A windowed ELI.exe has no console: what the check did, and the error that stopped it, are in
    its report, and the process ends with a status other than 0."""
    import os
    import subprocess
    from tests._state_env import state_env
    repo = Path(__file__).resolve().parents[1]
    report = tmp_path / "report.txt"
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env.update(state_env(tmp_path / "state"), HOME=str(tmp_path / "home"), PYTHONPATH=str(repo),
               ELI_PROJECT_ROOT=str(tmp_path / "root"), ELI_MODELS_DIR=str(tmp_path / "root" / "models"),
               ELI_EMBED_MODEL_PATH=str(tmp_path / "no-embedder.gguf"), CUDA_VISIBLE_DEVICES="")
    out = subprocess.run([sys.executable, str(USE_CHECK), str(tmp_path / "no-whisper"), str(report)], cwd=str(repo),
                         env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    assert out.returncode != 0
    text = report.read_text(encoding="utf-8")
    assert text.splitlines()[0].startswith(sys.platform) and "the embedder did not load" in text
    assert "Traceback" in text

"""Install script regressions — catch fresh-clone failures before users hit them."""
from __future__ import annotations

import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


def test_install_sh_does_not_use_set_e_unsafe_wheel_lookup():
    text = (Path(__file__).resolve().parents[1] / "install.sh").read_text(encoding="utf-8")
    assert "WHEEL=$(ls" not in text, (
        "install.sh must not use WHEEL=$(ls ...) under set -e — ls fails when no wheel exists and aborts the installer"
    )
    assert '_ELI_TARGET=".[full]"' in text and 'install -e "$_ELI_TARGET"' in text


def _wheel_lookup_line() -> str:
    text = (Path(__file__).resolve().parents[1] / "install.sh").read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if line.startswith("WHEEL=") and "$(" in line]
    assert len(lines) == 1, lines
    return lines[0]


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="runs the installer's own shell line")
def test_a_clone_with_no_built_wheel_gets_past_the_wheel_lookup(tmp_path):
    """The guard above looks for one spelling; the line was rewritten with quotes and every
    clone install ended there, exit 2, no message. Run the line itself under set -euo pipefail."""
    script = "set -euo pipefail\nSCRIPT_DIR=%s\n%s\necho \"wheel=[$WHEEL]\"\n"
    empty = subprocess.run(["bash", "-c", script % (shlex.quote(str(tmp_path)), _wheel_lookup_line())],
                           capture_output=True, text=True)
    assert empty.returncode == 0, "the installer would stop here on a fresh clone"
    assert empty.stdout.strip() == "wheel=[]"

    dist = tmp_path / "dist"
    dist.mkdir()
    name = _wheel_lookup_line().split("/dist/", 1)[1].split("*", 1)[0]      # the wheel's name stem
    for version in ("2.9.0", "2.10.0"):
        (dist / f"{name}{version}-py3-none-any.whl").write_text("")
    found = subprocess.run(["bash", "-c", script % (shlex.quote(str(tmp_path)), _wheel_lookup_line())],
                           capture_output=True, text=True)
    assert found.stdout.strip().endswith("2.10.0-py3-none-any.whl]"), found.stdout     # newest, not first


# ── shipped shell scripts must run on the bash every Mac has (3.2) ─────────
def _sh_code():
    """(file, line number, line) for every code line of every shipped shell script."""
    root = Path(__file__).resolve().parents[1]
    try:
        listed = subprocess.run(["git", "-C", str(root), "ls-files", "*.sh"],
                                capture_output=True, text=True, timeout=30)
        names = listed.stdout.split() if listed.returncode == 0 else []
    except (OSError, subprocess.SubprocessError):
        names = []
    files = ([root / n for n in names] if names else
             sorted(p for p in root.rglob("*.sh") if not (_PS1_SKIP_DIRS & set(p.relative_to(root).parts))))
    assert files, "no shell scripts found"
    for path in files:
        if not path.is_file():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if not line.lstrip().startswith("#"):
                yield path.relative_to(root).as_posix(), number, line


def test_shell_scripts_expand_arrays_the_way_the_bash_on_a_mac_accepts():
    """macOS ships bash 3.2, which under `set -u` reads "${ARR[@]}" of an empty array as an unset
    variable. install.sh stopped at its first pip call on every Mac ("_PIP_LINKS[@]: unbound
    variable") and the launcher stopped when started with no arguments. ${ARR[@]+"${ARR[@]}"}
    is the same expansion, accepted empty; ${ARR[*]-} likewise inside a string."""
    plain = re.compile(r'(?<!\+)"\$\{[A-Za-z_][A-Za-z0-9_]*\[@\]\}"|\$\{[A-Za-z_][A-Za-z0-9_]*\[\*\]\}')
    bad = [f"{name}:{number}" for name, number, line in _sh_code() if plain.search(line)]
    assert not bad, f"array expansions bash 3.2 rejects when the array is empty: {bad}"
    assert plain.search('pip install "${LINKS[@]}" x') and plain.search('echo "all: ${LINKS[*]}"')
    assert not plain.search('pip install ${LINKS[@]+"${LINKS[@]}"} x') and not plain.search('"${LINKS[*]-}"')


def test_shell_scripts_use_nothing_newer_than_the_bash_on_a_mac():
    newer = re.compile(r"\b(mapfile|readarray|coproc)\b|\b(declare|local|typeset)\s+-[a-zA-Z]*A\b"
                       r"|\$\{[A-Za-z_][A-Za-z0-9_]*(,,|\^\^)|\|&|&>>|;;&")
    bad = [f"{name}:{number}" for name, number, line in _sh_code() if newer.search(line)]
    assert not bad, f"bash 4 constructs in shipped shell scripts: {bad}"


def test_install_ps1_uses_editable_dot_full_not_scriptdir_subscript():
    text = (Path(__file__).resolve().parents[1] / "install.ps1").read_text(encoding="utf-8")
    assert '$ScriptDir[full]' not in text, "PowerShell treats $ScriptDir[full] as indexing, not pip extras syntax"
    assert '.[$EliExtras]' in text and '$EliExtras = "full"' in text


# ── shipped PowerShell must survive Windows PowerShell 5.1 ─────────────────
# not the shipped tree: dot-folders, virtualenvs, build output
_PS1_SKIP_DIRS = {"venv", "build", "dist", "node_modules", "__pycache__"}


def _ps1_files():
    root = Path(__file__).resolve().parents[1]
    return sorted(p for p in root.rglob("*.ps1")
                  if not any(d.startswith(".") or d in _PS1_SKIP_DIRS for d in p.relative_to(root).parts[:-1]))


def test_shipped_ps1_is_pure_ascii():
    """PS5.1 reads a BOM-less file as the system ANSI codepage, which turns a
    UTF-8 em-dash into a smart quote that closes the enclosing string and
    breaks the script at parse time."""
    bad = {}
    for p in _ps1_files():
        raw = p.read_bytes()
        body = raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw
        offenders = sorted({b for b in body if b > 0x7E or (b < 0x09 and b != 0x00)})
        if offenders:
            bad[p.name] = [hex(b) for b in offenders[:8]]
    assert not bad, f"non-ASCII bytes in shipped PowerShell: {bad}"


def test_shipped_ps1_has_utf8_bom():
    missing = [p.name for p in _ps1_files() if not p.read_bytes().startswith(b"\xef\xbb\xbf")]
    assert not missing, f"PowerShell files missing the UTF-8 BOM: {missing}"


def test_shipped_ps1_uses_crlf_throughout():
    mixed = {}
    for p in _ps1_files():
        raw = p.read_bytes()
        # Counted outside the f-string on purpose: a backslash inside an
        # f-string expression is a SyntaxError before Python 3.12 (PEP 701),
        # and this project still supports 3.11.
        lf, crlf = raw.count(b"\n"), raw.count(b"\r\n")
        if lf != crlf:
            mixed[p.name] = f"{lf} LF vs {crlf} CRLF"
    assert not mixed, f"PowerShell files with mixed line endings: {mixed}"


# ── a print never ends a run ───────────────────────────────────────────────
@pytest.mark.parametrize("stream_encoding", ["cp1252", "cp1252:surrogateescape"])
def test_printing_never_stops_the_program_on_a_stream_that_is_not_unicode(stream_encoding):
    """On Windows any redirected or piped output uses the legacy code page, which has no arrow:
    the installer's shortcut step printed one and died with UnicodeEncodeError whenever its
    output was being read (the graphical installer, a build job). Importing ELI makes the
    streams write "?" for what they cannot show. Windows' own default for such a stream is
    surrogateescape, which raised all the same: a GUI check failed on its first emoji there."""
    root = Path(__file__).resolve().parents[1]
    code = "import eli; print('ready \u2192 \u2713 \U0001F680'); import sys; print('still here', file=sys.stderr)"
    env = dict(__import__("os").environ, PYTHONIOENCODING=stream_encoding, PYTHONPATH=str(root))
    env.pop("PYTHONUTF8", None)
    ran = subprocess.run([sys.executable, "-c", code], capture_output=True, env=env, cwd=str(root))
    assert ran.returncode == 0, ran.stderr.decode("cp1252", "replace")
    assert ran.stdout.decode("cp1252").strip() == "ready ? ? ?"
    without = subprocess.run([sys.executable, "-c", code.replace("import eli; ", "")],
                             capture_output=True, env=env, cwd=str(root))
    assert without.returncode != 0, "the check proves nothing if this stream took the arrow anyway"


def test_the_windows_installer_reports_its_own_result_not_its_last_optional_step_s():
    code = _ps1_code().rstrip()
    assert code.endswith("exit 0"), "a completed install ended with the shortcut step's exit code"
    after_shortcuts = code.split("install_desktop_apps.ps1\"", 1)[1]
    assert after_shortcuts.lstrip().startswith("if ($LASTEXITCODE -ne 0)"), "a failed shortcut step is said, not passed on"


def test_on_windows_pip_is_run_as_a_module_never_as_pip_exe():
    """pip.exe cannot replace itself while it runs, and says so with an error. "Upgrading pip"
    was the installer's first step: it ended there on every Windows Python that came with a pip
    older than the newest one."""
    code = _ps1_code()
    assert "pip.exe" not in code and "$Pip " not in code
    assert "& $PythonVenv -m pip @Arguments" in code


def test_no_powershell_script_escapes_a_quote_with_a_backslash():
    """PowerShell has no backslash escape: \\" ends a double-quoted string. The capability step
    handed Python half a line of code and failed on every Windows install, unseen, because the
    shipped manifest was used in its place."""
    bad = []
    for path in _ps1_files():
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            if not line.lstrip().startswith("#") and re.search(r'-c\s+".*\\"', line):
                bad.append(f"{path.name}:{number}")
    assert not bad, bad


def test_both_installers_install_eli_within_the_lock_and_fall_back_the_same_way():
    """The newest of everything was installed first and the lock replaced it: every fresh
    install kept the newest Qt's add-on packages beside the locked Qt. And on Windows a lock
    that could not be met ended the installer, where install.sh went on to the ranges."""
    sh = (Path(__file__).resolve().parents[1] / "install.sh").read_text(encoding="utf-8")
    locked = '_LOCKED=(-c "$SCRIPT_DIR/requirements.lock.txt")'
    assert sh.index(locked) < sh.index('_pip install -e "$_ELI_TARGET"') < sh.index("--ignore-installed")
    # a Mac's file names ranges, and an Intel Mac was given packages with no build for one
    assert any('_LOCKED[@]' in l and "-r " in l for l in sh.splitlines() if "--ignore-installed" in l)
    ps = _ps1_code()
    assert '$Locked = @("-c", $RequirementsFile)' in ps and "@EliTarget @Locked" in ps
    assert ps.index("@EliTarget @Locked") < ps.index("-r $RequirementsFile --quiet")
    for installer in (sh, ps):
        assert "install-each" in installer and "one at a time" in installer


# ── the Windows GPU path ───────────────────────────────────────────────────
def _ps1_text() -> str:
    return (Path(__file__).resolve().parents[1] / "install.ps1").read_text(encoding="utf-8-sig")


def _ps1_code() -> str:
    """install.ps1 with whole-line comments removed.

    Structural checks must read code, not the comments explaining which flag
    used to be wrong -- those legitimately name the old broken value.
    """
    return "\n".join(line for line in _ps1_text().splitlines()
                      if not line.strip().startswith("#"))


def test_windows_installer_detects_more_than_nvidia():
    """nvidia-smi was the only detector, so AMD and Intel Arc machines were
    told they had no GPU at all and silently got a CPU-only build."""
    text = _ps1_text()
    assert "Win32_VideoController" in text, "no vendor-neutral GPU enumeration"
    for vendor in ("amd|radeon", "intel|arc"):
        assert vendor in text, f"installer never recognises {vendor}"


def _ps1_engine() -> str:
    """install.ps1's inference-engine section, comments left out."""
    code = _ps1_code()
    return code[code.index("function Test-MsvcPresent"):code.index("Eli-Progress -Phase eli")]


def test_the_windows_engine_is_only_ever_elis_own_build():
    """install.ps1 took llama-cpp-python>=0.3.30 from upstream's wheel indexes, and PyPI's release
    on a PC with a compiler: never the pin, whose bindings correct theirs and whose version alone
    has GPU packs. Every install and rebuild now goes through Install-LlamaPin."""
    code = _ps1_code()
    assert "abetlen" not in code and "llama-cpp-python>=" not in code and "$LlamaMin" not in code
    assert not [line for line in code.splitlines()
                if re.search(r"pip", line, re.I) and re.search(r"llama[-_]cpp[-_]python", line, re.I)], \
        "a pip call naming llama-cpp-python takes whatever version an index has"
    helper = code[code.index("function Install-LlamaPin"):code.index("function Install-LlamaCpu")]
    assert "& $Python $EnvHelper llama $ScriptDir @PipOptions" in helper
    assert "if ($script:LlamaUnprepared) { return $false }" in helper, "a source that could not be had is asked for again"
    assert "if ($code -eq 9) { $script:LlamaUnprepared = $true }" in helper
    assert helper.index("try {") < helper.index("& $Python $EnvHelper llama") < helper.index("} catch {") \
        < helper.index("} finally {") < helper.index("$env:CMAKE_ARGS = $before"), \
        "the build settings of one attempt leak into the next, or a failure ends the installer"
    calls = re.findall(r"Install-LlamaPin\b[^\n]*", _ps1_engine().split("function Install-LlamaCpu", 1)[1])
    # each with the settings of its build, named once above; the CPU build takes this machine's own
    assert calls and all(re.fullmatch(r"Install-LlamaPin(?: -CmakeArgs \$\w+.*|\))", c.strip()) for c in calls), calls


def test_the_windows_engine_keeps_each_build_its_own_settings():
    engine = _ps1_engine()
    assert '$LlamaCpuSafeArgs = "-DGGML_NATIVE=OFF -DCMAKE_C_FLAGS=/arch:AVX2 -DCMAKE_CXX_FLAGS=/arch:AVX2"' in engine
    assert '$LlamaCudaArgs = "-DGGML_CUDA=on $LlamaCpuSafeArgs"' in engine
    cuda = engine[engine.index("llama-cpp-python (CUDA)"):]
    assert "Install-LlamaPin -CmakeArgs $LlamaCudaArgs" in cuda
    assert cuda.index("$Nvcc -and (Test-MsvcPresent)") < cuda.index("Install-LlamaPin -CmakeArgs $LlamaCudaArgs")
    rebuilds = re.findall(r"Install-LlamaPin -CmakeArgs (\$\w+) -PipOptions @\(([^)]*)\)", engine)
    assert {a for a, _ in rebuilds} == {"$rebuildArgs", "$LlamaCudaArgs"} and all('"--force-reinstall"' in o for _, o in rebuilds)
    assert "$rebuildArgs = if ($CpuOnly) { $LlamaCpuSafeArgs } else { $LlamaCudaArgs }" in engine


def test_windows_installer_falls_back_to_the_cpu_build():
    llama = _ps1_code()
    llama = llama[llama.index("llama-cpp-python (CUDA"):]
    assert "$llamaCudaOk" in llama, "no fallback path when the CUDA build is not made"
    # After falling back it must stop claiming a GPU build.
    assert "$CpuOnly = $true" in llama, "fallback does not correct the build label"


def test_the_windows_cpu_build_is_made_only_where_a_compiler_is():
    code = _ps1_code()
    body = code[code.index("function Install-LlamaCpu"):code.index("$LlamaInstalled = $true")]
    assert body.index("Test-MsvcPresent") < body.index("Install-LlamaPin"), "a source build without a compiler"
    # with nothing installed, the rest is still installed and the summary does not say OK
    assert "if (-not $LlamaInstalled)" in code and "[WARN] Build" in code
    said = code[code.index("if (-not $LlamaInstalled) {"):]
    assert said.index("if ($LlamaUnprepared)") < said.index("could not be downloaded") < said.index("Visual Studio Build Tools")


def test_without_the_engine_eli_is_installed_with_every_extra_but_llm():
    """[full] includes the llm extra, which asks for exactly ELI's llama-cpp-python: with that build
    missing pip finds no such version and installs nothing of the set. Both installers then ask
    eli_env.py for the rest of [full]."""
    ps, sh = _ps1_code(), _sh_text()
    assert "$Rest = & $Python $EnvHelper extras $ScriptDir --without llm" in ps
    assert ps.index("$Rest = & $Python $EnvHelper extras") < ps.index("@EliTarget @Locked")
    assert 'eli_env.py" extras "$SCRIPT_DIR" --without llm' in sh
    assert sh.index('if [ "$(_llama_installed_version)" != "$_LLAMA_PIN" ]; then') \
        < sh.index('eli_env.py" extras "$SCRIPT_DIR" --without llm') < sh.index('_pip install -e "$_ELI_TARGET"')


def test_every_extra_the_release_build_requires_is_one_the_project_has():
    """The release build asked pip for a "media" extra the project did not define; pip warns and goes
    on, so every download was built without yt-dlp."""
    import re
    from eli.core.toml_util import loads_toml
    root = Path(__file__).resolve().parents[1]
    have = set(loads_toml((root / "pyproject.toml").read_bytes())["project"]["optional-dependencies"])
    workflow = (root / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    asked = {e for line in re.findall(r"^\s*(?:REQUIRED|OPTIONAL)_EXTRAS:\s*\"([^\"]*)\"", workflow, re.M)
             for e in line.split()}
    assert asked and not asked - have, sorted(asked - have)


def test_windows_installer_explains_the_fallback():
    """A silent downgrade to CPU is how 0 GPU layers became a mystery."""
    text = _ps1_text()
    assert "No CUDA build of llama-cpp-python was made here" in text
    assert "-InstallCuda" in text and "$env:CMAKE_ARGS = '$LlamaCudaArgs'; $LlamaAgain" in text, "no remedy offered"


# ── the CUDA wheel index is stale; installers must not silently take it ────
def _sh_text() -> str:
    return (Path(__file__).resolve().parents[1] / "install.sh").read_text(encoding="utf-8")


_ROOT = Path(__file__).resolve().parents[1]


def _install_routes():
    """Every script that installs ELI from source, or tells someone how: the installers, the
    portable package's and the .deb's (which run install.sh), Android's, the safe install."""
    found = [_ROOT / n for n in ("install.sh", "install.ps1", "install.bat", "build_packages.sh")]
    for folder, patterns in (("scripts", ("*.sh", "*.ps1", "*.bat")), ("packaging", ("**/*.sh", "**/*.ps1"))):
        for pattern in patterns:
            found += sorted((_ROOT / folder).glob(pattern))
    return [p for p in found if p.is_file()]


def test_no_install_route_asks_pip_for_another_llama_cpp_python():
    """The source installers installed "llama-cpp-python>=0.3.30" from PyPI (and from upstream's
    prebuilt wheel indexes): upstream's newest release, whose bindings the pin corrects, for which no
    GPU pack exists. Only packaging/llama_source.py's build is installed now, by eli_env.py llama."""
    wrong = []
    for path in _install_routes():
        for number, line in enumerate(path.read_text(encoding="utf-8-sig", errors="replace").splitlines(), 1):
            code = line.split(" #", 1)[0] if not line.lstrip().startswith("#") else ""
            if re.search(r"\bpip\b", code) and re.search(r"llama[-_]cpp[-_]python(?!-)", code, re.I) \
                    and "llama_source.py" not in code:
                wrong.append(f"{path.relative_to(_ROOT).as_posix()}:{number}: {line.strip()}")
            if "abetlen.github.io" in code or "llama-cpp-python>=" in line or "LLAMA_MIN" in code:
                wrong.append(f"{path.relative_to(_ROOT).as_posix()}:{number}: {line.strip()}")
    assert not wrong, "a route to a llama-cpp-python that is not ELI's own build:\n  " + "\n  ".join(wrong)
    for name in ("install.sh", "install.ps1", "scripts/install_android.sh", "scripts/safe_install_linux.sh"):
        text = (_ROOT / name).read_text(encoding="utf-8-sig")
        assert re.search(r"eli_env\.py\"? llama |\$EnvHelper llama ", text), f"{name} never installs the engine"


def test_the_requirements_leave_the_engine_to_its_own_step():
    """requirements.txt pinned 0.3.20 and the others asked for >=0.3.30; install.sh installs
    requirements.txt and requirements-macos.txt with --ignore-installed, which replaced the engine
    with PyPI's. (pyproject's llm extra: tests/test_llama_runtime_pin.py.)"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("eli_env_for_install", _ROOT / "scripts" / "eli_env.py")
    env = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(env)
    for path in sorted(_ROOT.glob("requirements*.txt")):
        named = [r for r in env.requirement_lines(str(path)) if re.match(r"llama[-_]cpp[-_]python\b", r, re.I)]
        assert not named, f"{path.name} asks pip for {named}"
        assert "llama-cpp-python>=" not in path.read_text(encoding="utf-8")


def _install_sh_calls():
    """(CMAKE_ARGS, options) of every _install_llama_pin call in install.sh."""
    text = _sh_text().replace("\\\n", " ")
    calls = []
    for line in text.splitlines():
        line = line.split(" #", 1)[0]
        if "_install_llama_pin " in line and "() {" not in line and not line.lstrip().startswith("#"):
            cmake = re.search(r'CMAKE_ARGS="([^"]*(?:"[^"]*"[^"]*)*?)"\s+(?:CMAKE_ARGS=\S+\s+)?_install_llama_pin', line)
            calls.append((cmake.group(1) if cmake else None, line.split("_install_llama_pin", 1)[1].split("||")[0].split(";")[0].strip()))
    return calls


def test_every_linux_and_macos_backend_builds_the_pin_with_its_own_settings():
    calls = _install_sh_calls()
    settings = {c for c, _ in calls}
    for wanted in ("-DGGML_METAL=on", "-DGGML_HIP=on", "-DGGML_VULKAN=on", "-DGGML_CUDA=on",
                   "-DGGML_CUDA=on -DCMAKE_CUDA_ARCHITECTURES=$_ARCHS $_safe", "$_safe",
                   "$(_llama_safe_cpu_cmake_flags)", "-DGGML_METAL=on $_safe", "-DGGML_HIP=on $_safe",
                   "-DGGML_VULKAN=on $_safe", None):
        assert wanted in settings, f"no build with CMAKE_ARGS={wanted!r}: {sorted(map(str, settings))}"
    text = _sh_text()
    rebuild = text[text.index("_llama_rebuild_for_this_cpu() {"):]
    rebuild = rebuild[:rebuild.index("\n}\n")]
    assert rebuild.count("_install_llama_pin --force-reinstall") == rebuild.count("_install_llama_pin") > 0


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="runs the installer's own shell function")
def test_the_shell_helper_asks_for_the_pin_and_not_again_once_its_source_cannot_be_had(tmp_path):
    text = _sh_text()
    start = text.index("_LLAMA_UNPREPARED=0")
    helper = text[start:text.index("\n}\n", start) + 3]
    log, answer = tmp_path / "asked", tmp_path / "answer"
    python = tmp_path / "python"
    python.write_text(f'#!/bin/bash\necho "$* | CMAKE_ARGS=${{CMAKE_ARGS:-}}" >> "{log}"\nexit "$(cat "{answer}")"\n',
                      encoding="utf-8")
    python.chmod(0o755)
    script = (f'set -euo pipefail\nPYTHON="{python}"\nSCRIPT_DIR="{tmp_path}"\n' + helper +
              'CMAKE_ARGS="-DGGML_VULKAN=on" _install_llama_pin --quiet && echo built\n'
              f'echo 9 > "{answer}"\n'
              '_install_llama_pin --quiet || echo "first $?"\n'
              'CMAKE_ARGS="$X" _install_llama_pin --quiet || echo "second $?"\n')
    answer.write_text("0")
    got = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env={**__import__("os").environ, "X": "x"})
    assert got.returncode == 0, got.stderr
    assert got.stdout.split("\n")[:3] == ["built", "first 9", "second 9"], got.stdout
    asked = log.read_text().splitlines()
    assert asked == [f"{tmp_path}/scripts/eli_env.py llama {tmp_path} --quiet | CMAKE_ARGS=-DGGML_VULKAN=on",
                     f"{tmp_path}/scripts/eli_env.py llama {tmp_path} --quiet | CMAKE_ARGS="], asked


def test_only_elis_own_build_counts_as_the_engine():
    """An engine of another version left in .venv was reported as ready."""
    text = _sh_text()
    after = text[text.index("# llama-cpp IS the inference engine"):text.index("# Verify GPU offload actually compiled")]
    assert after.index('_LLAMA_HAVE="$(_llama_installed_version)"') < after.index('[ "$_LLAMA_HAVE" != "$_LLAMA_PIN" ]') \
        < after.index('ok "llama-cpp-python ready')
    assert "if [ \"$_LLAMA_UNPREPARED\" -eq 1 ]; then" in after and "could not be downloaded" in after


def test_linux_nvidia_path_builds_the_pin_with_cuda_and_takes_no_wheel_index():
    """The abetlen CUDA index stops at 0.3.19 for cp312 and never carries ELI's build."""
    text = _sh_text()
    nvidia = text[text.index("# NVIDIA: a CUDA build of the pin"):text.index("# llama-cpp IS the inference engine")]
    assert "--extra-index-url" not in nvidia and "--only-binary" not in nvidia
    assert 'CMAKE_ARGS="-DGGML_CUDA=on -DCMAKE_CUDA_ARCHITECTURES=$_ARCHS $_safe"' in nvidia


@pytest.mark.skipif(not shutil.which("git") or not (_ROOT / ".git").exists(), reason="reads the git tree the packages are made from")
def test_the_source_packages_carry_what_the_engine_is_built_from():
    """The linux-portable tarball (and the .deb and source AppImage made from it) and the Windows
    portable zips are `git archive`s of the tree, less what their pathspecs leave out."""
    needed = {"packaging/llama_source.py", "packaging/llama_cpp_constraints.txt", "scripts/eli_env.py"}
    for script in ("scripts/package_desktop_app.sh", "build_packages.sh"):
        lines = [line for line in (_ROOT / script).read_text(encoding="utf-8").splitlines() if "git archive" in line]
        assert lines, f"{script} no longer makes its package with git archive: check what it carries"
        for line in lines:
            specs = re.findall(r"'(:![^']*)'", line)
            listed = subprocess.run(["git", "-C", str(_ROOT), "ls-files", "--", *(specs or ["."])],
                                    capture_output=True, text=True, check=True).stdout.split()
            assert needed <= set(listed), f"{script}: {sorted(needed - set(listed))}"
    attrs = subprocess.run(["git", "-C", str(_ROOT), "check-attr", "export-ignore", "--", *sorted(needed)],
                           capture_output=True, text=True, check=True).stdout
    assert ": export-ignore: set" not in attrs, attrs


def test_linux_nvidia_build_finds_nvcc_off_path():
    """The CUDA toolkit is routinely installed without being on PATH."""
    text = _sh_text()
    nvidia = text[text.index("# NVIDIA: a CUDA build of the pin"):]
    assert "/usr/local/cuda" in nvidia, "does not look for nvcc where the toolkit installs it"
    assert "CUDACXX" in nvidia


def test_the_pytorch_build_is_read_from_the_machine_and_never_decides_the_engine_build():
    """cu121 and rocm6.2 were fixed in both installers; neither has a build past Python 3.12. On 3.13
    and later an NVIDIA machine got CPU PyTorch, blamed on the network, and on Linux CPU_ONLY=1 then
    built the inference engine without CUDA as well. Intel Arc was sent CUDA PyTorch."""
    sh, ps = _sh_text(), _ps1_code()
    assert "torch-index" in sh and "torch-index" in ps
    for text in (sh, ps):
        assert "pytorch.org/whl/cu121" not in text and "pytorch.org/whl/rocm6.2" not in text, "a fixed PyTorch build is back"
    gpu = sh[sh.index("_install_pytorch_gpu() {"):]
    gpu = gpu[:gpu.index("\n}\n")]
    assert "CPU_ONLY" not in gpu and "SKIP_TORCH" not in gpu
    assert "_torch_runs_on" in gpu, "a build that installs is not proof it runs on this GPU"
    assert '[ "$SKIP_TORCH" -eq 0 ] && [ "$CPU_ONLY" -eq 0 ]' not in sh, "the engine's GPU check waits on PyTorch"
    assert "_TORCH_KIND=xpu" in sh


def test_no_installer_advises_a_python_version_for_ready_made_engine_builds():
    """\"PYTHON=python3.12 installs faster\" and \"use Python 3.11\": no Python has a ready-made
    llama-cpp-python new enough for current GGUFs, and which Python installs fastest is measured."""
    sh, ps = _sh_text(), _ps1_code()
    assert "PYTHON=python3." not in sh
    assert "sys.version_info[:2] <= (3, 12)" not in sh
    assert "use Python 3." not in ps


def test_ddgs_replaces_the_deprecated_package_name():
    """duckduckgo-search was renamed; the old name installs a shim that warns on
    every search and will stop being published. pyproject's web extra is what the
    release bundles, and it still had the old name."""
    root = Path(__file__).resolve().parents[1]
    for name in ("requirements.txt", "requirements-full.txt",
                 "requirements-macos.txt", "requirements-windows.txt", "pyproject.toml"):
        p = root / name
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8")
        assert "duckduckgo-search>=" not in text, f"{name} still pins the renamed package"
        if "ddgs" in text:
            assert "ddgs>=" in text


def test_yt_dlp_is_declared():
    """Undeclared, so a fresh install had no direct YouTube playback on any OS."""
    root = Path(__file__).resolve().parents[1]
    text = (root / "requirements.txt").read_text(encoding="utf-8")
    assert "yt-dlp" in text, "yt-dlp is still undeclared; playback would be browser-only"


def test_linux_installer_smoke_tests_llama_runtime_not_just_import():
    """CUDA wheels import fine then SIGILL in ggml_cpu_init on CPUs without VNNI."""
    text = _sh_text()
    assert "_llama_runtime_smoke" in text
    assert "llama_backend_init" in text
    assert "_llama_rebuild_for_this_cpu" in text
    assert "_cpu_trusts_prebuilt_llama_wheel" in text
    assert "x86-64-v3" in text


def test_install_sh_emits_gui_progress_markers():
    text = (Path(__file__).resolve().parents[1] / "install.sh").read_text(encoding="utf-8")
    assert "eli_progress()" in text
    assert "[ELI-PROGRESS]" in text
    assert 'eli_progress finish 100' in text


def test_install_backend_parses_progress_lines():
    from eli.setup.install_backend import parse_install_line
    p = parse_install_line("[ELI-PROGRESS] phase=venv pct=12 msg=Virtual environment ready")
    assert p is not None
    assert p.phase == "venv"
    assert p.percent == 12
    assert "Virtual" in p.message
    hint = parse_install_line("[..] Installing PyTorch (CUDA 12.1)...")
    assert hint is not None
    assert hint.phase == "torch"


def test_install_messages_have_all_phases():
    from eli.setup.install_messages import INSTALL_MESSAGES, messages_for_phase
    for phase in ("welcome", "system", "venv", "torch", "llama", "eli", "finish", "android"):
        assert phase in INSTALL_MESSAGES
        assert messages_for_phase(phase)


def test_install_backend_routes_android_profile(monkeypatch, tmp_path):
    from eli.setup import install_backend as ib
    script = tmp_path / "scripts" / "install_android.sh"
    script.parent.mkdir(parents=True)
    script.write_text("#!/bin/bash\n", encoding="utf-8")
    monkeypatch.setattr(ib, "project_root", lambda: tmp_path)
    monkeypatch.setattr(
        "eli.setup.platform_profile.is_android_headless",
        lambda: True,
    )
    assert ib.install_script_path() == script
    assert ib.build_install_command()[0] == "bash"


_REPO = Path(__file__).resolve().parents[1]
_PER_USER = _REPO / "packaging" / "linux" / "per_user_install.sh"


def test_the_appimage_and_the_deb_share_one_per_user_install():
    """The .deb's launcher copied the payload on its first launch only, so upgrading the package
    left the user running the first version; the AppImage had the upgrade. Both now run one script."""
    appimage = (_REPO / "packaging" / "linux" / "build-appimage.sh").read_text(encoding="utf-8")
    deb = (_REPO / "packaging" / "debian" / "build-deb.sh").read_text(encoding="utf-8")
    apprun = appimage[appimage.index("cat > \"$APPDIR/AppRun\" <<'APPRUN_EOF'"):appimage.index("\nAPPRUN_EOF\n")]
    launcher = deb[deb.index("cat > \"$PKGDIR/usr/bin/eli-v3\" <<'LAUNCH'"):deb.index("\nLAUNCH\n")]
    for body in (apprun, launcher):
        assert "packaging/linux/per_user_install.sh" in body and "rsync" not in body


_FORMER_DEB = "eli-mkxi"          # the package's name up to and including the 3.0.171 release
_LAST_FORMER_DEB = "3.0.171"


@pytest.fixture(scope="module")
def built_deb(tmp_path_factory):
    """build-deb.sh itself, run on a stand-in portable package of two files instead of the real one."""
    if sys.platform == "win32" or not (shutil.which("dpkg-deb") and shutil.which("dpkg")):
        pytest.skip("builds and reads a .deb with dpkg-deb")
    root = tmp_path_factory.mktemp("deb")
    version = re.search(r'(?m)^version\s*=\s*"([^"]+)"', (_REPO / "pyproject.toml").read_text(encoding="utf-8")).group(1)
    (root / "packaging" / "debian").mkdir(parents=True)
    shutil.copy(_REPO / "packaging" / "debian" / "build-deb.sh", root / "packaging" / "debian" / "build-deb.sh")
    (root / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n', encoding="utf-8")
    payload = root / "stage" / f"ELI_v3.0-{version}-linux-portable"
    (payload / "packaging" / "linux").mkdir(parents=True)
    (payload / "packaging" / "linux" / "per_user_install.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    (payload / "README.md").write_text("stand-in\n", encoding="utf-8")
    (root / "dist" / "app_packages").mkdir(parents=True)
    subprocess.run(["tar", "-czf", str(root / "dist" / "app_packages" / f"{payload.name}.tar.gz"),
                    "-C", str(payload.parent), payload.name], check=True)
    got = subprocess.run(["bash", str(root / "packaging" / "debian" / "build-deb.sh")],
                         capture_output=True, text=True, timeout=120)
    assert got.returncode == 0, got.stdout + got.stderr
    debs = sorted((root / "dist").glob("*.deb"))
    assert len(debs) == 1, debs
    return debs[0], version


def _deb_field(deb: Path, field: str) -> str:
    return subprocess.run(["dpkg-deb", "-f", str(deb), field], capture_output=True, text=True, check=True).stdout.strip()


def test_the_deb_is_eli_v3_and_takes_the_place_of_eli_mkxi(built_deb):
    """v3's package was eli-mkxi, v2's name, while v2's own was eli-v2. It is eli-v3 now. A machine with
    eli-mkxi installed upgrades with `apt install ./eli-v3_<version>_amd64.deb`: eli-v3 breaks and
    replaces every eli-mkxi, including one of its own version, since the 3.0.171 tree built both."""
    deb, version = built_deb
    assert deb.name == f"eli-v3_{version}_amd64.deb"
    assert _deb_field(deb, "Package") == "eli-v3" and _deb_field(deb, "Version") == version
    assert _deb_field(deb, "Provides") == f"{_FORMER_DEB} (= {version})"
    for field in ("Breaks", "Replaces"):
        relation = re.fullmatch(rf"{re.escape(_FORMER_DEB)} \((<<|<=|=|>=|>>) (\S+)\)", _deb_field(deb, field))
        assert relation, (field, _deb_field(deb, field))
        for installed in (_LAST_FORMER_DEB, version):
            covered = subprocess.run(["dpkg", "--compare-versions", installed, relation.group(1), relation.group(2)])
            assert covered.returncode == 0, f"{field} leaves {_FORMER_DEB} {installed} in place"
    files = subprocess.run(["dpkg-deb", "-c", str(deb)], capture_output=True, text=True, check=True).stdout
    for path in ("./opt/eli-v3/packaging/linux/per_user_install.sh", "./usr/bin/eli-v3",
                 "./usr/share/applications/eli-v3.desktop"):
        assert path in files, path
    assert "mkxi" not in files


def test_no_script_in_the_deb_removes_anything(built_deb, tmp_path):
    """Removing, purging or replacing the package never reaches the user's folder: the package's
    scripts only refresh the menu and icon caches."""
    deb, _ = built_deb
    control = tmp_path / "control"
    subprocess.run(["dpkg-deb", "-e", str(deb), str(control)], check=True)
    scripts = {p.name: p.read_text(encoding="utf-8") for p in control.iterdir() if p.name not in ("control", "md5sums")}
    assert set(scripts) == {"postinst"}, sorted(scripts)
    for name, body in scripts.items():
        assert not re.search(r"\brm\b|\brmdir\b|\bunlink\b|-delete\b|\bmv\b", body), name
        assert not re.search(r"HOME|~|/home/|\.local|ELI_v3|mkxi", body), name


def test_the_release_checksums_and_install_line_name_the_deb_the_build_writes(built_deb):
    import fnmatch
    deb, version = built_deb
    text = (_REPO / "build_packages.sh").read_text(encoding="utf-8")
    named = re.findall(r"[\w.*${}-]+_amd64\.deb", text)
    assert named, "build_packages.sh names no .deb"
    for name in named:
        assert fnmatch.fnmatchcase(deb.name, name.replace("${VERSION}", version)), name
    assert f"apt install ./dist/{deb.name.replace(version, '${VERSION}')}" in text


def _payload(folder: Path, version: str, code: str) -> Path:
    (folder / "eli").mkdir(parents=True)
    (folder / "config").mkdir()
    (folder / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n', encoding="utf-8")
    (folder / "eli" / "code.py").write_text(code, encoding="utf-8")
    (folder / "config" / "settings.json").write_text('{"shipped": "%s"}' % version, encoding="utf-8")
    (folder / "config" / f"added-in-{version}.json").write_text("{}", encoding="utf-8")
    (folder / "install.sh").write_text('echo setup >> "$ELI_PROJECT_ROOT/setups"\n', encoding="utf-8")
    run = folder / "RUN_ELI.sh"
    run.write_text('#!/bin/sh\necho "ran $*"\n', encoding="utf-8")
    run.chmod(0o755)
    return folder


@pytest.mark.skipif(sys.platform == "win32", reason="the Linux launchers")
@pytest.mark.parametrize("marker,old_marker", [
    (".eli_deb_ready", ""),              # what every .deb before this wrote: a bare touch
    (".eli_deb_ready", None),
    (".eli_appimage_ready", None),
])
def test_a_newer_payload_brings_the_per_user_copy_up_to_date(tmp_path, marker, old_marker):
    import os

    home, quiet = tmp_path / "home", tmp_path / "quiet-bin"
    root = home / ".local" / "share" / "ELI_v3"
    quiet.mkdir()
    zenity = quiet / "zenity"                # never a dialog on the desktop running the tests
    zenity.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    zenity.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    env.update(HOME=str(home), ELI_INSTALL_ROOT=str(root), PATH=f"{quiet}:{env.get('PATH', '')}")
    run = lambda payload, *args: subprocess.run(  # noqa: E731
        ["bash", str(_PER_USER), str(payload), marker, *args], env=env,
        capture_output=True, text=True, timeout=120)

    first = run(_payload(tmp_path / "v1", "3.0.1", "first"), "--one")
    assert first.returncode == 0 and "ran --one" in first.stdout, first.stdout + first.stderr
    assert (root / "eli" / "code.py").read_text(encoding="utf-8") == "first"
    assert (root / marker).read_text(encoding="utf-8").strip() == "3.0.1"
    # what the user made of it since
    (root / "config" / "settings.json").write_text('{"mine": true}', encoding="utf-8")
    (root / "artifacts").mkdir()
    (root / "artifacts" / "memory.sqlite3").write_text("kept", encoding="utf-8")
    if old_marker is not None:
        (root / marker).write_text(old_marker, encoding="utf-8")

    second = run(_payload(tmp_path / "v2", "3.0.2", "second"))
    assert second.returncode == 0 and "ran" in second.stdout, second.stdout + second.stderr
    assert (root / "eli" / "code.py").read_text(encoding="utf-8") == "second", "still the first version's code"
    assert (root / "config" / "settings.json").read_text(encoding="utf-8") == '{"mine": true}'
    assert (root / "config" / "added-in-3.0.2.json").is_file()
    assert (root / "artifacts" / "memory.sqlite3").read_text(encoding="utf-8") == "kept"
    assert (root / marker).read_text(encoding="utf-8").strip() == "3.0.2"
    assert (root / "setups").read_text(encoding="utf-8").count("setup") == 1, "setup ran again"

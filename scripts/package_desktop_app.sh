#!/usr/bin/env bash
# Build a portable desktop application package for ELI v3.0.
# Default package excludes heavyweight model/voice assets; restore them from GitHub release after install.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Optional: point at a clean release-asset tree (CI / local-assets-v2.1 restore) instead
# of copying an entire developer models/ folder that may include finetune checkpoints.
ASSET_ROOT="${ELI_ASSETS_SRC:-$ROOT}"
if [ -x "$ROOT/.venv/bin/python3" ]; then
  PYTHON="${PYTHON:-$ROOT/.venv/bin/python3}"
else
  PYTHON="${PYTHON:-python3}"
fi
VERSION="$(cd "$ROOT" && "$PYTHON" - <<'PY'
import sys
sys.path.insert(0, ".")
from eli.core.toml_util import load_toml
print(load_toml("pyproject.toml")["project"]["version"])
PY
)"
APP_NAME="ELI_v3.0"
OUT_DIR="$ROOT/dist/app_packages"
WORK_DIR="$ROOT/build/app-package"
WITH_ASSETS=0
SKIP_WHEEL=0
REPO="${GITHUB_REPOSITORY:-ShadowESC95/ELI_v3.0}"
TAG="${ELI_ASSET_RELEASE_TAG:-local-assets-v3.0}"

usage() {
  cat <<EOF_USAGE
Usage: scripts/package_desktop_app.sh [options]

Options:
  --with-assets           Include local models/ and tts_kokoro/ in the tarball. Huge; off by default.
  --skip-wheel            Do not rebuild the Python wheel before packaging.
  --out-dir PATH          Output directory. Default: $OUT_DIR
  --repo OWNER/REPO       GitHub asset repo recorded in install notes. Default: $REPO
  --tag TAG               GitHub asset release tag recorded in install notes. Default: $TAG
  -h, --help              Show help.

Output:
  dist/app_packages/ELI_v3.0-${VERSION}-linux-portable.tar.gz
EOF_USAGE
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --with-assets) WITH_ASSETS=1 ;;
    --skip-wheel) SKIP_WHEEL=1 ;;
    --out-dir)
      shift
      OUT_DIR="$(mkdir -p "$1" && cd "$1" && pwd)"
      ;;
    --repo)
      shift
      REPO="${1:?--repo requires OWNER/REPO}"
      ;;
    --tag)
      shift
      TAG="${1:?--tag requires a value}"
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

command -v git >/dev/null 2>&1 || { echo "git is required" >&2; exit 1; }
command -v tar >/dev/null 2>&1 || { echo "tar is required" >&2; exit 1; }

mkdir -p "$OUT_DIR" "$WORK_DIR"
STAGING="$WORK_DIR/${APP_NAME}-${VERSION}-linux-portable"
rm -rf "$STAGING"
mkdir -p "$STAGING"

# NOTE: the wheel is built LATER, from the clean git-archive staging tree (not this dirty
# working tree), so the shipped binary always matches the shipped source — no stale or
# untracked modules leak into the wheel and reproducibility holds.

echo "[package] exporting committed source from HEAD"
if [ "$WITH_ASSETS" -eq 1 ]; then
  (cd "$ROOT" && git archive --format=tar HEAD) | tar -xf - -C "$STAGING"
else
  (cd "$ROOT" && git archive --format=tar HEAD -- ':!:models/**' ':!:tts_kokoro/**') | tar -xf - -C "$STAGING"
fi
# The signed list of the files that decide whether ELI may run (an altered copy will not start)
python3 "$ROOT/scripts/licensing/sign_release_manifest.py" --root "$STAGING" ${ELI_REQUIRE_RELEASE_MANIFEST:+--require}

mkdir -p "$STAGING/dist" "$STAGING/packaging/desktop" "$STAGING/models" "$STAGING/blueprints"
# License docs live under models/ but models/** is excluded from the lean archive — copy explicitly
for _lic in MODEL_LICENSES.md README.txt; do
  [ -f "$ROOT/models/$_lic" ] && cp "$ROOT/models/$_lic" "$STAGING/models/"
done
if [ -f "$ROOT/packaging/desktop/Eli_Icon.png" ]; then
  cp "$ROOT/packaging/desktop/Eli_Icon.png" "$STAGING/packaging/desktop/"
  cp "$ROOT/packaging/desktop/Eli_Icon.png" "$STAGING/blueprints/"
  for _ic in Eli_Icon.ico eli-48.png eli-128.png eli-256.png; do
    [ -f "$ROOT/packaging/desktop/$_ic" ] && cp "$ROOT/packaging/desktop/$_ic" "$STAGING/packaging/desktop/"
  done
fi
# Build the wheel FROM the staging tree (the exact git-archive source we ship), so the
# shipped binary == shipped source. Only this version's wheel ends up in dist/.
if [ "$SKIP_WHEEL" -eq 0 ]; then
  echo "[package] building wheel from clean staging tree ($PYTHON)"
  # this Python's own build backend when it has one (works offline). Python 3.12 stopped
  # shipping setuptools, so otherwise the build fetches it into an isolated environment.
  ( cd "$STAGING" && { "$PYTHON" -m build --wheel --no-isolation || "$PYTHON" -m build --wheel; } ) \
    || { echo "[package] wheel build failed" >&2; exit 1; }
  find "$STAGING/dist" -maxdepth 1 -name 'eli_v3-*.whl' ! -name "eli_v3-${VERSION}-*.whl" -delete 2>/dev/null || true
  # Remove setuptools build cruft `python -m build` leaves in the tree: an .egg-info on
  # PYTHONPATH makes pip think ELI is already installed (unmet-deps warnings + skipped
  # editable install), and build/lib/ is a duplicate source tree. Neither ships.
  rm -rf "$STAGING/build/lib" "$STAGING/build/bdist."* "$STAGING"/*.egg-info 2>/dev/null || true
fi

# Generate a fresh capability_manifest.json into the package (it's gitignored, so the
# git-archive source doesn't carry one) — this is the installer's offline fallback copy.
( cd "$STAGING" && PYTHONPATH="$STAGING" "$PYTHON" -c \
  "from eli.tools.registry.capability_updater import update_capability_manifest; update_capability_manifest()" ) \
  >/dev/null 2>&1 || echo "[package] (manifest pre-gen skipped — installer will regenerate)"

# Offline wheelhouse — portable packages must install the GUI offline on first run.
# ELI_PORTABLE_WHEELHOUSE=1 (default for release builds): PySide6 + bootstrap deps.
# ELI_FULL_WHEELHOUSE=1: entire pinned lock (large; may exceed GitHub 2 GiB cap).
# ELI_BUNDLE_TORCH=1: optional CPU torch wheel (opt-in — size budget).
echo "[package] wheelhouse (portable=${ELI_PORTABLE_WHEELHOUSE:-1}, torch=${ELI_BUNDLE_TORCH:-0}, full=${ELI_FULL_WHEELHOUSE:-0})"
mkdir -p "$STAGING/wheelhouse"
if [ "${ELI_PORTABLE_WHEELHOUSE:-1}" = "1" ]; then
  echo "[package]   bundling portable GUI bootstrap wheels (offline-first install)…"
  if [ -f "$ROOT/requirements-portable-bootstrap.txt" ]; then
    "$PYTHON" -m pip download --no-deps -r "$ROOT/requirements-portable-bootstrap.txt" -c "$ROOT/requirements.lock.txt" \
      -d "$STAGING/wheelhouse" --prefer-binary -q 2>/dev/null || true
  fi
  for _plat in manylinux2014_x86_64 manylinux2014_aarch64; do
    for _pv in $("$PYTHON" "$ROOT/scripts/eli_env.py" versions | tr -d .); do      # what pyproject declares
      "$PYTHON" -m pip download -d "$STAGING/wheelhouse" \
        --platform "$_plat" --python-version "$_pv" --implementation cp \
        --abi "cp${_pv}" --only-binary=:all: --prefer-binary \
        --no-deps -r "$ROOT/requirements-portable-bootstrap.txt" -c "$ROOT/requirements.lock.txt" -q 2>/dev/null || true
    done
  done
fi
if [ "${ELI_BUNDLE_TORCH:-0}" = "1" ]; then
  "$PYTHON" -m pip download torch -d "$STAGING/wheelhouse" \
      --platform manylinux2014_x86_64 --python-version 312 --implementation cp \
      --abi cp312 --only-binary=:all: --no-deps -q 2>/dev/null || true
fi
if [ "${ELI_FULL_WHEELHOUSE:-0}" = "1" ] && [ -f "$ROOT/requirements.lock.txt" ]; then
  echo "[package]   downloading full pinned wheel set (this is large, needs network)…"
  # --no-deps: the lock is the whole set, and following PyAutoGUI's declared dependencies would fetch
  # the GPL ones no release carries (packaging/gpl_sources.py, LEFT_OUT), which the lock leaves out
  "$PYTHON" -m pip download --no-deps -r "$ROOT/requirements.lock.txt" -d "$STAGING/wheelhouse" \
      --prefer-binary -q 2>/dev/null || echo "[package]   (some wheels unavailable — install will fetch those)"
fi
if [ -n "$(ls -A "$STAGING/wheelhouse" 2>/dev/null)" ]; then
  # ELI v3 passes on no package under the GPL: one in the wheelhouse stops the package here; the files a
  # kept package holds under such a licence (LEFT_OUT_FILES) are taken out of its wheel first
  "$PYTHON" "$ROOT/packaging/gpl_sources.py" --leave-out "$STAGING/wheelhouse" || exit 1
  "$PYTHON" "$ROOT/packaging/gpl_sources.py" --check-wheels "$STAGING/wheelhouse" || exit 1
  _wh_count="$(ls -1 "$STAGING/wheelhouse"/*.whl 2>/dev/null | wc -l || true)"
  echo "[package] wheelhouse: ${_wh_count} wheel(s)"
  if [ "${ELI_PORTABLE_WHEELHOUSE:-1}" = "1" ] && [ "${_wh_count:-0}" -lt 1 ]; then
    echo "[package] ERROR: portable wheelhouse is empty — offline GUI install will fail." >&2
    exit 1
  fi
else
  if [ "${ELI_PORTABLE_WHEELHOUSE:-1}" = "1" ]; then
    echo "[package] ERROR: portable wheelhouse missing — offline GUI install will fail." >&2
    exit 1
  fi
  rmdir "$STAGING/wheelhouse" 2>/dev/null || true
fi
cp "$ROOT/requirements-portable-bootstrap.txt" "$STAGING/" 2>/dev/null || true

# Starter model — bundle ONE GGUF so a fresh install answers immediately with no model download. By
# default the catalog's smallest chat model whose licence lets ELI pass it on that models/ holds
# (scripts/asset_release_policy.py starter_model): the package goes to every user, and a model under a
# non-commercial or research licence (Qwen2.5-3B's, the default here before) never is. ELI_STARTER_MODEL
# names one by hand; it is held to the same licence.
STARTER_MODEL="${ELI_STARTER_MODEL:-$("$PYTHON" "$ROOT/scripts/asset_release_policy.py" --starter "$ASSET_ROOT/models" 2>/dev/null || true)}"
if [ -n "$STARTER_MODEL" ] && ! (cd "$ROOT" && "$PYTHON" -c 'import sys; sys.path.insert(0, "scripts"); import asset_release_policy as p; sys.exit(0 if sys.argv[1] in p.catalog_model_filenames() else 1)' "$STARTER_MODEL"); then
  echo "[package] $STARTER_MODEL is not a catalog model ELI may pass on (scripts/asset_release_policy.py) — not bundled" >&2
  STARTER_MODEL=""
fi
if [ -n "$STARTER_MODEL" ] && [ -f "$ASSET_ROOT/models/$STARTER_MODEL" ]; then
  echo "[package] bundling starter model: $STARTER_MODEL ($(du -h "$ASSET_ROOT/models/$STARTER_MODEL" | cut -f1))"
  mkdir -p "$STAGING/models"; cp "$ASSET_ROOT/models/$STARTER_MODEL" "$STAGING/models/"
  # A "full" package (starter model present) also bundles the small aux weights the installer
  # would otherwise fetch from HF — which can 403 on unauthenticated bulk downloads (observed).
  # Embedder (memory/RAG) + the Kokoro voice → a full install is genuinely offline-capable.
  _EMB="$ASSET_ROOT/models/embeddings/nomic-embed-text-v1.5.Q4_K_M.gguf"
  if [ -f "$_EMB" ]; then
    mkdir -p "$STAGING/models/embeddings"; cp "$_EMB" "$STAGING/models/embeddings/"
    echo "[package] bundling embedder (memory/RAG): $(du -h "$_EMB" | cut -f1)"
  fi
  for _vd in "$ASSET_ROOT/tts_kokoro" "$ASSET_ROOT/models/tts/kokoro"; do
    if [ -f "$_vd/model.onnx" ]; then
      mkdir -p "$STAGING/tts_kokoro"
      cp -a "$_vd/." "$STAGING/tts_kokoro/"
      echo "[package] bundling the Kokoro voice ($(du -sh "$_vd" | cut -f1))"
      break
    fi
  done
else
  echo "[package] no starter model (${STARTER_MODEL:-none ELI may pass on} in $ASSET_ROOT/models) — skipping (installer will download one)"
fi

if [ "$WITH_ASSETS" -eq 1 ]; then
  echo "[package] including model/voice assets from $ASSET_ROOT (this can be very large)"
  # Only what the asset release may publish (scripts/github_asset_manifest.py): catalog models under a
  # licence that lets ELI pass them on, never the person's own recordings, wake words or adapters, and no
  # model whose licence forbids it, whatever else models/ holds.
  if [ -d "$ASSET_ROOT/models" ]; then
    (cd "$ASSET_ROOT" && find models -type f -print0) | (cd "$ROOT/scripts" && "$PYTHON" -c '
import sys
import github_asset_manifest as m
for rel in sys.stdin.read().split("\0"):
    if rel:
        print(("bundle " if m._classify(rel)["upload_recommended"] else "skip ") + rel)
') | while IFS= read -r _line; do
      _rel="${_line#* }"
      if [ "${_line%% *}" = "bundle" ]; then
        mkdir -p "$STAGING/$(dirname "$_rel")" && cp -a "$ASSET_ROOT/$_rel" "$STAGING/$_rel"
      else
        echo "[package]   not bundled (asset policy): $_rel"
      fi
    done
  fi
  if [ -d "$ASSET_ROOT/tts_kokoro" ]; then
    mkdir -p "$STAGING/tts_kokoro" && cp -a "$ASSET_ROOT/tts_kokoro/." "$STAGING/tts_kokoro/"
  fi
fi

# Each model the package carries has its licence beside it (eli/runtime/model_licences.py; a catalog
# model's from its entry); a model whose licence nothing records stops the package.
"$PYTHON" "$ROOT/scripts/asset_release_policy.py" --licences "$STAGING" || {
  echo "[package] ERROR: a model in the package has no licence ELI knows (above)" >&2; exit 1; }

cat > "$STAGING/RUN_ELI.sh" <<'RUN_EOF'
#!/usr/bin/env bash
set -euo pipefail
APP_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$APP_ROOT/scripts/eli_startup.sh" "$@"
RUN_EOF
chmod +x "$STAGING/RUN_ELI.sh"

cat > "$STAGING/INSTALL_ELI.sh" <<'INSTALL_EOF'
#!/usr/bin/env bash
set -euo pipefail
APP_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$APP_ROOT/scripts/eli_setup.sh" "$@"
INSTALL_EOF
chmod +x "$STAGING/INSTALL_ELI.sh"

cat > "$STAGING/ELI_Setup.sh" <<'SETUP_EOF'
#!/usr/bin/env bash
# Double-click friendly name — same as scripts/eli_setup.sh (grandparent setup).
set -euo pipefail
APP_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$APP_ROOT/scripts/eli_setup.sh" "$@"
SETUP_EOF
chmod +x "$STAGING/ELI_Setup.sh"

# Every shell helper must be executable out of the tarball (Permission denied
# on diagnose scripts was a real fresh-install failure on some portable extracts).
while IFS= read -r -d '' _sh; do
  chmod +x "$_sh"
done < <(find "$STAGING" -type f \( -name '*.sh' -o -name 'eli_diagnose.sh' \) -print0)

cat > "$STAGING/packaging/desktop/ELI_v3.0.desktop.template" <<'DESKTOP_EOF'
[Desktop Entry]
Name=ELI v3.0
GenericName=Local AI Assistant
Comment=Local AI cognitive runtime and assistant
Exec=eli-v3-run gui
Icon=eli-v3
Type=Application
Categories=Utility;
Keywords=ai;assistant;llm;local;eli;
StartupNotify=true
Terminal=false
StartupWMClass=ELI
DESKTOP_EOF

cat > "$STAGING/packaging/desktop/install_desktop_launcher.sh" <<'DESKTOP_INSTALL_EOF'
#!/usr/bin/env bash
# Prefer the redistribution-safe installer (stable eli-v3-run + install_root pointer).
set -euo pipefail
APP_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
exec bash "$APP_ROOT/scripts/install_desktop_apps.sh"
DESKTOP_INSTALL_EOF
chmod +x "$STAGING/packaging/desktop/install_desktop_launcher.sh"

cat > "$STAGING/README_INSTALL.txt" <<README_EOF
ELI v3.0 — portable download-and-run package

Hardware (honest):
  Best tested: Linux x86_64 + NVIDIA GPU.
  Windows/macOS/AMD builds exist; expect rough edges — feedback welcome.

Quick start (easiest):
  chmod +x ELI_Setup.sh && ./ELI_Setup.sh          # guided one-click setup (recommended)
  # If you see "Please install PySide6": bash install.sh --yes --auto-model
  # Full beginner guide: first time Installation/INSTALLATION_GUIDE.md
  # picks chat models from full catalog + installs voice/embedder

GPU acceleration:
  INSTALL_ELI.sh builds llama.cpp for your GPU (CUDA, ROCm or Vulkan) while it installs.
  The AppImage carries no GPU pack (the CUDA one alone is over 1 GiB): it installs the pack
  for your GPU from the gpu-packs release at first launch.

Classic:
  1. ./INSTALL_ELI.sh    (same as ELI_Setup.sh)
  2. ./RUN_ELI.sh

Daily use:
  ./RUN_ELI.sh
  eli    (after INSTALL_ELI.sh installs ~/.local/bin/eli)

Model/voice pack (optional GitHub assets — tag: local-assets-v3.0):
  gh auth login
  ./RUN_ELI.sh --with-github-assets

Desktop launcher:
  ./packaging/desktop/install_desktop_launcher.sh

Data folders (auto-created on first run):
  artifacts/db/  artifacts/runtime/  config/

Linux AppImage: see GitHub Releases — ELI_v3.0-*-x86_64.AppImage
README_EOF

PACKAGE="$OUT_DIR/${APP_NAME}-${VERSION}-linux-portable.tar.gz"
rm -f "$PACKAGE" "$PACKAGE.sha256"
echo "[package] creating $PACKAGE"
(
  cd "$WORK_DIR"
  tar -czf "$PACKAGE" "$(basename "$STAGING")"
)
(cd "$OUT_DIR" && sha256sum "$(basename "$PACKAGE")" > "$(basename "$PACKAGE").sha256")

echo "[package] complete"
echo "  $PACKAGE"
echo "  $PACKAGE.sha256"

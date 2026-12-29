#!/usr/bin/env bash
# Diagnostic only — no modifications
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export ELI_PROJECT_ROOT="$ROOT"
export ELI_DATA_DIR="${ELI_DATA_DIR:-$ROOT/artifacts}"
export ELI_CONFIG_DIR="${ELI_CONFIG_DIR:-$ROOT/config}"
export ELI_MODELS_DIR="${ELI_MODELS_DIR:-$ROOT/models}"
export ELI_CACHE_DIR="${ELI_CACHE_DIR:-$ROOT/cache}"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
cd "$ROOT"
TMPPY=$(mktemp /tmp/eli_diag_XXXXXX.py)

cat > "$TMPPY" << 'ENDPY'
import sys, logging
logging.disable(logging.CRITICAL)

print("=" * 60)
print("HOW A MESSAGE IS READ")
print("=" * 60)
try:
    from eli.execution.router_enhanced import route
    from eli.execution.routing.reading_order import READERS
    print(f"  {len(READERS)} readers, in this order: {', '.join(name for name, _reader in READERS)}")
    for said in ("open spotify", "what time is it?", "how are you getting on?"):
        read = route(said)
        print(f"  \"{said}\" -> {read['action']} (read by {(read.get('meta') or {}).get('priority_pipeline_stage')})")
except Exception as e:
    print(f"  ERROR: {e}")

print()
print("=" * 60)
print("WHAT ELI CAN DO")
print("=" * 60)
try:
    from eli.runtime.capability_sync import CapabilitySync
    found = CapabilitySync().discover()
    asked_for = [name for name, about in found.items() if about.get("routable")]
    print(f"  {len(found)} actions, {len(asked_for)} of them can be asked for in words")
except Exception as e:
    print(f"  ERROR: {e}")
ENDPY

PYTHONPATH="$ROOT" python3 "$TMPPY" 2>/dev/null
rm -f "$TMPPY"

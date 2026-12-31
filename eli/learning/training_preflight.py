from __future__ import annotations

import importlib.util
import json
import re
import sys
from typing import Any

from eli.learning.base_model_resolver import BASE_UNRESOLVED, resolve_base_model_path
from eli.learning import lora_trainer_guard as guard


from eli.core.paths import project_root
PROJECT_ROOT = project_root()

REQUIRED_MODULES = [
    "torch",
    "transformers",
    "peft",
    "accelerate",
    "datasets",
]


def module_available(name: str) -> bool:
    """Whether `name` is imported already or can be found to import; a name set to None in sys.modules
    is blocked."""
    if name in sys.modules:
        return sys.modules[name] is not None
    return importlib.util.find_spec(name) is not None


def module_report() -> dict[str, dict[str, bool]]:
    return {name: {"available": module_available(name)} for name in REQUIRED_MODULES}


def preflight_target(
    target: str,
    base_model_path=None,
    *,
    allow_default_candidates: bool = True,
) -> dict[str, Any]:
    modules = module_report()
    missing_modules = [k for k, v in modules.items() if not v["available"]]

    guard_plan = guard.build_training_plan(target)
    requested_base = (
        base_model_path
        or guard_plan.get("config", {}).get("base_model_path")
        or guard_plan.get("adapter_config", {}).get("base_model_name_or_path")
    )

    base = resolve_base_model_path(
        requested_base,
        allow_default_candidates=allow_default_candidates,
        family=str(guard_plan.get("base_family_declared") or ""),
    )

    problems: list[str] = []

    if not base.get("ok"):
        problems.append(BASE_UNRESOLVED)

    if missing_modules:
        problems.append("missing training modules: " + ", ".join(missing_modules))

    if isinstance(guard_plan, dict):
        guard_plan["warnings"] = [
            w for w in list(guard_plan.get("warnings") or [])
            if not str(w).startswith("base model path missing:")
        ]

    return {
        "ok": True,
        "target": target,
        "can_train": not problems,
        "problems": problems,
        "modules": modules,
        "missing_modules": missing_modules,
        "base_model_resolution": base,
        "guard_plan": guard_plan,
    }


def preflight_all() -> dict[str, Any]:
    """Every declared target, the user's own with ELI's."""
    return {"ok": True, "reports": [preflight_target(t) for t in sorted(guard.allowed_targets())]}


def targets_to_train(request: str = "") -> list[str]:
    """The declared targets a request names, in its order (the autonomy scheduler names the one it found ready), else the
    first that is ready now, else none. eli_phi was trained whatever was named or ready."""
    named = [(hit.start(), t) for t in guard.allowed_targets()
             for hit in [re.search(rf"(?<![\w-]){re.escape(t.lower())}(?![\w-])", (request or "").lower())] if hit]
    return [t for _at, t in sorted(named)] or [str(r["target"]) for r in preflight_all()["reports"] if r.get("can_train")][:1]


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("target", nargs="?", default="all")
    args = ap.parse_args(argv)

    if args.target == "all":
        payload = preflight_all()
    else:
        payload = preflight_target(args.target)

    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

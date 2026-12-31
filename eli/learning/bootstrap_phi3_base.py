from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from eli.core.paths import project_root
from eli.learning.base_model_resolver import _as_path, _rel, inspect_base_candidate

PROJECT_ROOT = project_root()

DEFAULT_REPO_ID = "microsoft/Phi-3-mini-4k-instruct"
DEFAULT_LOCAL_DIR = PROJECT_ROOT / "models/hf/Phi-3-mini-4k-instruct"


def build_bootstrap_plan(
    *,
    repo_id: str = DEFAULT_REPO_ID,
    local_dir: str | Path = DEFAULT_LOCAL_DIR,
    revision: str | None = None,
    execute: bool = False,
) -> dict[str, Any]:
    resolved_local = _as_path(local_dir)
    status = inspect_base_candidate(resolved_local)

    install_cmd = [
        "python3",
        "-m",
        "pip",
        "install",
        "-r",
        "requirements-learning.txt",
    ]

    download_cmd = [
        "python3",
        "-m",
        "eli.learning.bootstrap_phi3_base",
        "--repo-id",
        repo_id,
        "--local-dir",
        _rel(resolved_local),
        "--execute",
    ]
    if revision:
        download_cmd.extend(["--revision", revision])

    return {
        "ok": True,
        "execute": execute,
        "repo_id": repo_id,
        "revision": revision or "",
        "local_dir": str(resolved_local),
        "relative_local_dir": _rel(resolved_local),
        "already_ready": status["ok"],
        "will_download": bool(execute and not status["ok"]),
        "local_status": status,
        "commands": {
            "install_training_deps": " ".join(install_cmd),
            "download_phi3_base": " ".join(download_cmd),
            "recheck_preflight": "python3 -m eli.learning.training_preflight all",
        },
        "notes": [
            "Default mode is dry-run only.",
            "This downloads a trainable Hugging Face Phi-3 base, not a GGUF.",
            "The models/ directory is ignored by git and should stay untracked.",
            "Hugging Face access/network availability may be required.",
        ],
    }


def execute_download(plan: dict[str, Any]) -> dict[str, Any]:
    if plan["already_ready"]:
        plan["download_result"] = {
            "skipped": True,
            "reason": "local base directory already appears trainable",
        }
        return plan

    try:
        from huggingface_hub import snapshot_download
    except Exception as e:
        plan["ok"] = False
        plan["download_result"] = {
            "skipped": False,
            "error": f"Missing huggingface_hub or import failed: {e}",
        }
        return plan

    local_dir = Path(plan["local_dir"])
    local_dir.mkdir(parents=True, exist_ok=True)

    try:
        snapshot_download(
            repo_id=plan["repo_id"],
            revision=plan["revision"] or None,
            local_dir=str(local_dir),
            local_dir_use_symlinks=False,
            allow_patterns=[
                "*.json",
                "*.txt",
                "*.model",
                "*.safetensors",
                "*.bin",
                "*.py",
            ],
            ignore_patterns=[
                "*.gguf",
                "*.onnx",
                "*.h5",
                "*.msgpack",
                "*.tflite",
            ],
        )
    except Exception as e:
        plan["ok"] = False
        plan["download_result"] = {
            "skipped": False,
            "error": str(e),
        }
        return plan

    after = inspect_base_candidate(local_dir)
    plan["local_status_after_download"] = after
    plan["download_result"] = {
        "skipped": False,
        "ok": after["ok"],
    }
    if not after["ok"]:
        plan["ok"] = False

    return plan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bootstrap trainable Phi-3 HF base for ELI LoRA work.")
    parser.add_argument("--repo-id", default=DEFAULT_REPO_ID)
    parser.add_argument("--local-dir", default=str(DEFAULT_LOCAL_DIR))
    parser.add_argument("--revision", default=None)
    parser.add_argument("--execute", action="store_true", help="Actually download the model. Default is dry-run.")
    args = parser.parse_args(argv)

    plan = build_bootstrap_plan(
        repo_id=args.repo_id,
        local_dir=args.local_dir,
        revision=args.revision,
        execute=args.execute,
    )

    if args.execute:
        plan = execute_download(plan)

    print(json.dumps(plan, indent=2))
    return 0 if plan.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())

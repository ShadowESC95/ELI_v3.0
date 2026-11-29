"""Load TOML with the standard library's tomllib (Python 3.11 and newer, the oldest ELI runs on)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Union


def loads_toml(data: bytes) -> Dict[str, Any]:
    text = data.decode("utf-8")
    import tomllib   # in the standard library from Python 3.11, the oldest ELI runs on

    return tomllib.loads(text)


def load_toml(path: Union[str, Path]) -> Dict[str, Any]:
    return loads_toml(Path(path).read_bytes())

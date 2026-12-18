"""Machine-specific research inputs stay outside version control."""
import json
from pathlib import Path

from .core import ROOT


def paths(root: Path) -> dict[str, Path]:
    defaults = {
        "r1": "local-inputs/r1",
        "unseen": "local-inputs/unseen",
        "mapush": "local-inputs/mapush",
        "media": "local-inputs/media",
        "train_python": "local-inputs/train-env/bin/python",
        "r1_progress": "local-inputs/r1-progress",
    }
    config = root / "research.local.json"
    overrides = json.loads(config.read_text(encoding="utf-8")) if config.is_file() else {}
    if not isinstance(overrides, dict) or overrides.keys() - defaults.keys():
        raise ValueError("research.local.json의 경로 이름을 확인하세요.")
    result = {}
    for key, value in {**defaults, **overrides}.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"research.local.json의 {key} 경로를 확인하세요.")
        # Keep interpreter symlinks intact so virtual environments remain active.
        result[key] = root / Path(value).expanduser()
    return result


LOCAL = paths(ROOT)

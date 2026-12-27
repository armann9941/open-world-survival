from __future__ import annotations

import json
import math
import os
from pathlib import Path


RESOLUTIONS = ((960, 640), (1280, 720), (1600, 900))
PARTICLE_QUALITIES = ("low", "medium", "high")


def settings_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    return base / "Wilderland" / "settings.json"


def default_settings() -> dict[str, object]:
    return {
        "resolution": [960, 640],
        "fullscreen": False,
        "vsync": False,
        "master_volume": 0.8,
        "music_volume": 0.35,
        "effects_volume": 0.7,
        "muted": False,
        "particle_quality": "high",
        "screen_shake": True,
        "ui_scale": 1.0,
    }


def validate_settings(values: object) -> dict[str, object]:
    if not isinstance(values, dict):
        raise ValueError("Settings data must be an object")
    defaults = default_settings()
    result = defaults.copy()
    result.update(values)
    resolution = result["resolution"]
    if (
        not isinstance(resolution, list)
        or len(resolution) != 2
        or any(isinstance(value, bool) or not isinstance(value, int) for value in resolution)
        or tuple(resolution) not in RESOLUTIONS
    ):
        raise ValueError("Unsupported display resolution")
    for key in ("fullscreen", "vsync", "muted", "screen_shake"):
        if not isinstance(result[key], bool):
            raise ValueError(f"Invalid boolean setting: {key}")
    for key in ("master_volume", "music_volume", "effects_volume", "ui_scale"):
        value = result[key]
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or (key == "ui_scale" and not 0.8 <= value <= 1.25)
            or (key != "ui_scale" and not 0 <= value <= 1)
        ):
            raise ValueError(f"Invalid numeric setting: {key}")
        result[key] = float(value)
    if result["particle_quality"] not in PARTICLE_QUALITIES:
        raise ValueError("Invalid particle quality")
    return result


def load_settings(path: Path | None = None) -> tuple[dict[str, object], str | None]:
    location = path or settings_path()
    if not location.exists():
        return default_settings(), None
    try:
        values = json.loads(location.read_text(encoding="utf-8"))
        return validate_settings(values), None
    except (OSError, json.JSONDecodeError, ValueError) as error:
        return default_settings(), f"Settings were reset to defaults: {error}"


def save_settings(values: dict[str, object], path: Path | None = None) -> None:
    location = path or settings_path()
    validated = validate_settings(values)
    location.parent.mkdir(parents=True, exist_ok=True)
    temporary = location.with_suffix(location.suffix + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(validated, indent=2) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(location)
    finally:
        if temporary.exists():
            temporary.unlink()

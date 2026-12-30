# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Voice settings and where the speech files live. No speech library is loaded here, so Control Centre can use it.

~/.config/future-os/voice.json: {"on": true, "voice": "cori"}
Speech files (read-only, part of FutureOS New Dawn): /opt/future-voice/{listen,vad,espeak-ng-data,voices/<name>}
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
from pathlib import Path

from .aiconfig import config_file

# Only voices that are free to share: both were trained from scratch on public-domain LibriVox recordings.
# (Piper's Alan is "All Rights Reserved", and most others start from a voice with a research-only licence.)
VOICES = {"cori": "Cori (British woman)", "norman": "Norman (American man)"}
DEFAULT_VOICE = "cori"
SAMPLE = "Hello, I'm Ultron. This is how I sound."


def root() -> Path:
    return Path(os.environ.get("FUTURE_VOICE_DIR", "/opt/future-voice"))


def settings_file() -> Path:
    return config_file().parent / "voice.json"


def _load() -> dict:
    try:
        data = json.loads(settings_file().read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(**changes) -> None:
    path = settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({**_load(), **changes}, indent=2))
    tmp.replace(path)


def enabled() -> bool:
    return _load().get("on", True) is not False


def set_enabled(on: bool) -> None:
    _save(on=bool(on))


def voices() -> dict[str, str]:
    """The voices installed on this PC."""
    return {k: v for k, v in VOICES.items() if (root() / "voices" / k / "tokens.txt").is_file()}


def voice() -> str:
    """The chosen voice, or one that is installed if the chosen one is missing."""
    have, want = voices(), _load().get("voice", DEFAULT_VOICE)
    return want if want in have else next(iter(have), DEFAULT_VOICE)


def set_voice(name: str) -> bool:
    if name not in VOICES:
        return False
    _save(voice=name)
    return True


def installed() -> bool:
    """The speech library and files are on this PC. The library is only in the Orb's own Python; other apps, such
    as Control Centre, reach it through the future-voice command."""
    return bool(voices()) and (root() / "listen" / "tokens.txt").is_file() and \
        (root() / "vad" / "silero_vad.onnx").is_file() and \
        (importlib.util.find_spec("sherpa_onnx") is not None or shutil.which("future-voice") is not None)


def available() -> bool:
    return enabled() and installed()

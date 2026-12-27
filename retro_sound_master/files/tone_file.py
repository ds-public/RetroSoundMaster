"""トーン JSON の保存。形式は documents/08-ToneFormat.md に示す。"""

from pathlib import Path
from typing import Any

from retro_sound_master.files.effect_file import format_json, parse_json
from retro_sound_master.files.storage import save

TONE_EXTENSION = ".rtone.json"


def save_tone(path: Path, document: dict[str, Any], overwrite: bool) -> None:
    content = format_json(document)
    save(path, content, overwrite, lambda saved: parse_json(saved) == document)

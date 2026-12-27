"""RetroMusicMaster 向けのトーン JSON の作成。形式は documents/08-ToneFormat.md に示す。"""

from collections.abc import Mapping
from typing import Any

from retro_synth.fields import FM_SOURCES, OVERRIDES, check_tone

from retro_sound_master.effect.document import Settings, resolve_tone, tone_label
from retro_sound_master.issues import Issue, SettingsError

FORMAT = "retro_tone"
VERSION = 2


def export_tone(settings: Settings, name: str) -> tuple[dict[str, Any], list[Issue]]:
    """検証済みの設定から、1つのトーンの内容と警告を返す。設定は変更しない。"""
    tones = settings["tones"]
    if name not in tones:
        message = f"トーン「{name}」がありません。"
        details = {"value": name, "allowed": list(tones)}
        raise SettingsError([Issue("unknown_reference", message, details)])
    tone = resolve_tone(tones[name])
    check_tone(tone)
    mode = _pitch_mode(tones[name], tone)
    document = {
        "format": FORMAT,
        "version": VERSION,
        "name": tone_label(settings, name),
        "memo": tones[name].get("memo", ""),
        "reference": {"note": "A4", "frequency": 440},
        "pitch_mode": mode,
        "tone": tone,
    }
    warnings = []
    if mode == "unknown":
        message = (
            "元の音高が分からないため、A4 とみなして書き出します。"
            "音階で演奏する場合は、元の音高（root_pitch）を指定してください。"
        )
        path = f"tones.{name}.root_pitch"
        warnings.append(Issue("unknown_pitch", message, {"path": path}))
    replaced = _overrides(settings, name, tone["source"])
    if replaced:
        message = (
            "発音区間で置き換えた値は、トーンの書き出しには含まれません: " + "、".join(replaced)
        )
        warnings.append(Issue("segment_override_excluded", message, {"segments": replaced}))
    return document, warnings


def _pitch_mode(written: Mapping[str, Any], tone: Mapping[str, Any]) -> str:
    """音高の有無を返す。written は編集ファイルのトーン、tone は値を補ったトーンとする。"""
    source = tone["source"]
    if source == "pcm":
        return "unknown" if written.get("root_pitch") is None else "pitched"
    unpitched = (source == "psg" and tone["square_volume"] == 0) or (
        source in FM_SOURCES and all("frequency" in item for item in tone["operators"])
    )
    return "unpitched" if unpitched else "pitched"


def _overrides(settings: Settings, name: str, source: str) -> list[str]:
    """音源固有の項目を置き換えている場所を、s1.duty の形で返す。"""
    return [
        f"{segment['id']}.{key}"
        for channel in settings["channels"]
        for segment in channel["segments"]
        if segment["tone"] == name
        for key in OVERRIDES[source]
        if key in segment
    ]

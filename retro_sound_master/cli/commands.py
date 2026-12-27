"""各コマンドの処理。結果と警告を返す。"""

import json
import subprocess
import sys
from argparse import Namespace
from pathlib import Path
from typing import Any

from retro_sound_master import work
from retro_sound_master.cli.result import ArgumentError
from retro_sound_master.effect import reference
from retro_sound_master.effect.analysis import analyze as analyze_sound
from retro_sound_master.effect.document import (
    Settings,
    effect_duration,
    new_settings,
    validate,
)
from retro_sound_master.effect.editing import (
    apply_operations,
    apply_values,
)
from retro_sound_master.effect.editing import import_sample as apply_sample
from retro_sound_master.effect.synthesis import Sound, synthesize
from retro_sound_master.effect.tone_export import export_tone as create_tone
from retro_sound_master.effect.view import compare, find, summarize_samples
from retro_sound_master.files.audio_file import (
    DEFAULT_QUALITY,
    MAXIMUM_QUALITY,
    encode_ogg,
    encode_wav,
    save_audio,
)
from retro_sound_master.files.effect_file import (
    EXTENSION,
    load_effect,
    parse_json,
    save_effect,
)
from retro_sound_master.files.ogg_library import load_library
from retro_sound_master.files.sample_file import load_sample
from retro_sound_master.files.storage import check_destination, read_bytes
from retro_sound_master.files.tone_file import TONE_EXTENSION, save_tone
from retro_sound_master.issues import Issue, LibraryError, SettingsError

type Outcome = tuple[dict[str, Any], list[Issue]]

_DEFAULT_SECTIONS = 50
_MAXIMUM_SECTIONS = 1000
_MINIMUM_INTERVAL = 0.005


def create(options: Namespace) -> Outcome:
    path = _effect_path(options.file)
    settings = validate(_read_input(options.input)) if options.input else new_settings()
    _save_effect(path, settings, options.force, options.dry_run)
    return {**_summary(options.file, settings), "saved": not options.dry_run}, []


def edit(options: Namespace) -> Outcome:
    if bool(options.set) == bool(options.operations):
        raise ArgumentError("--set と --operations のどちらか一方を指定してください。")
    values = [_parse_assignment(text) for text in options.set or []]
    settings = load_effect(Path(options.file))
    if values:
        edited = apply_values(settings, values)
    else:
        edited = apply_operations(settings, _read_input(options.operations))
    return _save_edited(options, settings, edited)


def import_sample(options: Namespace) -> Outcome:
    for name, value in (("--from", options.start), ("--to", options.end)):
        if value is not None and not 0 <= value < float("inf"):
            raise ArgumentError(f"{name} は0以上の秒数で指定してください。")
    settings = load_effect(Path(options.file))
    sample = load_sample(Path(options.input), options.start, options.end)
    edited = apply_sample(settings, options.tone, sample, options.replace_source)
    result, warnings = _save_edited(options, settings, edited)
    result["sample"] = summarize_samples(sample)
    return result, warnings


def _save_edited(options: Namespace, settings: Settings, edited: Settings) -> Outcome:
    path = Path(options.file)
    if options.output is None:
        _save_effect(path, edited, True, options.dry_run)
    else:
        path = _effect_path(options.output)
        _save_effect(path, edited, options.force, options.dry_run)
    result = {"file": str(path), **compare(settings, edited), "saved": not options.dry_run}
    return result, []


def analyze(options: Namespace) -> Outcome:
    if options.sections is not None and options.interval is not None:
        raise ArgumentError("--sections と --interval は同時に指定できません。")
    if options.sections is not None and not 1 <= options.sections <= _MAXIMUM_SECTIONS:
        raise ArgumentError(f"--sections は1〜{_MAXIMUM_SECTIONS}で指定してください。")
    if options.interval is not None and not options.interval >= _MINIMUM_INTERVAL:
        raise ArgumentError(f"--interval は{_MINIMUM_INTERVAL}以上で指定してください。")
    settings = load_effect(Path(options.file))
    duration = effect_duration(settings)
    if options.channel is not None:
        channels = [item for item in settings["channels"] if item["id"] == options.channel]
        if not channels:
            known = [item["id"] for item in settings["channels"]]
            message = f"チャンネル「{options.channel}」がありません。"
            details = {"value": options.channel, "allowed": known}
            raise SettingsError([Issue("unknown_reference", message, details)])
        if duration:
            # 1つに絞っても、サウンド全体と同じ長さで調べる
            settings = {**settings, "duration": duration, "channels": channels}
    sections = options.sections or _DEFAULT_SECTIONS
    if options.interval is not None:
        sections = max(1, round(duration / options.interval))
        if sections > _MAXIMUM_SECTIONS:
            raise ArgumentError(
                f"区分が{_MAXIMUM_SECTIONS}を超えます。--interval を大きくしてください。"
            )
    sound = _synthesize(settings, 44100)
    result = analyze_sound(sound, min(sections, len(sound.samples)))
    return {"file": options.file, **result}, sound.warnings()


def info(options: Namespace) -> Outcome:
    if options.topic is None:
        return reference.overview(), []
    if options.topic not in reference.TOPICS:
        names = "、".join(reference.TOPICS)
        raise ArgumentError(f"対象は次から選んでください: {names}")
    return reference.describe(options.topic), []


def check(options: Namespace) -> Outcome:
    return _summary(options.file, load_effect(Path(options.file))), []


def show(options: Namespace) -> Outcome:
    settings = load_effect(Path(options.file))
    if options.target is None:
        shown = settings if options.include_samples else summarize_samples(settings)
        return {"file": options.file, "settings": shown}, []
    value = find(settings, options.target)
    if not options.include_samples:
        value = summarize_samples(value)
    return {"file": options.file, "target": options.target, "value": value}, []


def render(options: Namespace) -> Outcome:
    path = Path(options.output)
    if not path.suffix:
        path = path.with_name(path.name + ".wav")
    extension = path.suffix.lower()
    if extension not in (".wav", ".ogg"):
        raise ArgumentError(
            f"出力先の拡張子は .wav または .ogg としてください: {path.suffix}"
        )
    quality = options.quality
    if quality is not None:
        if extension != ".ogg":
            raise ArgumentError("--quality は、出力先が .ogg の場合だけ指定できます。")
        if not 0 <= quality <= MAXIMUM_QUALITY:
            raise ArgumentError(f"--quality は0〜{MAXIMUM_QUALITY}で指定してください。")
    settings = load_effect(Path(options.file))
    check_destination(path, options.force)
    details = {}
    if extension == ".ogg":
        # 時間のかかる合成の前に、変換できるかを確かめる
        load_library()
        quality = DEFAULT_QUALITY if quality is None else quality
        details["quality"] = quality
    sound = _synthesize(settings, options.rate)
    audio = encode_ogg(sound, quality) if extension == ".ogg" else encode_wav(sound)
    if not options.dry_run:
        save_audio(path, audio, options.force)
    result = {
        "file": str(path),
        "format": extension[1:],
        "sample_rate": sound.sample_rate,
        **details,
        "duration": effect_duration(settings),
        "clipping": audio.clipping,
        "saved": not options.dry_run,
    }
    return result, audio.warnings()


def export_tone(options: Namespace) -> Outcome:
    path = Path(options.output)
    if not path.suffix:
        path = path.with_name(path.name + TONE_EXTENSION)
    if not path.name.endswith(TONE_EXTENSION) or path.name == TONE_EXTENSION:
        raise ArgumentError(f"出力先の名前は「名前{TONE_EXTENSION}」としてください。")
    settings = load_effect(Path(options.file))
    document, warnings = create_tone(settings, options.tone)
    if options.dry_run:
        check_destination(path, options.force)
    else:
        save_tone(path, document, options.force)
    result = {
        "file": str(path),
        "tone": options.tone,
        "name": document["name"],
        "source": document["tone"]["source"],
        "pitch_mode": document["pitch_mode"],
        "saved": not options.dry_run,
    }
    return result, warnings


def gui(options: Namespace) -> Outcome:
    """画面を別のプロセスで起動し、表示できた時点で戻る。"""
    command = [_window_python(), "-I", "-X", "utf8", "-m", "retro_sound_master.gui"]
    if options.file:
        path = Path(options.file).resolve()
        load_effect(path)
        command.append(str(path))
    flags = 0
    if sys.platform == "win32":
        # コマンドを実行した端末を閉じても、画面が残るようにする
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        start_new_session=sys.platform != "win32",
    )
    assert process.stdout is not None
    with process.stdout as output:
        line = output.readline()
    status = json.loads(line) if line.strip() else {"code": "internal_error"}
    if status["code"] == "library_missing":
        raise LibraryError([Issue("library_missing", status["message"])])
    if status["code"] != "ready":
        raise RuntimeError(status.get("message") or "画面を起動できませんでした。")
    return {"file": options.file, "started": True}, []


def work_status(options: Namespace) -> Outcome:
    if options.action == "end":
        if options.text is not None:
            raise ArgumentError("work end には、内容を指定できません。")
        return {"state": work.State.IDLE.value, "ended": work.end()}, []
    text = " ".join((options.text or "").split())
    if not 1 <= len(text) <= work.MAXIMUM_TEXT:
        raise ArgumentError(
            f"画面に示す作業の内容を、{work.MAXIMUM_TEXT}文字以内で指定してください。"
        )
    current = work.begin(text) if options.action == "begin" else work.note(text)
    return {"state": current.state.value, "text": current.text}, []


def _window_python() -> str:
    """Windows では、黒い画面が開かない Python を使う。"""
    path = Path(sys.executable).with_name("pythonw.exe")
    return str(path) if path.exists() else sys.executable


def _read_input(name: str) -> Any:
    """JSON の入力を読む。「-」は標準入力を表す。"""
    return parse_json(sys.stdin.buffer.read() if name == "-" else read_bytes(Path(name)))


def _effect_path(name: str) -> Path:
    path = Path(name)
    if not path.name.endswith(EXTENSION) or path.name == EXTENSION:
        raise ArgumentError(f"編集ファイルの名前は「名前{EXTENSION}」としてください。")
    return path


def _save_effect(path: Path, settings: Settings, overwrite: bool, dry_run: bool) -> None:
    if dry_run:
        check_destination(path, overwrite)
    else:
        save_effect(path, settings, overwrite)


def _parse_assignment(text: str) -> tuple[str, Any]:
    """「場所=値」を分ける。値は JSON として読み、読めなければ文字列とする。"""
    path, separator, value = text.partition("=")
    if not separator or not path:
        raise ArgumentError(f"--set は「場所=値」の形で指定してください: {text}")
    try:
        return path, parse_json(value.encode("utf-8"))
    except SettingsError as error:
        if value.startswith(("{", "[")) and not path.endswith(("name", "memo")):
            raise ArgumentError(
                f"値を JSON として読めません: {value}。端末が引用符を取り除いた可能性が"
                "あります。--operations でファイルから指定してください。"
            ) from error
        return path, value


def _synthesize(settings: Settings, sample_rate: int) -> Sound:
    if not effect_duration(settings):
        message = "長さの指定も発音区間もないため、音を合成できません。"
        raise SettingsError([Issue("missing_field", message, {"path": "channels"})])
    return synthesize(settings, sample_rate)


def _summary(file: str, settings: Settings) -> dict[str, Any]:
    """自動で付けた識別子と、計算した長さを確かめられるようにする。"""
    return {
        "file": file,
        "duration": effect_duration(settings),
        "tones": {name: tone["source"] for name, tone in settings["tones"].items()},
        "channels": {
            channel["id"]: [segment["id"] for segment in channel["segments"]]
            for channel in settings["channels"]
        },
    }

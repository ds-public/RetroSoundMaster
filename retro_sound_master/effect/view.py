"""識別子と項目名をつないだ「場所」で、設定の値を調べる。"""

from typing import Any

from retro_synth.fields import OVERRIDES
from retro_synth.sample import sample_duration

from retro_sound_master.effect.document import (
    Settings,
    effect_duration,
    effect_volume,
    resolve_tones,
)
from retro_sound_master.issues import Issue, SettingsError


def complete(settings: Settings) -> dict[str, Any]:
    """省略された項目を初期値で補い、識別子でも引けるようにした設定を返す。"""
    tones = resolve_tones(settings)
    result: dict[str, Any] = {
        "duration": effect_duration(settings),
        "volume": effect_volume(settings),
        **settings,
        "tones": {
            name: _written_form(tone, tones[name]) for name, tone in settings["tones"].items()
        },
    }
    for channel in settings["channels"]:
        result[channel["id"]] = {"volume": 1, **channel}
        for segment in channel["segments"]:
            tone = tones[segment["tone"]]
            inherited = {name: tone[name] for name in OVERRIDES[tone["source"]]}
            result[segment["id"]] = {"volume": 1, **inherited, **segment}
    return result


def _written_form(tone: dict[str, Any], resolved: dict[str, Any]) -> dict[str, Any]:
    """合成用に揃えた音色を、編集ファイルの項目名に戻す。"""
    result = {name: item for name, item in resolved.items() if name != "a4_speed"}
    if tone["source"] == "pcm":
        result["root_pitch"] = tone.get("root_pitch")
    return {**result, **{name: tone[name] for name in ("name", "memo") if name in tone}}


def summarize_samples(value: Any) -> Any:
    """サンプルの波形データを、長さなどの概要に置き換える。"""
    if isinstance(value, list):
        return [summarize_samples(item) for item in value]
    if not isinstance(value, dict):
        return value
    if set(value) == {"rate", "bits", "data"}:
        summary = {"rate": value["rate"], "bits": value["bits"]}
        return {**summary, "duration": sample_duration(value), "data_omitted": True}
    return {name: summarize_samples(item) for name, item in value.items()}


def find(settings: Settings, target: str) -> Any:
    """場所が指す値を返す。"""
    current: Any = complete(settings)
    for name in target.split("."):
        if isinstance(current, list) and name.isdecimal():
            # 並びは1から数える
            current = {str(number): item for number, item in enumerate(current, 1)}
        if not isinstance(current, dict) or name not in current:
            details: dict[str, Any] = {"path": target}
            if isinstance(current, dict):
                details["allowed"] = list(current)
            message = f"指定した場所に項目がありません: {target}"
            raise SettingsError([Issue("unknown_reference", message, details)])
        current = current[name]
    return current


def compare(before: Settings, after: Settings) -> dict[str, list[Any]]:
    """2つの設定の違いを、変わった値、追加したもの、削除したものに分けて返す。"""
    old_objects, new_objects = _objects(before), _objects(after)
    old_view, new_view = complete(before), complete(after)
    changed = []
    removed = [path for path in old_objects if path not in new_objects]
    for path, old in old_objects.items():
        if path not in new_objects:
            continue
        old_values = _flatten(_pick(old_view, path))
        new_values = _flatten(_pick(new_view, path))
        written = [*_flatten(old), *_flatten(new_objects[path])]
        # 初期値のままの要素でも、数が変われば音が変わるため示す
        for kind in ("operators.", "harmonics."):
            counted = [
                [name for name in values if name.startswith(kind)]
                for values in (old_values, new_values)
            ]
            if all(counted):
                written += [name for name in counted[0] if name not in new_values]
                written += [name for name in counted[1] if name not in old_values]
        for name in dict.fromkeys(["duration", *written] if not path else written):
            place = f"{path}.{name}" if path else name
            if name in old_values and name not in new_values and name not in ("name", "memo"):
                removed.append(place)
            elif old_values.get(name) != new_values.get(name):
                changed.append(
                    {
                        "path": place,
                        "before": summarize_samples(old_values.get(name)),
                        "after": summarize_samples(new_values.get(name)),
                    }
                )
    return {
        "changed": changed,
        "added": [path for path in new_objects if path not in old_objects],
        "removed": removed,
    }


def _objects(settings: Settings) -> dict[str, dict[str, Any]]:
    """場所ごとに、書かれている項目を返す。空の場所はサウンド全体を表す。"""
    result = {
        "": {name: settings[name] for name in ("name", "memo", "volume") if name in settings},
        **{f"tones.{name}": tone for name, tone in settings["tones"].items()},
    }
    for channel in settings["channels"]:
        result[channel["id"]] = {
            name: item for name, item in channel.items() if name not in ("id", "segments")
        }
        for segment in channel["segments"]:
            # 移動した区間も変更として示せるよう、属するチャンネルを加える
            result[segment["id"]] = {**segment, "channel": channel["id"]}
    return result


def _pick(view: dict[str, Any], path: str) -> dict[str, Any]:
    if not path:
        return view
    if path.startswith("tones."):
        return view["tones"][path.removeprefix("tones.")]
    values = dict(view[path])
    for channel in view["channels"]:
        if any(segment["id"] == path for segment in channel["segments"]):
            values["channel"] = channel["id"]
    return values


def _flatten(values: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """入れ子の項目を「envelope.release」のような名前に直す。変化曲線は1つの値とする。"""
    result = {}
    for name, item in values.items():
        if name in ("operators", "harmonics"):
            item = {str(number): child for number, child in enumerate(item, 1)}
        if isinstance(item, dict) and "points" not in item and name not in ("tones", "sample"):
            result.update(_flatten(item, f"{prefix}{name}."))
        else:
            result[prefix + name] = item
    return result

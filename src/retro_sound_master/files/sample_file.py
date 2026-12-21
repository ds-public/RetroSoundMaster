"""PCM の素材にする WAV の読み込み。"""

import io
import wave
from pathlib import Path
from typing import Any

import numpy as np
from retro_synth.sample import (
    MAXIMUM_SAMPLE_RATE,
    MAXIMUM_SAMPLE_TIME,
    MINIMUM_SAMPLE_RATE,
    SAMPLE_BITS,
    decode_integers,
    encode_sample,
)

from retro_sound_master.files.storage import read_bytes
from retro_sound_master.issues import Issue, SettingsError


def load_sample(path: Path, start: float | None, end: float | None) -> dict[str, Any]:
    """WAV の一部または全体を、編集ファイルに埋め込む形で返す。"""
    content = read_bytes(path)
    try:
        with wave.open(io.BytesIO(content)) as file:
            channels, width, rate = file.getparams()[:3]
            frames = file.readframes(file.getnframes())
    except (wave.Error, EOFError) as error:
        message = f"非圧縮 PCM の WAV として読めません（{error or '途中で終わっています'}）。"
        raise _error("invalid_audio", path, message) from error
    bits = width * 8
    if bits not in SAMPLE_BITS:
        message = "ビット深度は8、16、24のいずれかにしてください。"
        raise _error("invalid_audio", path, message, value=bits, allowed=list(SAMPLE_BITS))
    if not MINIMUM_SAMPLE_RATE <= rate <= MAXIMUM_SAMPLE_RATE:
        allowed = {"min": MINIMUM_SAMPLE_RATE, "max": MAXIMUM_SAMPLE_RATE}
        message = (
            f"サンプルレートは{MINIMUM_SAMPLE_RATE}〜{MAXIMUM_SAMPLE_RATE} Hz にしてください。"
        )
        raise _error("invalid_audio", path, message, value=rate, allowed=allowed)

    size = channels * width
    values = decode_integers(frames[: len(frames) // size * size], bits)
    values = values.reshape(-1, channels)
    duration = len(values) / rate
    first = 0 if start is None else round(start * rate)
    last = len(values) if end is None else min(len(values), round(end * rate))
    if first >= last:
        message = f"取り込む範囲に波形がありません（素材の長さは{duration:.4g}秒）。"
        raise _error("out_of_range", path, message, allowed={"max": round(duration, 4)})
    if last - first > MAXIMUM_SAMPLE_TIME * rate:
        message = (
            f"取り込めるのは{MAXIMUM_SAMPLE_TIME}秒までです。"
            "--from と --to で使う範囲を指定してください。"
        )
        value = round((last - first) / rate, 4)
        allowed = {"max": MAXIMUM_SAMPLE_TIME}
        raise _error("out_of_range", path, message, value=value, allowed=allowed)
    mono = np.rint(values[first:last].mean(axis=1)).astype(np.int32)
    return encode_sample(mono, rate, bits)


def _error(code: str, path: Path, message: str, **details: Any) -> SettingsError:
    return SettingsError([Issue(code, message, {"file": str(path), **details})])

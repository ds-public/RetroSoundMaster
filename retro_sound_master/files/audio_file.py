"""効果音ファイルの書き出し。"""

import io
import math
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from retro_sound_master.effect.synthesis import Sound, safe_volume
from retro_sound_master.files.ogg_library import load_library
from retro_sound_master.files.storage import save
from retro_sound_master.issues import FileError, Issue

MAXIMUM_QUALITY = 10
DEFAULT_QUALITY = 6
# 長い音を一度に渡すと、soundfile の内部の処理が異常終了する
_BLOCK = 4096


@dataclass(frozen=True)
class AudioData:
    """保存する前の効果音ファイル。peak は、再生したときの最大振幅を示す。"""

    content: bytes
    sound: Sound
    peak: float

    @property
    def clipping(self) -> bool:
        return self.peak > 1

    def warnings(self) -> list[Issue]:
        if self.sound.clipping or not self.clipping:
            return self.sound.warnings()
        limit = safe_volume(self.sound.volume, self.peak)
        message = (
            "Ogg への圧縮で波形が変わり、再生時に音割れする可能性があります。"
            f"全体の音量を{limit:g}以下にするか、品質を上げてください（値は目安）。"
        )
        details = {"path": "volume", "value": self.sound.volume, "allowed": {"max": limit}}
        return [Issue("clipping", message, details)]


def encode_wav(sound: Sound) -> AudioData:
    """16ビット・モノラルの WAV にする。"""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(sound.sample_rate)
        file.writeframes(sound.to_pcm16().tobytes())
    return AudioData(buffer.getvalue(), sound, sound.peak)


def encode_ogg(sound: Sound, quality: int = DEFAULT_QUALITY) -> AudioData:
    """モノラルの Ogg Vorbis にし、読み戻して長さと最大振幅を確かめる。"""
    library = load_library()
    samples = np.clip(sound.samples, -1, 1).astype(np.float32)
    buffer = io.BytesIO()
    try:
        with library.SoundFile(
            buffer,
            "w",
            sound.sample_rate,
            1,
            "VORBIS",
            format="OGG",
            compression_level=1 - quality / MAXIMUM_QUALITY,
        ) as file:
            for start in range(0, len(samples), _BLOCK):
                file.write(samples[start : start + _BLOCK])
        content = buffer.getvalue()
        decoded, rate = library.read(io.BytesIO(content), dtype="float32")
    except (library.SoundFileError, OSError) as error:
        raise _conversion_error(str(error)) from error
    if decoded.shape != samples.shape or rate != sound.sample_rate or not len(decoded):
        raise _conversion_error("変換した音の長さが元と一致しません")
    peak = float(np.abs(decoded).max())
    if not math.isfinite(peak):
        raise _conversion_error("変換した音に正しくない値があります")
    return AudioData(content, sound, max(peak, sound.peak))


def save_audio(path: Path, audio: AudioData, overwrite: bool) -> None:
    save(path, audio.content, overwrite, lambda saved: saved == audio.content)


def save_wav(path: Path, sound: Sound, overwrite: bool) -> None:
    save_audio(path, encode_wav(sound), overwrite)


def _conversion_error(reason: str) -> FileError:
    return FileError([Issue("write_failed", f"Ogg に変換できませんでした（{reason}）。")])

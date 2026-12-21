"""再生機器への出力。"""

import sys
import threading
import time
from typing import Any

import numpy as np

from retro_sound_master.effect.synthesis import Sound

# 使わなくなってから機器を閉じるまでの時間（秒）
_IDLE = 20.0


class PlaybackError(Exception):
    """再生できない理由。"""


class _Playback:
    """鳴らしている1つの音と、機器へ送った位置。"""

    def __init__(self, samples: np.ndarray, repeat: bool) -> None:
        self.samples = samples
        self.repeat = repeat
        self.frame = 0


class Player:
    """1つの音を再生する。再生中に、同じ長さの別の音へ差し替えられる。

    音を送り終えてから実際に聞こえるまでには遅れがあり、すぐに機器を閉じると音の終わりが
    切れる。そのため、鳴らし終えた後も機器を開いたままにし、無音を送り続ける。
    画面の部品には依存せず、状態は呼び出し側が playing と position で調べる。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._library: Any = None
        self._stream: Any = None
        self._playback: _Playback | None = None
        self._last_active = 0.0

    @property
    def playing(self) -> bool:
        playback, stream = self._playback, self._stream
        if playback is None or stream is None or not stream.active:
            return False
        return playback.repeat or self._heard(playback, stream) < len(playback.samples)

    @property
    def position(self) -> float:
        """いま聞こえている位置を秒で返す。"""
        playback, stream = self._playback, self._stream
        if playback is None or stream is None:
            return 0.0
        frame = max(0.0, self._heard(playback, stream))
        length = len(playback.samples)
        frame = frame % length if playback.repeat and length else min(frame, length)
        return frame / stream.samplerate

    def prepare(self) -> None:
        """再生のライブラリを読み込む。利用できない場合は PlaybackError にする。"""
        with self._lock:
            if self._library is None:
                try:
                    import sounddevice
                except (ImportError, OSError) as error:
                    message = f"再生用のライブラリ（sounddevice）を利用できません: {error}"
                    raise PlaybackError(message) from error
                self._library = sounddevice

    def play(self, sound: Sound, repeat: bool = False) -> None:
        self.stop()
        self.prepare()
        stream = self._stream
        if stream is None or not stream.active or stream.samplerate != sound.sample_rate:
            self.close()
            try:
                self._open(sound.sample_rate)
            except self._library.PortAudioError:
                # 起動した後に機器が変わった場合に備え、機器の一覧を作り直して一度だけ試す
                try:
                    self._library._terminate()
                    self._library._initialize()
                    self._open(sound.sample_rate)
                except self._library.PortAudioError as error:
                    raise PlaybackError(f"再生機器を利用できません: {error}") from error
        self._playback = _Playback(sound.to_pcm16(), repeat)

    def replace(self, sound: Sound) -> None:
        """再生位置を保ったまま、音だけを差し替える。"""
        if self._playback:
            self._playback.samples = sound.to_pcm16()

    def set_repeat(self, repeat: bool) -> None:
        """再生中の音を繰り返すかを変える。やめた場合は、今の回の終わりで止まる。"""
        playback, stream = self._playback, self._stream
        if playback and stream and playback.repeat != repeat:
            if len(playback.samples):
                playback.frame %= len(playback.samples)
            playback.repeat = repeat

    def stop(self) -> None:
        self._playback = None
        self._last_active = time.monotonic()

    def poll(self) -> None:
        """しばらく使っていない機器を閉じる。"""
        if self.playing:
            self._last_active = time.monotonic()
        elif self._stream is not None and time.monotonic() - self._last_active > _IDLE:
            self.close()

    def close(self) -> None:
        """機器を閉じる。"""
        self._playback = None
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.abort()
            except self._library.PortAudioError:
                # 再生中に機器が外された場合でも、閉じる処理は行う
                pass
            finally:
                stream.close()

    @staticmethod
    def _heard(playback: _Playback, stream: Any) -> float:
        """聞こえている位置を、機器の遅れを除いた標本の数で返す。"""
        return playback.frame - stream.latency * stream.samplerate

    def _open(self, sample_rate: int) -> None:
        stream = self._library.OutputStream(
            samplerate=sample_rate,
            channels=1,
            dtype="int16",
            device=self._device(),
            latency="low",
            callback=self._fill,
        )
        try:
            stream.start()
        except self._library.PortAudioError:
            stream.close()
            raise
        self._stream = stream

    def _device(self) -> int | None:
        """使う機器の番号を返す。None は再生ライブラリの既定の機器を表す。

        Windows では、既定の機器の変更に追従する「サウンド マッパー」を使う。
        MME の一覧では常に先頭にある。
        """
        if sys.platform == "win32":
            for host in self._library.query_hostapis():
                if host["name"] == "MME" and host["default_output_device"] >= 0:
                    for index in host["devices"]:
                        if self._library.query_devices(index)["max_output_channels"]:
                            return index
        return None

    def _fill(self, output: Any, frames: int, _time: Any, _status: Any) -> None:
        output[:] = 0
        playback = self._playback
        if playback is None:
            return
        samples, start = playback.samples, playback.frame
        if playback.repeat and len(samples):
            output[:, 0] = samples[np.arange(start, start + frames) % len(samples)]
        else:
            part = samples[start : start + frames]
            output[: len(part), 0] = part
        playback.frame = start + frames

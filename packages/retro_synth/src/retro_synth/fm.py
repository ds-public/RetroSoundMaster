"""OPL、OPL3、OPN、DX7 風の FM。オペレーターを共通の部品とする。"""

import math
from collections.abc import Mapping
from functools import cache, partial
from typing import Any

import numpy as np

from retro_synth.algorithms import Algorithm, find_algorithm
from retro_synth.modulation import envelope, stage_envelope
from retro_synth.steps import Samples, fast_sine

# 変調側の出力1に対応する、位相の変化（周期の数）。変調指数では4πにあたる
_MODULATION_CYCLES = 2.0
_MAXIMUM_FREQUENCY = 20000.0
# 1標本ずつの計算で、一度に扱う標本の数。CPU のキャッシュに収まる大きさにする
_BLOCK = 4096
# 正弦波以外の波形を表す表の大きさ
_TABLE_SIZE = 4096


def operator_release(source: str, operator: Mapping[str, Any]) -> float:
    settings = operator["envelope"]
    return settings["times"][3] if source == "dx7" else settings["release"]


def render_fm(
    tone: Mapping[str, Any],
    frequency: Samples,
    overrides: Mapping[str, Samples],
    held: int,
    sample_rate: int,
) -> Samples:
    if sample_rate >= 40000:
        return _render(tone, frequency, overrides, held, sample_rate)
    # 低いサンプルレートでも音色が大きく変わらないよう、2倍で計算してから戻す
    doubled = {name: np.repeat(values, 2) for name, values in overrides.items()}
    samples = _render(tone, np.repeat(frequency, 2), doubled, held * 2, sample_rate * 2)
    kernel = _half_band()
    return np.convolve(samples, kernel)[len(kernel) // 2 :: 2][: len(frequency)]


@cache
def _half_band() -> Samples:
    taps = np.arange(-40, 41)
    kernel = np.sinc(taps * 0.46) * np.kaiser(len(taps), 6)
    return kernel / kernel.sum()


def _render(
    tone: Mapping[str, Any],
    frequency: Samples,
    overrides: Mapping[str, Samples],
    held: int,
    sample_rate: int,
) -> Samples:
    source, operators = tone["source"], tone["operators"]
    algorithm = find_algorithm(source, len(operators), tone["algorithm"])
    renderer = _Renderer(tone, algorithm, frequency, overrides, held, sample_rate)
    output = np.zeros(len(frequency))
    for number in algorithm.carriers:
        operator = operators[number - 1]
        if operator["level"]:
            offset = _wave_table(operator.get("wave", 0)).mean()
            # 実機の波形には上下の偏りがあるため、音として出すときに取り除く
            output += renderer.output(number) - offset * renderer.amplitude(number)
    total = sum(operators[number - 1]["level"] ** 2 for number in algorithm.carriers)
    return output / max(1.0, total)


class _Renderer:
    """必要なオペレーターだけを、変調する側から順に計算する。"""

    def __init__(
        self,
        tone: Mapping[str, Any],
        algorithm: Algorithm,
        frequency: Samples,
        overrides: Mapping[str, Samples],
        held: int,
        sample_rate: int,
    ) -> None:
        self._source = tone["source"]
        self._operators = tone["operators"]
        self._algorithm = algorithm
        self._frequency = frequency
        self._highest = frequency.max()
        self._base_phase = (np.cumsum(frequency) - frequency[0]) / sample_rate
        self._depth = overrides["modulation"] * _MODULATION_CYCLES
        self._feedback = overrides["feedback"] ** 2 * _MODULATION_CYCLES
        self._held = held
        self._sample_rate = sample_rate
        self._outputs: dict[int, Samples] = {}
        self._amplitudes: dict[int, Samples] = {}
        # フィードバックの経路にあるオペレーターを、かかる先から順に並べる
        first, target = algorithm.feedback
        self._loop = [first]
        while self._loop[0] != target:
            self._loop.insert(0, algorithm.modulators[self._loop[0]][0])
        if not self._feedback.any() or not all(
            self._operators[number - 1]["level"] for number in self._loop
        ):
            self._loop = []

    def output(self, number: int) -> Samples:
        if number not in self._outputs:
            if number in self._loop:
                self._render_loop()
            else:
                wave = self._operators[number - 1].get("wave", 0)
                phase = self._phase(number) + self._modulation(number)
                self._outputs[number] = _waveform(phase, wave) * self.amplitude(number)
        return self._outputs[number]

    def amplitude(self, number: int) -> Samples:
        if number not in self._amplitudes:
            operator = self._operators[number - 1]
            create = stage_envelope if self._source == "dx7" else envelope
            shape = create(
                operator["envelope"], self._held, len(self._frequency), self._sample_rate
            )
            self._amplitudes[number] = (shape * operator["level"]) ** 2
        return self._amplitudes[number]

    def _phase(self, number: int) -> Samples:
        """発音の開始を0とした、通算の周期数を返す。"""
        operator = self._operators[number - 1]
        if "frequency" in operator:
            count = len(self._frequency)
            return np.arange(count) * (operator["frequency"] / self._sample_rate)
        ratio = operator["ratio"] * 2 ** (operator["detune"] / 1200)
        if self._highest * ratio <= _MAXIMUM_FREQUENCY:
            return self._base_phase * ratio
        frequency = np.minimum(self._frequency * ratio, _MAXIMUM_FREQUENCY)
        return (np.cumsum(frequency) - frequency[0]) / self._sample_rate

    def _modulation(self, number: int) -> Samples | float:
        sources = [
            source
            for source in self._algorithm.modulators.get(number, ())
            if source not in self._loop or number not in self._loop
            if self._operators[source - 1]["level"]
        ]
        return self._depth * sum(self.output(source) for source in sources) if sources else 0.0

    def _render_loop(self) -> None:
        """前の出力が次の計算に必要なため、1標本ずつ計算する。

        直前の2標本の平均を戻すことで、実機と同じく細かい振動を抑える。
        """
        wave = self._operators[self._loop[0] - 1].get("wave", 0)
        scale = _TABLE_SIZE if wave else 2 * math.pi
        columns = [self._feedback / 2 * scale]
        for number in self._loop:
            phase = self._phase(number) + self._modulation(number)
            columns.append((phase - np.floor(phase)) * scale)
            amplitude = self.amplitude(number)
            if number != self._loop[-1]:
                # 次のオペレーターへの変調の深さまで、先に掛けておく
                amplitude = amplitude * self._depth * scale
            columns.append(amplitude)
        if wave:
            table = _wave_table(wave).tolist()
            calculate = partial(_table_loop, table)
        else:
            calculate = (_sine_loop, _sine_loop_2, _sine_loop_3)[len(self._loop) - 1]
        last = previous = 0.0
        output = np.empty(len(self._frequency))
        for start in range(0, len(output), _BLOCK):
            block = slice(start, start + _BLOCK)
            values = calculate(last, previous, *(column[block].tolist() for column in columns))
            output[block] = values
            last, previous = values[-1], values[-2] if len(values) > 1 else last
        self._outputs[self._loop[-1]] = output
        # 途中のオペレーターは、戻した量が分かったのでまとめて計算できる
        shift = np.zeros(len(output))
        shift[1:] += output[:-1]
        shift[2:] += output[:-2]
        shift *= self._feedback / 2
        for number in self._loop[:-1]:
            phase = self._phase(number) + self._modulation(number) + shift
            self._outputs[number] = fast_sine(phase) * self.amplitude(number)
            shift = self._depth * self._outputs[number]


# 以下の繰り返しは処理時間の大部分を占めるため、関数の呼び出しや分岐を省いて書く。
# 「previous + (previous := last)」は、直前の2標本の和を求めると同時に、1標本ずつずらす


def _sine_loop(
    last: float,
    previous: float,
    feedback: list[float],
    phase: list[float],
    amplitude: list[float],
) -> list[float]:
    sine = math.sin
    return [
        last := level * sine(position + strength * (previous + (previous := last)))
        for strength, position, level in zip(feedback, phase, amplitude)
    ]


def _table_loop(
    table: list[float],
    last: float,
    previous: float,
    feedback: list[float],
    phase: list[float],
    amplitude: list[float],
) -> list[float]:
    mask = _TABLE_SIZE - 1
    # 負の位相を整数にするときの丸めの向きを揃えるため、大きな周期を足す
    base = 8 * _TABLE_SIZE
    return [
        last := level
        * table[int(position + strength * (previous + (previous := last)) + base) & mask]
        for strength, position, level in zip(feedback, phase, amplitude)
    ]


def _sine_loop_2(
    last: float,
    previous: float,
    feedback: list[float],
    phase1: list[float],
    level1: list[float],
    phase2: list[float],
    level2: list[float],
) -> list[float]:
    sine = math.sin
    return [
        last := a2 * sine(p2 + a1 * sine(p1 + strength * (previous + (previous := last))))
        for strength, p1, a1, p2, a2 in zip(feedback, phase1, level1, phase2, level2)
    ]


def _sine_loop_3(
    last: float,
    previous: float,
    feedback: list[float],
    phase1: list[float],
    level1: list[float],
    phase2: list[float],
    level2: list[float],
    phase3: list[float],
    level3: list[float],
) -> list[float]:
    sine = math.sin
    return [
        last := a3
        * sine(
            p3
            + a2 * sine(p2 + a1 * sine(p1 + strength * (previous + (previous := last))))
        )
        for strength, p1, a1, p2, a2, p3, a3 in zip(
            feedback, phase1, level1, phase2, level2, phase3, level3
        )
    ]


def _waveform(phase: Samples, wave: int) -> Samples:
    """オペレーターの波形を返す。番号0の正弦波は、すべての FM で使う。"""
    if wave == 0:
        return fast_sine(phase)
    index = ((phase - np.floor(phase)) * _TABLE_SIZE).astype(np.int32)
    # 丸めの誤差で、ちょうど1周期になる場合がある
    return _wave_table(wave)[index & (_TABLE_SIZE - 1)]


@cache
def _wave_table(wave: int) -> Samples:
    """OPL 系の波形の1周期分を返す。"""
    position = (np.arange(_TABLE_SIZE) + 0.5) / _TABLE_SIZE
    first_half = position < 0.5
    sine, double = np.sin(2 * np.pi * position), np.sin(4 * np.pi * position)
    table = [
        sine,
        np.where(first_half, sine, 0.0),
        np.abs(sine),
        np.where(position % 0.5 < 0.25, np.abs(sine), 0.0),
        np.where(first_half, double, 0.0),
        np.where(first_half, np.abs(double), 0.0),
        np.where(first_half, 1.0, -1.0),
        # 実機の対数の表と同じく、半周期で16オクターブ分小さくなる
        np.where(first_half, 2.0 ** (-32 * position), -(2.0 ** (-32 * (1 - position)))),
    ][wave]
    table.flags.writeable = False
    return table

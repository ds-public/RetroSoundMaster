"""音名と周波数の変換。A4 = 440 Hz、中央のドを C4 とする。"""

import math
import re

_NOTE = re.compile(r"([A-G])(#?)(-?\d{1,2})([+-]\d{1,3}(?:\.\d{1,4})?)?", re.ASCII)
_SEMITONES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def note_to_frequency(note: str) -> float | None:
    """C5、F#4、C5+25 などを周波数にする。音名として読めない場合は None を返す。"""
    match = _NOTE.fullmatch(note)
    if not match:
        return None
    letter, sharp, octave, cents = match.groups()
    semitones = _SEMITONES[letter] + len(sharp) + 12 * (int(octave) - 4) - 9
    return 440 * 2 ** ((semitones + float(cents or 0) / 100) / 12)


def frequency_to_note(frequency: float) -> str:
    """最も近い音名を返す。100分の5半音以上ずれている場合は、ずれも付ける。"""
    position = 12 * math.log2(frequency / 440) + 57
    nearest = round(position)
    cents = round((position - nearest) * 100)
    note = f"{_NAMES[nearest % 12]}{nearest // 12}"
    return note if abs(cents) < 5 else f"{note}{cents:+d}"


def to_frequency(pitch: float | str) -> float:
    """検証済みの音程を周波数にする。"""
    frequency = note_to_frequency(pitch) if isinstance(pitch, str) else pitch
    if frequency is None:
        raise ValueError(f"音名として読めません: {pitch}")
    return frequency

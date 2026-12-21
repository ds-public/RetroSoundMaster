"""合成した音が、保存した基準音から変わっていないことを確かめる。"""

import wave
from collections import Counter
from pathlib import Path

import numpy as np
import pytest
from retro_synth.fields import SOURCES

from retro_sound_master.effect.synthesis import synthesize
from retro_sound_master.files.audio_file import save_wav
from retro_sound_master.files.effect_file import load_effect

REFERENCES = sorted((Path(__file__).resolve().parent / "references").glob("*.rsm.json"))


def read(path):
    with wave.open(str(path), "rb") as file:
        return np.frombuffer(file.readframes(file.getnframes()), dtype="<i2").astype(int)


def test_every_source_has_references():
    counts = Counter(load_effect(path)["tones"]["a"]["source"] for path in REFERENCES)
    assert len(REFERENCES) >= 24
    assert all(counts[source] >= 3 for source in SOURCES)


@pytest.mark.parametrize("path", REFERENCES, ids=lambda path: path.name.split(".")[0])
def test_reference(path, tmp_path):
    save_wav(tmp_path / "a.wav", synthesize(load_effect(path), 44100), overwrite=False)
    actual = read(tmp_path / "a.wav")
    expected = read(path.with_name(path.name.replace(".rsm.json", ".wav")))
    assert len(actual) == len(expected)
    assert np.abs(expected).max() > 1000
    # 計算機による丸めの違いとして、16ビットの1段階までを認める
    assert np.abs(actual - expected).max() <= 1

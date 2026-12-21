"""見本が、そのまま使えることを確かめる。"""

from pathlib import Path

import pytest

from retro_sound_master.effect.synthesis import synthesize
from retro_sound_master.files.effect_file import load_effect

SAMPLES = sorted((Path(__file__).resolve().parents[2] / "Samples").glob("*.rsm.json"))


@pytest.mark.parametrize("path", SAMPLES, ids=lambda path: path.name)
def test_sample(path):
    sound = synthesize(load_effect(path), 44100)
    assert sound.peak > 0.1
    assert not sound.clipping

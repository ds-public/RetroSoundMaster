"""書き出した効果音だけで再生できることを、pygame で確かめる。

ブラウザは起動に時間がかかるため、players/browsers.py を個別に実行する。
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "players"))

from pygame_player import MIXER_RATES, check_sounds  # noqa: E402
from sounds import create_sounds  # noqa: E402


@pytest.fixture(scope="module")
def paths(tmp_path_factory):
    pytest.importorskip("soundfile")
    return create_sounds(tmp_path_factory.mktemp("sounds"))


@pytest.mark.parametrize("rate", MIXER_RATES)
def test_pygame(paths, monkeypatch, rate):
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    pygame = pytest.importorskip("pygame")
    pygame.mixer.init(frequency=rate, size=-16, channels=2, allowedchanges=0)
    try:
        assert check_sounds(paths, rate) == []
    finally:
        pygame.mixer.quit()

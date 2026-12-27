"""再生の確認に使う効果音ファイルを作る。

WAV を3種類のサンプルレートで各1つと、Ogg を1つ、効果音だけのフォルダに書き出す。
"""

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOUNDS = HERE / "sounds"
DURATION = 1.2
# 音程を確かめる範囲（秒）と、そこで鳴る周波数
PITCHES = ((0.1, 0.35, 440), (0.5, 0.75, 880))
FILES = {
    "wav-22050.wav": 22050,
    "wav-44100.wav": 44100,
    "wav-48000.wav": 48000,
    "ogg-44100.ogg": 44100,
}


def create_sounds(folder: Path = SOUNDS) -> list[Path]:
    folder.mkdir(exist_ok=True)
    paths = []
    for name, rate in FILES.items():
        path = folder / name
        command = [sys.executable, "-I", "-X", "utf8", "-m", "retro_sound_master", "render"]
        command += [HERE / "player.rsm.json", "--output", path, "--rate", str(rate), "--force"]
        completed = subprocess.run(command, capture_output=True, encoding="utf-8")
        if completed.returncode:
            raise RuntimeError(completed.stdout)
        paths.append(path)
    return paths


if __name__ == "__main__":
    for created in create_sounds():
        print(created)

"""書き出した効果音を pygame で読み込み、長さと音程を確かめる。

ゲーム側のサンプルレートが効果音と違う場合も、音程と長さが変わらないことを確かめる。
--play を付けると、実際に音を鳴らす。
"""

import argparse
import os
import sys
import time

import numpy as np
from sounds import DURATION, PITCHES, create_sounds

MIXER_RATES = (22050, 44100, 48000)


def check_sounds(paths, rate: int) -> list[str]:
    """初期化済みの pygame で読み込み、誤りの説明を返す。"""
    import pygame

    problems = []
    for path in paths:
        samples = pygame.sndarray.array(pygame.mixer.Sound(str(path))).astype(float)
        if samples.ndim > 1:
            samples = samples[:, 0]
        name = f"{path.name}（ゲーム側 {rate} Hz）"
        if abs(len(samples) / rate - DURATION) > 0.01:
            problems.append(f"{name}: 長さが {len(samples) / rate:.4f} 秒")
        for start, end, expected in PITCHES:
            part = samples[round(start * rate) : round(end * rate)]
            # 正負が入れ替わる回数から周波数を求める
            rising = np.flatnonzero((part[:-1] < 0) & (part[1:] >= 0))
            measured = (len(rising) - 1) * rate / (rising[-1] - rising[0])
            if abs(1200 * np.log2(measured / expected)) > 10:
                problems.append(f"{name}: {expected} Hz のはずが {measured:.1f} Hz")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--play", action="store_true", help="実際に音を鳴らす")
    options = parser.parse_args()
    if not options.play:
        os.environ["SDL_AUDIODRIVER"] = "dummy"
    import pygame

    paths = create_sounds()
    problems = []
    for rate in MIXER_RATES:
        pygame.mixer.init(frequency=rate, size=-16, channels=2, allowedchanges=0)
        problems += check_sounds(paths, rate)
        if options.play:
            for path in paths:
                print(f"{path.name}（ゲーム側 {rate} Hz）を再生します")
                pygame.mixer.Sound(str(path)).play()
                time.sleep(DURATION + 0.4)
        pygame.mixer.quit()
    print(f"pygame-ce {pygame.version.ver}、SDL {'.'.join(map(str, pygame.version.SDL))}")
    print("\n".join(problems) or "すべて合格")
    return bool(problems)


if __name__ == "__main__":
    sys.exit(main())

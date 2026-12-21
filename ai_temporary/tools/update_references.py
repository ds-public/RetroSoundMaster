"""基準音を作り直す。

意図して音を変えたときに実行し、理由と合成エンジンの版を記録する。
"""

from pathlib import Path

from retro_sound_master.effect.synthesis import synthesize
from retro_sound_master.files.audio_file import save_wav
from retro_sound_master.files.effect_file import load_effect

DIRECTORY = Path(__file__).resolve().parent.parent / "tests" / "references"


def main() -> None:
    for path in sorted(DIRECTORY.glob("*.rsm.json")):
        output = path.with_name(path.name.replace(".rsm.json", ".wav"))
        save_wav(output, synthesize(load_effect(path), 44100), overwrite=True)
        print(output.name)


if __name__ == "__main__":
    main()

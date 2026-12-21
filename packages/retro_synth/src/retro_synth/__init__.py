"""レトロ風の音色を合成するエンジン。

NumPy だけに依存し、ファイルの入出力、画面、音の再生は扱わない。
仕様は documents/09-SynthEngine.md に示す。
"""

from retro_synth.engine import release_time, render

__all__ = ["release_time", "render"]
__version__ = "0.3.0"

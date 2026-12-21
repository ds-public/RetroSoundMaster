"""試聴する音を用意する。画面と再生のライブラリには依存しない。"""

from collections.abc import Collection, Set
from dataclasses import InitVar, dataclass, field

from retro_sound_master.effect.document import Settings, effect_duration, effect_volume
from retro_sound_master.effect.synthesis import Samples, Sound, mix, synthesize_channels


@dataclass
class Preview:
    """チャンネルごとに合成した音。消音と単独再生は、合成し直さずに切り替える。"""

    settings: Settings
    sample_rate: int
    # 直前の音。変わっていないチャンネルは、合成し直さずに引き継ぐ
    previous: InitVar["Preview | None"] = None
    channels: dict[str, Samples] = field(init=False)
    sound: Sound = field(init=False)

    def __post_init__(self, previous: "Preview | None") -> None:
        duration = effect_duration(self.settings)
        kept = previous._reusable(self, duration) if previous else {}
        changed = [item for item in self.settings["channels"] if item["id"] not in kept]
        # チャンネルを減らしても、全体の長さは変わらないようにする
        partial = {**self.settings, "channels": changed, "duration": duration}
        made = synthesize_channels(partial, self.sample_rate)
        self.channels = {
            item["id"]: kept[item["id"]] if item["id"] in kept else made[item["id"]]
            for item in self.settings["channels"]
        }
        # 音割れなどの表示には、書き出す音と同じ、全チャンネルの音を使う
        self.sound = self.mix(set(self.channels))

    def _reusable(self, following: "Preview", duration: float) -> dict[str, Samples]:
        """following でもそのまま使える、チャンネルの波形を返す。"""
        before, after = self.settings, following.settings
        if (
            self.sample_rate != following.sample_rate
            or effect_duration(before) != duration
            or effect_volume(before) != effect_volume(after)
        ):
            return {}
        channels = {item["id"]: item for item in before["channels"]}
        return {
            item["id"]: self.channels[item["id"]]
            for item in after["channels"]
            if channels.get(item["id"]) == item
            and all(
                before["tones"][segment["tone"]] == after["tones"][segment["tone"]]
                for segment in item["segments"]
            )
        }

    def mix(self, audible: Set[str]) -> Sound:
        channels = (samples for name, samples in self.channels.items() if name in audible)
        return mix(channels, self.settings, self.sample_rate)


def audible_channels(settings: Settings, muted: Set[str], solo: Set[str]) -> set[str]:
    """聞こえるチャンネルを返す。単独再生の指定があれば、それだけを鳴らす。"""
    names = {channel["id"] for channel in settings["channels"]}
    return names & solo if names & solo else names - muted


def only_segments(settings: Settings, names: Collection[str]) -> tuple[Settings, float]:
    """選んだ発音区間だけを鳴らす設定と、その最初の区間の開始時刻を返す。

    前の無音を省き、余韻の終わりまで鳴らす。区間どうしの間隔は保つ。
    """
    chosen = [
        segment["start"]
        for channel in settings["channels"]
        for segment in channel["segments"]
        if segment["id"] in names
    ]
    start = min(chosen)
    channels = [
        {
            **channel,
            "segments": [
                {**segment, "start": round(segment["start"] - start, 4)}
                for segment in channel["segments"]
                if segment["id"] in names
            ],
        }
        for channel in settings["channels"]
    ]
    rest = {name: item for name, item in settings.items() if name != "duration"}
    return {**rest, "channels": channels}, start

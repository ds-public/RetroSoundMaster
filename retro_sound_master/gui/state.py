"""編集中の効果音と、選択・消音の状態。

設定の変更は、コマンドと同じ操作（effect.editing）を通して行う。
"""

from collections.abc import Iterable
from typing import Any

from PySide6.QtCore import QObject, Signal

from retro_sound_master.effect.document import (
    Settings,
    new_settings,
    resolve_tones,
    tone_label,
)
from retro_sound_master.effect.editing import apply_operations
from retro_sound_master.effect.view import compare, complete
from retro_sound_master.gui.history import History, Snapshot
from retro_sound_master.gui.preview import audible_channels
from retro_sound_master.gui.text import OVERRIDE_NAMES
from retro_sound_master.issues import SettingsError


class State(QObject):
    """画面の部品が共有する状態。変わったことをシグナルで知らせる。"""

    settings_changed = Signal()
    selection_changed = Signal()
    audible_changed = Signal()
    saved_changed = Signal()
    # 利用者の操作、取り消し、AI の更新で音が変わったとき
    edited = Signal()
    failed = Signal(str)
    notified = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.muted: set[str] = set()
        self.solo: set[str] = set()
        self.selection: tuple[str, ...] = ()
        self.shown_tone = ""
        # 長さを変えるときに、変化曲線も伸縮させるか
        self.stretch = True
        self.history = History()
        self._set(new_settings(), ())
        self.saved = self.original = self.settings

    # 参照

    @property
    def channels(self) -> list[dict[str, Any]]:
        return self.settings["channels"]

    @property
    def audible(self) -> set[str]:
        return audible_channels(self.settings, self.muted, self.solo)

    @property
    def modified(self) -> bool:
        """保存した内容から変わっているか。取り消しで戻した場合は変わっていない扱い。"""
        return self.settings is not self.saved and self.settings != self.saved

    @property
    def selected(self) -> str | None:
        """主に操作する区間。複数を選んだ場合は、最後に選んだもの。"""
        return self.selection[-1] if self.selection else None

    @property
    def segment(self) -> dict[str, Any] | None:
        """選択した区間を、省略した項目を補って返す。"""
        return self.complete[self.selected] if self.selected else None

    @property
    def written_segment(self) -> dict[str, Any] | None:
        """選択した区間を、ファイルに書かれたとおりに返す。"""
        return self.find_segment(self.selected)[1] if self.selected else None

    def find_segment(self, identifier: str) -> tuple[dict[str, Any], dict[str, Any]]:
        for channel in self.channels:
            for segment in channel["segments"]:
                if segment["id"] == identifier:
                    return channel, segment
        raise KeyError(identifier)

    def tone(self, name: str) -> dict[str, Any]:
        return self.complete["tones"][name]

    def label(self, name: str) -> str:
        """音色を選ぶ欄に示す文字列を返す。名前だけでは区別できないため、ID も添える。"""
        shown = tone_label(self.settings, name)
        return name if shown == name else f"{shown}（{name}）"

    def set_name(self, path: str, name: str, label: str) -> None:
        """表示用の名前を変える。空なら項目を消す。"""
        if name:
            self.set_value(path, name, label)
        else:
            self.apply([{"op": "unset", "path": path}], label)

    def written_tone(self, name: str) -> dict[str, Any]:
        return self.settings["tones"][name]

    def resolved_tone(self, name: str) -> dict[str, Any]:
        """合成エンジンに渡す形の音色を返す。"""
        return self._resolved[name]

    def usage(self, tone: str) -> int:
        """音色を使っている区間の数を返す。"""
        return sum(segment["tone"] == tone for segment in self.ordered())

    def ordered(self) -> list[dict[str, Any]]:
        """すべての区間を、時刻の順に返す。"""
        segments = [item for channel in self.channels for item in channel["segments"]]
        return sorted(segments, key=lambda item: item["start"])

    # 設定の変更

    def open(self, settings: Settings) -> None:
        """別の効果音に切り替える。取り消しの記録と消音は引き継がない。"""
        self.history.clear()
        self.muted.clear()
        self.solo.clear()
        self.saved = self.original = settings
        self._set(settings, ())
        # 2つ以上ある場合は選ばずに始め、そのまま再生すると全体が鳴るようにする
        segments = self.ordered()
        self.selection = (segments[0]["id"],) if len(segments) == 1 else ()
        self._follow_tone()
        self._emit()
        self.audible_changed.emit()

    def reload(self, settings: Settings) -> None:
        """外部で更新された設定を、取り消せる1回の操作として読み込む。"""
        self.saved = self.original = settings
        self.commit(settings, "AI の更新の読み込み")
        self.saved_changed.emit()

    def apply(
        self, operations: list[dict[str, Any]], label: str, select_new: bool = False
    ) -> bool:
        """操作を適用する。誤りがあれば何も変えず、理由を知らせる。"""
        try:
            settings = apply_operations(self.settings, {"operations": operations})
        except SettingsError as error:
            self.failed.emit(error.issues[0].message)
            return False
        before = {item["id"] for item in self.ordered()}
        selection = None
        if select_new:
            added = [
                item["id"]
                for channel in settings["channels"]
                for item in channel["segments"]
                if item["id"] not in before
            ]
            selection = tuple(added)
        self.commit(settings, label, selection)
        return True

    def set_value(self, path: str, value: Any, label: str) -> bool:
        return self.apply([{"op": "set", "path": path, "value": value}], label)

    def commit(
        self, settings: Settings, label: str, selection: tuple[str, ...] | None = None
    ) -> None:
        if settings == self.settings:
            return
        lost = self._lost_curves(settings)
        self.history.record(Snapshot(self.settings, self.selection, label))
        self._set(settings, self.selection if selection is None else selection)
        self._emit()
        self.edited.emit()
        if lost:
            self.notified.emit(f"新しい音源で使えない項目を削除しました: {'、'.join(lost)}")

    def undo(self) -> None:
        self._restore(self.history.undo(self.settings, self.selection))

    def redo(self) -> None:
        self._restore(self.history.redo(self.settings, self.selection))

    def mark_saved(self) -> None:
        self.saved = self.settings
        self.saved_changed.emit()

    def _restore(self, snapshot: Snapshot | None) -> None:
        if snapshot:
            self._set(snapshot.settings, snapshot.selection)
            self._emit()
            self.edited.emit()

    def _set(self, settings: Settings, selection: Iterable[str]) -> None:
        self.settings = settings
        self.complete = complete(settings)
        self._resolved = resolve_tones(settings)
        known = {item["id"] for item in self.ordered()}
        self.selection = tuple(item for item in selection if item in known)
        names = {channel["id"] for channel in settings["channels"]}
        self.muted &= names
        self.solo &= names
        self._follow_tone()

    def _emit(self) -> None:
        self.settings_changed.emit()
        self.selection_changed.emit()

    def _lost_curves(self, settings: Settings) -> list[str]:
        """音源の切り替えで消えた、区間の項目を返す。"""
        changes = compare(self.settings, settings)
        switched = any(item["path"].endswith(".source") for item in changes["changed"])
        known = {item["id"] for item in self.ordered()}
        if not switched:
            return []
        parts = [path.split(".") for path in changes["removed"] if "." in path]
        return [
            f"{segment} の{OVERRIDE_NAMES.get(name, name)}"
            for segment, name, *_ in parts
            if segment in known
        ]

    # 選択と消音

    def select(self, segment: str, toggle: bool = False) -> None:
        if not toggle:
            self.set_selection((segment,))
        elif segment in self.selection:
            rest = tuple(item for item in self.selection if item != segment)
            self.set_selection(rest or self.selection)
        else:
            self.set_selection((*self.selection, segment))

    def set_selection(self, selection: tuple[str, ...]) -> None:
        if selection != self.selection:
            self.selection = selection
            self._follow_tone()
            self.selection_changed.emit()

    def select_all(self) -> None:
        self.set_selection(tuple(item["id"] for item in self.ordered()))

    def select_next(self, step: int) -> None:
        """時刻の順に、隣の区間を選ぶ。"""
        names = [item["id"] for item in self.ordered()]
        if names:
            index = names.index(self.selected) + step if self.selected else 0
            self.select(names[max(0, min(index, len(names) - 1))])

    def show_tone(self, name: str) -> None:
        """区間の選択を変えずに、音色の設定に表示する音色を変える。"""
        if name != self.shown_tone:
            self.shown_tone = name
            self.selection_changed.emit()

    def _follow_tone(self) -> None:
        segment = self.segment
        # 同じ区間を編集している間は、表示中の音色を変えない
        if segment and getattr(self, "_followed", None) != (self.selected, segment["tone"]):
            self.shown_tone = segment["tone"]
            self._followed = (self.selected, segment["tone"])
        if self.shown_tone not in self.settings["tones"]:
            names = list(self.settings["tones"])
            self.shown_tone = segment["tone"] if segment else (names[0] if names else "")

    def set_muted(self, channel: str, enabled: bool) -> None:
        self._toggle(self.muted, channel, enabled)

    def set_solo(self, channel: str, enabled: bool) -> None:
        self._toggle(self.solo, channel, enabled)

    def _toggle(self, names: set[str], channel: str, enabled: bool) -> None:
        if (channel in names) != enabled:
            names.symmetric_difference_update({channel})
            self.audible_changed.emit()

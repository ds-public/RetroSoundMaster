"""取り消しとやり直し。画面のライブラリには依存しない。"""

from dataclasses import dataclass

from retro_sound_master.effect.document import Settings

# 仕様の「少なくとも100回」に余裕を持たせる。変わらない部分は共有されるため、
# サンプルを含む設定でも使用量は増えにくい
_LIMIT = 300


@dataclass(frozen=True)
class Snapshot:
    """ある時点の設定と、選択していた区間。label は、この後に行った操作の名前。"""

    settings: Settings
    selection: tuple[str, ...]
    label: str = ""


class History:
    def __init__(self) -> None:
        self._past: list[Snapshot] = []
        self._future: list[Snapshot] = []

    @property
    def undo_label(self) -> str | None:
        return self._past[-1].label if self._past else None

    @property
    def redo_label(self) -> str | None:
        return self._future[-1].label if self._future else None

    def clear(self) -> None:
        self._past.clear()
        self._future.clear()

    def record(self, before: Snapshot) -> None:
        self._past.append(before)
        del self._past[:-_LIMIT]
        self._future.clear()

    def undo(self, settings: Settings, selection: tuple[str, ...]) -> Snapshot | None:
        return self._move(self._past, self._future, settings, selection)

    def redo(self, settings: Settings, selection: tuple[str, ...]) -> Snapshot | None:
        return self._move(self._future, self._past, settings, selection)

    @staticmethod
    def _move(
        source: list[Snapshot],
        target: list[Snapshot],
        settings: Settings,
        selection: tuple[str, ...],
    ) -> Snapshot | None:
        if not source:
            return None
        snapshot = source.pop()
        target.append(Snapshot(settings, selection, snapshot.label))
        return snapshot

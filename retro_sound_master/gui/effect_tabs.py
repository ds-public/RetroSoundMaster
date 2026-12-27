"""開いているサウンドのタブ。表示中の 1 つは State が持ち、ほかの内容はここに残す。"""

import os
import re
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import QTabBar, QWidget

from retro_sound_master.effect.document import new_settings
from retro_sound_master.files.effect_file import EXTENSION
from retro_sound_master.gui.disk import DiskFile
from retro_sound_master.gui.state import Shown, State
from retro_sound_master.gui.tips import CLOSE_TAB, describe

MAXIMUM_EFFECTS = 16
NEW_TITLE = "新しいサウンド"
# タブに示す名前の幅の上限（ピクセル）。長い名前は途中を省く
_NAME_WIDTH = 180


@dataclass(eq=False)
class Document:
    """開いている 1 つのサウンド。"""

    disk: DiskFile | None = None
    # まだ保存していない間の名前と、保存先の候補
    title: str = NEW_TITLE
    suggested: Path = Path(f"sound{EXTENSION}")
    # 表示していない間の内容。表示中は State が持つため、使わない
    shown: Shown = field(default_factory=lambda: Shown.opened(new_settings()))
    # 時間軸の範囲と横の位置。None なら、全体が収まる範囲で示す
    view: tuple[float, int] | None = None
    # 次に表示したときに出す知らせと、警告か
    notice: tuple[str, bool] | None = None

    @property
    def path(self) -> Path | None:
        return self.disk.path if self.disk else None

    @property
    def name(self) -> str:
        """画面に示すファイル名を返す。"""
        return self.path.name if self.path else self.title

    @property
    def stem(self) -> str:
        return self.name.removesuffix(EXTENSION)

    @property
    def default_path(self) -> Path:
        """保存先や書き出し先の候補を返す。"""
        return self.path or self.suggested

    def reset(self) -> None:
        """まだ保存していない、新しいサウンドに戻す。内容は変えない。"""
        fresh = Document()
        self.disk, self.title, self.suggested = None, fresh.title, fresh.suggested
        self.view = self.notice = None


class EffectTabs(QTabBar):
    """サウンドの並びとタブの表示。切り替えと保存は、主画面が行う。"""

    chosen = Signal(object)
    close_requested = Signal(object)
    # 右クリックしたサウンドと、画面全体での位置
    menu_requested = Signal(object, QPoint)

    def __init__(self, state: State) -> None:
        super().__init__()
        self._state = state
        # タブと同じ順に並べる
        self.documents: list[Document] = []
        self.current = Document()
        self.setDocumentMode(True)
        self.setExpanding(False)
        self.setMovable(True)
        self.setTabsClosable(True)
        self.setUsesScrollButtons(True)
        self.setElideMode(Qt.TextElideMode.ElideNone)
        # 押した後も、Space などを画面全体の操作に使う
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.add(self.current)
        self.tabMoved.connect(lambda old, new: self.documents.insert(new, self.documents.pop(old)))
        self.currentChanged.connect(lambda index: self.chosen.emit(self.documents[index]))
        self.tabCloseRequested.connect(
            lambda index: self.close_requested.emit(self.documents[index])
        )

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        index = self.tabAt(event.pos())
        if index >= 0:
            self.menu_requested.emit(self.documents[index], event.globalPos())

    # 参照

    def content(self, document: Document) -> State | Shown:
        """サウンドの今の内容を返す。"""
        return self._state if document is self.current else document.shown

    @property
    def unsaved(self) -> list[Document]:
        return [item for item in self.documents if self.content(item).modified]

    @property
    def untouched(self) -> bool:
        """表示中のサウンドが、起動した直後と同じ内容か。"""
        return self.current.disk is None and self._state.settings == new_settings()

    @property
    def has_room(self) -> bool:
        return len(self.documents) < MAXIMUM_EFFECTS

    def find(self, path: Path) -> Document | None:
        key = _key(path)
        return next((item for item in self.documents if item.path and _key(item.path) == key), None)

    def neighbor(self, step: int) -> Document:
        """step だけ右のサウンドを返す。端の次は、反対の端とする。"""
        index = self.documents.index(self.current) + step
        return self.documents[index % len(self.documents)]

    def copy(self) -> Document:
        """表示中のサウンドの、まだ保存していない複製を作る。"""
        source = self.current
        # 複製をさらに複製しても、(1)(1) とせずに番号を進める
        base = re.sub(r"\([0-9]+\)$", "", source.stem) or source.stem
        folder = source.default_path.parent
        used = {item.stem for item in self.documents}
        for number in count(1):
            title = f"{base}({number})"
            path = folder / f"{title}{EXTENSION}"
            if title not in used and not path.exists():
                break
        shown = Shown.opened(self._state.settings)
        # どこにも保存していないため、未保存として扱う
        shown.saved = {}
        return Document(title=title, suggested=path, shown=shown)

    # 表示

    def add(self, document: Document) -> None:
        self.documents.append(document)
        self.blockSignals(True)
        index = self.addTab("")
        self.blockSignals(False)
        button: QWidget | None = self.tabButton(index, QTabBar.ButtonPosition.RightSide)
        if button:
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            describe(self, special=((button, CLOSE_TAB),))
        self.refresh()

    def remove(self, document: Document) -> None:
        index = self.documents.index(document)
        self.blockSignals(True)
        self.documents.pop(index)
        self.removeTab(index)
        self.blockSignals(False)

    def refresh(self) -> None:
        """選択中のタブ、名前、未保存の印を、今の内容に合わせる。"""
        self.blockSignals(True)
        if self.current in self.documents:
            self.setCurrentIndex(self.documents.index(self.current))
        for index, item in enumerate(self.documents):
            text = self.fontMetrics().elidedText(
                item.stem, Qt.TextElideMode.ElideMiddle, _NAME_WIDTH
            )
            # & は、そのままではショートカットの印として扱われる
            text = text.replace("&", "&&")
            text += "*" if self.content(item).modified else ""
            if self.tabText(index) != text:
                self.setTabText(index, text)
            place = item.path or "まだ保存していないサウンド"
            self.setTabToolTip(index, f"{item.stem}\n{place}")
        self.blockSignals(False)


def _key(path: Path) -> str:
    return os.path.normcase(path.resolve())

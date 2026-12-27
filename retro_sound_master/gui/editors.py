"""値を入力する部品。

範囲外の値は確定せず、許容範囲を示す。確定した値は、呼び出し側が設定に反映する。
"""

from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFocusEvent, QKeyEvent, QKeySequence, QWheelEvent
from PySide6.QtWidgets import QComboBox, QInputDialog, QLineEdit, QWidget
from retro_synth.fields import Number

from retro_sound_master.effect.document import PITCH
from retro_sound_master.effect.pitch import note_to_frequency


class InvalidValue(ValueError):
    """確定できない入力。メッセージに許容範囲を含める。"""


def parse_number(entry: str, field: Number, factor: float = 1) -> int | float | None:
    """入力を数値にする。factor は、設定の値に対する表示の倍率（ミリ秒なら1000）。"""
    entry = _normalize(entry)
    if not entry and field.optional:
        return None
    limits = f"{field.minimum * factor:g}〜{field.maximum * factor:g}"
    try:
        value = float(entry) / factor
    except ValueError:
        raise InvalidValue(f"数値で入力してください（{limits}）") from None
    if field.integer and value != int(value):
        raise InvalidValue(f"整数で入力してください（{limits}）")
    # 無限大と非数も、この比較で除かれる
    if not field.minimum <= value <= field.maximum:
        raise InvalidValue(f"{limits} の範囲で入力してください")
    value = round(value, 4)
    return int(value) if value == int(value) else value


def parse_pitch(entry: str, optional: bool = False) -> int | float | str | None:
    entry = _normalize(entry).removesuffix("Hz").strip()
    if not entry and optional:
        return None
    note = entry[:1].upper() + entry[1:]
    frequency = note_to_frequency(note)
    if frequency is None:
        try:
            float(entry)
        except ValueError:
            message = "C5、F#4、C5+25 のような音名か、周波数（Hz）で入力してください"
            raise InvalidValue(message) from None
        return parse_number(entry, PITCH)
    if not PITCH.minimum <= frequency <= PITCH.maximum:
        limits = f"{PITCH.minimum:g}〜{PITCH.maximum:g} Hz"
        raise InvalidValue(f"{limits} の範囲で入力してください（{note} は約{frequency:.1f} Hz）")
    return note


def _normalize(entry: str) -> str:
    """日本語入力のままでも使えるよう、全角の数字と記号を半角にする。"""
    table = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
    return entry.translate(table).replace("−", "-").replace("　", " ").strip()


class ValueEditor(QLineEdit):
    """1つの値の入力欄。Enter か、ほかの場所への移動で確定する。"""

    def __init__(
        self,
        name: str,
        read: Callable[[], Any],
        write: Callable[[Any], Any],
        parse: Callable[[str], Any],
        show: Callable[[Any], str],
        report: Callable[[str], None],
    ) -> None:
        super().__init__()
        self.setObjectName(name)
        self.setAccessibleName(name)
        self._read, self._write = read, write
        self._parse, self._show, self._report = parse, show, report
        self.setMinimumWidth(56)
        self.returnPressed.connect(self._enter)
        self.refresh()

    def refresh(self) -> None:
        """設定の値を表示する。入力の途中なら、入力を残す。"""
        if not (self.isModified() and self.hasFocus()):
            self.setText(self._show(self._read()))
            self.setModified(False)
            self._mark("")

    def commit(self) -> bool:
        if not self.isModified():
            return True
        try:
            value = self._parse(self.text())
        except InvalidValue as error:
            self._mark(str(error))
            self._report(f"{self.accessibleName()}: {error}")
            return False
        # 反映で表示が更新されるよう、先に入力中の印を外す
        self.setModified(False)
        if value != self._read():
            self._write(value)
        self.refresh()
        return True

    def _enter(self) -> None:
        if self.commit():
            # 続けて Space で再生できるよう、入力を終える
            self.clearFocus()

    def _mark(self, message: str) -> None:
        # 項目の説明を消さないよう、誤りは別に持つ
        self.setProperty("problem", message)
        self.setStyleSheet("border: 1px solid #d13438;" if message else "")

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason and not self.commit():
            self.setModified(False)
            self.setText(self._show(self._read()))
            self._mark("")

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.setModified(False)
            self.refresh()
            self.clearFocus()
            return
        super().keyPressEvent(event)

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_Space:
            # 値に空白は使わない。入力した値を反映して、そのまま再生できるようにする
            self.commit()
            event.ignore()
            return False
        if event.type() == QEvent.Type.ShortcutOverride and not self.isModified():
            # 入力していないときの Ctrl+Z などは、サウンドの「元に戻す」として扱う
            if event.matches(QKeySequence.StandardKey.Undo) or event.matches(
                QKeySequence.StandardKey.Redo
            ):
                event.ignore()
                return False
        return super().event(event)


def number_editor(
    name: str,
    field: Number,
    read: Callable[[], Any],
    write: Callable[[Any], Any],
    report: Callable[[str], None],
    unit: str = "",
    factor: float = 1,
    empty: str = "なし",
) -> ValueEditor:
    """数値の入力欄を返す。empty は、空欄にしたときの意味を示す。"""

    def show(value: Any) -> str:
        return "" if value is None else plain(value, factor)

    editor = ValueEditor(
        name, read, write, lambda entry: parse_number(entry, field, factor), show, report
    )
    if field.optional:
        editor.setPlaceholderText(empty)
    limits = f"{field.minimum * factor:g}〜{field.maximum * factor:g}{unit}"
    editor.setStatusTip(limits)
    return editor


def plain(value: float, factor: float = 1) -> str:
    """指数を使わず、余分な0を付けない表記を返す。"""
    shown = f"{round(value * factor, 4):.4f}".rstrip("0").rstrip(".")
    return "0" if shown in ("", "-0") else shown


class Selector(QComboBox):
    """選択肢の入力欄。利用者が選んだときだけ反映する。"""

    def __init__(
        self,
        name: str,
        options: Callable[[], Sequence[tuple[Any, str]]],
        read: Callable[[], Any],
        write: Callable[[Any], Any],
    ) -> None:
        super().__init__()
        self.setObjectName(name)
        self.setAccessibleName(name)
        self._options, self._read, self._write = options, read, write
        self._values: list[Any] = []
        self.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.setMinimumContentsLength(8)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.activated.connect(self._choose)
        self.refresh()

    def refresh(self) -> None:
        options = self._options()
        self._values = [value for value, _ in options]
        labels = [label for _, label in options]
        if labels != [self.itemText(index) for index in range(self.count())]:
            self.clear()
            self.addItems(labels)
        value = self._read()
        self.setCurrentIndex(self._values.index(value) if value in self._values else -1)

    def _choose(self, index: int) -> None:
        if self._values[index] != self._read():
            self._write(self._values[index])
        # 反映できなかった場合は、元の選択に戻す
        self.refresh()

    def wheelEvent(self, event: QWheelEvent) -> None:
        # 設定の一覧をスクロールしている途中で、値が変わることを防ぐ
        event.ignore()


def ask_name(parent: QWidget, title: str, name: str) -> str | None:
    """表示用の名前の入力を求める。空なら空の文字列、取りやめた場合は None を返す。"""
    entry, accepted = QInputDialog.getText(
        parent, title, "表示用の名前（空にすると、名前を消します）", text=name
    )
    return entry.strip() if accepted else None


def ask_memo(parent: QWidget, memo: str) -> str | None:
    """メモの入力を求める。取りやめた場合は None を返す。"""
    entry, accepted = QInputDialog.getMultiLineText(parent, "メモ", "メモ", memo)
    return entry if accepted else None

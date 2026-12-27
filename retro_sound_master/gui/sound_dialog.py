"""サウンド全体の設定。名前、メモ、音量、長さを 1 つの画面で変える。"""

from dataclasses import replace
from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QWidget,
)

from retro_sound_master.effect.document import EFFECT_VOLUME, LENGTH, effect_duration
from retro_sound_master.effect.editing import apply_operations
from retro_sound_master.gui.editors import InvalidValue, parse_number, plain
from retro_sound_master.gui.state import State
from retro_sound_master.gui.tips import SOUND, describe
from retro_sound_master.issues import SettingsError


class SoundDialog(QDialog):
    """サウンドの設定。変わった項目だけを、まとめて 1 回の操作にする。"""

    def __init__(self, parent: QWidget | None, state: State) -> None:
        super().__init__(parent)
        self.setWindowTitle("サウンドの設定")
        self.setMinimumWidth(460)
        self._settings = settings = state.settings
        self.name = QLineEdit(settings.get("name", ""))
        self.memo = QPlainTextEdit(settings.get("memo", ""))
        self.memo.setTabChangesFocus(True)
        self.volume = QDoubleSpinBox(decimals=3, singleStep=0.05)
        self.volume.setRange(EFFECT_VOLUME.minimum, EFFECT_VOLUME.maximum)
        self.volume.setValue(state.complete["volume"])
        # 表示の桁で丸めた値を、変更したものと間違えないようにする
        self._volume = self.volume.value()
        self.automatic = QCheckBox("最後の音の余韻が終わるまでにする")
        self.automatic.setChecked("duration" not in settings)
        # 区間がない間は長さが 0 になり、そのままでは確定できないため、1 秒を示す
        self.length = QLineEdit(plain(effect_duration(settings) or 1, 1000))
        self.length.setDisabled(self.automatic.isChecked())
        self._length = self.length.text()
        self.automatic.toggled.connect(self.length.setDisabled)
        self.problem = QLabel()
        self.problem.setWordWrap(True)
        self.problem.setStyleSheet("color: #e5484d;")
        self.problem.hide()

        form = QFormLayout(self)
        form.addRow("名前", self.name)
        form.addRow("メモ", self.memo)
        form.addRow("全体の音量", self.volume)
        form.addRow("全体の長さ", self.automatic)
        form.addRow("長さ（ミリ秒）", self.length)
        form.addRow(self.problem)
        kind = QDialogButtonBox.StandardButton
        buttons = QDialogButtonBox(kind.Ok | kind.Cancel)
        buttons.button(kind.Ok).setText("OK")
        buttons.button(kind.Cancel).setText("キャンセル")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        special = [(getattr(self, name), entry) for name, entry in SOUND.items()]
        describe(self, special=(*special, (buttons.button(kind.Ok), "変えた内容を反映します")))

    def operations(self) -> list[dict[str, Any]]:
        """変わった項目だけを変える操作を返す。長さに誤りがあれば InvalidValue を送出する。"""
        steps: list[dict[str, Any]] = []
        for path, value in (
            ("name", self.name.text().strip()),
            ("memo", self.memo.toPlainText()),
        ):
            if value != self._settings.get(path, ""):
                steps.append(
                    {"op": "set", "path": path, "value": value}
                    if value
                    else {"op": "unset", "path": path}
                )
        if self.volume.value() != self._volume:
            steps.append({"op": "set", "path": "volume", "value": round(self.volume.value(), 4)})
        written = "duration" in self._settings
        if self.automatic.isChecked():
            if written:
                steps.append({"op": "unset", "path": "duration"})
        elif not written or self.length.text() != self._length:
            length = parse_number(self.length.text(), replace(LENGTH, optional=False), 1000)
            if length != self._settings.get("duration"):
                steps.append({"op": "set", "path": "duration", "value": length})
        return steps

    def accept(self) -> None:
        """反映できない内容なら、理由を示して入力を残す。"""
        try:
            steps = self.operations()
            if steps:
                apply_operations(self._settings, {"operations": steps})
        except InvalidValue as error:
            self._show_problem(f"長さ: {error}")
        except SettingsError as error:
            self._show_problem(error.issues[0].message)
        else:
            super().accept()

    def _show_problem(self, message: str) -> None:
        self.problem.setText(message)
        self.problem.show()

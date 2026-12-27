"""ゲーム用の効果音の書き出しの設定。"""

from dataclasses import dataclass

from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from retro_sound_master.effect.synthesis import SAMPLE_RATES
from retro_sound_master.files.audio_file import MAXIMUM_QUALITY
from retro_sound_master.gui.tips import EXPORT, QUALITY, SAMPLE_RATE, describe
from retro_sound_master.issues import LibraryError


@dataclass(frozen=True)
class ExportSettings:
    """書き出しの設定。形式は wav または ogg とする。"""

    format: str
    sample_rate: int
    quality: int


class ExportDialog(QDialog):
    def __init__(
        self, parent: QWidget | None, settings: ExportSettings, problem: LibraryError | None
    ) -> None:
        """problem には、Ogg を書き出せない場合の理由を渡す。"""
        super().__init__(parent)
        self.setWindowTitle("効果音の書き出し")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)

        self.wav = QRadioButton("WAV（標準）")
        self.ogg = QRadioButton("Ogg Vorbis")
        formats = QButtonGroup(self)
        formats.addButton(self.wav)
        formats.addButton(self.ogg)
        form.addRow("形式", self.wav)
        form.addRow("", self.ogg)
        if problem:
            self.ogg.setText("Ogg Vorbis（利用できません）")
            self.ogg.setEnabled(False)
            form.addRow("", self._create_note(problem))

        self.rate = QComboBox()
        for rate in SAMPLE_RATES:
            self.rate.addItem(f"{rate} Hz", rate)
        self.rate.setCurrentIndex(self.rate.findData(settings.sample_rate))
        form.addRow("サンプルレート", self.rate)

        self.quality = QSpinBox()
        self.quality.setRange(0, MAXIMUM_QUALITY)
        self.quality.setValue(settings.quality)
        self.quality.setEnabled(False)
        self.ogg.toggled.connect(self.quality.setEnabled)
        line = QHBoxLayout()
        line.addWidget(self.quality)
        line.addWidget(QLabel(f"0〜{MAXIMUM_QUALITY}。大きいほど高音質"), 1)
        form.addRow("Ogg の品質", line)
        (self.ogg if settings.format == "ogg" and not problem else self.wav).setChecked(True)

        buttons = QDialogButtonBox()
        accept = buttons.addButton("保存先を選ぶ…", QDialogButtonBox.ButtonRole.AcceptRole)
        accept.setDefault(True)
        buttons.addButton("キャンセル", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        describe(self, EXPORT, ((self.rate, SAMPLE_RATE), (self.quality, QUALITY)))

    @property
    def settings(self) -> ExportSettings:
        extension = "ogg" if self.ogg.isChecked() else "wav"
        return ExportSettings(extension, self.rate.currentData(), self.quality.value())

    def _create_note(self, problem: LibraryError) -> QWidget:
        """理由と、コピーできる導入のコマンドを示す。"""
        issue = problem.issues[0]
        note = QWidget()
        layout = QVBoxLayout(note)
        layout.setContentsMargins(0, 0, 0, 8)
        message = QLabel(f"※ {issue.message}")
        message.setWordWrap(True)
        layout.addWidget(message)
        line = QHBoxLayout()
        self.command = QLineEdit(issue.details["command"])
        self.command.setReadOnly(True)
        self.command.setCursorPosition(0)
        self.copy = QPushButton("コピー")
        # Enter で、書き出しではなくコピーが動くことを防ぐ
        self.copy.setAutoDefault(False)
        self.copy.clicked.connect(self._copy_command)
        line.addWidget(self.command, 1)
        line.addWidget(self.copy)
        layout.addLayout(line)
        return note

    def _copy_command(self) -> None:
        QApplication.clipboard().setText(self.command.text())
        self.copy.setText("コピーしました")

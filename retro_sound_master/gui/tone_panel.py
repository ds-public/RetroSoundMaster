"""トーンの設定。音源に応じた項目を表示し、編集する。"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFormLayout,
    QGroupBox,
    QHeaderView,
    QInputDialog,
    QLineEdit,
    QMenu,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
)
from retro_synth.algorithms import algorithm_numbers
from retro_synth.fields import (
    FM_SOURCES,
    Choice,
    Flag,
    Group,
    Items,
    Number,
    Numbers,
)
from retro_synth.sample import MAXIMUM_SAMPLE_TIME, sample_duration

from retro_sound_master.effect.document import TONE_FIELDS
from retro_sound_master.effect.editing import import_sample
from retro_sound_master.effect.templates import TEMPLATES
from retro_sound_master.files.sample_file import load_sample
from retro_sound_master.gui import text
from retro_sound_master.gui.diagrams import (
    AlgorithmDiagram,
    EnvelopeDiagram,
    HarmonicsDiagram,
    SampleDiagram,
    WaveDiagram,
)
from retro_sound_master.gui.editors import (
    InvalidValue,
    ValueEditor,
    parse_number,
    parse_pitch,
    plain,
)
from retro_sound_master.gui.panels import (
    Panel,
    button_of,
    create_form,
    new_tone_name,
    row,
)
from retro_sound_master.gui.qt_dialogs import FileDialog
from retro_sound_master.gui.state import State
from retro_sound_master.gui.tips import GRID, TONE
from retro_sound_master.issues import IssueError

_TEMPLATE_NAMES = {
    "sine": "正弦波",
    "triangle": "三角波",
    "saw": "のこぎり波",
    "square": "矩形波",
    "organ": "オルガン",
    "bell": "鐘",
}
_WAVE_COUNTS = (16, 32, 64, 128)


class TonePanel(Panel):
    tips = TONE

    def __init__(self, state: State) -> None:
        super().__init__(state, "トーンの設定", 440)
        self.rebuild_now()

    def structure(self) -> object:
        name = self.state.shown_tone
        if not name:
            return None
        tone = self.state.tone(name)
        source = tone["source"]
        count = len(tone["operators"]) if source in FM_SOURCES else 0
        return source, count, bool(tone.get("loop"))

    # 参照

    @property
    def _name(self) -> str:
        return self.state.shown_tone

    @property
    def _tone(self) -> dict[str, Any]:
        return self.state.tone(self._name)

    def _set(self, path: str, value: Any, label: str) -> bool:
        return self.state.set_value(f"tones.{self._name}.{path}", value, label)

    def _operation(self, operation: str, label: str, **arguments: Any) -> bool:
        return self.state.apply([{"op": operation, **arguments}], label)

    # 構成

    def fill(self, layout: QVBoxLayout) -> None:
        form = create_form()
        tones = self.selector("トーン", self._tone_options, lambda: self._name, self.state.show_tone)
        form.addRow("トーン", row(tones, self._menu_button()))
        layout.addLayout(form)
        if not self._name:
            return
        source = self._tone["source"]
        form.addRow("", self.label(self._usage_text))
        self.name(
            form,
            lambda: f"tones.{self._name}.name",
            lambda: self.state.written_tone(self._name).get("name", ""),
        )
        form.addRow(
            "音源",
            self.selector(
                "音源",
                lambda: list(text.SOURCE_NAMES.items()),
                lambda: self._tone["source"],
                self._change_source,
            ),
        )
        groups = []
        for key, field in TONE_FIELDS[source].items():
            if isinstance(field, Group):
                groups.append((key, field))
            elif isinstance(field, Number | Choice | Flag):
                self._add_field(form, key, field, (key,))
        if source in FM_SOURCES:
            self._fill_fm(layout, source)
        elif source == "wavetable":
            self._fill_wave(layout)
        elif source == "additive":
            self._fill_harmonics(layout)
        elif source == "pcm":
            self._fill_sample(layout, form)
        for key, field in sorted(groups, key=lambda item: item[0] != "envelope"):
            if key != "loop":
                layout.addWidget(self._group(key, field))
        last = create_form()
        self.memo(
            last,
            lambda: f"tones.{self._name}.memo",
            lambda: self.state.written_tone(self._name).get("memo", ""),
        )
        layout.addLayout(last)

    def _add_field(
        self, form: QFormLayout, key: str, field: Number | Choice | Flag, path: tuple[str, ...]
    ) -> None:
        """1つの項目の入力欄を加える。path はトーンの中での場所。"""
        label = text.short_label(field)

        def read() -> Any:
            value: Any = self._tone
            for name in path:
                value = value.get(name) if isinstance(value, dict) else None
            return value

        def write(value: Any) -> None:
            place = f"tones.{self._name}.{'.'.join(path)}"
            if value is None and not (isinstance(field, Number) and field.optional):
                self._operation("unset", label, path=place)
            else:
                self.state.set_value(place, value, label)

        if isinstance(field, Choice):
            form.addRow(
                label,
                self.selector(
                    label,
                    lambda: [(value, text.choice(value)) for value in field.values],
                    read,
                    write,
                ),
            )
        elif isinstance(field, Flag):
            form.addRow("", self.check(label, read, write))
        elif key == "algorithm":
            form.addRow(label, self.selector(label, self._algorithm_options, read, write))
        else:
            unit, factor = text.unit_of(field)
            editor = self.number(label, field, read, write, unit, factor)
            hint = []
            if text.is_squared(key):
                hint = [self.label(lambda: text.decibels((read() or 0) ** 2))]
            form.addRow(label, row(editor, *([unit.strip()] if unit else []), *hint))

    def _group(self, key: str, field: Group) -> QGroupBox:
        box = QGroupBox(text.short_label(field))
        layout = QVBoxLayout(box)
        if key == "envelope":
            diagram = EnvelopeDiagram()
            self.bind(lambda: diagram.show_envelope(self._tone["envelope"]))
            layout.addWidget(diagram)
        form = create_form()
        for name, child in field.fields.items():
            assert isinstance(child, Number | Choice | Flag)
            self._add_field(form, name, child, (key, name))
        layout.addLayout(form)
        return box

    # トーンの管理

    def _tone_options(self) -> list[tuple[str, str]]:
        return [(name, self.state.label(name)) for name in self.state.settings["tones"]]

    def _usage_text(self) -> str:
        count = self.state.usage(self._name)
        used = f"{count}区間で使用" if count else "どの区間でも使っていない"
        segment = self.state.segment
        if segment and segment["tone"] != self._name:
            used += "。選択中の区間のトーンではない"
        return used

    def _menu_button(self) -> QToolButton:
        button = QToolButton()
        button.setText("トーンの操作")
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(button)
        menu.addAction("追加…", self._add_tone)
        menu.addAction("複製…", self._copy_tone)
        menu.addAction("ID を変更…", self._rename_tone)
        copy = menu.addAction("コピー", self.state.copy_tone)
        paste = menu.addAction("貼り付け", self.state.paste_tone)
        remove = menu.addAction("削除", self._remove_tone)

        def update() -> None:
            copy.setEnabled(bool(self._name))
            paste.setEnabled(self.state.clipboard.tone is not None)
            remove.setEnabled(bool(self._name) and not self.state.usage(self._name))

        menu.aboutToShow.connect(update)
        button.setMenu(menu)
        return button

    def _ask_name(self, title: str, name: str) -> str | None:
        entry, accepted = QInputDialog.getText(
            self, title, "トーン ID（コマンドと区間の割り当てに使う名前）", QLineEdit.EchoMode.Normal, name
        )
        return entry.strip() if accepted and entry.strip() else None

    def _add_tone(self) -> None:
        name = self._ask_name("トーンの追加", new_tone_name(self.state, "tone"))
        if name and self._operation("add_tone", "トーンの追加", name=name, tone={"source": "psg"}):
            self.state.show_tone(name)

    def _copy_tone(self) -> None:
        source = self._name
        name = self._ask_name("トーンの複製", new_tone_name(self.state, source))
        if name and self.state.apply(
            [{"op": "copy_tone", "from": source, "to": name}], "トーンの複製"
        ):
            self.state.show_tone(name)

    def _rename_tone(self) -> None:
        source = self._name
        name = self._ask_name("トーン ID の変更", source)
        if name and self.state.apply(
            [{"op": "rename_tone", "from": source, "to": name}], "トーン ID の変更"
        ):
            self.state.show_tone(name)

    def _remove_tone(self) -> None:
        if len(self.state.settings["tones"]) == 1:
            self.state.failed.emit("最後のトーンは削除できません")
            return
        self._operation("remove_tone", "トーンの削除", name=self._name)

    def _change_source(self, source: str) -> None:
        if source == "pcm":
            self._import_sample()
        else:
            self._operation("change_source", "音源の切り替え", tone=self._name, source=source)

    # FM

    def _algorithm_options(self) -> list[tuple[int, str]]:
        tone = self._tone
        numbers = algorithm_numbers(tone["source"], len(tone["operators"]))
        return [(number, str(number)) for number in numbers]

    def _fill_fm(self, layout: QVBoxLayout, source: str) -> None:
        if source == "opl3":
            form = create_form()
            form.addRow(
                "オペレーターの数",
                self.selector(
                    "オペレーターの数",
                    lambda: [(2, "2"), (4, "4")],
                    lambda: len(self._tone["operators"]),
                    self._set_operator_count,
                ),
            )
            layout.addLayout(form)
        diagram = AlgorithmDiagram()

        def refresh() -> None:
            tone = self._tone
            diagram.show_algorithm(tone["source"], len(tone["operators"]), tone["algorithm"])

        self.bind(refresh)
        layout.addWidget(diagram)
        items = TONE_FIELDS[source]["operators"]
        assert isinstance(items, Items)
        rows = _operator_rows(items.item)
        count = len(self._tone["operators"])
        table = _Table([str(number) for number in range(1, count + 1)], rows, self.state)
        table.read = self._read_operator
        table.write = self._write_operator
        self.bind(table.refresh)
        layout.addWidget(table)

    def _set_operator_count(self, count: int) -> None:
        written = self.state.written_tone(self._name).get("operators", [{}, {}])
        operators = [*written, *[{} for _ in range(count - len(written))]][:count]
        # 接続方法の番号は、数によって意味が変わるため初期値に戻す
        steps: list[dict[str, Any]] = []
        if "algorithm" in self.state.written_tone(self._name):
            steps.append({"op": "unset", "path": f"tones.{self._name}.algorithm"})
        path = f"tones.{self._name}.operators"
        self.state.apply(
            [*steps, {"op": "set", "path": path, "value": operators}], "オペレーターの数"
        )

    def _read_operator(self, cell: "_Row", column: int) -> Any:
        operator = self._tone["operators"][column]
        value: Any = operator
        for name in cell.path:
            value = value[name] if isinstance(name, int) else value.get(name)
        return value

    def _write_operator(self, cell: "_Row", column: int, value: Any) -> None:
        base = f"tones.{self._name}.operators.{column + 1}"
        written = self.state.written_tone(self._name).get("operators")
        operator = written[column] if written else {}
        name = cell.path[0]
        steps: list[dict[str, Any]] = []
        if value is None and not cell.field.optional:
            steps.append({"op": "unset", "path": f"{base}.{name}"})
        else:
            # 固定の周波数と、周波数比・微調整は、どちらか一方だけを使える
            rivals = {"frequency": ("ratio", "detune"), "ratio": ("frequency",)}
            rivals["detune"] = rivals["ratio"]
            for rival in rivals.get(str(name), ()):
                if rival in operator:
                    steps.append({"op": "unset", "path": f"{base}.{rival}"})
            path = ".".join(str(part) for part in cell.path if isinstance(part, str))
            if isinstance(cell.path[-1], int):
                # 4段階の値は、並びの全体を置き換える
                whole = list(self._tone["operators"][column]["envelope"][cell.path[1]])
                whole[cell.path[-1]] = value
                value = whole
            steps.append({"op": "set", "path": f"{base}.{path}", "value": value})
        self.state.apply(steps, f"オペレーター{column + 1}の{cell.label}")

    # 波形メモリ

    def _fill_wave(self, layout: QVBoxLayout) -> None:
        diagram = WaveDiagram()
        diagram.drawn.connect(lambda wave: self._set("wave", wave, "波形の描画"))
        self.bind(lambda: diagram.show_values(self._tone["wave"]))
        layout.addWidget(diagram)
        counts = self.selector(
            "波形の点の数",
            lambda: [(count, f"{count}点") for count in _WAVE_COUNTS],
            lambda: len(self._tone["wave"]),
            self._resample,
        )
        layout.addWidget(row("点の数", counts, self._template_button("wavetable")))

    def _resample(self, count: int) -> None:
        wave = self._tone["wave"]
        resized = [wave[index * len(wave) // count] for index in range(count)]
        self._set("wave", resized, "波形の点の数")

    def _template_button(self, source: str) -> QToolButton:
        button = QToolButton()
        button.setText("ひな型")
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(button)
        for name in TEMPLATES[source]:
            menu.addAction(
                _TEMPLATE_NAMES[name],
                lambda name=name: self._operation(
                    "apply_template", "ひな型の適用", tone=self._name, template=name
                ),
            )
        button.setMenu(menu)
        return button

    # 加算合成

    def _fill_harmonics(self, layout: QVBoxLayout) -> None:
        diagram = HarmonicsDiagram()
        diagram.drawn.connect(self._draw_harmonics)
        self.bind(
            lambda: diagram.show_values([item["level"] for item in self._tone["harmonics"]])
        )
        layout.addWidget(diagram)
        items = TONE_FIELDS["additive"]["harmonics"]
        assert isinstance(items, Items)
        counts = self.number(
            "倍音の数",
            Number(1, items.counts[-1], 1, "倍音の数", integer=True),
            lambda: len(self._tone["harmonics"]),
            self._set_harmonic_count,
        )
        layout.addWidget(row("倍音の数", counts, self._template_button("additive")))
        columns = [_Row(name, label, (name,), items.item.fields[name], factor)
                   for name, label, factor in (("ratio", "周波数比", 1), ("level", "強さ", 1),
                                               ("decay", "減衰 ms", 1000))]
        table = _HarmonicTable(columns, self.state)
        table.read = lambda cell, number: self._tone["harmonics"][number][cell.name]
        table.write = self._write_harmonic
        table.count = lambda: len(self._tone["harmonics"])
        self.bind(table.refresh)
        layout.addWidget(table)

    def _draw_harmonics(self, levels: list[float]) -> None:
        current = [item["level"] for item in self._tone["harmonics"]]
        steps = [
            {"op": "set", "path": f"tones.{self._name}.harmonics.{number}.level", "value": level}
            for number, level in enumerate(levels, 1)
            if number > len(current) or current[number - 1] != level
        ]
        self.state.apply(steps, "倍音の強さ")

    def _set_harmonic_count(self, count: int) -> None:
        written = self.state.written_tone(self._name).get("harmonics", [{}])
        harmonics = [*written, *[{} for _ in range(count - len(written))]][:count]
        self._set("harmonics", harmonics, "倍音の数")

    def _write_harmonic(self, cell: "_Row", number: int, value: Any) -> None:
        path = f"tones.{self._name}.harmonics.{number + 1}.{cell.name}"
        label = f"倍音{number + 1}の{cell.label}"
        if value is None and not cell.field.optional:
            self._operation("unset", label, path=path)
        else:
            self.state.set_value(path, value, label)

    # PCM

    def _fill_sample(self, layout: QVBoxLayout, form: QFormLayout) -> None:
        root = ValueEditor(
            "元の音高",
            lambda: self._tone["root_pitch"],
            lambda value: self._set("root_pitch", value, "元の音高"),
            lambda entry: parse_pitch(entry, optional=True),
            lambda value: "" if value is None else value if isinstance(value, str) else plain(value),
            self.state.failed.emit,
        )
        root.setPlaceholderText("不明")
        root.setFixedWidth(88)
        self.bind(root.refresh)
        form.addRow("元の音高", row(root, "音名か Hz"))
        form.addRow(
            "", self.check("ループする", lambda: bool(self._tone.get("loop")), self._set_loop)
        )
        if self._tone.get("loop"):
            loop = TONE_FIELDS["pcm"]["loop"]
            assert isinstance(loop, Group)
            for name, child in loop.fields.items():
                assert isinstance(child, Number)
                self._add_field(form, name, child, ("loop", name))
        diagram = SampleDiagram()
        self.bind(lambda: diagram.show_tone(self._tone))
        layout.addWidget(diagram)
        load = button_of("WAV を取り込む…", self._import_sample)
        layout.addWidget(row(self.label(self._sample_text), load))

    def _sample_text(self) -> str:
        sample = self._tone["sample"]
        length = text.milliseconds(sample_duration(sample))
        return f"{length}、{sample['rate']} Hz、{sample['bits']}ビット"

    def _set_loop(self, enabled: bool) -> None:
        start = self._tone["start"]
        self._set("loop", {"start": start} if enabled else None, "ループの切り替え")

    def _import_sample(self) -> None:
        """WAV を選んで取り込む。PCM 以外のトーンは、同時に PCM へ切り替える。"""
        name, _ = FileDialog.getOpenFileName(self, "取り込む WAV を選ぶ", "", "WAV (*.wav)")
        if not name:
            return
        path = Path(name)
        try:
            sample = load_sample(path, None, None)
        except IssueError as error:
            issue = error.issues[0]
            if issue.code != "out_of_range" or "value" not in issue.details:
                self.state.failed.emit(issue.message)
                return
            sample = self._import_part(path, issue.details["value"])
        if sample is None:
            return
        try:
            settings = import_sample(self.state.settings, self._name, sample, True)
        except IssueError as error:
            self.state.failed.emit(error.issues[0].message)
            return
        self.state.commit(settings, "WAV の取り込み")

    def _import_part(self, path: Path, duration: float) -> dict[str, Any] | None:
        """長すぎる素材は、使う部分の始めを尋ねて、上限の長さまで取り込む。"""
        start, accepted = QInputDialog.getDouble(
            self,
            "使う範囲",
            f"素材の長さは{duration:g}秒です。取り込めるのは{MAXIMUM_SAMPLE_TIME}秒までです。\n"
            "使う部分の始まり（秒）",
            0,
            0,
            duration,
            3,
        )
        if not accepted:
            return None
        try:
            return load_sample(path, start, start + MAXIMUM_SAMPLE_TIME)
        except IssueError as error:
            self.state.failed.emit(error.issues[0].message)
            return None


class _Row:
    """表で編集する1つの項目。path の数値は、並びの中の位置を示す。"""

    def __init__(
        self, name: str, label: str, path: tuple[str | int, ...], field: Any, factor: float = 1
    ) -> None:
        self.name, self.label, self.path = name, label, path
        self.field, self.factor = field, factor


_OPERATOR_LABELS = {
    "ratio": "周波数比",
    "detune": "微調整",
    "frequency": "固定 Hz",
    "level": "強さ",
    "wave": "波形",
    "attack": "立ち上がり ms",
    "decay": "減衰 ms",
    "sustain": "持続",
    "release": "余韻 ms",
    "sustain_decay": "持続の減衰 ms",
}
_TIMES = {"attack", "decay", "release", "sustain_decay"}


def _operator_rows(group: Group) -> list[_Row]:
    """オペレーターの項目を、表の行にする。"""
    rows = []
    for name, field in group.fields.items():
        if not isinstance(field, Group):
            rows.append(_Row(name, _OPERATOR_LABELS[name], (name,), field))
            continue
        for child, item in field.fields.items():
            if isinstance(item, Numbers):
                number = Number(item.minimum, item.maximum, 0, item.label)
                label, factor = ("時間{} ms", 1000) if child == "times" else ("値{}", 1)
                rows += [
                    _Row(child, label.format(index + 1), (name, child, index), number, factor)
                    for index in range(4)
                ]
            else:
                factor = 1000 if child in _TIMES else 1
                rows.append(_Row(child, _OPERATOR_LABELS[child], (name, child), item, factor))
    return rows


class _Grid(QTableWidget):
    """同じ項目を見比べながら編集する表。"""

    read: Callable[[_Row, int], Any]
    write: Callable[[_Row, int, Any], None]

    def __init__(self, state: State) -> None:
        super().__init__()
        self._state = state
        self._loading = False
        self.setToolTip(GRID)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.SelectedClicked
            | QAbstractItemView.EditTrigger.AnyKeyPressed
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.horizontalHeader().setMinimumSectionSize(30)
        self.verticalHeader().setDefaultSectionSize(24)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        # 領域の全体を1つのスクロールで見られるよう、表は中身の高さにする
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.itemChanged.connect(self._change)

    def event(self, event: QEvent) -> bool:
        keys = (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Delete)
        if event.type() == QEvent.Type.ShortcutOverride and event.key() in keys:
            # 表を操作している間に、発音区間を選び直したり削除したりしない
            event.accept()
            return True
        return super().event(event)

    def locate(self, row: int, column: int) -> tuple[_Row, int]:
        """マスに対応する項目と番号を返す。"""
        raise NotImplementedError

    def refresh(self) -> None:
        self._loading = True
        for row_number in range(self.rowCount()):
            for column in range(self.columnCount()):
                item = self.item(row_number, column)
                if item is None:
                    item = QTableWidgetItem()
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.setItem(row_number, column, item)
                cell, number = self.locate(row_number, column)
                value = self.read(cell, number)
                empty = "なし" if getattr(cell.field, "optional", False) else ""
                shown = empty if value is None else plain(value, cell.factor)
                if item.text() != shown:
                    item.setText(shown)
        self._loading = False

    def fit_height(self) -> None:
        header = self.horizontalHeader().sizeHint().height()
        self.setFixedHeight(header + self.rowCount() * 24 + 2)

    def _change(self, item: QTableWidgetItem) -> None:
        if self._loading:
            return
        cell, number = self.locate(item.row(), item.column())
        entry = item.text().strip()
        try:
            value = (
                None
                if entry in ("", "なし")
                else parse_number(entry, cell.field, cell.factor)
            )
        except InvalidValue as error:
            self._state.failed.emit(f"{cell.label}: {error}")
        else:
            if value != self.read(cell, number):
                self.write(cell, number, value)
        # 反映できなかった場合は、元の値に戻す
        self.refresh()


class _Table(_Grid):
    """項目を縦に、オペレーターを横に並べる。"""

    def __init__(self, columns: list[str], rows: list[_Row], state: State) -> None:
        super().__init__(state)
        self._rows = rows
        self.setRowCount(len(rows))
        self.setColumnCount(len(columns))
        self.setHorizontalHeaderLabels(columns)
        self.setVerticalHeaderLabels([item.label for item in rows])
        self.fit_height()

    def locate(self, row: int, column: int) -> tuple[_Row, int]:
        return self._rows[row], column


class _HarmonicTable(_Grid):
    """倍音を縦に、項目を横に並べる。"""

    count: Callable[[], int]

    def __init__(self, columns: list[_Row], state: State) -> None:
        super().__init__(state)
        self._columns = columns
        self.setColumnCount(len(columns))
        self.setHorizontalHeaderLabels([item.label for item in columns])

    def locate(self, row: int, column: int) -> tuple[_Row, int]:
        return self._columns[column], row

    def refresh(self) -> None:
        if self.rowCount() != self.count():
            self.setRowCount(self.count())
            self.fit_height()
        super().refresh()

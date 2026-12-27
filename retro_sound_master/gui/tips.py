"""ボタンや入力欄の説明（TIPS）を、マウスを重ねた瞬間に示す。

Qt 標準のツールチップは表示が遅れ、消えるまで下の部品への操作も受け止める。
そのため、マウスを妨げない専用の表示を使う。部品の説明は、主にこのファイルに置く。
"""

from collections.abc import Iterable, Mapping

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QHelpEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QMenu,
    QMenuBar,
    QToolButton,
    QToolTip,
    QWidget,
)
from shiboken6 import isValid

# 説明文、または（説明文、使えないときの理由）
Entry = str | tuple[str, str]

_SHOW_TIME = 12000
_CONTROLS = (QAbstractButton, QComboBox, QLineEdit, QAbstractSpinBox)
_HIDING = {
    QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.MouseButtonPress, QEvent.Type.Wheel,
    QEvent.Type.KeyPress,
}  # fmt: skip
_CHANGING = {
    QEvent.Type.ToolTipChange, QEvent.Type.EnabledChange, QEvent.Type.DynamicPropertyChange,
}  # fmt: skip
_LABEL = "tips"

COMMON: dict[str, Entry] = {
    "OK": "この画面を閉じます",
    "閉じる": "この画面を閉じます（Esc）",
    "Close": "この画面を閉じます（Esc）",
    "キャンセル": "何も変えずに閉じます（Esc）",
    "ライセンス全文": "MIT ライセンスの全文を表示します",
}
TOP: dict[str, Entry] = {
    "全体の音量": "サウンド全体の音量です。音割れするときは、下に示す値以下にします",
}
SOUND: dict[str, Entry] = {
    "name": "サウンド全体の名前です。日本語も使えます。ファイル名は変わりません",
    "memo": "サウンド全体の説明です。改行も使えます",
    "volume": "サウンド全体の音量です。音割れするときは小さくします",
    "automatic": "最後の音の余韻が消えるところを、サウンドの終わりにします",
    "length": (
        "サウンドの長さです。短ければ音を打ち切り、長ければ無音を足します",
        "長さを自動で決めています",
    ),
}
SAMPLE_RATE = "試聴と書き出しのサンプルレートです。高いほど、高い音まで残ります\n書き出しの画面と同じ値を使います"
CLOSE_TAB = "このサウンドを閉じます"
SWITCH = "この説明の表示を切り替えます"
LOCK: dict[str, Entry] = {
    "強制解除": "AI の作業を待たずに、画面の操作を取り戻します。押すと確認します",
    "解除する": "操作を取り戻します。続きの作業をしている AI は、次の変更で止まります",
    "やめる": "解除せずに、AI の作業を待ちます",
}
MUTE = "このチャンネルの音を消します。試聴だけに効き、ファイルには影響しません"
SOLO = "このチャンネルだけを鳴らします。試聴だけに効き、ファイルには影響しません"
CHANNEL_VOLUME = "このチャンネルの音量です"
CHANNEL_MENU = "チャンネルのメモの編集と、削除を選びます"
CURVE: dict[str, Entry] = {
    "点の時刻": "選んだ点の時刻です。区間の始まりを 0 とします",
    "点の値": "選んだ点の値です。音程は、C5 のような音名か周波数で入力します",
    "点のつなぎ方": "選んだ点から次の点までの変わり方です\n直線は少しずつ、階段は次の点で一度に変わります",
    "点を削除": ("選んだ点を消します（Delete）", "点が 1 つだけのときは消せません"),
    "繰り返しの周期": "この長さで曲線を繰り返します。空欄なら繰り返しません",
}
CURVE_MENU = "表示中の曲線のコピーと、貼り付けを選びます\n別の区間や、別のサウンドにも貼り付けられます"
CURVE_TABS = "編集する変化曲線を選びます"
CURVE_SWITCH = "一定の値と、時間とともに変わる曲線を切り替えます\n曲線を一定の値に戻すと、始めの値だけが残ります"
SEGMENT: dict[str, Entry] = {
    "開始": "音が鳴り始める時刻です",
    "長さ": "音を鳴らす長さです。余韻は含みません",
    "曲線も伸縮": "長さを変えるときに、変化曲線も同じ割合で伸び縮みさせます",
    "音程": "音の高さです。C5、F#4、C5+25 のような音名か、周波数で入力します",
    "音量": "この区間の音量です",
    "矩形波の幅": "この区間だけの矩形波の幅です。空欄なら、音色の値を使います",
    "ノイズの細かさ": "この区間だけのノイズの細かさです。空欄なら、音色の値を使います",
    "変調の深さ": "この区間だけの変調の深さです。空欄なら、音色の値を使います",
    "フィードバック": "この区間だけのフィードバックです。空欄なら、音色の値を使います",
    "明るさ": "この区間だけの明るさです。空欄なら、音色の値を使います",
    "使う音色": "この区間を鳴らす音色を選びます。複数の区間を選んでいれば、すべて変えます",
    "別の音色にする": "選んだ区間だけの音色を複製して作ります\nほかの区間に影響せずに、音色を直せます",
    "編集…": "この区間のメモを書きます",
}
TONE: dict[str, Entry] = {
    "音色": "編集する音色を選びます。区間が使う音色は変わりません",
    "音色の操作": "音色の追加、複製、ID の変更、コピー、貼り付け、削除を選びます\nコピーした音色は、別のサウンドにも貼り付けられます",
    "音源": "音の作り方を選びます。変えると、使えない項目は消えます",
    "音色の音量": "この音色の音量です。使っているすべての区間に効きます",
    "矩形波の幅": "矩形波の上側の割合です。50 は丸い音、50 から離れるほど細く鋭い音になります",
    "矩形波の音量": "矩形波の成分の音量です。0 にすると、ノイズだけになります",
    "ノイズの種類": "通常は風や爆発のような音、短周期は金属的な音になります",
    "ノイズの細かさ": "大きいほど高く細かい音、小さいほど低く粗い音になります",
    "ノイズの音量": "ノイズの成分の音量です。0 なら鳴りません",
    "ノイズの初期値": "ノイズの並びを決める番号です。変えると、ざらつき方が少し変わります",
    "立ち上がり時間": "鳴り始めてから、最大の音量になるまでの時間です",
    "減衰時間": "最大の音量から、持続音量に下がるまでの時間です",
    "持続音量": "減衰した後に、区間の終わりまで保つ音量です",
    "余韻時間": "区間が終わってから、音が消えるまでの時間です",
    "揺れの速さ": "1 秒あたりに揺れる回数です",
    "揺れの深さ": "揺れの大きさです。0 なら揺れません",
    "揺れの開始までの時間": "鳴り始めてから、揺れ始めるまでの時間です",
    "揺れの形": "滑らかに揺らすか、角ばった形で揺らすかを選びます",
    "接続方法の番号": "オペレーターのつなぎ方です。下の図で確かめられます",
    "オペレーターの数": "使うオペレーターの数です。変えると、接続方法は初期値に戻ります",
    "フィードバックの強さ": "自分の出力で自分を変調する強さです。大きいほど、ざらついた音になります",
    "変調の深さ": "変調側すべての出力に掛ける倍率です。大きいほど、金属的で明るい音になります",
    "波形の点の数": "1 周期を表す点の数です。少ないほど粗い音になります",
    "ひな型": "正弦波やのこぎり波などの形を選んで、今の形と置き換えます",
    "明るさ": "高い倍音ほど強く効く倍率です。大きいほど明るい音になります",
    "倍音の数": "重ねる倍音の数です",
    "元の音高": "取り込んだ音の、元の高さです。空欄なら不明として扱います",
    "ループする": "音が続いている間、決めた範囲を繰り返します",
    "ループの開始": "繰り返す範囲の始まりです",
    "ループの終了": "繰り返す範囲の終わりです。再生範囲の終わりまでに収めます",
    "再生範囲の開始": "取り込んだ音を鳴らし始める位置です",
    "再生範囲の終了": "取り込んだ音を鳴らし終える位置です",
    "逆再生": "取り込んだ音を、終わりから始めへ鳴らします",
    "A4 を鳴らすときの再生速度の倍率": "A4 の高さで鳴らすときの速さです。1 は元の速さ、2 は倍の速さで 1 オクターブ高くなります",
    "WAV を取り込む…": "WAV を選んで、今のサンプルと置き換えます",
    "変更…": "この音色の表示用の名前を付けます。日本語も使えます。割り当ては変わりません",
    "編集…": "この音色のメモを書きます",
}
GRID = "マスをダブルクリックするか、選んで数値を入力すると、値を変えられます"
EXPORT: dict[str, Entry] = {
    "WAV（標準）": "圧縮しない形式です。どのゲームエンジンでも使えます",
    "Ogg Vorbis": "圧縮して小さくする形式です。追加のライブラリを使います",
    "Ogg Vorbis（利用できません）": ("圧縮して小さくする形式です", "追加のライブラリがありません。下のコマンドで導入できます"),
    "保存先を選ぶ…": "ファイルの名前と場所を選んで、書き出します",
    "コピー": "導入のコマンドをコピーします。PowerShell に貼り付けて実行します",
}
QUALITY: Entry = ("Ogg の音質です。大きいほど高音質で、ファイルが大きくなります", "Ogg を選ぶと使えます")


class Tips(QObject):
    """すべての画面で共通の説明表示。"""

    enabled = True
    _shared: "Tips | None" = None

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._target: QObject | None = None
        self._label: QLabel | None = None
        self._timer = QTimer(self, singleShot=True, interval=_SHOW_TIME)
        self._timer.timeout.connect(self.hide)
        application = QApplication.instance()
        assert isinstance(application, QGuiApplication)
        application.applicationStateChanged.connect(self._follow_application)

    @classmethod
    def shared(cls) -> "Tips":
        if cls._shared is None or not isValid(cls._shared):
            application = QApplication.instance()
            assert application
            cls._shared = cls(application)
        return cls._shared

    @classmethod
    def set_enabled(cls, enabled: bool) -> None:
        cls.enabled = enabled
        if not enabled:
            cls.shared().hide()

    def _follow_application(self, state: Qt.ApplicationState) -> None:
        if state != Qt.ApplicationState.ApplicationActive:
            self.hide()

    def eventFilter(self, target: QObject, event: QEvent) -> bool:
        kind = event.type()
        if isinstance(target, QMenu):
            if kind == QEvent.Type.ToolTip:
                assert isinstance(event, QHelpEvent)
                action = target.actionAt(event.pos())
                text = action_message(action) if Tips.enabled and action else ""
                QToolTip.showText(event.globalPos(), text, target)
            return kind == QEvent.Type.ToolTip
        if kind == QEvent.Type.ToolTip:
            # 広い操作領域では、操作の邪魔にならないよう、止まったときに標準の表示を使う
            return not (Tips.enabled and target.property("area"))
        if kind == QEvent.Type.Enter:
            if isinstance(target, QWidget) and not target.property("area"):
                self.show(target)
        elif target is self._target:
            if kind in _HIDING:
                self.hide()
            elif kind in _CHANGING and isinstance(target, QWidget):
                self.show(target)
        return False

    def show(self, target: QWidget) -> None:
        self.hide()
        text = message(target)
        # 他のアプリの使用中にダイアログの説明を出すと、Windows が主画面をダイアログの手前へ
        # 移してしまう。ダイアログが隠れたり点滅したりするため、出さない
        if not Tips.enabled or not text or not _active():
            return
        label = _label_of(target.window())
        label.setText(text)
        label.adjustSize()
        area, size = target.screen().availableGeometry(), label.size()
        place = target.mapToGlobal(QPoint(0, target.height() + 3))
        if place.y() + size.height() > area.bottom():
            place = target.mapToGlobal(QPoint(0, -size.height() - 3))
        place.setX(max(area.left(), min(place.x(), area.right() - size.width())))
        place.setY(max(area.top(), place.y()))
        label.move(place)
        label.show()
        label.raise_()
        self._target, self._label = target, label
        self._timer.start()

    def hide(self) -> None:
        # ダイアログごと消えた場合は、表示も先に消えている
        if self._label is not None and isValid(self._label):
            self._label.hide()
        self._target = self._label = None
        self._timer.stop()


def _active() -> bool:
    return QGuiApplication.applicationState() == Qt.ApplicationState.ApplicationActive


def _label_of(window: QWidget) -> QLabel:
    """画面ごとの表示を返す。画面と一緒に消えるよう、画面の子にする。"""
    options = Qt.FindChildOption.FindDirectChildrenOnly
    label = window.findChild(QLabel, _LABEL, options)
    if label is None:
        kind = Qt.WindowType
        label = QLabel(
            window, kind.ToolTip | kind.WindowTransparentForInput | kind.WindowDoesNotAcceptFocus
        )
        label.setObjectName(_LABEL)
        label.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setStyleSheet(
            "background: #283548; color: #f2f7fc; border: 1px solid #48d9be; padding: 5px 8px;"
        )
    return label


def message(widget: QWidget) -> str:
    """説明に、入力の誤り、入力できる範囲、使えない理由を、当てはまる場合だけ添える。"""
    text = widget.toolTip()
    action = widget.defaultAction() if isinstance(widget, QToolButton) else None
    reason = (action or widget).property("off_reason")
    lines = [f"⚠ {widget.property('problem')}"] if widget.property("problem") else []
    if text:
        lines.append(text)
        if isinstance(widget, QLineEdit) and widget.statusTip():
            lines.append(f"入力できる範囲: {widget.statusTip()}")
        if reason and not widget.isEnabled():
            lines.append(f"今は使えません: {reason}")
    return "\n".join(lines)


def action_message(action: QAction) -> str:
    """メニューの項目の説明を返す。説明を付けていない項目は空とする。"""
    text = action.toolTip()
    # Qt は、説明がなければ項目名を返す
    if text == action.text().replace("&", "").removesuffix("…"):
        return ""
    reason = action.property("off_reason")
    return f"{text}\n今は使えません: {reason}" if reason and not action.isEnabled() else text


def describe_menus(bar: QMenuBar) -> None:
    for menu in bar.findChildren(QMenu):
        menu.installEventFilter(Tips.shared())


def put(widget: QWidget, entry: Entry) -> None:
    text, reason = entry if isinstance(entry, tuple) else (entry, "")
    widget.setToolTip(text)
    widget.setProperty("off_reason", reason)
    widget.setProperty("area", False)


def describe(
    root: QWidget,
    table: Mapping[str, Entry] | None = None,
    special: Iterable[tuple[QWidget, Entry]] = (),
) -> None:
    """root の中の部品に、ボタンの文字か入力欄の名前と一致する説明を付ける。

    部品を作り直すたびに呼んでよい。表にない部品は、元の説明をそのまま使う。
    """
    table = {**COMMON, **(table or {})}
    tips = Tips.shared()
    for widget in root.findChildren(QWidget):
        if isinstance(widget, _CONTROLS):
            shown = widget.text() if isinstance(widget, QAbstractButton) else ""
            entry = table.get(shown.replace("&", "") or widget.accessibleName())
            if entry:
                put(widget, entry)
        elif widget.property("area") is None and not isinstance(widget, QLabel):
            # 図や表など、マウスで操作する広い部品
            widget.setProperty("area", True)
        if widget.toolTip() and not isinstance(widget, QLabel):
            widget.installEventFilter(tips)
    # 文字だけでは区別できない部品は、個別の説明を優先する
    for widget, entry in special:
        put(widget, entry)
        widget.installEventFilter(tips)

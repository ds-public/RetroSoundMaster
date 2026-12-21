"""開いている編集ファイルが、外部で変わっていないかを調べる。

画面のライブラリには依存しない。
"""

from enum import Enum, auto
from pathlib import Path

from retro_sound_master.effect.document import Settings, validate
from retro_sound_master.files.effect_file import format_json, parse_json, save_effect
from retro_sound_master.files.storage import read_bytes
from retro_sound_master.issues import FileError, IssueError


class Change(Enum):
    NONE = auto()
    UPDATED = auto()
    INVALID = auto()
    MISSING = auto()


class DiskFile:
    """最後に読み書きした内容を覚え、現在のファイルと比べる。"""

    def __init__(self, path: Path) -> None:
        self.path = path.resolve()
        self.settings: Settings | None = None
        self.error: IssueError | None = None
        self._content: bytes | None = None
        self._seen: object = None
        self._missing = False

    def load(self) -> Settings:
        """読み込み、以後の比較の基準にする。"""
        signature = self._signature()
        content = read_bytes(self.path)
        settings = validate(parse_json(content))
        self._content, self._seen = content, signature
        return settings

    def save(self, settings: Settings, overwrite: bool) -> None:
        save_effect(self.path, settings, overwrite)
        self._content = format_json(settings)
        self._seen = self._signature()

    def poll(self) -> Change:
        """前回に調べたときから変わった場合だけ、その内容を返す。"""
        signature = self._signature()
        if signature == self._seen:
            self._missing = False
            return Change.NONE
        change = self.check()
        if change is Change.MISSING and not self._missing:
            # 削除してから作り直す保存方法もあるため、次も見つからない場合だけ知らせる
            self._missing = True
            return Change.NONE
        self._missing = False
        if isinstance(self.error, FileError) and change is Change.INVALID:
            # 書き込みの途中などで読めない場合は、次の機会に読み直す
            return Change.NONE
        # 読んでいる間に書き換えられた場合は、次の機会にもう一度調べる
        self._seen = signature
        return change

    def check(self) -> Change:
        """最後に読み書きした内容と比べる。更新後の設定は settings に入る。"""
        self.settings = self.error = None
        try:
            content = read_bytes(self.path)
        except FileError as error:
            self.error = error
            return Change.MISSING if not self.path.exists() else Change.INVALID
        if content == self._content:
            return Change.NONE
        try:
            self.settings = validate(parse_json(content))
        except IssueError as error:
            self.error = error
            return Change.INVALID
        self._candidate = content
        return Change.UPDATED

    def accept(self) -> None:
        """check で見つけた更新後の内容を、以後の比較の基準にする。"""
        self._content = self._candidate

    def _signature(self) -> object:
        try:
            status = self.path.stat()
        except OSError:
            return "missing"
        return status.st_mtime_ns, status.st_size, status.st_ino

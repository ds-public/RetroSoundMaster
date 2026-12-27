"""利用者に伝えるエラーと警告。コードの一覧は documents/05-Commands.md に示す。"""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Issue:
    """エラーまたは警告の1件。details には path、value、allowed などを入れる。"""

    code: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, **self.details, "message": self.message}


class IssueError(Exception):
    """利用者に伝えるエラーの共通の型。"""

    def __init__(self, issues: list[Issue]) -> None:
        super().__init__("; ".join(issue.message for issue in issues))
        self.issues = issues


class SettingsError(IssueError):
    """サウンドの設定の誤り。"""


class LibraryError(IssueError):
    """必要なライブラリを利用できない。"""


class FileError(IssueError):
    """ファイルの読み書きの失敗。"""


class WorkError(IssueError):
    """AI の作業状態が合わず、実行できない。"""

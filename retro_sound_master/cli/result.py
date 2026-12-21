"""コマンドの結果と終了コード。"""

import json
import sys
from enum import IntEnum
from typing import Any

from retro_sound_master.issues import Issue, IssueError


# 1行にまとめる長さの上限（文字数）
_LINE_WIDTH = 160


class ExitCode(IntEnum):
    SUCCESS = 0
    INVALID_SETTINGS = 1
    INVALID_ARGUMENT = 2
    FILE_ERROR = 3
    LIBRARY_UNAVAILABLE = 4
    INTERNAL_ERROR = 5
    # 6 は、RetroMusicMaster の更新番号の不一致と重ならないよう空けておく
    WORK_STATE = 7


class ArgumentError(IssueError):
    """コマンドの引数の誤り。"""

    def __init__(self, message: str) -> None:
        super().__init__([Issue("invalid_argument", message)])


def write_success(result: dict[str, Any], warnings: list[Issue] | None = None) -> None:
    _write(
        {
            "ok": True,
            "result": result,
            "warnings": [warning.to_dict() for warning in warnings or []],
        }
    )


def write_failure(issues: list[Issue]) -> None:
    _write({"ok": False, "errors": [issue.to_dict() for issue in issues]})


def _format(value: Any, indent: str) -> str:
    """入れ子のない短い値は1行にまとめ、区分の多い分析の結果も読みやすくする。"""
    items = value.values() if isinstance(value, dict) else value
    if not isinstance(value, dict | list) or not value:
        return _scalar(value)
    if not any(isinstance(item, dict | list) for item in items):
        line = _scalar(value)
        if len(line) <= _LINE_WIDTH:
            return line
    inner = indent + "\t"
    if isinstance(value, dict):
        rows = [f"{_scalar(name)}: {_format(item, inner)}" for name, item in value.items()]
        opening, closing = "{", "}"
    else:
        rows = [_format(item, inner) for item in value]
        opening, closing = "[", "]"
    return f"{opening}\n" + ",\n".join(inner + row for row in rows) + f"\n{indent}{closing}"


def _scalar(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _write(document: dict[str, Any]) -> None:
    # 端末の文字コードや改行変換に影響されないよう、バイト列で書く
    text = _format(document, "")
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()

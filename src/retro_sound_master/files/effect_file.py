"""編集ファイルの読み書き。形式は documents/04-EditFormat.md に示す。"""

import json
from pathlib import Path
from typing import Any, NoReturn

from retro_sound_master.effect.document import Settings, validate
from retro_sound_master.files.storage import read_bytes, save
from retro_sound_master.issues import Issue, SettingsError

EXTENSION = ".rsm.json"


def parse_json(content: bytes) -> Any:
    """JSON を読む。重複した項目名と、JSON にない数値は認めない。"""
    try:
        value = json.loads(
            content.decode("utf-8-sig"),
            object_pairs_hook=_unique_fields,
            parse_constant=_reject_constant,
        )
        if b"\\ud" in content.lower():
            # 対になっていないサロゲートは、UTF-8 で保存できないため認めない
            json.dumps(value, ensure_ascii=False).encode("utf-8")
        return value
    except UnicodeDecodeError as error:
        raise _invalid_json(f"UTF-8 として読めません（{error.start + 1}バイト目）。") from error
    except UnicodeEncodeError as error:
        raise _invalid_json("文字として正しくない \\u の表記があります。") from error
    except json.JSONDecodeError as error:
        raise _invalid_json(
            f"JSON として読めません（{error.lineno}行{error.colno}文字目）: {error.msg}",
            line=error.lineno,
            column=error.colno,
        ) from error
    except RecursionError as error:
        raise _invalid_json("JSON の入れ子が深すぎます。") from error
    except ValueError as error:
        # 桁数の多すぎる整数など
        raise _invalid_json(f"JSON として読めません: {error}") from error


def format_json(value: Any) -> bytes:
    """項目ごとに改行し、点の並びなどの短い配列は1行にまとめる。"""
    return (_format(value, "") + "\n").encode("utf-8")


def load_effect(path: Path) -> Settings:
    return validate(parse_json(read_bytes(path)))


def save_effect(path: Path, settings: Settings, overwrite: bool) -> None:
    content = format_json(settings)
    save(path, content, overwrite, lambda saved: parse_json(saved) == settings)


def _format(value: Any, indent: str) -> str:
    inner = indent + "\t"
    if isinstance(value, dict) and value:
        rows = [f"{_scalar(name)}: {_format(item, inner)}" for name, item in value.items()]
        return "{\n" + ",\n".join(inner + row for row in rows) + f"\n{indent}}}"
    if isinstance(value, list) and value:
        if not any(isinstance(item, dict | list) for item in value):
            return "[ " + ", ".join(_scalar(item) for item in value) + " ]"
        rows = [_format(item, inner) for item in value]
        return "[\n" + ",\n".join(inner + row for row in rows) + f"\n{indent}]"
    return _scalar(value)


def _scalar(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _invalid_json(message: str, **details: Any) -> SettingsError:
    return SettingsError([Issue("invalid_json", message, details)])


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name, value in pairs:
        if name in result:
            raise _invalid_json(f"項目名「{name}」が重複しています。")
        result[name] = value
    return result


def _reject_constant(name: str) -> NoReturn:
    raise _invalid_json(f"「{name}」は JSON の数値として使えません。")

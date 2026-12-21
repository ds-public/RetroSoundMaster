"""既存のファイルを守りながら読み書きする共通の処理。"""

import contextlib
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import IO

from retro_sound_master.issues import FileError, Issue


def read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        raise _error("file_not_found", path, "ファイルがありません") from None
    except OSError as error:
        raise _error("read_failed", path, "ファイルを読み込めません", error) from error


def check_destination(path: Path, overwrite: bool) -> None:
    """保存できない場所を、時間のかかる処理の前に見つける。"""
    if path.is_dir():
        raise _error("write_failed", path, "保存先がフォルダです")
    if not path.parent.is_dir():
        raise _error("write_failed", path, "保存先のフォルダがありません")
    if path.exists() and not overwrite:
        raise _exists(path)


def save(
    path: Path, content: bytes, overwrite: bool, verify: Callable[[bytes], bool]
) -> None:
    """一時ファイルに書き、読み戻して確かめてから置き換える。"""
    check_destination(path, overwrite)
    temporary = None
    try:
        handle, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        temporary = Path(name)
        with os.fdopen(handle, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        if not verify(temporary.read_bytes()):
            raise _error("write_failed", path, "保存した内容が元のデータと一致しません")
        if overwrite:
            os.replace(temporary, path)
        else:
            # 確認した後に作られたファイルも上書きしない（Windows の rename の性質）
            os.rename(temporary, path)
    except FileExistsError:
        raise _exists(path) from None
    except OSError as error:
        raise _error("write_failed", path, "ファイルを保存できません", error) from error
    finally:
        if temporary is not None:
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)


def _exists(path: Path) -> FileError:
    message = "ファイルがすでにあります。上書きする場合は --force を指定してください"
    return _error("file_exists", path, message)


def _error(
    code: str, path: Path, message: str, cause: OSError | None = None
) -> FileError:
    reason = f"（{cause.strerror or cause}）" if cause else ""
    return FileError([Issue(code, f"{message}{reason}: {path}", {"file": str(path)})])


if os.name == "nt":
    import msvcrt

    def try_lock(file: IO[bytes]) -> bool:
        """他のプログラムが使っていなければ、ファイルを占有する。"""
        file.seek(0)
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def unlock(file: IO[bytes]) -> None:
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def try_lock(file: IO[bytes]) -> bool:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def unlock(file: IO[bytes]) -> None:
        fcntl.flock(file, fcntl.LOCK_UN)

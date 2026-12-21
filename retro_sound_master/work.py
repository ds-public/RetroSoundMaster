"""AI の作業状態。画面の操作を止めるための目印で、編集ファイルを守る仕組みとは分ける。

仕様は documents/05-Commands.md と documents/06-GUI.md に示す。
"""

import contextlib
import json
import os
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum
from pathlib import Path

from retro_sound_master.files.effect_file import parse_json
from retro_sound_master.files.storage import read_bytes, save, try_lock, unlock
from retro_sound_master.issues import FileError, Issue, IssueError, WorkError

_FORMAT = "retro_sound_master_work"
# 試験で、利用者が開いている画面に影響しないようにするための環境変数
FOLDER_VARIABLE = "RSM_WORK_FOLDER"
# 利用者ごとの設定フォルダは、AI のアプリからの書き込みが画面に見えない場合があるため使わない
_FOLDER = Path(__file__).resolve().parents[1] / ".rsm"
# AI の操作がこの時間（秒）途絶えたら、中断したものとして扱う
TIMEOUT = 300
MAXIMUM_TEXT = 200
_LOCK_TIMEOUT = 3
_LOCK_INTERVAL = 0.02
# 読み込みと置き換えが重なったときに、やり直す回数
_RETRIES = 20


class State(Enum):
    IDLE = "idle"
    ACTIVE = "active"
    # 人間が強制解除した。AI は begin からやり直すまで編集ファイルを変更できない
    RELEASED = "released"
    # 操作が途絶えた。ファイルには書かず、読み込むときに時刻から判断する
    EXPIRED = "expired"


@dataclass(frozen=True)
class Work:
    state: State = State.IDLE
    text: str = ""
    started: datetime | None = None
    updated: datetime | None = None

    @property
    def elapsed(self) -> float:
        """始めてからの秒数。"""
        return _seconds(self.started)

    @property
    def quiet(self) -> float:
        """AI の最後の操作からの秒数。"""
        return _seconds(self.updated)


def read() -> Work:
    """今の状態を返す。ファイルがない場合と壊れている場合は、作業していないものとして扱う。"""
    try:
        document = parse_json(_retry(lambda: read_bytes(_folder() / "work.json")))
        if document["format"] != _FORMAT:
            return Work()
        work = Work(
            State(document["state"]),
            str(document["text"]),
            datetime.fromisoformat(document["started"]).astimezone(),
            datetime.fromisoformat(document["updated"]).astimezone(),
        )
    except (IssueError, KeyError, TypeError, ValueError, OverflowError, OSError):
        return Work()
    if work.state is State.ACTIVE and work.quiet >= TIMEOUT:
        return replace(work, state=State.EXPIRED)
    return work


def begin(text: str) -> Work:
    """作業を始める。作業中なら、内容だけを変える。強制解除の後も、ここからやり直せる。"""
    with _locked():
        work, now = read(), _now()
        started = work.started if work.state is State.ACTIVE else now
        return _write(Work(State.ACTIVE, text, started, now))


def note(text: str) -> Work:
    """表示する内容を変える。"""
    with _locked():
        work = read()
        if work.state is State.RELEASED:
            raise _released()
        if work.state is not State.ACTIVE:
            message = "作業中ではありません。先に rsm work begin を実行してください。"
            raise WorkError([Issue("not_working", message)])
        return _write(replace(work, text=text, updated=_now()))


def end() -> bool:
    """作業を終える。作業中だった場合だけ True を返す。"""
    if read().state is State.IDLE:
        return False
    with _locked():
        active = read().state is State.ACTIVE
        now = _now()
        _write(Work(State.IDLE, "", now, now))
    return active


def release() -> None:
    """人間が強制解除する。"""
    with _locked():
        work = read()
        if work.state is State.ACTIVE:
            _write(replace(work, state=State.RELEASED, updated=_now()))


def touch(text: str) -> None:
    """編集ファイルを変える前に呼ぶ。作業を始めていなければ始める。強制解除の後は、変更を断る。"""
    if read().state is State.RELEASED:
        raise _released()
    # 表示できないことを理由に、編集ファイルの変更まで失敗させない
    with contextlib.suppress(FileError), _locked():
        work, now = read(), _now()
        if work.state is State.RELEASED:
            raise _released()
        if work.state is State.ACTIVE:
            _write(replace(work, updated=now))
        else:
            _write(Work(State.ACTIVE, text, now, now))


def refresh() -> None:
    """作業中なら、AI が動いていることを記録する。編集ファイルを変えないコマンドでも呼ぶ。"""
    if read().state is not State.ACTIVE:
        return
    with contextlib.suppress(FileError), _locked():
        work = read()
        if work.state is State.ACTIVE:
            _write(replace(work, updated=_now()))


def _folder() -> Path:
    return Path(os.environ.get(FOLDER_VARIABLE) or _FOLDER)


def _now() -> datetime:
    return datetime.now().astimezone()


def _seconds(since: datetime | None) -> float:
    # 時計が戻された場合も、いつかは途絶えたと判断できるように差の大きさを使う
    return abs((_now() - since).total_seconds()) if since else 0.0


def _write(work: Work) -> Work:
    assert work.started and work.updated
    document = {
        "format": _FORMAT,
        "state": work.state.value,
        "text": work.text,
        "started": work.started.isoformat(timespec="seconds"),
        "updated": work.updated.isoformat(timespec="seconds"),
    }
    content = (json.dumps(document, ensure_ascii=False) + "\n").encode("utf-8")
    _retry(lambda: save(_folder() / "work.json", content, True, lambda saved: saved == content))
    return work


def _retry[Result](action: Callable[[], Result]) -> Result:
    """画面とコマンドが同時にファイルを開いた場合の失敗を、短い時間だけやり直す。"""
    for _ in range(_RETRIES):
        try:
            return action()
        except FileError as error:
            if not isinstance(error.__cause__, PermissionError):
                raise
            time.sleep(_LOCK_INTERVAL)
    return action()


def _released() -> WorkError:
    message = (
        "人間が画面のロックを強制解除したため、編集ファイルを変更できません。利用者に確かめてから、"
        "rsm work begin でやり直してください。"
    )
    return WorkError([Issue("work_released", message)])


def _failure(folder: Path) -> FileError:
    message = f"作業の状態を記録できません: {folder}"
    return FileError([Issue("write_failed", message, {"file": str(folder)})])


@contextlib.contextmanager
def _locked() -> Iterator[None]:
    """人間の強制解除と AI の更新が、互いを消さないようにする。"""
    folder = _folder()
    try:
        folder.mkdir(exist_ok=True)
        file = open(folder / "work.lock", "a+b")
    except OSError as error:
        raise _failure(folder) from error
    with file:
        limit = time.monotonic() + _LOCK_TIMEOUT
        while not try_lock(file):
            if time.monotonic() > limit:
                raise _failure(folder)
            time.sleep(_LOCK_INTERVAL)
        try:
            yield
        finally:
            unlock(file)

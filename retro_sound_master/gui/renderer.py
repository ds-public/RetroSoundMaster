"""画面を止めずに、別のスレッドで合成する。"""

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal


class Renderer(QObject):
    """処理を順に実行し、結果を画面のスレッドで受け取る。"""

    _finished = Signal(object, object)

    def __init__(self) -> None:
        super().__init__()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="render")
        self._waiting: dict[str, Future[Any]] = {}
        self._finished.connect(self._receive, Qt.ConnectionType.QueuedConnection)

    def request(
        self, name: str, work: Callable[[], Any], done: Callable[[Any, Exception | None], None]
    ) -> None:
        """work を実行し、done に結果か例外を渡す。同じ名前の古い依頼は取り消す。"""
        self.cancel(name)

        def run() -> Any:
            try:
                return work(), None
            except Exception as error:
                return None, error

        future = self._executor.submit(run)
        self._waiting[name] = future
        future.add_done_callback(lambda _: self._finished.emit((name, future), done))

    def cancel(self, name: str) -> None:
        future = self._waiting.pop(name, None)
        if future:
            future.cancel()

    def close(self) -> None:
        self._waiting.clear()
        self._executor.shutdown(cancel_futures=True)

    def _receive(self, key: tuple[str, Future[Any]], done: Callable[..., None]) -> None:
        name, future = key
        # 実行中に新しい依頼へ置き換わった結果は使わない
        if self._waiting.get(name) is future:
            del self._waiting[name]
            done(*future.result())

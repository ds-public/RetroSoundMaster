"""書き出した効果音をブラウザで読み込み、長さと音程を確かめる。

導入済みの Chrome、Edge、Firefox を、画面を出さずに順に起動する。
--open を付けると、耳で確かめるためのページを既定のブラウザで開く。
"""

import argparse
import json
import os
import queue
import subprocess
import sys
import tempfile
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from sounds import HERE, create_sounds

BROWSERS = {
    "Chrome": r"Google\Chrome\Application\chrome.exe",
    "Edge": r"Microsoft\Edge\Application\msedge.exe",
    "Firefox": r"Mozilla Firefox\firefox.exe",
}
TIMEOUT = 60


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, results: queue.Queue, *arguments, **options) -> None:
        self._results = results
        super().__init__(*arguments, **options)

    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        self._results.put(json.loads(self.rfile.read(length)))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_) -> None:
        """要求ごとの記録は表示しない。"""


def find_browser(relative: str) -> Path | None:
    for name in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData"):
        path = Path(os.environ.get(name, "")) / relative
        if path.exists():
            return path
    return None


def launch(name: str, path: Path, profile: str, url: str) -> subprocess.Popen:
    """普段の設定に影響しないよう、一時的なプロファイルで起動する。"""
    if name == "Firefox":
        options = ["--headless", "--no-remote", "--profile", profile]
    else:
        options = ["--headless=new", f"--user-data-dir={profile}", "--no-first-run"]
        # 利用者の操作がなくても、消音での再生を確かめられるようにする
        options += ["--autoplay-policy=no-user-gesture-required", "--mute-audio"]
    return subprocess.Popen(
        [path, *options, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def check(name: str, path: Path, url: str, results: queue.Queue) -> bool:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        process = launch(name, path, profile, url)
        try:
            result = results.get(timeout=TIMEOUT)
        except queue.Empty:
            print(f"{name}: {TIMEOUT}秒以内に結果が返りませんでした")
            return False
        finally:
            process.terminate()
            process.wait()
    print(f"{name}: {'、'.join(result['problems']) or '合格'}\n  {result['browser']}")
    return not result["problems"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--open", action="store_true", help="既定のブラウザで開く")
    options = parser.parse_args()
    create_sounds()
    results: queue.Queue = queue.Queue()
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(Handler, results, directory=str(HERE))
    )
    Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/index.html"
    if options.open:
        webbrowser.open(url)
        input(f"{url} を開きました。確認が終わったら Enter を押してください。")
        return 0
    passed = True
    for name, relative in BROWSERS.items():
        path = find_browser(relative)
        if path is None:
            print(f"{name}: 導入されていません")
        else:
            passed &= check(name, path, f"{url}?automatic", results)
    return not passed


if __name__ == "__main__":
    sys.exit(main())

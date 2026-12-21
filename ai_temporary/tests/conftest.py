"""試験で共通に使う準備。"""

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from retro_sound_master.cli.main import main


@pytest.fixture(autouse=True)
def work_folder(tmp_path_factory, monkeypatch):
    """利用者が開いている画面を、試験のコマンドでロックしないようにする。"""
    folder = tmp_path_factory.mktemp("work")
    monkeypatch.setenv("RSM_WORK_FOLDER", str(folder))
    return folder


@pytest.fixture
def project_root():
    return Path(__file__).resolve().parents[2]


@pytest.fixture
def run(capfdbinary, monkeypatch, tmp_path):
    """一時フォルダの中でコマンドを実行し、終了コードと結果を返す。"""
    monkeypatch.chdir(tmp_path)

    def execute(*arguments, stdin=b""):
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(stdin)))
        code = main(list(arguments))
        document = json.loads(capfdbinary.readouterr().out.decode("utf-8"))
        assert document["ok"] == (code == 0)
        return code, document

    return execute

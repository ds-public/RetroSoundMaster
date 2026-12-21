"""コマンドの結果の形式と終了コードを確かめる。"""

import json
import subprocess
import sys

import pytest

from retro_sound_master.cli import main as cli
from retro_sound_master.cli.result import write_success


def run(*arguments):
    completed = subprocess.run(
        [sys.executable, "-I", "-m", "retro_sound_master", *arguments],
        capture_output=True,
    )
    # 標準出力が、UTF-8 の JSON 1つだけであることも確かめる
    return completed.returncode, json.loads(completed.stdout.decode("utf-8"))


def test_version():
    code, document = run("--version")
    assert code == 0
    assert document["ok"] is True
    assert document["warnings"] == []
    assert set(document["result"]) == {"version", "engine_version", "python_version"}


def test_help():
    code, document = run("--help")
    assert code == 0
    assert "rsm" in document["result"]["help"]


@pytest.mark.parametrize("arguments", [[], ["--unknown"], ["不明なコマンド"], ["--vers"]])
def test_invalid_argument(arguments):
    code, document = run(*arguments)
    assert code == 2
    assert document["ok"] is False
    assert [error["code"] for error in document["errors"]] == ["invalid_argument"]
    assert document["errors"][0]["message"]


def test_internal_error(monkeypatch, capfdbinary):
    def fail(arguments):
        raise RuntimeError("試験用の失敗")

    monkeypatch.setattr(cli, "_run", fail)
    assert cli.main([]) == 5
    document = json.loads(capfdbinary.readouterr().out.decode("utf-8"))
    assert document["errors"][0]["code"] == "internal_error"


def test_short_values_are_on_one_line(capfdbinary):
    value = {"a": [{"b": 1, "c": None}, {}], "d": [], "e": "\n", "f": [1.5, "あ"], "g": ["x" * 200]}
    write_success(value)
    text = capfdbinary.readouterr().out.decode("utf-8")
    assert json.loads(text)["result"] == value
    assert '\t\t\t{"b": 1, "c": null},\n' in text

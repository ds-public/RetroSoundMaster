"""コマンドの入口。"""

import argparse
import platform
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

import retro_synth

import retro_sound_master
from retro_sound_master import work
from retro_sound_master.cli import commands
from retro_sound_master.cli.result import (
    ArgumentError,
    ExitCode,
    write_failure,
    write_success,
)
from retro_sound_master.effect.synthesis import SAMPLE_RATES
from retro_sound_master.files.effect_file import EXTENSION
from retro_sound_master.issues import FileError, Issue, IssueError, LibraryError, WorkError

# 編集ファイルを変えるコマンド。実行すると、画面の操作を止める
_CHANGES = (commands.create, commands.edit, commands.import_sample)


class _Parser(argparse.ArgumentParser):
    """引数の誤りを、文章ではなく例外として伝える。"""

    def error(self, message: str) -> NoReturn:
        raise ArgumentError(f"引数に誤りがあります: {message}")


class _HelpRequested(Exception):
    """必須の引数がなくても使い方を返すため、解析を打ち切る。"""


class _HelpAction(argparse.Action):
    def __call__(self, parser: argparse.ArgumentParser, *_: object) -> NoReturn:
        raise _HelpRequested(parser.format_help())


def _create_parser() -> _Parser:
    parser = _Parser(prog="rsm", add_help=False, allow_abbrev=False)
    _add_help(parser)
    parser.add_argument("--version", action="store_true", help="版の情報を返す")
    subparsers = parser.add_subparsers(metavar="<コマンド>")

    def add(
        name: str,
        function: Callable[..., commands.Outcome],
        description: str,
        topic: bool | None = False,
    ) -> argparse.ArgumentParser:
        command = subparsers.add_parser(
            name, help=description, description=description, add_help=False, allow_abbrev=False
        )
        if topic:
            command.add_argument("topic", metavar="<対象>", nargs="?")
        elif topic is False:
            command.add_argument("file", metavar="<編集ファイル>")
        _add_help(command)
        command.set_defaults(function=function)
        return command

    create = add("create", commands.create, "設定から編集ファイルを作る")
    create.add_argument(
        "--input",
        metavar="<JSON>",
        help="設定のファイル。- は標準入力。省略すると、発音区間のない新しい設定にする",
    )
    _add_writing(create)

    edit = add("edit", commands.edit, "指定箇所だけを変更する")
    edit.add_argument(
        "--set",
        metavar="<場所>=<値>",
        action="append",
        help="例: s2.pitch=G6。複数回指定できる。変化曲線の JSON も渡せるが、"
        "PowerShell では引用符が消えるため --operations を使う",
    )
    edit.add_argument(
        "--operations", metavar="<JSON>", help="操作を並べたファイル。- は標準入力"
    )
    edit.add_argument(
        "--output", metavar="<保存先>", help="別のファイルに保存する。省略すると元を更新する"
    )
    _add_writing(edit)

    show = add("show", commands.show, "現在の設定を返す")
    show.add_argument("--target", metavar="<場所>", help="例: s1.pitch、tones.lead.duty")
    show.add_argument(
        "--include-samples", action="store_true", help="PCM のサンプル本体も返す"
    )

    add("check", commands.check, "保存せずに妥当性を調べる")

    analyze = add("analyze", commands.analyze, "合成結果の特徴を数値で返す")
    analyze.add_argument("--channel", metavar="<ID>", help="1つのチャンネルだけを調べる")
    analyze.add_argument("--sections", metavar="<数>", type=int, help="区分の数。既定は50")
    analyze.add_argument("--interval", metavar="<秒>", type=float, help="区分の間隔。全体を等分するため、少しずれる")

    sample = add("import-sample", commands.import_sample, "PCM の素材を WAV から取り込む")
    sample.add_argument("--tone", metavar="<トーン名>", required=True, help="なければ新しく作る")
    sample.add_argument("--input", metavar="<WAV>", required=True)
    sample.add_argument(
        "--replace-source", action="store_true", help="PCM 以外のトーンを PCM に切り替える"
    )
    sample.add_argument("--from", metavar="<秒>", type=float, dest="start", help="使う範囲の開始")
    sample.add_argument("--to", metavar="<秒>", type=float, dest="end", help="使う範囲の終了")
    sample.add_argument(
        "--output", metavar="<保存先>", help="別のファイルに保存する。省略すると元を更新する"
    )
    _add_writing(sample)

    render = add("render", commands.render, "ゲーム用の音声を書き出す")
    render.add_argument("--output", metavar="<音声ファイル>", required=True, help=".wav または .ogg")
    render.add_argument("--rate", type=int, choices=SAMPLE_RATES, default=44100, help="既定は44100")
    render.add_argument(
        "--quality", metavar="<0〜10>", type=int, help="Ogg の品質。大きいほど高音質。既定は6"
    )
    _add_writing(render)

    description = "音楽制作ツール RetroMusicMaster 向けに、トーンの JSON を書き出す"
    tone = add("export-tone", commands.export_tone, description)
    tone.add_argument("--tone", metavar="<トーン名>", required=True)
    tone.add_argument("--output", metavar="<JSON>", required=True, help="名前.rtone.json")
    _add_writing(tone)

    gui = add("gui", commands.gui, "人間が確かめるための画面を起動する", topic=None)
    gui.add_argument("file", metavar="<編集ファイル>", nargs="?")

    description = "AI の作業中に、画面の操作を止める。終わったら end で戻す"
    status = add("work", commands.work_status, description, topic=None)
    status.add_argument(
        "action",
        metavar="<操作>",
        choices=("begin", "note", "end"),
        help="begin で始め、note で表示する内容を変え、end で終える",
    )
    status.add_argument("text", metavar="<内容>", nargs="?", help="画面に示す作業の内容。例: 取得音を作成中")

    description = "項目、範囲、初期値、操作、記述例を返す。最初に実行する"
    add("info", commands.info, description, topic=True)
    return parser


def _add_help(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("-h", "--help", action=_HelpAction, nargs=0, help="使い方を返す")


def _add_writing(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--force", action="store_true", help="既存のファイルを上書きする")
    parser.add_argument("--dry-run", action="store_true", help="保存せずに結果だけを返す")


def _run(arguments: list[str]) -> None:
    parser = _create_parser()
    try:
        options = parser.parse_args(arguments)
    except _HelpRequested as request:
        write_success({"help": str(request)})
        return
    if options.version:
        write_success(
            {
                "version": retro_sound_master.__version__,
                "engine_version": retro_synth.__version__,
                "python_version": platform.python_version(),
            }
        )
    elif hasattr(options, "function"):
        write_success(*_execute(options))
    else:
        parser.error("コマンドを指定してください。使い方は --help で確認できます。")


def _execute(options: argparse.Namespace) -> commands.Outcome:
    """コマンドを実行し、AI が作業していることを画面に伝える。"""
    if options.function is commands.work_status:
        return options.function(options)
    if options.function in _CHANGES and not options.dry_run:
        path = Path(getattr(options, "output", None) or options.file)
        work.touch(f"{path.name.removesuffix(EXTENSION)} を変更しています")
    else:
        work.refresh()
    try:
        return options.function(options)
    finally:
        # 時間のかかる書き出しの直後に、途絶えたと判断されないようにする
        work.refresh()


def _exit_code(error: IssueError) -> ExitCode:
    if isinstance(error, ArgumentError):
        return ExitCode.INVALID_ARGUMENT
    if isinstance(error, FileError):
        return ExitCode.FILE_ERROR
    if isinstance(error, LibraryError):
        return ExitCode.LIBRARY_UNAVAILABLE
    if isinstance(error, WorkError):
        return ExitCode.WORK_STATE
    return ExitCode.INVALID_SETTINGS


def main(arguments: list[str]) -> int:
    """コマンドを実行し、終了コードを返す。"""
    try:
        _run(arguments)
    except IssueError as error:
        write_failure(error.issues)
        return _exit_code(error)
    except Exception as error:
        # 標準出力は JSON だけに保ち、原因の調査に使う情報は標準エラーに出す
        traceback.print_exc(file=sys.stderr)
        write_failure([Issue("internal_error", f"内部エラーが発生しました: {error}")])
        return ExitCode.INTERNAL_ERROR
    return ExitCode.SUCCESS

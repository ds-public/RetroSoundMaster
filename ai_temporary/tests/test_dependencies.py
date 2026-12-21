"""部品の依存の向きを確かめる。規則は documents/09-SynthEngine.md に示す。"""

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def imported_modules(folder):
    for path in folder.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                yield from (alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                yield node.module.split(".")[0]


def test_engine_depends_only_on_numpy():
    modules = set(imported_modules(ROOT / "packages/retro_synth/src"))
    assert modules - set(sys.stdlib_module_names) <= {"numpy", "retro_synth"}


def test_command_does_not_load_optional_parts():
    code = (
        "import sys, retro_sound_master.cli.main;"
        "print(sorted({'PySide6', 'sounddevice', 'soundfile'} & set(sys.modules)))"
    )
    completed = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True
    )
    assert completed.stdout.strip() == "[]"

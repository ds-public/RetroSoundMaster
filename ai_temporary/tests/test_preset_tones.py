"""プリセットトーンと索引が、食い違わないことを確かめる。"""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "preset_tones"
INDEX = json.loads((FOLDER / "preset_tones.json").read_text(encoding="utf-8"))["tones"]
SOURCES = {
    "PSG": "psg",
    "FM_OPL2": "opl2",
    "FM_OPL3": "opl3",
    "FM_OPN": "opn",
    "DX7": "dx7",
    "Wave": "wavetable",
    "Additional": "additive",
    "PCM": "pcm",
}


def test_index_lists_every_file_once():
    files = sorted(path.relative_to(FOLDER).as_posix() for path in FOLDER.rglob("*.rtone.json"))
    assert sorted(item["file"] for item in INDEX) == files
    assert len({item["name"] for item in INDEX}) == len(INDEX)


@pytest.mark.parametrize("item", INDEX, ids=lambda item: item["name"])
def test_index_matches_tone(item):
    path = FOLDER / item["file"]
    document = json.loads(path.read_text(encoding="utf-8"))
    assert path.name == f"{item['name']}.rtone.json"
    assert document["name"] == item["label"] and document["memo"]
    assert document["tone"]["source"] == item["source"] == SOURCES[path.parent.name]
    assert document["pitch_mode"] == item["pitch_mode"]
    if item["edit_source"]:
        source = json.loads((ROOT / item["edit_source"]).read_text(encoding="utf-8"))
        assert source["tones"][item["name"]]["name"] == item["label"]

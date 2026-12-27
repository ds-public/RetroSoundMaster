"""設定の一部だけを変える操作を確かめる。"""

from copy import deepcopy

import pytest

from retro_sound_master.effect.document import validate
from retro_sound_master.effect.editing import OPERATIONS, apply_operations, apply_values
from retro_sound_master.effect.view import compare
from retro_sound_master.issues import SettingsError

SETTINGS = validate(
    {
        "format": "retro_sound_master",
        "version": 1,
        "tones": {"lead": {"source": "psg", "duty": 25}, "spare": {"source": "psg"}},
        "channels": [
            {
                "segments": [
                    {"start": 0, "length": 0.1, "tone": "lead", "pitch": "B5"},
                    {
                        "start": 0.1,
                        "length": 0.4,
                        "tone": "lead",
                        "pitch": "E6",
                        "volume": {"points": [[0, 1], [0.2, 0.5], [0.4, 0]]},
                        "duty": {"points": [[0, 10, "step"], [0.05, 50, "step"]], "repeat": 0.1},
                    },
                ]
            },
            {"segments": []},
        ],
    }
)


def operate(*operations):
    """操作を適用した設定と、元の設定との違いを返す。"""
    before = deepcopy(SETTINGS)
    edited = apply_operations(SETTINGS, {"operations": list(operations)})
    assert SETTINGS == before
    return edited, compare(SETTINGS, edited)


def failure(call):
    before = deepcopy(SETTINGS)
    with pytest.raises(SettingsError) as caught:
        call()
    assert SETTINGS == before
    return caught.value.issues[0]


def segment(settings, identifier):
    return next(
        item
        for channel in settings["channels"]
        for item in channel["segments"]
        if item["id"] == identifier
    )


# 値の設定


def test_only_specified_value_changes():
    edited = apply_values(SETTINGS, [("s2.pitch", "G6")])
    assert compare(SETTINGS, edited) == {
        "changed": [{"path": "s2.pitch", "before": "E6", "after": "G6"}],
        "added": [],
        "removed": [],
    }
    segment(edited, "s2")["pitch"] = "E6"
    assert edited == SETTINGS


@pytest.mark.parametrize(
    ("path", "before", "after"),
    [
        ("volume", 0.7, 0.5),
        ("duration", 0.5, 1),
        ("name", None, "取得音"),
        ("memo", None, "メモ"),
        ("tones.lead.name", None, "主旋律"),
        ("c2.volume", 1, 0.5),
        ("tones.lead.duty", 25, 50),
        ("tones.lead.envelope.release", 0, 0.2),
        ("s1.duty", 25, 12.5),
        ("s1.volume", 1, {"points": [[0, 1], [0.1, 0]]}),
    ],
)
def test_set_and_unset(path, before, after):
    edited = apply_values(SETTINGS, [(path, after)])
    changes = compare(SETTINGS, edited)
    # 余韻を変えると、サウンドの長さも変わる
    changed = [item for item in changes["changed"] if item["path"] in (path, "memo", "volume")]
    assert changed == [{"path": path, "before": before, "after": after}]
    assert changes["added"] == changes["removed"] == []
    restored = apply_operations(edited, {"operations": [{"op": "unset", "path": path}]})
    if path != "tones.lead.duty":
        assert compare(SETTINGS, restored)["changed"] == []


@pytest.mark.parametrize(
    ("path", "value", "code"),
    [
        ("s9.pitch", "A4", "unknown_reference"),
        ("tones.bass.duty", 50, "unknown_reference"),
        ("tones.lead", {}, "unknown_reference"),
        ("tones.lead.duty.x", 1, "unknown_reference"),
        ("s2.volume.points", [], "unknown_reference"),
        ("version", 2, "unknown_field"),
        ("channels", [], "unknown_field"),
        ("s1.pich", "A4", "unknown_field"),
        ("tones.lead.envelop.release", 1, "unknown_field"),
        ("tones.lead.duty", 120, "out_of_range"),
        ("tones.lead.source", "sid", "out_of_range"),
        ("s1.length", "long", "invalid_type"),
        ("s1.length", 0, "out_of_range"),
        ("s1.length", 0.2, "segment_overlap"),
        ("s1.id", "s2", "duplicate_id"),
    ],
)
def test_invalid_value(path, value, code):
    assert failure(lambda: apply_values(SETTINGS, [(path, value)])).code == code


def test_unset_required_or_unknown_field():
    def unset(path):
        return failure(lambda: operate({"op": "unset", "path": path})).code

    assert unset("s1.pitch") == "missing_field"
    assert unset("s1.volme") == "unknown_reference"


# 長さ


def test_resize_stretches_curves():
    edited, changes = operate({"op": "resize", "id": "s2", "length": 0.8})
    item = segment(edited, "s2")
    assert item["volume"]["points"] == [[0, 1], [0.4, 0.5], [0.8, 0]]
    # 繰り返す曲線は伸縮させない
    assert item["duty"] == segment(SETTINGS, "s2")["duty"]
    assert [change["path"] for change in changes["changed"]] == [
        "duration",
        "s2.length",
        "s2.volume",
    ]
    assert apply_values(SETTINGS, [("s2.length", 0.8)]) == edited


def test_resize_without_stretch():
    edited, _ = operate({"op": "resize", "id": "s2", "length": 0.3, "stretch": False})
    assert segment(edited, "s2")["volume"]["points"] == [[0, 1], [0.2, 0.5]]


def test_resize_removes_all_points():
    curve = {"points": [[0.2, 0.4], [0.3, 1]]}
    settings = apply_values(SETTINGS, [("s2.volume", curve)])
    operation = {"op": "resize", "id": "s2", "length": 0.1, "stretch": False}
    edited = apply_operations(settings, {"operations": [operation]})
    assert segment(edited, "s2")["volume"] == 0.4


def test_resize_to_shortest():
    edited, _ = operate({"op": "resize", "id": "s2", "length": 0.0001})
    assert segment(edited, "s2")["volume"]["points"] == [[0, 0.5], [0.0001, 0]]


# 追加、移動、削除


def test_add_segment_and_channel():
    new = {"start": 0.5, "length": 0.1, "tone": "lead", "pitch": "A5"}
    _, changes = operate(
        {"op": "add_segment", "channel": "c1", "segment": new},
        {"op": "add_channel", "channel": {"segments": [{**new, "start": 0}]}},
    )
    assert changes["added"] == ["s3", "c3", "s4"]


def test_removed_identifier_is_not_reused():
    new = {"start": 0, "length": 0.1, "tone": "lead", "pitch": "A5"}
    _, changes = operate(
        {"op": "remove", "id": "s2"},
        {"op": "add_segment", "channel": "c2", "segment": new},
    )
    assert (changes["added"], changes["removed"]) == (["s3"], ["s2"])


def test_move_segment():
    _, changes = operate({"op": "move_segment", "id": "s2", "channel": "c2"})
    assert changes["changed"] == [{"path": "s2.channel", "before": "c1", "after": "c2"}]


def test_remove_channel():
    edited, changes = operate({"op": "remove", "id": "c1"})
    assert [channel["id"] for channel in edited["channels"]] == ["c2"]
    assert changes["removed"] == ["c1", "s1", "s2"]


# 音色


def test_copy_tone():
    edited, changes = operate(
        {"op": "copy_tone", "from": "lead", "to": "soft", "segments": ["s2"]},
        {"op": "set", "path": "tones.soft.duty", "value": 50},
    )
    assert edited["tones"]["lead"] == {"source": "psg", "duty": 25}
    assert edited["tones"]["soft"] == {"source": "psg", "duty": 50}
    assert segment(edited, "s1")["tone"] == "lead"
    assert segment(edited, "s2")["tone"] == "soft"
    assert changes["added"] == ["tones.soft"]


def test_rename_tone():
    edited, _ = operate({"op": "rename_tone", "from": "lead", "to": "main"})
    assert list(edited["tones"]) == ["main", "spare"]
    assert segment(edited, "s1")["tone"] == "main"


def test_add_and_remove_tone():
    edited, changes = operate(
        {"op": "add_tone", "name": "bass", "tone": {"source": "psg"}},
        {"op": "remove_tone", "name": "spare"},
    )
    assert list(edited["tones"]) == ["lead", "bass"]
    assert (changes["added"], changes["removed"]) == (["tones.bass"], ["tones.spare"])


@pytest.mark.parametrize(
    ("operation", "code"),
    [
        ({"op": "remove_tone", "name": "lead"}, "tone_in_use"),
        ({"op": "copy_tone", "from": "lead", "to": "spare"}, "duplicate_id"),
        ({"op": "rename_tone", "from": "lead", "to": "spare"}, "duplicate_id"),
        ({"op": "add_tone", "name": "a.b", "tone": {"source": "psg"}}, "out_of_range"),
        ({"op": "copy_tone", "from": "none", "to": "x"}, "unknown_reference"),
        ({"op": "remove", "id": "s9"}, "unknown_reference"),
        ({"op": "move_segment", "id": "s1", "channel": "c9"}, "unknown_reference"),
        ({"op": "apply_template", "tone": "lead", "template": "x"}, "not_available_for_source"),
        ({"op": "delete", "id": "s1"}, "out_of_range"),
        ({"op": "remove"}, "missing_field"),
        ({"op": "remove", "id": 1}, "invalid_type"),
        ({"op": "remove", "id": "s1", "ids": []}, "unknown_field"),
        ({"op": "resize", "id": "s1", "length": True}, "invalid_type"),
        ({"op": "add_channel", "channel": {"segments": [1]}}, "invalid_type"),
        ({"op": "add_channel", "channel": {"segments": 1}}, "invalid_type"),
        ({}, "missing_field"),
        ("remove", "invalid_type"),
    ],
)
def test_invalid_operation(operation, code):
    assert failure(lambda: operate(operation)).code == code


@pytest.mark.parametrize("document", [[], {}, {"operations": []}, {"operation": []}])
def test_invalid_document(document):
    failure(lambda: apply_operations(SETTINGS, document))


def test_failed_operation_is_located():
    issue = failure(
        lambda: operate({"op": "remove", "id": "s1"}, {"op": "remove", "id": "s1"})
    )
    assert issue.details["operation"] == 2


def test_every_operation_is_documented(project_root):
    text = (project_root / "documents/05-Commands.md").read_text("utf-8")
    for name in OPERATIONS:
        assert f"| `{name}` |" in text

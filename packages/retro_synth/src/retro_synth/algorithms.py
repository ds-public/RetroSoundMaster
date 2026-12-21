"""FM のオペレーターの接続方法。一覧は documents/04-EditFormat.md に示す。"""

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Algorithm:
    """接続方法の1つ。オペレーターは1から数える。

    modulators は変調される側から見た変調側の一覧、feedback は（出力を使う側、
    かかる先）を表す。
    """

    modulators: Mapping[int, tuple[int, ...]]
    carriers: tuple[int, ...]
    feedback: tuple[int, int]


def _parse(connections: str, carriers: str, feedback: int, source: int | None = None) -> Algorithm:
    """「2>1 45>3」のような表記を読む。45>3 は4と5が3を変調することを表す。"""
    modulators = {}
    for connection in connections.split():
        sources, target = connection.split(">")
        modulators[int(target)] = tuple(int(number) for number in sources)
    outputs = tuple(int(number) for number in carriers)
    return Algorithm(modulators, outputs, (source or feedback, feedback))


_TWO = {0: _parse("1>2", "2", 1), 1: _parse("", "12", 1)}

_TABLES: dict[tuple[str, int], dict[int, Algorithm]] = {
    ("opl2", 2): _TWO,
    ("opl3", 2): _TWO,
    ("opl3", 4): {
        0: _parse("1>2 2>3 3>4", "4", 1),
        1: _parse("2>3 3>4", "14", 1),
        2: _parse("1>2 3>4", "24", 1),
        3: _parse("2>3", "134", 1),
    },
    ("opn", 4): {
        0: _parse("1>2 2>3 3>4", "4", 1),
        1: _parse("12>3 3>4", "4", 1),
        2: _parse("2>3 13>4", "4", 1),
        3: _parse("1>2 23>4", "4", 1),
        4: _parse("1>2 3>4", "24", 1),
        5: _parse("1>2 1>3 1>4", "234", 1),
        6: _parse("1>2", "234", 1),
        7: _parse("", "1234", 1),
    },
    ("dx7", 6): {
        1: _parse("2>1 4>3 5>4 6>5", "13", 6),
        2: _parse("2>1 4>3 5>4 6>5", "13", 2),
        3: _parse("2>1 3>2 5>4 6>5", "14", 6),
        4: _parse("2>1 3>2 5>4 6>5", "14", 6, 4),
        5: _parse("2>1 4>3 6>5", "135", 6),
        6: _parse("2>1 4>3 6>5", "135", 6, 5),
        7: _parse("2>1 45>3 6>5", "13", 6),
        8: _parse("2>1 45>3 6>5", "13", 4),
        9: _parse("2>1 45>3 6>5", "13", 2),
        10: _parse("2>1 3>2 56>4", "14", 3),
        11: _parse("2>1 3>2 56>4", "14", 6),
        12: _parse("2>1 456>3", "13", 2),
        13: _parse("2>1 456>3", "13", 6),
        14: _parse("2>1 4>3 56>4", "13", 6),
        15: _parse("2>1 4>3 56>4", "13", 2),
        16: _parse("235>1 4>3 6>5", "1", 6),
        17: _parse("235>1 4>3 6>5", "1", 2),
        18: _parse("234>1 5>4 6>5", "1", 3),
        19: _parse("2>1 3>2 6>4 6>5", "145", 6),
        20: _parse("3>1 3>2 56>4", "124", 3),
        21: _parse("3>1 3>2 6>4 6>5", "1245", 3),
        22: _parse("2>1 6>3 6>4 6>5", "1345", 6),
        23: _parse("3>2 6>4 6>5", "1245", 6),
        24: _parse("6>3 6>4 6>5", "12345", 6),
        25: _parse("6>4 6>5", "12345", 6),
        26: _parse("3>2 56>4", "124", 6),
        27: _parse("3>2 56>4", "124", 3),
        28: _parse("2>1 4>3 5>4", "136", 5),
        29: _parse("4>3 6>5", "1235", 6),
        30: _parse("4>3 5>4", "1236", 5),
        31: _parse("6>5", "12345", 6),
        32: _parse("", "123456", 6),
    },
}


def algorithm_numbers(source: str, operators: int) -> tuple[int, ...]:
    """使える番号を返す。"""
    return tuple(_TABLES[source, operators])


def find_algorithm(source: str, operators: int, number: int) -> Algorithm:
    table = _TABLES[source, operators]
    if number not in table:
        raise ValueError(
            f"{operators}オペレーターの {source} では、接続方法 {number} を使えません。"
        )
    return table[number]

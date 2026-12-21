"""PCM のサンプルデータ。WAV と同じ並びのバイト列を Base64 で表す。"""

import base64
import math
from collections.abc import Mapping
from functools import lru_cache
from typing import Any

import numpy as np
from numpy.typing import NDArray

MINIMUM_SAMPLE_RATE = 4000
MAXIMUM_SAMPLE_RATE = 192000
MAXIMUM_SAMPLE_TIME = 10
SAMPLE_BITS = (8, 16, 24)


def sample_count(sample: Mapping[str, Any]) -> int:
    """標本の数を返す。データ量がビット深度に合わない場合は ValueError とする。"""
    data = sample["data"]
    size = len(data) // 4 * 3 - data[-2:].count("=")
    width = sample["bits"] // 8
    if not data or len(data) % 4 or size % width:
        raise ValueError("サンプルのデータ量が、ビット深度と合いません。")
    return size // width


def sample_duration(sample: Mapping[str, Any]) -> float:
    """サンプルの長さを秒で返す。末尾まで含むように、小数4桁に切り上げる。"""
    return math.ceil(sample_count(sample) * 10000 / sample["rate"]) / 10000


def encode_sample(values: NDArray[np.int32], rate: int, bits: int) -> dict[str, Any]:
    """符号付き整数の波形を、音色に含める形にする。"""
    if bits == 8:
        # WAV の8ビットは、0〜255で中央を128とする
        data = (values + 128).astype(np.uint8).tobytes()
    elif bits == 16:
        data = values.astype("<i2").tobytes()
    else:
        data = values.astype("<i4").view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    return {"rate": rate, "bits": bits, "data": base64.b64encode(data).decode("ascii")}


def decode_integers(data: bytes, bits: int) -> NDArray[np.int32]:
    """WAV と同じ並びのバイト列を、符号付き整数にする。"""
    if bits == 8:
        return np.frombuffer(data, np.uint8).astype(np.int32) - 128
    if bits == 16:
        return np.frombuffer(data, "<i2").astype(np.int32)
    padded = np.zeros((len(data) // 3, 4), np.uint8)
    padded[:, 1:] = np.frombuffer(data, np.uint8).reshape(-1, 3)
    # 上位に詰めてから戻すことで、符号を保つ
    return padded.reshape(-1).view("<i4").astype(np.int32) >> 8


@lru_cache(maxsize=8)
def decode_sample(data: str, bits: int) -> NDArray[np.float64]:
    """-1〜1の波形にする。"""
    integers = decode_integers(base64.b64decode(data, validate=True), bits)
    values = integers / 2.0 ** (bits - 1)
    values.flags.writeable = False
    return values

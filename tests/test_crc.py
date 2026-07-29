"""Tests for Modbus CRC helpers."""

import pytest

from huawei_esm48100.crc import append_crc, crc16_modbus, validate_crc
from huawei_esm48100.exceptions import CrcError


def test_known_huawei_request_crc() -> None:
    """Match a request observed from the Huawei diagnostic tool."""
    payload = bytes.fromhex("D6 03 00 00 00 06")
    assert crc16_modbus(payload) == 0xEFD7
    assert append_crc(payload) == bytes.fromhex("D6 03 00 00 00 06 D7 EF")


def test_rejects_invalid_crc() -> None:
    with pytest.raises(CrcError):
        validate_crc(bytes.fromhex("D6 03 00 00 00 06 00 00"))

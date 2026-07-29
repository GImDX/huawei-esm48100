"""Offline electronic-label parser tests."""

import pytest

from huawei_esm48100.crc import append_crc
from huawei_esm48100.elabel import (
    build_query_label_metadata_request,
    build_read_label_chunk_request,
    parse_electrical_label,
    parse_label_chunk,
    parse_label_metadata_response,
)
from huawei_esm48100.exceptions import ProtocolError


def _chunk(index: int, data: bytes) -> bytes:
    padded = data.ljust(64, b"\x00")
    payload = b"\x04" + index.to_bytes(2, "big") + padded
    return append_crc(bytes((0xD6, 0x41, 0x06, len(payload))) + payload)


def test_parse_captured_label_shape() -> None:
    data = (
        b"[Board Properties]\r\nBoardType=ESM-48100B1\r\n"
        b"BarCode=EX0000000001\r\nModel=ESM-48100B1\r\n"
    )
    label = parse_electrical_label(
        tuple(
            _chunk(index, data[offset : offset + 64])
            for index, offset in enumerate(range(0, len(data), 64))
        )
    )

    assert label.model == "ESM-48100B1"
    assert label.serial_number == "EX0000000001"


def test_build_captured_label_chunk_requests() -> None:
    assert build_query_label_metadata_request(0xD6) == bytes.fromhex(
        "D6 41 05 01 04 69 BC"
    )
    assert build_read_label_chunk_request(0xD6, 0) == bytes.fromhex(
        "D6 41 06 03 04 00 00 6A 59"
    )
    assert build_read_label_chunk_request(0xD6, 0x000A) == bytes.fromhex(
        "D6 41 06 03 04 00 0A EA 5E"
    )


def test_parse_captured_label_metadata_response() -> None:
    assert parse_label_metadata_response(
        bytes.fromhex("D6 41 05 06 04 00 00 02 C4 40 FD A9"),
        expected_slave_address=0xD6,
    ) == (708, 64)


def test_parse_label_chunk_rejects_wrong_index() -> None:
    with pytest.raises(ProtocolError, match="does not match requested index"):
        parse_label_chunk(
            _chunk(1, b"BarCode=EX0000000001\r\n"),
            expected_slave_address=0xD6,
            expected_index=0,
        )

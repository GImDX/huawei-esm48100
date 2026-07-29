"""Tests for read-only RTU framing."""

import pytest

from huawei_esm48100.crc import append_crc
from huawei_esm48100.exceptions import ModbusExceptionResponse, ProtocolError
from huawei_esm48100.protocol import (
    build_read_holding_registers_request,
    build_write_single_register_request,
    parse_read_holding_registers_response,
    parse_write_single_register_response,
)


def test_build_read_holding_registers_request() -> None:
    request = build_read_holding_registers_request(0xD6, 0x0000, 6)
    assert request == bytes.fromhex("D6 03 00 00 00 06 D7 EF")


@pytest.mark.parametrize(
    ("slave_address", "expected"),
    [
        (0xD6, "D6 03 00 00 00 01 96 2D"),
        (0xD7, "D7 03 00 00 00 01 97 FC"),
    ],
)
def test_build_captured_safe_wake_request(
    slave_address: int,
    expected: str,
) -> None:
    assert build_read_holding_registers_request(
        slave_address,
        0x0000,
        1,
    ) == bytes.fromhex(expected)


def test_build_and_parse_captured_control_request() -> None:
    request = build_write_single_register_request(0xD6, 0x100D, 1020)
    assert request == bytes.fromhex("D6 06 10 0D 03 FC 0E 5F")
    parse_write_single_register_response(
        request,
        expected_slave_address=0xD6,
        expected_register_address=0x100D,
        expected_value=1020,
    )


def test_parse_write_exception_response() -> None:
    frame = append_crc(bytes.fromhex("D6 86 02"))
    with pytest.raises(ModbusExceptionResponse):
        parse_write_single_register_response(
            frame,
            expected_slave_address=0xD6,
            expected_register_address=0x100D,
            expected_value=1020,
        )


def test_parse_read_holding_registers_response() -> None:
    frame = append_crc(bytes.fromhex("D6 03 04 12 34 AB CD"))
    assert parse_read_holding_registers_response(
        frame,
        expected_slave_address=0xD6,
        expected_count=2,
    ) == (0x1234, 0xABCD)


def test_parse_modbus_exception_response() -> None:
    frame = append_crc(bytes.fromhex("D6 83 02"))
    with pytest.raises(ModbusExceptionResponse) as error:
        parse_read_holding_registers_response(
            frame,
            expected_slave_address=0xD6,
            expected_count=1,
        )
    assert error.value.exception_code == 2


def test_rejects_wrong_slave() -> None:
    frame = append_crc(bytes.fromhex("D7 03 02 00 01"))
    with pytest.raises(ProtocolError, match="does not match"):
        parse_read_holding_registers_response(
            frame,
            expected_slave_address=0xD6,
            expected_count=1,
        )

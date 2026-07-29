"""Tests for the high-level raw register client."""

import pytest

from huawei_esm48100.client import EsmClient
from huawei_esm48100.crc import append_crc
from huawei_esm48100.exceptions import (
    EsmConnectionError,
    ModbusExceptionResponse,
    ProtocolError,
)
from huawei_esm48100.registers import ControlSetting
from huawei_esm48100.transports.base import RtuTransport


class FakeTransport(RtuTransport):
    """Return a fixed RTU response."""

    def __init__(self, response: bytes) -> None:
        self.response = response
        self.request: bytes | None = None
        self.closed = False

    async def transact(self, request: bytes) -> bytes:
        self.request = request
        return self.response

    async def close(self) -> None:
        self.closed = True


async def test_read_raw_block() -> None:
    transport = FakeTransport(append_crc(bytes.fromhex("D6 03 04 00 2A 00 2B")))
    client = EsmClient(transport, 0xD6)

    block = await client.read_raw_block(0x0010, 2)

    assert block.slave_address == 0xD6
    assert block.start_address == 0x0010
    assert block.values == (42, 43)
    assert block.as_hex() == ("0x002A", "0x002B")
    assert transport.request is not None


class RegisterTransport(RtuTransport):
    """Answer from a register dictionary and retain every read request."""

    def __init__(self, values: dict[int, int]) -> None:
        self.values = values
        self.requests: list[bytes] = []
        self.label = (
            b"[Board Properties]\r\n"
            b"BoardType=ESM-48100B1\r\n"
            b"BarCode=EX0000000001\r\n"
            b"Model=ESM-48100B1\r\n"
        )

    async def transact(self, request: bytes) -> bytes:
        self.requests.append(request)
        if request[1] == 0x41:
            if request[2] == 0x05:
                return append_crc(
                    bytes.fromhex("D6 41 05 06 04 00 00 02 C4 40")
                )
            index = int.from_bytes(request[5:7], "big")
            start = index * 64
            chunk = self.label[start : start + 64].ljust(64, b"\x00")
            payload = b"\x04" + index.to_bytes(2, "big") + chunk
            return append_crc(
                bytes((request[0], 0x41, 0x06, len(payload))) + payload
            )
        address = int.from_bytes(request[2:4], "big")
        count = int.from_bytes(request[4:6], "big")
        data = b"".join(
            self.values.get(address + offset, 0).to_bytes(2, "big")
            for offset in range(count)
        )
        return append_crc(bytes((request[0], 0x03, len(data))) + data)

    async def close(self) -> None:
        return None


async def test_read_snapshot_caches_static_registers_and_label() -> None:
    values = {
        0x0000: 5318,
        0x0001: 5096,
        0x0003: 100,
        0x0004: 100,
        0x0005: 33,
        0x0006: 31,
        0x0043: 109,
        0x0045: 1542,
        0x0101: 0x010C,
        0x0106: 0x0092,
        0x010F: 15,
    }
    values.update({0x0012 + index: 31 for index in range(15)})
    values.update({0x0022 + index: 3397 for index in range(15)})
    transport = RegisterTransport(values)

    client = EsmClient(transport, 0xD6)
    snapshot = await client.read_snapshot()
    await client.read_snapshot()

    assert snapshot.cell_count == 15
    assert snapshot.bus_voltage_v == 53.18
    assert snapshot.software_version == "V112"
    assert snapshot.bar_code == "EX0000000001"
    assert snapshot.electrical_label_text is not None
    assert "BarCode=EX0000000001" in snapshot.electrical_label_text
    assert transport.requests
    assert {request[1] for request in transport.requests} == {0x03, 0x41}
    assert transport.requests[0] == bytes.fromhex("D6 03 00 00 00 01 96 2D")
    for static_address in (0x0101, 0x0106, 0x010F):
        assert sum(
            int.from_bytes(request[2:4], "big") == static_address
            for request in transport.requests
            if request[1] == 0x03
        ) == 1
    label_requests = [
        request for request in transport.requests if request[1] == 0x41
    ]
    assert len(label_requests) == 12
    assert label_requests[0] == bytes.fromhex("D6 41 05 01 04 69 BC")
    assert label_requests[1] == bytes.fromhex("D6 41 06 03 04 00 00 6A 59")
    assert label_requests[-1] == bytes.fromhex("D6 41 06 03 04 00 0A EA 5E")


class SequenceTransport(RtuTransport):
    """Return or raise queued outcomes and count recovery calls."""

    def __init__(self, outcomes: list[bytes | Exception]) -> None:
        self.outcomes = outcomes
        self.requests: list[bytes] = []
        self.recoveries = 0

    async def transact(self, request: bytes) -> bytes:
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def recover(self) -> int:
        self.recoveries += 1
        return 7

    async def close(self) -> None:
        return None


async def test_retries_crc_error_and_recovers_trailing_input() -> None:
    invalid = bytes.fromhex("D6 03 02 00 01 00 00")
    valid = append_crc(bytes.fromhex("D6 03 02 00 01"))
    transport = SequenceTransport([invalid, valid])
    client = EsmClient(transport, 0xD6, request_retries=1, retry_delay=0)

    assert await client.read_holding_registers(0x0000, 1) == (1,)
    assert client.diagnostics.retries == 1
    assert client.diagnostics.crc_errors == 1
    assert transport.recoveries == 1


async def test_retries_connection_timeout() -> None:
    valid = append_crc(bytes.fromhex("D6 03 02 14 C6"))
    transport = SequenceTransport(
        [EsmConnectionError("first request timed out"), valid]
    )
    client = EsmClient(transport, 0xD6, request_retries=1, retry_delay=0)

    assert await client.read_holding_registers(0x0000, 1) == (5318,)
    assert client.diagnostics.connection_errors == 1
    assert client.diagnostics.retries == 1


async def test_keepalive_skips_recently_active_battery() -> None:
    valid = append_crc(bytes.fromhex("D6 03 02 14 C6"))
    transport = SequenceTransport([valid])
    client = EsmClient(transport, 0xD6, retry_delay=0)

    assert await client.ensure_awake() is True
    assert await client.ensure_awake() is False
    assert transport.requests == [bytes.fromhex("D6 03 00 00 00 01 96 2D")]


async def test_read_configuration_never_accesses_gyroscope_registers() -> None:
    transport = RegisterTransport(
        {
            0x100B: 800,
            0x100D: 700,
            0x101B: 600,
            0x100F: 0,
            0x1010: 1,
        }
    )
    client = EsmClient(transport, 0xD6)

    configuration = await client.read_configuration()

    register_addresses = {
        int.from_bytes(request[2:4], "big")
        for request in transport.requests
        if request[1] == 0x03
    }
    assert register_addresses == {
        0x0000,
        0x100B,
        0x100D,
        0x100F,
        0x1010,
        0x101B,
    }
    assert configuration.gyroscope_enabled is None
    assert configuration.gyroscope_sensitivity is None


async def test_wake_raises_after_recovery_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = iter((0.0, 1.0))
    monkeypatch.setattr(
        "huawei_esm48100.client.monotonic",
        lambda: next(clock),
    )
    transport = SequenceTransport([EsmConnectionError("offline")])
    client = EsmClient(
        transport,
        0xD6,
        request_retries=0,
        retry_delay=0,
        recovery_timeout=0.5,
    )

    with pytest.raises(EsmConnectionError, match="offline"):
        await client.ensure_awake()


async def test_advanced_control_requires_echo_and_readback() -> None:
    write_echo = bytes.fromhex("D6 06 10 0D 03 FC 0E 5F")
    readback = append_crc(bytes.fromhex("D6 03 02 03 FC"))
    transport = SequenceTransport([write_echo, readback])
    client = EsmClient(transport, 0xD6, request_retries=0)

    await client.write_control_setting(
        ControlSetting.CHARGE_LIMIT_COEFFICIENT,
        1.02,
    )

    assert transport.requests[0] == write_echo
    assert transport.requests[1] == bytes.fromhex("D6 03 10 0D 00 01 03 2E")


async def test_advanced_control_accepts_matching_readback_after_bad_echo() -> None:
    malformed_echo = bytes.fromhex("D6 03 00 00 00")
    readback = append_crc(bytes.fromhex("D6 03 02 03 FC"))
    transport = SequenceTransport([malformed_echo, readback])
    client = EsmClient(transport, 0xD6, request_retries=0)

    await client.write_control_setting(
        ControlSetting.CHARGE_LIMIT_COEFFICIENT,
        1.02,
    )

    assert [request[1] for request in transport.requests] == [0x06, 0x03]
    assert transport.recoveries == 1
    assert client.diagnostics.crc_errors == 1


async def test_advanced_control_does_not_retry_write_after_response_timeout() -> None:
    readback = append_crc(bytes.fromhex("D6 03 02 03 FC"))
    transport = SequenceTransport(
        [EsmConnectionError("write response timed out"), readback]
    )
    client = EsmClient(transport, 0xD6, request_retries=2)

    await client.write_control_setting(
        ControlSetting.CHARGE_LIMIT_COEFFICIENT,
        1.02,
    )

    assert [request[1] for request in transport.requests] == [0x06, 0x03]
    assert client.diagnostics.connection_errors == 1


async def test_advanced_control_rejects_mismatched_readback_after_bad_echo() -> None:
    malformed_echo = bytes.fromhex("D6 03 00 00 00")
    readback = append_crc(bytes.fromhex("D6 03 02 00 96"))
    transport = SequenceTransport([malformed_echo, readback])
    client = EsmClient(transport, 0xD6, request_retries=0)

    with pytest.raises(ProtocolError, match="read-back was 150; expected 1020"):
        await client.write_control_setting(
            ControlSetting.CHARGE_LIMIT_COEFFICIENT,
            1.02,
        )

    assert [request[1] for request in transport.requests] == [0x06, 0x03]


async def test_advanced_control_does_not_mask_modbus_exception() -> None:
    exception = append_crc(bytes.fromhex("D6 86 02"))
    transport = SequenceTransport([exception])
    client = EsmClient(transport, 0xD6, request_retries=0)

    with pytest.raises(ModbusExceptionResponse):
        await client.write_control_setting(
            ControlSetting.CHARGE_LIMIT_COEFFICIENT,
            1.02,
        )

    assert [request[1] for request in transport.requests] == [0x06]


async def test_advanced_control_rejects_out_of_range_value() -> None:
    client = EsmClient(SequenceTransport([]), 0xD6)

    with pytest.raises(ValueError, match=r"between 0 and 1\.05"):
        await client.write_control_setting(
            ControlSetting.DISCHARGE_LIMIT_COEFFICIENT,
            1.06,
        )

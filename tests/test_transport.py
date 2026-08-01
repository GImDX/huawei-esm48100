"""Tests for stream recovery and transport diagnostics."""

import asyncio
from typing import Any

import pytest

from huawei_esm48100.exceptions import EsmConnectionError
from huawei_esm48100.transports.base import StreamRtuTransport
from huawei_esm48100.transports.serial import SerialRtuTransport
from huawei_esm48100.transports.tcp import TcpRtuTransport


class DrainReader:
    """Return queued chunks to the recovery drain."""

    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks

    async def read(self, count: int) -> bytes:
        del count
        return self.chunks.pop(0)


class ByteStreamReader:
    """Return exact bytes from an in-memory RTU stream."""

    def __init__(self, data: bytes) -> None:
        self.data = bytearray(data)

    async def readexactly(self, count: int) -> bytes:
        if len(self.data) < count:
            raise asyncio.IncompleteReadError(bytes(self.data), count)
        result = bytes(self.data[:count])
        del self.data[:count]
        return result

    async def read(self, count: int) -> bytes:
        result = bytes(self.data[:count])
        del self.data[:count]
        return result


class GatedByteStreamReader(ByteStreamReader):
    """Hold the first response read until the test releases it."""

    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def readexactly(self, count: int) -> bytes:
        self.started.set()
        await self.release.wait()
        return await super().readexactly(count)


class RecoveryTransport(StreamRtuTransport):
    """Concrete stream transport used only for recovery tests."""

    async def _open_streams(self) -> tuple[Any, Any]:
        raise AssertionError("test injects an already-open reader")


class TimeoutReader:
    """Never produces a response header, but has no queued tail."""

    async def readexactly(self, count: int) -> bytes:
        del count
        await asyncio.sleep(1)
        raise AssertionError("timeout should cancel this read")

    async def read(self, count: int) -> bytes:
        del count
        return b""


class FakeWriter:
    """Minimal writer that records whether the transport closes it."""

    def __init__(self) -> None:
        self.closed = False
        self.writes: list[bytes] = []
        self.write_times: list[float] = []

    def write(self, data: bytes) -> None:
        self.writes.append(data)
        self.write_times.append(asyncio.get_running_loop().time())

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return None


async def test_recover_discards_trailing_bytes_until_stream_is_empty() -> None:
    transport = RecoveryTransport(silence_interval=0.01, drain_timeout=0.1)
    transport._reader = DrainReader([b"\xAA\xBB", b"\xCC", b""])

    assert await transport.recover() == 3
    assert transport.diagnostics.discarded_bytes == 3


async def test_timeout_keeps_serial_stream_open_for_wake_retries() -> None:
    transport = RecoveryTransport(timeout=0.01)
    reader = TimeoutReader()
    writer = FakeWriter()
    transport._reader = reader
    transport._writer = writer

    with pytest.raises(EsmConnectionError, match="timed out"):
        await transport.transact(bytes.fromhex("D6 03 00 00 00 01 96 2D"))

    assert transport._reader is reader
    assert transport._writer is writer
    assert writer.closed is False
    assert transport.diagnostics.timeouts == 1


async def test_transaction_discards_unrelated_complete_rtu_frames() -> None:
    unrelated_request = bytes.fromhex("D6 03 00 46 00 05 76 3B")
    unrelated_response = bytes.fromhex(
        "D6 03 0A 00 00 00 00 00 00 00 00 00 00 10 60"
    )
    write_echo = bytes.fromhex("D6 06 10 0F 00 00 AF 2E")
    transport = RecoveryTransport(
        timeout=0.1,
        allow_unsafe_requests=True,
    )
    writer = FakeWriter()
    transport._reader = ByteStreamReader(
        unrelated_request + unrelated_response + write_echo
    )
    transport._writer = writer

    assert await transport.transact(write_echo) == write_echo
    assert writer.writes == [write_echo]
    assert transport.diagnostics.discarded_frames == 2
    assert transport.diagnostics.discarded_bytes == (
        len(unrelated_request) + len(unrelated_response)
    )


async def test_transaction_resynchronizes_leading_junk() -> None:
    response = bytes.fromhex("D6 03 02 14 C6 43 04")
    request = bytes.fromhex("D6 03 00 00 00 01 96 2D")
    transport = RecoveryTransport(timeout=0.1)
    writer = FakeWriter()
    transport._reader = ByteStreamReader(b"\x00\xFF\x14" + response)
    transport._writer = writer

    assert await transport.transact(request) == response
    assert transport.diagnostics.framing_errors == 3
    assert transport.diagnostics.discarded_bytes == 3


async def test_transaction_reads_vendor_electronic_label_chunk() -> None:
    request = bytes.fromhex("D6 41 06 03 04 00 01 AB 99")
    response = bytes.fromhex(
        "D6 41 06 43 04 00 01 "
        "50 72 6F 70 65 72 74 69 65 73 5D 0D 0A 42 6F 61 "
        "72 64 54 79 70 65 3D 45 53 4D 2D 34 38 31 30 30 "
        "42 31 0D 0A 42 61 72 43 6F 64 65 3D 45 58 32 30 "
        "35 30 30 32 33 34 35 32 0D 0A 49 74 65 6D 3D 30 "
        "87 FF"
    )
    transport = RecoveryTransport(timeout=0.1)
    writer = FakeWriter()
    transport._reader = ByteStreamReader(response)
    transport._writer = writer

    assert await transport.transact(request) == response
    assert writer.writes == [request]


async def test_transaction_waits_between_complete_rtu_frames() -> None:
    request = bytes.fromhex("D6 03 00 00 00 01 96 2D")
    response = bytes.fromhex("D6 03 02 14 C6 43 04")
    transport = RecoveryTransport(
        timeout=0.1,
        inter_frame_delay=0.01,
    )
    writer = FakeWriter()
    transport._reader = ByteStreamReader(response + response)
    transport._writer = writer

    assert await transport.transact(request) == response
    assert await transport.transact(request) == response

    assert len(writer.write_times) == 2
    assert writer.write_times[1] - writer.write_times[0] >= 0.009


async def test_close_waits_for_active_transaction() -> None:
    """Closing cannot clear a reader that an active transaction still uses."""
    request = bytes.fromhex("D6 03 00 00 00 01 96 2D")
    response = bytes.fromhex("D6 03 02 14 C6 43 04")
    transport = RecoveryTransport(timeout=0.1)
    reader = GatedByteStreamReader(response)
    writer = FakeWriter()
    transport._reader = reader
    transport._writer = writer

    transaction = asyncio.create_task(transport.transact(request))
    await asyncio.wait_for(reader.started.wait(), timeout=1)
    close = asyncio.create_task(transport.close())
    await asyncio.sleep(0)

    assert close.done() is False
    assert transport._reader is reader

    reader.release.set()
    assert await asyncio.wait_for(transaction, timeout=1) == response
    await asyncio.wait_for(close, timeout=1)

    assert writer.closed is True
    assert transport._reader is None
    assert transport._writer is None


def test_serial_transport_calculates_safe_inter_frame_delay() -> None:
    standard = SerialRtuTransport(
        "/dev/ttyUSB0",
        baudrate=9600,
        parity="N",
        stopbits=1,
    )
    slow = SerialRtuTransport(
        "/dev/ttyUSB0",
        baudrate=1200,
        parity="E",
        stopbits=2,
    )
    overridden = SerialRtuTransport(
        "/dev/ttyUSB0",
        inter_frame_delay=0.05,
    )

    assert standard.inter_frame_delay == pytest.approx(0.01)
    assert slow.inter_frame_delay == pytest.approx(0.035)
    assert overridden.inter_frame_delay == pytest.approx(0.05)


def test_tcp_transport_does_not_add_a_serial_inter_frame_delay() -> None:
    transport = TcpRtuTransport("127.0.0.1", 1145)

    assert transport.inter_frame_delay == 0

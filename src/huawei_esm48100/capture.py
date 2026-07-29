"""Parse Device Monitoring Studio data-view exports without touching hardware."""

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from .crc import crc16_modbus

_HEADER = re.compile(r"^(?P<packet>\d{6}):\s+(?P<timestamp>.+)$")
_HEX_BYTE = re.compile(r"(?<![0-9A-F])[0-9A-F]{2}(?![0-9A-F])")


class CaptureDirection(StrEnum):
    """Direction of bytes in a Device Monitoring Studio export."""

    REQUEST = "request"
    RESPONSE = "response"


@dataclass(frozen=True, slots=True)
class CaptureRecord:
    """One timestamped data-view record."""

    packet_number: int
    timestamp: str
    data: bytes


def parse_data_view(text: str) -> tuple[CaptureRecord, ...]:
    """Parse a Device Monitoring Studio data-view text export.

    The first 50 columns contain at most 16 hexadecimal bytes. The printable
    preview starts after that and must not be interpreted as more hex data.
    """
    records: list[CaptureRecord] = []
    packet_number: int | None = None
    timestamp = ""
    data = bytearray()

    def finish() -> None:
        if packet_number is not None:
            records.append(CaptureRecord(packet_number, timestamp, bytes(data)))

    for line in text.splitlines():
        match = _HEADER.match(line)
        if match:
            finish()
            packet_number = int(match.group("packet"))
            timestamp = match.group("timestamp")
            data = bytearray()
        elif packet_number is not None and line.startswith(" "):
            data.extend(
                int(value, 16) for value in _HEX_BYTE.findall(line[:50])
            )
    finish()
    return tuple(records)


def load_data_view(path: str | Path) -> tuple[CaptureRecord, ...]:
    """Load an export using its byte-preserving Windows-compatible encoding."""
    return parse_data_view(Path(path).read_text(encoding="latin-1"))


def _has_valid_crc(frame: bytes) -> bool:
    return (
        len(frame) >= 4
        and int.from_bytes(frame[-2:], "little") == crc16_modbus(frame[:-2])
    )


def _request_length(data: bytes, offset: int) -> int | None:
    if offset + 2 > len(data):
        return None
    function = data[offset + 1]
    if function in (0x03, 0x06):
        return 8
    if function == 0x10 and offset + 7 <= len(data):
        return 9 + data[offset + 6]
    if function == 0x41:
        for end in range(offset + 6, min(offset + 100, len(data)) + 1):
            if _has_valid_crc(data[offset:end]):
                return end - offset
    return None


def _response_length(data: bytes, offset: int) -> int | None:
    if offset + 3 > len(data):
        return None
    function = data[offset + 1]
    if function & 0x80:
        return 5
    if function == 0x03:
        return 5 + data[offset + 2]
    if function in (0x06, 0x10):
        return 8
    if function == 0x41 and offset + 4 <= len(data):
        return 6 + data[offset + 3]
    return None


def split_rtu_frames(
    data: bytes,
    direction: CaptureDirection,
) -> tuple[tuple[bytes, ...], bytes]:
    """Split concatenated RTU frames and return any unrecognized bytes."""
    frames: list[bytes] = []
    unrecognized = bytearray()
    offset = 0
    length_parser = (
        _request_length
        if direction is CaptureDirection.REQUEST
        else _response_length
    )
    while offset < len(data):
        length = length_parser(data, offset)
        end = offset + length if length is not None else offset
        if length is not None and end <= len(data) and _has_valid_crc(data[offset:end]):
            frames.append(data[offset:end])
            offset = end
        else:
            unrecognized.append(data[offset])
            offset += 1
    return tuple(frames), bytes(unrecognized)

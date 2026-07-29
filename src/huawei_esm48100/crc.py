"""Modbus RTU CRC helpers."""

from .exceptions import CrcError


def crc16_modbus(data: bytes) -> int:
    """Return the Modbus CRC16 for *data*."""
    crc = 0xFFFF
    for value in data:
        crc ^= value
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc


def append_crc(data: bytes) -> bytes:
    """Append a little-endian Modbus CRC16 to *data*."""
    return data + crc16_modbus(data).to_bytes(2, byteorder="little")


def validate_crc(frame: bytes) -> None:
    """Raise if *frame* does not end in its expected Modbus CRC16."""
    if len(frame) < 4:
        raise CrcError("RTU frame is too short to contain a CRC")

    expected = crc16_modbus(frame[:-2])
    received = int.from_bytes(frame[-2:], byteorder="little")
    if received != expected:
        raise CrcError(
            f"Invalid Modbus CRC: received 0x{received:04X}, expected 0x{expected:04X}"
        )

"""Minimal, read-only Modbus RTU framing."""

from .crc import append_crc, validate_crc
from .exceptions import ModbusExceptionResponse, ProtocolError

READ_HOLDING_REGISTERS = 0x03
WRITE_SINGLE_REGISTER = 0x06


def _validate_slave_address(slave_address: int) -> None:
    if not 1 <= slave_address <= 247:
        raise ValueError("slave_address must be between 1 and 247")


def build_read_holding_registers_request(
    slave_address: int,
    register_address: int,
    count: int,
) -> bytes:
    """Build a Modbus RTU function 0x03 request."""
    _validate_slave_address(slave_address)
    if not 0 <= register_address <= 0xFFFF:
        raise ValueError("register_address must be between 0 and 65535")
    if not 1 <= count <= 125:
        raise ValueError("count must be between 1 and 125")
    if register_address + count > 0x10000:
        raise ValueError("requested register range exceeds 0xFFFF")

    payload = bytes((slave_address, READ_HOLDING_REGISTERS))
    payload += register_address.to_bytes(2, byteorder="big")
    payload += count.to_bytes(2, byteorder="big")
    return append_crc(payload)


def build_write_single_register_request(
    slave_address: int,
    register_address: int,
    value: int,
) -> bytes:
    """Build a Modbus RTU function 0x06 request.

    Live transports reject this request unless unsafe access was explicitly
    enabled by the caller.
    """
    _validate_slave_address(slave_address)
    if not 0 <= register_address <= 0xFFFF:
        raise ValueError("register_address must be between 0 and 65535")
    if not 0 <= value <= 0xFFFF:
        raise ValueError("value must be between 0 and 65535")
    payload = bytes((slave_address, WRITE_SINGLE_REGISTER))
    payload += register_address.to_bytes(2, byteorder="big")
    payload += value.to_bytes(2, byteorder="big")
    return append_crc(payload)


def parse_write_single_register_response(
    frame: bytes,
    *,
    expected_slave_address: int,
    expected_register_address: int,
    expected_value: int,
) -> None:
    """Validate the exact echo returned for function 0x06."""
    validate_crc(frame)
    if frame[0] == expected_slave_address and frame[1] == (
        WRITE_SINGLE_REGISTER | 0x80
    ):
        if len(frame) != 5:
            raise ProtocolError("Malformed Modbus exception response")
        raise ModbusExceptionResponse(WRITE_SINGLE_REGISTER, frame[2])
    expected = build_write_single_register_request(
        expected_slave_address,
        expected_register_address,
        expected_value,
    )
    if frame != expected:
        raise ProtocolError(
            "Write response does not exactly echo the requested slave, "
            "register, and value"
        )


def parse_read_holding_registers_response(
    frame: bytes,
    *,
    expected_slave_address: int,
    expected_count: int,
) -> tuple[int, ...]:
    """Validate and decode a Modbus RTU function 0x03 response."""
    _validate_slave_address(expected_slave_address)
    if not 1 <= expected_count <= 125:
        raise ValueError("expected_count must be between 1 and 125")

    validate_crc(frame)
    if frame[0] != expected_slave_address:
        raise ProtocolError(
            f"Response slave 0x{frame[0]:02X} does not match "
            f"request slave 0x{expected_slave_address:02X}"
        )

    function_code = frame[1]
    if function_code == (READ_HOLDING_REGISTERS | 0x80):
        if len(frame) != 5:
            raise ProtocolError("Malformed Modbus exception response")
        raise ModbusExceptionResponse(READ_HOLDING_REGISTERS, frame[2])
    if function_code != READ_HOLDING_REGISTERS:
        raise ProtocolError(f"Unexpected function code 0x{function_code:02X}")

    byte_count = frame[2]
    expected_byte_count = expected_count * 2
    if byte_count != expected_byte_count:
        raise ProtocolError(
            f"Response contains {byte_count} data bytes; expected {expected_byte_count}"
        )

    expected_length = 3 + byte_count + 2
    if len(frame) != expected_length:
        raise ProtocolError(
            f"Response length is {len(frame)} bytes; expected {expected_length}"
        )

    data = frame[3:-2]
    return tuple(
        int.from_bytes(data[offset : offset + 2], byteorder="big")
        for offset in range(0, len(data), 2)
    )

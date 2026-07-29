"""Default-deny request safety for live transports."""

from .crc import crc16_modbus
from .exceptions import UnsafeRequestError

READ_HOLDING_REGISTERS = 0x03
VENDOR_FUNCTION = 0x41
QUERY_LABEL_METADATA_SUBFUNCTION = 0x05
READ_LABEL_CHUNK_SUBFUNCTION = 0x06
ELECTRICAL_LABEL_OBJECT = 0x04


def ensure_read_only_request(request: bytes) -> None:
    """Permit register reads and the exact electronic-label chunk read."""
    if len(request) < 2:
        raise UnsafeRequestError("RTU request is too short")
    if request[1] == READ_HOLDING_REGISTERS:
        return
    if request[1] == VENDOR_FUNCTION:
        valid_label_query = (
            len(request) == 7
            and request[2:5]
            == bytes(
                (
                    QUERY_LABEL_METADATA_SUBFUNCTION,
                    0x01,
                    ELECTRICAL_LABEL_OBJECT,
                )
            )
        )
        valid_chunk_read = (
            len(request) == 9
            and request[2:5]
            == bytes(
                (
                    READ_LABEL_CHUNK_SUBFUNCTION,
                    0x03,
                    ELECTRICAL_LABEL_OBJECT,
                )
            )
        )
        if (
            (valid_label_query or valid_chunk_read)
            and int.from_bytes(request[-2:], "little")
            == crc16_modbus(request[:-2])
        ):
            return
    raise UnsafeRequestError(
        f"Function 0x{request[1]:02X} or request shape is blocked by "
        "the read-only transport"
    )

"""Read and parse Huawei vendor-function electronic-label frames."""

from collections.abc import Iterable

from .crc import append_crc, validate_crc
from .exceptions import ModbusExceptionResponse, ProtocolError
from .models import ElectricalLabel

VENDOR_FUNCTION = 0x41
QUERY_LABEL_METADATA_SUBFUNCTION = 0x05
READ_LABEL_CHUNK_SUBFUNCTION = 0x06
ELECTRICAL_LABEL_OBJECT = 0x04
ELECTRICAL_LABEL_LAST_CHUNK = 0x000A
ELECTRICAL_LABEL_CHUNK_SIZE = 64


def build_query_label_metadata_request(slave_address: int) -> bytes:
    """Build the read-only electronic-label length/chunk-size query."""
    if not 1 <= slave_address <= 247:
        raise ValueError("slave_address must be between 1 and 247")
    return append_crc(
        bytes(
            (
                slave_address,
                VENDOR_FUNCTION,
                QUERY_LABEL_METADATA_SUBFUNCTION,
                0x01,
                ELECTRICAL_LABEL_OBJECT,
            )
        )
    )


def _validate_vendor_response(
    frame: bytes,
    *,
    expected_slave_address: int | None,
    expected_subfunction: int,
) -> bytes:
    """Validate a common Huawei vendor-response envelope."""
    validate_crc(frame)
    if len(frame) < 5:
        raise ProtocolError("Huawei vendor-function response is too short")
    if (
        expected_slave_address is not None
        and frame[0] != expected_slave_address
    ):
        raise ProtocolError(
            f"Response slave 0x{frame[0]:02X} does not match "
            f"request slave 0x{expected_slave_address:02X}"
        )
    if frame[1] == (VENDOR_FUNCTION | 0x80):
        if len(frame) != 5:
            raise ProtocolError("Malformed Huawei vendor exception response")
        raise ModbusExceptionResponse(VENDOR_FUNCTION, frame[2])
    if frame[1] != VENDOR_FUNCTION:
        raise ProtocolError("Not a Huawei vendor-function response")
    if frame[2] != expected_subfunction:
        raise ProtocolError(f"Unexpected vendor subfunction 0x{frame[2]:02X}")
    payload_length = frame[3]
    if len(frame) != payload_length + 6:
        raise ProtocolError("Vendor response length does not match its length byte")
    return frame[4:-2]


def parse_label_metadata_response(
    frame: bytes,
    *,
    expected_slave_address: int | None = None,
) -> tuple[int, int]:
    """Return the electronic-label archive length and chunk size."""
    payload = _validate_vendor_response(
        frame,
        expected_slave_address=expected_slave_address,
        expected_subfunction=QUERY_LABEL_METADATA_SUBFUNCTION,
    )
    if len(payload) != 6 or payload[0] != ELECTRICAL_LABEL_OBJECT:
        raise ProtocolError("Not an electronic-label metadata response")
    status = int.from_bytes(payload[1:3], "big")
    if status != 0:
        raise ProtocolError(
            f"Electronic-label metadata returned status 0x{status:04X}"
        )
    total_length = int.from_bytes(payload[3:5], "big")
    chunk_size = payload[5]
    if total_length <= 0 or chunk_size <= 0:
        raise ProtocolError("Electronic-label metadata has an invalid size")
    return total_length, chunk_size


def build_read_label_chunk_request(slave_address: int, index: int) -> bytes:
    """Build one read-only ``0x41/0x06`` electronic-label chunk request."""
    if not 1 <= slave_address <= 247:
        raise ValueError("slave_address must be between 1 and 247")
    if not 0 <= index <= 0xFFFF:
        raise ValueError("index must be between 0 and 65535")
    payload = bytes(
        (
            slave_address,
            VENDOR_FUNCTION,
            READ_LABEL_CHUNK_SUBFUNCTION,
            0x03,
            ELECTRICAL_LABEL_OBJECT,
        )
    )
    payload += index.to_bytes(2, "big")
    return append_crc(payload)


def parse_label_chunk(
    frame: bytes,
    *,
    expected_slave_address: int | None = None,
    expected_index: int | None = None,
) -> tuple[int, bytes]:
    """Parse one ``0x41/0x06`` response into its index and data bytes."""
    payload = _validate_vendor_response(
        frame,
        expected_slave_address=expected_slave_address,
        expected_subfunction=READ_LABEL_CHUNK_SUBFUNCTION,
    )
    if len(payload) < 3 or payload[0] != ELECTRICAL_LABEL_OBJECT:
        raise ProtocolError("Not an electronic-label chunk")
    index = int.from_bytes(payload[1:3], "big")
    if expected_index is not None and index != expected_index:
        raise ProtocolError(
            f"Electronic-label chunk index {index} does not match "
            f"requested index {expected_index}"
        )
    data = payload[3:]
    if len(data) > ELECTRICAL_LABEL_CHUNK_SIZE:
        raise ProtocolError("Electronic-label chunk exceeds 64 data bytes")
    return index, data


def parse_electrical_label(frames: Iterable[bytes]) -> ElectricalLabel:
    """Assemble captured label chunks without sending anything to a battery."""
    chunks: dict[int, bytes] = {}
    for frame in frames:
        index, data = parse_label_chunk(frame)
        chunks[index] = data
    if not chunks:
        raise ProtocolError("No electronic-label chunks supplied")
    expected = set(range(max(chunks) + 1))
    if set(chunks) != expected:
        raise ProtocolError("Electronic-label chunks are not contiguous")

    raw = b"".join(chunks[index] for index in sorted(chunks)).rstrip(b"\x00")
    text = raw.decode("ascii", errors="replace")
    values: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key.removeprefix("/$").strip()] = value.strip()
    return ElectricalLabel(text=text, values=values)

"""The default live transport must not send control frames."""

import pytest

from huawei_esm48100.elabel import (
    build_query_label_metadata_request,
    build_read_label_chunk_request,
)
from huawei_esm48100.exceptions import UnsafeRequestError
from huawei_esm48100.safety import ensure_read_only_request


def test_allows_read_holding_registers() -> None:
    ensure_read_only_request(bytes.fromhex("D6 03 00 00 00 01 96 2D"))


def test_allows_exact_electronic_label_chunk_read() -> None:
    ensure_read_only_request(build_query_label_metadata_request(0xD6))
    ensure_read_only_request(build_read_label_chunk_request(0xD6, 0))


@pytest.mark.parametrize("function", [0x06, 0x10, 0x42])
def test_blocks_write_and_unknown_functions(function: int) -> None:
    with pytest.raises(UnsafeRequestError):
        ensure_read_only_request(bytes((0xD6, function, 0, 0)))


@pytest.mark.parametrize(
    "vendor_request",
    [
        bytes.fromhex("D6 41 0C 01 04 B9 BE"),
        bytes.fromhex("D6 41 06 03 05 00 00 6B C9"),
        bytes.fromhex("D6 41 05 01 05 A8 7C"),
    ],
)
def test_blocks_other_vendor_private_requests(vendor_request: bytes) -> None:
    with pytest.raises(UnsafeRequestError):
        ensure_read_only_request(vendor_request)

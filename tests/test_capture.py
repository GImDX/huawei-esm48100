"""Device Monitoring Studio export parsing tests."""

from huawei_esm48100.capture import (
    CaptureDirection,
    parse_data_view,
    split_rtu_frames,
)


def test_does_not_parse_printable_preview_as_hex() -> None:
    text = (
        "000001: 2026-07-26 00:00:00.0000000 +0.0000001\n\n"
        " D6 03 0E 00 00 00 00 00 00 00 00 00 00 00 00 00   ................\n"
        " 00 00 00                                           00\n"
    )
    record = parse_data_view(text)[0]
    assert len(record.data) == 19


def test_splits_concatenated_scan_requests() -> None:
    data = bytes.fromhex(
        "D8 03 00 00 00 01 97 03 "
        "D9 03 00 00 00 01 96 D2"
    )
    frames, unrecognized = split_rtu_frames(data, CaptureDirection.REQUEST)
    assert len(frames) == 2
    assert unrecognized == b""

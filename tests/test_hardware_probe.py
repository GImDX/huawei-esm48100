"""Tests for the unified read-only hardware probe."""

from datetime import UTC, datetime

import pytest

from huawei_esm48100.transports import SerialRtuTransport, TcpRtuTransport
from scripts.hardware_probe import (
    _connection_details,
    _create_transport,
    _json_default,
    _parser,
    _probe_settings,
)


def test_serial_transport_remains_the_default() -> None:
    args = _parser().parse_args(["--port", "COM4"])

    transport = _create_transport(args)

    assert isinstance(transport, SerialRtuTransport)
    assert transport.port == "COM4"
    assert _connection_details(args)["endpoint"] == "COM4"


def test_creates_transparent_tcp_transport() -> None:
    args = _parser().parse_args(
        [
            "--transport",
            "tcp",
            "--host",
            "192.0.2.10",
            "--tcp-port",
            "1145",
        ]
    )

    transport = _create_transport(args)

    assert isinstance(transport, TcpRtuTransport)
    assert transport.host == "192.0.2.10"
    assert transport.port == 1145
    assert _connection_details(args) == {
        "transport": "tcp",
        "endpoint": "192.0.2.10:1145",
        "host": "192.0.2.10",
        "tcp_port": 1145,
    }


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ([], "--port is required"),
        (["--transport", "tcp"], "--host is required"),
    ],
)
def test_requires_endpoint_for_selected_transport(
    arguments: list[str],
    message: str,
) -> None:
    args = _parser().parse_args(arguments)

    with pytest.raises(SystemExit, match=message):
        _create_transport(args)


def test_json_encoder_handles_transport_diagnostics_values() -> None:
    timestamp = datetime(2026, 7, 29, tzinfo=UTC)

    assert _json_default(bytes.fromhex("D6 03")) == "d6 03"
    assert _json_default(timestamp) == timestamp.isoformat()


def test_probe_settings_are_preserved_in_output_metadata() -> None:
    args = _parser().parse_args(
        [
            "--transport",
            "tcp",
            "--host",
            "192.0.2.10",
            "--tcp-port",
            "1145",
            "--timeout",
            "0.5",
            "--recovery-timeout",
            "60",
            "--retry-delay",
            "0.1",
            "--idle-seconds",
            "0",
            "--rounds",
            "100",
            "--interval",
            "0.5",
            "--pack-sum-tolerance",
            "0.1",
        ]
    )

    assert _probe_settings(args) == {
        "timeout": 0.5,
        "recovery_timeout": 60.0,
        "retry_delay": 0.1,
        "idle_seconds": 0.0,
        "rounds": 100,
        "interval": 0.5,
        "pack_sum_tolerance": 0.1,
    }

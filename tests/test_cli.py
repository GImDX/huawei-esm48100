"""Tests for command-line discovery behavior."""

from collections import Counter

from huawei_esm48100.cli import _parser, main
from huawei_esm48100.crc import append_crc
from huawei_esm48100.exceptions import EsmConnectionError
from huawei_esm48100.transports.base import RtuTransport, TransportDiagnostics


class SleepingBusTransport(RtuTransport):
    """Respond only after each simulated battery has seen enough wake reads."""

    def __init__(self) -> None:
        self.attempts: Counter[int] = Counter()
        self.wake_after = {0xD6: 3, 0xD7: 2}
        self.diagnostics = TransportDiagnostics()

    async def transact(self, request: bytes) -> bytes:
        address = request[0]
        self.attempts[address] += 1
        self.diagnostics.last_tx_frame = request
        self.diagnostics.last_rx_frame = None
        if self.attempts[address] < self.wake_after[address]:
            raise EsmConnectionError("sleeping")

        response = append_crc(
            bytes((address, 0x03, 0x02, 0x00, address - 0xD6))
        )
        self.diagnostics.last_rx_frame = response
        return response

    async def close(self) -> None:
        return None


def test_scan_uses_short_response_timeout_by_default() -> None:
    args = _parser().parse_args(
        ["scan", "--transport", "serial", "--port", "COM4"]
    )

    assert args.timeout == 0.5
    assert args.scan_interval == 3.0


def test_scan_round_robins_until_sleeping_batteries_respond(
    monkeypatch,
    capsys,
) -> None:
    transport = SleepingBusTransport()
    monkeypatch.setattr(
        "huawei_esm48100.cli._create_transport",
        lambda args: transport,
    )

    result = main(
        [
            "scan",
            "--transport",
            "serial",
            "--port",
            "COM4",
            "--addresses",
            "0xD6,0xD7",
            "--recovery-timeout",
            "1",
            "--scan-interval",
            "0",
            "--raw",
        ]
    )

    output = capsys.readouterr().out
    assert result == 0
    assert transport.attempts == Counter({0xD6: 3, 0xD7: 2})
    assert "0xD6: online, 0x0000=0x0000, attempts=3" in output
    assert "0xD7: online, 0x0000=0x0001, attempts=2" in output
    assert "Summary: scanned=2, found=2, attempts=5" in output


def test_scan_paces_retry_rounds(monkeypatch, capsys) -> None:
    transport = SleepingBusTransport()
    delays: list[float] = []

    async def record_sleep(delay: float) -> None:
        delays.append(delay)

    monkeypatch.setattr(
        "huawei_esm48100.cli._create_transport",
        lambda args: transport,
    )
    monkeypatch.setattr("huawei_esm48100.cli.asyncio.sleep", record_sleep)

    result = main(
        [
            "scan",
            "--transport",
            "serial",
            "--port",
            "COM4",
            "--addresses",
            "0xD6,0xD7",
            "--recovery-timeout",
            "60",
            "--scan-interval",
            "3",
        ]
    )

    capsys.readouterr()
    assert result == 0
    assert len(delays) == 2
    assert all(2.9 < delay <= 3 for delay in delays)

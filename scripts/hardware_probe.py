"""Run a read-only, repeatable hardware probe against an ESM-48100 bus."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from dataclasses import asdict
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from time import monotonic
from typing import Any

from huawei_esm48100 import EsmClient
from huawei_esm48100.transports import SerialRtuTransport, TcpRtuTransport

ProbeTransport = SerialRtuTransport | TcpRtuTransport


def _integer(value: str) -> int:
    return int(value, 0)


def _addresses(value: str) -> tuple[int, ...]:
    addresses = tuple(_integer(part.strip()) for part in value.split(","))
    if not addresses or any(not 1 <= address <= 247 for address in addresses):
        raise argparse.ArgumentTypeError("addresses must be between 1 and 247")
    return addresses


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Keep one transport connection open, test read-only wake recovery, "
            "and collect repeated full snapshots."
        )
    )
    parser.add_argument(
        "--transport",
        choices=("serial", "tcp"),
        default="serial",
    )
    parser.add_argument("--port", help="local serial port")
    parser.add_argument("--host", help="transparent TCP serial server host")
    parser.add_argument("--tcp-port", type=int, default=5020)
    parser.add_argument("--addresses", type=_addresses, default=(0xD6, 0xD7))
    parser.add_argument("--baudrate", type=int, default=9600)
    parser.add_argument("--parity", choices=("N", "E", "O"), default="N")
    parser.add_argument("--stopbits", type=int, choices=(1, 2), default=1)
    parser.add_argument("--timeout", type=float, default=3.0)
    parser.add_argument("--connect-delay", type=float, default=2.0)
    parser.add_argument("--recovery-timeout", type=float, default=60.0)
    parser.add_argument("--retry-delay", type=float, default=0.1)
    parser.add_argument("--idle-seconds", type=float, default=300.0)
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--interval", type=float, default=3.0)
    parser.add_argument("--pack-sum-tolerance", type=float, default=0.1)
    parser.add_argument("--output-dir", type=Path, default=Path.cwd())
    return parser


def _json_default(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.hex(" ")
    if isinstance(value, Enum):
        return str(value.value)
    raise TypeError(f"Cannot encode {type(value).__name__}")


def _create_transport(args: argparse.Namespace) -> ProbeTransport:
    if args.transport == "serial":
        if not args.port:
            raise SystemExit("--port is required for serial transport")
        return SerialRtuTransport(
            args.port,
            baudrate=args.baudrate,
            parity=args.parity,
            stopbits=args.stopbits,
            timeout=args.timeout,
            connect_delay=args.connect_delay,
        )

    if not args.host:
        raise SystemExit("--host is required for tcp transport")
    return TcpRtuTransport(
        args.host,
        args.tcp_port,
        timeout=args.timeout,
    )


def _connection_details(args: argparse.Namespace) -> dict[str, Any]:
    if args.transport == "serial":
        return {
            "transport": "serial",
            "endpoint": args.port,
            "port": args.port,
            "baudrate": args.baudrate,
            "parity": args.parity,
            "stopbits": args.stopbits,
        }
    return {
        "transport": "tcp",
        "endpoint": f"{args.host}:{args.tcp_port}",
        "host": args.host,
        "tcp_port": args.tcp_port,
    }


def _probe_settings(args: argparse.Namespace) -> dict[str, Any]:
    settings = {
        "timeout": args.timeout,
        "recovery_timeout": args.recovery_timeout,
        "retry_delay": args.retry_delay,
        "idle_seconds": args.idle_seconds,
        "rounds": args.rounds,
        "interval": args.interval,
        "pack_sum_tolerance": args.pack_sum_tolerance,
    }
    if args.transport == "serial":
        settings["connect_delay"] = args.connect_delay
    return settings


def _write_record(stream: Any, record: dict[str, Any]) -> None:
    record = {"timestamp": datetime.now(UTC), **record}
    stream.write(
        json.dumps(
            record,
            default=_json_default,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n"
    )
    stream.flush()


def _snapshot_checks(
    snapshot: Any,
    *,
    pack_sum_tolerance: float,
) -> tuple[dict[str, bool], dict[str, float | None]]:
    cell_voltages = [
        value for value in snapshot.cell_voltages_v if value is not None
    ]
    cell_sum = round(sum(cell_voltages), 3)
    pack_sum_error = (
        None
        if snapshot.pack_voltage_v is None
        else round(abs(snapshot.pack_voltage_v - cell_sum), 3)
    )
    checks = {
        "cell_count_is_15": snapshot.cell_count == 15,
        "temperature_count_matches": (
            len(snapshot.cell_temperatures_c) == snapshot.cell_count
        ),
        "voltage_count_matches": (
            len(snapshot.cell_voltages_v) == snapshot.cell_count
        ),
        "all_cell_voltages_valid": (
            len(cell_voltages) == snapshot.cell_count
        ),
        "pack_matches_cell_sum": (
            pack_sum_error is not None
            and pack_sum_error <= pack_sum_tolerance
        ),
        "alarm_word_count_is_5": len(snapshot.alarm_words) == 5,
        "bar_code_present": bool(snapshot.bar_code),
        "electrical_label_present": bool(snapshot.electrical_label_text),
        "bar_code_matches_label": (
            snapshot.bar_code is not None
            and snapshot.electrical_label_text is not None
            and f"BarCode={snapshot.bar_code}" in snapshot.electrical_label_text
        ),
    }
    measurements = {
        "cell_sum_v": cell_sum,
        "pack_sum_error_v": pack_sum_error,
        "cell_voltage_delta_v": snapshot.cell_voltage_delta_v,
    }
    return checks, measurements


async def _run(args: argparse.Namespace) -> int:
    if args.idle_seconds < 0 or args.interval < 0:
        raise SystemExit("idle and interval values must not be negative")
    if args.rounds <= 0:
        raise SystemExit("--rounds must be greater than zero")
    if args.pack_sum_tolerance < 0:
        raise SystemExit("--pack-sum-tolerance must not be negative")

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    jsonl_path = output_dir / f"hardware-probe-{timestamp}.jsonl"
    log_path = output_dir / f"hardware-probe-{timestamp}.log"

    logging.basicConfig(
        filename=log_path,
        filemode="w",
        level=logging.DEBUG,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        force=True,
    )

    transport = _create_transport(args)
    connection_details = _connection_details(args)
    probe_settings = _probe_settings(args)
    clients = {
        address: EsmClient(
            transport,
            address,
            request_retries=2,
            retry_delay=args.retry_delay,
            recovery_timeout=args.recovery_timeout,
        )
        for address in args.addresses
    }
    active_clients: dict[int, EsmClient] = {}
    failures = 0

    print(
        f"Opening {args.transport} transport "
        f"{connection_details['endpoint']}..."
    )
    with jsonl_path.open("w", encoding="utf-8", newline="\n") as output:
        try:
            await transport.connect()
            print("Transport opened.")
            _write_record(
                output,
                {
                    "event": "connected",
                    **connection_details,
                    "addresses": [
                        f"0x{address:02X}" for address in args.addresses
                    ],
                    "idle_seconds": args.idle_seconds,
                    "settings": probe_settings,
                },
            )

            if args.idle_seconds:
                print(
                    "Holding transport open without traffic for "
                    f"{args.idle_seconds:g} seconds..."
                )
                await asyncio.sleep(args.idle_seconds)

            for address, client in clients.items():
                attempts_before = client.diagnostics.wake_attempts
                started = monotonic()
                try:
                    await client.ensure_awake(force=True)
                except Exception as err:
                    failures += 1
                    elapsed = monotonic() - started
                    attempts = (
                        client.diagnostics.wake_attempts - attempts_before
                    )
                    print(
                        f"0x{address:02X} wake FAILED: {elapsed:.3f}s, "
                        f"attempts={attempts}, {type(err).__name__}: {err}"
                    )
                    _write_record(
                        output,
                        {
                            "event": "wake",
                            "slave_address": address,
                            "ok": False,
                            "elapsed_seconds": elapsed,
                            "attempts": attempts,
                            "error_type": type(err).__name__,
                            "error": str(err),
                        },
                    )
                    continue

                elapsed = monotonic() - started
                attempts = client.diagnostics.wake_attempts - attempts_before
                active_clients[address] = client
                print(
                    f"0x{address:02X} wake OK: {elapsed:.3f}s, "
                    f"attempts={attempts}"
                )
                _write_record(
                    output,
                    {
                        "event": "wake",
                        "slave_address": address,
                        "ok": True,
                        "elapsed_seconds": elapsed,
                        "attempts": attempts,
                        "response_value": (
                            None
                            if transport.diagnostics.last_rx_frame is None
                            else int.from_bytes(
                                transport.diagnostics.last_rx_frame[3:5],
                                "big",
                            )
                        ),
                    },
                )

            for round_number in range(1, args.rounds + 1):
                print(f"\nRound {round_number}/{args.rounds}")
                for address, client in active_clients.items():
                    started = monotonic()
                    try:
                        snapshot = await client.read_snapshot()
                    except Exception as err:
                        failures += 1
                        elapsed = monotonic() - started
                        print(
                            f"0x{address:02X}: FAILED after {elapsed:.3f}s, "
                            f"{type(err).__name__}: {err}"
                        )
                        _write_record(
                            output,
                            {
                                "event": "snapshot",
                                "round": round_number,
                                "slave_address": address,
                                "ok": False,
                                "elapsed_seconds": elapsed,
                                "error_type": type(err).__name__,
                                "error": str(err),
                            },
                        )
                        continue

                    elapsed = monotonic() - started
                    checks, measurements = _snapshot_checks(
                        snapshot,
                        pack_sum_tolerance=args.pack_sum_tolerance,
                    )
                    checks_ok = all(checks.values())
                    if not checks_ok:
                        failures += 1
                    print(
                        f"0x{address:02X}: "
                        f"bus={snapshot.bus_voltage_v}V, "
                        f"pack={snapshot.pack_voltage_v}V, "
                        f"bar_code={snapshot.bar_code}, "
                        f"cells={snapshot.cell_count}, "
                        f"cell_sum={measurements['cell_sum_v']}V, "
                        f"delta={measurements['cell_voltage_delta_v']}V, "
                        f"time={elapsed:.3f}s, "
                        f"checks={'OK' if checks_ok else 'FAILED'}"
                    )
                    _write_record(
                        output,
                        {
                            "event": "snapshot",
                            "round": round_number,
                            "slave_address": address,
                            "ok": checks_ok,
                            "elapsed_seconds": elapsed,
                            "checks": checks,
                            "measurements": measurements,
                            "snapshot": asdict(snapshot),
                        },
                    )

                if round_number < args.rounds and args.interval:
                    await asyncio.sleep(args.interval)

            summary = {
                "event": "summary",
                "failures": failures,
                **connection_details,
                "addresses": [
                    f"0x{address:02X}" for address in args.addresses
                ],
                "settings": probe_settings,
                "transport_diagnostics": asdict(transport.diagnostics),
                "client_diagnostics": {
                    f"0x{address:02X}": asdict(client.diagnostics)
                    for address, client in clients.items()
                },
            }
            _write_record(output, summary)
        finally:
            await transport.close()

    print(f"\nResults: {jsonl_path}")
    print(f"Raw log: {log_path}")
    print(f"Failures: {failures}")
    return 0 if failures == 0 else 1


def main() -> int:
    """Run the hardware probe."""
    args = _parser().parse_args()
    try:
        return asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())

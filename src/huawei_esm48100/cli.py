"""Command-line raw register reader."""

import argparse
import asyncio
import json
import logging
from collections.abc import Sequence
from typing import Any

from .capture import CaptureDirection, load_data_view, split_rtu_frames
from .client import EsmClient
from .exceptions import EsmError
from .registers import DEFAULT_SCAN_ADDRESSES
from .transports import SerialRtuTransport, TcpRtuTransport


def _integer(value: str) -> int:
    return int(value, 0)


def _addresses(value: str) -> tuple[int, ...]:
    addresses = tuple(_integer(part.strip()) for part in value.split(","))
    if not addresses or any(not 1 <= address <= 247 for address in addresses):
        raise argparse.ArgumentTypeError("addresses must be between 1 and 247")
    return addresses


def _add_transport_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--transport", choices=("serial", "tcp"), required=True)
    parser.add_argument("--port", help="local serial port")
    parser.add_argument("--baudrate", type=int, default=9600)
    parser.add_argument("--parity", choices=("N", "E", "O"), default="N")
    parser.add_argument("--host", help="transparent TCP gateway host")
    parser.add_argument("--tcp-port", type=int, default=5020)
    parser.add_argument(
        "--timeout",
        type=float,
        default=3.0,
        help=(
            "per-request response timeout in seconds "
            "(read default: 3; scan default: 0.5)"
        ),
    )
    parser.add_argument("--connect-delay", type=float, default=2.0)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--retry-delay", type=float, default=0.1)
    parser.add_argument("--recovery-timeout", type=float, default=60.0)
    parser.add_argument("--keepalive-interval", type=float, default=20.0)
    parser.add_argument("--debug", action="store_true")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="esm48100")
    subparsers = parser.add_subparsers(dest="command", required=True)

    read = subparsers.add_parser("read", help="read raw holding registers")
    _add_transport_arguments(read)
    read.add_argument("--slave", type=_integer, required=True)
    read.add_argument("--register", type=_integer, required=True)
    read.add_argument("--count", type=int, required=True)
    read.add_argument(
        "--repeat",
        type=int,
        default=1,
        help="number of reads; 0 repeats until interrupted",
    )
    read.add_argument("--interval", type=float, default=3.0)
    read.add_argument("--no-wake", action="store_true")
    read.add_argument("--raw", action="store_true", help="include raw TX/RX frames")
    read.add_argument(
        "--json",
        action="store_true",
        help="emit one JSON object per read",
    )

    scan = subparsers.add_parser("scan", help="probe battery slave addresses")
    _add_transport_arguments(scan)
    scan.add_argument(
        "--addresses",
        type=_addresses,
        default=DEFAULT_SCAN_ADDRESSES,
        help="comma-separated addresses; defaults to D6-DD and E0-E7",
    )
    scan.add_argument(
        "--scan-interval",
        type=float,
        default=3.0,
        help="minimum seconds between the start of retry rounds (default: 3)",
    )
    scan.add_argument("--raw", action="store_true", help="include raw TX/RX frames")
    scan.set_defaults(timeout=0.5)

    capture = subparsers.add_parser(
        "decode-capture",
        help="decode a Device Monitoring Studio data-view export offline",
    )
    capture.add_argument("file")
    capture.add_argument(
        "--direction",
        choices=tuple(CaptureDirection),
        type=CaptureDirection,
        required=True,
    )
    return parser


def _create_transport(args: argparse.Namespace) -> SerialRtuTransport | TcpRtuTransport:
    if args.transport == "serial":
        if not args.port:
            raise SystemExit("--port is required for serial transport")
        return SerialRtuTransport(
            args.port,
            baudrate=args.baudrate,
            parity=args.parity,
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


def _create_client(
    transport: SerialRtuTransport | TcpRtuTransport,
    slave_address: int,
    args: argparse.Namespace,
) -> EsmClient:
    return EsmClient(
        transport,
        slave_address,
        request_retries=args.retries,
        retry_delay=args.retry_delay,
        recovery_timeout=args.recovery_timeout,
        keepalive_interval=args.keepalive_interval,
    )


def _frame_hex(frame: bytes | None) -> str | None:
    return None if frame is None else frame.hex(" ")


def _read_result(
    *,
    block: Any,
    transport: SerialRtuTransport | TcpRtuTransport,
) -> dict[str, Any]:
    addresses = tuple(
        block.start_address + offset for offset in range(len(block.values))
    )
    return {
        "slave": f"0x{block.slave_address:02X}",
        "start_address": f"0x{block.start_address:04X}",
        "requested_count": len(block.values),
        "received_count": len(block.values),
        "first_address": f"0x{addresses[0]:04X}",
        "last_address": f"0x{addresses[-1]:04X}",
        "addresses_contiguous": addresses
        == tuple(range(addresses[0], addresses[0] + len(addresses))),
        "registers": [
            {
                "address": f"0x{address:04X}",
                "hex": f"0x{value:04X}",
                "value": value,
            }
            for address, value in zip(addresses, block.values, strict=True)
        ],
        "tx": _frame_hex(transport.diagnostics.last_tx_frame),
        "rx": _frame_hex(transport.diagnostics.last_rx_frame),
    }


async def _run_read(args: argparse.Namespace) -> int:
    if args.repeat < 0:
        raise SystemExit("--repeat must not be negative")
    if args.interval < 0:
        raise SystemExit("--interval must not be negative")

    transport = _create_transport(args)

    try:
        client = _create_client(transport, args.slave, args)
        if not args.no_wake:
            await client.ensure_awake()

        iteration = 0
        while args.repeat == 0 or iteration < args.repeat:
            block = await client.read_raw_block(args.register, args.count)
            result = _read_result(block=block, transport=transport)
            if args.json:
                print(json.dumps(result, ensure_ascii=False))
            else:
                if args.repeat != 1:
                    print(f"Read {iteration + 1}")
                for register in result["registers"]:
                    print(
                        f"{register['address']}: {register['hex']} "
                        f"({register['value']})"
                    )
                print(
                    "Summary: "
                    f"requested_count={args.count}, "
                    f"received_count={result['received_count']}, "
                    f"range={result['first_address']}..{result['last_address']}, "
                    f"contiguous={str(result['addresses_contiguous']).lower()}"
                )
                if args.raw:
                    print(f"TX: {result['tx']}")
                    print(f"RX: {result['rx']}")
            iteration += 1
            if (args.repeat == 0 or iteration < args.repeat) and args.interval:
                await asyncio.sleep(args.interval)
    finally:
        await transport.close()
    return 0


async def _run_scan(args: argparse.Namespace) -> int:
    if args.scan_interval < 0:
        raise SystemExit("--scan-interval must not be negative")

    transport = _create_transport(args)
    clients = {
        address: _create_client(transport, address, args)
        for address in args.addresses
    }
    pending = set(args.addresses)
    found: dict[int, int] = {}
    attempts = dict.fromkeys(args.addresses, 0)
    last_errors: dict[int, EsmError] = {}
    loop = asyncio.get_running_loop()
    deadline = loop.time() + args.recovery_timeout
    first_round = True

    try:
        while pending and (first_round or loop.time() < deadline):
            round_started = loop.time()
            for address in args.addresses:
                if address not in pending:
                    continue
                if not first_round and loop.time() >= deadline:
                    break

                attempts[address] += 1
                try:
                    values = await clients[address].read_holding_registers(
                        0x0000,
                        1,
                        retries=0,
                    )
                except EsmError as err:
                    last_errors[address] = err
                    continue

                found[address] = values[0]
                pending.remove(address)
                line = (
                    f"0x{address:02X}: online, 0x0000=0x{values[0]:04X}, "
                    f"attempts={attempts[address]}"
                )
                if args.raw:
                    line += (
                        f", TX={_frame_hex(transport.diagnostics.last_tx_frame)}, "
                        f"RX={_frame_hex(transport.diagnostics.last_rx_frame)}"
                    )
                print(line)

            first_round = False
            if pending and loop.time() < deadline:
                round_elapsed = loop.time() - round_started
                delay = min(
                    max(0.0, args.scan_interval - round_elapsed),
                    max(0.0, deadline - loop.time()),
                )
                if delay:
                    await asyncio.sleep(delay)
    finally:
        await transport.close()

    for address in args.addresses:
        if address in found:
            continue
        err = last_errors.get(address)
        error_name = type(err).__name__ if err is not None else "no attempt"
        print(
            f"0x{address:02X}: no response after {attempts[address]} "
            f"attempt(s) ({error_name})"
        )

    found_addresses = tuple(
        address for address in args.addresses if address in found
    )
    print(
        "Summary: "
        f"scanned={len(args.addresses)}, found={len(found_addresses)}, "
        f"attempts={sum(attempts.values())}, "
        "addresses="
        f"{','.join(f'0x{address:02X}' for address in found_addresses) or 'none'}"
    )
    return 0 if found else 1


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command-line client."""
    args = _parser().parse_args(argv)
    if getattr(args, "debug", False):
        logging.basicConfig(level=logging.DEBUG)
    if args.command == "read":
        return asyncio.run(_run_read(args))
    if args.command == "scan":
        return asyncio.run(_run_scan(args))
    if args.command == "decode-capture":
        for record in load_data_view(args.file):
            frames, unrecognized = split_rtu_frames(record.data, args.direction)
            print(
                json.dumps(
                    {
                        "packet": record.packet_number,
                        "timestamp": record.timestamp,
                        "frames": [frame.hex(" ") for frame in frames],
                        "unrecognized": unrecognized.hex(" "),
                    }
                )
            )
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Transport interfaces and shared RTU stream framing."""

import asyncio
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from typing import Any

from ..crc import crc16_modbus
from ..exceptions import EsmConnectionError, ProtocolError
from ..safety import ensure_read_only_request

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class TransportDiagnostics:
    """Mutable counters and the most recent frames for one transport."""

    requests: int = 0
    responses: int = 0
    timeouts: int = 0
    connection_errors: int = 0
    framing_errors: int = 0
    discarded_bytes: int = 0
    discarded_frames: int = 0
    reconnects: int = 0
    last_tx_frame: bytes | None = None
    last_rx_frame: bytes | None = None
    last_success_at: datetime | None = None


class RtuTransport(ABC):
    """A transport carrying complete Modbus RTU frames."""

    @abstractmethod
    async def transact(self, request: bytes) -> bytes:
        """Send one request and return one complete RTU response."""

    @abstractmethod
    async def close(self) -> None:
        """Close the underlying connection."""

    async def recover(self) -> int:
        """Discard unread input after a malformed response, if supported."""
        return 0


class StreamRtuTransport(RtuTransport):
    """Shared request serialization and response framing for stream transports."""

    def __init__(
        self,
        *,
        timeout: float = 2.0,
        connect_timeout: float | None = None,
        allow_unsafe_requests: bool = False,
        connect_delay: float = 0.0,
        inter_frame_delay: float = 0.0,
        silence_interval: float = 0.05,
        drain_timeout: float = 0.5,
    ) -> None:
        """Initialize the stream transport."""
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")
        if connect_timeout is not None and connect_timeout <= 0:
            raise ValueError("connect_timeout must be greater than zero")
        if connect_delay < 0:
            raise ValueError("connect_delay must not be negative")
        if inter_frame_delay < 0:
            raise ValueError("inter_frame_delay must not be negative")
        if silence_interval <= 0 or drain_timeout <= 0:
            raise ValueError("drain timing values must be greater than zero")
        self.timeout = timeout
        self.connect_timeout = (
            timeout if connect_timeout is None else connect_timeout
        )
        self.allow_unsafe_requests = allow_unsafe_requests
        self.connect_delay = connect_delay
        self.inter_frame_delay = inter_frame_delay
        self.silence_interval = silence_interval
        self.drain_timeout = drain_timeout
        self.diagnostics = TransportDiagnostics()
        self._reader: Any | None = None
        self._writer: Any | None = None
        self._lock = asyncio.Lock()
        self._rx_buffer = bytearray()
        self._last_response_at: float | None = None

    @abstractmethod
    async def _open_streams(self) -> tuple[Any, Any]:
        """Open and return a reader/writer pair."""

    async def connect(self) -> None:
        """Open the underlying stream if necessary."""
        async with self._lock:
            await self._connect_unlocked()

    async def _connect_unlocked(self) -> None:
        """Open the stream while the caller owns the transport lock."""
        if self._reader is not None and self._writer is not None:
            return
        try:
            async with asyncio.timeout(self.connect_timeout):
                self._reader, self._writer = await self._open_streams()
            self.diagnostics.reconnects += 1
            if self.connect_delay:
                await asyncio.sleep(self.connect_delay)
        except (OSError, TimeoutError) as err:
            self.diagnostics.connection_errors += 1
            await self._close_unlocked()
            raise EsmConnectionError(f"Unable to open RTU transport: {err}") from err

    async def transact(self, request: bytes) -> bytes:
        """Send one request and read one Modbus RTU response."""
        if not self.allow_unsafe_requests:
            ensure_read_only_request(request)
        async with self._lock:
            await self._connect_unlocked()
            assert self._reader is not None
            assert self._writer is not None
            await self._wait_for_inter_frame_delay()

            try:
                async with asyncio.timeout(self.timeout):
                    self.diagnostics.requests += 1
                    self.diagnostics.last_tx_frame = request
                    self.diagnostics.last_rx_frame = None
                    _LOGGER.debug("RTU TX: %s", request.hex(" "))
                    self._writer.write(request)
                    await self._writer.drain()

                    response = await self._read_matching_response(request)
                    self.diagnostics.responses += 1
                    self.diagnostics.last_rx_frame = response
                    self.diagnostics.last_success_at = datetime.now(UTC)
                    self._last_response_at = monotonic()
                    _LOGGER.debug("RTU RX: %s", response.hex(" "))
                    return response
            except ProtocolError:
                self.diagnostics.framing_errors += 1
                await self._close_unlocked()
                raise
            except TimeoutError as err:
                self.diagnostics.timeouts += 1
                await self._drain_input()
                raise EsmConnectionError(
                    "RTU transaction timed out before a complete response"
                ) from err
            except (OSError, asyncio.IncompleteReadError) as err:
                self.diagnostics.connection_errors += 1
                await self._close_unlocked()
                raise EsmConnectionError(
                    f"RTU transaction did not complete: {err}"
                ) from err

    async def _wait_for_inter_frame_delay(self) -> None:
        """Keep the configured silent interval after a complete response."""
        if not self.inter_frame_delay or self._last_response_at is None:
            return
        remaining = (
            self._last_response_at + self.inter_frame_delay - monotonic()
        )
        if remaining > 0:
            await asyncio.sleep(remaining)

    @staticmethod
    def _has_valid_crc(frame: bytes | bytearray) -> bool:
        """Return whether one complete candidate has a valid Modbus CRC."""
        if len(frame) < 4:
            return False
        expected = crc16_modbus(frame[:-2])
        received = int.from_bytes(frame[-2:], byteorder="little")
        return received == expected

    @staticmethod
    def _matches_request_response(frame: bytes, request: bytes) -> bool:
        """Return whether *frame* has the shape expected for *request*."""
        if frame[0] != request[0]:
            return False
        function = request[1]
        if frame[1] == (function | 0x80):
            return len(frame) == 5
        if frame[1] != function:
            return False
        if function == 0x03:
            expected_byte_count = int.from_bytes(request[4:6], "big") * 2
            return (
                frame[2] == expected_byte_count
                and len(frame) == expected_byte_count + 5
            )
        if function == 0x06:
            return len(frame) == 8
        if function == 0x10:
            return len(frame) == 8 and frame[2:6] == request[2:6]
        if function == 0x41:
            if len(frame) < 7 or len(frame) != frame[3] + 6:
                return False
            if frame[2] != request[2] or frame[4] != request[4]:
                return False
            return request[2] != 0x06 or frame[5:7] == request[5:7]
        return False

    def _pop_next_frame(self, request: bytes) -> tuple[bytes | None, int]:
        """Extract a complete RTU frame, resynchronizing invalid leading bytes."""
        discarded = 0
        while self._rx_buffer:
            if len(self._rx_buffer) < 2:
                return None, discarded

            address = self._rx_buffer[0]
            function = self._rx_buffer[1]
            if not 1 <= address <= 247:
                del self._rx_buffer[0]
                discarded += 1
                continue

            if function & 0x80:
                candidate_lengths = (5,)
            elif function == 0x03:
                response_length = 5 + self._rx_buffer[2] if len(
                    self._rx_buffer
                ) >= 3 else None
                candidate_lengths = (
                    (8,)
                    if response_length is None
                    else tuple(dict.fromkeys((response_length, 8)))
                )
            elif function == 0x06:
                candidate_lengths = (8,)
            elif function == 0x10:
                request_length = (
                    9 + self._rx_buffer[6]
                    if len(self._rx_buffer) >= 7
                    else None
                )
                candidate_lengths = (
                    (8,)
                    if request_length is None
                    else tuple(dict.fromkeys((8, request_length)))
                )
            elif function == 0x41:
                if len(self._rx_buffer) < 4:
                    return None, discarded
                candidate_lengths = (self._rx_buffer[3] + 6,)
            else:
                del self._rx_buffer[0]
                discarded += 1
                continue

            expected_lengths = [
                length
                for length in candidate_lengths
                if len(self._rx_buffer) >= length
                and self._matches_request_response(
                    bytes(self._rx_buffer[:length]),
                    request,
                )
            ]
            for length in expected_lengths:
                candidate = bytes(self._rx_buffer[:length])
                if self._has_valid_crc(candidate):
                    del self._rx_buffer[:length]
                    return candidate, discarded

            for length in candidate_lengths:
                if len(self._rx_buffer) < length:
                    continue
                candidate = bytes(self._rx_buffer[:length])
                if self._has_valid_crc(candidate):
                    del self._rx_buffer[:length]
                    return candidate, discarded

            maximum_length = max(candidate_lengths)
            if len(self._rx_buffer) < maximum_length:
                return None, discarded

            expected_invalid_lengths = [
                length
                for length in expected_lengths
                if len(self._rx_buffer) >= length
            ]
            if expected_invalid_lengths:
                length = min(expected_invalid_lengths)
                candidate = bytes(self._rx_buffer[:length])
                del self._rx_buffer[:length]
                return candidate, discarded

            del self._rx_buffer[0]
            discarded += 1

        return None, discarded

    async def _read_matching_response(self, request: bytes) -> bytes:
        """Skip unrelated complete RTU frames until this request's response."""
        assert self._reader is not None
        while True:
            frame, discarded = self._pop_next_frame(request)
            if discarded:
                self.diagnostics.framing_errors += 1
                self.diagnostics.discarded_bytes += discarded
                _LOGGER.debug(
                    "Discarded %d byte(s) while recovering RTU framing",
                    discarded,
                )
            if frame is not None:
                if self._matches_request_response(frame, request):
                    return frame
                self.diagnostics.discarded_frames += 1
                self.diagnostics.discarded_bytes += len(frame)
                _LOGGER.debug(
                    "Discarded unrelated RTU frame while awaiting %s: %s",
                    request.hex(" "),
                    frame.hex(" "),
                )
                continue
            self._rx_buffer.extend(await self._reader.readexactly(1))

    async def _drain_input(self) -> int:
        """Drain unread stream bytes; the caller must serialize access."""
        discarded = len(self._rx_buffer)
        self._rx_buffer.clear()
        if self._reader is None:
            self.diagnostics.discarded_bytes += discarded
            return discarded

        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.drain_timeout
        while loop.time() < deadline:
            try:
                async with asyncio.timeout(self.silence_interval):
                    chunk = await self._reader.read(256)
            except TimeoutError:
                break
            if not chunk:
                break
            discarded += len(chunk)

        self.diagnostics.discarded_bytes += discarded
        if discarded:
            _LOGGER.debug(
                "Discarded %d trailing byte(s) after an invalid response",
                discarded,
            )
        return discarded

    async def recover(self) -> int:
        """Drain bytes left behind by an invalid but framed response."""
        async with self._lock:
            return await self._drain_input()

    async def close(self) -> None:
        """Close the stream."""
        async with self._lock:
            await self._close_unlocked()

    async def _close_unlocked(self) -> None:
        """Close the stream while the caller owns the transport lock."""
        writer = self._writer
        self._reader = None
        self._writer = None
        self._rx_buffer.clear()
        if writer is None:
            return
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass

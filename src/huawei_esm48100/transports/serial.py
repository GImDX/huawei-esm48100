"""Local serial Modbus RTU transport."""

from typing import Any

from serialx import open_serial_connection

from .base import StreamRtuTransport

MINIMUM_USB_INTER_FRAME_DELAY = 0.01
MODBUS_RTU_SILENT_CHARACTERS = 3.5


class SerialRtuTransport(StreamRtuTransport):
    """Carry RTU frames over a local USB/serial adapter."""

    def __init__(
        self,
        port: str,
        *,
        baudrate: int = 9600,
        bytesize: int = 8,
        parity: str = "N",
        stopbits: float = 1,
        timeout: float = 2.0,
        connect_timeout: float | None = None,
        allow_unsafe_requests: bool = False,
        connect_delay: float = 2.0,
        inter_frame_delay: float | None = None,
    ) -> None:
        """Initialize the local serial transport."""
        if baudrate <= 0:
            raise ValueError("baudrate must be greater than zero")
        if bytesize <= 0:
            raise ValueError("bytesize must be greater than zero")
        if stopbits <= 0:
            raise ValueError("stopbits must be greater than zero")
        minimum_delay = (
            MODBUS_RTU_SILENT_CHARACTERS
            * (
                1
                + bytesize
                + (0 if parity == "N" else 1)
                + stopbits
            )
            / baudrate
        )
        requested_delay = (
            MINIMUM_USB_INTER_FRAME_DELAY
            if inter_frame_delay is None
            else inter_frame_delay
        )
        if requested_delay < 0:
            raise ValueError("inter_frame_delay must not be negative")
        super().__init__(
            timeout=timeout,
            connect_timeout=connect_timeout,
            allow_unsafe_requests=allow_unsafe_requests,
            connect_delay=connect_delay,
            inter_frame_delay=max(minimum_delay, requested_delay),
        )
        self.port = port
        self.baudrate = baudrate
        self.bytesize = bytesize
        self.parity = parity
        self.stopbits = stopbits

    async def _open_streams(self) -> tuple[Any, Any]:
        return await open_serial_connection(
            url=self.port,
            baudrate=self.baudrate,
            bytesize=self.bytesize,
            parity=self.parity,
            stopbits=self.stopbits,
        )

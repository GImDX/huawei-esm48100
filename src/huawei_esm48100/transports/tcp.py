"""Transparent TCP-to-RS485 transport."""

import asyncio
from typing import Any

from .base import StreamRtuTransport


class TcpRtuTransport(StreamRtuTransport):
    """Carry complete RTU frames through a transparent TCP serial server."""

    def __init__(
        self,
        host: str,
        port: int,
        *,
        timeout: float = 2.0,
        connect_timeout: float | None = None,
        allow_unsafe_requests: bool = False,
    ) -> None:
        """Initialize the transparent TCP transport."""
        super().__init__(
            timeout=timeout,
            connect_timeout=connect_timeout,
            allow_unsafe_requests=allow_unsafe_requests,
        )
        if not 1 <= port <= 65535:
            raise ValueError("port must be between 1 and 65535")
        self.host = host
        self.port = port

    async def _open_streams(self) -> tuple[Any, Any]:
        return await asyncio.open_connection(self.host, self.port)

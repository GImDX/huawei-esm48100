"""Exceptions raised by the Huawei ESM-48100 library."""


class EsmError(Exception):
    """Base exception for the library."""


class EsmConnectionError(EsmError):
    """The transport could not connect or complete a transaction."""


class ProtocolError(EsmError):
    """A response does not conform to the expected RTU frame."""


class CrcError(ProtocolError):
    """A frame has an invalid Modbus CRC."""


class ModbusExceptionResponse(ProtocolError):
    """The device returned a Modbus exception response."""

    def __init__(self, function_code: int, exception_code: int) -> None:
        """Initialize the exception response."""
        self.function_code = function_code
        self.exception_code = exception_code
        super().__init__(
            f"Modbus function 0x{function_code:02X} failed "
            f"with exception 0x{exception_code:02X}"
        )


class UnsafeRequestError(EsmError):
    """A transport rejected a request that is not explicitly read-only."""

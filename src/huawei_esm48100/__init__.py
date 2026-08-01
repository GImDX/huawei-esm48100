"""Async protocol support for Huawei ESM-48100 batteries."""

from .client import EsmClient
from .exceptions import (
    CrcError,
    EsmConnectionError,
    EsmError,
    ModbusExceptionResponse,
    ProtocolError,
    UnsafeRequestError,
)
from .models import (
    BatteryConfiguration,
    BatterySnapshot,
    BatteryState,
    ClientDiagnostics,
    ElectricalLabel,
    RawRegisterBlock,
)
from .registers import (
    CONTROL_SETTINGS,
    DEFAULT_SCAN_ADDRESSES,
    REGISTERS,
    ControlSetting,
)

__all__ = [
    "CONTROL_SETTINGS",
    "DEFAULT_SCAN_ADDRESSES",
    "REGISTERS",
    "BatteryConfiguration",
    "BatterySnapshot",
    "BatteryState",
    "ClientDiagnostics",
    "ControlSetting",
    "CrcError",
    "ElectricalLabel",
    "EsmClient",
    "EsmConnectionError",
    "EsmError",
    "ModbusExceptionResponse",
    "ProtocolError",
    "RawRegisterBlock",
    "UnsafeRequestError",
]

__version__ = "0.1.1"

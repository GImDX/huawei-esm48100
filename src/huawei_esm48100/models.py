"""Typed ESM-48100 data models."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


@dataclass(frozen=True, slots=True)
class RawRegisterBlock:
    """An uninterpreted block of consecutive 16-bit registers."""

    slave_address: int
    start_address: int
    values: tuple[int, ...]

    def as_hex(self) -> tuple[str, ...]:
        """Return each register as a four-digit hexadecimal string."""
        return tuple(f"0x{value:04X}" for value in self.values)


class BatteryState(StrEnum):
    """Values used by register 0x000A in the captured maintenance tool."""

    CHARGE = "charge"
    DISCHARGE = "discharge"
    FULL = "full"
    FREE = "free"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class BatterySnapshot:
    """One read-only snapshot of an ESM-48100 battery."""

    slave_address: int
    bus_voltage_v: float | None
    pack_voltage_v: float | None
    current_a: float | None
    state_of_charge: int | None
    state_of_health: int | None
    highest_cell_temperature_c: int | None
    lowest_cell_temperature_c: int | None
    state: BatteryState
    discharge_ah: int | None
    discharge_times: int | None
    software_version: str | None
    subsoftware_id: int | None
    cell_count: int
    cell_temperatures_c: tuple[int | None, ...]
    cell_voltages_v: tuple[float | None, ...]
    alarm_words: tuple[int, ...]
    active_alarms: tuple[str, ...]
    bar_code: str | None = None
    electrical_label_text: str | None = None

    @property
    def minimum_cell_voltage_v(self) -> float | None:
        """Return the minimum valid cell voltage."""
        values = [value for value in self.cell_voltages_v if value is not None]
        return min(values, default=None)

    @property
    def maximum_cell_voltage_v(self) -> float | None:
        """Return the maximum valid cell voltage."""
        values = [value for value in self.cell_voltages_v if value is not None]
        return max(values, default=None)

    @property
    def cell_voltage_delta_v(self) -> float | None:
        """Return the spread between maximum and minimum cell voltage."""
        minimum = self.minimum_cell_voltage_v
        maximum = self.maximum_cell_voltage_v
        if minimum is None or maximum is None:
            return None
        return round(maximum - minimum, 3)


@dataclass(slots=True)
class ClientDiagnostics:
    """Mutable counters for one battery client."""

    requests: int = 0
    successful_requests: int = 0
    retries: int = 0
    wake_attempts: int = 0
    wake_successes: int = 0
    connection_errors: int = 0
    protocol_errors: int = 0
    crc_errors: int = 0
    last_success_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class BatteryConfiguration:
    """Read-back values for settings; this model does not make them writable."""

    discharge_limit_coefficient: float | None
    charge_limit_coefficient: float | None
    default_charge_limit_coefficient: float | None
    do1_alarm_action_open: bool | None
    do2_alarm_action_open: bool | None
    gyroscope_enabled: bool | None
    gyroscope_sensitivity: str | None


@dataclass(frozen=True, slots=True)
class ElectricalLabel:
    """Parsed Huawei electronic-label archive."""

    text: str
    values: dict[str, str]

    @property
    def model(self) -> str | None:
        """Return the model recorded in the label."""
        return self.values.get("Model") or self.values.get("BoardType")

    @property
    def serial_number(self) -> str | None:
        """Return the battery barcode recorded in the label."""
        return self.values.get("BarCode")

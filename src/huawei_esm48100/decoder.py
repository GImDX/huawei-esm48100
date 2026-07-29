"""Decode captured ESM-48100 register blocks into typed values."""

from collections.abc import Sequence

from .models import BatterySnapshot, BatteryState

ALARM_NAMES = (
    "Heater fault",
    "Cell voltage detection failure",
    "Cell temperature detection failure",
    "Charging output short circuit",
    "Relay short fault",
    "Overload lock",
    "Bidirectional MOS fault",
    *("Reserved",) * 9,
    *(f"Cell {index} fault" for index in range(1, 17)),
    "Charging low temperature protection",
    "Charging high temperature protection",
    "Discharging low temperature protection",
    "Discharging high temperature protection",
    "Pack overvoltage protection",
    "Cell charge overvoltage protection",
    "Battery discharge undervoltage protection",
    "Cell discharge undervoltage protection",
    "Battery overvoltage protection",
    "Module internal temperature protection",
    "Output short circuit protection",
    "Pro discharge low-voltage disconnect",
    "Input reverse polarity",
    "Anti-theft alarm locked",
    "Overload protection",
    "Reserved",
    "Low temperature charging warning",
    "High temperature charging warning",
    "Discharging low temperature warning",
    "Discharging high temperature warning",
    "Pack overvoltage warning",
    "Cell charge overvoltage warning",
    "Battery discharge undervoltage warning",
    "Cell discharge undervoltage warning",
    "Converter open-loop warning",
    "Serial number conflict warning",
    *("Reserved",) * 6,
    "Manual shutdown state",
    "VBUS overvoltage lock",
    "Anti-theft handshake state",
    "Abnormal shutdown state",
    "Battery discharge overcurrent warning",
    "Battery discharge overcurrent protection",
    "Battery discharge overcurrent lock",
    "VBUS overvoltage protection",
    "Slow-up failure protection",
    "FRU read failure",
    "Charging overcurrent warning",
    "Charging overcurrent protection",
    "Gyroscope fault warning",
    "Battery-side upper-pipe short circuit",
    "Reserved",
    "Reserved",
)

_STATE_VALUES = {
    0: BatteryState.CHARGE,
    1: BatteryState.DISCHARGE,
    2: BatteryState.FULL,
    3: BatteryState.FREE,
}


def int16(value: int) -> int:
    """Decode one unsigned register as a signed 16-bit integer."""
    return value - 0x10000 if value & 0x8000 else value


def uint32(registers: Sequence[int]) -> int | None:
    """Decode two big-endian registers, honoring the documented invalid value."""
    if len(registers) != 2:
        raise ValueError("uint32 requires exactly two registers")
    value = (registers[0] << 16) | registers[1]
    return None if value == 0xFFFFFFFF else value


def software_version(value: int) -> str | None:
    """Decode the vendor tool's V<major><minor:02d> representation."""
    if value == 0xFFFF:
        return None
    return f"V{value >> 8}{value & 0xFF:02d}"


def active_alarms(words: Sequence[int]) -> tuple[str, ...]:
    """Return non-reserved active alarm names in register/bit order."""
    result: list[str] = []
    for word_index, word in enumerate(words):
        for bit in range(16):
            index = word_index * 16 + bit
            if word & (1 << bit) and index < len(ALARM_NAMES):
                name = ALARM_NAMES[index]
                if name != "Reserved":
                    result.append(name)
    return tuple(result)


def _scaled_unsigned(value: int, scale: float) -> float | None:
    return None if value == 0xFFFF else round(value * scale, 3)


def _signed_or_none(value: int) -> int | None:
    decoded = int16(value)
    return None if decoded == -0x8000 else decoded


def decode_snapshot(
    *,
    slave_address: int,
    core: Sequence[int],
    state: int,
    discharge_times_registers: Sequence[int],
    discharge_ah_registers: Sequence[int],
    software_version_register: int,
    subsoftware_id: int,
    cell_count: int,
    temperatures: Sequence[int],
    voltages: Sequence[int],
    alarm_words: Sequence[int],
) -> BatterySnapshot:
    """Decode blocks read by :meth:`EsmClient.read_snapshot`."""
    if len(core) != 7:
        raise ValueError("core block must contain seven registers")
    if not 0 <= cell_count <= 24:
        raise ValueError("cell_count must be between 0 and 24")
    if len(temperatures) != cell_count or len(voltages) != cell_count:
        raise ValueError("cell arrays must match cell_count")
    if len(alarm_words) != 5:
        raise ValueError("alarm block must contain five registers")

    current = _signed_or_none(core[2])
    return BatterySnapshot(
        slave_address=slave_address,
        bus_voltage_v=_scaled_unsigned(core[0], 0.01),
        pack_voltage_v=_scaled_unsigned(core[1], 0.01),
        current_a=None if current is None else round(current * 0.01, 2),
        state_of_charge=None if core[3] == 0xFFFF else core[3],
        state_of_health=None if core[4] == 0xFFFF else core[4],
        highest_cell_temperature_c=_signed_or_none(core[5]),
        lowest_cell_temperature_c=_signed_or_none(core[6]),
        state=_STATE_VALUES.get(state, BatteryState.UNKNOWN),
        discharge_ah=uint32(discharge_ah_registers),
        discharge_times=uint32(discharge_times_registers),
        software_version=software_version(software_version_register),
        subsoftware_id=None if subsoftware_id == 0xFFFF else subsoftware_id,
        cell_count=cell_count,
        cell_temperatures_c=tuple(_signed_or_none(value) for value in temperatures),
        cell_voltages_v=tuple(
            _scaled_unsigned(value, 0.001)
            if value not in (999, (-999) & 0xFFFF)
            else None
            for value in voltages
        ),
        alarm_words=tuple(alarm_words),
        active_alarms=active_alarms(alarm_words),
    )

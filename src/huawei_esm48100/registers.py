"""Register definitions backed by captures and Huawei protocol issue 1.02."""

from dataclasses import dataclass
from enum import StrEnum


class Evidence(StrEnum):
    """Strength and origin of a register definition."""

    CAPTURED = "captured"
    CAPTURED_AND_DOCUMENTED = "captured_and_documented"
    DOCUMENTED = "documented"
    UPPER_TOOL = "upper_tool"
    MANUALLY_ANNOTATED = "manually_annotated"


class ControlSetting(StrEnum):
    """Explicitly supported advanced control settings."""

    DISCHARGE_LIMIT_COEFFICIENT = "discharge_limit_coefficient"
    CHARGE_LIMIT_COEFFICIENT = "charge_limit_coefficient"
    DEFAULT_CHARGE_LIMIT_COEFFICIENT = "default_charge_limit_coefficient"
    DO1_ALARM_ACTION_OPEN = "do1_alarm_action_open"
    DO2_ALARM_ACTION_OPEN = "do2_alarm_action_open"


@dataclass(frozen=True, slots=True)
class RegisterDefinition:
    """Description of one value or consecutive register block."""

    key: str
    address: int
    count: int = 1
    data_type: str = "uint16"
    scale: float = 1.0
    unit: str | None = None
    evidence: Evidence = Evidence.DOCUMENTED
    writable: bool = False
    note: str | None = None


@dataclass(frozen=True, slots=True)
class ControlDefinition:
    """Validated mapping used only when unsafe transport access is explicit."""

    register_address: int
    minimum: float
    maximum: float
    scale: float = 1.0
    boolean: bool = False


REGISTERS: dict[str, RegisterDefinition] = {
    "bus_voltage": RegisterDefinition(
        "bus_voltage",
        0x0000,
        scale=0.01,
        unit="V",
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
        note=(
            "Bus voltage. The maintenance UI uses the ambiguous label "
            "Battery Voltage; captures and the PDF support busbar voltage."
        ),
    ),
    "pack_voltage": RegisterDefinition(
        "pack_voltage",
        0x0001,
        scale=0.01,
        unit="V",
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
        note=(
            "Battery pack voltage. Its value matches the sum of the 15 captured "
            "cell voltages."
        ),
    ),
    "battery_current": RegisterDefinition(
        "battery_current",
        0x0002,
        data_type="int16",
        scale=0.01,
        unit="A",
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
    ),
    "state_of_charge": RegisterDefinition(
        "state_of_charge",
        0x0003,
        unit="%",
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
    ),
    "state_of_health": RegisterDefinition(
        "state_of_health",
        0x0004,
        unit="%",
        evidence=Evidence.CAPTURED,
        note=(
            "Captured tool uses this as SOH although protocol issue 1.02 "
            "says reserved."
        ),
    ),
    "highest_cell_temperature": RegisterDefinition(
        "highest_cell_temperature",
        0x0005,
        data_type="int16",
        unit="°C",
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
    ),
    "lowest_cell_temperature": RegisterDefinition(
        "lowest_cell_temperature",
        0x0006,
        data_type="int16",
        unit="°C",
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
    ),
    "battery_state": RegisterDefinition(
        "battery_state",
        0x000A,
        evidence=Evidence.CAPTURED,
        note="0 charge, 1 discharge, 2 full, 3 free.",
    ),
    "module_mode": RegisterDefinition(
        "module_mode",
        0x000E,
        evidence=Evidence.DOCUMENTED,
        note="0 hibernating, 1 low power, 2 charge, 3 discharge, 4 standby.",
    ),
    "cell_temperatures_1_16": RegisterDefinition(
        "cell_temperatures_1_16",
        0x0012,
        count=16,
        data_type="int16[]",
        unit="°C",
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
    ),
    "cell_voltages_1_16": RegisterDefinition(
        "cell_voltages_1_16",
        0x0022,
        count=16,
        data_type="uint16[]",
        scale=0.001,
        unit="V",
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
    ),
    "discharge_times": RegisterDefinition(
        "discharge_times",
        0x0042,
        count=2,
        data_type="uint32",
        unit="times",
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
    ),
    "discharge_ah": RegisterDefinition(
        "discharge_ah",
        0x0044,
        count=2,
        data_type="uint32",
        unit="Ah",
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
    ),
    "alarm_words": RegisterDefinition(
        "alarm_words",
        0x0046,
        count=5,
        data_type="bitfield[5]",
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
    ),
    "software_version": RegisterDefinition(
        "software_version",
        0x0101,
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
    ),
    "hardware_version": RegisterDefinition("hardware_version", 0x0102),
    "bootloader_version": RegisterDefinition("bootloader_version", 0x0103),
    "device_type": RegisterDefinition("device_type", 0x0104),
    "manufacturer": RegisterDefinition("manufacturer", 0x0105),
    "subsoftware_id": RegisterDefinition(
        "subsoftware_id",
        0x0106,
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
    ),
    "battery_capacity": RegisterDefinition(
        "battery_capacity", 0x0107, unit="Ah"
    ),
    "cell_count": RegisterDefinition(
        "cell_count",
        0x010F,
        unit="cells",
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
    ),
    "output_power": RegisterDefinition("output_power", 0x0204, unit="W"),
    "external_busbar_voltage": RegisterDefinition(
        "external_busbar_voltage", 0x0205, scale=0.01, unit="V"
    ),
    "accumulated_running_time": RegisterDefinition(
        "accumulated_running_time",
        0x0209,
        count=2,
        data_type="uint32",
        unit="h",
    ),
    "cell_temperatures_17_24": RegisterDefinition(
        "cell_temperatures_17_24",
        0x0300,
        count=8,
        data_type="int16[]",
        unit="°C",
    ),
    "cell_voltages_17_24": RegisterDefinition(
        "cell_voltages_17_24",
        0x0310,
        count=8,
        data_type="uint16[]",
        scale=0.001,
        unit="V",
    ),
    "alarm_word_3_extended": RegisterDefinition(
        "alarm_word_3_extended", 0x0320, data_type="bitfield"
    ),
    "battery_model": RegisterDefinition(
        "battery_model", 0x0332, count=12, data_type="ascii"
    ),
    "discharge_wh": RegisterDefinition(
        "discharge_wh", 0x0342, count=2, data_type="uint32", unit="Wh"
    ),
    "clock": RegisterDefinition(
        "clock",
        0x1000,
        count=6,
        data_type="year,month,day,hour,minute,second",
        evidence=Evidence.CAPTURED_AND_DOCUMENTED,
        writable=True,
        note="The vendor tool writes this before its first electronic-label read.",
    ),
    "discharge_limit_coefficient": RegisterDefinition(
        "discharge_limit_coefficient",
        0x100B,
        scale=0.001,
        unit="C",
        evidence=Evidence.CAPTURED,
        writable=True,
    ),
    "charge_limit_coefficient": RegisterDefinition(
        "charge_limit_coefficient",
        0x100D,
        scale=0.001,
        unit="C",
        evidence=Evidence.CAPTURED,
        writable=True,
    ),
    "do1_alarm_action": RegisterDefinition(
        "do1_alarm_action",
        0x100F,
        evidence=Evidence.CAPTURED,
        writable=True,
        note="0 close, 1 open.",
    ),
    "do2_alarm_action": RegisterDefinition(
        "do2_alarm_action",
        0x1010,
        evidence=Evidence.CAPTURED,
        writable=True,
        note="0 close, 1 open.",
    ),
    "default_charge_limit_coefficient": RegisterDefinition(
        "default_charge_limit_coefficient",
        0x101B,
        scale=0.001,
        unit="C",
        evidence=Evidence.CAPTURED,
        writable=True,
    ),
    "gyroscope_enabled": RegisterDefinition(
        "gyroscope_enabled",
        0x1118,
        evidence=Evidence.UPPER_TOOL,
        writable=True,
    ),
    "gyroscope_sensitivity": RegisterDefinition(
        "gyroscope_sensitivity",
        0x1119,
        evidence=Evidence.UPPER_TOOL,
        writable=True,
        note="0 low, 1 medium, 2 high.",
    ),
    "mixed_use_enabled": RegisterDefinition(
        "mixed_use_enabled",
        0xB798,
        evidence=Evidence.MANUALLY_ANNOTATED,
        writable=True,
    ),
    "mixed_discharge_dod": RegisterDefinition(
        "mixed_discharge_dod",
        0xB799,
        evidence=Evidence.MANUALLY_ANNOTATED,
        writable=True,
    ),
    "forced_discharge_exit_time": RegisterDefinition(
        "forced_discharge_exit_time",
        0xB79A,
        evidence=Evidence.MANUALLY_ANNOTATED,
        writable=True,
    ),
    "maximum_discharge_power": RegisterDefinition(
        "maximum_discharge_power",
        0xA037,
        unit="W",
        evidence=Evidence.MANUALLY_ANNOTATED,
        writable=True,
    ),
}

DEFAULT_SCAN_ADDRESSES = tuple(range(0xD6, 0xDE)) + tuple(range(0xE0, 0xE8))

CONTROL_SETTINGS: dict[ControlSetting, ControlDefinition] = {
    ControlSetting.DISCHARGE_LIMIT_COEFFICIENT: ControlDefinition(
        0x100B,
        0,
        1.05,
        scale=0.001,
    ),
    ControlSetting.CHARGE_LIMIT_COEFFICIENT: ControlDefinition(
        0x100D,
        0,
        1.05,
        scale=0.001,
    ),
    ControlSetting.DEFAULT_CHARGE_LIMIT_COEFFICIENT: ControlDefinition(
        0x101B,
        0,
        1.05,
        scale=0.001,
    ),
    ControlSetting.DO1_ALARM_ACTION_OPEN: ControlDefinition(
        0x100F,
        0,
        1,
        boolean=True,
    ),
    ControlSetting.DO2_ALARM_ACTION_OPEN: ControlDefinition(
        0x1010,
        0,
        1,
        boolean=True,
    ),
}

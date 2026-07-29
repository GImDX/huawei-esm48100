"""Tests derived from the 2026-07-26 ESM-48100B1 capture."""

from huawei_esm48100.decoder import ALARM_NAMES, active_alarms, decode_snapshot
from huawei_esm48100.models import BatteryState


def test_alarm_table_matches_five_captured_words() -> None:
    assert len(ALARM_NAMES) == 80
    assert active_alarms((0x0002, 0, 0, 0, 0)) == (
        "Cell voltage detection failure",
    )


def test_decode_captured_d6_snapshot() -> None:
    snapshot = decode_snapshot(
        slave_address=0xD6,
        core=(5318, 5096, 0, 100, 100, 33, 31),
        state=0,
        discharge_times_registers=(0, 109),
        discharge_ah_registers=(0, 1542),
        software_version_register=0x010C,
        subsoftware_id=0x0092,
        cell_count=15,
        temperatures=(33, 33, 33, 31, 31, 31, 31, 33, 33, 33, 33, 33, 33, 33, 33),
        voltages=(
            3394,
            3397,
            3397,
            3399,
            3400,
            3399,
            3397,
            3397,
            3390,
            3399,
            3396,
            3400,
            3396,
            3397,
            3399,
        ),
        alarm_words=(0, 0, 0, 0, 0),
    )

    assert snapshot.bus_voltage_v == 53.18
    assert snapshot.pack_voltage_v == 50.96
    assert snapshot.state is BatteryState.CHARGE
    assert snapshot.discharge_ah == 1542
    assert snapshot.discharge_times == 109
    assert snapshot.software_version == "V112"
    assert snapshot.minimum_cell_voltage_v == 3.39
    assert snapshot.maximum_cell_voltage_v == 3.4
    assert snapshot.cell_voltage_delta_v == 0.01
    assert len(snapshot.cell_temperatures_c) == 15
    assert len(snapshot.cell_voltages_v) == 15

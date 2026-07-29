"""High-level read-only ESM-48100 client."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from time import monotonic

from .decoder import decode_snapshot
from .elabel import (
    ELECTRICAL_LABEL_LAST_CHUNK,
    build_query_label_metadata_request,
    build_read_label_chunk_request,
    parse_electrical_label,
    parse_label_chunk,
    parse_label_metadata_response,
)
from .exceptions import (
    CrcError,
    EsmConnectionError,
    ModbusExceptionResponse,
    ProtocolError,
)
from .models import (
    BatteryConfiguration,
    BatterySnapshot,
    ClientDiagnostics,
    ElectricalLabel,
    RawRegisterBlock,
)
from .protocol import (
    build_read_holding_registers_request,
    build_write_single_register_request,
    parse_read_holding_registers_response,
    parse_write_single_register_response,
)
from .registers import CONTROL_SETTINGS, ControlSetting
from .transports.base import RtuTransport


class EsmClient:
    """Read raw registers from one slave on an RS485 bus."""

    def __init__(
        self,
        transport: RtuTransport,
        slave_address: int,
        *,
        request_retries: int = 2,
        retry_delay: float = 0.1,
        recovery_timeout: float = 60.0,
        keepalive_interval: float = 20.0,
    ) -> None:
        """Initialize the client."""
        if not 1 <= slave_address <= 247:
            raise ValueError("slave_address must be between 1 and 247")
        if request_retries < 0:
            raise ValueError("request_retries must not be negative")
        if retry_delay < 0:
            raise ValueError("retry_delay must not be negative")
        if recovery_timeout <= 0 or keepalive_interval <= 0:
            raise ValueError("recovery timing values must be greater than zero")
        self.transport = transport
        self.slave_address = slave_address
        self.request_retries = request_retries
        self.retry_delay = retry_delay
        self.recovery_timeout = recovery_timeout
        self.keepalive_interval = keepalive_interval
        self.diagnostics = ClientDiagnostics()
        self._last_success_monotonic: float | None = None
        self._static_info: tuple[int, int, int, ElectricalLabel] | None = None

    async def _read_once(
        self,
        register_address: int,
        count: int,
    ) -> tuple[int, ...]:
        """Issue and validate one read request without retrying."""
        request = build_read_holding_registers_request(
            self.slave_address,
            register_address,
            count,
        )
        self.diagnostics.requests += 1
        response = await self.transport.transact(request)
        values = parse_read_holding_registers_response(
            response,
            expected_slave_address=self.slave_address,
            expected_count=count,
        )
        self.diagnostics.successful_requests += 1
        self.diagnostics.last_success_at = datetime.now(UTC)
        self._last_success_monotonic = monotonic()
        return values

    def _record_error(self, err: Exception) -> None:
        """Update per-client counters for a failed request."""
        if isinstance(err, CrcError):
            self.diagnostics.crc_errors += 1
            self.diagnostics.protocol_errors += 1
        elif isinstance(err, ProtocolError):
            self.diagnostics.protocol_errors += 1
        elif isinstance(err, EsmConnectionError):
            self.diagnostics.connection_errors += 1

    async def read_holding_registers(
        self,
        register_address: int,
        count: int,
        *,
        retries: int | None = None,
    ) -> tuple[int, ...]:
        """Read holding registers, retrying transient connection/protocol errors."""
        retry_count = self.request_retries if retries is None else retries
        if retry_count < 0:
            raise ValueError("retries must not be negative")

        for attempt in range(retry_count + 1):
            try:
                return await self._read_once(register_address, count)
            except ModbusExceptionResponse:
                raise
            except (CrcError, ProtocolError, EsmConnectionError) as err:
                self._record_error(err)
                if isinstance(err, ProtocolError):
                    await self.transport.recover()
                if attempt >= retry_count:
                    raise
                self.diagnostics.retries += 1
                if self.retry_delay:
                    await asyncio.sleep(self.retry_delay)
        raise AssertionError("unreachable")

    async def ensure_awake(self, *, force: bool = False) -> bool:
        """Wake a sleeping battery with safe reads of register 0x0000.

        Returns ``True`` when a wake read was sent and ``False`` when recent
        successful traffic meant no keepalive was necessary.
        """
        if (
            not force
            and self._last_success_monotonic is not None
            and monotonic() - self._last_success_monotonic < self.keepalive_interval
        ):
            return False

        deadline = monotonic() + self.recovery_timeout
        while True:
            self.diagnostics.wake_attempts += 1
            try:
                await self.read_holding_registers(0x0000, 1, retries=0)
            except (CrcError, ProtocolError, EsmConnectionError):
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise
                if self.retry_delay:
                    await asyncio.sleep(min(self.retry_delay, remaining))
            else:
                self.diagnostics.wake_successes += 1
                return True

    async def read_raw_block(
        self,
        register_address: int,
        count: int,
    ) -> RawRegisterBlock:
        """Read registers and retain their address metadata."""
        values = await self.read_holding_registers(register_address, count)
        return RawRegisterBlock(
            slave_address=self.slave_address,
            start_address=register_address,
            values=values,
        )

    async def _read_label_chunk_once(self, index: int) -> bytes:
        """Read and validate one electronic-label chunk without retrying."""
        request = build_read_label_chunk_request(self.slave_address, index)
        self.diagnostics.requests += 1
        response = await self.transport.transact(request)
        parse_label_chunk(
            response,
            expected_slave_address=self.slave_address,
            expected_index=index,
        )
        self.diagnostics.successful_requests += 1
        self.diagnostics.last_success_at = datetime.now(UTC)
        self._last_success_monotonic = monotonic()
        return response

    async def _query_label_metadata_once(self) -> tuple[int, int]:
        """Query and validate electronic-label metadata without retrying."""
        request = build_query_label_metadata_request(self.slave_address)
        self.diagnostics.requests += 1
        response = await self.transport.transact(request)
        metadata = parse_label_metadata_response(
            response,
            expected_slave_address=self.slave_address,
        )
        self.diagnostics.successful_requests += 1
        self.diagnostics.last_success_at = datetime.now(UTC)
        self._last_success_monotonic = monotonic()
        return metadata

    async def read_electrical_label(
        self,
        *,
        last_chunk: int = ELECTRICAL_LABEL_LAST_CHUNK,
    ) -> ElectricalLabel:
        """Read and assemble the ASCII electronic-label archive.

        This sends only captured ``0x41/0x06`` chunk reads. It does not send
        the maintenance tool's time synchronization or session-end frames.
        """
        if not 0 <= last_chunk <= 0xFFFF:
            raise ValueError("last_chunk must be between 0 and 65535")
        await self.ensure_awake()
        for attempt in range(self.request_retries + 1):
            try:
                _, chunk_size = await self._query_label_metadata_once()
                if chunk_size != 64:
                    raise ProtocolError(
                        f"Unsupported electronic-label chunk size {chunk_size}"
                    )
                break
            except ModbusExceptionResponse:
                raise
            except (CrcError, ProtocolError, EsmConnectionError) as err:
                self._record_error(err)
                if isinstance(err, ProtocolError):
                    await self.transport.recover()
                if attempt >= self.request_retries:
                    raise
                self.diagnostics.retries += 1
                if self.retry_delay:
                    await asyncio.sleep(self.retry_delay)
        frames: list[bytes] = []
        for index in range(last_chunk + 1):
            for attempt in range(self.request_retries + 1):
                try:
                    frames.append(await self._read_label_chunk_once(index))
                    break
                except ModbusExceptionResponse:
                    raise
                except (CrcError, ProtocolError, EsmConnectionError) as err:
                    self._record_error(err)
                    if isinstance(err, ProtocolError):
                        await self.transport.recover()
                    if attempt >= self.request_retries:
                        raise
                    self.diagnostics.retries += 1
                    if self.retry_delay:
                        await asyncio.sleep(self.retry_delay)
        return parse_electrical_label(frames)

    async def read_snapshot(self) -> BatterySnapshot:
        """Read the captured status, statistics, alarms, and per-cell blocks."""
        await self.ensure_awake()
        core = await self.read_holding_registers(0x0000, 7)
        state = (await self.read_holding_registers(0x000A, 1))[0]
        discharge_times = await self.read_holding_registers(0x0042, 2)
        discharge_ah = await self.read_holding_registers(0x0044, 2)
        alarms = await self.read_holding_registers(0x0046, 5)
        if self._static_info is None:
            version_register = (
                await self.read_holding_registers(0x0101, 1)
            )[0]
            subsoftware_register = (
                await self.read_holding_registers(0x0106, 1)
            )[0]
            cell_count = (await self.read_holding_registers(0x010F, 1))[0]
            if cell_count == 0xFFFF or not 1 <= cell_count <= 24:
                raise ValueError(f"Unsupported cell count {cell_count}")
            electrical_label = await self.read_electrical_label()
            self._static_info = (
                version_register,
                subsoftware_register,
                cell_count,
                electrical_label,
            )
        (
            version_register,
            subsoftware_id,
            cell_count,
            electrical_label,
        ) = self._static_info

        first_block_count = min(cell_count, 16)
        temperatures = list(
            await self.read_holding_registers(0x0012, first_block_count)
        )
        voltages = list(await self.read_holding_registers(0x0022, first_block_count))
        if cell_count > 16:
            expanded_count = cell_count - 16
            temperatures.extend(
                await self.read_holding_registers(0x0300, expanded_count)
            )
            voltages.extend(await self.read_holding_registers(0x0310, expanded_count))

        snapshot = decode_snapshot(
            slave_address=self.slave_address,
            core=core,
            state=state,
            discharge_times_registers=discharge_times,
            discharge_ah_registers=discharge_ah,
            software_version_register=version_register,
            subsoftware_id=subsoftware_id,
            cell_count=cell_count,
            temperatures=temperatures,
            voltages=voltages,
            alarm_words=alarms,
        )
        return replace(
            snapshot,
            bar_code=electrical_label.serial_number,
            electrical_label_text=electrical_label.text,
        )

    async def read_configuration(self) -> BatteryConfiguration:
        """Read settings observed in the maintenance tool without changing them."""
        await self.ensure_awake()

        async def read_one(address: int) -> int:
            return (await self.read_holding_registers(address, 1))[0]

        discharge_limit = await read_one(0x100B)
        charge_limit = await read_one(0x100D)
        default_charge_limit = await read_one(0x101B)
        do1_action = await read_one(0x100F)
        do2_action = await read_one(0x1010)

        return BatteryConfiguration(
            discharge_limit_coefficient=(
                None if discharge_limit == 0xFFFF else discharge_limit / 1000
            ),
            charge_limit_coefficient=(
                None if charge_limit == 0xFFFF else charge_limit / 1000
            ),
            default_charge_limit_coefficient=(
                None if default_charge_limit == 0xFFFF else default_charge_limit / 1000
            ),
            do1_alarm_action_open=(
                None if do1_action == 0xFFFF else do1_action == 1
            ),
            do2_alarm_action_open=(
                None if do2_action == 0xFFFF else do2_action == 1
            ),
            gyroscope_enabled=None,
            gyroscope_sensitivity=None,
        )

    async def write_control_setting(
        self,
        setting: ControlSetting,
        value: float | bool,
    ) -> None:
        """Write one allowlisted advanced setting and verify it by reading back.

        The underlying transport must also have ``allow_unsafe_requests=True``.
        Default transports reject the function 0x06 request before transmission.
        """
        definition = CONTROL_SETTINGS[setting]
        if definition.boolean:
            if not isinstance(value, bool):
                raise TypeError(f"{setting.value} requires a boolean value")
            raw_value = int(value)
        else:
            if isinstance(value, bool):
                raise TypeError(f"{setting.value} requires a numeric value")
            numeric_value = float(value)
            if not definition.minimum <= numeric_value <= definition.maximum:
                raise ValueError(
                    f"{setting.value} must be between "
                    f"{definition.minimum} and {definition.maximum}"
                )
            raw_value = round(numeric_value / definition.scale)

        request = build_write_single_register_request(
            self.slave_address,
            definition.register_address,
            raw_value,
        )
        response_error: Exception | None = None
        try:
            response = await self.transport.transact(request)
            parse_write_single_register_response(
                response,
                expected_slave_address=self.slave_address,
                expected_register_address=definition.register_address,
                expected_value=raw_value,
            )
        except ModbusExceptionResponse:
            raise
        except (CrcError, ProtocolError, EsmConnectionError) as err:
            response_error = err
            self._record_error(err)
            await self.transport.recover()

        try:
            readback = (
                await self.read_holding_registers(
                    definition.register_address,
                    1,
                )
            )[0]
        except (CrcError, ProtocolError, EsmConnectionError) as err:
            if response_error is None:
                raise
            raise ProtocolError(
                f"{setting.value} was sent once, but neither its response "
                "nor register read-back could be validated"
            ) from err
        if readback != raw_value:
            raise ProtocolError(
                f"{setting.value} read-back was {readback}; expected {raw_value}"
            )

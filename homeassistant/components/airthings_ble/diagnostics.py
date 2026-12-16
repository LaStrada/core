"""Diagnostics for Airthings BLE."""

import re
from time import monotonic
from typing import Any

from airthings_ble import AirthingsChip, DisconnectedError, UnsupportedDeviceError
from bleak import BleakError

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import UpdateFailed

from .const import get_connectivity_mode
from .coordinator import AirthingsBLEConfigEntry
from .sensor import SENSORS_MAPPING_TEMPLATE

ISSUE_KEYS_TO_REDACT = {"device_name", "serial_number"}


def _error_category(error: BaseException | None) -> str:
    """Classify failed reads without exposing exception text or device details."""
    if isinstance(error, UpdateFailed):
        if error.translation_key == "incomplete_read":
            return "incomplete_read"
        error = error.__cause__ or error.__context__
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, DisconnectedError):
        return "disconnected"
    if isinstance(error, UnsupportedDeviceError):
        return "unsupported_device"
    if isinstance(error, BleakError):
        return "bluetooth"
    return "unknown"


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: AirthingsBLEConfigEntry
) -> dict[str, Any]:
    """Return polling status and non-identifying device information."""
    diagnostics: dict[str, Any] = {"entry_state": entry.state.value}
    if not hasattr(entry, "runtime_data"):
        return diagnostics

    coordinator = entry.runtime_data
    if address := entry.unique_id:
        diagnostics["bluetooth"] = {
            "detected": bluetooth.async_address_present(
                hass, address, connectable=False
            ),
            "connectable": bluetooth.async_address_present(hass, address),
        }
    interval = coordinator.update_interval
    diagnostics["last_update_success"] = coordinator.last_update_success
    diagnostics["consecutive_read_failures"] = coordinator.consecutive_read_failures
    diagnostics["seconds_since_last_successful_read"] = (
        int(monotonic() - coordinator.last_successful_read)
        if coordinator.last_successful_read is not None
        else None
    )
    diagnostics["last_read_duration_seconds"] = (
        round(coordinator.last_read_duration, 3)
        if coordinator.last_read_duration is not None
        else None
    )
    diagnostics["update_interval_seconds"] = (
        interval.total_seconds() if interval is not None else None
    )

    if not coordinator.last_update_success:
        diagnostics["last_error"] = _error_category(coordinator.last_exception)

    if (device := coordinator.data) is not None:
        firmware = device.firmware
        sensor_types = sorted(SENSORS_MAPPING_TEMPLATE.keys() & device.sensors.keys())
        diagnostics["device"] = {
            "firmware": {
                "chips": {
                    chip.value: version
                    for chip in AirthingsChip
                    if (version := device.chip_versions.get(chip))
                    and re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3}){1,3}", version)
                },
                "current": ".".join(map(str, firmware.current_version))
                if firmware.current_version
                else None,
                "required": ".".join(map(str, firmware.required_version))
                if firmware.required_version
                else None,
                "upgrade_needed": firmware.need_firmware_upgrade
                if firmware.current_version and firmware.required_version
                else None,
            },
            "sensor_types": sensor_types,
            "sensors_without_value": [
                key for key in sensor_types if device.sensors[key] is None
            ],
            "model": device.model.name,
            "connectivity_mode": get_connectivity_mode(
                device.sensors.get("connectivity_mode")
            ),
            "sensor_count": len(device.sensors),
        }

    return diagnostics

"""Diagnostics for Airthings BLE."""

from typing import Any

from homeassistant.core import HomeAssistant

from .const import get_connectivity_mode
from .coordinator import AirthingsBLEConfigEntry

ISSUE_KEYS_TO_REDACT = {"device_name", "serial_number"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: AirthingsBLEConfigEntry
) -> dict[str, Any]:
    """Return polling status and non-identifying device information."""
    diagnostics: dict[str, Any] = {"entry_state": entry.state.value}
    if not hasattr(entry, "runtime_data"):
        return diagnostics

    coordinator = entry.runtime_data
    interval = coordinator.update_interval
    diagnostics["last_update_success"] = coordinator.last_update_success
    diagnostics["update_interval_seconds"] = (
        interval.total_seconds() if interval is not None else None
    )

    if (device := coordinator.data) is not None:
        diagnostics["device"] = {
            "model": device.model.name,
            "connectivity_mode": get_connectivity_mode(
                device.sensors.get("connectivity_mode")
            ),
            "sensor_count": len(device.sensors),
        }

    return diagnostics

"""Tests for Airthings BLE diagnostics."""

from copy import deepcopy
import json

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.bluetooth import inject_bluetooth_service_info
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator

from homeassistant.components.diagnostics import REDACTED
from homeassistant.core import HomeAssistant

from . import (
    WAVE_ENHANCE_DEVICE_INFO,
    WAVE_ENHANCE_SERVICE_INFO,
    create_entry,
    patch_airthings_ble,
    patch_async_ble_device_from_address,
)


@pytest.fixture
async def loaded_entry(
    hass: HomeAssistant, request: pytest.FixtureRequest
) -> MockConfigEntry:
    """Set up a device with the requested connectivity mode."""
    service_info = WAVE_ENHANCE_SERVICE_INFO
    device = deepcopy(WAVE_ENHANCE_DEVICE_INFO)
    device.sensors["connectivity_mode"] = getattr(request, "param", "Bluetooth")
    device.sensors["co2"] = 1234.5
    entry = create_entry(hass, service_info, device)
    inject_bluetooth_service_info(hass, service_info)
    with (
        patch_async_ble_device_from_address(service_info.device),
        patch_airthings_ble(device),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry


@pytest.mark.parametrize("loaded_entry", ["SmartLink"], indirect=True)
async def test_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    loaded_entry: MockConfigEntry,
) -> None:
    """Check the downloaded data and repair issue for sensitive values."""
    result = await get_diagnostics_for_config_entry(
        hass, hass_client, loaded_entry, include_issues=True
    )
    assert result["data"] == {
        "entry_state": "loaded",
        "last_update_success": True,
        "update_interval_seconds": 300,
        "device": {
            "model": "WAVE_ENHANCE_EU",
            "connectivity_mode": "smartlink",
            "sensor_count": 9,
        },
    }
    [issue] = result["issues"]
    assert issue["translation_placeholders"]["device_name"] == REDACTED
    assert issue["translation_placeholders"]["serial_number"] == REDACTED
    assert loaded_entry.entry_id not in json.dumps(result["data"])
    serialized = json.dumps(result)
    assert WAVE_ENHANCE_DEVICE_INFO.address not in serialized
    assert WAVE_ENHANCE_DEVICE_INFO.identifier not in serialized
    assert WAVE_ENHANCE_DEVICE_INFO.name not in serialized
    assert WAVE_ENHANCE_SERVICE_INFO.name not in serialized
    assert WAVE_ENHANCE_SERVICE_INFO.manufacturer_data[820].hex() not in serialized
    assert "1234.5" not in serialized


async def test_missing_device_data(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    loaded_entry: MockConfigEntry,
) -> None:
    """Return polling status when there is no device data."""
    loaded_entry.runtime_data.data = None
    loaded_entry.runtime_data.last_update_success = False
    assert await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry) == {
        "entry_state": "loaded",
        "last_update_success": False,
        "update_interval_seconds": 300,
    }


async def test_unloaded_entry(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    loaded_entry: MockConfigEntry,
) -> None:
    """Return only the entry state after unload."""
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    assert await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry) == {
        "entry_state": "not_loaded"
    }

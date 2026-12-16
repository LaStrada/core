"""Tests for Airthings BLE diagnostics."""

from copy import deepcopy
import json

from airthings_ble import (
    AirthingsChip,
    AirthingsDevice,
    DisconnectedError,
    UnsupportedDeviceError,
)
from bleak import BleakError
from bleak.backends.device import BLEDevice
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.components.bluetooth import inject_bluetooth_service_info
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator

from homeassistant.components.airthings_ble.const import DEFAULT_SCAN_INTERVAL
from homeassistant.components.diagnostics import REDACTED
from homeassistant.core import HomeAssistant

from . import (
    WAVE_ENHANCE_DEVICE_INFO,
    WAVE_ENHANCE_SERVICE_INFO,
    create_entry,
    patch_airthings_ble,
    patch_async_ble_device_from_address,
)

pytestmark = pytest.mark.usefixtures("freezer")


@pytest.fixture
async def loaded_entry(
    hass: HomeAssistant, request: pytest.FixtureRequest
) -> MockConfigEntry:
    """Set up a device with the requested connectivity mode."""
    service_info = WAVE_ENHANCE_SERVICE_INFO
    device = deepcopy(WAVE_ENHANCE_DEVICE_INFO)
    device.sensors["connectivity_mode"] = getattr(request, "param", "Bluetooth")
    device.sensors["co2"] = 1234.5
    device.chip_versions = {
        AirthingsChip.BLE: "1.3.0",
        AirthingsChip.SUB: "2.6.0",
        AirthingsChip.MSP: "private-version",
    }
    device.firmware = device.model.need_firmware_upgrade("T-SUB-2.6.0-private-build")
    device.sensors["private-key"] = "private-value"
    device.sensors["noise"] = None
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
        "bluetooth": {"detected": True, "connectable": True},
        "last_update_success": True,
        "update_interval_seconds": 300,
        "consecutive_read_failures": 0,
        "seconds_since_last_successful_read": 0,
        "last_read_duration_seconds": 0.0,
        "device": {
            "model": "WAVE_ENHANCE_EU",
            "connectivity_mode": "smartlink",
            "sensor_count": 10,
            "sensor_types": [
                "battery",
                "co2",
                "connectivity_mode",
                "humidity",
                "lux",
                "noise",
                "pressure",
                "temperature",
                "voc",
            ],
            "sensors_without_value": ["noise"],
            "firmware": {
                "chips": {"BLE": "1.3.0", "SUB": "2.6.0"},
                "current": "2.6.0",
                "required": "2.6.1",
                "upgrade_needed": True,
            },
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
    assert "private-" not in serialized
    assert "1234.5" not in serialized


async def test_missing_device_data(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    loaded_entry: MockConfigEntry,
) -> None:
    """Return polling status when there is no device data."""
    loaded_entry.runtime_data.data = None
    loaded_entry.runtime_data.last_update_success = False
    loaded_entry.runtime_data.last_successful_read = None
    loaded_entry.runtime_data.last_read_duration = None
    assert await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry) == {
        "entry_state": "loaded",
        "bluetooth": {"detected": True, "connectable": True},
        "last_update_success": False,
        "last_error": "unknown",
        "update_interval_seconds": 300,
        "consecutive_read_failures": 0,
        "seconds_since_last_successful_read": None,
        "last_read_duration_seconds": None,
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


@pytest.mark.parametrize(
    ("error", "category"),
    [
        (TimeoutError, "timeout"),
        (DisconnectedError, "disconnected"),
        (UnsupportedDeviceError, "unsupported_device"),
        (BleakError, "bluetooth"),
        (ValueError, "unknown"),
    ],
)
async def test_failed_refresh(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    error: type[Exception],
    category: str,
) -> None:
    """Only export a safe error category until the next successful read."""
    with patch_airthings_ble(side_effect=error("private-error")):
        freezer.tick(DEFAULT_SCAN_INTERVAL)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry)
    assert result["consecutive_read_failures"] == 1
    assert result["seconds_since_last_successful_read"] == DEFAULT_SCAN_INTERVAL
    assert result["last_error"] == category
    assert result["last_update_success"] is False
    assert "private-" not in json.dumps(result)

    with patch_airthings_ble(WAVE_ENHANCE_DEVICE_INFO):
        freezer.tick(DEFAULT_SCAN_INTERVAL)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry)
    assert "last_error" not in result
    assert result["device"]["firmware"] == {
        "chips": {},
        "current": None,
        "required": None,
        "upgrade_needed": None,
    }


async def test_incomplete_read(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Report an incomplete read separately from a connection failure."""
    device = deepcopy(WAVE_ENHANCE_DEVICE_INFO)
    device.address = ""
    with patch_airthings_ble(device):
        freezer.tick(DEFAULT_SCAN_INTERVAL)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry)
    assert result["last_error"] == "incomplete_read"


async def test_read_history(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Track completed reads across consecutive failures and recovery."""
    incomplete = deepcopy(WAVE_ENHANCE_DEVICE_INFO)
    incomplete.address = ""

    async def timeout(_device: BLEDevice) -> AirthingsDevice:
        freezer.tick(2.125)
        raise TimeoutError("private-error")

    async def recover(_device: BLEDevice) -> AirthingsDevice:
        freezer.tick(0.375)
        return WAVE_ENHANCE_DEVICE_INFO

    with patch_airthings_ble(incomplete):
        freezer.tick(DEFAULT_SCAN_INTERVAL)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    with patch_airthings_ble(side_effect=timeout):
        freezer.tick(DEFAULT_SCAN_INTERVAL)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry)
    assert result["consecutive_read_failures"] == 2
    assert result["last_read_duration_seconds"] == 2.125
    assert result["seconds_since_last_successful_read"] == 2 * DEFAULT_SCAN_INTERVAL + 2

    with patch_airthings_ble(side_effect=recover):
        freezer.tick(DEFAULT_SCAN_INTERVAL)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    freezer.tick(17)
    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded_entry)
    assert result["consecutive_read_failures"] == 0
    assert result["last_read_duration_seconds"] == 0.375
    assert result["seconds_since_last_successful_read"] == 17
    assert "last_error" not in result

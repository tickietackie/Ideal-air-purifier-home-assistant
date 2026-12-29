"""Ideal Pro select entities: fan mode, LED level and auto performance.

All live in the device's Configuration category: HomeKit Bridge skips
entities with an entity category by default, so they add no switch per
option there. The fan entity keeps "auto" as its only preset for the same
reason; the fan mode select offers every mode by name instead.

The LED level select is based on the LED dropdown from Just-Zuul's fork
(https://github.com/Just-Zuul/Fork-of-Ideal-air-purifier-home-assistant).
"""
import asyncio
import logging

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    DOMAIN,
    KEY_AUTO_LEVEL,
    KEY_FAN_MODE,
    KEY_LED_LEVEL,
    build_device_info,
    entity_unique_id,
)
from .fan import PRESET_AUTO, SPEED_ORDER

_LOGGER = logging.getLogger(__name__)

# Option key -> device LED level (command D0..D9). Keys are stable state
# values for automations; their display labels come from the translations.
LED_OFF = "off"
LED_OPTIONS = {LED_OFF: 0, **{str(level): level for level in range(1, 10)}}

# Auto performance, command L0 (quiet) .. L9 (performance).
AUTO_LEVEL_OPTIONS = {str(level): level for level in range(10)}

# Fan mode options: "off" powers the device down, every other option is a
# device mode (auto, quiet, speed_1-3, turbo); setting a mode powers it on.
FAN_OFF = "off"
FAN_MODE_OPTIONS = [FAN_OFF, PRESET_AUTO] + SPEED_ORDER


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up the Ideal Pro select entities."""
    data = hass.data[DOMAIN][entry.entry_id]
    api = data["api"]
    coordinator = data["coordinator"]
    device_info = build_device_info(entry)
    async_add_entities(
        [
            IdealProFanModeSelect(api, coordinator, device_info, entry.entry_id),
            IdealProLedSelect(api, coordinator, device_info, entry.entry_id),
            IdealProAutoLevelSelect(api, coordinator, device_info, entry.entry_id),
        ],
        True,
    )


class IdealProFanModeSelect(CoordinatorEntity, SelectEntity):
    """Fan mode by name (off, auto, quiet, speed 1-3, turbo)."""

    _attr_name = "Ideal Pro Fan Mode"
    _attr_icon = "mdi:fan"
    _attr_translation_key = "fan_mode"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = FAN_MODE_OPTIONS

    def __init__(self, api, coordinator, device_info, entry_id):
        super().__init__(coordinator)
        self._api = api
        self._attr_unique_id = entity_unique_id(entry_id, KEY_FAN_MODE)
        self._attr_device_info = device_info

    @property
    def current_option(self):
        """Return the current fan mode, None if unknown."""
        data = self.coordinator.data or {}
        if data.get("power") == "off":
            return FAN_OFF
        mode = data.get("fan_speed")
        return mode if mode in FAN_MODE_OPTIONS else None

    async def async_select_option(self, option: str) -> None:
        """Switch the device off or to the chosen fan mode."""
        if option not in FAN_MODE_OPTIONS:
            _LOGGER.error("Invalid fan mode option: %s", option)
            return

        _LOGGER.debug("Setting fan mode to %s via select", option)
        if option == FAN_OFF:
            success = await self._api.async_turn_off()
            new_state = {"power": "off", "fan_speed": "off", "speed_level": 0}
        else:
            success = await self._api.async_set_fan_speed_verified(option)
            # Setting a mode also powers the device on.
            new_state = {
                "power": "on",
                "fan_speed": option,
                "speed_level": (
                    SPEED_ORDER.index(option) + 1 if option in SPEED_ORDER else None
                ),
            }

        if success:
            if self.coordinator.data is not None:
                self.coordinator.data.update(new_state)
            self.async_write_ha_state()
        else:
            _LOGGER.warning("Failed to set fan mode to %s after retries", option)

        await asyncio.sleep(0.3)
        await self.coordinator.async_request_refresh()
        if not success:
            raise HomeAssistantError(f"Ideal Pro did not confirm fan mode {option}")


class IdealProLevelSelect(CoordinatorEntity, SelectEntity):
    """Base class for a device level (0-9) picked as an option."""

    _attr_entity_category = EntityCategory.CONFIG
    _data_key = ""
    _levels: dict = {}

    def __init__(self, api, coordinator, device_info, entry_id):
        super().__init__(coordinator)
        self._api = api
        self._attr_unique_id = entity_unique_id(entry_id, self._data_key)
        self._attr_device_info = device_info

    async def _async_set_level(self, level: int) -> bool:
        """Send the level to the device, True once confirmed."""
        raise NotImplementedError

    @property
    def current_option(self):
        """Return the current level as option key, None if unknown."""
        level = (self.coordinator.data or {}).get(self._data_key)
        return next((opt for opt, value in self._levels.items() if value == level), None)

    async def async_select_option(self, option: str) -> None:
        """Set the level chosen in the select."""
        level = self._levels.get(option)
        if level is None:
            _LOGGER.error("Invalid %s option: %s", self._data_key, option)
            return

        _LOGGER.debug("Setting %s to %d via select", self._data_key, level)
        success = await self._async_set_level(level)
        if success:
            if self.coordinator.data is not None:
                self.coordinator.data[self._data_key] = level
            self.async_write_ha_state()
        else:
            _LOGGER.warning("Failed to set %s to %d after retries", self._data_key, level)

        await asyncio.sleep(0.3)
        await self.coordinator.async_request_refresh()
        if not success:
            raise HomeAssistantError(f"Ideal Pro did not confirm {self._data_key} {level}")


class IdealProLedSelect(IdealProLevelSelect):
    """LED brightness as exact levels, complementing the LED light entity."""

    _attr_name = "Ideal Pro LED Level"
    _attr_icon = "mdi:brightness-6"
    _attr_translation_key = "led_level"
    _attr_options = list(LED_OPTIONS)
    _data_key = KEY_LED_LEVEL
    _levels = LED_OPTIONS

    async def _async_set_level(self, level: int) -> bool:
        return await self._api.async_set_brightness_verified(level)


class IdealProAutoLevelSelect(IdealProLevelSelect):
    """Auto mode performance ("Auto Settings" in the vendor app).

    Sets how fast the fan runs in auto stages 2 and 3. A WLAN reset puts the
    purifier back to 5.
    """

    _attr_name = "Ideal Pro Auto Performance"
    _attr_icon = "mdi:fan-auto"
    _attr_translation_key = "auto_level"
    _attr_options = list(AUTO_LEVEL_OPTIONS)
    _data_key = KEY_AUTO_LEVEL
    _levels = AUTO_LEVEL_OPTIONS

    async def _async_set_level(self, level: int) -> bool:
        return await self._api.async_set_auto_level_verified(level)

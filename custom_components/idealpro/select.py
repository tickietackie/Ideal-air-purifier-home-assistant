"""Ideal Pro LED brightness as a select entity (exact levels off, 1-9).

Based on the LED dropdown from Just-Zuul's fork
(https://github.com/Just-Zuul/Fork-of-Ideal-air-purifier-home-assistant).
"""
import asyncio
import logging

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, build_device_info

_LOGGER = logging.getLogger(__name__)

# Option key -> device LED level (command D0..D9). Keys are stable state
# values for automations; their display labels come from the translations.
LED_OFF = "off"
LED_OPTIONS = {LED_OFF: 0, **{str(level): level for level in range(1, 10)}}
LEVEL_TO_OPTION = {level: option for option, level in LED_OPTIONS.items()}


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up the Ideal Pro LED level select entity."""
    data = hass.data[DOMAIN][entry.entry_id]
    api = data["api"]
    coordinator = data["coordinator"]
    device_info = build_device_info(api.host)
    async_add_entities([IdealProLedSelect(api, coordinator, device_info)], True)


class IdealProLedSelect(CoordinatorEntity, SelectEntity):
    """LED brightness as exact levels, complementing the LED light entity.

    Placed in the device's configuration section: HomeKit Bridge skips
    entities with an entity category by default, so this does not add one
    switch per option there.
    """

    _attr_name = "Ideal Pro LED Level"
    _attr_icon = "mdi:brightness-6"
    _attr_translation_key = "led_level"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = list(LED_OPTIONS)

    def __init__(self, api, coordinator, device_info):
        super().__init__(coordinator)
        self._api = api
        self._attr_unique_id = f"idealpro_{api.host}_led_select"
        self._attr_device_info = device_info

    @property
    def current_option(self):
        """Return the current LED level as option key, None if unknown."""
        data = self.coordinator.data or {}
        level = data.get("led_level")
        return LEVEL_TO_OPTION.get(level) if isinstance(level, int) else None

    async def async_select_option(self, option: str) -> None:
        """Set the LED level chosen in the select."""
        level = LED_OPTIONS.get(option)
        if level is None:
            _LOGGER.error("Invalid LED level option: %s", option)
            return

        _LOGGER.debug("Setting LED level to %d via select", level)
        success = await self._api.async_set_brightness_verified(level)

        if success:
            if self.coordinator.data is not None:
                self.coordinator.data["led_level"] = level
            self.async_write_ha_state()
        else:
            _LOGGER.warning("Failed to set LED level to %d after retries", level)

        await asyncio.sleep(0.3)
        await self.coordinator.async_request_refresh()

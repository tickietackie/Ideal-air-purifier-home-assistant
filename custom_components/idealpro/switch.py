from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
import asyncio
import logging
from .const import DOMAIN, KEY_SWITCH, build_device_info, entity_unique_id

_LOGGER = logging.getLogger(__name__)   

async def async_setup_entry(hass, entry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    api = data["api"]
    coordinator = data["coordinator"]
    device_info = build_device_info(entry)
    async_add_entities([IdealProSwitch(api, coordinator, device_info, entry.entry_id)], True)

class IdealProSwitch(CoordinatorEntity, SwitchEntity):
    def __init__(self, api, coordinator, device_info, entry_id):
        super().__init__(coordinator)
        self._api = api
        self._attr_name = "Ideal Pro"
        self._attr_unique_id = entity_unique_id(entry_id, KEY_SWITCH)
        self._attr_device_info = device_info

    @property
    def is_on(self):
        data = self.coordinator.data or {}
        power = data.get("power")
        if power == "off":
            return False
        if power == "on":
            # any active mode: auto or manual
            return True
        # None -> HA renders "unknown" instead of showing off
        return None

    async def async_turn_on(self, **kwargs):
        _LOGGER.debug("Starting turning on device...")
        
        # Use state-aware turn_on with verification and retries
        success = await self._api.async_turn_on()
        
        if success:
            _LOGGER.debug("Device confirmed ON, updating UI")
            if self.coordinator.data:
                self.coordinator.data["power"] = "on"
            self.async_write_ha_state()
        else:
            _LOGGER.warning("Failed to turn on device after retries")
        
        # Request a coordinator refresh to sync state
        await asyncio.sleep(0.3)
        await self.coordinator.async_request_refresh()
        if not success:
            raise HomeAssistantError("Ideal Pro did not confirm turning on")

    async def async_turn_off(self, **kwargs):
        _LOGGER.debug("Starting turning off device...")
        
        # Use state-aware turn_off with verification and retries
        success = await self._api.async_turn_off()
        
        if success:
            _LOGGER.debug("Device confirmed OFF, updating UI")
            if self.coordinator.data:
                self.coordinator.data["power"] = "off"
            self.async_write_ha_state()
        else:
            _LOGGER.warning("Failed to turn off device after retries")
        
        # Request a coordinator refresh to sync state
        await asyncio.sleep(0.3)
        await self.coordinator.async_request_refresh()
        if not success:
            raise HomeAssistantError("Ideal Pro did not confirm turning off")

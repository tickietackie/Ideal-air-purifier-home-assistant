from homeassistant.const import CONF_HOST
from homeassistant.helpers.device_registry import DeviceInfo

DOMAIN = "idealpro"
DEFAULT_PORT = 8899
PLATFORMS = ["switch", "light", "fan", "sensor", "select"]

# Entity keys; the unique_id is "<config entry id>_<key>".
KEY_SWITCH = "switch"
KEY_FAN = "fan"
KEY_LED = "led"
KEY_PM25 = "pm25"
KEY_FAN_MODE = "fan_mode"
KEY_LED_LEVEL = "led_level"


def diagnostic_key(field: str) -> str:
    """Return the entity key of a diagnostic sensor for a raw status field."""
    return f"s_{field.lower()}"


def entity_unique_id(entry_id: str, key: str) -> str:
    """Return a unique_id that survives IP changes and allows several devices."""
    return f"{entry_id}_{key}"


def build_device_info(entry) -> DeviceInfo:
    """Return the shared device info for all entities of one config entry.

    The identifier is the config entry id: an IP change (e.g. after a router
    swap) keeps the same device, and several purifiers do not collide.
    """
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="Ideal Pro",
        manufacturer="Ideal",
        configuration_url=f"http://{entry.data[CONF_HOST]}",
    )

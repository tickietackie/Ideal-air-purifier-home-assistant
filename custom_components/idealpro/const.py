import re

from homeassistant.const import CONF_HOST
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo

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
KEY_AUTO_LEVEL = "auto_level"

_MAC_RE = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")


def is_mac(value) -> bool:
    """True for a MAC address as used for config entry unique_ids."""
    return isinstance(value, str) and _MAC_RE.fullmatch(value) is not None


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
    extra = {}
    if is_mac(entry.unique_id):
        # Lets Home Assistant's DHCP watcher match the device after an IP
        # change ("registered_devices" in manifest.json).
        extra["connections"] = {(CONNECTION_NETWORK_MAC, entry.unique_id)}
    # Passed to the constructor: DeviceInfo is a dataclass in recent Home
    # Assistant versions and item assignment is deprecated.
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="Ideal Pro",
        manufacturer="Ideal",
        configuration_url=f"http://{entry.data[CONF_HOST]}",
        **extra,
    )

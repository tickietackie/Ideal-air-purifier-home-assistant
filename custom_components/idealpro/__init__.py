import logging
import time
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import hf_module
from .api import IdealProAPI
from .const import DOMAIN, DEFAULT_PORT, PLATFORMS, is_mac
from .migration import async_migrate_registries

_LOGGER = logging.getLogger(__name__)

# How often an unreachable purifier may be searched for by its MAC address.
REDISCOVER_INTERVAL = 300.0


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate old config entries."""
    if entry.version > 1:
        # Downgrade from a future major version: refuse to load.
        return False

    if entry.minor_version < 2:
        # 1.2: entry-based unique_ids and device identifier.
        await async_migrate_registries(hass, entry)
        updates = {"minor_version": 2}
        # Very old entries have no unique_id, so a second "add" of the same
        # host was not detected as a duplicate.
        host = entry.data[CONF_HOST]
        if entry.unique_id is None and not any(
            other.unique_id == host
            for other in hass.config_entries.async_entries(DOMAIN)
        ):
            updates["unique_id"] = host
        hass.config_entries.async_update_entry(entry, **updates)

    return True


async def async_adopt_mac_unique_id(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Switch an entry's unique_id from its IP address to the purifier's MAC.

    Entries created before 1.3 use the host as unique_id. The MAC survives
    IP changes and lets DHCP discovery update the address. Best effort: if
    the Wi-Fi module does not answer, the next start tries again.
    """
    if is_mac(entry.unique_id):
        return
    info = await hass.async_add_executor_job(hf_module.hello, entry.data[CONF_HOST])
    if not info or not hf_module.is_ideal_module(info["module_id"]):
        return
    mac = info["mac"]
    if any(
        other.unique_id == mac
        for other in hass.config_entries.async_entries(DOMAIN)
        if other.entry_id != entry.entry_id
    ):
        return
    _LOGGER.debug("Using MAC %s as unique_id of %s", mac, entry.title)
    hass.config_entries.async_update_entry(entry, unique_id=mac)


class Rediscovery:
    """Find a purifier again by its MAC address after its IP changed."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: IdealProAPI):
        self.hass = hass
        self.entry = entry
        self.api = api
        self._last_attempt = None

    async def async_try(self) -> bool:
        """Return True if the purifier was found at a new address."""
        mac = self.entry.unique_id
        if not is_mac(mac):
            return False
        now = time.monotonic()
        if self._last_attempt is not None and now - self._last_attempt < REDISCOVER_INTERVAL:
            return False
        self._last_attempt = now

        found = await self.hass.async_add_executor_job(hf_module.discover, 2.0)
        match = next((m for m in found if m["mac"] == mac), None)
        if match is None or match["ip"] == self.api.host:
            return False

        old, new = self.api.host, match["ip"]
        _LOGGER.info("Ideal Pro %s moved from %s to %s", mac, old, new)
        self.api.host = new
        updates = {"data": {**self.entry.data, CONF_HOST: new}}
        if self.entry.title == f"Ideal {old}":
            updates["title"] = f"Ideal {new}"
        self.hass.config_entries.async_update_entry(self.entry, **updates)
        return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await async_adopt_mac_unique_id(hass, entry)

    host = entry.data[CONF_HOST]
    api = IdealProAPI(host, port=DEFAULT_PORT)
    rediscovery = Rediscovery(hass, entry, api)

    async def async_read():
        raw = await api.async_handshake_and_read()
        status = api.parse_status(raw or "")
        # An unreadable status must never overwrite the last known state:
        # it would flip the switch to "off" until the next good poll.
        if status.get("power") == "unknown":
            raise UpdateFailed(f"unreadable status: {raw!r}")
        return status

    async def async_update():
        try:
            return await async_read()
        except UpdateFailed:
            raise
        except Exception as err:
            # Unreachable: the router may have handed out a new address.
            if await rediscovery.async_try():
                try:
                    return await async_read()
                except UpdateFailed:
                    raise
                except Exception as retry_err:
                    raise UpdateFailed(retry_err) from retry_err
            raise UpdateFailed(err) from err

    coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name=f"{DOMAIN} coordinator {host}",
        update_method=async_update,
        update_interval=timedelta(seconds=30),
    )

    # first refresh
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = {
        "api": api,
        "coordinator": coordinator,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True

async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok

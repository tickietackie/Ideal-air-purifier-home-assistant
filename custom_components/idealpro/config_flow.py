"""Config flow for Ideal Pro air purifiers.

Adding a purifier:
  * "user": searches the network (UDP broadcast to the Wi-Fi module) and
    offers every purifier found; otherwise a menu leads to the manual IP
    entry or the guide for a purifier that is not on Wi-Fi yet.
  * "dhcp": Home Assistant's DHCP watcher reports a device with the module
    vendor's MAC prefix; known purifiers get their new IP address, new ones
    are offered for setup.

Reconfigure (menu):
  * "reconfigure_host": enter a new IP address by hand.
  * "wifi": move the purifier to another Wi-Fi network; the list of networks
    comes from the purifier's own scan.

The config entry's unique_id is the purifier's MAC address, so a changed IP
address never creates a second entry.
"""

import logging

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from . import hf_module
from .api import IdealProAPI
from .const import DOMAIN, is_mac

_LOGGER = logging.getLogger(__name__)

CONF_DEVICE = "device"
CONF_SSID = "ssid"
CONF_PASSWORD = "password"
MANUAL = "manual"

DISCOVERY_TIMEOUT = 2.0


async def _async_validate_host(host: str) -> dict:
    """Return form errors, empty if a purifier answers on this host."""
    api = IdealProAPI(host)
    try:
        raw = await api.async_handshake_and_read(timeout=2.0)
    except Exception:
        return {"base": "cannot_connect"}
    if api.parse_status(raw)["power"] == "unknown":
        return {"base": "no_response"}
    return {}


def _title(host: str) -> str:
    return f"Ideal {host}"


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1
    # 2: entry-based unique_ids and device identifier (see migration.py).
    MINOR_VERSION = 2

    def __init__(self) -> None:
        self._discovered: dict[str, dict] = {}
        self._host: str | None = None
        self._networks: list[dict] = []

    # --- helpers -------------------------------------------------------------

    def _configured(self) -> tuple[set, set]:
        """Return (unique_ids, hosts) of the existing entries."""
        entries = self._async_current_entries(include_ignore=False)
        return (
            {e.unique_id for e in entries},
            {e.data.get(CONF_HOST) for e in entries},
        )

    async def _async_discover_new(self) -> dict[str, dict]:
        """Search the network for purifiers that are not set up yet."""
        found = await self.hass.async_add_executor_job(
            hf_module.discover, DISCOVERY_TIMEOUT
        )
        unique_ids, hosts = self._configured()
        return {
            m["mac"]: m
            for m in found
            if hf_module.is_ideal_module(m["module_id"])
            and m["mac"] not in unique_ids
            and m["ip"] not in hosts
        }

    async def _async_mac_of(self, host: str) -> str | None:
        info = await self.hass.async_add_executor_job(hf_module.hello, host)
        if info and hf_module.is_ideal_module(info["module_id"]):
            return info["mac"]
        return None

    async def _async_create(self, host: str, mac: str | None):
        """Set the unique_id (MAC, or the host if unknown) and create the entry."""
        await self.async_set_unique_id(mac or host)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        self._async_abort_entries_match({CONF_HOST: host})
        return self.async_create_entry(title=_title(host), data={CONF_HOST: host})

    # --- adding a purifier ---------------------------------------------------

    async def async_step_user(self, user_input=None):
        self._discovered = await self._async_discover_new()
        if self._discovered:
            return await self.async_step_pick_device()
        return self.async_show_menu(
            step_id="user", menu_options=["new_device", "manual"]
        )

    async def async_step_pick_device(self, user_input=None):
        errors = {}
        if user_input is not None:
            choice = user_input[CONF_DEVICE]
            if choice == MANUAL:
                return await self.async_step_manual()
            device = self._discovered[choice]
            errors = await _async_validate_host(device["ip"])
            if not errors:
                return await self._async_create(device["ip"], device["mac"])

        options = {
            mac: f"{info['ip']} ({mac})" for mac, info in self._discovered.items()
        }
        options[MANUAL] = "Enter IP address manually"
        return self.async_show_form(
            step_id="pick_device",
            data_schema=vol.Schema({vol.Required(CONF_DEVICE): vol.In(options)}),
            errors=errors,
        )

    async def async_step_manual(self, user_input=None):
        errors = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            self._async_abort_entries_match({CONF_HOST: host})
            errors = await _async_validate_host(host)
            if not errors:
                return await self._async_create(host, await self._async_mac_of(host))

        data_schema = vol.Schema({vol.Required(CONF_HOST): str})
        return self.async_show_form(
            step_id="manual", data_schema=data_schema, errors=errors
        )

    async def async_step_new_device(self, user_input=None):
        """Guide for a purifier that is not on Wi-Fi yet, then search again."""
        errors = {}
        if user_input is not None:
            self._discovered = await self._async_discover_new()
            if self._discovered:
                return await self.async_step_pick_device()
            errors["base"] = "not_found"
        return self.async_show_form(
            step_id="new_device",
            data_schema=vol.Schema({}),
            errors=errors,
            description_placeholders={
                "ssid": hf_module.SETUP_AP_SSID,
                "url": f"http://{hf_module.SETUP_AP_HOST}",
            },
        )

    async def async_step_dhcp(self, discovery_info):
        """A device with the Wi-Fi module's MAC prefix asked for an address."""
        host = discovery_info.ip
        mac = hf_module.format_mac(discovery_info.macaddress)
        await self.async_set_unique_id(mac)
        # Known purifier: store its (possibly new) address and reload it.
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        # Entries created before 1.3 may still use the host as unique_id.
        self._async_abort_entries_match({CONF_HOST: host})

        info = await self.hass.async_add_executor_job(hf_module.hello, host)
        if not info or not hf_module.is_ideal_module(info["module_id"]):
            return self.async_abort(reason="not_ideal_device")

        self._host = host
        self.context["title_placeholders"] = {"name": f"Ideal Pro ({host})"}
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(self, user_input=None):
        errors = {}
        if user_input is not None:
            errors = await _async_validate_host(self._host)
            if not errors:
                return self.async_create_entry(
                    title=_title(self._host), data={CONF_HOST: self._host}
                )
        self._set_confirm_only()
        return self.async_show_form(
            step_id="discovery_confirm",
            errors=errors,
            description_placeholders={"host": self._host},
        )

    # --- reconfigure -----------------------------------------------------------

    async def async_step_reconfigure(self, user_input=None):
        return self.async_show_menu(
            step_id="reconfigure", menu_options=["reconfigure_host", "wifi"]
        )

    async def async_step_reconfigure_host(self, user_input=None):
        """Change the host, e.g. after the purifier got a new IP address."""
        entry = self._get_reconfigure_entry()
        errors = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            errors = await _async_validate_host(host)
            if not errors:
                mac = await self._async_mac_of(host)
                unique_id = entry.unique_id
                if is_mac(unique_id):
                    if mac and mac != unique_id:
                        return self.async_abort(reason="wrong_device")
                elif mac:
                    unique_id = mac
                else:
                    unique_id = host
                if unique_id != entry.unique_id:
                    # Refuse an address or device another entry already uses.
                    await self.async_set_unique_id(unique_id)
                    self._abort_if_unique_id_configured()
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=unique_id,
                    title=_title(host),
                    data_updates={CONF_HOST: host},
                )

        data_schema = vol.Schema(
            {vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str}
        )
        return self.async_show_form(
            step_id="reconfigure_host", data_schema=data_schema, errors=errors
        )

    async def async_step_wifi(self, user_input=None):
        """Move the purifier to another Wi-Fi network."""
        entry = self._get_reconfigure_entry()
        host = entry.data[CONF_HOST]
        errors = {}

        if user_input is not None:
            ssid = user_input[CONF_SSID].strip()
            password = user_input.get(CONF_PASSWORD) or ""
            network = next((n for n in self._networks if n["ssid"] == ssid), None)
            if network is not None:
                security = hf_module.security_for(network)
            else:
                # Not in the scan (hidden or out of range): assume WPA2.
                security = ("WPA2PSK", "AES") if password else ("OPEN", "NONE")
            if security is None:
                errors["base"] = "wep_unsupported"
            elif hf_module.validate_credentials(ssid, password, security[0]):
                errors["base"] = (
                    "password_not_needed" if security[0] == "OPEN" else "invalid_password"
                )
            else:
                try:
                    await self.hass.async_add_executor_job(
                        hf_module.change_network,
                        host,
                        ssid,
                        password,
                        security[0],
                        security[1],
                        entry.unique_id if is_mac(entry.unique_id) else None,
                    )
                except (hf_module.ModuleError, OSError) as err:
                    _LOGGER.warning("Changing the Wi-Fi network failed: %s", err)
                    errors["base"] = "wifi_failed"
                else:
                    return self.async_abort(
                        reason="wifi_changed", description_placeholders={"ssid": ssid}
                    )

        if not self._networks:
            try:
                self._networks = await self.hass.async_add_executor_job(
                    hf_module.scan_networks, host
                )
            except (hf_module.ModuleError, OSError) as err:
                _LOGGER.debug("Wi-Fi scan failed: %s", err)
                return self.async_abort(reason="cannot_connect")
        current = await self.hass.async_add_executor_job(
            hf_module.current_network, host
        )

        options = [
            SelectOptionDict(value=n["ssid"], label=f"{n['ssid']} ({n['signal']} %)")
            for n in self._networks
        ]
        ssid_field = (
            vol.Required(CONF_SSID, default=current)
            if current
            else vol.Required(CONF_SSID)
        )
        data_schema = vol.Schema(
            {
                ssid_field: SelectSelector(
                    SelectSelectorConfig(
                        options=options,
                        custom_value=True,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(CONF_PASSWORD): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="wifi",
            data_schema=data_schema,
            errors=errors,
            description_placeholders={"current": current or "-"},
        )

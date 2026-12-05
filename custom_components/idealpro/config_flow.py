import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST

from .api import IdealProAPI
from .const import DOMAIN


async def _async_validate_host(host: str) -> dict:
    """Return form errors, empty if the device answers on this host."""
    api = IdealProAPI(host)
    try:
        raw = await api.async_handshake_and_read(timeout=2.0)
    except Exception:
        return {"base": "cannot_connect"}
    if not raw:
        return {"base": "no_response"}
    return {}


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1
    # 2: entry-based unique_ids and device identifier (see migration.py).
    MINOR_VERSION = 2

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            await self.async_set_unique_id(host)
            self._abort_if_unique_id_configured()
            errors = await _async_validate_host(host)
            if not errors:
                return self.async_create_entry(title=f"Ideal {host}", data={CONF_HOST: host})

        data_schema = vol.Schema({vol.Required(CONF_HOST, default="192.168.178.112"): str})
        return self.async_show_form(step_id="user", data_schema=data_schema, errors=errors)

    async def async_step_reconfigure(self, user_input=None):
        """Change the host, e.g. after the purifier got a new IP address."""
        entry = self._get_reconfigure_entry()
        errors = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            if host != entry.unique_id:
                # Refuse a host that another entry already uses.
                await self.async_set_unique_id(host)
                self._abort_if_unique_id_configured()
            errors = await _async_validate_host(host)
            if not errors:
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=host,
                    title=f"Ideal {host}",
                    data_updates={CONF_HOST: host},
                )

        data_schema = vol.Schema(
            {vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str}
        )
        return self.async_show_form(
            step_id="reconfigure", data_schema=data_schema, errors=errors
        )

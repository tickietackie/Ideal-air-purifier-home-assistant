#!/usr/bin/env python3
"""Offline tests for the config flow, MAC adoption and IP rediscovery.

Home Assistant's flow machinery is replaced by a small stand-in that keeps
the semantics the flow relies on (unique_id checks abort, update-on-abort,
menus, forms). The Wi-Fi module and the purifier's TCP check are faked.

    python3 test/test_config_flow.py
"""

import os
import sys
import types
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ha_test_utils import _install_ha_stubs, _stub_module, load_component, run  # noqa: E402

_install_ha_stubs()


# --- stand-ins for voluptuous, selectors and the flow base class -------------


class _Marker:
    def __init__(self, key, default=None):
        self.key = key
        self.default = default


def _install_flow_stubs():
    if "voluptuous" not in sys.modules:
        try:
            import voluptuous  # noqa: F401
        except ImportError:
            vol = types.ModuleType("voluptuous")
            vol.Schema = lambda schema: schema
            vol.Required = _Marker
            vol.Optional = _Marker
            vol.In = lambda options: ("in", options)
            sys.modules["voluptuous"] = vol

    selector = _stub_module("homeassistant.helpers.selector")
    selector.SelectOptionDict = dict
    selector.SelectSelectorConfig = lambda **kw: kw
    selector.SelectSelector = lambda config: ("select", config)
    selector.SelectSelectorMode = SimpleNamespace(DROPDOWN="dropdown")
    selector.TextSelectorConfig = lambda **kw: kw
    selector.TextSelector = lambda config: ("text", config)
    selector.TextSelectorType = SimpleNamespace(PASSWORD="password")

    sys.modules["homeassistant.core"].HomeAssistant = object
    if not hasattr(sys.modules["homeassistant.helpers.entity_registry"], "async_get"):
        sys.modules["homeassistant.helpers.entity_registry"].async_get = None

    config_entries = _stub_module("homeassistant.config_entries")
    config_entries.ConfigEntry = object
    config_entries.ConfigFlow = FakeConfigFlow
    sys.modules["homeassistant"].config_entries = config_entries


class AbortFlow(Exception):
    def __init__(self, reason, placeholders=None):
        super().__init__(reason)
        self.reason = reason
        self.placeholders = placeholders


class FakeConfigFlow:
    """Just enough of homeassistant.config_entries.ConfigFlow."""

    def __init_subclass__(cls, domain=None, **kw):
        super().__init_subclass__(**kw)
        cls.DOMAIN = domain

    # Like Home Assistant's flow manager, flow_for() sets these after
    # construction; the integration's __init__ need not call super().
    hass = None
    unique_id = None
    reconfigure_entry = None
    confirm_only = False

    # unique_id handling ------------------------------------------------------
    async def async_set_unique_id(self, unique_id):
        self.unique_id = unique_id

    def _abort_if_unique_id_configured(self, updates=None):
        for entry in self.hass.config_entries.entries:
            if entry.unique_id == self.unique_id:
                if updates:
                    entry.data = {**entry.data, **updates}
                    entry.reloaded = True
                raise AbortFlow("already_configured")

    def _async_abort_entries_match(self, match):
        for entry in self.hass.config_entries.entries:
            if all(entry.data.get(k) == v for k, v in match.items()):
                raise AbortFlow("already_configured")

    def _async_current_entries(self, include_ignore=True):
        return list(self.hass.config_entries.entries)

    def _get_reconfigure_entry(self):
        return self.reconfigure_entry

    def _set_confirm_only(self):
        self.confirm_only = True

    # results -------------------------------------------------------------------
    def async_show_form(self, step_id, data_schema=None, errors=None,
                        description_placeholders=None):
        return {"type": "form", "step_id": step_id, "schema": data_schema,
                "errors": errors or {}, "placeholders": description_placeholders}

    def async_show_menu(self, step_id, menu_options):
        return {"type": "menu", "step_id": step_id, "menu_options": menu_options}

    def async_create_entry(self, title, data):
        return {"type": "create_entry", "title": title, "data": data,
                "unique_id": self.unique_id}

    def async_abort(self, reason, description_placeholders=None):
        return {"type": "abort", "reason": reason,
                "placeholders": description_placeholders}

    def async_update_reload_and_abort(self, entry, unique_id=None, title=None,
                                      data_updates=None):
        entry.unique_id = unique_id
        entry.title = title
        entry.data = {**entry.data, **(data_updates or {})}
        return {"type": "abort", "reason": "reconfigure_successful"}


_install_flow_stubs()
config_flow = load_component("config_flow")
integration = load_component("__init__")
hf = load_component("hf_module")

MAC_A = "28:9c:6e:00:00:0a"
MAC_B = "28:9c:6e:00:00:0b"


# --- fakes for Home Assistant and the devices --------------------------------


class Entry(SimpleNamespace):
    def __init__(self, host, unique_id, entry_id="e1", title=None):
        super().__init__(
            entry_id=entry_id,
            unique_id=unique_id,
            data={"host": host},
            title=title or f"Ideal {host}",
            reloaded=False,
        )


class ConfigEntries:
    def __init__(self, entries=()):
        self.entries = list(entries)

    def async_entries(self, domain=None):
        return list(self.entries)

    def async_update_entry(self, entry, **changes):
        for key, value in changes.items():
            setattr(entry, key, value)


class Hass:
    def __init__(self, entries=()):
        self.config_entries = ConfigEntries(entries)

    async def async_add_executor_job(self, func, *args):
        return func(*args)


class Network:
    """Fake LAN: Wi-Fi modules by IP, plus purifiers answering on TCP."""

    def __init__(self, modules=None, tcp=None):
        self.modules = modules or {}  # ip -> (mac, module_id)
        self.tcp = set(tcp if tcp is not None else self.modules)
        self.scan = []
        self.current = "Home Net"
        self.changed = []
        self.change_error = None

    def install(self):
        def discover(timeout=2.0, *a, **kw):
            return [{"ip": ip, "mac": mac, "module_id": mid}
                    for ip, (mac, mid) in self.modules.items()]

        def hello(host, *a, **kw):
            if host not in self.modules:
                return None
            mac, mid = self.modules[host]
            return {"ip": host, "mac": mac, "module_id": mid}

        def scan_networks(host, *a, **kw):
            return list(self.scan)

        def current_network(host, *a, **kw):
            return self.current

        def change_network(host, ssid, password, auth, encryption, mac=None):
            if self.change_error:
                raise self.change_error
            self.changed.append((host, ssid, password, auth, encryption, mac))

        async def validate(host):
            return {} if host in self.tcp else {"base": "cannot_connect"}

        fake = types.SimpleNamespace(
            discover=discover, hello=hello, scan_networks=scan_networks,
            current_network=current_network, change_network=change_network,
            is_ideal_module=hf.is_ideal_module, format_mac=hf.format_mac,
            ModuleError=hf.ModuleError, SETUP_AP_SSID=hf.SETUP_AP_SSID,
            SETUP_AP_HOST=hf.SETUP_AP_HOST, security_for=hf.security_for,
            validate_credentials=hf.validate_credentials,
        )
        config_flow.hf_module = fake
        config_flow._async_validate_host = validate
        integration.hf_module = fake
        return self


def flow_for(hass, entry=None):
    flow = config_flow.ConfigFlow()
    flow.hass = hass
    flow.context = {}
    flow.reconfigure_entry = entry
    return flow


async def step(coro):
    """Run a flow step; turn AbortFlow into an abort result like HA does."""
    try:
        return await coro
    except AbortFlow as err:
        return {"type": "abort", "reason": err.reason}


# --- adding a purifier --------------------------------------------------------


def test_user_offers_only_new_purifiers():
    async def scenario():
        Network({
            "10.0.0.5": (MAC_A, "IDEAL"),
            "10.0.0.6": (MAC_B, "IDEAL_NET"),
            "10.0.0.7": ("28:9c:6e:00:00:0c", "HF-LPT120"),  # other product
        }).install()
        hass = Hass([Entry("10.0.0.6", MAC_B)])
        flow = flow_for(hass)
        result = await step(flow.async_step_user())
        assert result["step_id"] == "pick_device"
        _kind, options = result["schema"][next(iter(result["schema"]))]
        assert list(options) == [MAC_A, "manual"]

        result = await step(flow.async_step_pick_device({"device": MAC_A}))
        assert result["type"] == "create_entry"
        assert result["unique_id"] == MAC_A
        assert result["data"] == {"host": "10.0.0.5"}
    run(scenario())


def test_user_without_discovery_shows_menu_and_new_device_guide():
    async def scenario():
        net = Network().install()
        flow = flow_for(Hass())
        result = await step(flow.async_step_user())
        assert result["type"] == "menu"
        assert result["menu_options"] == ["new_device", "manual"]

        result = await step(flow.async_step_new_device())
        assert result["step_id"] == "new_device"
        assert result["placeholders"]["url"] == "http://10.10.100.254"

        result = await step(flow.async_step_new_device({}))
        assert result["errors"] == {"base": "not_found"}

        # The purifier has joined the network meanwhile.
        net.modules["10.0.0.9"] = (MAC_A, "IDEAL")
        net.tcp.add("10.0.0.9")
        result = await step(flow.async_step_new_device({}))
        assert result["step_id"] == "pick_device"
    run(scenario())


def test_manual_uses_mac_or_falls_back_to_host():
    async def scenario():
        net = Network({"10.0.0.5": (MAC_A, "IDEAL")}, tcp={"10.0.0.5", "10.0.0.8"}).install()
        result = await step(flow_for(Hass()).async_step_manual({"host": " 10.0.0.5 "}))
        assert result["unique_id"] == MAC_A

        # Module does not answer UDP: the host stays the unique_id.
        result = await step(flow_for(Hass()).async_step_manual({"host": "10.0.0.8"}))
        assert result["unique_id"] == "10.0.0.8"

        result = await step(flow_for(Hass()).async_step_manual({"host": "10.0.0.99"}))
        assert result["errors"] == {"base": "cannot_connect"}
        assert net.changed == []
    run(scenario())


def test_manual_refuses_configured_host_and_mac():
    async def scenario():
        Network({"10.0.0.5": (MAC_A, "IDEAL")}).install()
        hass = Hass([Entry("10.0.0.5", "10.0.0.5")])  # pre-1.3 entry
        result = await step(flow_for(hass).async_step_manual({"host": "10.0.0.5"}))
        assert result == {"type": "abort", "reason": "already_configured"}
    run(scenario())


def test_dhcp_updates_known_purifier_address():
    async def scenario():
        Network({"10.0.0.20": (MAC_A, "IDEAL")}).install()
        entry = Entry("10.0.0.5", MAC_A)
        hass = Hass([entry])
        info = SimpleNamespace(ip="10.0.0.20", macaddress="289c6e00000a", hostname="")
        result = await step(flow_for(hass).async_step_dhcp(info))
        assert result["reason"] == "already_configured"
        assert entry.data["host"] == "10.0.0.20" and entry.reloaded
    run(scenario())


def test_dhcp_new_purifier_is_confirmed():
    async def scenario():
        Network({"10.0.0.20": (MAC_A, "IDEAL")}).install()
        flow = flow_for(Hass())
        info = SimpleNamespace(ip="10.0.0.20", macaddress="289c6e00000a", hostname="")
        result = await step(flow.async_step_dhcp(info))
        assert result["step_id"] == "discovery_confirm" and flow.confirm_only
        assert flow.context["title_placeholders"]["name"] == "Ideal Pro (10.0.0.20)"
        result = await step(flow.async_step_discovery_confirm({}))
        assert result["type"] == "create_entry" and result["unique_id"] == MAC_A
    run(scenario())


def test_dhcp_ignores_other_devices_with_the_same_module():
    async def scenario():
        Network({"10.0.0.30": (MAC_B, "HF-LPT120")}).install()
        info = SimpleNamespace(ip="10.0.0.30", macaddress="289c6e00000b", hostname="")
        result = await step(flow_for(Hass()).async_step_dhcp(info))
        assert result["reason"] == "not_ideal_device"
    run(scenario())


# --- reconfigure ----------------------------------------------------------------


def test_reconfigure_menu():
    async def scenario():
        result = await step(flow_for(Hass(), Entry("10.0.0.5", MAC_A)).async_step_reconfigure())
        assert result["menu_options"] == ["reconfigure_host", "wifi"]
    run(scenario())


def test_reconfigure_host_checks_the_device():
    async def scenario():
        Network({"10.0.0.5": (MAC_A, "IDEAL"), "10.0.0.6": (MAC_B, "IDEAL")}).install()
        entry = Entry("10.0.0.4", MAC_A)
        hass = Hass([entry])
        result = await step(flow_for(hass, entry).async_step_reconfigure_host({"host": "10.0.0.6"}))
        assert result["reason"] == "wrong_device"
        result = await step(flow_for(hass, entry).async_step_reconfigure_host({"host": "10.0.0.5"}))
        assert result["reason"] == "reconfigure_successful"
        assert entry.data["host"] == "10.0.0.5" and entry.title == "Ideal 10.0.0.5"
        assert entry.unique_id == MAC_A
    run(scenario())


def test_reconfigure_host_upgrades_legacy_unique_id():
    async def scenario():
        Network({"10.0.0.5": (MAC_A, "IDEAL")}).install()
        entry = Entry("10.0.0.4", "10.0.0.4")
        result = await step(flow_for(Hass([entry]), entry).async_step_reconfigure_host({"host": "10.0.0.5"}))
        assert result["reason"] == "reconfigure_successful"
        assert entry.unique_id == MAC_A
    run(scenario())


SCAN = [
    {"ssid": "Guest", "channel": "6", "auth": "OPEN", "encryption": "NONE", "signal": 100},
    {"ssid": "Home Net", "channel": "6", "auth": "WPA2PSK", "encryption": "AES", "signal": 82},
    {"ssid": "Legacy", "channel": "3", "auth": "SHARED", "encryption": "WEP", "signal": 20},
]


def wifi_flow(net):
    entry = Entry("10.0.0.5", MAC_A)
    net.scan = SCAN
    net.install()
    return flow_for(Hass([entry]), entry)


def test_wifi_form_lists_scanned_networks():
    async def scenario():
        flow = wifi_flow(Network({"10.0.0.5": (MAC_A, "IDEAL")}))
        result = await step(flow.async_step_wifi())
        assert result["step_id"] == "wifi"
        assert result["placeholders"] == {"current": "Home Net"}
        ssid_marker = next(k for k in result["schema"] if k.key == "ssid")
        assert ssid_marker.default == "Home Net"
        _kind, config = result["schema"][ssid_marker]
        assert [o["label"] for o in config["options"]] == [
            "Guest (100 %)", "Home Net (82 %)", "Legacy (20 %)"]
        assert config["custom_value"] is True
    run(scenario())


def test_wifi_change_uses_scanned_security():
    async def scenario():
        net = Network({"10.0.0.5": (MAC_A, "IDEAL")})
        flow = wifi_flow(net)
        await step(flow.async_step_wifi())
        result = await step(flow.async_step_wifi({"ssid": "Home Net", "password": "s3cret-pass"}))
        assert result["reason"] == "wifi_changed"
        assert result["placeholders"] == {"ssid": "Home Net"}
        assert net.changed == [("10.0.0.5", "Home Net", "s3cret-pass", "WPA2PSK", "AES", MAC_A)]
    run(scenario())


def test_wifi_change_validation_errors():
    async def scenario():
        net = Network({"10.0.0.5": (MAC_A, "IDEAL")})
        flow = wifi_flow(net)
        await step(flow.async_step_wifi())
        cases = [
            ({"ssid": "Legacy", "password": "abcdefgh"}, "wep_unsupported"),
            ({"ssid": "Home Net", "password": "short"}, "invalid_password"),
            ({"ssid": "Home Net", "password": "with,comma"}, "invalid_password"),
            ({"ssid": "Guest", "password": "notneeded"}, "password_not_needed"),
        ]
        for user_input, error in cases:
            result = await step(flow.async_step_wifi(user_input))
            assert result["errors"] == {"base": error}, (user_input, result)
        assert net.changed == []
    run(scenario())


def test_wifi_hidden_network_and_open_network():
    async def scenario():
        net = Network({"10.0.0.5": (MAC_A, "IDEAL")})
        flow = wifi_flow(net)
        await step(flow.async_step_wifi())
        await step(flow.async_step_wifi({"ssid": "Hidden", "password": "s3cret-pass"}))
        await step(flow.async_step_wifi({"ssid": "Guest"}))
        assert net.changed == [
            ("10.0.0.5", "Hidden", "s3cret-pass", "WPA2PSK", "AES", MAC_A),
            ("10.0.0.5", "Guest", "", "OPEN", "NONE", MAC_A),
        ]
    run(scenario())


def test_wifi_change_failure_is_reported():
    async def scenario():
        net = Network({"10.0.0.5": (MAC_A, "IDEAL")})
        net.change_error = hf.ModuleError("no answer")
        flow = wifi_flow(net)
        await step(flow.async_step_wifi())
        result = await step(flow.async_step_wifi({"ssid": "Home Net", "password": "s3cret-pass"}))
        assert result["errors"] == {"base": "wifi_failed"}
    run(scenario())


def test_wifi_aborts_when_module_unreachable():
    async def scenario():
        net = Network({"10.0.0.5": (MAC_A, "IDEAL")})
        flow = wifi_flow(net)

        def fail(host, *a, **kw):
            raise hf.ModuleError("no answer")

        config_flow.hf_module.scan_networks = fail
        result = await step(flow.async_step_wifi())
        assert result["reason"] == "cannot_connect"
    run(scenario())


# --- MAC adoption and rediscovery (__init__.py) --------------------------------


def test_setup_adopts_mac_unique_id():
    async def scenario():
        Network({"10.0.0.5": (MAC_A, "IDEAL_NET")}).install()
        entry = Entry("10.0.0.5", "10.0.0.5")
        await integration.async_adopt_mac_unique_id(Hass([entry]), entry)
        assert entry.unique_id == MAC_A

        # Another entry already owns that MAC: leave this one alone.
        twin = Entry("10.0.0.5", "10.0.0.5", entry_id="e2")
        await integration.async_adopt_mac_unique_id(
            Hass([Entry("10.0.0.9", MAC_A), twin]), twin)
        assert twin.unique_id == "10.0.0.5"

        # Module silent: unchanged, retried on the next start.
        Network({}).install()
        silent = Entry("10.0.0.5", "10.0.0.5")
        await integration.async_adopt_mac_unique_id(Hass([silent]), silent)
        assert silent.unique_id == "10.0.0.5"
    run(scenario())


def test_rediscovery_follows_new_ip_and_is_rate_limited():
    async def scenario():
        net = Network({"10.0.0.20": (MAC_A, "IDEAL")}).install()
        entry = Entry("10.0.0.5", MAC_A)
        api = SimpleNamespace(host="10.0.0.5")
        rediscovery = integration.Rediscovery(Hass([entry]), entry, api)
        assert await rediscovery.async_try() is True
        assert api.host == "10.0.0.20"
        assert entry.data["host"] == "10.0.0.20"
        assert entry.title == "Ideal 10.0.0.20"

        net.modules = {"10.0.0.21": (MAC_A, "IDEAL")}
        net.install()
        assert await rediscovery.async_try() is False  # within 5 minutes
        rediscovery._last_attempt -= integration.REDISCOVER_INTERVAL + 1
        assert await rediscovery.async_try() is True
        assert api.host == "10.0.0.21"
    run(scenario())


def test_rediscovery_needs_mac_and_keeps_custom_title():
    async def scenario():
        Network({"10.0.0.20": (MAC_A, "IDEAL")}).install()
        legacy = Entry("10.0.0.5", "10.0.0.5")
        api = SimpleNamespace(host="10.0.0.5")
        assert await integration.Rediscovery(Hass([legacy]), legacy, api).async_try() is False

        named = Entry("10.0.0.5", MAC_A, title="Schlafzimmer")
        assert await integration.Rediscovery(Hass([named]), named, api).async_try() is True
        assert named.title == "Schlafzimmer"
    run(scenario())


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"All {len(tests)} config flow tests passed.")

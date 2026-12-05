#!/usr/bin/env python3
"""Offline tests for the unique_id / device identifier migration.

Uses small in-memory fakes for Home Assistant's entity and device
registries (no HA installation or device required).
"""

import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ha_test_utils import load_component, run

migration = load_component("migration")
const = load_component("const")
switch_mod = load_component("switch")
fan_mod = load_component("fan")
light_mod = load_component("light")
sensor_mod = load_component("sensor")
select_mod = load_component("select")
from ha_test_utils import FakeAPI, FakeCoordinator  # noqa: E402

ENTRY_ID = "01K6QMSVS0BKQXYTQQ5QR7CDMW"


# --- fake registries ---------------------------------------------------------


class FakeEntityRegistry:
    def __init__(self, entries):
        self.entries = {e.entity_id: e for e in entries}

    def async_get_entity_id(self, domain, platform, unique_id):
        for e in self.entries.values():
            if e.domain == domain and e.platform == platform and e.unique_id == unique_id:
                return e.entity_id
        return None


class FakeDeviceRegistry:
    def __init__(self, devices):
        self.devices = {d.id: d for d in devices}

    def async_update_device(self, device_id, new_identifiers):
        self.devices[device_id].identifiers = set(new_identifiers)


def entity(entity_id, unique_id, device_id="dev", entry_id=ENTRY_ID):
    return SimpleNamespace(
        entity_id=entity_id,
        domain=entity_id.split(".")[0],
        platform="idealpro",
        unique_id=unique_id,
        device_id=device_id,
        config_entry_id=entry_id,
    )


def device(device_id, identifier, entry_id=ENTRY_ID):
    return SimpleNamespace(
        id=device_id, identifiers={identifier}, config_entries={entry_id}
    )


def install_fakes(ent_reg, dev_reg):
    async def async_migrate_entries(hass, entry_id, fn):
        for e in list(ent_reg.entries.values()):
            if e.config_entry_id != entry_id:
                continue
            update = fn(e)
            if update:
                new = update["new_unique_id"]
                if ent_reg.async_get_entity_id(e.domain, e.platform, new):
                    raise ValueError("unique_id collision")
                e.unique_id = new

    migration.er = SimpleNamespace(
        async_get=lambda hass: ent_reg,
        async_migrate_entries=async_migrate_entries,
        async_entries_for_config_entry=lambda reg, entry_id: [
            e for e in reg.entries.values() if e.config_entry_id == entry_id
        ],
    )
    migration.dr = SimpleNamespace(
        async_get=lambda hass: dev_reg,
        async_entries_for_config_entry=lambda reg, entry_id: [
            d for d in reg.devices.values() if entry_id in d.config_entries
        ],
    )


ENTRY = SimpleNamespace(entry_id=ENTRY_ID, data={"host": "192.168.178.248"})


# --- legacy_unique_id_key ------------------------------------------------------


def test_legacy_key_fixed_format():
    cases = {
        "idealpro_switch": "switch",
        "idealpro_fan": "fan",
        "idealpro_led": "led",
        "idealpro_pm25": "pm25",
        "idealpro_s_u": "s_u",
        "idealpro_s_s": "s_s",
        "idealpro_s_o": "s_o",
        "idealpro_s_z": "s_z",
    }
    for unique_id, key in cases.items():
        assert migration.legacy_unique_id_key(unique_id) == key, unique_id


def test_legacy_key_host_format():
    host = "192.168.178.112"
    cases = {
        f"idealpro_{host}": "switch",
        f"idealpro_{host}_fan": "fan",
        f"idealpro_{host}_led": "led",
        f"idealpro_{host}_pm25": "pm25",
        f"idealpro_{host}_u": "s_u",
        f"idealpro_{host}_s": "s_s",
        f"idealpro_{host}_o": "s_o",
        f"idealpro_{host}_z": "s_z",
        f"idealpro_{host}_led_select": "led_level",
        "idealpro_purifier.local_fan": "fan",
    }
    for unique_id, key in cases.items():
        assert migration.legacy_unique_id_key(unique_id) == key, unique_id


def test_legacy_key_ignores_new_format():
    assert migration.legacy_unique_id_key(f"{ENTRY_ID}_fan") is None
    assert migration.legacy_unique_id_key(f"{ENTRY_ID}_switch") is None
    assert migration.legacy_unique_id_key("idealpro_") is None


def test_every_entity_key_round_trips_from_fixed_format():
    """Each key an entity uses today must be reachable by the migration."""
    entities = [
        switch_mod.IdealProSwitch,
        fan_mod.IdealProFan,
        light_mod.IdealProLight,
        sensor_mod.IdealProPM25Sensor,
        sensor_mod.IdealProFanRPMSensor,
        sensor_mod.IdealProAutoStageSensor,
        sensor_mod.IdealProBoostSensor,
        sensor_mod.IdealProOperatingHoursSensor,
    ]
    for factory in entities:
        e = factory(FakeAPI(), FakeCoordinator(), {}, ENTRY_ID)
        key = e._attr_unique_id[len(ENTRY_ID) + 1:]
        assert migration.legacy_unique_id_key(f"idealpro_{key}") == key, key


# --- registry migration ----------------------------------------------------------


def live_setup():
    """The registry as it is on the live system (fixed-format hotfix)."""
    ent_reg = FakeEntityRegistry([
        entity("switch.ideal_pro", "idealpro_switch", "live"),
        entity("fan.ideal_pro_fan", "idealpro_fan", "live"),
        entity("light.ideal_pro_led", "idealpro_led", "live"),
        entity("sensor.ideal_pro_pm2_5", "idealpro_pm25", "live"),
        entity("sensor.ideal_pro_fan_rpm", "idealpro_s_u", "live"),
        entity("sensor.ideal_pro_auto_stage", "idealpro_s_s", "live"),
        entity("sensor.ideal_pro_boost_remaining", "idealpro_s_o", "live"),
        entity("sensor.ideal_pro_operating_hours", "idealpro_s_z", "live"),
        entity("sun.sun", "other", "sun", entry_id="other-entry"),
    ])
    dev_reg = FakeDeviceRegistry([
        device("stale", ("idealpro", "192.168.178.112")),
        device("live", ("idealpro", "idealpro")),
    ])
    return ent_reg, dev_reg


def test_migrates_live_fixed_format_keeping_entity_ids():
    async def scenario():
        ent_reg, dev_reg = live_setup()
        install_fakes(ent_reg, dev_reg)
        await migration.async_migrate_registries(None, ENTRY)

        ids = {e.entity_id: e.unique_id for e in ent_reg.entries.values()}
        assert ids["switch.ideal_pro"] == f"{ENTRY_ID}_switch"
        assert ids["fan.ideal_pro_fan"] == f"{ENTRY_ID}_fan"
        assert ids["light.ideal_pro_led"] == f"{ENTRY_ID}_led"
        assert ids["sensor.ideal_pro_pm2_5"] == f"{ENTRY_ID}_pm25"
        assert ids["sensor.ideal_pro_fan_rpm"] == f"{ENTRY_ID}_s_u"
        assert ids["sensor.ideal_pro_operating_hours"] == f"{ENTRY_ID}_s_z"
        assert ids["sun.sun"] == "other"
        # The device holding the entities is re-keyed, the stale one is not.
        assert dev_reg.devices["live"].identifiers == {("idealpro", ENTRY_ID)}
        assert dev_reg.devices["stale"].identifiers == {("idealpro", "192.168.178.112")}

    run(scenario())


def test_migrates_host_format_from_1_1():
    async def scenario():
        host = "192.168.1.50"
        ent_reg = FakeEntityRegistry([
            entity("switch.ideal_pro", f"idealpro_{host}"),
            entity("fan.ideal_pro_fan", f"idealpro_{host}_fan"),
            entity("sensor.ideal_pro_auto_stage", f"idealpro_{host}_s"),
            entity("select.ideal_pro_led_stufe", f"idealpro_{host}_led_select"),
        ])
        dev_reg = FakeDeviceRegistry([device("dev", ("idealpro", host))])
        install_fakes(ent_reg, dev_reg)
        await migration.async_migrate_registries(None, ENTRY)

        ids = {e.entity_id: e.unique_id for e in ent_reg.entries.values()}
        assert ids == {
            "switch.ideal_pro": f"{ENTRY_ID}_switch",
            "fan.ideal_pro_fan": f"{ENTRY_ID}_fan",
            "sensor.ideal_pro_auto_stage": f"{ENTRY_ID}_s_s",
            "select.ideal_pro_led_stufe": f"{ENTRY_ID}_led_level",
        }
        assert dev_reg.devices["dev"].identifiers == {("idealpro", ENTRY_ID)}

    run(scenario())


def test_migration_skips_collisions_and_is_idempotent():
    async def scenario():
        ent_reg = FakeEntityRegistry([
            entity("fan.ideal_pro_fan", "idealpro_fan"),
            # An orphan from an older IP would map onto the same key.
            entity("fan.ideal_pro_fan_2", "idealpro_10.0.0.9_fan"),
        ])
        dev_reg = FakeDeviceRegistry([device("dev", ("idealpro", "idealpro"))])
        install_fakes(ent_reg, dev_reg)
        await migration.async_migrate_registries(None, ENTRY)
        await migration.async_migrate_registries(None, ENTRY)

        ids = {e.entity_id: e.unique_id for e in ent_reg.entries.values()}
        assert ids["fan.ideal_pro_fan"] == f"{ENTRY_ID}_fan"
        assert ids["fan.ideal_pro_fan_2"] == "idealpro_10.0.0.9_fan"

    run(scenario())


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"\nAll {len(tests)} tests passed.")


if __name__ == "__main__":
    main()

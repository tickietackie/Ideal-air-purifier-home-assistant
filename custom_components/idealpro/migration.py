"""Registry migration to config-entry-based unique_ids and device identifiers.

Earlier versions used two unique_id formats:
- host-based (<= 1.1.0): "idealpro_<host>", "idealpro_<host>_fan", ...
  An IP change created duplicate entities and devices.
- fixed (unreleased hotfix): "idealpro_switch", "idealpro_fan", ...
  Host-independent, but two purifiers would collide.

Both are migrated to "<entry_id>_<key>" so entity_ids, history and
automations stay intact, and the device identifier moves to the entry id.
"""
from collections import Counter
import logging

from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import (
    DOMAIN,
    KEY_FAN,
    KEY_FAN_MODE,
    KEY_LED,
    KEY_LED_LEVEL,
    KEY_PM25,
    KEY_SWITCH,
    diagnostic_key,
    entity_unique_id,
)

_LOGGER = logging.getLogger(__name__)

LEGACY_PREFIX = "idealpro_"
DIAGNOSTIC_FIELDS = ("U", "S", "O", "Z")

# Keys used verbatim by the fixed format ("idealpro_<key>").
FIXED_KEYS = {KEY_SWITCH, KEY_FAN, KEY_LED, KEY_PM25} | {
    diagnostic_key(field) for field in DIAGNOSTIC_FIELDS
}

# Suffixes of the host-based format ("idealpro_<host><suffix>").
HOST_SUFFIXES = {
    "_led_select": KEY_LED_LEVEL,  # LED select from Just-Zuul's fork
    "_fan_mode": KEY_FAN_MODE,
    "_fan": KEY_FAN,
    "_led": KEY_LED,
    "_pm25": KEY_PM25,
    **{f"_{field.lower()}": diagnostic_key(field) for field in DIAGNOSTIC_FIELDS},
}


def legacy_unique_id_key(unique_id: str):
    """Return the entity key of a legacy unique_id, None if it is not legacy."""
    if not unique_id.startswith(LEGACY_PREFIX):
        return None
    rest = unique_id[len(LEGACY_PREFIX):]
    if rest in FIXED_KEYS:
        return rest
    for suffix, key in HOST_SUFFIXES.items():
        if rest.endswith(suffix) and len(rest) > len(suffix):
            return key
    # The host-based switch had no suffix: "idealpro_<host>".
    return KEY_SWITCH if rest else None


async def async_migrate_registries(hass, entry) -> None:
    """Move this entry's entities and device to entry-based identifiers."""
    ent_reg = er.async_get(hass)

    @callback
    def _migrate_entity(entity_entry):
        key = legacy_unique_id_key(entity_entry.unique_id)
        if key is None:
            return None
        new_unique_id = entity_unique_id(entry.entry_id, key)
        if ent_reg.async_get_entity_id(entity_entry.domain, DOMAIN, new_unique_id):
            _LOGGER.warning(
                "Not migrating %s: unique_id %s is already taken",
                entity_entry.entity_id,
                new_unique_id,
            )
            return None
        _LOGGER.info(
            "Migrating %s unique_id %s -> %s",
            entity_entry.entity_id,
            entity_entry.unique_id,
            new_unique_id,
        )
        return {"new_unique_id": new_unique_id}

    await er.async_migrate_entries(hass, entry.entry_id, _migrate_entity)

    dev_reg = dr.async_get(hass)
    new_identifier = (DOMAIN, entry.entry_id)
    candidates = [
        device
        for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id)
        if any(domain == DOMAIN for domain, _ in device.identifiers)
    ]
    if not candidates or any(new_identifier in d.identifiers for d in candidates):
        return

    # Re-key the device that holds this entry's entities; stale devices from
    # earlier IP changes are left untouched.
    entity_counts = Counter(
        entity.device_id
        for entity in er.async_entries_for_config_entry(ent_reg, entry.entry_id)
        if entity.device_id
    )
    device = max(candidates, key=lambda d: entity_counts.get(d.id, 0))
    _LOGGER.info(
        "Migrating device %s identifiers %s -> %s",
        device.id,
        device.identifiers,
        new_identifier,
    )
    dev_reg.async_update_device(device.id, new_identifiers={new_identifier})

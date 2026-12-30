"""Tests for the config entry migration to entry-scoped unique IDs."""

from pytest_homeassistant.common import MockConfigEntry

from custom_components.becker.const import DOMAIN, SUBENTRY_TYPE_COVER
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er


def _entry(device: str, **kwargs) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={"connection_type": "serial", "device": device},
        unique_id=device,
        subentries_data=[
            {
                "subentry_type": SUBENTRY_TYPE_COVER,
                "title": "Kitchen",
                "unique_id": "1",
                "data": {"channel": "1", "friendly_name": "Kitchen"},
            }
        ],
        **kwargs,
    )


async def test_existing_entities_are_kept(hass: HomeAssistant, mock_becker) -> None:
    entry = _entry("/dev/ttyUSB0", version=1, minor_version=1)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    subentry_id = next(iter(entry.subentries))
    old = {
        domain: registry.async_get_or_create(
            domain,
            DOMAIN,
            unique_id,
            config_entry=entry,
            config_subentry_id=subentry_id,
            suggested_object_id=object_id,
        )
        for domain, unique_id, object_id in (
            ("cover", "1", "my_window"),
            ("button", "1_pair", "my_pair_button"),
        )
    }
    event = registry.async_get_or_create(
        "event", DOMAIN, f"{entry.entry_id}_remote", config_entry=entry
    )

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert (entry.version, entry.minor_version) == (1, 2)
    for domain, unique_id in (
        ("cover", f"{entry.entry_id}_1"),
        ("button", f"{entry.entry_id}_1_pair"),
    ):
        migrated = registry.async_get(old[domain].entity_id)
        assert migrated.id == old[domain].id
        assert migrated.unique_id == unique_id
        assert hass.states.get(migrated.entity_id) is not None
        assert len(hass.states.async_entity_ids(domain)) == 1
    assert registry.async_get(event.entity_id).unique_id == event.unique_id


async def test_two_sticks_can_use_the_same_channel(
    hass: HomeAssistant, mock_becker
) -> None:
    for device in ("/dev/ttyUSB0", "/dev/ttyUSB1"):
        _entry(device).add_to_hass(hass)
    await hass.config_entries.async_setup(
        hass.config_entries.async_entries(DOMAIN)[0].entry_id
    )
    await hass.async_block_till_done()

    assert len(hass.states.async_entity_ids("cover")) == 2
    assert len(hass.states.async_entity_ids("button")) == 2


async def test_newer_major_version_is_rejected(
    hass: HomeAssistant, mock_becker
) -> None:
    entry = _entry("/dev/ttyUSB0", version=2)
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.MIGRATION_ERROR

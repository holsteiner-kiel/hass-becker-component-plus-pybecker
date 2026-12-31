"""Tests for the config entry migration to entry-scoped unique IDs."""

from pytest_homeassistant.common import MockConfigEntry

from custom_components.becker.const import DOMAIN, SUBENTRY_TYPE_COVER
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component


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


YAML_CONFIG = {
    "cover": [
        {
            "platform": DOMAIN,
            "device": "/dev/ttyUSB0",
            "covers": {"kitchen": {"friendly_name": "Kitchen", "channel": "1"}},
        }
    ]
}


async def test_yaml_cover_is_kept(hass: HomeAssistant, mock_becker) -> None:
    """Covers of 0.3.x have the bare channel and no config entry."""
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "cover", DOMAIN, "1", suggested_object_id="kitchen"
    )
    registry.async_update_entity(old.entity_id, name="My window")

    assert await async_setup_component(hass, "cover", YAML_CONFIG)
    await hass.async_block_till_done()

    (entry,) = hass.config_entries.async_entries(DOMAIN)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.async_entity_ids("cover") == ["cover.kitchen"]
    kept = registry.async_get("cover.kitchen")
    assert kept.id == old.id
    assert kept.name == "My window"
    assert kept.unique_id == f"{entry.entry_id}_1"
    assert kept.config_entry_id == entry.entry_id
    assert kept.config_subentry_id == next(iter(entry.subentries))


async def test_cover_of_another_stick_is_not_taken_over(
    hass: HomeAssistant, mock_becker
) -> None:
    """A stick that is not migrated yet keeps its bare channel cover."""
    other = _entry("/dev/ttyUSB1", version=1, minor_version=1)
    other.add_to_hass(hass)
    registry = er.async_get(hass)
    cover = registry.async_get_or_create("cover", DOMAIN, "1", config_entry=other)
    entry = _entry("/dev/ttyUSB0", version=1, minor_version=2)
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert registry.async_get(cover.entity_id).config_entry_id == other.entry_id
    assert len(hass.states.async_entity_ids("cover")) == 2


async def test_leftover_yaml_cover_does_not_break_setup(
    hass: HomeAssistant, mock_becker
) -> None:
    """0.9.0 already created a second cover next to the YAML one."""
    entry = _entry("/dev/ttyUSB0", version=1, minor_version=2)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create("cover", DOMAIN, "1")
    new = registry.async_get_or_create(
        "cover", DOMAIN, f"{entry.entry_id}_1", config_entry=entry
    )

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert registry.async_get(old.entity_id).unique_id == "1"
    assert hass.states.get(new.entity_id).state != "unavailable"

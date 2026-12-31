"""Layout definitions and the byte offsets that differ between firmware revisions."""

import struct

import pytest

from pygmc.config import (
    BaseConfigEntry,
    BaseConfigSpec,
    ConfigC6,
    ConfigEntryBool,
    ConfigL,
    ConfigManager,
    ConfigS1,
    ConfigS2,
    ConfigV5,
    ConfigW6,
    ConfigW32,
    ConfigW64,
)


def test_bound_spec_reads_and_writes_the_supplied_bytearray():
    """Require a mutable buffer and check that edits are visible in both directions."""
    raw = bytearray(ConfigS2.size)
    with pytest.raises(TypeError, match="bytearray"):
        ConfigS2(bytes(raw))

    entries = ConfigS2(raw)
    entries.speaker.value = True
    assert raw[2] == 1
    raw[2] = 0
    assert entries.speaker.value is False


def test_spec_refuses_overlaps_and_out_of_bounds_fields():
    """Catch byte collisions and overruns when a contributor defines a layout."""
    with pytest.raises(ValueError, match="both use byte 1"):

        class Overlap(BaseConfigSpec):
            """The second field starts on the last byte of the first."""

            size = 8
            first = BaseConfigEntry(0, ">H")
            second = BaseConfigEntry(1, "B")

    with pytest.raises(ValueError, match="doesn't fit in 8 bytes"):

        class TooLong(BaseConfigSpec):
            """A two-byte field starts with just one byte left in the image."""

            size = 8
            field = BaseConfigEntry(7, ">H")


def test_reusing_a_definition_cannot_rename_an_existing_setting():
    """Reject a descriptor alias that would rename the speaker in the first layout."""

    class Original(BaseConfigSpec):
        """Give the shared descriptor its first name."""

        size = 1
        speaker = ConfigEntryBool(0, "B")

    # Some Python versions wrap __set_name__ errors in RuntimeError.
    with pytest.raises((RuntimeError, ValueError)) as error:

        class Another(BaseConfigSpec):
            """Try to reuse the speaker descriptor for a different setting."""

            size = 1
            alarm = Original.speaker

    assert "already assigned" in str(error.value.__cause__ or error.value)
    assert Original.speaker.name == "speaker"


def test_inherited_fields_can_be_overridden_but_not_hidden():
    """
    Allow a firmware revision to move a setting without moving it on older models.

    Each layout's definitions must agree with attribute lookup. Editing the mapping
    directly or hiding an inherited descriptor with None would break that agreement.
    """

    class Example(BaseConfigSpec):
        """The first firmware stores the flag at byte zero."""

        size = 4
        flag = ConfigEntryBool(0, "B")

    class Revised(Example):
        """A later firmware moves the flag to byte one."""

        flag = ConfigEntryBool(1, "B")

    assert Revised.definitions["flag"] is Revised.flag
    assert Revised.flag.index == 1
    assert Example.flag.index == 0
    with pytest.raises(TypeError):
        Revised.definitions["flag"] = Example.flag
    with pytest.raises(TypeError, match="hides a config entry"):

        class Hidden(Example):
            """Accidentally shadow an inherited entry with an ordinary attribute."""

            flag = None


@pytest.mark.parametrize(
    "spec",
    [ConfigL, ConfigS1, ConfigS2, ConfigV5, ConfigW32, ConfigW64, ConfigW6, ConfigC6],
)
def test_entries_are_in_byte_order(spec):
    """Keep inherited and model-specific fields in GETCFG order when iterating."""
    indexes = [field.index for field in spec.definitions.values()]
    assert indexes == sorted(indexes)


@pytest.mark.parametrize("spec,encoding", [(ConfigS2, "<f"), (ConfigW64, ">f")])
def test_set_float_changes_only_its_bytes(spec, encoding):
    """Write only bytes 10–13, little-endian on S2 and big-endian on W64."""
    cfg = ConfigManager(spec, bytes(spec.size))
    cfg.entries.calibration_dose_rate_1.value = 0.39
    assert cfg.entries.calibration_dose_rate_1.value == pytest.approx(0.39)
    expected = bytearray(spec.size)
    struct.pack_into(encoding, expected, 10, 0.39)
    assert cfg.get_bytes() == expected


def test_w6_moves_calibration_to_six_read_only_32_bit_points():
    """
    Read W64 and W6 calibration from different offsets in the same 512-byte image.

    W6 stores six counts followed by six dose rates. Counts above 65535 expose
    accidental truncation to the older 16-bit format. All six pairs are read-only.
    """
    raw = bytearray(512)
    raw[8:10] = (42).to_bytes(2, "big")  # W64 calibration used to start here.
    counts = (100, 1000, 70000, 110, 1500, 307600)
    rates = (0.5, 5.0, 350.0, 1.0, 10.0, 2000.0)
    struct.pack_into(">6I", raw, 379, *counts)
    struct.pack_into(">6f", raw, 403, *rates)

    assert ConfigW64(raw).calibration_cpm_1.value == 42
    entries = ConfigW6(raw)
    for i, (count, rate) in enumerate(zip(counts, rates), start=1):
        cpm = getattr(entries, f"calibration_cpm_{i}")
        dose = getattr(entries, f"calibration_dose_rate_{i}")
        assert cpm.value == count
        assert dose.value == rate
        assert not cpm.writable and not dose.writable


@pytest.mark.parametrize(
    "spec,width", [(ConfigV5, 16), (ConfigW32, 32), (ConfigW64, 64), (ConfigW6, 64)]
)
def test_wifi_credentials_end_where_the_public_website_begins(spec, width):
    """
    Check that each layout hides both Wi-Fi fields and reads the whole hostname.

    Filling both slots to capacity makes a misplaced boundary visible. An early
    start leaks credential bytes into the hostname and a late start cuts it short.
    """
    raw = bytearray(spec.size)
    wifi = b"S" * width + b"P" * width + b"example"
    end = 69 + len(wifi)
    raw[69:end] = wifi
    cfg = ConfigManager(spec, raw)
    assert cfg.entries.ssid.size == cfg.entries.password.size == width
    assert cfg.entries.ssid.value == cfg.entries.password.value == ""
    assert cfg.entries.website.value == "example"
    table = str(cfg)
    assert "SSSS" not in table
    assert "PPPP" not in table


@pytest.mark.parametrize(
    "spec,offset",
    [
        (ConfigL, 69),
        (ConfigS1, 70),
        (ConfigS2, 72),
        (ConfigV5, 164),
        (ConfigW32, 264),
        (ConfigW64, 374),
    ],
)
def test_saved_components_are_independent_bytes(spec, offset):
    """Expose six read-only history bytes even when they form an invalid date or time."""
    raw = bytearray(spec.size)
    components = bytes([23, 13, 0, 24, 60, 255])
    end = offset + len(components)
    raw[offset:end] = components
    cfg = ConfigManager(spec, raw)
    values = cfg.to_dict()
    assert "saved_datetime" not in values
    for i, part in enumerate(("year", "month", "day", "hour", "minute", "second")):
        name = f"saved_{part}"
        entry = getattr(cfg.entries, name)
        assert (entry.index, entry.size, entry.type_) == (offset + i, 1, "B")
        assert entry.value == entry.raw_value == values[name] == components[i]
        assert entry.is_valid and not entry.writable
        with pytest.raises(ValueError, match="read-only"):
            entry.value = 1
        with pytest.raises(ValueError, match="read-only"):
            entry.raw_value = 1
    assert cfg.get_bytes() == raw


@pytest.mark.parametrize("spec", [ConfigW6, ConfigC6])
def test_layout_without_saved_components(spec):
    """Keep legacy history timestamp fields out of the W6 and C6 layouts."""
    assert not any(name.startswith("saved_") for name in spec.definitions)

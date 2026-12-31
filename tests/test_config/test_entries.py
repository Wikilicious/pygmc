"""Config entry definitions, bound views and conversions between bytes and values."""

import pytest

from pygmc.config import (
    BaseConfigEntry,
    BaseConfigSpec,
    BoundConfigEntry,
    ConfigC6,
    ConfigEntryBool,
    ConfigEntryEnum,
    ConfigEntryRange,
    ConfigEntryText,
    ConfigEntryTextUnwise,
    ConfigL,
    ConfigManager,
    ConfigW64,
)


@pytest.mark.parametrize("type_,size", [("B", 1), (">H", 2), ("<f", 4), ("6s", 6)])
def test_entry_size_from_type(type_, size):
    """Derive the number of GETCFG bytes to reserve from the struct format alone."""
    assert BaseConfigEntry(0, type_).size == size


def test_entry_cannot_address_bytes_from_the_end_of_the_image():
    """Reject a negative offset before Python can interpret it relative to the end."""
    with pytest.raises(ValueError, match="Invalid config index"):
        BaseConfigEntry(-1, "B")


@pytest.mark.parametrize("type_", ["0s", "2B", "x"])
def test_entry_needs_one_value_with_nonzero_size(type_):
    """Reject zero-width strings, multiple unpacked values and padding-only formats."""
    with pytest.raises(ValueError, match="Expected one value"):
        BaseConfigEntry(0, type_)


def test_invalid_definitions_fail_before_reading_a_config():
    """Reject reversed limits, identical on/off codes and text in a numeric field."""
    with pytest.raises(ValueError, match="min_value exceeds max_value"):
        ConfigEntryRange(0, "B", min_value=30, max_value=0)
    with pytest.raises(ValueError, match="different stored values"):
        ConfigEntryBool(0, "B", true_value=0, false_value=0)
    with pytest.raises(ValueError, match="fixed-width string"):
        ConfigEntryText(0, "B")


def test_named_definition_is_read_only():
    """Prevent moving or deleting an offset shared by every meter using the spec."""

    class Example(BaseConfigSpec):
        """Assign a name to the flag so its definition becomes read-only."""

        size = 1
        flag = ConfigEntryBool(0, "B")

    with pytest.raises(AttributeError, match="flag.index is read-only"):
        Example.flag.index = 1
    with pytest.raises(AttributeError, match="Cannot delete 'index'"):
        del Example.flag.index
    assert Example.flag.index == 0


def test_bound_entries_share_definitions_but_keep_separate_buffers():
    """Cache one speaker entry per manager so an edit on one meter stays local."""
    raw = bytes(ConfigW64.size)
    cfg = ConfigManager(ConfigW64, raw)
    other = ConfigManager(spec=ConfigW64, config_bytes=raw)
    speaker = cfg.entries.speaker
    assert isinstance(speaker, BoundConfigEntry)
    assert isinstance(ConfigW64.speaker, ConfigEntryBool)
    assert speaker.definition is cfg.spec.definitions["speaker"]
    assert speaker.definition is other.entries.speaker.definition
    assert speaker is cfg.entries.speaker
    assert speaker is not other.entries.speaker
    speaker.value = True
    assert speaker.raw_value == 1
    assert other.entries.speaker.value is False
    assert not other.has_changes()


def test_bound_entry_exposes_definition_and_current_value():
    """Check tab completion, access to the field description and live values in repr."""
    cfg = ConfigManager(ConfigW64, bytes(ConfigW64.size))
    speaker = cfg.entries.speaker
    assert speaker.name == "speaker"
    assert speaker.description == ConfigW64.speaker.description
    assert dir(cfg.entries) == sorted(cfg.spec.definitions)
    assert "raw_value" in dir(speaker)
    assert "name='speaker'" in repr(ConfigW64.speaker)
    assert "value=False" in repr(speaker)

    speaker.value = True
    assert "value=True" in repr(speaker)


def test_custom_decoder_failure_is_local_to_one_setting():
    """
    Keep the speaker editable when new firmware changes the interval encoding.

    The interval should retain its raw bytes and report a validation problem.
    Checking only the speaker edit should still succeed.
    """

    class DecimalText(BaseConfigEntry):
        """Model a setting that older firmware stored as decimal digits."""

        def _decode(self, raw):
            """Let int raise ValueError when the digits disappear."""
            return int(raw)

    class Example(BaseConfigSpec):
        """Place the speaker flag immediately after the two interval bytes."""

        size = 3
        interval = DecimalText(0, "2s")
        speaker = ConfigEntryBool(2, "B", writable=True)

    cfg = ConfigManager(Example, b"15\x00")
    assert cfg.entries.interval.value == 15
    cfg.replace_config_bytes(b"??\x00")
    interval = cfg.entries.interval
    assert interval.raw_value == b"??"
    assert interval.value is None
    assert not interval.is_valid
    assert cfg.validate() == [interval.problem]
    cfg.entries.speaker.value = True
    assert cfg.validate_changes() == []
    assert cfg.get_bytes() == b"??\x01"


def test_standalone_entry_cannot_extend_an_incomplete_buffer():
    """Reject a two-byte write with one byte left, preserving the buffer and its size."""
    raw = bytearray(b"\x01\x02")
    field = BaseConfigEntry(1, ">H", writable=True)
    with pytest.raises(ValueError):
        field.set_value(raw, 100)
    assert raw == b"\x01\x02"


def test_spi_address():
    """Read a 24-bit big-endian history address and preserve its three raw bytes."""
    raw = bytearray(ConfigL.size)
    raw[38:41] = b"\x01\x23\x45"
    entries = ConfigManager(ConfigL, raw).entries
    assert entries.data_save_address.value == 0x012345
    assert entries.data_save_address.raw_value == raw[38:41]


def test_numeric_enum_distinguishes_meanings_from_stored_codes():
    """
    Require an integer baud rate for set_value and a code for set_raw_value.

    Code 0 represents 115200 baud. Passing 0 as a baud rate or passing the
    numerically equal float 115200.0 must leave the previous selection intact.
    """
    baudrate = ConfigEntryEnum(
        0, "B", writable=True, value_to_meaning={0: 115200, 9: 57600}
    )
    raw = bytearray(1)
    baudrate.set_value(raw, 57600)
    assert baudrate.get_raw_value(raw) == 9
    assert baudrate.get_value(raw) == 57600
    with pytest.raises(ValueError):
        baudrate.set_value(raw, 0)
    with pytest.raises(ValueError):
        baudrate.set_value(raw, 115200.0)
    assert raw == b"\x09"
    baudrate.set_raw_value(raw, 0)
    assert baudrate.get_value(raw) == 115200


def test_set_value_with_range():
    """Read an unexpected backlight level but accept edits only from 0 through 30."""
    raw = bytearray(ConfigC6.size)
    raw[53] = 31
    level = ConfigC6(raw).lcd_backlight_level
    assert level.value == 31
    assert not level.is_valid
    level.value = 30
    assert level.value == 30
    assert level.is_valid
    level.value = 0
    with pytest.raises(ValueError, match="above the maximum 30"):
        level.value = 31
    assert level.value == 0


def test_erased_text_and_zero_padding():
    """Read an all-0xFF slot as empty and zero-pad shorter strings on write."""
    field = ConfigEntryText(0, "4s", writable=True)
    raw = bytearray(b"\xff" * 4)
    assert field.get_value(raw) == ""
    assert field.get_raw_value(raw) == b"\xff" * 4
    field.set_value(raw, "OK")
    assert raw == b"OK\x00\x00"
    assert field.get_value(raw) == "OK"
    with pytest.raises(TypeError, match="takes a string"):
        field.set_value(raw, b"AB")
    with pytest.raises(TypeError, match="takes bytes"):
        field.set_raw_value(raw, "AB")
    assert raw == b"OK\x00\x00"


def test_text_stops_at_the_first_nul_character_after_decoding():
    """Keep the zero bytes inside UTF-16LE letters until a full NUL ends the text."""
    field = ConfigEntryText(0, "8s", encoding="utf-16-le")
    raw = "GQ\x00X".encode("utf-16-le")
    assert field.get_value(raw) == "GQ"
    assert field.get_raw_value(raw) == raw


def test_text_size_counts_encoded_bytes():
    """Fit µSv into four UTF-8 bytes and preserve it after overflow or embedded NUL."""

    class Example(BaseConfigSpec):
        """Reserve exactly enough space for the two-byte µ and two ASCII letters."""

        size = 4
        text = ConfigEntryText(0, "4s", writable=True, encoding="utf-8")

    entry = ConfigManager(Example, bytes(4)).entries.text
    entry.value = "µSv"
    assert entry.raw_value == b"\xc2\xb5Sv"
    assert "value='µSv'" in repr(entry)
    assert "raw_value" not in repr(entry)
    with pytest.raises(ValueError, match="4 bytes"):
        entry.value = "µSv/h"
    with pytest.raises(ValueError, match="NUL"):
        entry.value = "a\x00b"
    assert entry.value == "µSv"


def test_private_text_stays_private():
    """
    Hide the password in entry values and rendered configs.

    The bound entry must omit raw_value from tab completion. Both the entry and
    its definition must refuse raw reads even if the spec author enables writes.
    """

    class Example(BaseConfigSpec):
        """Simulate a spec author accidentally marking a password writable."""

        size = 16
        password = ConfigEntryTextUnwise(0, "16s", writable=True)

    cfg = ConfigManager(Example, b"synthetic-secret")
    password = cfg.entries.password
    assert password.is_private and not password.writable
    assert password.value == str(password) == repr(password) == ""
    assert str(Example.password) == repr(Example.password) == ""
    assert cfg.to_dict() == {"password": ""}
    assert "synthetic-secret" not in str(cfg) + repr(cfg)
    assert "raw_value" not in dir(password)
    with pytest.raises(AttributeError):
        _ = password.raw_value
    with pytest.raises(AttributeError):
        Example.password.get_raw_value(cfg.original_config_bytes)
    with pytest.raises(ValueError, match="read-only"):
        password.value = "new"
    with pytest.raises(ValueError, match="read-only"):
        password.raw_value = b"new"
    assert not cfg.has_changes()


@pytest.mark.parametrize(
    "name,attr,value,error",
    [
        ("power", "value", False, ValueError),
        ("baudrate", "raw_value", 1, ValueError),
        ("speaker", "value", 1, TypeError),
        ("speaker", "value", "on", TypeError),
        ("speaker", "raw_value", True, TypeError),
        ("speaker", "raw_value", 2, ValueError),
        ("threshold_mode", "value", 1, ValueError),
        ("threshold_mode", "raw_value", 3, ValueError),
        ("threshold_cpm", "value", False, TypeError),
        ("threshold_cpm", "value", 100.5, TypeError),
        ("threshold_cpm", "value", "100", TypeError),
        ("threshold_cpm", "value", 70000, ValueError),
        ("threshold_cpm", "value", -1, ValueError),
        ("threshold_dose_rate", "value", -0.1, ValueError),
        ("threshold_dose_rate", "value", float("nan"), ValueError),
        ("threshold_dose_rate", "value", float("inf"), ValueError),
        ("threshold_dose_rate", "value", "0.5", TypeError),
        ("threshold_dose_rate", "value", 1e39, ValueError),
    ],
)
def test_invalid_edit_leaves_bytes_unchanged(name, attr, value, error):
    """Name the rejected setting in the error and leave the entire image untouched."""
    cfg = ConfigManager(ConfigW64, b"\x01" * ConfigW64.size)
    with pytest.raises(error, match=name):
        setattr(getattr(cfg.entries, name), attr, value)
    assert not cfg.has_changes()

"""Manage a working GETCFG image and prepare edits for writing."""

import pytest

from pygmc.config import ConfigEntryBool, ConfigManager, ConfigS2, ConfigW64

from ..data import data_gmc500_plus

CFG_500 = data_gmc500_plus.gets_cmd_response_map[b"<GETCFG>>"]


def test_explicit_spec_and_config_bytes_are_required():
    """Require a layout class and a GETCFG reply, keeping GETVER resolution separate."""
    for invalid in (None, "GMC-500+Re 2.22", object, CFG_500):
        with pytest.raises(TypeError, match="BaseConfigSpec"):
            ConfigManager(invalid, CFG_500)
    with pytest.raises(TypeError, match="config_bytes"):
        ConfigManager(ConfigW64, 512)
    with pytest.raises(TypeError):
        ConfigManager(config_bytes=CFG_500)


@pytest.mark.parametrize("size", [256, 511, 513])
def test_wrong_size(size):
    """Report both expected and received lengths for short or oversized W64 replies."""
    with pytest.raises(ValueError, match=f"ConfigW64 expects 512 bytes, got {size}"):
        ConfigManager(ConfigW64, bytes(size))


def test_entries_cannot_be_replaced_or_deleted():
    """Reject typos and assignments that would detach entries from the working copy."""
    cfg = ConfigManager(ConfigW64, CFG_500)
    with pytest.raises(AttributeError):
        cfg.entries = cfg.entries
    with pytest.raises(AttributeError):
        cfg.entries.speker = True
    with pytest.raises(AttributeError):
        cfg.entries.speaker = True
    with pytest.raises(AttributeError):
        del cfg.entries.speaker
    with pytest.raises(AttributeError):
        del cfg.entries
    assert not cfg.has_changes()


def test_original_config_bytes_are_read_only():
    """Protect the original GETCFG reply so reset can still recover it after an edit."""
    cfg = ConfigManager(ConfigW64, CFG_500)
    cfg.entries.speaker.value = True
    with pytest.raises(AttributeError):
        cfg.original_config_bytes = cfg.get_bytes()
    # Stats-padding: this covers the __delattr__ fallback. Python already
    # prevents deleting a property that has no deleter.
    with pytest.raises(AttributeError):
        del cfg.original_config_bytes
    cfg.reset()
    assert cfg.get_bytes() == CFG_500


def test_binding_and_inspecting_a_layout_do_not_decode_settings(monkeypatch):
    """
    Let callers explore a layout and read calibration without decoding any flags.

    An undocumented flag encoding should never block tab completion, a manager
    summary or a check for pending edits on a freshly loaded config.
    """

    def unexpected_decode(self, raw):
        """Identify the first flag that an unrelated operation tried to decode."""
        pytest.fail(f"Prematurely decoded {self.name}")

    monkeypatch.setattr(ConfigEntryBool, "_decode", unexpected_decode)
    cfg = ConfigManager(ConfigW64, CFG_500)
    assert "speaker" in dir(cfg.entries)
    assert cfg.entries.speaker.index == 2
    assert "ConfigW64" in repr(cfg)
    assert cfg.get_changes() == {}
    assert cfg.validate_changes() == []
    assert cfg.entries.calibration_cpm_1.value == 100


def test_to_dict_decodes_values_in_byte_order():
    """Export flags as booleans and enum codes as meanings in the layout's byte order."""
    cfg = ConfigManager(ConfigW64, CFG_500)
    values = cfg.to_dict()
    assert values["speaker"] is False
    assert values["save_data_type"] == "CPM"
    assert list(values) == list(ConfigW64.definitions)


def test_print_table():
    """Show public settings and their raw codes and mark edits awaiting a write."""
    cfg = ConfigManager(ConfigW64, CFG_500)
    lines = str(cfg).splitlines()
    assert lines[0] == "ConfigW64 config (512 bytes)"
    assert lines[1].split() == ["Name", "Value", "Raw", "Writable", "Description"]
    assert lines[2].split()[:4] == ["power", "True", "0", "no"]
    assert "0.65" in str(cfg)
    assert len(lines) == 2 + sum(not f.is_private for f in cfg.spec.definitions.values())

    cfg.entries.speaker.value = True
    assert "speaker *" in str(cfg)
    assert str(cfg).splitlines()[-1] == "* changed, not written to the device"


def test_repr():
    """Summarize the layout, size and entry count and reflect the first pending edit."""
    cfg = ConfigManager(ConfigW64, CFG_500)
    assert repr(cfg) == (
        "ConfigManager(spec=ConfigW64, size=512, "
        f"entries={len(ConfigW64.definitions)}, has_changes=False)"
    )
    cfg.entries.speaker.value = True
    assert "has_changes=True" in repr(cfg)


# Changing settings ######################################################################


def test_set_value_and_get_changes():
    """Report decoded changes and drop edits reverted through either setter."""
    cfg = ConfigManager(ConfigW64, CFG_500)
    cfg.entries.speaker.value = True
    cfg.entries.threshold_mode.value = "µsv/h"  # Meanings ignore case.
    cfg.entries.threshold_cpm.value = 250
    assert cfg.entries.threshold_mode.raw_value == 1
    assert cfg.get_changes() == {
        "speaker": (False, True),
        "threshold_cpm": (100, 250),
        "threshold_mode": ("CPM", "µSv/h"),
    }

    cfg.entries.threshold_mode.raw_value = 2
    assert cfg.entries.threshold_mode.value == "mR/h"
    cfg.entries.speaker.raw_value = 0
    cfg.entries.threshold_mode.value = "CPM"
    cfg.entries.threshold_cpm.value = 100
    assert cfg.get_changes() == {}
    assert cfg.get_bytes() == CFG_500


def test_unknown_stored_value_does_not_block_other_edits():
    """
    Flag an unknown threshold code while allowing a valid speaker edit.

    Full validation should identify the bad code, while validation of changes
    should ignore it until edited. Correcting the mode should clear the problem.
    """
    raw = bytearray(CFG_500)
    raw[64] = 3  # Unknown threshold mode.
    cfg = ConfigManager(ConfigW64, raw)
    mode = cfg.entries.threshold_mode
    assert mode.raw_value == 3
    assert mode.value is None
    assert "threshold_mode=3 is not one of" in mode.problem
    assert mode.problem in repr(mode)
    assert cfg.validate() == [mode.problem]
    assert "unknown" in str(cfg)

    cfg.entries.speaker.value = True
    assert cfg.validate_changes() == []
    assert cfg.get_changes() == {"speaker": (False, True)}
    mode.value = "CPM"
    assert cfg.get_changes()["threshold_mode"] == (None, "CPM")
    assert cfg.validate() == []


def test_reset_and_replace_preserve_bound_entries():
    """
    Keep a saved speaker reference live through reset and a fresh GETCFG reply.

    A successful replacement becomes the new reset point. A short reply must
    preserve both that reset point and any pending edits.
    """
    raw = bytearray(ConfigS2.size)
    cfg = ConfigManager(ConfigS2, raw)
    speaker = cfg.entries.speaker
    speaker.value = True
    cfg.reset()
    assert speaker.value is False
    raw[2] = 1
    assert speaker.value is False
    cfg.replace_config_bytes(raw)
    raw[2] = 0
    assert speaker is cfg.entries.speaker
    assert speaker.value is True
    assert not cfg.has_changes()
    speaker.value = False
    with pytest.raises(ValueError):
        cfg.replace_config_bytes(raw[:-1])
    assert cfg.get_changes() == {"speaker": (True, False)}
    cfg.reset()
    assert speaker.value is True


# Preparing writes #######################################################################


@pytest.mark.parametrize("spec", [ConfigS2, ConfigW64])
@pytest.mark.parametrize(
    "new,erase", [(10, False), (8, False), (9, True), (11, True), (266, True)]
)
def test_requires_erase_checks_individual_bits(spec, new, erase):
    """
    Predict an erase if either calibration byte needs a bit to go from 0 to 1.

    Dropping from 10 to 8 CPM only clears a bit. Dropping to 9 also sets one.
    Changing 10 to 266 sets a bit in the high byte alone.
    """
    raw = bytearray(spec.size)
    raw[8:10] = (10).to_bytes(2, "big")
    cfg = ConfigManager(spec, raw)
    cfg.entries.calibration_cpm_1.value = new
    assert cfg.requires_erase() is erase


def test_prepare_write_preserves_device_changes():
    """
    Apply outstanding edits to a fresh reply without disturbing the original manager.

    The meter already enabled the speaker, so only calibration needs writing.
    The meter's alarm setting, password and undocumented bytes must survive.
    """
    cfg = ConfigManager(ConfigW64, bytes(512))
    cfg.entries.speaker.value = True
    cfg.entries.calibration_cpm_1.value = 100
    fresh = bytearray(512)
    fresh[1] = 1  # Alarm enabled on the meter.
    fresh[2] = 1  # Speaker edit already applied.
    fresh[ConfigW64.password.index] = 65
    fresh[-1] = 42  # Undocumented byte.

    prepared = cfg.prepare_write(fresh)
    assert prepared.spec is cfg.spec
    assert prepared.original_config_bytes == fresh
    assert prepared.get_changes() == {"calibration_cpm_1": (0, 100)}
    assert prepared.get_bytes() == fresh[:8] + b"\x00\x64" + fresh[10:]
    assert cfg.entries.alarm.value is False
    assert cfg.get_changes()["speaker"] == (False, True)
    assert not cfg.prepare_write(prepared.get_bytes()).has_changes()


def test_prepare_write_rechecks_erase_against_the_fresh_image():
    """Drop the erase requirement once the meter has already set the speaker bit."""
    fresh = bytearray(ConfigS2.size)
    fresh[8:10] = (10).to_bytes(2, "big")
    cfg = ConfigManager(ConfigS2, fresh)
    cfg.entries.speaker.value = True
    cfg.entries.calibration_cpm_1.value = 8
    assert cfg.requires_erase()

    # The meter now has the speaker enabled. Only the CPM decrease remains.
    fresh[2] = 1
    prepared = cfg.prepare_write(fresh)
    assert prepared.get_changes() == {"calibration_cpm_1": (10, 8)}
    assert not prepared.requires_erase()


def test_prepare_write_detects_conflicts_across_whole_fields():
    """
    Reject competing edits to different bytes of the same calibration value.

    Combining the meter's high byte with our low byte would yield 357 CPM.
    The meter chose 356 and the pending edit requested 101.
    """
    raw = bytearray(256)
    raw[8:10] = (100).to_bytes(2, "big")
    cfg = ConfigManager(ConfigS2, raw)
    cfg.entries.calibration_cpm_1.value = 101  # Changed the low byte.
    raw[8] = 1  # The meter changed the high byte.
    with pytest.raises(ValueError, match="calibration_cpm_1"):
        cfg.prepare_write(raw)
    assert cfg.get_changes() == {"calibration_cpm_1": (100, 101)}

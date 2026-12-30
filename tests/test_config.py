"""Configuration layouts and in-memory edits. No USB connection required."""

import struct

import pytest

from pygmc.config import (
    BaseConfigEntry,
    BaseConfigSpec,
    BoundConfigEntry,
    ConfigC6,
    ConfigEntryBool,
    ConfigEntryText,
    ConfigEntryTextUnwise,
    ConfigL,
    ConfigManager,
    ConfigS1,
    ConfigS2,
    ConfigV5,
    ConfigW6,
    ConfigW32,
    ConfigW64,
    get_config_spec,
)
from pygmc.config.specs import Config300, Config500
from pygmc.devices.auto_get_device import device_match_list
from pygmc.devices.device_rfc1201 import DeviceRFC1201
from pygmc.devices.device_rfc1801 import DeviceRFC1801
from pygmc.devices.device_spec404 import DeviceSpec404

from .data import data_gmc300s, data_gmc320, data_gmc500_plus, data_gmc800, data_gmcse

CFG_500 = data_gmc500_plus.gets_cmd_response_map[b"<GETCFG>>"]
CFG_800 = data_gmc800.cmd_response_map[b"<GETCFG>>"]


# Recorded configs #####################################################################


def _recorded(responses, results, spec):
    return pytest.param(
        spec,
        responses[b"<GETCFG>>"],
        results,
        id=results["get_version"],
    )


RECORDED = [
    _recorded(data_gmc300s.cmd_response_map, data_gmc300s.device_result_map, ConfigS2),
    _recorded(data_gmc320.cmd_response_map, data_gmc320.device_result_map, ConfigL),
    _recorded(data_gmcse.cmd_response_map, data_gmcse.device_result_map, ConfigL),
    _recorded(
        data_gmc500_plus.gets_cmd_response_map,
        data_gmc500_plus.gets_device_result_map,
        ConfigW64,
    ),
    _recorded(data_gmc800.cmd_response_map, data_gmc800.device_result_map, ConfigC6),
]

# Device.get_config() returns raw codes and uses zero-based calibration
# slots on the 300/320/500 series. The GMC-800 already starts at slot 1.
LEGACY_NAMES = {
    "SaveDataType": "save_data_type",
    "Save_Mode": "save_data_type",
    "MaxCPM": "max_cpm",
    "BatteryType": "battery_type",
    "ThresholdMode": "threshold_mode",
    "ThresholdCPM": "threshold_cpm",
    "IdleTextState": "idle_text_state",
    "AlarmValue_uSv": "alarm_dose_rate",
    "Threshold_uSv": "threshold_dose_rate",
    **{f"CalibrationCPM_{i}": f"calibration_cpm_{i + 1}" for i in range(3)},
    **{f"Calibration_uSv_{i}": f"calibration_dose_rate_{i + 1}" for i in range(3)},
    **{f"Calibration_USV_{i}": f"calibration_dose_rate_{i}" for i in range(1, 7)},
}


@pytest.mark.parametrize("spec,raw,results", RECORDED)
def test_recorded_config_matches_get_config(spec, raw, results):
    assert get_config_spec(results["get_version"]) is spec
    cfg = ConfigManager(spec, raw)
    for key, expected in results["get_config"].items():
        name = LEGACY_NAMES.get(key, key.lower())
        assert getattr(cfg.entries, name).raw_value == expected, name
    assert cfg.get_changes() == {}
    assert cfg.get_bytes() == raw

    # The six bytes at 72 on the recorded 300S Re 1.14 needn't form a date.
    assert cfg.validate() == []
    assert cfg.validate_changes() == []


@pytest.mark.parametrize("spec,raw,results", RECORDED)
def test_setting_values_read_back_changes_no_bytes(spec, raw, results):
    cfg = ConfigManager(get_config_spec(results["get_version"]), raw)
    for name, field in spec.definitions.items():
        if field.writable:
            entry = getattr(cfg.entries, name)
            entry.value = entry.value
            assert not cfg.has_changes(), name
            entry.raw_value = entry.raw_value
            assert not cfg.has_changes(), name


# Reading ##############################################################################


def test_binding_and_inspecting_a_layout_do_not_decode_settings(monkeypatch):
    def unexpected_decode(self, raw):
        pytest.fail(f"Prematurely decoded {self.name}")

    monkeypatch.setattr(ConfigEntryBool, "_decode", unexpected_decode)
    cfg = ConfigManager(ConfigW64, CFG_500)
    assert "speaker" in dir(cfg.entries)
    assert cfg.entries.speaker.index == 2
    assert "ConfigW64" in repr(cfg)
    assert cfg.get_changes() == {}
    assert cfg.validate_changes() == []
    assert cfg.entries.calibration_cpm_1.value == 100


def test_bound_entries_share_definitions_but_keep_separate_buffers():
    cfg = ConfigManager(ConfigW64, CFG_500)
    other = ConfigManager(spec=ConfigW64, config_bytes=CFG_500)
    speaker = cfg.entries.speaker
    assert isinstance(speaker, BoundConfigEntry)
    assert isinstance(ConfigW64.speaker, ConfigEntryBool)
    assert speaker.definition is cfg.spec.definitions["speaker"]
    assert speaker.definition is other.entries.speaker.definition
    assert speaker is cfg.entries.speaker
    assert speaker is not other.entries.speaker
    assert dir(cfg.entries) == sorted(cfg.spec.definitions)
    assert "raw_value" in dir(speaker)

    speaker.value = True
    assert speaker.raw_value == 1
    assert other.entries.speaker.value is False
    assert not other.has_changes()


def test_get_value_and_raw_value():
    entries = ConfigManager(ConfigW64, CFG_500).entries
    assert entries.power.raw_value == 0
    assert entries.power.value is True  # Backwards on this model.
    assert entries.threshold_mode.value == "CPM"
    assert entries.baudrate.value == 115200
    assert entries.calibration_cpm_1.value == 100
    assert entries.calibration_dose_rate_1.value == pytest.approx(0.65)


def test_gmc800_values():
    entries = ConfigManager(ConfigC6, CFG_800).entries
    assert entries.lcd_backlight_level.value == 10
    assert entries.fast_estimate_time.value == "dynamic"
    assert entries.theme.value == "dark"
    assert entries.calibration_cpm_6.value == 307600
    assert entries.calibration_dose_rate_6.value == 2000.0


def test_to_dict_decodes_values_in_byte_order():
    cfg = ConfigManager(ConfigW64, CFG_500)
    values = cfg.to_dict()
    assert values["speaker"] is False
    assert values["save_data_type"] == "CPM"
    assert list(values) == list(ConfigW64.definitions)


def test_print_table():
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
    cfg = ConfigManager(ConfigW64, CFG_500)
    assert repr(cfg) == (
        "ConfigManager(spec=ConfigW64, size=512, "
        f"entries={len(ConfigW64.definitions)}, has_changes=False)"
    )
    assert "name='speaker'" in repr(ConfigW64.speaker)
    assert "value=False" in repr(cfg.entries.speaker)
    cfg.entries.speaker.value = True
    assert "has_changes=True" in repr(cfg)


def test_private_text_stays_private():
    class Example(BaseConfigSpec):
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


def test_spi_address():
    raw = bytearray(ConfigL.size)
    raw[38:41] = b"\x01\x23\x45"
    entries = ConfigManager(ConfigL, raw).entries
    assert entries.data_save_address.value == 0x012345
    assert entries.data_save_address.raw_value == raw[38:41]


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
    raw = bytearray(spec.size)
    # Deliberately outside calendar ranges. Keep every component as stored.
    components = bytes([23, 13, 0, 24, 60, 255])
    raw[offset : offset + 6] = components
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
    assert not any(name.startswith("saved_") for name in spec.definitions)


# Changing #############################################################################


def test_set_value_and_get_changes():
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


@pytest.mark.parametrize("spec,encoding", [(ConfigS2, "<f"), (ConfigW64, ">f")])
def test_set_float_changes_only_its_bytes(spec, encoding):
    cfg = ConfigManager(spec, bytes(spec.size))
    cfg.entries.calibration_dose_rate_1.value = 0.39
    assert cfg.entries.calibration_dose_rate_1.value == pytest.approx(0.39)
    expected = bytearray(spec.size)
    struct.pack_into(encoding, expected, 10, 0.39)
    assert cfg.get_bytes() == expected


def test_set_value_with_range():
    level = ConfigManager(ConfigC6, CFG_800).entries.lcd_backlight_level
    level.value = 30
    assert level.value == 30
    level.value = 0
    with pytest.raises(ValueError, match="above the maximum 30"):
        level.value = 31
    assert level.value == 0


def test_text_size_counts_encoded_bytes():
    class Example(BaseConfigSpec):
        size = 4
        text = ConfigEntryText(0, "4s", writable=True, encoding="utf-8")

    entry = ConfigManager(Example, bytes(4)).entries.text
    entry.value = "µSv"
    assert entry.raw_value == b"\xc2\xb5Sv"
    with pytest.raises(ValueError, match="4 bytes"):
        entry.value = "µSv/h"
    with pytest.raises(ValueError, match="NUL"):
        entry.value = "a\x00b"
    assert entry.value == "µSv"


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
    cfg = ConfigManager(ConfigW64, CFG_500)
    with pytest.raises(error, match=name):
        setattr(getattr(cfg.entries, name), attr, value)
    assert not cfg.has_changes()


def test_unknown_stored_value_does_not_block_other_edits():
    raw = bytearray(CFG_500)
    raw[64] = 3  # Unknown threshold mode.
    cfg = ConfigManager(ConfigW64, raw)
    mode = cfg.entries.threshold_mode
    assert mode.raw_value == 3
    assert mode.value is None
    assert "threshold_mode=3 is not one of" in mode.problem
    assert cfg.validate() == [mode.problem]
    assert "unknown" in str(cfg)

    cfg.entries.speaker.value = True
    assert cfg.validate_changes() == []
    assert cfg.get_changes() == {"speaker": (False, True)}
    mode.value = "CPM"
    assert cfg.get_changes()["threshold_mode"] == (None, "CPM")
    assert cfg.validate() == []


def test_reset_and_replace_preserve_bound_entries():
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


# Preparing writes #####################################################################


@pytest.mark.parametrize("spec", [ConfigS2, ConfigW64])
@pytest.mark.parametrize(
    "new,erase", [(10, False), (8, False), (9, True), (11, True), (266, True)]
)
def test_requires_erase_checks_individual_bits(spec, new, erase):
    raw = bytearray(spec.size)
    raw[8:10] = (10).to_bytes(2, "big")
    cfg = ConfigManager(spec, raw)
    cfg.entries.calibration_cpm_1.value = new
    assert cfg.requires_erase() is erase


def test_prepare_write_preserves_device_changes():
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


def test_prepare_write_detects_conflicts_across_whole_fields():
    raw = bytearray(256)
    raw[8:10] = (100).to_bytes(2, "big")
    cfg = ConfigManager(ConfigS2, raw)
    cfg.entries.calibration_cpm_1.value = 101  # Changed the low byte.
    raw[8] = 1  # The meter changed the high byte.
    with pytest.raises(ValueError, match="calibration_cpm_1"):
        cfg.prepare_write(raw)
    assert cfg.get_changes() == {"calibration_cpm_1": (100, 101)}


# Creating a manager and defining layouts ##############################################


@pytest.mark.parametrize("size", [256, 511, 513])
def test_wrong_size(size):
    with pytest.raises(ValueError, match=f"ConfigW64 expects 512 bytes, got {size}"):
        ConfigManager(ConfigW64, bytes(size))


def test_explicit_spec_and_config_bytes_are_required():
    for invalid in (None, "GMC-500+Re 2.22", object, CFG_500):
        with pytest.raises(TypeError, match="BaseConfigSpec"):
            ConfigManager(invalid, CFG_500)
    with pytest.raises(TypeError, match="config_bytes"):
        ConfigManager(ConfigW64, 512)
    with pytest.raises(TypeError):
        ConfigManager(config_bytes=CFG_500)


def test_entries_cannot_be_replaced_or_deleted():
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


@pytest.mark.parametrize("type_,size", [("B", 1), (">H", 2), ("<f", 4), ("6s", 6)])
def test_entry_size_from_type(type_, size):
    assert BaseConfigEntry(0, type_).size == size


def test_spec_refuses_overlaps_and_out_of_bounds_fields():
    with pytest.raises(ValueError, match="both use byte 1"):

        class Overlap(BaseConfigSpec):
            size = 8
            first = BaseConfigEntry(0, ">H")
            second = BaseConfigEntry(1, "B")

    with pytest.raises(ValueError, match="doesn't fit in 8 bytes"):

        class TooLong(BaseConfigSpec):
            size = 8
            field = BaseConfigEntry(7, ">H")


def test_inherited_fields_can_be_overridden_but_not_hidden():
    class Example(BaseConfigSpec):
        size = 4
        flag = ConfigEntryBool(0, "B")

    class Revised(Example):
        flag = ConfigEntryBool(1, "B")

    assert Revised.definitions["flag"] is Revised.flag
    assert Revised.flag.index == 1
    assert Example.flag.index == 0
    with pytest.raises(TypeError):
        Revised.definitions["flag"] = Example.flag
    with pytest.raises(TypeError, match="hides a config entry"):

        class Hidden(Example):
            flag = None


# Picking a spec #######################################################################


@pytest.mark.parametrize(
    "spec",
    [ConfigL, ConfigS1, ConfigS2, ConfigV5, ConfigW32, ConfigW64, ConfigW6, ConfigC6],
)
def test_entries_are_in_byte_order(spec):
    indexes = [field.index for field in spec.definitions.values()]
    assert indexes == sorted(indexes)


@pytest.mark.parametrize(
    "device", device_match_list, ids=[d["match_regex"] for d in device_match_list]
)
def test_every_known_device_has_a_layout(device):
    version = device["version_example"]
    if not version:
        version = device["match_regex"].replace("\\", "") + "Re 1.00"
    family = {
        DeviceRFC1201: Config300,
        DeviceRFC1801: Config500,
        DeviceSpec404: ConfigC6,
    }
    spec = get_config_spec(version)
    assert spec is not None
    assert issubclass(spec, family[device["protocol_class"]])


@pytest.mark.parametrize(
    "version,spec",
    [
        ("GMC-300SRe 1.08", ConfigS1),
        ("GMC-300SRe 1.09", ConfigS2),
        ("GMC-320SRe 1.15", ConfigS2),
        ("GMC-300E+Re 4.00", ConfigL),
        ("GMC-320+Re 4.99", ConfigL),
        ("GMC-320Re 5.00", ConfigV5),
        ("GMC-320+V5Re 1.00", ConfigV5),
        ("GMC-500+Re 1.99", ConfigW32),
        ("GMC-500+Re 2.00", ConfigW64),
        ("GMC-500+Re 2.43Z", ConfigW64),
        ("GMC-500+Re 2.44", ConfigW6),
        ("GMC-600+Re 2.49G", ConfigW6),
        ("GMC500+ Re 2.44a\x00\r\n", ConfigW6),
        ("GMC-800Re1.08", ConfigC6),
        ("GMC-SE Re 1.05", ConfigL),
    ],
)
def test_revision_matching(version, spec):
    assert get_config_spec(version) is spec


@pytest.mark.parametrize(
    "version", ["GMC-999Re 1.00", "GMC-500+", "GMC-500+Re 2", "GMC-600 ProRe 2.50"]
)
def test_unresolved_version_still_allows_explicit_layout(version, caplog):
    assert get_config_spec(version) is None
    assert "No config spec" in caplog.text
    assert ConfigManager(ConfigW64, CFG_500).entries.threshold_cpm.value == 100

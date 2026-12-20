import logging

import pytest

from pygmc.config import (
    RFC1201,
    RFC1801,
    SPEC404,
    Config,
    ConfigEntry,
    ConfigSpec,
    config_match_list,
    get_config_spec,
)
from pygmc.config.specs import get_revision
from pygmc.devices.auto_get_device import device_match_list
from pygmc.devices.device_rfc1201 import DeviceRFC1201
from pygmc.devices.device_rfc1801 import DeviceRFC1801
from pygmc.devices.device_spec404 import DeviceSpec404

from .data import data_gmc300s, data_gmc320, data_gmc500_plus, data_gmc800, data_gmcse

CFG_500 = data_gmc500_plus.gets_cmd_response_map[b"<GETCFG>>"]
VER_500 = "GMC-500+Re 2.22"
CFG_800 = data_gmc800.cmd_response_map[b"<GETCFG>>"]
VER_800 = "GMC-800Re1.08"


def _recorded(name, responses, results, spec):
    return pytest.param(
        responses[b"<GETCFG>>"],
        results["get_version"],
        results["get_config"],
        spec,
        id=name,
    )


# Recorded device replies: (config bytes, version, get_config() dict, spec)
RECORDED = [
    _recorded(
        "GMC-300S", data_gmc300s.cmd_response_map, data_gmc300s.device_result_map, RFC1201
    ),
    _recorded(
        "GMC-320", data_gmc320.cmd_response_map, data_gmc320.device_result_map, RFC1201
    ),
    _recorded(
        "GMC-SE", data_gmcse.cmd_response_map, data_gmcse.device_result_map, RFC1201
    ),
    _recorded(
        "GMC-500+",
        data_gmc500_plus.gets_cmd_response_map,
        data_gmc500_plus.gets_device_result_map,
        RFC1801,
    ),
    _recorded(
        "GMC-800", data_gmc800.cmd_response_map, data_gmc800.device_result_map, SPEC404
    ),
]


# Recorded configs #####################################################################


@pytest.mark.parametrize("raw,version,legacy,spec", RECORDED)
def test_recorded_config_matches_get_config(raw, version, legacy, spec, caplog):
    cfg = Config(raw, version)
    assert cfg.spec is spec
    assert cfg.to_dict() == legacy
    assert cfg.get_bytes() == raw
    assert cfg.get_changes() == {}
    # every stored value is one the spec allows
    assert caplog.records == []


@pytest.mark.parametrize("raw,version,legacy,spec", RECORDED)
def test_setting_values_read_back_changes_no_bytes(raw, version, legacy, spec):
    cfg = Config(raw, version)
    for name, entry in spec.entries.items():
        if entry.writable:
            cfg.set_value(name, cfg.get_value(name))
    assert cfg.get_bytes() == raw


# Reading ##############################################################################


def test_get_value_and_meaning():
    cfg = Config(CFG_500, VER_500)
    assert cfg.get_value("Power") == 0
    assert cfg.get_value("Power", meaning=True) == "ON"
    assert cfg.get_value("ThresholdMode", meaning=True) == "CPM"
    assert cfg.get_value("Baudrate", meaning=True) == 115200
    # no meanings... the value
    assert cfg.get_value("CalibrationCPM_0", meaning=True) == 100
    assert cfg.get_value("Calibration_uSv_0") == pytest.approx(0.65)


def test_gmc800_values():
    cfg = Config(CFG_800, VER_800)
    assert cfg.get_value("LCD_Backlight_Level") == 10
    assert cfg.get_value("Fast_Estimate_Time", meaning=True) == "dynamic"
    assert cfg.get_value("Theme", meaning=True) == "dark mode ON"
    assert cfg.get_value("Calibration_CPM_6") == 307600
    assert cfg.get_value("Calibration_USV_6") == 2000.0


def test_to_dict_meanings():
    cfg = Config(CFG_500, VER_500)
    meanings = cfg.to_dict(meaning=True)
    assert meanings["Speaker"] == "OFF"
    assert meanings["SaveDataType"] == "CPM"
    assert list(meanings) == list(RFC1801.entries)


def test_entries_are_in_byte_order():
    for spec in (RFC1201, RFC1801, SPEC404):
        indexes = [entry.index for entry in spec.entries.values()]
        assert indexes == sorted(indexes)


def test_print_table():
    cfg = Config(CFG_500, VER_500)
    lines = str(cfg).splitlines()
    assert lines[0] == "GMC-500+Re 2.22 config (spec RFC1801, 512 bytes)"
    assert lines[1].split() == ["Name", "Value", "Meaning", "Writable", "Description"]
    # one line per setting, no changes yet
    assert len(lines) == 2 + len(RFC1801.entries)
    assert lines[2].split()[:4] == ["Power", "0", "ON", "no"]
    assert "0.65" in str(cfg)  # float32 0.6499999761581421

    cfg.set_value("Speaker", "ON")
    lines = str(cfg).splitlines()
    assert "Speaker *" in str(cfg)
    assert lines[-1] == "* changed, not written to the device"


def test_repr():
    cfg = Config(CFG_500, VER_500)
    assert repr(cfg) == "<Config 'GMC-500+Re 2.22' spec=RFC1801 changes=0>"
    assert repr(RFC1801) == "ConfigSpec('RFC1801', size=512, entries=18)"
    assert repr(RFC1801.entries["Speaker"]) == (
        "ConfigEntry(index=2, type_='B', writable=True)"
    )


# Changing #############################################################################


def test_set_value_and_get_changes():
    cfg = Config(CFG_500, VER_500)
    cfg.set_value("Speaker", "on")  # meanings ignore case
    cfg.set_value("ThresholdMode", "µSv/h")
    cfg.set_value("ThresholdCPM", 250)
    assert cfg.get_value("Speaker") == 1
    assert cfg.get_changes() == {
        "Speaker": (0, 1),
        "ThresholdCPM": (100, 250),
        "ThresholdMode": (0, 1),
    }

    cfg.set_value("ThresholdMode", 2)
    assert cfg.get_value("ThresholdMode", meaning=True) == "mR/h"

    # back to how the device had it
    cfg.set_value("Speaker", 0)
    cfg.set_value("ThresholdMode", "CPM")
    cfg.set_value("ThresholdCPM", 100)
    assert cfg.get_changes() == {}
    assert cfg.get_bytes() == CFG_500


def test_set_float_changes_only_its_bytes():
    cfg = Config(CFG_500, VER_500)
    cfg.set_value("Calibration_uSv_0", 0.39)
    assert cfg.get_value("Calibration_uSv_0") == pytest.approx(0.39)
    new = cfg.get_bytes()
    # Calibration_uSv_0 is index 10, 4 bytes
    assert new[:10] == CFG_500[:10]
    assert new[10:14] != CFG_500[10:14]
    assert new[14:] == CFG_500[14:]


def test_set_value_with_range():
    cfg = Config(CFG_800, VER_800)
    cfg.set_value("LCD_Backlight_Level", 30)
    cfg.set_value("LCD_Backlight_Level", 0)
    with pytest.raises(
        ValueError, match="LCD_Backlight_Level=31 is above the maximum 30"
    ):
        cfg.set_value("LCD_Backlight_Level", 31)


@pytest.mark.parametrize(
    "name,value,error,message",
    [
        ("Power", 1, ValueError, "Power is read-only. Backwards: 0=ON, 1=OFF"),
        ("Baudrate", 1, ValueError, "Baudrate is read-only. Changing it drops"),
        ("Speakr", 1, KeyError, "'Speakr' isn't in the RFC1801 config"),
        ("Speaker", True, TypeError, "Speaker takes 0=OFF, 1=ON... not True/False"),
        ("Speaker", 2, ValueError, "Speaker=2 is not one of 0=OFF, 1=ON"),
        ("Speaker", "loud", ValueError, "Speaker='loud' is not one of 0=OFF, 1=ON"),
        ("Speaker", 1.0, ValueError, "Speaker=1.0 is not one of 0=OFF, 1=ON"),
        ("ThresholdCPM", False, TypeError, "ThresholdCPM takes a number... not True"),
        ("ThresholdCPM", 100.5, TypeError, "ThresholdCPM takes a whole number"),
        ("ThresholdCPM", "100", TypeError, "ThresholdCPM takes a whole number"),
        ("ThresholdCPM", 70000, ValueError, "ThresholdCPM=70000 doesn't fit in 2 byte"),
        ("ThresholdCPM", -1, ValueError, "ThresholdCPM=-1 doesn't fit in 2 byte"),
        ("Threshold_uSv", -0.1, ValueError, "Threshold_uSv=-0.1 is below the minimum 0"),
        ("Threshold_uSv", float("nan"), ValueError, "Threshold_uSv=nan is not a finite"),
        ("Threshold_uSv", "0.5", TypeError, "Threshold_uSv takes a number, got '0.5'"),
        ("Threshold_uSv", 1e39, ValueError, "Threshold_uSv=1e\\+39 doesn't fit in 4"),
    ],
)
def test_set_value_refuses_and_changes_nothing(name, value, error, message):
    cfg = Config(CFG_500, VER_500)
    with pytest.raises(error, match=message):
        cfg.set_value(name, value)
    assert cfg.get_bytes() == CFG_500


# Writing ##############################################################################


def test_write_untested_version_needs_force(caplog):
    cfg = Config(CFG_500, VER_500)
    with pytest.raises(ValueError, match="never tested on GMC-500\\+Re 2.22"):
        cfg.check_before_write(VER_500)

    with caplog.at_level(logging.WARNING):
        cfg.check_before_write(VER_500, force=True)
    assert "Writing the config anyway (force=True)" in caplog.text


def test_write_tested_version(monkeypatch, caplog):
    monkeypatch.setattr("pygmc.config.config.write_tested_versions", [VER_500])
    cfg = Config(CFG_500, VER_500)
    cfg.check_before_write(VER_500)
    assert caplog.records == []


@pytest.mark.parametrize("device_version", ["GMC-500+Re 2.24", "GMC-300SRe 1.14"])
def test_write_to_another_device_is_refused_even_forced(device_version):
    cfg = Config(CFG_500, VER_500)
    with pytest.raises(ValueError, match="refusing to write it to"):
        cfg.check_before_write(device_version, force=True)


def test_unknown_stored_value(monkeypatch, caplog):
    monkeypatch.setattr("pygmc.config.config.write_tested_versions", [VER_500])
    raw = bytearray(CFG_500)
    raw[64] = 3  # ThresholdMode
    with caplog.at_level(logging.WARNING):
        cfg = Config(bytes(raw), VER_500)
    assert "ThresholdMode=3 is not one of 0=CPM, 1=µSv/h, 2=mR/h" in caplog.text

    # still readable
    assert cfg.get_value("ThresholdMode") == 3
    assert cfg.get_value("ThresholdMode", meaning=True) == 3
    assert "unknown" in str(cfg)

    # ...but not written without force
    with pytest.raises(ValueError, match="ThresholdMode=3 is not one of"):
        cfg.check_before_write(VER_500)
    cfg.check_before_write(VER_500, force=True)

    cfg.set_value("ThresholdMode", "CPM")
    cfg.check_before_write(VER_500)


# Creating a Config ####################################################################


def test_wrong_size():
    with pytest.raises(ValueError, match="RFC1801 expects 512 bytes, got 256"):
        Config(CFG_500[:256], VER_500)
    with pytest.raises(ValueError, match="RFC1801 expects 512 bytes, got 513"):
        Config(CFG_500 + b"\xaa", VER_500)


def test_wrong_types():
    with pytest.raises(TypeError, match="cfg_bytes must be the bytes from <GETCFG>>"):
        Config({"Power": 0}, VER_500)
    with pytest.raises(TypeError, match="version must be the str"):
        Config(CFG_500, None)


def test_unknown_device(caplog):
    with pytest.raises(ValueError, match="No config spec for version='GMC-999Re 1.00'"):
        Config(CFG_500, "GMC-999Re 1.00")
    assert "Please open an issue" in caplog.text

    # try a spec on a device pygmc doesn't know
    cfg = Config(CFG_500, "GMC-999Re 1.00", config_spec=RFC1801)
    assert cfg.get_value("ThresholdCPM") == 100


# Specs ################################################################################


def test_entry_size_from_type():
    assert ConfigEntry(index=0, type_="B").size == 1
    assert ConfigEntry(index=0, type_=">H").size == 2
    assert ConfigEntry(index=0, type_="<f").size == 4


def test_spec_refuses_entries_sharing_a_byte():
    entries = {
        "A": ConfigEntry(index=0, type_=">H"),
        "B": ConfigEntry(index=1, type_="B"),
    }
    with pytest.raises(ValueError, match="Test: B and A both use byte 1"):
        ConfigSpec("Test", 8, entries)


def test_spec_refuses_entry_past_the_end():
    with pytest.raises(ValueError, match="Test: A doesn't fit in 8 bytes"):
        ConfigSpec("Test", 8, {"A": ConfigEntry(index=7, type_=">H")})


# Picking a spec #######################################################################


@pytest.mark.parametrize(
    "version,revision",
    [
        ("GMC-300SRe 1.14", 1.14),
        ("GMC-800Re1.08", 1.08),
        ("GMC-SE Re 1.05", 1.05),
        ("GMC-500+Re 2.22", 2.22),
        ("GMC 404 Re3.14A", 3.14),
        ("GMC-500+", None),
    ],
)
def test_get_revision(version, revision):
    assert get_revision(version) == revision


PROTOCOL_SPECS = {
    DeviceRFC1201: RFC1201,
    DeviceRFC1801: RFC1801,
    DeviceSpec404: SPEC404,
}


@pytest.mark.parametrize(
    "device", device_match_list, ids=[d["match_regex"] for d in device_match_list]
)
def test_every_known_device_has_its_protocols_spec(device):
    # Devices without a version example get a made up one e.g. GMC-300E+Re 1.00
    version = device["version_example"]
    if not version:
        version = device["match_regex"].replace("\\", "") + "Re 1.00"
    assert get_config_spec(version) is PROTOCOL_SPECS[device["protocol_class"]]


@pytest.mark.parametrize(
    "match", config_match_list, ids=[m["match_regex"] for m in config_match_list]
)
def test_config_match_list_examples(match):
    assert get_config_spec(match["version_example"]) is match["config_spec"]


RE240 = ConfigSpec("GMC-500+ Re 2.40 to 2.49", 512, {})
ODD = ConfigSpec("GMC-500+ Re 2.22 & 2.24", 512, {})


@pytest.mark.parametrize(
    "version,spec",
    [
        ("GMC-500+Re 2.39", RFC1801),
        ("GMC-500+Re 2.40", RE240),
        ("GMC-500+Re 2.49", RE240),
        ("GMC-500+Re 2.50", RFC1801),
        ("GMC-500+Re 2.22", ODD),
        ("GMC-500+Re 2.24", ODD),
        ("GMC-500+Re 2.23", RFC1801),
        # no revision... can't be in a revision range
        ("GMC-500+", RFC1801),
        ("GMC-500Re 2.45", RFC1801),
    ],
)
def test_revision_matching(monkeypatch, version, spec):
    match_list = [
        {
            "match_regex": r"GMC-500\+",
            "min_revision": 2.40,
            "max_revision": 2.49,
            "config_spec": RE240,
            "version_example": "GMC-500+Re 2.40",
        },
        {
            "match_regex": r"GMC-500\+Re 2\.(22|24)",
            "min_revision": None,
            "max_revision": None,
            "config_spec": ODD,
            "version_example": "GMC-500+Re 2.22",
        },
        {
            "match_regex": r"GMC-500",
            "min_revision": None,
            "max_revision": None,
            "config_spec": RFC1801,
            "version_example": "GMC-500+Re 2.22",
        },
    ]
    monkeypatch.setattr("pygmc.config.specs.config_match_list", match_list)
    assert get_config_spec(version) is spec


def test_no_spec_for_unknown_device(caplog):
    assert get_config_spec("GMC-999Re 1.00") is None
    assert "No config spec for version=GMC-999Re 1.00" in caplog.text

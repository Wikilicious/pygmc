"""Check recorded GETCFG replies against the existing device decoders."""

import pytest

from pygmc.config import (
    ConfigC6,
    ConfigL,
    ConfigManager,
    ConfigS2,
    ConfigW64,
    get_config_spec,
)

from ..data import data_gmc300s, data_gmc320, data_gmc500_plus, data_gmc800, data_gmcse


def _recorded(responses, results, spec):
    """Pair a captured GETCFG reply with its expected layout and label it by GETVER."""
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
    """
    Compare each layout's raw values with the recorded Device.get_config() results.

    The same capture must pass validation and keep every byte intact, including
    bytes outside the fields that the device decoder knows about.
    """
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
    """Check that writing back decoded and raw values preserves every GETCFG byte."""
    cfg = ConfigManager(get_config_spec(results["get_version"]), raw)
    for name, field in spec.definitions.items():
        if field.writable:
            entry = getattr(cfg.entries, name)
            entry.value = entry.value
            assert not cfg.has_changes(), name
            entry.raw_value = entry.raw_value
            assert not cfg.has_changes(), name


def test_get_value_and_raw_value():
    """Check the GMC-500+ inverted power flag, units, baud rate and calibration."""
    raw = data_gmc500_plus.gets_cmd_response_map[b"<GETCFG>>"]
    entries = ConfigManager(ConfigW64, raw).entries
    assert entries.power.raw_value == 0
    assert entries.power.value is True  # Backwards on this model.
    assert entries.threshold_mode.value == "CPM"
    assert entries.baudrate.value == 115200
    assert entries.calibration_cpm_1.value == 100
    assert entries.calibration_dose_rate_1.value == pytest.approx(0.65)


def test_gmc800_values():
    """Check GMC-800 display settings, dynamic estimates and calibration point six."""
    raw = data_gmc800.cmd_response_map[b"<GETCFG>>"]
    entries = ConfigManager(ConfigC6, raw).entries
    assert entries.lcd_backlight_level.value == 10
    assert entries.fast_estimate_time.value == "dynamic"
    assert entries.theme.value == "dark"
    assert entries.calibration_cpm_6.value == 307600
    assert entries.calibration_dose_rate_6.value == 2000.0

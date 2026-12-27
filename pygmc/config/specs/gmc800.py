"""GMC-800 layout. Source keys for the field comments are in specs/__init__.py."""

from ..entries import BaseConfigEntry, ConfigEntryBool, ConfigEntryEnum, ConfigEntryRange
from .base import BaseConfigSpec


class ConfigC6(BaseConfigSpec):
    """GMC-800. Six points again, completely different addresses."""

    size = 512
    layout_id = "C6"

    # [P-800, GQ10394 #2] The old alarm, threshold and calibration fields are obsolete.
    power = ConfigEntryBool(
        0,
        "B",
        "Backwards! Zero means ON. Use power_on() & power_off().",
        true_value=0,
        false_value=1,
    )
    save_data_type = ConfigEntryEnum(
        32,
        "B",
        "History data saved to the device's memory",
        writable=True,
        value_to_meaning={
            0: "OFF",
            1: "every second",
            2: "every minute",
            3: "every hour",
        },
    )
    power_saving_mode = ConfigEntryEnum(
        44, "B", value_to_meaning={0: "dim", 1: "turn off", 2: "disabled"}, writable=True
    )
    lcd_backlight_level = ConfigEntryRange(
        53,
        "B",
        "0=dimmest (still on), 30=brightest",
        min_value=0,
        max_value=30,
        writable=True,
    )
    led = ConfigEntryBool(60, "B", "LED counter indicator", writable=True)
    fast_estimate_time = ConfigEntryEnum(
        69,
        "B",
        writable=True,
        value_to_meaning={
            3: "dynamic",
            5: "5 seconds",
            10: "10 seconds",
            20: "20 seconds",
            30: "30 seconds",
            60: "60 seconds",
        },
    )
    alarm_volume = ConfigEntryRange(
        71, "B", "0=OFF, 15=max", min_value=0, max_value=15, writable=True
    )
    tube_voltage = BaseConfigEntry(72, "B", "Tube voltage level (default 44)")

    # [P-800, GQ10394 #2, GL]
    calibration_cpm_1 = BaseConfigEntry(73, ">I", writable=True)
    calibration_cpm_2 = BaseConfigEntry(77, ">I", writable=True)
    calibration_cpm_3 = BaseConfigEntry(81, ">I", writable=True)
    calibration_cpm_4 = BaseConfigEntry(85, ">I", writable=True)
    calibration_cpm_5 = BaseConfigEntry(89, ">I", writable=True)
    calibration_cpm_6 = BaseConfigEntry(93, ">I", writable=True)
    calibration_dose_rate_1 = ConfigEntryRange(
        97, ">f", "µSv/h", min_value=0, writable=True
    )
    calibration_dose_rate_2 = ConfigEntryRange(
        101, ">f", "µSv/h", min_value=0, writable=True
    )
    calibration_dose_rate_3 = ConfigEntryRange(
        105, ">f", "µSv/h", min_value=0, writable=True
    )
    calibration_dose_rate_4 = ConfigEntryRange(
        109, ">f", "µSv/h", min_value=0, writable=True
    )
    calibration_dose_rate_5 = ConfigEntryRange(
        113, ">f", "µSv/h", min_value=0, writable=True
    )
    calibration_dose_rate_6 = ConfigEntryRange(
        117, ">f", "µSv/h", min_value=0, writable=True
    )

    # [P-800, GQ10394 #2]
    click_sound = ConfigEntryBool(
        121, "B", "Clicking sound for each count", writable=True
    )
    speaker_volume = ConfigEntryRange(
        122, "B", "0=OFF, 15=max", min_value=0, max_value=15, writable=True
    )
    vibration = ConfigEntryBool(123, "B", writable=True)
    alarm_cpm = BaseConfigEntry(125, ">I", "Alarm threshold", writable=True)
    theme = ConfigEntryEnum(
        129,
        "B",
        "0 means dark mode is ON",
        value_to_meaning={0: "dark", 1: "light"},
        writable=True,
    )

"""
256-byte layouts for the GMC-300, 320 and SE.

Byte 69 starts the saved timestamp on L, holds the fast estimate time on
S1 and S2, and starts the SSID on V5.

Source keys for the field comments are in specs/__init__.py.
"""

from ..entries import (
    BaseConfigEntry,
    ConfigEntryBool,
    ConfigEntryEnum,
    ConfigEntryRange,
    ConfigEntrySPIAddress,
    ConfigEntryText,
    ConfigEntryTextUnwise,
)
from .base import BaseConfigSpec


class Config300(BaseConfigSpec):
    """Settings shared by all 256-byte layouts."""

    size = 256

    # [P-base, GQ4948 #9, GL]
    power = ConfigEntryBool(
        0,
        "B",
        "Backwards! Zero means ON. Use power_on() & power_off().",
        true_value=0,
        false_value=1,
    )
    alarm = ConfigEntryBool(1, "B", "Enable the alarm", writable=True)
    speaker = ConfigEntryBool(2, "B", "Enable the speaker", writable=True)

    # [GQ4447 #1, GQ4948 #9, GQ10437 #5] The older 300E calls byte 3
    # GraphicModeOnOff. Leave the code uninterpreted across these models.
    idle_display_mode = BaseConfigEntry(3, "B")
    backlight_timeout_seconds = BaseConfigEntry(4, "B")
    idle_title_display_mode = BaseConfigEntry(5, "B")
    alarm_cpm = BaseConfigEntry(6, ">H", "Alarm threshold in CPM")

    # [P-base, P-300, GQ10116 #20] CPM big-endian, dose rates little-endian.
    calibration_cpm_1 = BaseConfigEntry(8, ">H", writable=True)
    calibration_dose_rate_1 = ConfigEntryRange(
        10, "<f", "µSv/h", min_value=0, writable=True
    )
    calibration_cpm_2 = BaseConfigEntry(14, ">H", writable=True)
    calibration_dose_rate_2 = ConfigEntryRange(
        16, "<f", "µSv/h", min_value=0, writable=True
    )
    calibration_cpm_3 = BaseConfigEntry(20, ">H", writable=True)
    calibration_dose_rate_3 = ConfigEntryRange(
        22, "<f", "µSv/h", min_value=0, writable=True
    )

    # [P-300, P-500, GQ4948 #9]
    idle_text_state = BaseConfigEntry(26, "B", "Meaning varies with firmware")

    # [P-300, GQ10116, GL]
    alarm_dose_rate = ConfigEntryRange(27, "<f", "µSv/h", min_value=0, writable=True)

    # [GQ4948 #9, GL]
    alarm_type = ConfigEntryEnum(31, "B", value_to_meaning={0: "CPM", 1: "µSv/h"})

    # [P-base, GQ4948 #9, GL] GeigerLog also describes modes 4 and 5.
    save_data_type = ConfigEntryEnum(
        32,
        "B",
        "History data saved to the device's memory",
        writable=True,
        value_to_meaning={
            0: "OFF",
            1: "CPS",
            2: "CPM",
            3: "CPM hourly average",
            4: "CPS above threshold",
            5: "CPM above threshold",
        },
    )

    # [GQ4948 #9, GQ10437 #5] Keep zoom as a raw word.
    swivel_display = BaseConfigEntry(33, "B")
    zoom = BaseConfigEntry(34, ">I", "Raw zoom setting")
    data_save_address = ConfigEntrySPIAddress(38, "SPI write address")
    data_read_address = ConfigEntrySPIAddress(41, "SPI read address")
    power_saving_mode = BaseConfigEntry(44, "B")
    display_contrast = BaseConfigEntry(48, "B")

    # [P-base, GQ4948 #9, GL]
    max_cpm = BaseConfigEntry(49, ">H", "Highest recorded CPM, 65535 if unset")

    # [GQ4948 #9, GQ10437 #5]
    large_font_mode = BaseConfigEntry(52, "B")
    lcd_backlight_level = BaseConfigEntry(53, "B")
    reverse_display_mode = BaseConfigEntry(54, "B")
    motion_detect = BaseConfigEntry(55, "B")

    # [P-base, GQ4948 #9, GL]
    battery_type = ConfigEntryEnum(
        56,
        "B",
        "The wrong type could charge non-rechargeable batteries",
        value_to_meaning={0: "rechargeable", 1: "non-rechargeable"},
    )

    # [P-300, GQ4948 #12, GL]
    baudrate = ConfigEntryEnum(
        57,
        "B",
        "Changing it drops the USB connection",
        value_to_meaning={
            64: 1200,
            160: 2400,
            208: 4800,
            232: 9600,
            240: 14400,
            244: 19200,
            248: 28800,
            250: 38400,
            252: 57600,
            254: 115200,
        },
    )

    # [GQ4948 #9, GQ10437 #5]
    graphic_drawing_mode = BaseConfigEntry(59, "B")
    led = ConfigEntryBool(60, "B", "LED counter indicator")

    # [P-base, GQ4948 #17, GL] History thresholds are separate from the alarm.
    threshold_cpm = BaseConfigEntry(
        62, ">H", "History save threshold in CPM", writable=True
    )
    threshold_mode = ConfigEntryEnum(
        64,
        "B",
        "Unit of the history save threshold",
        writable=True,
        value_to_meaning={0: "CPM", 1: "µSv/h", 2: "mR/h"},
    )

    # [P-300, GQ10116, GL]
    threshold_dose_rate = ConfigEntryRange(
        65, "<f", "History save threshold in dose units", min_value=0, writable=True
    )


class ConfigL(Config300):
    """Legacy 300/320. The SE uses this layout as our best guess."""

    layout_id = "L"

    # [P-320raw, GQ10116 #19] Offset inferred from Re 4.26.
    saved_year = BaseConfigEntry(69, "B", "History year")
    saved_month = BaseConfigEntry(70, "B", "History month")
    saved_day = BaseConfigEntry(71, "B", "History day")
    saved_hour = BaseConfigEntry(72, "B", "History hour")
    saved_minute = BaseConfigEntry(73, "B", "History minute")
    saved_second = BaseConfigEntry(74, "B", "History second")


class ConfigS1(Config300):
    """Early S-series firmware."""

    layout_id = "S1"

    # [P-Sraw, GQ10116] The dump confirms the bytes. Some fields may be unused.
    sensitivity_mode = BaseConfigEntry(45, "B")
    counter_delay = BaseConfigEntry(46, ">H")
    sensitivity_auto_mode_threshold = BaseConfigEntry(51, "B")
    cpm_speaker_on_off_calib = BaseConfigEntry(58, "B")
    hcpm_cal = BaseConfigEntry(61, "B")

    # [P-Sraw, GQ10116, GL]
    fast_estimate_time = BaseConfigEntry(69, "B", "Seconds, 3 = dynamic")

    # [GQ10116 #19, GQ10116 #20, GL] Re 1.03 stores 23 for 2023.
    saved_year = BaseConfigEntry(70, "B", "History year")
    saved_month = BaseConfigEntry(71, "B", "History month")
    saved_day = BaseConfigEntry(72, "B", "History day")
    saved_hour = BaseConfigEntry(73, "B", "History hour")
    saved_minute = BaseConfigEntry(74, "B", "History minute")
    saved_second = BaseConfigEntry(75, "B", "History second")


class ConfigS2(Config300):
    """S-series with RTC correction and alarm volume."""

    layout_id = "S2"

    # [P-Sraw, GQ10116] The dump confirms the bytes. Some fields may be unused.
    sensitivity_mode = BaseConfigEntry(45, "B")
    counter_delay = BaseConfigEntry(46, ">H")
    sensitivity_auto_mode_threshold = BaseConfigEntry(51, "B")
    cpm_speaker_on_off_calib = BaseConfigEntry(58, "B")
    hcpm_cal = BaseConfigEntry(61, "B")

    # [P-Sraw, GQ10116, GL]
    fast_estimate_time = BaseConfigEntry(69, "B", "Seconds, 3 = dynamic")

    # [P-Sraw, GQ10116 #19, GQ10116 #22] Signed correction is inferred.
    rtc_offset = BaseConfigEntry(70, "b", "Clock correction")
    alarm_volume = BaseConfigEntry(71, "B")

    # [P-Sraw, GQ10116 #19] GQ's field order puts Save_DateTimeYear at 72.
    # On Re 1.14 those bytes didn't form a date. The date at 121 is unexplained.
    saved_year = BaseConfigEntry(72, "B", "History year (tentative offset)")
    saved_month = BaseConfigEntry(73, "B", "History month (tentative offset)")
    saved_day = BaseConfigEntry(74, "B", "History day (tentative offset)")
    saved_hour = BaseConfigEntry(75, "B", "History hour (tentative offset)")
    saved_minute = BaseConfigEntry(76, "B", "History minute (tentative offset)")
    saved_second = BaseConfigEntry(77, "B", "History second (tentative offset)")


class ConfigV5(Config300):
    """GMC-320+ V5 with 16-byte Wi-Fi credentials."""

    layout_id = "V5"

    # [GQ4948 #22, GL]
    ssid = ConfigEntryTextUnwise(69, "16s")
    password = ConfigEntryTextUnwise(85, "16s")
    website = ConfigEntryText(101, "25s", "Upload server hostname")
    url = ConfigEntryText(126, "12s", "Upload path")
    user_id = ConfigEntryTextUnwise(138, "12s")
    counter_id = ConfigEntryTextUnwise(150, "12s")
    period = BaseConfigEntry(162, "B", "Upload period")
    wifi = ConfigEntryBool(163, "B")

    # [GQ4948 #22, GQ10116 #19] Six bytes after the Wi-Fi flag.
    saved_year = BaseConfigEntry(164, "B", "History year")
    saved_month = BaseConfigEntry(165, "B", "History month")
    saved_day = BaseConfigEntry(166, "B", "History day")
    saved_hour = BaseConfigEntry(167, "B", "History hour")
    saved_minute = BaseConfigEntry(168, "B", "History minute")
    saved_second = BaseConfigEntry(169, "B", "History second")

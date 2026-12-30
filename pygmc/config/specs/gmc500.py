"""
512-byte layouts for the GMC-500 and 600.

Check the credential lengths at byte 69 and the calibration offsets when
adding a revision. W64 ends its timestamp at 379. W6 starts calibration there.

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


class Config500(BaseConfigSpec):
    """Settings shared by the 500 and 600. Each layout supplies its own calibration."""

    size = 512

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

    # [GQ4447 #1, GQ4948 #9, GQ10437 #5] Byte 3 has different names across
    # models. Leave the code uninterpreted here too.
    idle_display_mode = BaseConfigEntry(3, "B")
    backlight_timeout_seconds = BaseConfigEntry(4, "B")
    idle_title_display_mode = BaseConfigEntry(5, "B")
    alarm_cpm = BaseConfigEntry(6, ">H", "Alarm threshold in CPM")

    # W32 and W64 use bytes 8-25 for calibration. W6 moved those fields.

    # [P-300, P-500, GQ4948 #9]
    idle_text_state = BaseConfigEntry(26, "B", "Meaning varies with firmware")

    # [P-500, GQ4948 #9, GL]
    alarm_dose_rate = ConfigEntryRange(27, ">f", "µSv/h", min_value=0, writable=True)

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

    # [P-500, GQ4948 #14, GL] Same offset as the 300, different codes.
    baudrate = ConfigEntryEnum(
        57,
        "B",
        "Changing it drops the USB connection",
        value_to_meaning={
            0: 115200,
            1: 1200,
            2: 2400,
            3: 4800,
            4: 9600,
            5: 14400,
            6: 19200,
            7: 28800,
            8: 38400,
            9: 57600,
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

    # [P-500, GQ4948 #9, GL]
    threshold_dose_rate = ConfigEntryRange(
        65, ">f", "History save threshold in dose units", min_value=0, writable=True
    )


class ConfigW32(Config500):
    """Early 500/600 with 32-byte credential slots."""

    layout_id = "W32"

    # [P-base, P-500, GQ4948 #9] Both members of each pair are big-endian.
    calibration_cpm_1 = BaseConfigEntry(8, ">H", writable=True)
    calibration_dose_rate_1 = ConfigEntryRange(
        10, ">f", "µSv/h", min_value=0, writable=True
    )
    calibration_cpm_2 = BaseConfigEntry(14, ">H", writable=True)
    calibration_dose_rate_2 = ConfigEntryRange(
        16, ">f", "µSv/h", min_value=0, writable=True
    )
    calibration_cpm_3 = BaseConfigEntry(20, ">H", writable=True)
    calibration_dose_rate_3 = ConfigEntryRange(
        22, ">f", "µSv/h", min_value=0, writable=True
    )

    # [P-wifi, GQ4948 #17, GL] Use the corrected offsets from reply 17.
    ssid = ConfigEntryTextUnwise(69, "32s")
    password = ConfigEntryTextUnwise(101, "32s")
    website = ConfigEntryText(133, "32s", "Upload server hostname")
    url = ConfigEntryText(165, "32s", "Upload path")
    user_id = ConfigEntryTextUnwise(197, "32s")
    counter_id = ConfigEntryTextUnwise(229, "32s")
    period = BaseConfigEntry(261, "B", "Upload period")
    wifi = ConfigEntryBool(262, "B")

    # [GQ4948 #17, GQ10116 #19] Offset from GQ's enum, order as on the 300S.
    text_status_mode = ConfigEntryEnum(
        263, "B", value_to_meaning={0: "OFF", 1: "ON", 2: "inverted"}
    )
    saved_year = BaseConfigEntry(264, "B", "History year")
    saved_month = BaseConfigEntry(265, "B", "History month")
    saved_day = BaseConfigEntry(266, "B", "History day")
    saved_hour = BaseConfigEntry(267, "B", "History hour")
    saved_minute = BaseConfigEntry(268, "B", "History minute")
    saved_second = BaseConfigEntry(269, "B", "History second")


class ConfigW64(Config500):
    """500/600 with 64-byte credentials and three calibration points."""

    layout_id = "W64"

    # [P-base, P-500, GQ4948 #9] Both members of each pair are big-endian.
    calibration_cpm_1 = BaseConfigEntry(8, ">H", writable=True)
    calibration_dose_rate_1 = ConfigEntryRange(
        10, ">f", "µSv/h", min_value=0, writable=True
    )
    calibration_cpm_2 = BaseConfigEntry(14, ">H", writable=True)
    calibration_dose_rate_2 = ConfigEntryRange(
        16, ">f", "µSv/h", min_value=0, writable=True
    )
    calibration_cpm_3 = BaseConfigEntry(20, ">H", writable=True)
    calibration_dose_rate_3 = ConfigEntryRange(
        22, ">f", "µSv/h", min_value=0, writable=True
    )

    # [P-500raw, GQ10437 #5, GL] Only the SSID and password grew to 64 bytes.
    ssid = ConfigEntryTextUnwise(69, "64s")
    password = ConfigEntryTextUnwise(133, "64s")
    website = ConfigEntryText(197, "32s", "Upload server hostname")
    url = ConfigEntryText(229, "32s", "Upload path")
    user_id = ConfigEntryTextUnwise(261, "32s")
    counter_id = ConfigEntryTextUnwise(293, "32s")
    period = BaseConfigEntry(325, "B", "Upload period")
    wifi = ConfigEntryBool(326, "B")

    # [P-500raw, GQ10437 #5, GQ4948 #17] Assume the older status codes still apply.
    text_status_mode = ConfigEntryEnum(
        327, "B", value_to_meaning={0: "OFF", 1: "ON", 2: "inverted"}
    )

    # [P-500raw, GQ10437 #5, GL] Some versions lack a second tube or dead time control.
    fast_estimate_time = BaseConfigEntry(328, "B", "Seconds, 3 = dynamic")
    dead_time_enabled = ConfigEntryBool(335, "B")
    dead_time_tube_1 = BaseConfigEntry(336, ">H")
    dead_time_tube_2 = BaseConfigEntry(338, ">H")
    target_hv = BaseConfigEntry(346, ">H")
    hv_calibration = BaseConfigEntry(348, "B")

    # [P-500raw, GQ4948 #17, GQ10116 #19] Inferred from Re 2.22. W6 reuses byte 379.
    saved_year = BaseConfigEntry(374, "B", "History year")
    saved_month = BaseConfigEntry(375, "B", "History month")
    saved_day = BaseConfigEntry(376, "B", "History day")
    saved_hour = BaseConfigEntry(377, "B", "History hour")
    saved_minute = BaseConfigEntry(378, "B", "History minute")
    saved_second = BaseConfigEntry(379, "B", "History second")


class ConfigW6(Config500):
    """500/600 Re 2.44 and later. No calibration at the old addresses."""

    layout_id = "W6"

    # [P-500raw, GQ10437 #5, GL] Only the SSID and password grew to 64 bytes.
    ssid = ConfigEntryTextUnwise(69, "64s")
    password = ConfigEntryTextUnwise(133, "64s")
    website = ConfigEntryText(197, "32s", "Upload server hostname")
    url = ConfigEntryText(229, "32s", "Upload path")
    user_id = ConfigEntryTextUnwise(261, "32s")
    counter_id = ConfigEntryTextUnwise(293, "32s")
    period = BaseConfigEntry(325, "B", "Upload period")
    wifi = ConfigEntryBool(326, "B")

    # [P-500raw, GQ10437 #5, GQ4948 #17] Assume the older status codes still apply.
    text_status_mode = ConfigEntryEnum(
        327, "B", value_to_meaning={0: "OFF", 1: "ON", 2: "inverted"}
    )

    # [P-500raw, GQ10437 #5, GL] Some versions lack a second tube or dead time control.
    fast_estimate_time = BaseConfigEntry(328, "B", "Seconds, 3 = dynamic")
    dead_time_enabled = ConfigEntryBool(335, "B")
    dead_time_tube_1 = BaseConfigEntry(336, ">H")
    dead_time_tube_2 = BaseConfigEntry(338, ">H")
    target_hv = BaseConfigEntry(346, ">H")
    hv_calibration = BaseConfigEntry(348, "B")

    # [GQ10437 #5, GL] The 500+ has THREE points per tube. Don't fit one curve.
    # Keep these read-only until we have a matching capture to verify the encoding.
    calibration_cpm_1 = BaseConfigEntry(379, ">I")
    calibration_cpm_2 = BaseConfigEntry(383, ">I")
    calibration_cpm_3 = BaseConfigEntry(387, ">I")
    calibration_cpm_4 = BaseConfigEntry(391, ">I")
    calibration_cpm_5 = BaseConfigEntry(395, ">I")
    calibration_cpm_6 = BaseConfigEntry(399, ">I")
    calibration_dose_rate_1 = ConfigEntryRange(403, ">f", "µSv/h", min_value=0)
    calibration_dose_rate_2 = ConfigEntryRange(407, ">f", "µSv/h", min_value=0)
    calibration_dose_rate_3 = ConfigEntryRange(411, ">f", "µSv/h", min_value=0)
    calibration_dose_rate_4 = ConfigEntryRange(415, ">f", "µSv/h", min_value=0)
    calibration_dose_rate_5 = ConfigEntryRange(419, ">f", "µSv/h", min_value=0)
    calibration_dose_rate_6 = ConfigEntryRange(423, ">f", "µSv/h", min_value=0)

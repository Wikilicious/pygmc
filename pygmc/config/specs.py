"""
Config layouts (specs) and the rules that pick one for a device.

This module is data. To support a firmware revision with a different layout, derive a
spec from the closest one and add a Rule above its family rule; the first matching rule
wins. For example::

    GMC500PLUS_V24 = RFC1801.derive(
        "GMC-500+ 2.4x",
        change={"threshold_usv": Field(69, ">f", Float(min=0), key="Threshold_uSv")},
        remove={"idle_text_state"},
    )
    Rule("GMC-500+", GMC500PLUS_V24, since="2.40", until="2.60")

``writable=True`` on a field means its meaning is understood and editing it is safe.
Whether a config may be written to a device at all is decided by the rule: only rules
with ``verified=True``, set after a write-and-read-back test on that model and
revision, allow writes. No rule is verified yet.

Field meanings are a best-effort interpretation of
https://www.gqelectronicsllc.com/forum/topic.asp?TOPIC_ID=4948
"""

from .fields import (
    Bool,
    ConfigSpec,
    Enum,
    Field,
    Float,
    Int,
    InvertedBool,
    LabeledIntEnum,
    Mapped,
)
from .resolve import Rule

# Enums ###############################################################################


class ThresholdMode(LabeledIntEnum):
    """
    Unit of the alarm threshold, which picks the threshold field the device uses.

    CPM uses threshold_cpm and µSv/h uses threshold_usv. No field is known for mR/h.
    """

    CPM = 0, "CPM"
    USV_H = 1, "µSv/h"
    MR_H = 2, "mR/h"


class SaveMode(LabeledIntEnum):
    """How often the device saves history data."""

    OFF = 0, "Off"
    EVERY_SECOND = 1, "Every second (CPS)"
    EVERY_MINUTE = 2, "Every minute (CPM)"
    EVERY_HOUR = 3, "Every hour (CPM average)"


class BatteryType(LabeledIntEnum):
    """Battery type set on the device."""

    RECHARGEABLE = 0, "Rechargeable"
    NON_RECHARGEABLE = 1, "Non-rechargeable"


class PowerSavingMode(LabeledIntEnum):
    """GMC-800 power saving mode."""

    DIM = 0, "Dim"
    TURN_OFF = 1, "Turn off"
    DISABLED = 2, "Disabled"


class FastEstimateTime(LabeledIntEnum):
    """GMC-800 fast estimate time."""

    DYNAMIC = 3, "Dynamic"
    SECONDS_5 = 5, "5 seconds"
    SECONDS_10 = 10, "10 seconds"
    SECONDS_20 = 20, "20 seconds"
    SECONDS_30 = 30, "30 seconds"
    SECONDS_60 = 60, "60 seconds"


# Baud-rate codes; see https://www.gqelectronicsllc.com/forum/topic.asp?TOPIC_ID=4948
# reply #12 (300 series) and reply #14 (500/600 series).
BAUD_RATES_RFC1201 = {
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
}
BAUD_RATES_RFC1801 = {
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
}

# Specs ###############################################################################

_BAUDRATE_NOTE = "Read-only: changing it drops the serial connection."


def _rfc_fields(float_fmt, baud_rates):
    """
    Fields shared by RFC1201 and RFC1801.

    The two store floats with opposite byte order and code baud rates differently.
    """
    usv = Float(min=0)
    return {
        "power_on": Field(
            0,
            "B",
            InvertedBool(),
            key="Power",
            description="Stored inverted (0=ON, 1=OFF). Read-only: use the power commands.",
        ),
        "alarm": Field(1, "B", Bool(), key="Alarm", writable=True),
        "speaker": Field(2, "B", Bool(), key="Speaker", writable=True),
        "calibration_cpm_0": Field(8, ">H", key="CalibrationCPM_0", writable=True),
        "calibration_usv_0": Field(
            10, float_fmt, usv, key="Calibration_uSv_0", writable=True
        ),
        "calibration_cpm_1": Field(14, ">H", key="CalibrationCPM_1", writable=True),
        "calibration_usv_1": Field(
            16, float_fmt, usv, key="Calibration_uSv_1", writable=True
        ),
        "calibration_cpm_2": Field(20, ">H", key="CalibrationCPM_2", writable=True),
        "calibration_usv_2": Field(
            22, float_fmt, usv, key="Calibration_uSv_2", writable=True
        ),
        "idle_text_state": Field(
            26, "B", key="IdleTextState", description="Meaning unknown."
        ),
        "alarm_value_usv": Field(27, float_fmt, usv, key="AlarmValue_uSv", writable=True),
        "save_data_type": Field(
            32,
            "B",
            Enum(SaveMode),
            key="SaveDataType",
            writable=True,
            description="History data saving.",
        ),
        "max_cpm": Field(
            49,
            ">H",
            key="MaxCPM",
            description="Looks like the highest CPM the device has recorded. Read-only.",
        ),
        "battery_type": Field(
            56,
            "B",
            Enum(BatteryType),
            key="BatteryType",
            description="Read-only: the wrong setting could charge non-rechargeable batteries.",
        ),
        "baudrate": Field(
            57, "B", Mapped(baud_rates), key="Baudrate", description=_BAUDRATE_NOTE
        ),
        "threshold_cpm": Field(62, ">H", key="ThresholdCPM", writable=True),
        "threshold_mode": Field(
            64, "B", Enum(ThresholdMode), key="ThresholdMode", writable=True
        ),
        "threshold_usv": Field(65, float_fmt, usv, key="Threshold_uSv", writable=True),
    }


#: GMC-300, GMC-320 and GMC-SE series: 256 bytes, little-endian floats.
RFC1201 = ConfigSpec("RFC1201", 256, _rfc_fields("<f", BAUD_RATES_RFC1201))

#: GMC-500 and GMC-600 series: 512 bytes, big-endian floats.
RFC1801 = ConfigSpec("RFC1801", 512, _rfc_fields(">f", BAUD_RATES_RFC1801))

_usv = Float(min=0)

#: GMC-800: 512 bytes, a different layout (PyGMC's "spec404").
SPEC404 = ConfigSpec(
    "Spec404",
    512,
    {
        "power_on": Field(
            0,
            "B",
            InvertedBool(),
            key="Power",
            description="Stored inverted (0=ON, 1=OFF). The device answers while off. "
            "Read-only: use the power commands.",
        ),
        "save_mode": Field(32, "B", Enum(SaveMode), key="Save_Mode", writable=True),
        "power_saving_mode": Field(
            44, "B", Enum(PowerSavingMode), key="Power_Saving_Mode", writable=True
        ),
        "lcd_backlight_level": Field(
            53,
            "B",
            Int(0, 30),
            key="LCD_Backlight_Level",
            writable=True,
            description="0=dimmest (still on), 30=brightest.",
        ),
        "led": Field(
            60, "B", Bool(), key="LED", writable=True, description="LED count indicator."
        ),
        "fast_estimate_time": Field(
            69, "B", Enum(FastEstimateTime), key="Fast_Estimate_Time", writable=True
        ),
        "alarm_volume": Field(
            71, "B", Int(0, 15), key="Alarm_Volume", writable=True, description="0=off."
        ),
        "tube_voltage": Field(
            72,
            "B",
            key="Tube_Voltage",
            description="Tube voltage level (default 44). Read-only: affects the hardware.",
        ),
        "calibration_cpm_1": Field(73, ">I", key="Calibration_CPM_1", writable=True),
        "calibration_cpm_2": Field(77, ">I", key="Calibration_CPM_2", writable=True),
        "calibration_cpm_3": Field(81, ">I", key="Calibration_CPM_3", writable=True),
        "calibration_cpm_4": Field(85, ">I", key="Calibration_CPM_4", writable=True),
        "calibration_cpm_5": Field(89, ">I", key="Calibration_CPM_5", writable=True),
        "calibration_cpm_6": Field(93, ">I", key="Calibration_CPM_6", writable=True),
        "calibration_usv_1": Field(
            97, ">f", _usv, key="Calibration_USV_1", writable=True
        ),
        "calibration_usv_2": Field(
            101, ">f", _usv, key="Calibration_USV_2", writable=True
        ),
        "calibration_usv_3": Field(
            105, ">f", _usv, key="Calibration_USV_3", writable=True
        ),
        "calibration_usv_4": Field(
            109, ">f", _usv, key="Calibration_USV_4", writable=True
        ),
        "calibration_usv_5": Field(
            113, ">f", _usv, key="Calibration_USV_5", writable=True
        ),
        "calibration_usv_6": Field(
            117, ">f", _usv, key="Calibration_USV_6", writable=True
        ),
        "click_sound": Field(121, "B", Bool(), key="Click_Sound", writable=True),
        "speaker_volume": Field(
            122,
            "B",
            Int(0, 15),
            key="Speaker_Volume",
            writable=True,
            description="0=off.",
        ),
        "vibration": Field(123, "B", Bool(), key="Vibration", writable=True),
        "alarm_cpm": Field(
            125, ">I", key="Alarm_CPM", writable=True, description="Alarm threshold."
        ),
        "dark_mode": Field(
            129,
            "B",
            InvertedBool(),
            key="Theme",
            writable=True,
            description="Stored inverted: 0 means dark mode is on.",
        ),
    },
)

# Rules ###############################################################################

#: Searched in order by get_config_spec(); the first match wins. Put firmware-specific
#: rules above the family rule of their model.
RULES = (
    Rule(
        {
            "GMC-300",
            "GMC-300S",
            "GMC-300E+",
            "GMC-320",
            "GMC-320S",
            "GMC-320+",
            "GMC-320+V5",
            "GMC-SE",
        },
        RFC1201,
    ),
    Rule({"GMC-500", "GMC-500+", "GMC-600", "GMC-600+"}, RFC1801),
    Rule({"GMC-800"}, SPEC404),
)

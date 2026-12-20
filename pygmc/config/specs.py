"""
What the config bytes mean, and which spec each device uses.

GQ doesn't publish the config layout. This is a best effort interpretation from:
    https://www.gqelectronicsllc.com/forum/topic.asp?TOPIC_ID=4948
A firmware update may change the layout... and it's often not announced.

A spec maps a setting name to a ConfigEntry. The names are the same keys
device.get_config() has always returned.

struct types used below (see Python's struct module):
    B    1 byte unsigned int: 0 to 255
    >H   2 byte unsigned int, big-endian: 0 to 65,535
    >I   4 byte unsigned int, big-endian: 0 to 4,294,967,295
    >f   4 byte float, big-endian
    <f   4 byte float, little-endian (RFC1201 mixes byte orders... don't ask)
"""

import logging
import re
import struct

logger = logging.getLogger("pygmc.config")

ISSUES_URL = "https://github.com/Wikilicious/pygmc/issues"


class ConfigEntry:
    """One setting in the config bytes."""

    def __init__(
        self,
        index,
        type_,
        description="",
        value_to_meaning=None,
        min_value=None,
        max_value=None,
        writable=False,
    ):
        """
        Describe one setting in the config bytes.

        Parameters
        ----------
        index: int
            Position of the setting's first byte in the config.
        type_: str
            struct type of the value e.g. "B" or ">f". Sets the size in bytes.
        description: str, optional
            What the setting does... or why it's read-only.
        value_to_meaning: dict | None, optional
            What each stored value means e.g. {0: "OFF", 1: "ON"}
            When given, only these values can be set.
        min_value: int | float | None, optional
            Smallest value that can be set. None means only the type limits it.
        max_value: int | float | None, optional
            Largest value that can be set. None means only the type limits it.
        writable: bool, optional
            True when the setting is understood well enough to change it.
            Default False.
        """
        self.index = index
        self.type_ = type_
        self.size = struct.calcsize(type_)
        self.description = description
        self.value_to_meaning = value_to_meaning or {}
        self.min_value = min_value
        self.max_value = max_value
        self.writable = writable

    def __repr__(self):
        """Show where the entry is and what it holds."""
        return (
            f"ConfigEntry(index={self.index}, type_={self.type_!r}, "
            f"writable={self.writable})"
        )


class ConfigSpec:
    """The layout of a device's config bytes."""

    def __init__(self, name, size, entries):
        """
        Describe the layout of a device's config bytes.

        Parameters
        ----------
        name: str
            Name shown in messages e.g. "RFC1801"
        size: int
            Number of config bytes the device sends e.g. 256 or 512
        entries: dict
            {name: ConfigEntry} for every setting that is understood.
            Bytes no entry covers are kept as they are.

        Raises
        ------
        ValueError
            An entry doesn't fit in size, or two entries use the same byte...
            i.e. a typo in an index.
        """
        self.name = name
        self.size = size
        # In byte order... so a printed config reads like the device's memory
        self.entries = dict(sorted(entries.items(), key=lambda item: item[1].index))

        # Catch index typos now rather than as strange values later
        byte_owner = {}
        for entry_name, entry in self.entries.items():
            for i in range(entry.index, entry.index + entry.size):
                if i >= size:
                    raise ValueError(f"{name}: {entry_name} doesn't fit in {size} bytes")
                if i in byte_owner:
                    raise ValueError(
                        f"{name}: {entry_name} and {byte_owner[i]} both use byte {i}"
                    )
                byte_owner[i] = entry_name

    def __repr__(self):
        """Show the spec's name & size."""
        return f"ConfigSpec({self.name!r}, size={self.size}, entries={len(self.entries)})"


OFF_ON = {0: "OFF", 1: "ON"}

# GMC-300, GMC-320, GMC-SE (RFC1201) and GMC-500, GMC-600 (RFC1801) share most of
# their config... like DeviceRFC1201 & DeviceRFC1801 share BaseDevice._cfg_spec_map
_RFC_COMMON = {
    "Power": ConfigEntry(
        index=0,
        type_="B",
        description="Backwards: 0=ON, 1=OFF. Use power_on() & power_off()",
        value_to_meaning={0: "ON", 1: "OFF"},
    ),
    "Alarm": ConfigEntry(index=1, type_="B", value_to_meaning=OFF_ON, writable=True),
    "Speaker": ConfigEntry(index=2, type_="B", value_to_meaning=OFF_ON, writable=True),
    "CalibrationCPM_0": ConfigEntry(index=8, type_=">H", writable=True),
    "CalibrationCPM_1": ConfigEntry(index=14, type_=">H", writable=True),
    "CalibrationCPM_2": ConfigEntry(index=20, type_=">H", writable=True),
    "SaveDataType": ConfigEntry(
        index=32,
        type_="B",
        description="History data saved to the device's memory",
        value_to_meaning={0: "OFF", 1: "CPS", 2: "CPM", 3: "CPM hourly average"},
        writable=True,
    ),
    "MaxCPM": ConfigEntry(
        index=49,
        type_=">H",
        description="Looks like the highest CPM the device recorded",
    ),
    "BatteryType": ConfigEntry(
        index=56,
        type_="B",
        description="The wrong type could charge non-rechargeable batteries",
        value_to_meaning={0: "rechargeable", 1: "non-rechargeable"},
    ),
    "ThresholdCPM": ConfigEntry(
        index=62,
        type_=">H",
        description="Alarm threshold when ThresholdMode=CPM",
        writable=True,
    ),
    "ThresholdMode": ConfigEntry(
        index=64,
        type_="B",
        description="Unit of the alarm threshold",
        value_to_meaning={0: "CPM", 1: "µSv/h", 2: "mR/h"},
        writable=True,
    ),
}

# GMC-300, GMC-320, GMC-SE
RFC1201 = ConfigSpec(
    name="RFC1201",
    size=256,
    entries={
        **_RFC_COMMON,
        "Calibration_uSv_0": ConfigEntry(
            index=10, type_="<f", min_value=0, writable=True
        ),
        "Calibration_uSv_1": ConfigEntry(
            index=16, type_="<f", min_value=0, writable=True
        ),
        "Calibration_uSv_2": ConfigEntry(
            index=22, type_="<f", min_value=0, writable=True
        ),
        "IdleTextState": ConfigEntry(index=26, type_="B", description="Meaning unknown"),
        "AlarmValue_uSv": ConfigEntry(index=27, type_="<f", min_value=0, writable=True),
        "Baudrate": ConfigEntry(
            index=57,
            type_="B",
            description="Changing it drops the USB connection",
            # https://www.gqelectronicsllc.com/forum/topic.asp?TOPIC_ID=4948 reply#12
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
        ),
        "Threshold_uSv": ConfigEntry(
            index=65,
            type_="<f",
            description="Alarm threshold when ThresholdMode=µSv/h",
            min_value=0,
            writable=True,
        ),
    },
)

# GMC-500, GMC-600
RFC1801 = ConfigSpec(
    name="RFC1801",
    size=512,
    entries={
        **_RFC_COMMON,
        "Calibration_uSv_0": ConfigEntry(
            index=10, type_=">f", min_value=0, writable=True
        ),
        "Calibration_uSv_1": ConfigEntry(
            index=16, type_=">f", min_value=0, writable=True
        ),
        "Calibration_uSv_2": ConfigEntry(
            index=22, type_=">f", min_value=0, writable=True
        ),
        "IdleTextState": ConfigEntry(index=26, type_="B", description="Meaning unknown"),
        "AlarmValue_uSv": ConfigEntry(index=27, type_=">f", min_value=0, writable=True),
        "Baudrate": ConfigEntry(
            index=57,
            type_="B",
            description="Changing it drops the USB connection",
            # https://www.gqelectronicsllc.com/forum/topic.asp?TOPIC_ID=4948 reply#14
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
        ),
        "Threshold_uSv": ConfigEntry(
            index=65,
            type_=">f",
            description="Alarm threshold when ThresholdMode=µSv/h",
            min_value=0,
            writable=True,
        ),
    },
)

# GMC-800... completely different, like DeviceSpec404
SPEC404 = ConfigSpec(
    name="Spec404",
    size=512,
    entries={
        "Power": ConfigEntry(
            index=0,
            type_="B",
            description="Backwards: 0=ON, 1=OFF. Use power_on() & power_off()",
            value_to_meaning={0: "ON", 1: "OFF"},
        ),
        "Save_Mode": ConfigEntry(
            index=32,
            type_="B",
            description="History data saved to the device's memory",
            value_to_meaning={
                0: "OFF",
                1: "every second",
                2: "every minute",
                3: "every hour",
            },
            writable=True,
        ),
        "Power_Saving_Mode": ConfigEntry(
            index=44,
            type_="B",
            value_to_meaning={0: "dim", 1: "turn off", 2: "disabled"},
            writable=True,
        ),
        "LCD_Backlight_Level": ConfigEntry(
            index=53,
            type_="B",
            description="0=dimmest (still on), 30=brightest",
            min_value=0,
            max_value=30,
            writable=True,
        ),
        "LED": ConfigEntry(
            index=60,
            type_="B",
            description="LED counter indicator",
            value_to_meaning=OFF_ON,
            writable=True,
        ),
        "Fast_Estimate_Time": ConfigEntry(
            index=69,
            type_="B",
            value_to_meaning={
                3: "dynamic",
                5: "5 seconds",
                10: "10 seconds",
                20: "20 seconds",
                30: "30 seconds",
                60: "60 seconds",
            },
            writable=True,
        ),
        "Alarm_Volume": ConfigEntry(
            index=71,
            type_="B",
            description="0=OFF, 15=max",
            min_value=0,
            max_value=15,
            writable=True,
        ),
        "Tube_Voltage": ConfigEntry(
            index=72,
            type_="B",
            description="Tube voltage level (default 44). Changes the hardware",
        ),
        "Calibration_CPM_1": ConfigEntry(index=73, type_=">I", writable=True),
        "Calibration_CPM_2": ConfigEntry(index=77, type_=">I", writable=True),
        "Calibration_CPM_3": ConfigEntry(index=81, type_=">I", writable=True),
        "Calibration_CPM_4": ConfigEntry(index=85, type_=">I", writable=True),
        "Calibration_CPM_5": ConfigEntry(index=89, type_=">I", writable=True),
        "Calibration_CPM_6": ConfigEntry(index=93, type_=">I", writable=True),
        "Calibration_USV_1": ConfigEntry(
            index=97, type_=">f", min_value=0, writable=True
        ),
        "Calibration_USV_2": ConfigEntry(
            index=101, type_=">f", min_value=0, writable=True
        ),
        "Calibration_USV_3": ConfigEntry(
            index=105, type_=">f", min_value=0, writable=True
        ),
        "Calibration_USV_4": ConfigEntry(
            index=109, type_=">f", min_value=0, writable=True
        ),
        "Calibration_USV_5": ConfigEntry(
            index=113, type_=">f", min_value=0, writable=True
        ),
        "Calibration_USV_6": ConfigEntry(
            index=117, type_=">f", min_value=0, writable=True
        ),
        "Click_Sound": ConfigEntry(
            index=121,
            type_="B",
            description="Clicking sound for each count",
            value_to_meaning=OFF_ON,
            writable=True,
        ),
        "Speaker_Volume": ConfigEntry(
            index=122,
            type_="B",
            description="0=OFF, 15=max",
            min_value=0,
            max_value=15,
            writable=True,
        ),
        "Vibration": ConfigEntry(
            index=123, type_="B", value_to_meaning=OFF_ON, writable=True
        ),
        "Alarm_CPM": ConfigEntry(
            index=125, type_=">I", description="Alarm threshold", writable=True
        ),
        "Theme": ConfigEntry(
            index=129,
            type_="B",
            description="0 means dark mode is ON (ugh)",
            value_to_meaning={0: "dark mode ON", 1: "dark mode OFF"},
            writable=True,
        ),
    },
)


# Match device version to its config spec. Order matters. First match is used.
# Like device_match_list in pygmc/devices/auto_get_device.py, plus a revision range:
#   min_revision & max_revision are inclusive, None means no limit.
#
# A firmware revision with a different layout gets its own entry ABOVE its series.
# e.g. if the GMC-500+ moved settings in revision 2.40:
#     {
#         "match_regex": r"GMC-500\+",
#         "min_revision": 2.40,
#         "max_revision": None,
#         "config_spec": RFC1801_RE240,  # a ConfigSpec with the new layout
#         "version_example": "GMC-500+Re 2.40",
#     },
# Odd revisions can be picked out by the regex alone e.g. r"GMC-500\+Re 2\.(22|24)"
config_match_list = [
    {
        # GMC-300, GMC-300S, GMC-300E+
        "match_regex": r"GMC-300",
        "min_revision": None,
        "max_revision": None,
        "config_spec": RFC1201,
        "version_example": "GMC-300SRe 1.14",
    },
    {
        # GMC-320, GMC-320S, GMC-320+, GMC-320+V5
        "match_regex": r"GMC-320",
        "min_revision": None,
        "max_revision": None,
        "config_spec": RFC1201,
        "version_example": "GMC-320Re 4.26",
    },
    {
        "match_regex": r"GMC-SE",
        "min_revision": None,
        "max_revision": None,
        "config_spec": RFC1201,
        "version_example": "GMC-SE Re 1.05",
    },
    {
        # GMC-500, GMC-500+
        "match_regex": r"GMC-500",
        "min_revision": None,
        "max_revision": None,
        "config_spec": RFC1801,
        "version_example": "GMC-500+Re 2.22",
    },
    {
        # GMC-600, GMC-600+
        "match_regex": r"GMC-600",
        "min_revision": None,
        "max_revision": None,
        "config_spec": RFC1801,
        "version_example": "GMC-600+Re 2.52",
    },
    {
        "match_regex": r"GMC-800",
        "min_revision": None,
        "max_revision": None,
        "config_spec": SPEC404,
        "version_example": "GMC-800Re1.08",
    },
]

# Device versions where writing the config was tested on a real device: write it, read
# it back, compare. Config.check_before_write() needs force=True for every other one.
write_tested_versions = [
    # "GMC-500+Re 2.22",
]


def get_revision(version: str):
    """
    Get the firmware revision from a device version as a number.

    e.g. "GMC-500+Re 2.22" -> 2.22
    GQ revisions have two decimals (2.10, 2.22, 3.00) so they compare as numbers.

    Parameters
    ----------
    version: str
        Device version from device.get_version()

    Returns
    -------
    float | None
        None if the version has no revision.
    """
    m = re.search(r"Re ?(\d+\.\d+)", version)
    if m:
        return float(m.group(1))
    return None


def get_config_spec(version: str):
    """
    Get the config spec for a device version.

    Parameters
    ----------
    version: str
        Device version from device.get_version() e.g. "GMC-500+Re 2.22"

    Returns
    -------
    ConfigSpec | None
        None if no spec matches.
    """
    revision = get_revision(version)

    for match in config_match_list:
        if not re.match(match["match_regex"], version):
            continue

        # A revision range needs a revision to check
        min_revision = match["min_revision"]
        if min_revision is not None and (revision is None or revision < min_revision):
            continue
        max_revision = match["max_revision"]
        if max_revision is not None and (revision is None or revision > max_revision):
            continue

        spec = match["config_spec"]
        logger.debug(f"version={version} uses config spec={spec.name}")
        return spec

    logger.warning(f"No config spec for version={version}")
    logger.warning(f"Please open an issue {ISSUES_URL}")
    return None

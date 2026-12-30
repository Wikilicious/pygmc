"""Inventory shared by --list, the filters and the run log."""

from dataclasses import dataclass
from functools import partial
from typing import Callable

from . import calibration, device, fuzz, human, settings, write

DURATIONS = ("quick", "minute", "hour", "day")


@dataclass(frozen=True)
class Case:
    """One independent check with an explicit basis, risk and duration tier."""

    name: str
    basis: str
    run: Callable
    description: str
    duration: str = "quick"
    risk: str = "safe"
    category: str = "read-only"

    @property
    def group(self):
        """Group checks by the prefix of their stable ID."""
        return self.name.split(".")[0]


CASES = (
    Case("device.version", "expected", device.version, "Exact GETVER repeatability"),
    Case(
        "device.serial",
        "expected",
        device.serial_number,
        "Stable 7-byte serial, redacted",
    ),
    *(
        Case("device." + name, basis, partial(device.reading, name=name), description)
        for name, basis, description in (
            ("cpm", "expected", "CPM width and big-endian decoding"),
            ("cps", "expected", "CPS width and big-endian decoding"),
            ("max_cps", "expected", "Maximum CPS reply"),
            ("cpmh", "expected", "500+ high tube CPM"),
            ("cpml", "expected", "500+ low tube CPM"),
            ("datetime", "expected", "Valid calendar and AA terminator"),
            ("voltage", "expected", "Battery voltage encoding"),
            ("gyro", "assumed", "Signed axes and AA terminator"),
            ("temp", "assumed", "Temperature encoding and AA terminator"),
        )
    ),
    Case(
        "device.revision",
        "inferred",
        device.revision_width,
        "500+ count widths around Re 1.18",
    ),
    Case(
        "config.layout", "inferred", settings.layout, "Automatic layout and GETCFG length"
    ),
    Case(
        "config.fields",
        "inferred",
        settings.fields,
        "Every descriptor, code, range and redaction",
    ),
    Case(
        "config.calibration",
        "assumed",
        calibration.curves,
        "Calibration validity and paired CPM and dose ordering",
    ),
    Case(
        "config.conversion",
        "assumed",
        calibration.conversion,
        "Compare get_usv_h with each stored three-point calibration pair",
    ),
    Case(
        "config.legacy", "assumed", settings.legacy, "Device and ConfigManager agreement"
    ),
    Case(
        "config.baudrate",
        "inferred",
        settings.baudrate,
        "Byte 57 against actual USB speed",
    ),
    Case(
        "config.stability",
        "assumed",
        settings.stability,
        "Repeat GETCFG and report changed offsets",
    ),
    Case(
        "config-edit.roundtrip",
        "expected",
        settings.roundtrip,
        "Local edits, byte isolation and reset",
        category="local",
    ),
    Case(
        "config-edit.guards",
        "expected",
        settings.guards,
        "Rejected local edits leave the configuration unchanged",
        category="local",
    ),
    Case(
        "fuzz.config",
        "expected",
        fuzz.config,
        "Mutate copies of a real GETCFG locally",
        category="local",
    ),
    Case(
        "fuzz.commands",
        "assumed",
        fuzz.commands,
        "Randomized read order and pauses",
        "minute",
    ),
    Case(
        "fuzz.history",
        "assumed",
        fuzz.history,
        "Bounded SPIR page and flash edges",
        "minute",
    ),
    Case(
        "device.heartbeat",
        "expected",
        device.heartbeat,
        "Start, sample and stop heartbeat",
        risk="risky",
        category="write",
    ),
    Case(
        "config-edit.speaker",
        "inferred",
        write.speaker,
        "RFC1801 speaker toggle, GETCFG readback and restoration",
        risk="risky",
        category="write",
    ),
    Case(
        "human.led",
        "inferred",
        partial(human.menu, name="led"),
        "Compare the count LED menu setting with GETCFG",
        category="human",
    ),
    Case(
        "human.speaker",
        "inferred",
        partial(human.menu, name="speaker"),
        "Compare the speaker menu setting with GETCFG",
        category="human",
    ),
    Case(
        "human.backlight",
        "assumed",
        human.backlight,
        "Observe the backlight before and after its configured timeout",
        duration="minute",
        category="human",
    ),
    Case(
        "config-edit.led",
        "inferred",
        settings.led,
        "Operator changes and restores the LED",
        duration="minute",
        risk="risky",
        category="human",
    ),
    *(
        Case(
            "soak." + tier,
            "assumed",
            partial(device.soak, seconds=seconds, interval=interval),
            f"Identity, CPM and config stability every {interval}s for {seconds}s",
            tier,
        )
        for tier, seconds, interval in (
            ("minute", 60, 5),
            ("hour", 3600, 30),
            ("day", 86400, 300),
        )
    ),
)

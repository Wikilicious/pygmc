"""Compare independent menu or display observations with the selected layout."""

import time

from pygmc.config import ConfigEntryBool

from .link import UnsupportedError


def _observe(meter, label):
    """Store a fixed choice only. Never echo unrecognized input to the log."""
    while True:
        try:
            answer = input(f"\n{label} [on/off/skip] ").strip().lower()
        except EOFError:
            answer = "skip"
        if answer in ("on", "off", "skip", ""):
            break
        print("Enter on, off or skip.")
    meter.report.event("observation", question=label, answer=answer or "skip")
    if answer in ("", "skip"):
        raise UnsupportedError("No operator observation.")
    return answer == "on"


def menu(meter, name):
    """Ask for the visible setting before showing PyGMC's interpretation."""
    cfg = meter.config()
    entry = getattr(cfg.entries, name, None)
    if (
        entry is None
        or not isinstance(entry.definition, ConfigEntryBool)
        or entry.value is None
    ):
        raise UnsupportedError(f"No recognized {name} setting.")
    label = {"led": "count LED", "speaker": "speaker"}[name]
    observed = _observe(meter, f"Without changing it, what is the {label} menu setting?")
    meter.expect(f"{name} menu matches GETCFG", entry.value, observed, offset=entry.index)


def backlight(meter):
    """Check the timed backlight hypothesis using two visual observations."""
    cfg = meter.config()
    field = getattr(cfg.entries, "backlight_timeout_seconds", None)
    if field is None or not 1 <= field.value <= 60:
        raise UnsupportedError("No backlight timeout in the testable 1–60 second range.")
    print("\nUse an existing timed backlight setting. Skip if always on, off or unsure.")
    lit = _observe(
        meter, "Wake the display without changing settings. Is the backlight on?"
    )
    meter.expect("Backlight lit after wake", True, lit)
    delay = field.value + 2
    print(f"Leave the controls untouched for {delay} seconds.", flush=True)
    if not meter.args.simulate:
        time.sleep(delay)
    lit = _observe(meter, "Is the backlight still on?")
    meter.expect(
        "Backlight off after configured timeout plus 2s",
        False,
        lit,
        offset=field.index,
        wait_seconds=delay,
    )

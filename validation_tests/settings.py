"""Capture real GETCFG images and exercise their selected descriptors in memory."""

import calendar
import math
import struct

from pygmc.config import (
    ConfigEntryDateTime,
    ConfigEntryEnum,
    ConfigEntryRange,
    ConfigEntryText,
    ConfigManager,
    ConfigS1,
    ConfigS2,
)

from .link import StopRunError, UnsupportedError

# A counter can keep saving history and updating maxima while connected.
VOLATILE = {
    "data_save_address",
    "data_read_address",
    "max_cpm",
    "datetime",
}


def differences(before, after):
    """Report offsets, including unassigned bytes. Never log the bytes themselves."""
    volatile = set()
    for name in VOLATILE.intersection(dir(before.entries)):
        entry = getattr(before.entries, name)
        volatile.update(range(entry.index, entry.index + entry.size))
    diff = {"volatile": [], "other": []}
    for i, (a, b) in enumerate(zip(before.get_bytes(), after.get_bytes())):
        if a != b:
            diff["volatile" if i in volatile else "other"].append(i)
    return diff


def layout(meter):
    """Check the resolver and layout size with an independent GETCFG read."""
    spec = meter.auto_spec or meter.spec
    meter.link.get_exact(b"<GETCFG>>", size=spec.size if spec else 512)
    meter.expect("GETVER resolves a layout", True, meter.auto_spec is not None)
    meter.expect(
        "GETCFG matches resolved layout",
        meter.auto_spec.size,
        len(meter.link.reply),
        inferred_layout=meter.auto_spec.layout_id,
    )


def _calendar_check(raw, year_offset):
    """Identify all invalid components without publishing a saved timestamp."""
    if raw in (bytes(6), b"\xff" * 6):
        return "empty", []
    year, month, day, hour, minute, second = raw
    bad = []
    last = 31
    if 1 <= month <= 12:
        last = calendar.monthrange(year_offset + year, month)[1]
    else:
        bad.append("month")
    if not 1 <= day <= last:
        bad.append("day")
    if hour > 23:
        bad.append("hour")
    if minute > 59:
        bad.append("minute")
    if second > 59:
        bad.append("second")
    return ("invalid" if bad else "valid"), bad


def _timestamp(meter, cfg):
    """Check documented locations and flag only the tentative S2 interpretation."""
    if not isinstance(getattr(cfg.entries, "datetime", None), ConfigEntryDateTime):
        return False
    # GMC-300S Re 1.03 has a history timestamp at 70. The Re 1.14 dump
    # suggests two more settings there. Compare both hypotheses on one image.
    layouts = (cfg.spec,)
    automatic = cfg.spec is meter.auto_spec
    if automatic and cfg.spec in (ConfigS1, ConfigS2):
        layouts = (ConfigS1, ConfigS2)
    selected_state = None
    for spec in layouts:
        field = spec.datetime
        raw = field._read_raw(cfg.original_config_bytes)
        state, bad = _calendar_check(raw, field.year_offset)
        meter.report.event(
            "history_timestamp",
            layout=spec.layout_id,
            selected=spec is cfg.spec,
            offset=field.index,
            state=state,
            invalid_components=bad,
        )
        if spec is cfg.spec:
            selected_state = state
    return (
        automatic
        and cfg.spec is ConfigS2
        and cfg.spec.datetime.index == 72
        and selected_state == "invalid"
    )


def fields(meter):
    """Visit all descriptors, locating invalid codes without printing validate() text."""
    cfg = meter.config()
    tentative_invalid = _timestamp(meter, cfg)
    problems = cfg.validate()
    reported = len(problems)
    invalid = []
    for name in dir(cfg.entries):
        entry = getattr(cfg.entries, name)
        tentative = False
        try:
            if entry._private:
                ok = (
                    entry.value == str(entry) == repr(entry) == ""
                    and not hasattr(entry, "raw_value")
                    and not entry.writable
                )
            else:
                entry._check_raw_value(entry.raw_value)
                # A valid empty timestamp has no decoded value.
                ok = entry.value is not None or isinstance(entry, ConfigEntryDateTime)
        except (ValueError, TypeError, AttributeError) as exc:
            ok = False
            # Keep the actual decoder verdict. Only the matching manager issue
            # is explained by this hypothesis. Never print the exception text.
            if (
                name == "datetime"
                and tentative_invalid
                and isinstance(exc, ValueError)
                and str(exc) in problems
            ):
                problems.remove(str(exc))
                tentative = True
                meter.report.warn(
                    "tentative_history_timestamp",
                    "The tentative S2 history timestamp at offset 72 is invalid.",
                    "ConfigS2.datetime",
                )
        if not ok and not tentative:
            invalid.append(name)
        # A guessed layout can put a credential where we expect a number.
        # Publish field definitions and verdicts only.
        meter.report.event(
            "field",
            name=name,
            offset=entry.index,
            size=entry.size,
            encoding=entry.type_,
            writable=entry.writable,
            ok=ok,
        )
    meter.expect("Other invalid fields", [], invalid, manager_problems=reported)
    meter.expect("Unexplained ConfigManager.validate issues", 0, len(problems))


def legacy(meter):
    """Cross-check shared raw settings from Device.get_config and ConfigManager."""
    if not meter.spec:
        raise UnsupportedError("No selected layout.")
    old = meter.device.get_config()
    raw = meter.link.reply
    meter.expect("Device.get_config size", meter.spec.size, len(raw))
    cfg = ConfigManager(raw, meter.version, spec=meter.spec)
    names = {
        "Power": "power",
        "Alarm": "alarm",
        "Speaker": "speaker",
        "SaveDataType": "save_data_type",
        "Save_Mode": "save_data_type",
        "Baudrate": "baudrate",
        "BatteryType": "battery_type",
        "ThresholdMode": "threshold_mode",
        "ThresholdCPM": "threshold_cpm",
        "AlarmValue_uSv": "alarm_dose_rate",
        "Threshold_uSv": "threshold_dose_rate",
        "LED": "led",
        "LCD_Backlight_Level": "lcd_backlight_level",
        "Fast_Estimate_Time": "fast_estimate_time",
    }
    for i in range(6):
        names[f"CalibrationCPM_{i}"] = f"calibration_cpm_{i + 1}"
        names[f"Calibration_uSv_{i}"] = f"calibration_dose_rate_{i + 1}"
        names[f"Calibration_CPM_{i + 1}"] = f"calibration_cpm_{i + 1}"
    compared, conflicts = [], []
    for key, name in names.items():
        if key in old and hasattr(cfg.entries, name):
            entry = getattr(cfg.entries, name)
            # W6 moved calibration. Identical zeros wouldn't prove agreement.
            index = meter.device._cfg_spec_map[key]["index"]
            if entry.index != index or entry.raw_value != old[key]:
                conflicts.append(
                    dict(name=name, device_index=index, spec_index=entry.index)
                )
            compared.append(name)
    meter.expect("Shared settings", True, bool(compared))
    meter.expect(
        "Device and ConfigManager disagreements", [], conflicts, compared=compared
    )


def baudrate(meter):
    """Use the working USB connection as evidence for byte 57's code table."""
    cfg = meter.config()
    if not hasattr(cfg.entries, "baudrate"):
        raise UnsupportedError("No baudrate field in this layout.")
    meter.expect(
        "Configured baud rate", meter.stream.baudrate, cfg.entries.baudrate.value
    )


def stability(meter):
    """Compare back-to-back captures independently of successful decoding."""
    changes = differences(meter.config(), meter.config())
    meter.expect(
        "Stable config offsets", [], changes["other"], volatile=changes["volatile"]
    )


def _alternative(entry):
    if isinstance(entry, ConfigEntryEnum):
        return next(
            (k, v) for k, v in entry.value_to_meaning.items() if k != entry.raw_value
        )
    if isinstance(entry, ConfigEntryText):
        value = "X" if entry.value != "X" else "Y"
        return value.encode(entry.encoding), value
    minimum = getattr(entry, "min_value", None) or 0
    number = minimum if minimum != entry.raw_value else minimum + 1
    return number, number


def roundtrip(meter):
    """Change each writable setting on a working copy, through both setters."""
    cfg = meter.config()
    tested = []
    for name in dir(cfg.entries):
        entry = getattr(cfg.entries, name)
        if not entry.writable:
            continue
        raw, value = _alternative(entry)
        expected = bytearray(cfg.original_config_bytes)
        struct.pack_into(entry.type_, expected, entry.index, raw)
        for attr, replacement in (("raw_value", raw), ("value", value)):
            setattr(entry, attr, replacement)
            changes = cfg.get_changes()
            ok = (
                cfg.has_changes()
                and cfg.get_bytes() == expected
                and list(changes) == [name]
                and changes[name][1] == value
                and entry.value == value
            )
            meter.expect(name + "." + attr, True, ok, offset=entry.index)
            cfg.reset()
            meter.expect(
                name + " reset",
                True,
                not cfg.has_changes()
                and not cfg.get_changes()
                and cfg.get_bytes() == cfg.original_config_bytes,
            )
        tested.append(name)
    meter.expect("Exercised writable fields", True, bool(tested), fields=tested)


def guards(meter):
    """Check rejected edits are atomic, including private fields and version mismatch."""
    cfg = meter.config()
    failures = []
    attempts = 0
    for name in dir(cfg.entries):
        entry = getattr(cfg.entries, name)
        raw = [None]
        decoded = [None]
        if not entry.writable:
            decoded.append(entry.value)
            if not entry._private:
                raw.append(entry.raw_value)
        elif isinstance(entry, ConfigEntryEnum):
            raw.extend([-1, max(entry.value_to_meaning) + 1])
        elif isinstance(entry, ConfigEntryRange):
            raw.extend([math.nan, math.inf])
            if entry.min_value is not None:
                raw.append(entry.min_value - 1)
            if entry.max_value is not None:
                raw.append(entry.max_value + 1)
        elif isinstance(entry, ConfigEntryText):
            raw.append(b"x" * (entry.size + 1))
            decoded.append("bad\0text")
        else:
            raw.append(1 << (8 * entry.size))
        for attr, candidates in (("raw_value", raw), ("value", decoded)):
            for i, candidate in enumerate(candidates):
                attempts += 1
                try:
                    setattr(entry, attr, candidate)
                except (ValueError, TypeError, AttributeError):
                    if not cfg.has_changes():
                        continue
                failures.append(f"{name}.{attr}[{i}]")
                cfg.reset()
    try:
        cfg.check_before_write(cfg.version + "-different", force=True)
    except ValueError:
        pass
    else:
        failures.append("version mismatch")
    meter.expect("Edit guard failures", [], failures, attempts=attempts)


def led(meter):
    """Guided physical edit. Always request restoration, even on interrupted reads."""
    from .device import version

    if meter.spec is None or meter.spec is not meter.auto_spec:
        raise UnsupportedError("Guided check requires the automatically selected layout.")
    version(meter)
    before = meter.config()
    entry = before.entries.led
    if type(entry.value) is not bool:
        raise UnsupportedError("The LED setting has an unknown code.")
    initial = "ON" if entry.value else "OFF"
    target = "OFF" if entry.value else "ON"
    if not meter.args.simulate:
        answer = input(
            f"Verify the meter's count LED setting is {initial}. "
            "Type YES to proceed, or Enter to skip. "
        )
        if answer != "YES":
            raise UnsupportedError("Operator declined the LED check.")
    meter.report.event("restore_required", setting="led", original=initial)
    restored = False
    try:
        if meter.args.simulate:
            meter.stream.toggle_led()
        else:
            input(f"Set ONLY the count LED to {target}, save, then press Enter. ")
        after = meter.config()
        diff = differences(before, after)
        meter.expect(
            "LED changed offsets", [entry.index], diff["other"], volatile=diff["volatile"]
        )
        meter.expect("LED toggled", not entry.value, after.entries.led.value)
    finally:
        try:
            if meter.args.simulate:
                meter.stream.toggle_led()
            else:
                input(f"Restore the count LED to {initial}, save, then press Enter. ")
            version(meter)
            final = meter.config()
            diff = differences(before, final)
            restored = final.entries.led.value == entry.value and not diff["other"]
            meter.report.event("restoration", setting="led", verified=restored, **diff)
        except (EOFError, KeyboardInterrupt):
            raise
        except Exception as exc:
            raise StopRunError(
                "Cannot confirm the LED was restored. Inspect the meter."
            ) from exc
        finally:
            if not restored:
                print(
                    f"WARNING: Restoration unverified. Check LED={initial} on the meter."
                )
        if not restored:
            raise StopRunError(
                "Unrestored changes after the LED test. Inspect the meter."
            )

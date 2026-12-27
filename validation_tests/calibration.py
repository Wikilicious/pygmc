"""Compare stored calibration pairs and PyGMC's interpolation without exporting values."""

import math

from pygmc.config import ConfigManager

from .link import UnsupportedError


def _axis(meter, cfg, axis, points):
    """Report one-based slot numbers, never the contents of a slot."""
    entries = [getattr(cfg.entries, f"calibration_{axis}_{i}") for i in points]
    values = {i: entry.value for i, entry in zip(points, entries)}
    nonfinite = [i for i, v in values.items() if not math.isfinite(v)]
    negative = [i for i, v in values.items() if v < 0]
    duplicates = [
        i for i in points if any(values[i] == values[j] for j in points if j < i)
    ]
    order = None if nonfinite else sorted(points, key=values.get)
    meter.report.event(
        "calibration_axis",
        axis=axis,
        points=points,
        offsets=[e.index for e in entries],
        encoding=[e.type_ for e in entries],
        ascending_order=order,
        duplicate_points=duplicates,
        negative_points=negative,
        nonfinite_points=nonfinite,
    )
    if nonfinite or negative or duplicates:
        return None
    return order


def curves(meter):
    """Check each pair as stored. A shared permutation preserves the pairing."""
    cfg = meter.config()
    count = 6 if hasattr(cfg.entries, "calibration_cpm_6") else 3
    # A W6 500+ has two curves. Never compare across the tube boundary.
    model = meter.version.partition("Re")[0].replace("-", "").replace(" ", "")
    width = 3 if model == "GMC500+" else count
    invalid = []
    for start in range(1, count + 1, width):
        points = list(range(start, start + width))
        cpm = _axis(meter, cfg, "cpm", points)
        dose = _axis(meter, cfg, "dose_rate", points)
        if cpm is None or dose is None or cpm != dose:
            invalid.append(points)
        elif cpm != points:
            # See BaseDevice._set_usv_calibration and the GMC-300S Re 1.14
            # capture. Slot order and order by CPM need not be the same.
            meter.report.warn(
                "calibration_slot_order",
                f"CPM and dose rate both increase in slot order {cpm}.",
                "BaseDevice._set_usv_calibration",
            )
    meter.expect("Curves with invalid or inconsistent pairs", [], invalid)


def conversion(meter):
    """Check get_usv_h at each stored point using the very same GETCFG response."""
    if not meter.spec or meter.spec is not meter.auto_spec:
        raise UnsupportedError("Requires the automatically selected layout.")
    if hasattr(meter.spec, "calibration_cpm_6"):
        raise UnsupportedError(
            "The three-point conversion check excludes six-point layouts."
        )
    # Isolate the client's lazy calibration cache from all other checks.
    device = type(meter.device)(port=None, connection=meter.link)
    legacy = device.get_config()
    raw = meter.link.reply
    meter.expect("Device.get_config size", meter.spec.size, len(raw))
    cfg = ConfigManager(raw, meter.version, spec=meter.spec)
    pairs = []
    for i in range(3):
        cpm = getattr(cfg.entries, f"calibration_cpm_{i + 1}")
        dose = getattr(cfg.entries, f"calibration_dose_rate_{i + 1}")
        if not math.isfinite(dose.value) or dose.value < 0:
            raise UnsupportedError("Invalid calibration input. See config.calibration.")
        if (legacy.get(f"CalibrationCPM_{i}"), legacy.get(f"Calibration_uSv_{i}")) != (
            cpm.value,
            dose.value,
        ):
            raise UnsupportedError("Calibration decoders disagree. See config.legacy.")
        pairs.append((cpm.value, dose.value))

    mismatches = []
    for i, (cpm, dose) in enumerate(pairs, 1):
        try:
            calculated = device.get_usv_h(cpm=cpm)
        except ArithmeticError as exc:
            # e.g. the current slope calculation divides by zero for repeated CPM.
            mismatches.append({"point": i, "issue": type(exc).__name__})
            continue
        if not math.isclose(calculated, dose, rel_tol=1e-6, abs_tol=1e-8):
            mismatches.append({"point": i, "issue": "different_dose_rate"})
    meter.expect(
        "get_usv_h mismatches at stored points", [], mismatches, points_checked=len(pairs)
    )

"""Reproducible boundary cases for the read protocol and local decoders."""

import math
import random
import time

from pygmc.config import ConfigManager

from . import device
from .link import MismatchError


def commands(meter):
    """Vary order, repeated reads and inter-command pauses on the USB connection."""
    rng = random.Random(meter.args.seed)  # noqa: S311
    choices = ["version", "cpm", "datetime", "voltage", "cps", "gyro", "temp"]
    choices = [name for name in choices if device.available(meter, name)]
    if meter.spec:
        choices.append("config")
    failures = 0
    for i in range(meter.args.iterations):
        name = rng.choice(choices)
        delay = rng.choice([0, 5, 25, 100, 250])
        meter.report.event("trial", iteration=i, getter=name, pause_ms=delay)
        if not meter.args.simulate:
            time.sleep(delay / 1000)
        try:
            if name == "version":
                device.version(meter)
            elif name == "config":
                meter.config()
            else:
                device.reading(meter, name)
        except MismatchError as exc:
            meter.report.event("trial_failure", iteration=i, reason=str(exc))
            failures += 1
    meter.expect("Failed command trials", 0, failures)


def history(meter):
    """Exercise valid short SPIR reads near page edges and both ends of flash."""
    rng = random.Random(meter.args.seed)  # noqa: S311
    limit = meter.link.flash_size
    page = meter.device._flash_memory_page_size_bytes
    for i in range(meter.args.iterations):
        length = rng.choice([1, 2, 3, 15, 16, 31, 32, 63, 64])
        start = [
            0,
            limit - length,
            page - 1,
            page,
            page + 1,
            rng.randrange(limit - length + 1),
        ][i % 6]
        meter.report.event("trial", iteration=i, start=start, length=length)
        try:
            data = meter.device._read_history_position(start, length)
            meter.expect("Pending bytes after SPIR reset", 0, meter.stream.in_waiting)
        finally:
            # A short read or a failed reset must not contaminate the next check.
            if meter.stream.in_waiting:
                meter.link.reset_buffers()
        meter.expect("SPIR returned to caller", length, len(data))
        # See BaseDevice._read_history_position and GQ forum topic 4445.
        meter.expect(
            "SPIR wire length",
            True,
            meter.link.received_bytes in (length, length + 1),
            extra=meter.link.received_bytes - length,
        )
    # get_version() resets the buffers first. Check alignment without that reset.
    reply = meter.link.get_at_least(
        b"<GETVER>>", 7, max(0.05, 240 / meter.stream.baudrate)
    )
    meter.expect(
        "GETVER after SPIR", True, meter.version.encode() == reply == meter.link.reply
    )


def config(meter):
    """Feed truncated, oversized, flipped and erased images only to ConfigManager."""
    rng = random.Random(meter.args.seed)  # noqa: S311
    cfg = meter.config()
    original = cfg.original_config_bytes
    baseline = cfg.to_dict()
    edges = sorted(
        {
            pos
            for field in cfg.spec.definitions.values()
            for pos in (field.index, field.index + field.size - 1)
        }
    )
    # Pair zero/erased probes at the same offset. At least one will change it,
    # and the logged choice of mutation never depends on the contents.
    boundary = edges[0]
    for i in range(meter.args.iterations):
        buf = bytearray(original)
        mode = ("short", "long", "bit", "zero", "erased", "random")[i % 6]
        offset = rng.choice(edges)
        if mode == "short":
            offset = rng.choice([0, offset, len(buf) - 1])
            del buf[offset:]
        elif mode == "long":
            offset = len(buf)
            buf.extend(bytes(rng.choice([1, 2, 64])))
        elif mode == "bit":
            buf[offset] ^= 1 << rng.randrange(8)
        elif mode == "random":
            offset = rng.randrange(len(buf))
            buf[offset] ^= rng.randint(1, 255)
        elif mode == "zero":
            boundary = offset
            buf[offset] = 0
        else:
            offset = boundary
            buf[offset] = 255
        meter.report.event(
            "trial", iteration=i, mutation=mode, offset=offset, size=len(buf)
        )
        if len(buf) != cfg.spec.size:
            try:
                ConfigManager(buf, cfg.version, cfg.spec)
            except ValueError:
                continue
            raise MismatchError("Wrong-sized image accepted.")
        mutated = ConfigManager(buf, cfg.version, cfg.spec)
        decoded = mutated.to_dict()
        problems = mutated.validate()
        # Compare fields by storage range. NaNs need special handling since NaN != NaN.
        changed = [
            name
            for name, field in cfg.spec.definitions.items()
            if not field.index <= offset < field.index + field.size
            and decoded[name] != baseline[name]
            and not (isinstance(baseline[name], float) and math.isnan(baseline[name]))
        ]
        meter.expect("Changes outside mutated field", [], changed)
        meter.expect(
            "Read-only decode",
            True,
            mutated.get_bytes() == bytes(buf)
            and not mutated.has_changes()
            and len(decoded) == len(cfg.spec.definitions),
            validation_problems=len(problems),
        )
    meter.expect("Original preserved", True, cfg.get_bytes() == original)

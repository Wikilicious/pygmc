"""Compare PyGMC's public getters with the exact same wire samples."""

import re
import struct
import time
from datetime import datetime

from pygmc import GMC500Plus
from pygmc.devices.device_rfc1201 import DeviceRFC1201

from .link import MismatchError, StopRunError, UnsupportedError


def version(meter):
    """A fresh get_version() should match the opening GETVER byte for byte."""
    reply = meter.device.get_version()
    meter.expect("GETVER unchanged", True, reply == meter.version)
    meter.expect("GETVER complete", True, reply.encode() == meter.link.reply)


def serial_number(meter):
    """Compare two seven-byte serials without storing the identifier."""
    previous = None
    for _ in range(2):
        value = meter.device.get_serial()
        meter.expect("GETSERIAL width", 7, len(meter.link.reply))
        meter.expect("GETSERIAL hex", True, value == meter.link.reply.hex())
        if previous is not None:
            meter.expect("Stable serial", True, previous == value)
        previous = value


# See GQ-RFC1201.txt and GQ-RFC1801.txt in pygmc/documentation.
# Each decoder is independent of the Device's implementation.
def _decode(name, raw):
    if name == "datetime":
        return datetime(2000 + raw[0], *raw[1:6]).isoformat()
    if name == "gyro":
        return struct.unpack(">hhh", raw[:6])
    if name == "temp":
        return (-1 if raw[2] else 1) * float(f"{raw[0]}.{raw[1]}")
    if name == "voltage":
        if len(raw) == 1:
            return raw[0] / 10
        return float(raw.rstrip(b"\x00Vv "))
    return int.from_bytes(raw, "big")


def available(meter, name):
    """Avoid asking single-tube models for dual-tube counts."""
    if name in ("cpmh", "cpml") and not isinstance(meter.device, GMC500Plus):
        return False
    return hasattr(meter.device, "get_" + name)


def reading(meter, name):
    """Check response length, framing and decoded value against the client."""
    if not available(meter, name):
        raise UnsupportedError(f"No applicable get_{name} on this model.")
    legacy = isinstance(meter.device, DeviceRFC1201)
    size = {"datetime": 7, "gyro": 7, "temp": 4, "voltage": 1 if legacy else 5}.get(
        name, 2 if legacy else 4
    )
    try:
        result = getattr(meter.device, "get_" + name)()
    except (ValueError, IndexError, struct.error) as exc:
        meter.expect(name + " byte count", size, len(meter.link.reply))
        raise MismatchError(f"PyGMC could not parse {name}") from exc
    raw = meter.link.reply
    meter.expect(name + " byte count", size, len(raw))
    if name in ("datetime", "gyro", "temp"):
        meter.expect(name + " terminator", 0xAA, raw[-1])
    if name == "datetime":
        result = result.isoformat()
    try:
        decoded = _decode(name, raw)
    except (ValueError, struct.error) as exc:
        raise MismatchError(f"Invalid {name} encoding") from exc
    meter.expect(name + " decoded from wire", decoded, result)
    return result


def revision_width(meter):
    """Probe the reported 500+ 1.18 change independently of RFC1801's parser."""
    match = re.fullmatch(
        r"GMC-500\+\s*Re\s*(\d+)\.(\d+)[a-zA-Z]*", meter.version.strip(" \r\n\x00")
    )
    if not match:
        raise UnsupportedError("Only applies to GMC-500+ revisions.")
    size = 2 if tuple(map(int, match.groups())) < (1, 18) else 4
    for cmd in (b"<GETCPM>>", b"<GETCPS>>"):
        meter.link.get_exact(cmd, size=size)
        meter.expect(cmd.decode() + " revision width", size, len(meter.link.reply))


def heartbeat(meter):
    """Check the public streaming generator and verify that traffic stops."""
    if not meter.auto_spec:
        raise UnsupportedError("No recognized firmware layout for a streaming test.")
    version(meter)
    meter.quiet()
    meter.link.streaming_allowed = True
    try:
        samples = meter.device.heartbeat_live(count=5)
        try:
            previous = time.monotonic()
            for i in range(5):
                value = next(samples)
                now = time.monotonic()
                meter.report.event(
                    "heartbeat", sample=i, cps=value, interval_s=round(now - previous, 3)
                )
                previous = now
                raw = meter.link.reply
                legacy = isinstance(meter.device, DeviceRFC1201)
                meter.expect("Heartbeat width", 2 if legacy else 4, len(raw))
                decoded = int.from_bytes(raw, "big")
                # RFC1201 reserves the top two bits of each stream sample.
                meter.expect(
                    "Heartbeat CPS", decoded & 0x3FFF if legacy else decoded, value
                )
        finally:
            # Closing a suspended generator runs PyGMC's own HEARTBEAT0 finally.
            samples.close()
    finally:
        meter.link.streaming_allowed = False
        try:
            meter.quiet()
        except (OSError, StopRunError) as exc:
            raise StopRunError("Heartbeat shutdown unverified. Check the meter.") from exc
    meter.report.event("restoration", setting="heartbeat", verified=True)
    version(meter)


def soak(meter, seconds, interval):
    """Check identity, counts and stable configuration over a monotonic interval."""
    from .settings import differences

    start = time.monotonic()
    end = start + seconds
    baseline = meter.config() if meter.spec else None
    n = 0
    failures = 0
    while True:
        now = time.monotonic()
        meter.report.event("sample", number=n, elapsed_s=round(now - start, 3))
        if n % max(1, 300 // interval) == 0:
            print(
                f"sample={n}  elapsed={int(now - start)}s  failures={failures}",
                flush=True,
            )
        try:
            version(meter)
            reading(meter, "cpm")
            if baseline:
                changed = differences(baseline, meter.config())
                meter.expect(
                    "Stable settings", [], changed["other"], volatile=changed["volatile"]
                )
        except MismatchError as exc:
            failures += 1
            meter.report.event("sample_failure", number=n, reason=str(exc))
        n += 1
        if now >= end:
            break
        time.sleep(max(0, min(end, now + interval) - time.monotonic()))
    meter.expect("Failed samples", 0, failures, samples=n)

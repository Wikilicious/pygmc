"""Reversible control commands. Never erase or rewrite the EEPROM image."""

import re

from pygmc.devices.device_rfc1801 import DeviceRFC1801

from .device import version
from .link import SPEAKER, MismatchError, StopRunError, UnsupportedError
from .settings import differences


def _set_speaker(meter, enabled):
    # pygmc/documentation/GQ-RFC1801.txt, commands 42 and 43.
    try:
        meter.link.get_exact(SPEAKER[enabled], size=1)
    except MismatchError:
        # A missing ACK does not establish whether the setting actually changed.
        return False
    return meter.link.reply == b"\xaa"


def speaker(meter):
    """Test whether SPEAKER0/1 is reflected by GETCFG and restore the original."""
    if (
        not isinstance(meter.device, DeviceRFC1801)
        or not re.fullmatch(r"GMC-[56]00\+?", meter.version.partition("Re")[0].strip())
        or not meter.auto_spec
        or meter.spec is not meter.auto_spec
    ):
        raise UnsupportedError("Requires an RFC1801 meter and its automatic layout.")
    version(meter)
    before = meter.config()
    entry = before.entries.speaker
    initial = entry.value
    if type(initial) is not bool or entry.index != 2:
        raise UnsupportedError("Unrecognized speaker setting.")
    state = "on" if initial else "off"
    print(f"Temporarily toggling speaker. Original setting is {state}.", flush=True)
    meter.report.event("restore_required", setting="speaker", original=state)
    restored = False
    try:
        acknowledged = _set_speaker(meter, not initial)
        after = meter.config()
        diff = differences(before, after)
        meter.expect(
            "Speaker acknowledgement and GETCFG readback",
            {"ack_aa": True, "enabled": not initial, "changed_offsets": [entry.index]},
            {
                "ack_aa": acknowledged,
                "enabled": after.entries.speaker.value,
                "changed_offsets": diff["other"],
            },
            volatile=diff["volatile"],
        )
    finally:
        # Even a missing ACK or Ctrl-C can follow a successful write.
        try:
            ack = _set_speaker(meter, initial)
            final = meter.config()
            diff = differences(before, final)
            restored = final.entries.speaker.value == initial and not diff["other"]
            meter.report.event(
                "restoration",
                setting="speaker",
                verified=restored,
                acknowledged=ack,
                **diff,
            )
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            raise StopRunError(
                "Speaker restoration unverified. Inspect the meter."
            ) from exc
        finally:
            if not restored:
                print(f"WARNING: Verify speaker is {state} and inspect other settings.")
        if not restored:
            raise StopRunError("Unrestored changes after the speaker test.")
        meter.expect("Speaker restoration acknowledged with AA", True, ack)

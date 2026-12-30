"""Small synthetic serial peer for exercising the runner without USB hardware."""

import struct

from pygmc.config import ConfigEntryEnum, ConfigEntryRange

from .link import LAYOUTS

# Fixed examples let incorrect auto-selection fail independently of the resolver.
PROFILES = {
    "300": ("GMC-300Re 3.00", "L", 2),
    "300s-early": ("GMC-300SRe 1.03", "S1", 2),
    "300s": ("GMC-300SRe 1.14", "S2", 2),
    "320v5": ("GMC-320+V5Re 5.00", "V5", 2),
    "500-early": ("GMC-500+Re 1.10", "W32", 2),
    "500": ("GMC-500+Re 2.22", "W64", 4),
    "600": ("GMC-600+Re 2.52", "W6", 4),
    "800": ("GMC-800Re1.08", "C6", 4),
}


class SimulatedSerial:
    """Supply deterministic in-memory replies below the actual PyGMC Connection."""

    port = "simulated"

    def __init__(self, profile, baudrate, timeout):
        """Build one synthetic image. These bytes are not hardware evidence."""
        self.profile = profile
        self.version, layout, self.width = PROFILES[profile]
        self.baudrate = baudrate
        self.timeout = timeout
        self.pending = b""
        self.streaming = False
        self.is_open = True
        self.spec = LAYOUTS[layout]
        self.image = bytearray(self.spec.size)
        for name, field in self.spec.definitions.items():
            if name.startswith(("calibration_cpm_", "calibration_dose_rate_")):
                value = int(name[-1])
            elif isinstance(field, ConfigEntryEnum):
                value = next(iter(field.value_to_meaning))
                if name == "baudrate":
                    value = next(
                        k for k, v in field.value_to_meaning.items() if v == baudrate
                    )
            elif isinstance(field, ConfigEntryRange):
                value = field.min_value or 0
            else:
                continue
            struct.pack_into(field.type_, self.image, field.index, value)
        if hasattr(self.spec, "backlight_timeout_seconds"):
            self.image[4] = 5

    def toggle_led(self):
        """Stand in for the operator using the meter's menu."""
        self.image[60] ^= 1

    def write(self, cmd):
        """Generate the response to a PyGMC request."""
        if cmd in (b"<HEARTBEAT1>>", b"<HEARTBEAT0>>"):
            self.streaming = cmd == b"<HEARTBEAT1>>"
        elif cmd in (b"<SPEAKER1>>", b"<SPEAKER0>>"):
            self.image[2] = int(cmd == b"<SPEAKER1>>")
            self.pending = b"\xaa"
        elif cmd.startswith(b"<SPIR"):
            self.pending = bytes(int.from_bytes(cmd[8:10], "big"))
        elif cmd in (
            b"<GETCPM>>",
            b"<GETCPS>>",
            b"<GETCPMH>>",
            b"<GETCPML>>",
            b"<GETMAXCPS>>",
        ):
            width = self.width if cmd in (b"<GETCPM>>", b"<GETCPS>>") else 4
            self.pending = (17).to_bytes(width, "big")
        else:
            self.pending = {
                b"<GETVER>>": self.version.encode(),
                b"<GETSERIAL>>": b"example",
                b"<GETCFG>>": bytes(self.image),
                b"<GETDATETIME>>": bytes([26, 11, 30, 23, 59, 59, 170]),
                b"<GETVOLT>>": b"*" if len(self.image) == 256 else b"4.2v\0",
                b"<GETTEMP>>": bytes([23, 5, 0, 170]),
                b"<GETGYRO>>": struct.pack(">hhhB", -42, 10, 20, 170),
            }[cmd]
        return len(cmd)

    @property
    def in_waiting(self):
        """Return buffered bytes, including an active heartbeat."""
        return len(self.pending) or (self.width if self.streaming else 0)

    def read(self, size):
        """Return at most size bytes."""
        if not self.pending and self.streaming:
            self.pending = (1).to_bytes(self.width, "big")
        result, self.pending = self.pending[:size], self.pending[size:]
        return result

    def read_until(self, size=None, **kwargs):
        """PyGMC uses a length and an empty terminator."""
        return self.read(size)

    def reset_input_buffer(self):
        """Discard pending replies."""
        self.pending = b""

    def flush(self):
        """Writes are synchronous."""

    reset_output_buffer = flush

    def close(self):
        """Record serial cleanup."""
        self.is_open = False

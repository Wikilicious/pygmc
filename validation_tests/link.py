"""Observe the same replies PyGMC parses. Keep the binary data out of reports."""

import re
import time

import pygmc
from pygmc import config

LAYOUTS = {
    spec.layout_id: spec
    for spec in (
        config.ConfigL,
        config.ConfigS1,
        config.ConfigS2,
        config.ConfigV5,
        config.ConfigW32,
        config.ConfigW64,
        config.ConfigW6,
        config.ConfigC6,
    )
}

# An explicit list also guards against a future change inside a Device method.
READS = {
    b"<GETVER>>",
    b"<GETCFG>>",
    b"<GETSERIAL>>",
    b"<GETDATETIME>>",
    b"<GETCPM>>",
    b"<GETCPS>>",
    b"<GETMAXCPS>>",
    b"<GETCPMH>>",
    b"<GETCPML>>",
    b"<GETVOLT>>",
    b"<GETTEMP>>",
    b"<GETGYRO>>",
}
HEARTBEAT = {b"<HEARTBEAT1>>", b"<HEARTBEAT0>>"}
SPEAKER = {False: b"<SPEAKER0>>", True: b"<SPEAKER1>>"}


class MismatchError(Exception):
    """The device or client disagreed with the stated expectation."""


class UnsupportedError(Exception):
    """The selected device lacks a capability needed by this check."""


class StopRunError(Exception):
    """It is unsafe or impossible to continue with this connection."""


class ObservedConnection(pygmc.Connection):
    """Keep one exchange in memory, including bytes beyond a fixed-length read."""

    def __init__(self, stream, report, *, allow_writes=False, tail_wait=0.10):
        """Use PyGMC's normal serial code for hardware and simulation alike."""
        super().__init__(stream.port, stream.baudrate, serial_connection=stream)
        self.report = report
        self.reply = b""
        self.received_bytes = 0
        self.tail_wait = tail_wait
        self.streaming_allowed = False
        self.allow_writes = allow_writes
        self.flash_size = 0

    def write(self, cmd, log=True):
        """Scope each control command to its own explicitly enabled check."""
        self.reply = b""
        control = self.allow_writes and (
            (
                self.report.check == "device.heartbeat"
                and self.streaming_allowed
                and cmd in HEARTBEAT
            )
            or (self.report.check == "config-edit.speaker" and cmd in SPEAKER.values())
        )
        if cmd in READS or control:
            details = {"command": cmd[1:-2].decode("ascii")}
        elif len(cmd) == 12 and cmd.startswith(b"<SPIR") and cmd.endswith(b">>"):
            start = int.from_bytes(cmd[5:8], "big")
            size = int.from_bytes(cmd[8:10], "big")
            if not (1 <= size <= 64 and start + size <= self.flash_size):
                raise StopRunError("Out-of-bounds history request blocked.")
            details = {"command": "SPIR", "offset": start, "size": size}
        else:
            raise StopRunError("Command blocked by the validation allowlist.")
        self.command = details["command"]
        # A full disk must never prevent a restoration command being sent.
        cleanup = cmd == b"<HEARTBEAT0>>" or cmd in SPEAKER.values()
        if not cleanup:
            self.report.event("send", **details)
        self.sent = time.monotonic()
        super().write(cmd, log=False)
        if cleanup:
            self.report.event("send", **details)

    def _collect_trailing(self):
        # A short idle window reveals e.g. 4 bytes when the parser only asked for 2.
        # Stop collecting at a hard limit even if unsolicited traffic starts.
        stream = self._con
        old_timeout = stream.timeout
        try:
            stream.timeout = self.tail_wait
            while len(self.reply) < 1024:
                count = min(stream.in_waiting or 1, 1024 - len(self.reply))
                more = stream.read(count)
                if not more:
                    break
                self.reply += more
        finally:
            stream.timeout = old_timeout

    def _record(self, data, expected_size):
        elapsed = time.monotonic() - self.sent
        self.reply = data
        if self.command == "SPIR":
            # Leave the extra byte for BaseDevice._read_history_position to clear.
            # Give the adapter the same observation window as a normal read.
            if self.tail_wait:
                time.sleep(self.tail_wait)
            self.received_bytes = len(data) + self._con.in_waiting
        else:
            self._collect_trailing()
            self.received_bytes = len(self.reply)
        self.report.event(
            "reply",
            command=self.command,
            expected_bytes=expected_size,
            received_bytes=self.received_bytes,
            parser_bytes=len(data),
            read_ms=round(elapsed * 1000, 2),
        )
        if self.received_bytes >= 1024:
            raise StopRunError(
                "Excessive unsolicited data. Check heartbeat and USB port."
            )

    def get_exact(self, cmd, size=None, expected=b""):
        """Preserve the real fixed-size read for the device parser."""
        data = super().get_exact(cmd, size=size, expected=expected)
        self._record(data, size)
        if len(data) != size:
            raise MismatchError(
                f"{self.command} expected {size} bytes, got {len(data)} before timeout"
            )
        return data

    def read_until(self, size=None, expected=b""):
        """Record each streamed sample without inserting a pause between them."""
        data = super().read_until(size=size, expected=expected)
        if self.streaming_allowed:
            self.reply = data
            self.report.event(
                "stream_reply", expected_bytes=size, received_bytes=len(data)
            )
            if len(data) != size:
                raise MismatchError("Incomplete heartbeat sample")
        return data

    def get_at_least(self, cmd, size, wait_sleep=0.05):
        """Handle the variable-length GETVER reply."""
        data = super().get_at_least(cmd, size, wait_sleep)
        self._record(data, None)
        return data


class Meter:
    """One physical connection and its exact firmware and selected layout."""

    def __init__(self, stream, args, report):
        """Identify the meter before allowing any selected check."""
        self.stream = stream
        self.args = args
        self.report = report
        self.link = ObservedConnection(
            stream,
            report,
            allow_writes=args.allow_risky and args.port != "auto",
            tail_wait=0 if args.simulate else 0.10,
        )
        self.quiet()
        raw = self.link.get_at_least(b"<GETVER>>", 7, max(0.05, 240 / stream.baudrate))
        # Avoid reporting arbitrary bytes if another serial device happens to answer.
        if raw != self.link.reply:
            raise StopRunError(
                "Late bytes after GETVER. Check baud rate and unsolicited traffic."
            )
        if not re.fullmatch(
            rb"GMC[-A-Za-z0-9+ ]{1,24}Re *\d+\.\d+[a-zA-Z]*[\x00\r\n ]*", raw
        ):
            raise StopRunError("Unrecognized GETVER. Check model, baud rate and port.")
        self.version = raw.decode("ascii")
        cls = pygmc.get_device_class(self.version)
        self.auto_spec = config.get_config_spec(self.version)
        self.spec = LAYOUTS.get(args.layout, self.auto_spec)
        report.event(
            "identity",
            version=self.version,
            getver_hex=raw.hex(),
            device=cls.__name__ if cls else None,
            protocol=cls.__bases__[0].__name__ if cls else None,
            auto_layout=getattr(self.auto_spec, "layout_id", None),
            layout=getattr(self.spec, "layout_id", None),
            layout_bytes=getattr(self.spec, "size", None),
        )
        print(
            f"{self.version!r}  {getattr(cls, '__name__', '?')}  "
            f"layout={getattr(self.spec, 'layout_id', '?')}",
            flush=True,
        )
        if args.expect_version and self.version.strip(" \x00\r\n") != args.expect_version:
            raise StopRunError("Unexpected firmware. Check the selected USB port.")
        if not cls and not self.spec:
            raise StopRunError(
                "GETVER has no matching PyGMC device class or config layout."
            )
        # Some GETVER aliases resolve a layout but have no Device subclass.
        self._device = cls(port=None, connection=self.link) if cls else None
        if self._device:
            self.link.flash_size = self._device._flash_memory_size_bytes

    @property
    def device(self):
        """Keep GETCFG usable even when only the layout resolver recognizes GETVER."""
        if self._device is None:
            raise UnsupportedError("No matching PyGMC device class.")
        return self._device

    def quiet(self):
        """Don't silently switch off an existing heartbeat. See PyGMC #130 and #131."""
        if not self.args.simulate:
            time.sleep(1.25)
        if self.stream.in_waiting:
            raise StopRunError(
                "Unsolicited serial data. Stop heartbeat and close other clients."
            )

    def expect(self, label, expected, observed, **details):
        """Record a comparison. Only pass non-sensitive values here."""
        ok = expected == observed
        self.report.event(
            "comparison",
            label=label,
            expected=expected,
            observed=observed,
            ok=ok,
            **details,
        )
        if not ok:
            raise MismatchError(label)

    def config(self):
        """Read a fresh image directly into ConfigManager using the chosen layout."""
        if self.spec is None:
            raise UnsupportedError("No config spec. Review GETVER or specify --layout.")
        self.link.reset_buffers()
        self.link.get_exact(b"<GETCFG>>", size=self.spec.size)
        raw = self.link.reply
        self.expect("GETCFG byte count", self.spec.size, len(raw))
        return config.ConfigManager(raw, self.version, spec=self.spec)

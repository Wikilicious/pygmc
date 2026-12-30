"""Offline regression checks. Run with python -B -m unittest validation_tests.selftest."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from unittest.mock import patch

from pygmc.config import (
    BoundConfigEntry,
    ConfigEntryBool,
    ConfigEntryDateTime,
    ConfigManager,
)

from . import runner, settings
from .link import ObservedConnection, StopRunError
from .simulator import PROFILES, SimulatedSerial


def _run(peer, *options):
    """Capture the same report as the CLI, with no live port or disk output."""
    args = runner._parser().parse_args(
        ["--simulate", peer.profile, "--baudrate", str(peer.baudrate), *options]
    )
    file = io.StringIO()
    with patch.object(runner, "_open", return_value=peer), redirect_stdout(io.StringIO()):
        rc = runner.execute(args, runner.select(args), runner.Report(file, False))
    return rc, [json.loads(line) for line in file.getvalue().splitlines()]


class ConfigManagerTests(unittest.TestCase):
    """Exercise the same configuration API used by the hardware checks."""

    def _meter(self):
        peer = SimulatedSerial("300s", 57600, 5)
        peer.image[1:3] = b"\x00\x00"  # Start with alarm and speaker off.
        return peer

    def test_explicit_layout(self):
        """The layout class and its bytes are sufficient for an offline dump."""
        peer = self._meter()
        cfg = ConfigManager(spec=peer.spec, config_bytes=peer.image)
        self.assertIs(cfg.spec, peer.spec)
        self.assertIn("spec=ConfigS2", repr(cfg))
        self.assertTrue(str(cfg).startswith("ConfigS2 config (256 bytes)"))
        for invalid in (None, peer.version, cfg.entries, object):
            with self.assertRaisesRegex(TypeError, "BaseConfigSpec"):
                ConfigManager(invalid, peer.image)
        with self.assertRaises(TypeError):
            ConfigManager(peer.spec, 256)
        with self.assertRaises(ValueError):
            ConfigManager(peer.spec, peer.image[:-1])

    def test_binding(self):
        """Share a definition across meters without sharing edits or binding eagerly."""
        peer = self._meter()
        first = ConfigManager(peer.spec, peer.image)
        second = ConfigManager(peer.spec, peer.image)
        with patch.object(ConfigEntryBool, "_decode", side_effect=AssertionError):
            self.assertIn("speaker", dir(first.entries))
            self.assertFalse(first.entries._bound_entries)
            speaker = first.entries.speaker
            self.assertIs(speaker.definition, first.spec.speaker)
            self.assertIs(speaker.definition, first.spec.definitions["speaker"])
            self.assertFalse(speaker.is_private)
            self.assertIs(speaker.definition, second.entries.speaker.definition)
            self.assertIsNot(speaker, second.entries.speaker)
            self.assertEqual(speaker.index, 2)
            self.assertEqual(speaker.raw_value, 0)
            self.assertEqual(first.validate_changes(), [])
        speaker.value = True
        self.assertTrue(speaker.value)
        self.assertFalse(second.entries.speaker.value)
        self.assertEqual(first.get_changes(), {"speaker": (False, True)})
        self.assertEqual(second.get_changes(), {})
        self.assertIn("true_value=", repr(speaker))
        with self.assertRaises(AttributeError):
            speaker.definition.index = 4

    def test_changed_fields(self):
        """An invalid saved timestamp must not interfere with an unrelated edit."""
        peer = self._meter()
        peer.image[72:78] = bytes([23, 2, 29, 1, 2, 3])
        cfg = ConfigManager(peer.spec, peer.image)
        stamp = cfg.entries.saved_datetime
        self.assertFalse(stamp.is_valid)
        self.assertEqual(cfg.validate(), [stamp.problem])
        self.assertIn(stamp.problem, repr(stamp))
        cfg.entries.speaker.value = True
        with patch.object(ConfigEntryDateTime, "_decode", side_effect=AssertionError):
            self.assertEqual(cfg.validate_changes(), [])
            self.assertEqual(cfg.get_changes(), {"speaker": (False, True)})
        # Simulate damaged working bytes. Both setters reject this code.
        cfg._config_bytes[2] = 7
        speaker = cfg.entries.speaker
        self.assertIsNone(speaker.value)
        self.assertEqual(speaker.raw_value, 7)
        self.assertFalse(speaker.is_valid)
        self.assertEqual(cfg.validate_changes(), [speaker.problem])
        cfg.reset()
        self.assertTrue(speaker.is_valid)
        self.assertEqual(cfg.validate_changes(), [])

    def test_prepare_write(self):
        """Keep independent device changes, including private and unknown bytes."""
        peer = SimulatedSerial("500", 115200, 5)
        peer.image[1:3] = b"\x00\x01"
        cfg = ConfigManager(peer.spec, peer.image)
        speaker = cfg.entries.speaker
        speaker.value = False
        cfg.entries.alarm.value = True
        original, edited = cfg.original_config_bytes, cfg.get_bytes()
        self.assertTrue(cfg.requires_erase())

        peer.image[1] = 1  # The device already enabled the alarm.
        peer.image[40] = 42  # History advanced.
        peer.image[cfg.spec.password.index] = 65
        peer.image[-1] = 7  # Unmapped.
        fresh = bytes(peer.image)
        with patch.object(ConfigEntryBool, "_decode", side_effect=AssertionError):
            prepared = cfg.prepare_write(peer.image)

        self.assertEqual(peer.image, fresh)
        self.assertEqual(prepared.original_config_bytes, fresh)
        self.assertEqual(prepared.get_changes(), {"speaker": (True, False)})
        self.assertFalse(prepared.requires_erase())
        self.assertEqual(prepared.get_bytes(), fresh[:2] + b"\x00" + fresh[3:])
        prepared.reset()
        self.assertIs(cfg.entries.speaker, speaker)
        self.assertEqual((cfg.original_config_bytes, cfg.get_bytes()), (original, edited))

    def test_prepare_write_conflicts(self):
        """Report all conflicts, even when different bytes of one entry changed."""
        peer = self._meter()
        peer.image[8:10] = (100).to_bytes(2, "big")
        cfg = ConfigManager(peer.spec, peer.image)
        cfg.entries.speaker.value = True
        cfg.entries.calibration_cpm_1.value = 101  # Changed the low byte.
        cfg.entries.calibration_cpm_2.value = 3
        edited = cfg.get_bytes()
        peer.image[8] = 1  # Device changed the high byte, making 356 CPM.
        peer.image[14:16] = (4).to_bytes(2, "big")
        fresh = bytes(peer.image)
        with self.assertRaisesRegex(ValueError, "calibration_cpm_1, calibration_cpm_2"):
            cfg.prepare_write(peer.image)
        self.assertEqual(peer.image, fresh)
        self.assertEqual(cfg.get_bytes(), edited)

    def test_prepare_write_no_pending_edits(self):
        """Reuse an explicit layout and skip edits already present on the device."""
        peer = self._meter()
        cfg = ConfigManager(peer.spec, peer.image)
        peer.image[2] = 1
        self.assertFalse(cfg.prepare_write(peer.image).has_changes())
        cfg.entries.speaker.value = True
        prepared = cfg.prepare_write(bytes(peer.image))
        self.assertIs(prepared.spec, peer.spec)
        self.assertFalse(prepared.has_changes())
        self.assertTrue(cfg.has_changes())
        with self.assertRaises(ValueError):
            cfg.prepare_write(peer.image[:-1])
        with self.assertRaises(TypeError):
            cfg.prepare_write(256)

    def test_requires_erase(self):
        """Check bits against the last GETCFG, including edits to multi-byte values."""
        for profile, baudrate in (("300s", 57600), ("500", 115200)):
            with self.subTest(profile=profile):
                peer = SimulatedSerial(profile, baudrate, 5)
                peer.image[1] = 0  # Alarm off.
                peer.image[8:10] = (10).to_bytes(2, "big")
                cfg = ConfigManager(peer.spec, peer.image)
                cpm = cfg.entries.calibration_cpm_1
                self.assertFalse(cfg.requires_erase())

                cpm.value = 9  # Smaller, but 1010 -> 1001 sets the lowest bit.
                self.assertTrue(cfg.requires_erase())
                cpm.value = 8  # 1010 -> 1000 only clears a bit.
                self.assertFalse(cfg.requires_erase())
                cfg.entries.alarm.value = True
                self.assertTrue(cfg.requires_erase())
                cfg.reset()
                self.assertFalse(cfg.requires_erase())

                cpm.value = 0x010A  # Only the high byte changes.
                self.assertTrue(cfg.requires_erase())
                cfg.replace_config_bytes(cfg.get_bytes())
                self.assertFalse(cfg.requires_erase())
                cpm.value = 10
                self.assertFalse(cfg.requires_erase())

    def test_replace_config_bytes(self):
        """Replacing the baseline preserves references and takes an independent copy."""
        peer = self._meter()
        cfg = ConfigManager(peer.spec, peer.image)
        speaker = cfg.entries.speaker
        cfg.entries.alarm.value = True
        old, edited = cfg.original_config_bytes, cfg.get_bytes()
        for invalid, error in (
            (256, TypeError),
            (old[:-1], ValueError),
            (old + b"!", ValueError),
        ):
            with self.assertRaises(error):
                cfg.replace_config_bytes(invalid)
            self.assertEqual((cfg.original_config_bytes, cfg.get_bytes()), (old, edited))
        peer.image[2] = 1
        cfg.replace_config_bytes(peer.image)
        peer.image[2] = 0
        self.assertIs(speaker, cfg.entries.speaker)
        self.assertTrue(speaker.value)
        self.assertFalse(cfg.entries.alarm.value)
        self.assertFalse(cfg.has_changes())
        speaker.raw_value = 0
        self.assertEqual(cfg.get_changes(), {"speaker": (True, False)})
        cfg.reset()
        self.assertTrue(speaker.value)

    def test_private_entry(self):
        """Private fields stay blank through the definition and the bound view."""
        peer = SimulatedSerial("500", 115200, 5)
        cfg = ConfigManager(peer.spec, peer.image)
        password = cfg.entries.password
        self.assertTrue(cfg.spec.definitions["password"].is_private)
        self.assertTrue(password.is_private)
        secret = b"synthetic-secret"
        peer.image[password.index : password.index + len(secret)] = secret
        cfg.replace_config_bytes(peer.image)
        self.assertEqual(password.value, "")
        self.assertEqual(cfg.to_dict()["password"], "")
        self.assertNotIn("raw_value", dir(password))
        self.assertFalse(hasattr(password, "raw_value"))
        self.assertEqual(repr(password), "")
        self.assertEqual(repr(password.definition), "")
        self.assertNotIn(secret.decode(), str(cfg))
        with self.assertRaises(AttributeError):
            password.definition.get_raw_value(cfg.original_config_bytes)
        with self.assertRaises(ValueError):
            password.value = "new"
        self.assertFalse(cfg.has_changes())


class RunnerTests(unittest.TestCase):
    """Exercise the runner with synthetic serial peers."""

    def test_saved_datetime(self):
        """Check all six offsets and keep timestamp changes out of stability failures."""
        stamp = bytes([24, 2, 29, 23, 59, 58])
        for profile, index in (
            ("300", 69),
            ("300s-early", 70),
            ("300s", 72),
            ("320v5", 164),
            ("500-early", 264),
            ("500", 374),
        ):
            with self.subTest(profile=profile):
                peer = SimulatedSerial(profile, 115200, 5)
                before = ConfigManager(peer.spec, peer.image)
                peer.image[index : index + 6] = stamp
                after = ConfigManager(peer.spec, peer.image)
                entry = after.entries.saved_datetime
                self.assertIsInstance(entry, BoundConfigEntry)
                self.assertIsInstance(entry.definition, ConfigEntryDateTime)
                self.assertFalse(entry.writable)
                self.assertEqual(entry.raw_value, stamp)
                self.assertEqual(entry.value, datetime(2024, 2, 29, 23, 59, 58))
                self.assertEqual(after.to_dict()["saved_datetime"], entry.value)
                self.assertNotIn("datetime", dir(after.entries))
                self.assertEqual(after.validate(), [])
                self.assertEqual(
                    settings.differences(before, after),
                    {"volatile": list(range(index, index + 6)), "other": []},
                )

    def test_unset_and_invalid_saved_datetime(self):
        """An erased date is empty. A malformed calendar date is a validation issue."""
        for raw, valid in (
            (bytes(6), True),
            (b"\xff" * 6, True),
            (bytes([23, 2, 29, 12, 0, 0]), False),
        ):
            with self.subTest(raw=raw):
                peer = SimulatedSerial("300s-early", 57600, 5)
                peer.image[70:76] = raw
                cfg = ConfigManager(peer.spec, peer.image)
                self.assertIsNone(cfg.entries.saved_datetime.value)
                self.assertEqual(cfg.entries.saved_datetime.raw_value, raw)
                self.assertEqual(bool(cfg.validate()), not valid)
                rc, _ = _run(peer, "--check", "config.fields")
                self.assertEqual(rc, 0 if valid else 1)

    def test_profiles(self):
        """Exercise all layouts including two deliberately conflicting profiles."""
        for profile in PROFILES:
            with self.subTest(profile=profile):
                peer = SimulatedSerial(profile, 115200, 5)
                before = bytes(peer.image)
                rc, events = _run(peer)
                failed = [
                    e["check"] for e in events if e.get("status") in ("fail", "error")
                ]
                expected = {
                    "500-early": ["device.cpm", "device.cps"],
                    "600": ["config.legacy"],
                }.get(profile, [])
                self.assertEqual(failed, expected)
                self.assertEqual(rc, int(bool(expected)))
                self.assertFalse(peer.is_open)
                self.assertEqual(before, peer.image)
                self.assertTrue(
                    all(e.get("command", "GET").startswith("GET") for e in events)
                )
                self.assertEqual(events[-1]["unrun"], 0)

    def test_gates(self):
        """Dangerous and ambiguous plans must fail before any serial open."""
        for args in (
            ["--port", "auto", "--risk", "all", "--allow-risky"],
            ["--port", "auto", "--category", "write", "--allow-risky"],
            ["--port", "COM1", "--category", "write"],
            ["--port", "COM1", "--check", "config-edit.speaker"],
            ["--port", "COM1", "--risk", "risky"],
            ["--port", "COM1", "--check", "device.heartbeat"],
            ["--port", "COM1", "--iterations", "0"],
        ):
            with (
                self.subTest(args=args),
                redirect_stderr(io.StringIO()),
                patch.object(runner, "_open") as opening,
            ):
                with self.assertRaises(SystemExit):
                    runner.main(args)
                opening.assert_not_called()

    def test_allowlist(self):
        """Block persistent changes and out-of-range history reads at the wire."""
        peer = SimulatedSerial("500", 115200, 5)
        link = ObservedConnection(peer, runner.Report(io.StringIO(), False))
        link.flash_size = 65536
        for cmd in (
            b"<ECFG>>",
            b"<WCFG\x00\x00\x00>>",
            b"<REBOOT>>",
            b"<HEARTBEAT1>>",
            b"<SPEAKER0>>",
            b"<SPEAKER1>>",
            b"<SPIR\x00\xff\xff\x00\x02>>",
            b"<SPIR\x00\x00\x00\x00\x41>>",
        ):
            with self.assertRaises(StopRunError):
                link.write(cmd)

    def test_redaction_and_fuzz(self):
        """Check deterministic trials and private data handling across a wrong layout."""

        def trials():
            peer = SimulatedSerial("500", 115200, 5)
            secret = b"synthetic-secret"
            peer.image[133 : 133 + len(secret)] = secret
            rc, events = _run(
                peer,
                "--check",
                "device.serial",
                "--check",
                "config.fields",
                "--check",
                "fuzz.config",
                "--check",
                "fuzz.commands",
                "--check",
                "fuzz.history",
                "--layout",
                "W32",
                "--seed",
                "987",
            )
            self.assertEqual(rc, 0)
            log = json.dumps(events)
            for marker in (secret, b"example"):
                self.assertNotIn(marker.decode(), log)
                self.assertNotIn(marker.hex(), log)
            return [
                {k: v for k, v in e.items() if k != "time"}
                for e in events
                if e["event"] == "trial"
            ]

        first = trials()
        self.assertEqual(len(first), 72)
        self.assertEqual(first, trials())

    def test_extra_byte(self):
        """A reply that PyGMC could silently truncate must still fail."""
        peer = SimulatedSerial("500", 115200, 5)
        original = peer.write

        def extra(cmd):
            original(cmd)
            if cmd == b"<GETCPM>>":
                peer.pending += b"!"

        peer.write = extra
        rc, events = _run(peer, "--check", "device.cpm")
        self.assertEqual(rc, 1)
        self.assertTrue(any(e.get("received_bytes") == 5 for e in events))

    def test_independent_resolvers(self):
        """A known config layout survives an unrecognized device alias."""
        peer = SimulatedSerial("500", 115200, 5)
        peer.version = "GMC500+Re 2.22"
        rc, events = _run(peer, "--check", "device.cpm", "--check", "config.fields")
        self.assertEqual(rc, 0)
        self.assertEqual(events[-1]["results"], {"skip": 1, "pass": 1})
        peer = SimulatedSerial("300s", 115200, 5)
        rc, events = _run(peer, "--check", "config.layout", "--layout", "W64")
        self.assertEqual(rc, 0)
        self.assertEqual(events[-1]["results"], {"pass": 1})

    def test_heartbeat_interruption(self):
        """Interrupt the generator after HEARTBEAT1 and verify cleanup."""
        peer = SimulatedSerial("500", 115200, 5)
        original = peer.read_until

        def interrupt(**kwargs):
            if peer.streaming:
                raise KeyboardInterrupt
            return original(**kwargs)

        peer.read_until = interrupt
        rc, events = _run(
            peer, "--check", "device.heartbeat", "--risk", "risky", "--allow-risky"
        )
        self.assertEqual(rc, 130)
        self.assertFalse(peer.streaming)
        self.assertFalse(peer.is_open)
        self.assertEqual(events[-1]["results"], {"interrupted": 1})

    def test_disconnect(self):
        """Stop the run on serial loss, keep the result and close the port."""
        peer = SimulatedSerial("500", 115200, 5)
        send = peer.write

        def disconnect(cmd):
            if cmd == b"<GETCPM>>":
                raise OSError("private error details")
            return send(cmd)

        peer.write = disconnect
        rc, events = _run(peer, "--check", "device.cpm", "--check", "device.cps")
        self.assertEqual(rc, 2)
        self.assertEqual(events[-1]["unrun"], 1)
        self.assertNotIn("private error details", json.dumps(events))
        self.assertFalse(peer.is_open)

    def test_led_restoration(self):
        """Check both a clean restore and a meter that silently ignores restoration."""
        for stuck in (False, True):
            peer = SimulatedSerial("500", 115200, 5)
            if stuck:
                target = 1 - peer.image[60]

                def stuck_led():
                    peer.image[60] = target

                peer.toggle_led = stuck_led
            rc, events = _run(
                peer, "--check", "config-edit.led", "--risk", "risky", "--allow-risky"
            )
            self.assertEqual(rc, 2 if stuck else 0)
            self.assertEqual(
                [e["verified"] for e in events if e["event"] == "restoration"],
                [not stuck],
            )

    def test_durations(self):
        """Use a virtual clock to exercise the complete hour and day schedules."""
        for tier, seconds in [("minute", 60), ("hour", 3600), ("day", 86400)]:
            now = [0]

            def advance(delay):
                now[0] += delay

            with patch("time.monotonic", lambda: now[0]), patch("time.sleep", advance):
                peer = SimulatedSerial("500", 115200, 5)
                rc, events = _run(peer, "--category", "soak", "--duration", tier)
                self.assertEqual(rc, 0)
                elapsed = [e["elapsed_s"] for e in events if e["event"] == "sample"]
                self.assertGreaterEqual(elapsed[-1], seconds)
                self.assertLess(elapsed[-1], seconds + 1)

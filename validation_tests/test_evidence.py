"""Offline tests for contributor reports, interaction modes and control cleanup."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from . import __version__, evidence, runner
from .selftest import _run
from .simulator import SimulatedSerial


class EvidenceTests(unittest.TestCase):
    """Exercise the exporter without publishing any synthetic evidence."""

    def test_identity_and_privacy(self):
        """Include every GETVER byte, even padding, while excluding credentials."""
        peer = SimulatedSerial("500", 115200, 5)
        peer.version += " \r\n\0"
        secret = b"synthetic-secret"
        peer.image[133 : 133 + len(secret)] = secret
        rc, events = _run(
            peer,
            "--category",
            "read-only",
            "--tag",
            "private-label",
            "--seed",
            "123",
            "--layout",
            "W32",
        )
        self.assertEqual(rc, 0)
        report = evidence.build(events)
        self.assertEqual(report["validation_tests_version"], __version__)
        self.assertEqual(report["schema_version"], 2)
        self.assertEqual(report["source"], "simulation")
        self.assertEqual(report["parameters"]["seed"], 123)
        self.assertEqual(report["identity"]["version"], peer.version)
        self.assertEqual(
            bytes.fromhex(report["identity"]["getver_hex"]), peer.version.encode()
        )
        self.assertEqual(report["identity"]["layout"], "W32")
        self.assertEqual(report["identity"]["auto_layout"], "W64")
        self.assertTrue(report["complete"])
        self.assertNotIn("private-label", json.dumps(report))
        for blob in (json.dumps(events), json.dumps(report)):
            for marker in (secret, b"example", bytes(peer.image)):
                self.assertNotIn(marker.hex(), blob)
                self.assertNotIn(repr(marker), blob)
            self.assertNotIn(secret.decode(), blob)
        for event in events:
            if event["event"] == "field":
                self.assertNotIn("code", event)
                self.assertNotIn("raw_value", event)
            if event["event"] == "send":
                self.assertTrue(event["command"].startswith("GET"))
        self.assertEqual(
            {item["category"] for item in report["checks"].values()}, {"read-only"}
        )

    def test_destination(self):
        """Only completed hardware reports go into the contribution directory."""
        for simulated, abort in ((True, False), (False, True), (False, False)):
            with (
                self.subTest(simulated=simulated, abort=abort),
                tempfile.TemporaryDirectory() as tmp,
            ):
                directory = Path(tmp)
                peer = SimulatedSerial("500-early", 115200, 5)
                args = (
                    ["--simulate", "500-early"]
                    if simulated
                    else ["--port", "private-port"]
                )
                if abort:
                    args.extend(["--expect-version", "wrong-firmware"])
                with (
                    patch.object(runner, "HERE", directory),
                    patch.object(runner, "_open", return_value=peer),
                    patch("time.sleep"),
                    redirect_stdout(io.StringIO()),
                ):
                    rc = runner.main(args + ["--check", "device.cpm"])
                self.assertEqual(rc, 2 if abort else 1)
                folder = directory / ("runs" if simulated or abort else "evidence")
                (path,) = directory.rglob("*.json")
                self.assertEqual(path.parent, folder)
                data = path.read_text(encoding="utf-8")
                self.assertNotIn("private-port", data)
                self.assertNotIn("wrong-firmware", data)
                report = json.loads(data)
                self.assertEqual(report["complete"], not abort)
                if not abort:
                    check = report["checks"]["device.cpm"]
                    self.assertEqual(check["status"], "fail")
                    self.assertEqual(
                        check["commands"]["GETCPM"]["replies"][0],
                        {
                            "count": 1,
                            "expected_bytes": 4,
                            "received_bytes": 2,
                            "parser_bytes": 2,
                        },
                    )

    def test_local_selection(self):
        """Local mutations require a real image but never reach the wire."""
        peer = SimulatedSerial("500", 115200, 5)
        rc, events = _run(peer, "--category", "local")
        self.assertEqual(rc, 0)
        self.assertEqual(
            set(evidence.build(events)["checks"]),
            {"config-edit.guards", "config-edit.roundtrip", "fuzz.config"},
        )
        self.assertEqual(
            {e["command"] for e in events if e["event"] == "send"}, {"GETVER", "GETCFG"}
        )

    def test_human_choices(self):
        """Keep only constrained answers, including skips and disagreements."""
        with patch(
            "builtins.input", side_effect=["private-typo", "off", "skip", "on", "off"]
        ):
            rc, events = _run(
                SimulatedSerial("500", 115200, 5),
                "--category",
                "human",
                "--max-duration",
                "minute",
            )
        self.assertEqual(rc, 1)
        report = evidence.build(events)
        self.assertNotIn("private-typo", json.dumps(events))
        self.assertNotIn("private-typo", json.dumps(report))
        checks = report["checks"]
        self.assertEqual(checks["human.led"]["status"], "fail")
        self.assertEqual(checks["human.speaker"]["status"], "skip")
        light = checks["human.backlight"]
        self.assertEqual(light["status"], "pass")
        self.assertEqual([x["answer"] for x in light["observations"]], ["on", "off"])


class WriteTests(unittest.TestCase):
    """Verify actual transmitted commands and the independent readback."""

    def test_write_category(self):
        """A write run records both cleanup checks separately."""
        peer = SimulatedSerial("500", 115200, 5)
        rc, events = _run(peer, "--category", "write", "--allow-risky")
        report = evidence.build(events)
        self.assertEqual(rc, 0)
        self.assertFalse(peer.streaming)
        self.assertEqual(
            {
                name: item["restoration"]["verified"]
                for name, item in report["checks"].items()
            },
            {"device.heartbeat": True, "config-edit.speaker": True},
        )

    def test_speaker(self):
        """A write requires command, ACK, changed GETCFG and restored GETCFG."""
        for initial in (0, 1):
            peer = SimulatedSerial("500", 115200, 5)
            peer.image[2] = initial
            before = bytes(peer.image)
            rc, events = _run(peer, "--check", "config-edit.speaker", "--allow-risky")
            self.assertEqual(rc, 0)
            commands = [e["command"] for e in events if e["event"] == "send"]
            self.assertEqual(
                commands,
                [
                    "GETVER",
                    "GETVER",
                    "GETCFG",
                    f"SPEAKER{1 - initial}",
                    "GETCFG",
                    f"SPEAKER{initial}",
                    "GETCFG",
                ],
            )
            self.assertEqual(peer.image, before)
            result = evidence.build(events)["checks"]["config-edit.speaker"]
            self.assertTrue(result["restoration"]["verified"])
            self.assertEqual(result["category"], "write")

    def test_unsupported_speaker(self):
        """An RFC1201 meter never receives RFC1801 speaker control commands."""
        rc, events = _run(
            SimulatedSerial("300s", 57600, 5),
            "--check",
            "config-edit.speaker",
            "--allow-risky",
        )
        self.assertEqual(rc, 2)
        self.assertEqual(
            [e["command"] for e in events if e["event"] == "send"], ["GETVER"]
        )
        self.assertEqual(events[-1]["results"], {"skip": 1})

    def test_write_failure(self):
        """Handle a lying ACK, interrupted write, wrong ACK and stuck setting."""
        for mode, code in (
            ("ignore", 1),
            ("interrupt", 130),
            ("bad-ack", 1),
            ("missing-ack", 1),
            ("stuck", 2),
        ):
            with self.subTest(mode=mode):
                peer = SimulatedSerial("500", 115200, 5)
                peer.image[2] = 1
                send = peer.write

                def respond(cmd):
                    send(cmd)
                    if cmd == b"<SPEAKER0>>":
                        if mode == "ignore":
                            peer.image[2] = 1
                        if mode == "bad-ack":
                            peer.pending = b"!"
                        if mode == "missing-ack":
                            peer.pending = b""
                        if mode == "interrupt":
                            raise KeyboardInterrupt
                    if mode == "stuck" and cmd == b"<SPEAKER1>>":
                        peer.image[2] = 0

                peer.write = respond
                rc, events = _run(peer, "--check", "config-edit.speaker", "--allow-risky")
                self.assertEqual(rc, code)
                self.assertFalse(peer.is_open)
                result = evidence.build(events)["checks"]["config-edit.speaker"]
                if mode == "missing-ack":
                    comparison = result["comparisons"][
                        "Speaker acknowledgement and GETCFG readback"
                    ]
                    self.assertEqual(
                        comparison["observed"],
                        {"ack_aa": False, "enabled": False, "changed_offsets": [2]},
                    )
                self.assertEqual(result["restoration"]["verified"], mode != "stuck")
                self.assertEqual(peer.image[2], int(mode != "stuck"))

"""Reproduce hardware observations with synthetic values and no USB port."""

import json
import math
import struct
import unittest
from unittest.mock import patch

from pygmc.devices.device_rfc1201 import DeviceRFC1201

from . import evidence
from .selftest import _run
from .simulator import SimulatedSerial


def _meter():
    """Model the observed GMC-300S slot order without a saved GETCFG image."""
    peer = SimulatedSerial("300s", 57600, 5)
    for i, (count, dose) in enumerate(((9137, 4.25), (2873, 2.5), (12932, 32.5))):
        struct.pack_into(">H", peer.image, 8 + i * 6, count)
        struct.pack_into("<f", peer.image, 10 + i * 6, dose)
    return peer


class FindingsTests(unittest.TestCase):
    """Ensure tentative layouts and confirmed decoding differences stay distinct."""

    def _check_private_points(self, events):
        # Match whole values. A timestamp or source hash can contain the same digits.
        for payload in (events, evidence.build(events)):
            self.assertNotRegex(json.dumps(payload), r"(?<![\w.])(9137|2873|12932)(?!\w)")

    def test_history_candidates(self):
        """An S1-shaped date may fit a different layout. Don't switch specs."""
        peer = _meter()
        peer.image[70:78] = bytes([24, 2, 29, 15, 55, 53, 60, 61])
        rc, events = _run(peer, "--check", "config.fields", "--check", "device.datetime")
        report = evidence.build(events)
        self.assertEqual(rc, 0)
        self.assertTrue(report["complete"])
        self.assertEqual(report["identity"]["layout"], "S2")
        self.assertEqual(report["checks"]["device.datetime"]["status"], "pass")
        check = report["checks"]["config.fields"]
        self.assertEqual(check["status"], "warn")
        parts = ("year", "month", "day", "hour", "minute", "second")
        for offset, part in enumerate(parts, start=72):
            field = check["fields"][f"saved_{part}"]
            self.assertTrue(field["ok"])
            self.assertEqual((field["offset"], field["size"]), (offset, 1))
            self.assertNotIn("value", field)
        self.assertEqual(check["warnings"][0]["target"], "ConfigS2.saved_year")
        earlier, selected = check["history_timestamps"]
        self.assertEqual((earlier["offset"], earlier["state"]), (70, "valid"))
        self.assertEqual((selected["offset"], selected["state"]), (72, "invalid"))
        self.assertEqual(
            selected["invalid_components"], ["month", "day", "hour", "minute", "second"]
        )
        self.assertEqual(
            check["comparisons"]["Other invalid fields"]["manager_problems"], 0
        )
        for payload in (events, report):
            self.assertNotIn("24, 2, 29, 15", json.dumps(payload))

    def test_datetime_scope(self):
        """Keep empty and valid dates distinct and preserve unrelated failures."""
        for stamp, state in (
            (bytes(6), "empty"),
            (b"\xff" * 6, "empty"),
            (bytes([24, 2, 29, 12, 0, 0]), "valid"),
        ):
            peer = _meter()
            peer.image[72:78] = stamp
            rc, events = _run(peer, "--check", "config.fields")
            self.assertEqual(rc, 0)
            check = evidence.build(events)["checks"]["config.fields"]
            self.assertEqual(check["status"], "pass")
            self.assertEqual(check["history_timestamps"][1]["state"], state)
        peer = _meter()
        peer.image[72:78] = bytes([23, 2, 29, 12, 0, 0])
        peer.image[2] = 255
        rc, events = _run(peer, "--check", "config.fields")
        self.assertEqual(rc, 1)
        check = evidence.build(events)["checks"]["config.fields"]
        self.assertEqual(check["status"], "fail")
        self.assertEqual(check["warnings"][0]["code"], "tentative_history_timestamp")
        self.assertEqual(check["history_timestamps"][1]["invalid_components"], ["day"])
        self.assertEqual(
            check["comparisons"]["Other invalid fields"]["observed"], ["speaker"]
        )

    def test_permutation(self):
        """Report both axes and a warning even when selected as the only check."""
        peer = _meter()
        rc, events = _run(peer, "--check", "config.calibration")
        report = evidence.build(events)
        self.assertEqual(rc, 0)
        self.assertTrue(report["complete"])
        self.assertEqual(report["summary"]["results"], {"warn": 1})
        check = report["checks"]["config.calibration"]
        cpm, dose = check["calibration_axes"]
        self.assertEqual(cpm["offsets"], [8, 14, 20])
        self.assertEqual(dose["offsets"], [10, 16, 22])
        self.assertEqual(cpm["ascending_order"], [2, 1, 3])
        self.assertEqual(dose["ascending_order"], cpm["ascending_order"])
        self._check_private_points(events)

    def test_conversion(self):
        """Use one GETCFG response for the client and the independent comparison."""
        peer = _meter()
        before = bytes(peer.image)
        # Inject the discrepancy so a future PyGMC fix won't break this self-test.
        with patch.object(
            DeviceRFC1201, "get_usv_h", side_effect=[4.25, 1.0, 32.5]
        ) as convert:
            rc, events = _run(peer, "--check", "config.conversion")
        self.assertEqual(
            [call.kwargs["cpm"] for call in convert.call_args_list], [9137, 2873, 12932]
        )
        self.assertEqual(rc, 1)
        self.assertEqual(before, peer.image)
        self.assertEqual(
            [e["command"] for e in events if e["event"] == "send"], ["GETVER", "GETCFG"]
        )
        check = evidence.build(events)["checks"]["config.conversion"]
        result = check["comparisons"]["get_usv_h mismatches at stored points"]
        self.assertEqual(result["points_checked"], 3)
        self.assertEqual(
            result["observed"], [{"point": 2, "issue": "different_dose_rate"}]
        )
        self._check_private_points(events)

    def test_repeated_cpm(self):
        """Record division failures by point without dumping the input pair."""
        peer = _meter()
        struct.pack_into(">H", peer.image, 14, 9137)
        with patch.object(
            DeviceRFC1201, "get_usv_h", side_effect=ZeroDivisionError("private input")
        ):
            rc, events = _run(
                peer, "--check", "config.calibration", "--check", "config.conversion"
            )
        self.assertNotIn("private input", json.dumps(events))
        self.assertEqual(rc, 1)
        checks = evidence.build(events)["checks"]
        cpm, dose = checks["config.calibration"]["calibration_axes"]
        self.assertEqual(cpm["duplicate_points"], [2])
        self.assertEqual(dose["ascending_order"], [2, 1, 3])
        conversion = checks["config.conversion"]
        self.assertEqual(conversion["status"], "fail")
        result = conversion["comparisons"]["get_usv_h mismatches at stored points"]
        self.assertEqual(
            result["observed"],
            [{"point": point, "issue": "ZeroDivisionError"} for point in (1, 2, 3)],
        )
        self._check_private_points(events)

    def test_volatile_offsets(self):
        """Retain the changing byte locations across captures, without values."""
        peer = _meter()
        send = peer.write

        def reply(cmd):
            send(cmd)
            if cmd == b"<GETCFG>>":
                peer.image[75] += 1

        peer.write = reply
        rc, events = _run(peer, "--check", "config.stability")
        self.assertEqual(rc, 0)
        check = evidence.build(events)["checks"]["config.stability"]
        self.assertEqual(check["volatile_changes_by_offset"], {"75": 1})

    def test_bad_calibration(self):
        """A permutation cannot explain crossed pairs, ties or invalid values."""
        for value, key in (
            (8, None),
            (4.25, "duplicate_points"),
            (-1, "negative_points"),
            (math.nan, "nonfinite_points"),
            (math.inf, "nonfinite_points"),
        ):
            with self.subTest(value=value):
                peer = _meter()
                struct.pack_into("<f", peer.image, 16, value)
                rc, events = _run(peer, "--check", "config.calibration")
                self.assertEqual(rc, 1)
                report = evidence.build(events)
                json.dumps(report, allow_nan=False)
                check = report["checks"]["config.calibration"]
                self.assertEqual(check["status"], "fail")
                if key:
                    self.assertEqual(check["calibration_axes"][1][key], [2])

    def test_500_plus_curves(self):
        """A second tube starts a separate set of three calibration points."""
        peer = SimulatedSerial("600", 115200, 5)
        peer.version = "GMC-500+Re 2.44"
        for i in range(3):
            struct.pack_into(">I", peer.image, 391 + 4 * i, i + 1)
            struct.pack_into(">f", peer.image, 415 + 4 * i, i + 1)
        rc, events = _run(
            peer, "--check", "config.calibration", "--check", "config.conversion"
        )
        self.assertEqual(rc, 0)
        checks = evidence.build(events)["checks"]
        axes = checks["config.calibration"]["calibration_axes"]
        self.assertEqual(
            [axis["points"] for axis in axes], [[1, 2, 3]] * 2 + [[4, 5, 6]] * 2
        )
        self.assertEqual(checks["config.conversion"]["status"], "skip")

    def test_history_framing(self):
        """Count trailing bytes across all trials, keeping the first bad request."""
        peer = _meter()
        send = peer.write
        tails = iter((b"", b"!", b"!", b"!!"))

        def reply(cmd):
            send(cmd)
            if cmd.startswith(b"<SPIR"):
                peer.pending += next(tails)

        peer.write = reply
        rc, events = _run(peer, "--check", "fuzz.history", "--iterations", "4")
        self.assertEqual(rc, 1)
        check = evidence.build(events)["checks"]["fuzz.history"]
        wire = check["commands"]["SPIR"]
        self.assertEqual(
            wire["framing"], {"short": 0, "exact": 1, "one_extra": 2, "multiple_extra": 1}
        )
        self.assertTrue(
            all(r["expected_bytes"] == r["parser_bytes"] for r in wire["replies"])
        )
        self.assertEqual(check["first_failure"]["iteration"], 3)
        self.assertEqual(check["first_failure"]["start"], 2048)
        self.assertLessEqual(wire["min_read_ms"], wire["max_read_ms"])

    def test_history_reset(self):
        """The observer must leave extra SPIR bytes for the library to clear."""
        for stuck in (False, True):
            peer = _meter()
            send = peer.write

            def reply(cmd):
                send(cmd)
                if cmd.startswith(b"<SPIR"):
                    peer.pending += b"!"

            peer.write = reply
            if stuck:
                peer.reset_input_buffer = lambda: None
            rc, events = _run(peer, "--check", "fuzz.history", "--iterations", "3")
            self.assertEqual(rc, int(stuck))
            check = evidence.build(events)["checks"]["fuzz.history"]
            comparisons = check["comparisons"]
            self.assertEqual(
                comparisons["Pending bytes after SPIR reset"]["observed"], int(stuck)
            )
            if not stuck:
                self.assertEqual(check["commands"]["SPIR"]["framing"]["one_extra"], 3)
                self.assertEqual(comparisons["GETVER after SPIR"]["passed"], 1)

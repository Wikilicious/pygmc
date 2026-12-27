"""Build one reviewable JSON document from a completed local run."""

import json
import re
from collections import Counter

# Bump only when the report format changes. Test behavior has its own version.
SCHEMA_VERSION = 2


def _pick(event, *keys):
    return {key: event[key] for key in keys if key in event}


def _wire(result, event):
    """Count commands and the observed reply lengths, including trailing bytes."""
    command = event.get("command", "HEARTBEAT1")
    wire = result.setdefault("commands", {}).setdefault(command, {"sent": 0})
    if event["event"] == "send":
        wire["sent"] += 1
        return
    expected, received = event["expected_bytes"], event["received_bytes"]
    lengths = expected, received, event.get("parser_bytes", received)
    wire.setdefault("lengths", Counter())[lengths] += 1
    if "read_ms" in event:
        ms = event["read_ms"]
        wire["min_read_ms"] = min(ms, wire.get("min_read_ms", ms))
        wire["max_read_ms"] = max(ms, wire.get("max_read_ms", ms))
    if command == "SPIR":
        # Count pending bytes before PyGMC resets its buffers.
        delta = received - expected
        counts = wire.setdefault(
            "framing", {"short": 0, "exact": 0, "one_extra": 0, "multiple_extra": 0}
        )
        key = {0: "exact", 1: "one_extra"}.get(delta)
        counts[key or ("short" if delta < 0 else "multiple_extra")] += 1


def _compare(result, event):
    """Keep one example per assertion, preferring the first failure on a long run."""
    comparison = result.setdefault("comparisons", {}).setdefault(
        event["label"], {"passed": 0, "failed": 0}
    )
    if not comparison["failed"] and (not comparison["passed"] or not event["ok"]):
        comparison.update(
            _pick(
                event,
                "expected",
                "observed",
                "offset",
                "offsets",
                "attempts",
                "fields",
                "compared",
                "extra",
                "manager_problems",
                "points_checked",
                "samples",
                "wait_seconds",
            )
        )
    comparison["passed" if event["ok"] else "failed"] += 1
    for offset in event.get("volatile", []):
        result.setdefault("volatile_changes_by_offset", Counter())[str(offset)] += 1


def build(events):
    """Summarize a single run in bounded space, independent of the soak duration."""
    results = {}
    report = {"schema_version": SCHEMA_VERSION, "identity": None}
    trial = None
    for event in events:
        kind = event["event"]
        if kind == "run":
            report.update(
                _pick(
                    event,
                    "validation_tests_version",
                    "source",
                    "source_sha256",
                    "python",
                    "pyserial",
                )
            )
            report["started_utc"] = event["time"]
            report["pygmc_version"] = event["version"]
            report["parameters"] = event["options"]
            results = {name: {"status": "not-run"} for name in event["plan"]}
        elif kind == "identity":
            report["identity"] = _pick(
                event,
                "version",
                "getver_hex",
                "device",
                "protocol",
                "layout",
                "auto_layout",
                "layout_bytes",
            )
        elif kind == "summary":
            report["summary"] = _pick(event, "results", "unrun", "elapsed_s", "exit_code")
        elif kind == "aborted":
            report["aborted"] = event["reason"]
        elif event.get("check") in results:
            result = results[event["check"]]
            if kind == "start":
                trial = None
                result.update(
                    _pick(
                        event,
                        "category",
                        "group",
                        "basis",
                        "risk",
                        "duration",
                        "description",
                    )
                )
            elif kind == "result":
                result.update(_pick(event, "status", "elapsed_s"))
                if event["reason"]:
                    result["reason"] = event["reason"]
                if trial and event["status"] in ("fail", "error"):
                    result.setdefault(
                        "first_failure", dict(trial, reason=event["reason"])
                    )
            elif kind == "warning":
                result.setdefault("warnings", []).append(
                    _pick(event, "code", "message", "target")
                )
            elif kind in ("send", "reply", "stream_reply"):
                _wire(result, event)
            elif kind == "comparison":
                _compare(result, event)
            elif kind == "field":
                # Never export stored field values, even if a future layout moves them.
                result.setdefault("fields", {})[event["name"]] = _pick(
                    event, "offset", "size", "encoding", "writable", "ok"
                )
            elif kind == "history_timestamp":
                result.setdefault("history_timestamps", []).append(
                    _pick(
                        event,
                        "layout",
                        "selected",
                        "offset",
                        "state",
                        "invalid_components",
                    )
                )
            elif kind == "calibration_axis":
                result.setdefault("calibration_axes", []).append(
                    _pick(
                        event,
                        "axis",
                        "points",
                        "offsets",
                        "encoding",
                        "ascending_order",
                        "duplicate_points",
                        "negative_points",
                        "nonfinite_points",
                    )
                )
            elif kind == "observation":
                result.setdefault("observations", []).append(
                    _pick(event, "question", "answer")
                )
            elif kind == "restoration":
                result["restoration"] = _pick(
                    event, "setting", "verified", "acknowledged", "other", "volatile"
                )
            elif kind in ("sample", "trial", "heartbeat"):
                result[kind + "_count"] = result.get(kind + "_count", 0) + 1
                if kind == "trial":
                    trial = _pick(
                        event,
                        "iteration",
                        "getter",
                        "pause_ms",
                        "start",
                        "length",
                        "mutation",
                        "offset",
                        "size",
                    )
            elif kind in ("sample_failure", "trial_failure"):
                failure = _pick(event, "number", "iteration", "reason")
                if kind == "trial_failure" and trial:
                    failure.update(trial)
                result.setdefault("first_failure", failure)
    for result in results.values():
        for wire in result.get("commands", {}).values():
            if "lengths" in wire:
                wire["replies"] = [
                    {
                        "expected_bytes": expected,
                        "received_bytes": received,
                        "parser_bytes": parsed,
                        "count": n,
                    }
                    for (expected, received, parsed), n in wire.pop("lengths").items()
                ]
    report["checks"] = results
    report["complete"] = (
        "summary" in report
        and "aborted" not in report
        and report["summary"]["exit_code"] in (0, 1)
        and all(
            r["status"] in ("pass", "warn", "fail", "skip", "error")
            for r in results.values()
        )
    )
    return report


def save(log, directory):
    """Only real, identified, finished runs belong in the tracked evidence folder."""
    with log.open(encoding="utf-8") as file:
        report = build(json.loads(line) for line in file)
    path = log.with_suffix(".json")
    if report["source"] == "hardware" and report["identity"] and report["complete"]:
        version = re.sub(r"[^A-Za-z0-9.+-]+", "-", report["identity"]["version"]).strip(
            "-"
        )
        directory.mkdir(exist_ok=True)
        path = directory / f"{version}-{log.stem}.json"
    data = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)
    with path.open("x", encoding="utf-8") as file:
        file.write(data + "\n")
    return path

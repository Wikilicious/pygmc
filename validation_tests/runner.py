"""Validate a USB meter and generate a shareable JSON report for PyGMC."""

import argparse
import hashlib
import json
import logging
import math
import platform
import time
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import serial

import pygmc
from pygmc.connection import BAUDRATES, get_all_usb_devices, get_gmc_usb_devices

from . import __version__, evidence
from .cases import CASES, DURATIONS
from .link import LAYOUTS, Meter, MismatchError, StopRunError, UnsupportedError
from .simulator import PROFILES, SimulatedSerial

HERE = Path(__file__).resolve().parent
CATEGORIES = {case.category for case in CASES}
GROUPS = {case.group for case in CASES} - CATEGORIES


def _parser():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--version", action="version", version=f"validation_tests {__version__}"
    )
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--port", help="USB port, or auto for a single PyGMC USB match")
    inputs.add_argument("--simulate", choices=PROFILES, help="Synthetic USB peer")
    inputs.add_argument(
        "--list", action="store_true", help="List cases without opening USB"
    )
    inputs.add_argument("--ports", action="store_true", help="List ports without probing")
    parser.add_argument("--baudrate", type=int, default=115200, choices=BAUDRATES)
    parser.add_argument(
        "--timeout", default=5.0, type=float, help="Serial timeout in seconds"
    )
    parser.add_argument("--expect-version", help="Stop unless GETVER matches this text")
    parser.add_argument(
        "--tag", help="Optional non-sensitive label for the local log only"
    )
    parser.add_argument("--layout", choices=LAYOUTS, help="Explicit ConfigManager layout")
    parser.add_argument(
        "--check",
        metavar="ID",
        choices=[c.name for c in CASES],
        action="append",
        help="Exact ID from --list, repeatable. Overrides default quick tier",
    )
    parser.add_argument(
        "--category",
        choices=sorted(CATEGORIES | GROUPS),
        action="append",
        help="Select interaction types and/or subject groups. Repeat to combine.",
    )
    parser.add_argument(
        "--basis", choices=["expected", "assumed", "inferred"], action="append"
    )
    parser.add_argument("--risk", choices=["safe", "risky", "all"], help="Default safe")
    parser.add_argument(
        "--allow-risky", action="store_true", help="Acknowledge state changes"
    )
    duration = parser.add_mutually_exclusive_group()
    duration.add_argument(
        "--duration", choices=DURATIONS, action="append", help="Exact tier"
    )
    duration.add_argument(
        "--max-duration", choices=DURATIONS, help="Include shorter tiers"
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--iterations", type=int, default=24, help="Trials per fuzz check"
    )
    parser.add_argument("--verbose", action="store_true", help="Echo JSON events")
    return parser


def _filters(args):
    requested = set(args.category or ())
    categories = requested & CATEGORIES
    groups = requested & GROUPS
    if not categories and not args.list and not args.check:
        categories = {"read-only", "local"}
    risk = args.risk or ("all" if args.list or args.allow_risky else "safe")
    tiers = args.duration
    if args.max_duration:
        tiers = DURATIONS[: DURATIONS.index(args.max_duration) + 1]
    elif not (tiers or args.check or args.list):
        tiers = ["quick"]
    return categories, groups, risk, tiers


def select(args):
    """Intersect interaction types, subjects, duration, risk and specific checks."""
    categories, groups, risk, tiers = _filters(args)
    return [
        c
        for c in CASES
        if (not args.check or c.name in args.check)
        and (not categories or c.category in categories)
        and (not groups or c.group in groups)
        and (not args.basis or c.basis in args.basis)
        and (not tiers or c.duration in tiers)
        and risk in ("all", c.risk)
    ]


def _fingerprint():
    # Same package version can cover many different local, uncommitted edits.
    fingerprint = hashlib.sha256()
    for folder in (HERE.parent / "pygmc", HERE):
        for path in sorted(folder.rglob("*.py")):
            fingerprint.update(path.relative_to(HERE.parent).as_posix().encode())
            fingerprint.update(path.read_bytes())
    return fingerprint.hexdigest()


class Report:
    """Flush every event so an interrupted day-long run still has useful evidence."""

    def __init__(self, file, verbose):
        """Track one active check, with a separate final result per case."""
        self.file = file
        self.verbose = verbose
        self.check = None
        self.counts = Counter()
        self.warnings = []
        self.started = time.monotonic()

    def event(self, event, **details):
        """Emit JSON-safe metadata. Raw frames and arbitrary exception text stay private."""
        record = dict(
            time=datetime.now(timezone.utc).isoformat(),
            event=event,
            check=self.check,
            **details,
        )
        line = json.dumps(record, allow_nan=False)
        print(line, file=self.file, flush=True)
        if self.verbose:
            print(line, flush=True)

    def warn(self, code, message, target):
        """Flag an interpretation for review and continue checking the same reply."""
        self.warnings.append(message)
        self.event("warning", code=code, message=message, target=target)

    def run(self, meter, case):
        """Finish each check individually. Abort on interruptions or connection loss."""
        self.check = case.name
        self.warnings.clear()
        self.event(
            "start",
            category=case.category,
            group=case.group,
            risk=case.risk,
            basis=case.basis,
            duration=case.duration,
            description=case.description,
        )
        print(f"{case.name} ... ", end="", flush=True)
        start = time.monotonic()
        status, reason = "pass", ""
        try:
            case.run(meter)
            if self.warnings:
                status, reason = "warn", " ".join(self.warnings)
        except MismatchError as exc:
            status, reason = "fail", str(exc)
        except UnsupportedError as exc:
            status, reason = "skip", str(exc)
        except KeyboardInterrupt:
            status = "interrupted"
            raise
        except (StopRunError, OSError, EOFError) as exc:
            status, reason = "error", _reason(exc)
            raise
        except Exception as exc:
            status, reason = "error", _reason(exc)
        finally:
            elapsed = round(time.monotonic() - start, 3)
            self.event("result", status=status, reason=reason, elapsed_s=elapsed)
            self.counts[status] += 1
            self.check = None
            print(f"{status.upper()}  {reason}", flush=True)


def _reason(exc):
    if isinstance(exc, StopRunError):
        return str(exc)
    if isinstance(exc, serial.SerialException):
        return "Serial error. Check port, permissions, connection and baud rate."
    if isinstance(exc, EOFError):
        return "Operator input unavailable. Check meter settings."
    # ConfigManager and pyserial exceptions may contain actual field values.
    return type(exc).__name__


def _open(args):
    if args.simulate:
        return SimulatedSerial(args.simulate, args.baudrate, args.timeout)
    port = args.port
    if port == "auto":
        matches = get_gmc_usb_devices(include_links=False)
        if len(matches) != 1:
            raise StopRunError("Expected one USB match. Use --ports and specify --port.")
        port = matches[0].device
    print(f"Opening {port} at {args.baudrate} baud", flush=True)
    return serial.Serial(
        port, args.baudrate, timeout=args.timeout, write_timeout=args.timeout
    )


def execute(args, cases, report):
    """Use a single serial connection for the run, closed on every exit path."""
    # Don't include port paths, free text, or an unverified GETVER argument.
    options = {
        key: getattr(args, key)
        for key in (
            "baudrate",
            "timeout",
            "layout",
            "category",
            "check",
            "basis",
            "risk",
            "allow_risky",
            "duration",
            "max_duration",
            "seed",
            "iterations",
            "simulate",
            "verbose",
        )
    }
    options.update(
        port=(
            "simulated"
            if args.simulate
            else "auto" if args.port == "auto" else "explicit"
        ),
        version_pinned=bool(args.expect_version),
        effective_categories=sorted({case.category for case in cases}),
        effective_groups=sorted({case.group for case in cases}),
        effective_risks=sorted({case.risk for case in cases}),
        effective_durations=[
            tier for tier in DURATIONS if any(c.duration == tier for c in cases)
        ],
    )
    report.event(
        "run",
        source="simulation" if args.simulate else "hardware",
        validation_tests_version=__version__,
        version=pygmc.__version__,
        local_tag=args.tag,
        source_sha256=_fingerprint(),
        python=platform.python_version(),
        pyserial=serial.VERSION,
        options=options,
        plan=[c.name for c in cases],
    )
    exit_code = 0
    try:
        with closing(_open(args)) as stream:
            meter = Meter(stream, args, report)
            for case in cases:
                report.run(meter, case)
    except KeyboardInterrupt:
        report.event("interrupted")
        print("Interrupted.")
        exit_code = 130
    except Exception as exc:
        report.event("aborted", reason=_reason(exc))
        print(f"Stopped. {_reason(exc)}")
        exit_code = 2
    if not exit_code:
        if report.counts["fail"] or report.counts["error"]:
            exit_code = 1
        elif not (report.counts["pass"] or report.counts["warn"]):
            exit_code = 2
    unrun = len(cases) - sum(report.counts.values())
    report.event(
        "summary",
        results=dict(report.counts),
        unrun=unrun,
        elapsed_s=round(time.monotonic() - report.started, 3),
        exit_code=exit_code,
    )
    print("  ".join(f"{k}={v}" for k, v in report.counts.items()), f" unrun={unrun}")
    return exit_code


def main(argv=None):
    """List without hardware, or opt into a bounded set of USB checks."""
    parser = _parser()
    args = parser.parse_args(argv)
    # PyGMC debug logs may include the entire configuration or serial number.
    logging.disable(logging.CRITICAL)
    if args.ports:
        ports = get_all_usb_devices(include_links=False)
        if not ports:
            print("No serial ports found.")
        for port in ports:
            print(
                port.device,
                (
                    f"{port.vid:04X}:{port.pid:04X}"
                    if port.vid is not None and port.pid is not None
                    else ""
                ),
            )
        return 0
    cases = select(args)
    if not cases:
        parser.error("No matching checks. Review --list, --duration and --allow-risky.")
    if args.list:
        for case in cases:
            print(
                f"{case.name:<24} {case.category:<10} {case.risk:<6} {case.duration:<7} "
                f"{case.basis:<9} {case.description}"
            )
        return 0
    if not (args.port or args.simulate):
        parser.error("Choose --list, --ports, --port PORT or --simulate PROFILE.")
    if not math.isfinite(args.timeout) or not 0 < args.timeout <= 120:
        parser.error("--timeout must be positive and at most 120 seconds.")
    if not 1 <= args.iterations <= 10000:
        parser.error("--iterations must be between 1 and 10000.")
    if args.allow_risky and args.port == "auto":
        parser.error("--allow-risky requires an explicit port or simulation.")
    if any(case.risk == "risky" for case in cases) and not args.allow_risky:
        parser.error("Risky checks require --allow-risky.")
    if args.check and set(args.check) != {case.name for case in cases}:
        parser.error("Some explicit checks are excluded by the other filters.")
    folder = HERE / "runs"
    folder.mkdir(mode=0o700, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    path = folder / f"{stamp}-{args.simulate or 'usb'}.jsonl"
    print(
        f"validation_tests {__version__} using PyGMC {pygmc.__version__} from {pygmc.__file__}"
    )
    print(
        f"{'SIMULATION' if args.simulate else 'USB'}  {len(cases)} checks  {path}",
        flush=True,
    )
    with path.open("x", encoding="utf-8") as file:
        code = execute(args, cases, Report(file, args.verbose))
    output = evidence.save(path, HERE / "evidence")
    if output.parent == folder:
        print(f"Local report saved to {output}")
    else:
        print(f"Review this hardware report for submission\n{output}")
    return code

# PyGMC hardware validation

Run these checks with a GMC meter connected over USB. The runner imports
PyGMC from this checkout and prints its path. It uses the project's existing
pyserial dependency. Start a fresh process after changing the code.

## Contribute a run

1. Close other clients, stop any active heartbeat and connect one meter.
2. Run the following from the repository root. Substitute your port and
   baud rate. Use `COM3` or the appropriate serial path on your system.

```sh
python -B validation_tests --version
python -B validation_tests --ports
python -B validation_tests --list
python -B validation_tests --port /dev/ttyUSB0 --baudrate 57600 --category read-only --max-duration minute
```

3. Review the **single JSON file** printed at the end under
   [evidence/](evidence/). Submit that file in a pull request. A completed
   run with a failed assertion is useful evidence too. Keep the failed
   checks in the report and mention any relevant circumstances in the PR.

The example includes one minute of monitoring plus the individual checks
and two sets of randomized USB reads. For a quicker run, omit
`--max-duration minute`. Most 500/600 meters use the default 115200 baud.
The serial timeout defaults to five seconds. At lower speeds, allow time
for the entire reply with `--timeout 10`. Pin a repeat run to an expected
firmware with `--expect-version 'GMC-300SRe 1.14'`.

`--ports` and `--list` do not send any commands. For safe checks,
`--port auto` accepts exactly one adapter matching PyGMC's USB identifiers.
Other electronics can use the same adapter. Pick an explicit port if unsure.
The runner listens for unsolicited traffic before issuing GETVER. It stops
on unexpected traffic, an unrecognized reply, a firmware mismatch or serial
connection loss. It never tries another port or disables an existing stream.

## Interaction categories

| `--category` | What happens |
| --- | --- |
| `read-only` | Query the device and check its replies, configuration, history reads and stability. |
| `local` | Read fresh GETCFG images, then exercise edits, rejected values, reset and fuzzing in memory only. |
| `human` | Ask the operator for independent observations. A separate risky check asks them to change and restore the count LED. |
| `write` | Send control commands, check the resulting stream or GETCFG response and verify cleanup. Requires explicit opt-in. |

By default the runner selects quick, safe `read-only` and `local` checks.
An explicit interaction category or check ID is needed for prompts and
writes. Risky checks also require `--allow-risky` and an explicit port.
Use `--list` with filters to preview the plan. Listing includes every
risk and duration by default.

### Operator observations

```sh
python -B validation_tests --port COM3 --category human --max-duration minute
```

Read the meter menu independently. Enter `on`, `off` or `skip` at each
prompt. The runner compares LED and speaker answers with its own decoded
GETCFG values. The timed backlight check asks you to wake the screen and
observe it again after the inferred timeout plus two seconds. Use it only
if timed backlighting is already enabled. It skips timeouts outside 1–60
seconds and layouts without that field. A blank answer or unavailable
observation counts as a skip.

### State changes

Use a bench meter you can inspect and restore. The speaker test can
temporarily mute audio. Avoid these checks while relying on the meter
for alerts. A disconnected cable or power loss may prevent cleanup.

```sh
python -B validation_tests --port COM3 --category write --allow-risky
python -B validation_tests --port COM3 --check config-edit.led --allow-risky
```

* `device.heartbeat` starts a stream, compares five decoded samples with
  their wire bytes, closes the PyGMC generator to send HEARTBEAT0, checks
  for silence and repeats GETVER.
* `config-edit.speaker` applies to supported RFC1801 GMC-500/600 models
  with their automatic layout. It reads the initial speaker setting, sends
  SPEAKER0 or SPEAKER1, checks the AA acknowledgement and reads GETCFG again.
  It expects only the speaker offset to change apart from volatile fields.
  It sends the original setting in a cleanup block and verifies a third image.
  This tests immediate readback. Persistence across a reboot remains unknown.
* `config-edit.led` is a guided `human` check. Verify the displayed setting,
  change only the count LED using the menu, save, and restore it when prompted.
  The runner compares three GETCFG captures.

If cleanup is interrupted, check the original setting on the meter and
stop any leftover heartbeat. The runner aborts if it cannot verify
restoration. The command allowlist in `link.py` excludes EEPROM erasure,
whole-image writes, key presses, power, alarm, Wi-Fi and clock changes.

## Choose a subset

```sh
python -B validation_tests --list --basis inferred
python -B validation_tests --port COM3 --category read-only --category config
python -B validation_tests --port COM3 --check device.cpm --check device.revision
python -B validation_tests --port COM3 --category fuzz --max-duration minute --seed 42 --iterations 50
python -B validation_tests --port COM3 --category soak --duration hour
python -B validation_tests --port COM3 --check soak.day
```

* `--category` also accepts subject groups `device`, `config`, `config-edit`,
  `fuzz` and `soak`. Multiple interaction types combine, as do multiple
  subjects. A subject narrows the selected interaction types.
* `--risk safe|risky|all` filters risk. Only `--allow-risky` authorizes
  risky checks. Authorization alone never selects a write or human check.
* `--basis expected|assumed|inferred` separates protocol and API contracts
  from plausible invariants and interpretations of particular layouts.
* `--duration quick|minute|hour|day` selects an exact tier.
  `--max-duration` includes shorter tiers too. `--check` selects an exact
  ID and bypasses the default quick tier. Repeat a filter to include
  several choices within that filter.
* `--layout S1` tries a competing interpretation of the same bytes.
  `config.layout` still evaluates automatic inference. Direct GETCFG
  checks can run even if PyGMC has no matching device class.
* The minute, hour and day soaks sample identity, CPM and available config
  every 5, 30 and 300 seconds respectively. Keep the host awake. Selecting
  all tiers runs the three soaks sequentially. Timeouts, fuzz iterations
  and operator prompts can extend the estimated durations.

## Interpret a result

Device getters are checked against the same replies received by PyGMC.
A 100 ms idle window detects trailing bytes after each fixed-size read.
`device.revision` separately evaluates the reported two-byte to four-byte
CPM/CPS transition on the GMC-500+ at Re 1.18.

The config checks examine layout size, field encodings, bounds, redaction,
calibration ordering, baud rate, agreement with the legacy decoder and
stability. History pointers, timestamps and maximum CPM may change while
connected. A valid stored code alone cannot establish a field's meaning.
An assumption can fail even when PyGMC decodes the bytes correctly.

### Findings for maintainers

The suite records a `warn` when an observation challenges a specific
assumption about firmware. The report keeps the warning even if another
problem makes the same check fail. Look at the individual comparisons and
the warning's `target` when deciding what to investigate.

* `config.fields` checks six numeric fields from `saved_year` through
  `saved_second` independently of the live `device.datetime` clock. The
  report separately records whether the bytes could form a calendar date
  assuming a year offset of 2000. Automatic S1 and S2 runs examine both
  offsets 70 and 72 in the same image. If the proposed S2 date at 72 is
  implausible, the suite warns about the offset and keeps the selected
  layout. The six fields still pass as bytes. Other invalid fields still fail.
* `config.calibration` reports the one-based slots in ascending order for
  each axis. For example, `[2, 1, 3]` on both axes describes pairs that
  increase together when read in that order. This warns about storage order.
  Different orders, ties, negative values and nonfinite values fail the
  assumed curve check. On a six-point GMC-500+ each tube is checked separately.
* `config.conversion` feeds each stored CPM into `get_usv_h()` and compares
  the result with the paired dose rate. It uses one fresh GETCFG response
  for both decoders and skips incompatible layouts. It currently covers
  automatic three-point layouts. A mismatch identifies the slot to inspect
  in `BaseDevice._set_usv_calibration` and the device's conversion method.
  This tests consistency within PyGMC. It cannot establish which points
  the meter uses for its display.

Fuzzing varies getter order and pauses, and tries 1–64 byte SPIR reads near
page boundaries and flash limits. For SPIR, the observer waits 100 ms and
counts pending bytes without reading them. It accepts one extra byte,
checks that PyGMC leaves the input buffer empty, then verifies GETVER
after the final trial without first clearing the port. The pause gives the
adapter time to deliver late bytes and changes the timing of the reset.
Malformed or mutated config images stay in memory.
Reuse the recorded seed, iteration count, Python version and checkout to
reproduce the choices on the same model.

Detailed UTC events go to ignored `runs/*.jsonl` logs. Use `--verbose` to
echo them, or `--tag bench-1` for a local label. Inspect the check's
`trial`, `send`, `reply`, `field` and `comparison` events for a failure.
Each event is flushed immediately. Ctrl-C closes the port and preserves the
events so far. Simulations, aborted runs and all-skip runs keep their JSON
reports under `runs/` too.

Exit codes are `0` for at least one pass or warning and no failures or errors,
`1` for failed checks or check errors, `2` for invalid options, an aborted
session or only skips, and `130` for Ctrl-C.

## Verify the runner offline

```sh
python -B validation_tests --simulate 300s
python -B validation_tests --simulate 500 --category write --allow-risky
python -B validation_tests --simulate 500 --category human
python -B validation_tests --simulate 500-early --check device.cpm --check device.revision
python -B -m unittest validation_tests.selftest validation_tests.test_evidence validation_tests.test_findings
```

The synthetic peer uses the real PyGMC client. The early 500+ and 600
profiles intentionally expose disagreements with the current client.
The human observation prompts also work in simulation. The self-tests
use a virtual clock for long schedules. CLI soaks run in real time.

Register new checks in `cases.py`. Use `meter.expect()` with safe-to-log
comparisons, `meter.report.warn()` for reviewable findings and
`UnsupportedError` for unavailable features. Bump the suite
version in `__init__.py` when changing checks or defaults. Bump
`SCHEMA_VERSION` in `evidence.py` when the JSON format changes.

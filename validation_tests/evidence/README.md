# Hardware reports

[Run the validator](../README.md) and contribute one generated JSON file per
completed hardware run. Keep the generated filename so reports for the same
model and firmware coexist. Submit only the report you reviewed. Leave local
JSONL logs, dumps, serial numbers and screenshots containing credentials out
of the pull request.

## Review checklist

* Confirm `source` is `hardware` and `complete` is true. Failed comparisons
  are valuable. Read `summary` and check individual warnings, failures and skips.
* Verify `identity.version` matches the meter's GETVER response. The
  `identity.getver_hex` string preserves the exact bytes including spaces,
  case, suffixes and any trailing NUL or line endings. Decode it with
  `bytes.fromhex(report["identity"]["getver_hex"])`.
* Check `auto_layout` and `layout` in `identity`. The latter is the layout
  used for testing and may reflect an override. Device and protocol names
  indicate which PyGMC classes handled the requests.
* Compare `validation_tests_version`, `pygmc_version`, `source_sha256` and
  `parameters` before grouping results. The fingerprint covers Python source
  in both packages. The schema version describes the JSON format.
* Under `checks`, each ID records its basis, category, outcome, command
  counts and reply lengths where applicable. Repeated comparisons count
  passes and failures and retain the first failure or a successful example.
  Human observations give the choices the operator supplied. Review
  restoration results for any setting change.

## Reading schema 2

The development series starts at suite version `0.1.0`. An earlier run
was labeled `1.0.0` under schema 1. Keep original reports unchanged and
use `started_utc` to put them in chronological order.

* A `warn` check contains a stable warning code and a PyGMC target to review.
  The [interpretation guide](../README.md#findings-for-maintainers) describes
  the individual checks. Inspect `warnings` on failed checks as well.
* `history_timestamps` records the candidate layout, byte offset and invalid
  component names. `calibration_axes` records offsets, storage formats and
  slot order. Neither includes the stored values. Check `config.conversion`
  for any slot where the client disagrees with the stored pair.
* Compare `expected_bytes`, `parser_bytes` and `received_bytes` for each
  command. The last count includes any extra bytes observed. Read times
  measure the initial read in milliseconds, excluding the trailing-byte
  observation window. `fuzz.history` counts SPIR frames by length difference
  under `commands.SPIR.framing`.
* A fuzz failure includes the first failing trial's parameters where
  available. `volatile_changes_by_offset` counts comparisons where each
  volatile byte differed from the reference image. During a soak the
  reference is the initial capture, so repeated differences can reflect
  one persistent change.

The report can include timestamps, numeric device measurements, selected
menu states, changed offsets and operator observations. It excludes raw
configuration data, config text, device serial numbers, history contents,
local port paths and free-form run labels. Inspect the file before sharing.

A report documents one observed run. A `local` pass concerns in-memory
behavior. An `assumed` or `inferred` check tests a hypothesis. These
results do not establish measurement accuracy or validate every byte of a
firmware layout.

## GMC-300S Re 1.14 at 57600 baud

The [initial run](GMC-300SRe-1.14-20261227T030115.590330Z-usb.json) flagged
the saved timestamp and CPM order. The
[follow-up run](GMC-300SRe-1.14-20261227T031403.398941Z-usb.json) tested
both interpretations and the PyGMC conversion on the same meter. A
[separate session](GMC-300SRe-1.14-20261227T031720.353862Z-usb.json)
repeated the five relevant checks after changes to the offline tests.
Those changes explain the different source fingerprints.

| Observation | What to review in PyGMC |
| --- | --- |
| The live clock passed. The S1 candidate at 70 had an invalid month. The S2 candidate at 72 had an invalid month, day and minute. | Keep [ConfigS2.saved_year through saved_second](../../pygmc/config/specs/gmc300.py) tentative. Earlier reports group these bytes as `datetime` or `saved_datetime`. Compare offsets before and after a known history save before choosing a location. |
| Both axes increased in slot order 2, 1, 3. The two decoders agreed on the pairs. Only slot 2 differed in `get_usv_h()`. | [BaseDevice._set_usv_calibration](../../pygmc/devices/device.py) skips a descending CPM segment. [DeviceRFC1201.get_usv_h](../../pygmc/devices/device_rfc1201.py) uses the first segment covering the input. Check how the meter treats slot 2 before changing interpolation. |
| All 24 SPIR replies had one extra byte. The input buffer was empty after all 24 resets. The next GETVER matched. | Keep regression coverage for [BaseDevice._read_history_position](../../pygmc/devices/device.py). The test observes the buffer for 100 ms before reset. |

Reproduce the synthetic cases with `python -B -m unittest validation_tests.test_findings`.

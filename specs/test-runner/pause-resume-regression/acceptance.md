# Pause and resume regression — acceptance

## Functional behavior

- **TR-PAUSE-RESUME-AC-01:** Normal pause reaches safe-off without faults, holds
  cumulative work and 1m hashrate history steady while keeping cooling active,
  and normal resume restores healthy mining across all reported ASICs.
- **TR-PAUSE-RESUME-AC-02:** Pausing during the cold-boot startup window reaches
  safe-off with no hardware fault or error `asic_status`, and resuming restores
  healthy mining with active pool work (`workReceived > 0`).
- **TR-PAUSE-RESUME-AC-03:** A clean software restart recovers healthy mining
  without faults.
- **TR-PAUSE-RESUME-AC-04:** When cold-boot resume leaves the miner idle (zero
  hashrate or zero pool work) or a fault is latched, the regression fails cleanly.

## Interfaces and compatibility

- **TR-PAUSE-RESUME-AC-05:** Read-only device profiles fail before any `POST`
  request is issued, and `module-catalog.v1.json` validates all declared options.

## Quality attributes

- **TR-PAUSE-RESUME-AC-06:** Evidence written to `pause-resume-regression.json`
  contains only sanitized telemetry fields and respects all configured timeouts.

## Verification evidence

- Unit tests in `tests/unit/test_pause_resume_regression.py` and
  `tests/unit/test_module_catalog.py`.
- Live HIL run on Bonanza 1004 (`v2.15.2rc0-160-g08bed1bf`).

## Acceptance rule

All unit tests, specification integrity checks, and Bonanza 1004 HIL verification
must pass with verified clean-state restoration.

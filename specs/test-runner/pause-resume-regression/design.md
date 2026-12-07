# Pause and resume regression — design

## Components and responsibilities

| Component | Responsibility | Implementation pointer |
|---|---|---|
| E2E regression suite | Ordered normal pause/resume, cold-boot pause/resume, and restart checks | `tests/e2e/test_pause_resume_regression.py` |
| Unit regression tests | Fake-device happy path, cold-boot stuck failure, fault latch, and read-only guard | `tests/unit/test_pause_resume_regression.py` |
| Catalog entry | Bounded portable options for gate configuration | `src/miner_testcode/module-catalog.v1.json` |

## Interfaces and contracts

### CLI

Selected through standard `miner-test --config <profile>` with
`pattern = "test_pause_resume_regression.py"`.

### Configuration

Reads `[tests.pause_resume_regression]` options: `min_hashrate_ghs`,
`pause_timeout`, `resume_timeout`, `cold_boot_window_seconds`,
`pause_hold_seconds`, `require_accepted_share`, and `accepted_share_timeout`.

### Environment

None beyond standard runner environment variables.

### Python API

`PauseResumeRegressionTest` subclasses `MinerTestCase` with
`class_scoped_lifecycle = True` and `required_capabilities = {API, MINING_STATE}`.

### HTTP or external protocols

Uses AxeOS `GET /api/system/info` and `POST /api/system/{pause,resume,restart}`
through the serialized device API adapter.

### Files, artifacts, payloads, and persistent state

Writes sanitized stage telemetry to `pause-resume-regression.json` in the test
artifact directory; does not persist pool credentials or private addresses.

## Contract constraints

### Required invariants

- Reject `read_only` devices before issuing any `POST`.
- Never mutate pool or tuning settings.
- Fail immediately if `hardware_fault`, `power_fault`, `overheat_mode`, or a
  fault lifecycle is reported.
- Verify safe-off (`miningPaused`, zero hashrate, discharged core voltage when
  reported) before restarting or asserting pause stability.

### Forbidden behavior

- Do not bypass `MinerTestCase` baseline snapshot and clean-state restore.
- Do not write unredacted coordinates or secrets into artifacts.

## Data and state

Class-scoped `_evidence` accumulates sanitized snapshots across the three ordered
cases and flushes once in `tearDownClass` before `asyncTearDown` restores state.

## Control and data flow

1. `setUpClass` initializes the device lifecycle and captures the clean baseline.
2. `test_01_normal_pause_and_resume` verifies running pause/resume and frozen work counters.
3. `test_02_cold_boot_pause_and_resume` restarts, catches the cold-boot window, pauses, verifies no fault, resumes, and requires active mining and pool work.
4. `test_03_clean_restart_recovers_mining` verifies clean restart recovery.
5. `tearDownClass` writes evidence and restores the captured baseline.

## Failure and recovery

An earlier ordered case failure skips subsequent cases cleanly without hiding
the root cause; class-scoped cleanup still runs clean-state restore.

## Compatibility and migration

Additive E2E module and v1 catalog entry; existing modules and profiles are
unaffected.

## Resource and operational constraints

All waits are strictly bounded by configured timeouts and serialized through
`HttpApiInterface`.

## Relationships to other feature slices

| Related feature | Relationship |
|---|---|
| [Lifecycle and cleanup](../lifecycle-and-cleanup/SPEC.md) | Owns baseline capture and clean-state restoration. |
| [ESP-Miner device adapters](../esp-miner-device-adapters/SPEC.md) | Supplies serialized AxeOS API calls and Bonanza/Gamma identity checks. |
| [Module catalog](../module-catalog/SPEC.md) | Exposes bounded portable options for this module. |

## Verification approach

Fake-device unit tests cover all three ordered cases, the stuck-idle cold-boot
regression, fault-latch failure, and read-only rejection; HIL verification runs
against Bonanza 1004.

# Pause and resume regression

Verify normal mining pause/resume, pausing during cold-boot startup without
stranding worker tasks or latching a fault, and clean software restart recovery.

- **Lifecycle:** supported
- **Owner:** test-runner maintainers
- **Last reconciled:** 2026-12-07
- **Spec ID:** TR-PAUSE-RESUME

[Intent](intent.md) · [Acceptance](acceptance.md) · [Design](design.md) ·
[Risks](risks.md)

## Changelog

- 2026-12-07: Added `tests/e2e/test_pause_resume_regression.py` covering normal
  pause/resume, cold-boot pause recovery (ESP-Miner PR #2043), and software
  restart recovery, with unit tests and Bonanza 1004 HIL verification.

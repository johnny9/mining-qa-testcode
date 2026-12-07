# Pause and resume regression — intent

## Problem

ESP-Miner devices start their HTTP API and power-management task before cold-boot
ASIC initialization completes. Pausing during startup or running mining must
reach safe-off cleanly without latching a false hardware fault, and resuming must
restore full mining and pool work without requiring a reboot.

## Why it matters

A silent cold-boot pause failure leaves the ASIC rails energized with zero
hashrate, no Stratum connection, and no fault shown in AxeOS until a manual
reboot. Automated hardware regression coverage catches this across firmware
changes.

## Stakeholders

- Firmware maintainers validating ESP-Miner startup, pause, and power-management changes.
- Lab operators running repeatable hardware gates on Bonanza and Bitmain devices.

## Desired outcome

One deterministic, class-scoped E2E regression suite that verifies normal
pause/resume, cold-boot pause/resume, and software restart recovery while leaving
device settings untouched and clean-state restoration guaranteed.

## Primary flow

1. Confirm healthy mining baseline, pause to safe-off, verify frozen counters and
   active cooling, then resume and verify mining recovery.
2. Pause and restart, catch the cold-boot HTTP window, pause during startup,
   verify fault-free safe-off, then resume and verify full mining and pool work.
3. Pause and perform a clean software restart, verifying healthy mining recovery.

## Alternate and failure flows

- Read-only device profile: fail before sending any write endpoint.
- Hardware/power/overheat fault at any poll: fail immediately with fault detail.
- Unrecovered idle state after resume: fail on timeout with sanitized last snapshot.

## Non-goals

- Modifying pool configuration or running a local fake Stratum server.
- Injecting physical hardware trip faults over external lab equipment.

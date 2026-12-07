# Pause and resume regression — risks

## Scope

### In

- Normal running pause/resume, cold-boot pause/resume, and software restart
  recovery over the AxeOS HTTP API.

### Out

- Pool reconfiguration, fake Stratum protocol verification, OTA flashing, and
  physical hardware trip-pin fault injection.

## Assumptions

- The target device is already connected to a working pool and reaches healthy
  mining before the suite begins.
- The device's HTTP server responds during cold-boot startup before ASIC
  initialization completes.

## Open questions

- None.

## Failure modes

- Device finishes cold-boot initialization before the first HTTP poll succeeds:
  the cold-boot window check fails explicitly instead of silently testing a
  post-boot pause.
- Transient HTTP disconnects during restart: ignored until `resume_timeout`
  expires.

## Security, privacy, and safety

- Pause before restart avoids abrupt power cuts while hashing.
- Read-only enforcement prevents unintended writes on observational profiles.
- Sanitized snapshots omit hostnames, IPs, MACs, and pool identities.

## Performance and resource risks

- Polling intervals and timeouts are bounded; optional `require_accepted_share`
  defaults to `false` so high-difficulty pools do not cause flaky timeouts unless
  explicitly requested.

## Rollout and rollback

- Purely additive test module and catalog entry; removing the files reverts cleanly.

# Quietroom 0.4.0 — release notes (draft)

**Do not tag or publish this release from this pull request.** After this PR
(and any others you want in the same release, notably the bench-kit PR if it
is still open) have been merged to `main`, tag `v0.4.0` on that exact main
SHA. The existing `.github/workflows/release.yml` workflow will check that
the tag matches `pyproject.toml` (`0.4.0`), run the tests, build the
artifacts, and create the GitHub release. Quietroom is not published to PyPI.

This covers everything on `main` since **v0.3.0** (18 October 2026).

## Since v0.3.0

- **Headless node (`quietroom-node`).** TOML config, band scheduler,
  systemd unit with watchdog and `TimeoutStopSec=60`, udev rules, a Pi
  install script, and a clean SIGTERM/SIGINT stop (finish the sweep in
  flight, flush outboxes, close databases, exit 0).
- **Store and baseline policy.** SQLite persistence, versioned baselines,
  anchor vs slow creep, incident freeze, `--rebaseline` / `--ack` /
  `--promote-anchor`.
- **Alerts.** Dedup/cooldown rules, signed webhooks, SMTP email
  (password from the environment only), a SQLite outbox with retries,
  dead-letter parking, and a 500-send plus 15 s time budget per flush
  (30 s shared at shutdown).
- **Fleet and central (`quietroom-central`).** Store-and-forward node
  client, heartbeats and event ingest, per-node mTLS bound to the node
  UUID, a UUID deny list, client-cert expiry warnings. The shared bearer
  token is an explicit legacy fallback; **removal is planned for 0.5.0,
  not before 2027-04-01.**
- **Radio.** Capability metadata, an RTL-SDR tier, and (if the bench-kit
  PR is merged) a self-test command, a capture record/replay format, and
  a Pi bench checklist. The checked-in 308 MHz fixture in that PR is
  synthetic, not a real radio recording.
- **Other.** Cross-node zone attribution with honest confidence limits;
  signed staged updates with rollback; a race-safe SQLite open/migrate
  helper; strict node-config validation and fleet-outbox bounds;
  `--check-config` for the node and for central.

## What this is not

- Detection scores are still uncalibrated against real RF. Treat them as
  triage.
- `quietroom-central` is a JSON API, not an operator dashboard. State is
  in memory until a later change persists it.
- The latest GitHub release before this tag was v0.3.0, which does not
  include the node, fleet, or hardening work above. Installing from that
  release is not current `main`.

## How to tag (after merge, when approved)

```
git fetch origin
git checkout -B release-0.4.0 origin/main
# confirm pyproject.toml version is 0.4.0 and CI on that SHA is green
git tag -a v0.4.0 -m "Quietroom 0.4.0"
git push origin v0.4.0
```

Do not force-push `main`. Do not move the tag once it is published.

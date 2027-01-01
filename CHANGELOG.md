# Changelog

## Unreleased

- Compare agent runs with offline benchmarks, paired regression checks and HTML reports.
- Flag lost successes when a candidate trace is incomplete.
- Generate release links, evaluation counts, skill links, installation commands and hook lists in both READMEs.

## v0.2.0-preview

- Restore task routing, structured note metadata, read-only readiness checks and an indexed local catalog.
- Add explicit private workspace sync with conflict detection and a separate metrics branch.
- Track skill, revision and error category. Deduplicate Codex stops and retry queued uploads with flush.
- Report Codex token usage, cache hit ratio and observed compactions with coverage for each counter.
- Restore two weekly windows, optional repository metadata and in-memory SQLite aggregation.
- For upgrades, review metadata and branch setup in README before enabling synchronization.

## 0.1.0 preview

- Share twelve Markdown skills and a private notes directory across selected agents.
- Install, inspect, update and disconnect Codex, Claude Code and Antigravity integrations.
- Collect optional local counters and generate a seven-day summary. A separate private GitHub repository can mirror new events.
- Evaluate behavior with synthetic cases and a trajectory validator.

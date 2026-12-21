# Contributing

Keep changes small. Include a synthetic test for changes to the installer or counters. Run these commands from the repository root with Python 3.11+ and Git.

```sh
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s evals/trajectory -v
git diff --check
```

The installer tests use disposable home directories. The GitHub tests mock delivery. See [evaluation cases](evals/README.md) for the separate agent comparison protocol.

Keep the two README files in sync. Use blank context templates and fictional examples. Exclude personal profiles, user-specific paths, generated counters and test outputs from every commit. Inspect the staged diff and commit author metadata before sharing.

Before a release, check CI on Linux and macOS, verify discovery in each supported client and describe any untested integrations. Run manual checks under a disposable account. Do not use production data or a live metrics repository for tests.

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

## README maintenance

Edit prose in both languages outside the `<!-- aih:... -->` blocks. The generator reads
the latest publication date from GitHub Releases (including previews), skill folders,
validated cases and installer definitions. The client labels, displayed paths and skill
groups live in `scripts/readme.py`. New skills appear under Other until grouped.

Run `python3 -m scripts.readme --write` with authenticated GitHub CLI, then omit
`--write` to check. For offline use, pass `--releases FILE` with a saved JSON array
from the releases API. No installer or model runs during generation.

After pushes to main or release changes, **Sync README files** opens or updates
one PR from `bot/readme-sync`. Reserve this branch for the bot. Review both languages
before merging. If a generated change needs correction, edit the source on main.
The workflow can also run manually. In Settings → Actions → General, enable
**Allow GitHub Actions to create and approve pull requests** if necessary.
The workflow never approves or merges a PR.

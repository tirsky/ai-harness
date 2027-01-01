# AI Harness

[Русский](README.ru.md) · [Evaluation cases](evals/README.md) · [Data handling](SECURITY.md)

Save a decision in Claude Code and retrieve it in Codex or Antigravity. The clients share skills and notes. Your private notes stay outside this checkout.

macOS and Linux · Python 3.11+ · Metrics off by default

<!-- aih:status -->

**Latest release** · [v0.2.0-preview](https://github.com/tirsky/ai-harness/releases/tag/v0.2.0-preview)

**`main`** · [12 skills](skills/) · [43 evaluation cases](evals/README.md) · [Offline benchmarks](evals/trajectory/BENCHMARK.md)

<!-- /aih:status -->

## Quick start

These commands install from `main`. To install just one client, keep only its name after `--clients` in both commands. Review the `--dry-run` output before installing.

<!-- aih:install -->

```bash
git clone https://github.com/tirsky/ai-harness.git
cd ai-harness
python3 install.py --clients codex claude antigravity --dry-run
python3 install.py --clients codex claude antigravity
python3 install.py --doctor
```

<!-- /aih:install -->

An explicit client list replaces the previous selection. Without `--clients`, the first install defaults to Codex and subsequent runs keep your selection.

Start a fresh agent session and try these prompts.

> Use aih-save-useful to remember that the demo catalogue uses ISBN as a stable book identifier.

> Use aih-recall to find our book identifier. Cite the saved note.

Only the first action requests a write. If your client cannot read or write outside its workspace, the skill should report that limitation. The installer does not grant permissions. If a client shares a home directory with other people, install under a separate OS account.

## How it works

<!-- aih:clients -->

| Client | User instructions | Skills | Optional observed events |
|---|---|---|---|
| Codex | `$CODEX_HOME/AGENTS.md` / `AGENTS.override.md` | `~/.agents/skills` | `PostModelRequest`, `PostCompact`, `Stop`, `Interrupt` |
| Claude Code | `~/.claude/CLAUDE.md` | `~/.claude/skills` | `Stop`, `StopFailure`, `Interrupt` |
| Antigravity | `~/.gemini/config/AGENTS.md` | `~/.agents/skills` | `Stop` |

<!-- /aih:clients -->

Antigravity only counts a fully idle top-level `Stop`.

Skills are symlinks into this checkout. Keep it in place. Codex and Antigravity share one discovery directory, so installing either can make the skills visible to both. The selection controls instructions and hooks independently. Existing unrelated settings are preserved. Conflicting skill names, symlinked settings or invalid JSON cause setup to stop. Use strict JSON for settings edited by the installer.

On a remote machine, install under the account running the agent, including when using T3 Code. Honor the same HOME, CODEX_HOME and CLAUDE_CONFIG_DIR. Client binaries, logins and hosted sessions are outside the installer. Actual hook support depends on client version and trust settings. Review new hooks in the client, including Codex `/hooks`.

## Private workspace

The default root is `~/.local/share/ai-harness`. Set an absolute `AI_HARNESS_HOME` outside the checkout **in both the installer and the client environment** to relocate it. Keep that location stable. Templates populate missing context files once. User edits survive upgrades.

| Directory | Contents |
|---|---|
| context/ | Optional profile, CV, goals, learning, research, projects and decisions |
| knowledge/ | Markdown notes you ask to save, including experience/ |
| events/ | Optional minimal counters |
| pending/ | Temporary numeric observations for open Codex turns |

Add your own user skills in the client’s normal skill directory under different names. See [a fictional profile](examples/PROFILE.md). The installer never copies example notes into your workspace.

## Skills

<!-- aih:skills -->

| Goal | Skills |
|---|---|
| Capture or find a lesson | [aih-save-useful](skills/aih-save-useful/SKILL.md), [aih-recall](skills/aih-recall/SKILL.md), [aih-reflect](skills/aih-reflect/SKILL.md) |
| Evaluate work | [aih-technical-audit](skills/aih-technical-audit/SKILL.md), [aih-decision-review](skills/aih-decision-review/SKILL.md), [aih-improve-harness](skills/aih-improve-harness/SKILL.md) |
| Review evidence | [aih-research](skills/aih-research/SKILL.md), [aih-scientific-review](skills/aih-scientific-review/SKILL.md), [aih-science-communication](skills/aih-science-communication/SKILL.md) |
| Learn or plan | [aih-active-recall](skills/aih-active-recall/SKILL.md), [aih-job-analysis](skills/aih-job-analysis/SKILL.md), [aih-actionable-digest](skills/aih-actionable-digest/SKILL.md) |

<!-- /aih:skills -->

These are instructions. An agent can miss them. The improvement skill checks readiness for human review. It never rewrites your configuration.

## Private knowledge and multiple machines

Keep the data root outside all Git checkouts. Use a separate OS account for another harness. Keep the same client home paths for uninstall. The installer will stop on a known conflicting integration. Existing unindexed notes are preserved. Add [metadata](evals/fixtures/knowledge/search-quality.md) before indexing older notes. Use a JSON object or YAML keys with one JSON value per line. Review any manual edits, then run the following commands.

```bash
python3 scripts/knowledge.py index
python3 scripts/knowledge.py check
```

For normal saves, [aih-save-useful](skills/aih-save-useful/SKILL.md) checks the original digest before writing and updates the derived catalog. Local commands serialize writers and replace each file atomically. After an interruption check the index and rebuild it if necessary.

**Optional sync** requires Git and authenticated GitHub CLI. Run the command on each machine to exchange the entire reviewed private workspace. It includes Markdown under context/ and knowledge/, the index and supported files in assets/ (PNG, JPG, SVG, WebP, PDF). Do not include secrets. The dedicated private repository must already exist. The first sync creates its workspace branch. Each push commits notes and index together. Resolve competing edits and deletions manually. No background upload.

```bash
python3 scripts/knowledge.py sync OWNER/PRIVATE_REPO
```

## Optional counters

```bash
python3 install.py --metrics local
python3 scripts/metrics.py report
python3 scripts/metrics.py report --json
python3 install.py --metrics off
```

Metrics cover all projects under this account for selected clients. Agents can self-report one result with a primary skill, error category and harness revision. A stopped turn does not establish success. Missing usage is unknown. Weekly Review reports the previous full week and the current partial week from Sunday 09:00 UTC. It rebuilds SQLite in memory. See the [review prompt](templates/weekly-review.md) and [fictional interpretation](examples/weekly.md). All demonstration numbers are synthetic.

Codex reports input, cached input, output and reasoning tokens when available. Reasoning is included in output. Each total covers only turns with complete observations for that counter (see `turns_with_*`). The cache hit ratio divides cached tokens by `cache_measured_input_tokens` across the same turns. Uncached input uses that same subset. Missing values and a ratio with zero input are unknown. Older events still contribute their original totals.

Re-run the installer and review `PostCompact` in a new Codex session to count observed completed compactions. A zero means no events were observed and does not guarantee hook coverage. For an existing private mirror, update its copy of `scripts/metrics.py` before enabling the new hooks.

**Optional private mirror** requires authenticated GitHub CLI and a dedicated private repository with main and metrics branches. Create metrics before enabling it. Prefer an empty data branch. Keep it private. Run the following from this checkout. Each new event uses one commit on metrics. Retry pending uploads to the original destination with flush. Local-only events are never backfilled.

```bash
python3 install.py --github OWNER/PRIVATE_REPO
python3 scripts/metrics.py flush
```

To automate the review, copy [scripts/metrics.py](scripts/metrics.py) to the same path on private main and [templates/weekly.yml](templates/weekly.yml) to .github/workflows/weekly.yml there. Allow Actions to write contents. The job updates weekly.json and weekly.md on metrics daily at 08:43 UTC, after matching main validation or on manual dispatch. Point your assistant to the private metrics branch and check the actual cutoff.

Optional repository variables AIH_PROJECT (OWNER/PROJECT) and AIH_WORKFLOW (default ci.yml) select one readable project's main commits, closed PRs and CI. Use a workflow readable by the job token. Without AIH_PROJECT no project metadata is collected. Zero counts without coverage do not prove inactivity. Last 15 days of metadata are refreshed in daily JSONL files. Old local events remain readable. To migrate a 0.1 mirror, copy reviewed events to metrics and install the updated workflow.

## Offline evaluation

Compare two sets of synthetic runs and see which checks regressed in the HTML report. The demo needs no API keys and leaves client settings untouched.

```bash
work=$(mktemp -d)
python3 evals/trajectory/bench.py demo --html "$work/report.html" > "$work/report.json"
```

The [benchmark guide](evals/trajectory/BENCHMARK.md) covers variants A–E, paired comparisons and human grading. The demo illustrates the checks. Measuring model performance requires real runs.

## Maintenance

```bash
python3 install.py --update
python3 install.py --doctor
python3 install.py --uninstall
```

Update requires a clean main branch and a trusted origin, then fast-forwards and reapplies your selection. Doctor checks configuration drift and selected GitHub access, not client trust or actual delivery. Uninstall removes managed links, instruction blocks and hooks. The checkout, notes, counter files, empty settings files and original settings backups remain. See [contributing](CONTRIBUTING.md) for tests and release checks.

[MIT license](LICENSE)

# AI Harness

[Русский](README.ru.md) · [Evaluation cases](evals/README.md) · [Data handling](SECURITY.md)

Keep the same working notes and reusable skills when switching between Codex, Claude Code and Antigravity. Your private notes live outside this checkout. You can use all 12 skills without a database, third-party Python packages, a GitHub login for the runtime or an always-on server.

**Preview 0.1.0** · macOS and Linux · Python 3.11+ · Metrics off by default

## Try it

Copy this repository’s HTTPS URL from **Code**. To clone and install all three clients in one step, replace the placeholder below.

```bash
git clone REPOSITORY_URL ai-harness && python3 ai-harness/install.py --clients codex claude antigravity
```

Alternatively, from inside an existing clone, preview and install for just one client.

```bash
python3 install.py --clients claude --dry-run
python3 install.py --clients claude
python3 install.py --doctor
```

To select all three, use `python3 install.py --clients codex claude antigravity`. The list replaces your previous selection. The first run defaults to Codex. Start a fresh agent session and try these prompts.

> Use aih-save-useful to remember that the demo catalogue uses ISBN as a stable book identifier.

> Use aih-recall to find our book identifier. Cite the saved note.

Only the first action requests a write. If your client cannot read or write outside its workspace, the skill should report that limitation. The installer does not grant permissions. If a client shares a home directory with other people, install under a separate OS account.

## How it works

| Client | User instructions | Skills | Optional observed events |
|---|---|---|---|
| Codex | Active AGENTS.md or AGENTS.override.md in CODEX_HOME | ~/.agents/skills | Stops, interruptions and request counters when available |
| Claude Code | ~/.claude/CLAUDE.md | ~/.claude/skills | Stop, StopFailure, Interrupt |
| Antigravity | ~/.gemini/config/AGENTS.md | ~/.agents/skills | Fully idle top-level Stop |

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

| Goal | Skills |
|---|---|
| Capture or find a lesson | aih-save-useful, aih-recall, aih-reflect |
| Evaluate work | aih-technical-audit, aih-decision-review, aih-improve-harness |
| Review evidence | aih-research, aih-scientific-review, aih-science-communication |
| Learn or plan | aih-active-recall, aih-job-analysis, aih-actionable-digest |

These are instructions. An agent can miss them. The improvement skill only proposes a test and never rewrites your configuration.

## Optional counters

```bash
python3 install.py --metrics local
python3 scripts/metrics.py report
python3 scripts/metrics.py report --json
python3 install.py --metrics off
```

Enabling metrics applies across projects for selected clients under this account. Agents can report a checked, failed, blocked or unverified task. A stopped turn does not establish task success. Missing observations are unknown. Counts are separate. The seven-day window ends at report time in UTC. Use the [review prompt](templates/weekly-review.md) with your preferred assistant. See the [example](examples/weekly.md).

**Private GitHub mirror** is optional. Create your own separate private data repository with an initial commit and authenticate GitHub CLI. Run `python3 install.py --github OWNER/PRIVATE_REPO`. This enables local counters and copies new events to the default branch of that repository via one commit per event. Before each upload the client checks visibility and write access. No historical backfill. Failed uploads remain local. Only use this for low-volume personal work. Keep the data repository private.

To generate a weekly report there, copy [scripts/metrics.py](scripts/metrics.py) to its root as `metrics.py` and [templates/weekly.yml](templates/weekly.yml) to `.github/workflows/weekly.yml`. Enable Actions with contents write permissions in that **private** repository. It writes `weekly.md` on Sundays or manual dispatch. This checkout's own CI only tests synthetic fixtures. No service receives notes, source code or transcripts from the counters. Your chosen AI client may still process files it reads.

## Maintenance

```bash
python3 install.py --update
python3 install.py --doctor
python3 install.py --uninstall
```

Update requires a clean main branch and a trusted origin, then fast-forwards and reapplies your selection. Doctor checks configuration drift and selected GitHub access, not client trust or actual delivery. Uninstall removes managed links, instruction blocks and hooks. The checkout, notes, counter files, empty settings files and original settings backups remain. See [contributing](CONTRIBUTING.md) for tests and release checks.

[MIT license](LICENSE)

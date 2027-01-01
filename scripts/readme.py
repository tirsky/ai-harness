"""Refresh the marked sections of both READMEs from a single snapshot."""
import argparse
import json
import re
import subprocess
from pathlib import Path

from install import CLIENTS, EVENTS, ROOT
from scripts.validate import SLUG, validate

REPO = "tirsky/ai-harness"
URL = f"https://github.com/{REPO}"
# Keep the existing task-oriented order. New skills are listed until grouped.
GROUPS = (
    ("Capture or find a lesson", "Найти или сохранить опыт", "save-useful recall reflect"),
    ("Evaluate work", "Проверить решение", "technical-audit decision-review improve-harness"),
    ("Review evidence", "Оценить исследование", "research scientific-review science-communication"),
    ("Learn or plan", "Учиться и планировать", "active-recall job-analysis actionable-digest"),
)


def latest_release(releases):
    published = [r for r in releases if not r["draft"] and r["published_at"]]
    if not published:
        return f"[GitHub Releases]({URL}/releases)"
    release = max(published, key=lambda r: (r["published_at"], r["id"]))
    tag = release["tag_name"]
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]*", tag):
        raise ValueError("Unexpected release tag")
    return f"[{tag}]({URL}/releases/tag/{tag})"


def skill_table(skills, ru):
    rows = ["| Задача | Навыки |" if ru else "| Goal | Skills |", "|---|---|"]
    remaining = set(skills)
    for en, label, names in (*GROUPS, ("Other", "Другие", "")):
        candidates = ["aih-" + name for name in names.split()] if names else sorted(remaining)
        group = [name for name in candidates if name in remaining]
        if group:
            links = ", ".join(f"[{name}](skills/{name}/SKILL.md)" for name in group)
            rows.append(f"| {label if ru else en} | {links} |")
            remaining.difference_update(group)
    return "\n".join(rows)


def blocks(release, skills, cases, ru):
    if ru:
        status = (f"**Последний релиз** · {release}\n\n"
                  f"**Ветка `main`** · [Навыки — {len(skills)}](skills/) · "
                  f"[Сценарии проверки — {cases}](evals/README.md) · "
                  "[Локальные эксперименты](evals/trajectory/BENCHMARK.md)")
        clients = ["| Клиент | Инструкции | Навыки | События при включённых метриках |", "|---|---|---|---|"]
    else:
        status = (f"**Latest release** · {release}\n\n"
                  f"**`main`** · [{len(skills)} skills](skills/) · "
                  f"[{cases} evaluation cases](evals/README.md) · "
                  "[Offline benchmarks](evals/trajectory/BENCHMARK.md)")
        clients = ["| Client | User instructions | Skills | Optional observed events |", "|---|---|---|---|"]
    paths = {
        "codex": ("Codex", "`$CODEX_HOME/AGENTS.md` / `AGENTS.override.md`", "~/.agents/skills"),
        "claude": ("Claude Code", "`~/.claude/CLAUDE.md`", "~/.claude/skills"),
        "antigravity": ("Antigravity", "`~/.gemini/config/AGENTS.md`", "~/.agents/skills"),
    }
    for key in CLIENTS:
        name, instructions, dest = paths[key]
        events = ", ".join(f"`{event}`" for event in EVENTS[key])
        clients.append(f"| {name} | {instructions} | `{dest}` | {events} |")
    command = "python3 install.py --clients " + " ".join(CLIENTS)
    install = (f"```bash\ngit clone {URL}.git\ncd ai-harness\n"
               f"{command} --dry-run\n{command}\npython3 install.py --doctor\n```")
    return {"status": status, "install": install, "clients": "\n".join(clients),
            "skills": skill_table(skills, ru)}


def render(text, sections):
    for key, body in sections.items():
        start, end = f"<!-- aih:{key} -->", f"<!-- /aih:{key} -->"
        before, marker, rest = text.partition(start)
        old, close, after = rest.partition(end)
        if not marker or not close or text.count(start) != 1 or text.count(end) != 1 or "<!--" in old:
            raise ValueError(f"Invalid README markers for {key}")
        text = f"{before}{start}\n\n{body}\n\n{end}{after}"
    return text


def update(root, releases, write=False):
    release = latest_release(releases)
    cases = validate(root)
    skills = {p.parent.name for p in (root / "skills").glob("aih-*/SKILL.md")}
    if not skills or not all(SLUG.fullmatch(s) for s in skills):
        raise ValueError("Invalid skill directory")
    changes = {}
    for name in ("README.md", "README.ru.md"):
        path = root / name
        if path.is_symlink():
            raise ValueError(f"Refusing symlink {name}")
        text = path.read_bytes().decode()
        result = render(text, blocks(release, skills, cases, name == "README.ru.md"))
        if result != text:
            changes[path] = result
    if write:
        for path, result in changes.items():
            path.write_bytes(result.encode())
    return [p.name for p in changes]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="apply changes instead of checking")
    parser.add_argument("--releases", type=Path, help="use a saved GitHub releases array offline")
    args = parser.parse_args()
    if args.releases:
        releases = json.loads(args.releases.read_bytes())
    else:
        rows = subprocess.check_output([
            "gh", "api", "--paginate", f"repos/{REPO}/releases?per_page=100", "--jq", ".[] | @json"
        ], timeout=60)
        releases = [json.loads(row) for row in rows.splitlines()]
    changed = update(ROOT, releases, args.write)
    if changed and not args.write:
        raise SystemExit("Out of date: " + ", ".join(changed))
    print("Updated " + ", ".join(changed) if changed else "READMEs are current")

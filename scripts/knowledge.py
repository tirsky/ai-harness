"""Local catalog with opt-in, conflict-aware private workspace sync."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

if __package__:
    from .metrics import DATA, ROOT, private_repo
    from .validate import collect_notes, render_index, require
else:
    from metrics import DATA, ROOT, private_repo
    from validate import collect_notes, render_index, require


def atomic(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(contents)
    os.replace(temp.name, path)


def digest(contents):
    return hashlib.sha256(contents).hexdigest() if contents is not None else "new"


def catalog(root, write=False):
    index = root / "knowledge/INDEX.yml"
    contents = render_index(collect_notes(root)).encode()
    require(not index.is_symlink(), "Linked index")
    if write:
        atomic(index, contents)
    require(index.is_file() and contents == index.read_bytes(), "Missing or stale index. Review and run index.")
    return contents


def save(root, name, expected, body):
    require(re.fullmatch(r"(?:[a-z0-9-]+/)*[a-z0-9-]+\.md", name)
            and "assets" not in Path(name).parts, "Use a relative slug.md path")
    folder = root / "knowledge"
    path = folder / name
    require(path.resolve() == path, "Refusing linked note")
    index = folder / "INDEX.yml"
    before = catalog(root)
    original = path.read_bytes() if path.exists() else None
    require(digest(original) == expected, "Note changed. Read again and reconcile.")
    updated = render_index(collect_notes(root, (path, body))).encode()
    require(catalog(root) == before and (path.read_bytes() if path.exists() else None) == original,
            "Catalog changed. Re-read before saving.")
    atomic(path, body.encode())
    try:
        atomic(index, updated)
        catalog(root)
    except Exception:
        if original is None:
            path.unlink()
        else:
            atomic(path, original)
        atomic(index, before)
        raise
    require(path.read_bytes() == body.encode(), "Verify saved note")
    return digest(path.read_bytes())


def files(root):
    result = {}
    for folder in ("context", "knowledge"):
        base = root / folder
        require(not base.is_symlink(), "No linked workspace directories")
        for path in base.rglob("*"):
            require(not path.is_symlink(), "No linked workspace files")
            if not path.is_file() or any(p.startswith(".") for p in path.relative_to(root).parts):
                continue
            if path.suffix == ".md" or ("assets" in path.parts and path.suffix in
                                        {".png", ".jpg", ".svg", ".webp", ".pdf"}):
                result[path.relative_to(root).as_posix()] = path.read_bytes()
    return result


def sync(root, repo):
    private_repo(repo)
    state = root / "workspace.json"
    prior = json.loads(state.read_text()) if state.exists() else {"repo": repo, "hashes": {}}
    require(prior["repo"] == repo, "Use one dedicated workspace per data directory")
    with tempfile.TemporaryDirectory() as temp:
        checkout = Path(temp)

        def git(*args):
            return subprocess.run(["git", "-c", "credential.https://github.com.helper=",
                                   "-c", "credential.https://github.com.helper=!gh auth git-credential",
                                   "-c", "user.name=AI Harness", "-c", "user.email=ai-harness@users.noreply.github.com",
                                   *args], cwd=checkout, capture_output=True, check=True, text=True).stdout.strip()

        url = f"https://github.com/{repo}.git"
        existing = git("ls-remote", "--heads", url, "refs/heads/workspace")
        if existing:
            git("clone", "--single-branch", "--branch", "workspace", "--depth=1", url, ".")
            require(not (checkout / "knowledge").is_symlink(), "Linked remote directory")
            catalog(checkout)
        else:
            require(not state.exists(), "Remote workspace branch disappeared")
            git("init", "-b", "workspace")
            git("remote", "add", "origin", url)
        local, remote = files(root), files(checkout)
        merged = {}
        for key in sorted(local.keys() | remote.keys() | prior["hashes"].keys()):
            here, there = local.get(key), remote.get(key)
            base = prior["hashes"].get(key, "new")
            if not state.exists() and there is not None and key.startswith("context/"):
                template = ROOT / "templates" / key
                if template.is_file() and here == template.read_bytes():
                    here = None
            if here == there or digest(there) == base:
                chosen = here
            elif digest(here) == base:
                chosen = there
            else:
                raise ValueError("Conflicting edits. Reconcile the local and remote notes before retrying.")
            require(chosen is not None, "Deletion requires manual reconciliation")
            merged[key] = chosen
            if chosen != there:
                atomic(checkout / key, chosen)
        (checkout / "knowledge").mkdir(exist_ok=True)
        index = catalog(checkout, write=True)
        if merged != remote or not existing:
            git("add", "--force", "--", *merged, "knowledge/INDEX.yml")
            git("commit", "-m", "Sync approved workspace and catalog")
            private_repo(repo)
            git("push", "origin", "HEAD:refs/heads/workspace")
        head = git("rev-parse", "HEAD")
        require(git("ls-remote", "--heads", url, "refs/heads/workspace").split()[0] == head,
                "Remote advanced. Re-read and retry.")
        require(files(root) == local, "Local changes detected during sync. Review and retry.")
        for key, value in merged.items():
            if value != local.get(key):
                atomic(root / key, value)
        atomic(root / "knowledge/INDEX.yml", index)
        catalog(root)
        atomic(state, json.dumps({"repo": repo, "hashes": {k: digest(v) for k, v in merged.items()}}).encode())
        return head


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="command", required=True)
    actions.add_parser("check")
    actions.add_parser("index")
    write = actions.add_parser("save")
    write.add_argument("path")
    write.add_argument("--expected", required=True, help="new, or SHA-256 of the original file")
    actions.add_parser("sync").add_argument("repo")
    args = parser.parse_args(argv)
    require(not any((p / ".git").exists() for p in (DATA, *DATA.parents)),
            "Keep private data outside Git checkouts")
    require((DATA / "knowledge").is_dir() and not (DATA / "knowledge").is_symlink(),
            "Install a private workspace first")
    if args.command == "check":
        print(digest(catalog(DATA)))
        return
    with (DATA / ".catalog.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.command == "sync":
            print(sync(DATA, args.repo))
        elif args.command == "save":
            print(save(DATA, args.path, args.expected, sys.stdin.read()))
        else:
            print(digest(catalog(DATA, write=True)))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except subprocess.SubprocessError:
        sys.exit("Private sync failed. Check the branch, permissions and concurrent edits before retrying.")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"Workspace check stopped. {exc}")

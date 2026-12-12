#!/usr/bin/env python3
import argparse
import datetime
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# Edit these defaults or pass via CLI flags / env vars
DEFAULT_REPO_URL = os.environ.get("ERRLOG_ARCH_REPO", "git@github.com:010ahmed010/errlog-arch-repo.git")
DEFAULT_ARCHIVE_DIR = Path(os.environ.get("ERRLOG_ARCH_DIR", Path.home() / "ErrorLogArchive")).expanduser()

TEMPLATE = """# {title}

- **Date:** {date}
- **Tags:** {tags}
- **Status:** Open / Resolved

## Symptom
What happened?

## Context & Logs
Exact error messages, commands, or why logs were/weren't available:

## Root Cause
Why it happened:

## Fix & Verification
Steps taken and how it was verified:

## Undo / Rollback
How to revert changes back to default:
"""


def run_git(args, cwd):
    return subprocess.run(["git"] + args, cwd=str(cwd), text=True, capture_output=True)


def slugify(text):
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return slug or "error-entry"


def ensure_archive(archive_dir: Path, repo_url: str):
    if not archive_dir.exists():
        archive_dir.parent.mkdir(parents=True, exist_ok=True)
        res = subprocess.run(["git", "clone", repo_url, str(archive_dir)], text=True, capture_output=True)
        if res.returncode != 0:
            archive_dir.mkdir(parents=True, exist_ok=True)
            run_git(["init"], archive_dir)
            if repo_url:
                run_git(["remote", "add", "origin", repo_url], archive_dir)
            (archive_dir / "README.md").write_text("# Error Log Archive\n\nPersonal problems, errors, fixes, and rollbacks.\n")
            run_git(["add", "."], archive_dir)
            run_git(["commit", "-m", "chore(init): initialize Error Log Archive"], archive_dir)
    else:
        if not (archive_dir / ".git").exists():
            run_git(["init"], archive_dir)
            if repo_url:
                run_git(["remote", "add", "origin", repo_url], archive_dir)
        else:
            run_git(["pull", "--ff-only"], archive_dir)


def commit_and_push(archive_dir: Path, message: str, push: bool = True):
    run_git(["add", "."], archive_dir)
    status = run_git(["status", "--porcelain"], archive_dir)
    if not status.stdout.strip():
        print("No changes to commit.")
        return
    c = run_git(["commit", "-m", message], archive_dir)
    if c.returncode != 0:
        print(c.stderr.strip() or c.stdout.strip())
        return
    print(f"Committed: {message}")
    if push:
        p = run_git(["push"], archive_dir)
        if p.returncode == 0:
            print("Pushed to remote.")
        else:
            print("Push skipped/failed (check remote/branch):", p.stderr.strip())


def cmd_new(args, archive_dir: Path):
    now = datetime.datetime.now()
    folder = archive_dir / now.strftime("%Y/%m")
    folder.mkdir(parents=True, exist_ok=True)
    slug = slugify(args.title)
    filename = f"{now.strftime('%Y-%m-%d_%H%M')}_{slug}.md"
    filepath = folder / filename

    if not filepath.exists():
        content = TEMPLATE.format(
            title=args.title.strip(),
            date=now.strftime("%Y-%m-%d %H:%M"),
            tags=args.tags.strip() if args.tags else "general",
        )
        filepath.write_text(content, encoding="utf-8")

    editor = shutil.which("nano") or os.environ.get("EDITOR", "nano")
    subprocess.run([editor, str(filepath)])

    rel = filepath.relative_to(archive_dir)
    commit_and_push(archive_dir, f"feat(log): add {rel}", push=not args.no_push)


def cmd_search(args, archive_dir: Path):
    query = args.query.lower()
    matches = 0
    for md in sorted(archive_dir.rglob("*.md")):
        if ".git" in md.parts or md.name.lower() == "readme.md":
            continue
        lines = md.read_text(encoding="utf-8", errors="ignore").splitlines()
        hits = [(i + 1, line) for i, line in enumerate(lines) if query in line.lower()]
        if hits:
            matches += 1
            print(f"\n[{md.relative_to(archive_dir)}]")
            for lineno, line in hits[:5]:
                print(f"  L{lineno}: {line.strip()}")
    if matches == 0:
        print(f"No entries matched '{args.query}'.")


def cmd_sync(args, archive_dir: Path):
    pull = run_git(["pull", "--ff-only"], archive_dir)
    if pull.returncode == 0:
        print("Pulled latest remote logs.")
    commit_and_push(archive_dir, args.message or "chore(sync): update error log archive", push=True)


def build_parser():
    p = argparse.ArgumentParser(
        prog="errlog-arch",
        description="Error Log Archive (ERR-LOG ARCH) — Git-backed error, root-cause, fix & rollback logger.",
    )
    p.add_argument("--repo", default=DEFAULT_REPO_URL, help="GitHub repository URL")
    p.add_argument("--dir", default=str(DEFAULT_ARCHIVE_DIR), help="Local archive directory")

    sub = p.add_subparsers(dest="command", required=True)

    n = sub.add_parser("new", help="Create a new log entry in nano and commit/push")
    n.add_argument("title", help="Short title of the error/problem")
    n.add_argument("-t", "--tags", default="", help="Comma-separated tags (e.g. bios,ahci,nvidia)")
    n.add_argument("--no-push", action="store_true", help="Commit locally without pushing")

    s = sub.add_parser("search", help="Search across all archived error logs")
    s.add_argument("query", help="Keyword or tag to search for")

    sy = sub.add_parser("sync", help="Pull remote logs and commit/push local changes")
    sy.add_argument("-m", "--message", default="", help="Custom commit message")

    return p


def main():
    parser = build_parser()
    args = parser.parse_args()
    archive_dir = Path(args.dir).expanduser()
    ensure_archive(archive_dir, args.repo)

    if args.command == "new":
        cmd_new(args, archive_dir)
    elif args.command == "search":
        cmd_search(args, archive_dir)
    elif args.command == "sync":
        cmd_sync(args, archive_dir)


if __name__ == "__main__":
    main()
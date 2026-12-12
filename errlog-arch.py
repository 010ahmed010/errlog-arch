#!/usr/bin/env python3
import argparse
import datetime
import os
import re
import shutil
import subprocess
from pathlib import Path

__version__ = "1.1.0"

DEFAULT_REPO_URL = os.environ.get("ERRLOG_ARCH_REPO", "git@github.com:010ahmed010/error-log-archive.git")
DEFAULT_ARCHIVE_DIR = Path(os.environ.get("ERRLOG_ARCH_DIR", Path.home() / "ErrorLogArchive")).expanduser()

FULL_TEMPLATE = """# {title}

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

EMPTY_TEMPLATE = """# {title}

- **Date:** {date}
"""


class C:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    CYAN = "\033[36m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    RED = "\033[31m"
    MAGENTA = "\033[35m"


def paint(text: str, color: str, bold: bool = False) -> str:
    prefix = (C.BOLD if bold else "") + color
    return f"{prefix}{text}{C.RESET}"


class ColoredHelpFormatter(argparse.RawDescriptionHelpFormatter):
    def start_section(self, heading):
        super().start_section(paint(heading.upper(), C.CYAN, bold=True))

    def _format_usage(self, usage, actions, groups, prefix):
        raw = super()._format_usage(usage, actions, groups, prefix)
        return paint(raw, C.YELLOW, bold=True)


def run_git(args, cwd):
    return subprocess.run(["git"] + args, cwd=str(cwd), text=True, capture_output=True)


def is_offline_error(err_text: str) -> bool:
    msg = err_text.lower()
    return any(
        token in msg
        for token in (
            "could not resolve host",
            "network is unreachable",
            "failed to connect",
            "connection timed out",
            "name or service not known",
            "no route to host",
            "temporary failure in name resolution",
            "unable to access",
            "port 22: network is unreachable",
            "port 443: network is unreachable",
        )
    )


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return slug or "error-entry"


def iter_log_files(archive_dir: Path):
    files = [
        md for md in archive_dir.rglob("*.md")
        if ".git" not in md.parts and md.name.lower() != "readme.md"
    ]
    return sorted(files, key=lambda p: str(p))


def extract_title_and_date(md_path: Path):
    title = md_path.stem
    date_str = ""
    try:
        lines = md_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return title, date_str

    for line in lines:
        s = line.strip()
        if s.startswith("# "):
            title = s[2:].strip()
        elif "date:" in s.lower():
            raw_val = s.split(":", 1)[1]
            date_str = re.sub(r"\*+", "", raw_val).strip()
        if title != md_path.stem and date_str:
            break

    if not date_str:
        m = re.match(r"^(\d{4}-\d{2}-\d{2}(?:_\d{4})?)", md_path.name)
        if m:
            date_str = m.group(1).replace("_", " ")

    return title, date_str


def resolve_log_target(target: str, archive_dir: Path):
    entries = iter_log_files(archive_dir)
    if target.isdigit():
        num = int(target)
        if 1 <= num <= len(entries):
            return entries[num - 1]
        return None

    direct = archive_dir / target
    if direct.exists() and direct.is_file():
        return direct

    t_low = target.lower()
    for md in entries:
        title, _ = extract_title_and_date(md)
        if t_low == md.name.lower() or t_low == str(md.relative_to(archive_dir)).lower():
            return md
        if t_low in title.lower() or t_low in md.stem.lower():
            return md
    return None


def ensure_archive_local(archive_dir: Path, repo_url: str):
    if not archive_dir.exists():
        print(paint(f"[init] Creating archive directory: {archive_dir}", C.CYAN))
        archive_dir.mkdir(parents=True, exist_ok=True)
        run_git(["init"], archive_dir)
        if repo_url:
            run_git(["remote", "add", "origin", repo_url], archive_dir)
        (archive_dir / "README.md").write_text(
            "# Error Log Archive\n\nPersonal problems, errors, fixes, and rollbacks.\n",
            encoding="utf-8",
        )
        run_git(["add", "-A"], archive_dir)
        run_git(["commit", "-m", "chore(init): initialize Error Log Archive"], archive_dir)
        print(paint("[init] Local Git archive initialized.", C.GREEN))
    elif not (archive_dir / ".git").exists():
        run_git(["init"], archive_dir)
        if repo_url:
            run_git(["remote", "add", "origin", repo_url], archive_dir)


def ensure_archive_with_remote(archive_dir: Path, repo_url: str):
    if not archive_dir.exists():
        archive_dir.parent.mkdir(parents=True, exist_ok=True)
        if repo_url:
            print(paint(f"[sync] Cloning remote repository into {archive_dir}...", C.CYAN))
            clone = subprocess.run(["git", "clone", repo_url, str(archive_dir)], text=True, capture_output=True)
            if clone.returncode == 0:
                print(paint("[sync] Cloned existing logs from remote.", C.GREEN))
                return
            err = (clone.stderr or clone.stdout or "").strip()
            if is_offline_error(err):
                print(paint("[offline] No internet connection. Initializing local archive for now.", C.YELLOW, bold=True))
            else:
                print(paint(f"[warn] Clone failed ({err}). Initializing local archive.", C.YELLOW))

        ensure_archive_local(archive_dir, repo_url)
        return

    ensure_archive_local(archive_dir, repo_url)
    pull = run_git(["pull", "--ff-only"], archive_dir)
    if pull.returncode == 0:
        print(paint("[sync] Pulled latest remote logs.", C.GREEN))
    else:
        err = (pull.stderr or pull.stdout or "").strip()
        if is_offline_error(err):
            print(paint("[offline] No internet connection. Skipped remote pull.", C.YELLOW, bold=True))
        elif err:
            print(paint(f"[sync] Pull skipped: {err}", C.YELLOW))


def commit_local(archive_dir: Path, message: str) -> bool:
    run_git(["add", "-A"], archive_dir)
    status = run_git(["status", "--porcelain"], archive_dir)
    if not status.stdout.strip():
        print(paint("[info] No changes to commit.", C.YELLOW))
        return False
    c = run_git(["commit", "-m", message], archive_dir)
    if c.returncode != 0:
        print(paint(f"[error] Commit failed: {(c.stderr or c.stdout).strip()}", C.RED))
        return False
    print(paint(f"[commit] Saved locally: {message}", C.GREEN, bold=True))
    return True


def push_remote(archive_dir: Path):
    p = run_git(["push"], archive_dir)
    if p.returncode == 0:
        print(paint("[push] Pushed to remote repository.", C.GREEN))
        return
    err = (p.stderr or p.stdout or "").strip()
    if is_offline_error(err):
        print(
            paint(
                "[offline] No internet connection. Changes remain saved locally; run 'errlog-arch sync' later.",
                C.YELLOW,
                bold=True,
            )
        )
    else:
        print(paint(f"[warn] Push failed: {err}", C.YELLOW))


def cmd_new(args, archive_dir: Path):
    now = datetime.datetime.now()
    folder = archive_dir / now.strftime("%Y/%m")
    folder.mkdir(parents=True, exist_ok=True)
    slug = slugify(args.title)
    filename = f"{now.strftime('%Y-%m-%d_%H%M')}_{slug}.md"
    filepath = folder / filename

    if not filepath.exists():
        date_str = now.strftime("%Y-%m-%d %H:%M")
        if args.empty:
            content = EMPTY_TEMPLATE.format(title=args.title.strip(), date=date_str)
        else:
            content = FULL_TEMPLATE.format(
                title=args.title.strip(),
                date=date_str,
                tags=args.tags.strip() if args.tags else "general",
            )
        filepath.write_text(content, encoding="utf-8")

    editor = shutil.which("nano") or os.environ.get("EDITOR", "nano")
    subprocess.run([editor, str(filepath)])

    rel = filepath.relative_to(archive_dir)
    commit_local(archive_dir, f"feat(log): add {rel}")


def cmd_view(args, archive_dir: Path):
    target_path = resolve_log_target(args.target, archive_dir)
    if not target_path or not target_path.exists():
        print(paint(f"[view] Could not find log matching '{args.target}'.", C.RED))
        return

    rel = target_path.relative_to(archive_dir)
    content = target_path.read_text(encoding="utf-8", errors="ignore")
    print(paint(f"\n--- {rel} ---", C.CYAN, bold=True))
    for line in content.splitlines():
        if line.startswith("# "):
            print(paint(line, C.GREEN, bold=True))
        elif line.startswith("## "):
            print(paint(line, C.YELLOW, bold=True))
        else:
            print(line)
    print(paint("-" * (len(str(rel)) + 8) + "\n", C.CYAN))


def cmd_search(args, archive_dir: Path, keyword_mode: bool = False):
    query = args.query.strip().lower()
    words = [w for w in re.split(r"\s+", query) if w]
    matches = 0

    for md in iter_log_files(archive_dir):
        rel = md.relative_to(archive_dir)
        title, date_str = extract_title_and_date(md)

        if not keyword_mode:
            title_haystack = title.lower()
            if any(w in title_haystack for w in words):
                matches += 1
                date_label = f" [{date_str}]" if date_str else ""
                print(
                    f"  {paint(f'{matches}.', C.MAGENTA, bold=True)} "
                    f"{paint(title, C.GREEN, bold=True)}"
                    f"{paint(date_label, C.YELLOW)} "
                    f"{paint(f'({rel.name})', C.DIM)}"
                )
        else:
            lines = md.read_text(encoding="utf-8", errors="ignore").splitlines()
            hits = [(i + 1, line) for i, line in enumerate(lines) if query in line.lower()]
            if hits:
                matches += 1
                print(f"\n{paint(f'[{rel}]', C.CYAN, bold=True)} {paint(title, C.GREEN)}")
                for lineno, line in hits[:5]:
                    print(f"  {paint(f'L{lineno}:', C.YELLOW)} {line.strip()}")

    if matches == 0:
        mode = "keyword" if keyword_mode else "title"
        print(paint(f"[search:{mode}] No entries matched '{args.query}'.", C.YELLOW))


def cmd_list(args, archive_dir: Path):
    entries = iter_log_files(archive_dir)
    if not entries:
        print(paint("[list] No logs found in archive.", C.YELLOW))
        return

    print(paint(f"\nError Log Archive ({len(entries)} entries):", C.CYAN, bold=True))
    for idx, md in enumerate(entries, start=1):
        title, date_str = extract_title_and_date(md)
        rel = md.relative_to(archive_dir)
        date_display = date_str or "unknown-date"
        print(
            f"  {paint(f'{idx:2d}.', C.MAGENTA, bold=True)} "
            f"{paint(f'[{date_display}]', C.YELLOW)} "
            f"{paint(title, C.GREEN, bold=True)} "
            f"{paint(f'({rel.name})', C.DIM)}"
        )
    print()


def cmd_delete(args, archive_dir: Path):
    target_path = resolve_log_target(args.target, archive_dir)
    if not target_path or not target_path.exists():
        print(paint(f"[delete] Could not find log matching '{args.target}'.", C.RED))
        return

    rel = target_path.relative_to(archive_dir)
    title, _ = extract_title_and_date(target_path)

    if not args.yes:
        ans = input(paint(f"Delete '{title}' ({rel})? [y/N]: ", C.YELLOW, bold=True)).strip().lower()
        if ans not in ("y", "yes"):
            print(paint("[delete] Cancelled.", C.DIM))
            return

    target_path.unlink()
    print(paint(f"[delete] Removed local file: {rel}", C.RED))
    commit_local(archive_dir, f"chore(log): delete {rel}")
    if not args.no_push:
        push_remote(archive_dir)


def cmd_sync(args, archive_dir: Path):
    commit_local(archive_dir, args.message or "chore(sync): sync local changes and deletions")
    push_remote(archive_dir)


def build_parser():
    intro = (
        paint(f"ERR-LOG ARCHIVE (errlog-arch) v{__version__}", C.CYAN, bold=True)
        + paint(" — Terminal Error, Root-Cause, Fix & Rollback Archive", C.GREEN)
    )
    epilog = paint(
        "Commands:\n"
        "  new <title> [-t tags] [-e|--empty]   Create log locally in nano (no auto-push/pull)\n"
        "  view <target>                        Display full log content\n"
        "  search <word>                        Search log titles only (default, numbered)\n"
        "  search-keyword <text>                Search across full log contents\n"
        "  list                                 List all logs with dates/years and titles\n"
        "  delete <target> [-y]                 Delete a log entry\n"
        "  sync [-m msg]                        Pull remote and push local changes/deletions\n\n"
        "Target Shortcut (<target> for view / delete):\n"
        "  You do NOT need the full title. Pass:\n"
        "    1) A short word from the title/filename (matches first hit in sorted order, e.g. 'AHCI')\n"
        "    2) The log's 1-based number from 'list' (full sorted archive order, not 'search' numbers)\n"
        "    3) A relative file path inside the archive (e.g. '2026/12/2026-12-12_2138_...md')\n",
        C.DIM,
    )
    p = argparse.ArgumentParser(
        prog="errlog-arch",
        description=intro,
        epilog=epilog,
        formatter_class=ColoredHelpFormatter,
    )
    p.add_argument("-v", "--version", action="version", version=f"errlog-arch {__version__}")
    p.add_argument("--repo", default=DEFAULT_REPO_URL, help="GitHub repository URL")
    p.add_argument("--dir", default=str(DEFAULT_ARCHIVE_DIR), help="Local archive directory")

    sub = p.add_subparsers(dest="command", required=True)

    n = sub.add_parser(
        "new",
        help="Create a new log locally in nano (-e/--empty for title & date only)",
        formatter_class=ColoredHelpFormatter,
    )
    n.add_argument("title", help="Title of the error/problem")
    n.add_argument("-t", "--tags", default="", help="Comma-separated tags (default template)")
    n.add_argument("-e", "--empty", action="store_true", help="Create minimal log with only title and date")

    v = sub.add_parser(
        "view",
        help="Display log content using a short title word, 'list' number, or file path",
        formatter_class=ColoredHelpFormatter,
    )
    v.add_argument(
        "target",
        help="Short word in title/filename, 1-based 'list' index, or relative path (no full title needed)",
    )

    sh = sub.add_parser(
        "show",
        help="Display log content using a short title word, 'list' number, or file path",
        formatter_class=ColoredHelpFormatter,
    )
    sh.add_argument(
        "target",
        help="Short word in title/filename, 1-based 'list' index, or relative path (no full title needed)",
    )

    s = sub.add_parser(
        "search",
        help="Search log titles by default (or pass --search-keyword for log contents)",
        formatter_class=ColoredHelpFormatter,
    )
    s.add_argument("query", help="Word from log title (or keyword with --search-keyword)")
    s.add_argument("--search-keyword", action="store_true", help="Search across log contents instead of titles")

    sk = sub.add_parser(
        "search-keyword",
        help="Search across the content of all logs",
        formatter_class=ColoredHelpFormatter,
    )
    sk.add_argument("query", help="Keyword or text to search across log contents")

    sub.add_parser("list", help="List all logs with their date/year and title", formatter_class=ColoredHelpFormatter)

    d = sub.add_parser(
        "delete",
        help="Delete a log using a short title word, 'list' number, or file path",
        formatter_class=ColoredHelpFormatter,
    )
    d.add_argument(
        "target",
        help="Short word in title/filename, 1-based 'list' index, or relative path (no full title needed)",
    )
    d.add_argument("-y", "--yes", action="store_true", help="Skip confirmation prompt")
    d.add_argument("--no-push", action="store_true", help="Delete and commit locally without pushing")

    sy = sub.add_parser("sync", help="Pull remote logs and push local changes/deletions", formatter_class=ColoredHelpFormatter)
    sy.add_argument("-m", "--message", default="", help="Custom commit message")

    return p

def main():
    parser = build_parser()
    args = parser.parse_args()
    archive_dir = Path(args.dir).expanduser()

    if args.command == "new":
        ensure_archive_local(archive_dir, args.repo)
        cmd_new(args, archive_dir)
    else:
        ensure_archive_with_remote(archive_dir, args.repo)
        if args.command in ("view", "show"):
            cmd_view(args, archive_dir)
        elif args.command == "search":
            cmd_search(args, archive_dir, keyword_mode=args.search_keyword)
        elif args.command == "search-keyword":
            cmd_search(args, archive_dir, keyword_mode=True)
        elif args.command == "list":
            cmd_list(args, archive_dir)
        elif args.command == "delete":
            cmd_delete(args, archive_dir)
        elif args.command == "sync":
            cmd_sync(args, archive_dir)


if __name__ == "__main__":
    main()
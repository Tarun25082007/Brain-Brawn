#!/usr/bin/env python3
"""Pack a minimal set of repository files into a Brain-ready prompt."""

from __future__ import annotations

import argparse
import fnmatch
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULT_IGNORE_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
    "target",
    "coverage",
    ".next",
    ".vite",
}

BINARY_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".bmp",
    ".ico",
    ".svg",
    ".webp",
    ".mp4",
    ".mp3",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".pdf",
    ".zip",
    ".tar",
    ".gz",
    ".7z",
    ".jar",
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".pyc",
    ".pyo",
    ".lock",
    ".sqlite",
    ".db",
}

SECRET_EXTENSIONS = {".pem", ".key", ".p12", ".pfx"}

SECRET_GLOBS = (
    ".env*",
    "id_rsa*",
    "*secret*",
    "*credentials*",
)

LOCKFILES = {
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "poetry.lock",
    "Cargo.lock",
    "brain-context.txt",
}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for pack_brain.py."""
    parser = argparse.ArgumentParser(
        description="Pack minimal repo context for an external Browser Brain."
    )
    parser.add_argument(
        "--goal",
        default="",
        help="Task description appended at the bottom of the prompt",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional output file path when falling back from clipboard",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=120_000,
        help="Maximum file size in bytes to include (default: 120000)",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=65_000,
        help="Maximum estimated tokens before falling back to file (default: 65000)",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="Additional file/glob pattern to exclude (repeatable)",
    )
    parser.add_argument(
        "--no-clipboard",
        action="store_true",
        help="Skip clipboard and write directly to fallback file",
    )
    parser.add_argument(
        "--no-redact",
        action="store_true",
        help="Disable inline secret redaction inside packed file contents",
    )
    parser.add_argument(
        "targets",
        nargs="*",
        help="Specific files or folders to pack (defaults to full repo)",
    )
    return parser.parse_args(argv)


def is_ignored_dir(dirname: str, extra_excludes: set[str]) -> bool:
    """Return True if a directory name should be pruned from traversal."""
    lower = dirname.lower()
    if dirname in DEFAULT_IGNORE_DIRS or lower in {d.lower() for d in DEFAULT_IGNORE_DIRS}:
        return True
    for pattern in SECRET_GLOBS:
        if fnmatch.fnmatch(lower, pattern):
            return True
    for exclude in extra_excludes:
        if fnmatch.fnmatch(lower, exclude.lower()):
            return True
    return False


INLINE_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"""\b(?:mongodb(?:\+srv)?|postgres(?:ql)?|mysql|redis|amqp)://[^:\s]+:[^@\s]+@[^\s"'`]+"""),
)

INLINE_ASSIGNMENT_PATTERN = re.compile(
    r"""(?i)\b(api_key|secret_key|client_secret|password|passwd|auth_token|access_token)(\s*[:=]\s*)(["'])[^"'\r\n]{8,}\3"""
)


def redact_secrets(text: str) -> str:
    """Mask hardcoded secrets in file contents with [REDACTED_SECRET]."""
    redacted = text
    for pattern in INLINE_SECRET_PATTERNS:
        redacted = pattern.sub("[REDACTED_SECRET]", redacted)
    redacted = INLINE_ASSIGNMENT_PATTERN.sub(r'\1\2"[REDACTED_SECRET]"', redacted)
    return redacted


def make_safe_fence(content: str, min_len: int = 3) -> str:
    """Return a backtick fence strictly longer than any backtick run in content."""
    runs = re.findall(r"`+", content)
    longest = max((len(m) for m in runs), default=0)
    return "`" * max(min_len, longest + 1)


def is_ignored_file(
    path: Path, extra_excludes: set[str], root: Path | None = None
) -> bool:
    """Return True if path or any parent dir is a secret, lockfile, binary, or excluded."""
    rel_path = path
    if root is not None:
        try:
            rel_path = path.resolve().relative_to(root.resolve())
        except ValueError:
            rel_path = path

    for part in rel_path.parent.parts:
        if part in ("", "."):
            continue
        if is_ignored_dir(part, extra_excludes):
            return True

    name = rel_path.name.lower()
    posix = rel_path.as_posix().lower()
    suffix = rel_path.suffix.lower()

    if suffix in BINARY_EXTENSIONS or suffix in SECRET_EXTENSIONS:
        return True
    if rel_path.name in LOCKFILES or name in {f.lower() for f in LOCKFILES}:
        return True
    for pattern in SECRET_GLOBS:
        if fnmatch.fnmatch(name, pattern):
            return True
    for exclude in extra_excludes:
        ex = exclude.lower()
        if fnmatch.fnmatch(name, ex) or fnmatch.fnmatch(posix, ex):
            return True
    return False


def _matches_target(path_abs: Path, target_abs: list[Path]) -> bool:
    if not target_abs:
        return True
    for target in target_abs:
        if path_abs == target or target in path_abs.parents:
            return True
    return False


def collect_repo(
    root: Path,
    targets: list[Path],
    max_bytes: int,
    extra_excludes: set[str],
    redact: bool = True,
) -> tuple[list[str], list[str]]:
    """Walk root and return (posix_tree_lines, formatted_file_blocks)."""
    tree_lines: list[str] = []
    file_blocks: list[str] = []
    target_abs = [
        (t if t.is_absolute() else (root / t)).resolve() for t in targets
    ]

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in sorted(dirnames) if not is_ignored_dir(d, extra_excludes)
        ]
        rel_dir = Path(dirpath).relative_to(root)

        for filename in sorted(filenames):
            rel_path = (
                (rel_dir / filename) if rel_dir != Path(".") else Path(filename)
            )
            rel_posix = rel_path.as_posix()

            if is_ignored_file(rel_path, extra_excludes, root=root):
                continue

            tree_lines.append(rel_posix)

            full_path = Path(dirpath) / filename
            if not _matches_target(full_path.resolve(), target_abs):
                continue

            try:
                if full_path.stat().st_size <= max_bytes:
                    content = full_path.read_text(encoding="utf-8")
                    if redact:
                        content = redact_secrets(content)
                    fence = make_safe_fence(content)
                    body = content if content.endswith("\n") else f"{content}\n"
                    file_blocks.append(f"### FILE: {rel_posix}\n{fence}\n{body}{fence}")
            except (UnicodeDecodeError, OSError):
                continue

    return tree_lines, file_blocks


def build_prompt(
    tree_lines: list[str],
    file_blocks: list[str],
    scope_label: str,
    goal: str,
) -> str:
    """Assemble the Brain-ready Execution Blueprint prompt."""
    goal_block = f"\n\n## MY GOAL\n{goal.strip()}\n" if goal.strip() else ""
    return (
        "You are my Software Architect (Brain). Analyze this codebase and output ONLY a structured Execution Blueprint "
        "for my IDE builder agent (Core/Hydrogen + Brawn worker-code/worker-fast). Do NOT write full boilerplate files—output:\n"
        "1. **Architecture & Edge Cases** (concise bullets)\n"
        "2. **Exact File Plan** (path, action: CREATE/MODIFY, exact function/endpoint signatures)\n"
        "3. **Execution Steps tagged by runner:**\n"
        "   - `[CORE]` / `[HYDROGEN]`: cross-file wiring, state/auth logic, IDE plugin tasks, config changes\n"
        "   - `[WORKER-CODE]`: CRUD boilerplate, DTOs, unit tests\n"
        "   - `[WORKER-FAST]`: SQL seeds, README/API docs, Mermaid diagrams\n\n"
        "## FULL REPO TREE\n```\n"
        + "\n".join(tree_lines)
        + "\n```\n\n"
        f"## SOURCE FILES ({scope_label})\n"
        + "\n\n".join(file_blocks)
        + goal_block
    )


def copy_to_clipboard(text: str) -> tuple[bool, str]:
    """Copy text to the system clipboard across macOS, Linux, and Windows."""
    if sys.platform == "darwin":
        if shutil.which("pbcopy"):
            try:
                subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True)
                return True, "pbcopy"
            except (subprocess.SubprocessError, OSError):
                pass
        return False, "pbcopy unavailable"

    if sys.platform.startswith("win"):
        if shutil.which("clip"):
            try:
                subprocess.run(["clip"], input=text.encode("utf-16le"), check=True)
                return True, "clip"
            except (subprocess.SubprocessError, OSError):
                pass
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if ps:
            try:
                subprocess.run(
                    [ps, "-NoProfile", "-Command", "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
                    input=text.encode("utf-8"),
                    check=True,
                )
                return True, "powershell"
            except (subprocess.SubprocessError, OSError):
                pass
        return False, "Windows clipboard unavailable"

    # Linux / BSD
    candidates: list[tuple[str, list[str]]] = []
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        candidates.append(("wl-copy", ["wl-copy"]))
    if shutil.which("xclip"):
        candidates.append(("xclip", ["xclip", "-selection", "clipboard"]))
    if shutil.which("xsel"):
        candidates.append(("xsel", ["xsel", "--clipboard", "--input"]))

    for name, cmd in candidates:
        try:
            subprocess.run(cmd, input=text.encode("utf-8"), check=True)
            return True, name
        except (subprocess.SubprocessError, OSError):
            continue

    return False, "no clipboard utility found"


def write_fallback_file(text: str, out_path: Path | None) -> Path:
    """Write text as UTF-8 (no BOM) to out_path or Desktop/cwd brain-context.txt."""
    if out_path is not None:
        target = out_path
    else:
        home = Path.home()
        candidates = [
            home / "OneDrive" / "Desktop",
            home / "Desktop",
            Path.cwd(),
        ]
        base_dir = next((d for d in candidates if d.is_dir()), Path.cwd())
        target = base_dir / "brain-context.txt"

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for pack_brain.py."""
    args = parse_args(argv)
    root = Path.cwd()
    targets = [Path(t) for t in args.targets]
    extra_excludes = set(args.exclude or [])

    tree_lines, file_blocks = collect_repo(
        root=root,
        targets=targets,
        max_bytes=args.max_bytes,
        extra_excludes=extra_excludes,
        redact=not args.no_redact,
    )
    scope_label = ", ".join(args.targets) if args.targets else "FULL REPO"
    output = build_prompt(tree_lines, file_blocks, scope_label, args.goal)
    est_tokens = len(output) // 4

    if not args.no_clipboard and est_tokens <= args.max_tokens:
        ok, method = copy_to_clipboard(output)
        if ok:
            print(
                f"[CLIPBOARD:{method}] Tree: {len(tree_lines)} files | "
                f"Packed {len(file_blocks)} files (~{est_tokens} tokens). Ready to paste!"
            )
            return 0

    out_file = write_fallback_file(output, args.out)
    print(
        f"[FILE] Tree: {len(tree_lines)} files | Packed {len(file_blocks)} files "
        f"(~{est_tokens} tokens). Saved to: {out_file}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

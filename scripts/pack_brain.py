#!/usr/bin/env python3
"""Pack a minimal set of repository files into a Brain-ready prompt."""

from __future__ import annotations

import argparse
import fnmatch
import os
import re
import shlex
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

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
    "dev-dist",
    "build",
    "target",
    "coverage",
    ".next",
    ".nuxt",
    ".vite",
    ".tox",
    ".eggs",
    ".gradle",
    ".terraform",
    "out",
    "brain-packs",
}
DEFAULT_IGNORE_DIRS_LOWER: frozenset[str] = frozenset(d.lower() for d in DEFAULT_IGNORE_DIRS)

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

DATA_ASSET_EXTENSIONS = {
    ".csv",
    ".sql",
    ".ipynb",
}

TEST_DOC_DIRS = {
    "__tests__",
    "docs",
}
TEST_DOC_DIRS_LOWER: frozenset[str] = frozenset(d.lower() for d in TEST_DOC_DIRS)
TEST_FILE_GLOBS = ("*.test.*", "*.spec.*")

SECRET_EXTENSIONS = {
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".tfstate",
    ".tfvars",
    ".jks",
    ".keystore",
    ".ppk",
    ".kdbx",
}

SECRET_GLOBS = (
    ".env*",
    "id_rsa*",
    "id_ed25519*",
    "id_ecdsa*",
    "id_dsa*",
    ".npmrc",
    ".pypirc",
    ".netrc",
    "service-account*.json",
    "google-services.json",
    "kubeconfig*",
    "*.tfstate.*",
    "*secret*",
    "*credentials*",
)

LOCKFILES = {
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "poetry.lock",
    "Cargo.lock",
    "go.sum",
    "bun.lockb",
    "Pipfile.lock",
    "composer.lock",
    "Gemfile.lock",
    "npm-shrinkwrap.json",
    "brain-context.txt",
}
LOCKFILES_LOWER: frozenset[str] = frozenset(f.lower() for f in LOCKFILES)

BLOAT_GLOBS = ("*.min.js", "*.min.css", "*.map")
GENERATED_PACK_GLOBS = ("brain-*.txt",)

TARGET_LIMITS: dict[str, int] = {
    "neon": 220_000,
    "antigravity": 900_000,
    "aistudio": 1_500_000,
}

TARGET_PART_KB: dict[str, int] = {
    "neon": 220,
    "antigravity": 900,
    "aistudio": 500,
}

DEFAULT_CLIPBOARD_CHARS = 30_000
DEFAULT_MAX_BYTES = 50 * 1024
JSON_MAX_BYTES = 20 * 1024
CLIPBOARD_TOKEN_CAP = 65_000
TARGET_TOKEN_BUDGET = 120_000
HARD_TOKEN_CEILING = 150_000
FULL_MODE_MAX_TOKENS = 400_000
DIFF_MAX_CHARS = 12_000
TEST_TAIL_LINES = 120
TEST_TIMEOUT_SEC = 60


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for pack_brain.py."""
    parser = argparse.ArgumentParser(
        description="Pack minimal repo context for an external Browser Brain."
    )
    parser.add_argument(
        "--goal",
        default="",
        help="Task description placed above ## SOURCE FILES in the prompt",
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
        default=DEFAULT_MAX_BYTES,
        help=f"Maximum file size in bytes to include (default: {DEFAULT_MAX_BYTES})",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=None,
        help="Optional token cap; forces file fallback if exceeded and caps pack budget at max_tokens * 4 bytes",
    )
    parser.add_argument(
        "--tree-only",
        action="store_true",
        help="Pack only Brain header, FULL REPO TREE, MY GOAL, and optional diff/test output (no source file bodies)",
    )
    parser.add_argument(
        "--include",
        "--scope",
        dest="include",
        nargs="+",
        action="extend",
        default=[],
        help="Keep full repo tree, but only inline source files matching these relative POSIX prefixes or globs",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help=f"Raise token budget to {FULL_MODE_MAX_TOKENS} tokens and write .txt file when exceeding {CLIPBOARD_TOKEN_CAP} tokens",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="Additional file/glob pattern to exclude (repeatable)",
    )
    parser.add_argument(
        "--files",
        nargs="+",
        action="extend",
        default=[],
        help="Explicit file/folder paths to pack (merges with positional targets)",
    )
    parser.add_argument(
        "--diff",
        action="store_true",
        help="Include git diff HEAD (redacted, truncated at 12,000 chars)",
    )
    parser.add_argument(
        "--test",
        action="store_true",
        help="Run unit tests and include tail output + exit code",
    )
    parser.add_argument(
        "--test-cmd",
        default=None,
        help="Custom test command (parsed with shlex.split, shell=False)",
    )
    parser.add_argument(
        "--tag",
        default=None,
        help="Optional tag slug for parallel-safe output filenames",
    )
    parser.add_argument(
        "--target",
        choices=("neon", "antigravity", "aistudio"),
        default="neon",
        help="Target Brain surface budget preset (default: neon)",
    )
    parser.add_argument(
        "--clipboard-chars",
        type=int,
        default=DEFAULT_CLIPBOARD_CHARS,
        help=f"Max characters before falling back from clipboard to file (default: {DEFAULT_CLIPBOARD_CHARS})",
    )
    parser.add_argument(
        "--split",
        action="store_true",
        help="Split pack across multiple files on file boundaries (always writes to disk)",
    )
    parser.add_argument(
        "--part-kb",
        type=int,
        default=None,
        help="Max kilobytes per part when --split is used (defaults by --target)",
    )
    parser.add_argument(
        "--max-parts",
        type=int,
        default=10,
        help="Maximum number of parts when --split is used (default: 10)",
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
        "--no-skills",
        action="store_true",
        help="Skip automatic Antigravity skill discovery",
    )
    parser.add_argument(
        "--with-tests",
        action="store_true",
        help="Include test and docs files/directories (*.test.*, *.spec.*, __tests__/, docs/) excluded by default",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview matched files, skipped files, and estimated token count without copying or writing output",
    )
    parser.add_argument(
        "targets",
        nargs="*",
        help="Specific files or folders to pack (defaults to full repo)",
    )
    args = parser.parse_args(argv)
    if args.max_bytes < 1:
        parser.error("--max-bytes must be a positive integer (>= 1)")
    if args.max_tokens is not None and args.max_tokens < 1:
        parser.error("--max-tokens must be a positive integer (>= 1)")
    if args.clipboard_chars < 1:
        parser.error("--clipboard-chars must be a positive integer (>= 1)")
    if args.part_kb is not None and args.part_kb < 1:
        parser.error("--part-kb must be a positive integer (>= 1)")
    if args.max_parts < 1:
        parser.error("--max-parts must be a positive integer (>= 1)")
    if args.tree_only and (args.full or args.include):
        parser.error("--tree-only cannot be combined with --full or --include")
    return args


def is_ignored_dir(
    dirname: str,
    extra_excludes: set[str],
    *,
    with_tests: bool = False,
) -> bool:
    """Return True if a directory name should be pruned from traversal."""
    lower = dirname.lower()
    if dirname in DEFAULT_IGNORE_DIRS or lower in DEFAULT_IGNORE_DIRS_LOWER:
        return True
    if not with_tests and lower in TEST_DOC_DIRS_LOWER:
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
    re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----[\s\S]*"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bnpm_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"(?i)\bAWS_SECRET(?:_ACCESS_KEY)?\s*[:=]\s*\S+"),
    re.compile(r"""\b(?:mongodb(?:\+srv)?|postgres(?:ql)?|mysql|redis|amqp)://(?:[^:\s@]+:[^@\s]+|:[^@\s]+)@[^\s"'`]+"""),
)

INLINE_ASSIGNMENT_PATTERN = re.compile(
    r"""(?i)(?<![A-Za-z0-9_])(["']?)([A-Z0-9_]*(?:api_key|secret_key|client_secret|password|passwd|auth_token|access_token))\1(\s*[:=]\s*)(["'])[^"'\r\n]{8,}\4"""
)

ENV_UNQUOTED_ASSIGNMENT_PATTERN = re.compile(
    r"""(?m)^([A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASSWORD)\s*=\s*)([^\s"'#][^\s#]{7,})"""
)

COMPOSE_DEFAULT_SECRET_PATTERN = re.compile(
    r"""\$\{([A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASSWORD|PASS|PWD)[A-Z0-9_]*:-)([^}\s]+)\}"""
)

CONFIG_SECRET_EXTS = (".yml", ".yaml", ".properties", ".toml")

CONFIG_UNQUOTED_ASSIGNMENT_PATTERN = re.compile(
    r"""(?mi)^(\s*[A-Z0-9_.-]*(?:KEY|SECRET|TOKEN|PASSWORD|PASS|PWD)\s*[:=]\s*)(?!\$\{)(?!\[REDACTED_SECRET\])([^\s"'#][^\s#]{11,})"""
)


def redact_secrets(text: str, *, filename: str | None = None) -> str:
    """Mask hardcoded secrets in file contents with [REDACTED_SECRET]."""
    redacted = COMPOSE_DEFAULT_SECRET_PATTERN.sub(r"${\1[REDACTED_SECRET]}", text)
    for pattern in INLINE_SECRET_PATTERNS:
        redacted = pattern.sub("[REDACTED_SECRET]", redacted)
    redacted = INLINE_ASSIGNMENT_PATTERN.sub(r'\1\2\1\3"[REDACTED_SECRET]"', redacted)
    redacted = ENV_UNQUOTED_ASSIGNMENT_PATTERN.sub(r"\1[REDACTED_SECRET]", redacted)
    if filename and filename.lower().endswith(CONFIG_SECRET_EXTS):
        redacted = CONFIG_UNQUOTED_ASSIGNMENT_PATTERN.sub(r"\1[REDACTED_SECRET]", redacted)
    return redacted


def make_safe_fence(content: str, min_len: int = 3) -> str:
    """Return a backtick fence strictly longer than any backtick run in content."""
    runs = re.findall(r"`+", content)
    longest = max((len(m) for m in runs), default=0)
    return "`" * max(min_len, longest + 1)


def withheld_reason(
    path: Path,
    extra_excludes: set[str],
    root: Path | None = None,
    root_resolved: Path | None = None,
    path_resolved: Path | None = None,
    with_tests: bool = False,
) -> str | None:
    """Return a short reason if path should be withheld/ignored, else None."""
    rel_path = path
    check_parents = True
    if root is not None or root_resolved is not None:
        try:
            r_res = root_resolved if root_resolved is not None else root.resolve()  # type: ignore[union-attr]
            p_res = path_resolved if path_resolved is not None else path.resolve()
            rel_path = p_res.relative_to(r_res)
        except (ValueError, RuntimeError, OSError):
            rel_path = path
            check_parents = False

    if check_parents:
        for part in rel_path.parent.parts:
            if part in ("", "."):
                continue
            if is_ignored_dir(part, extra_excludes, with_tests=with_tests):
                return "secret_dir" if any(fnmatch.fnmatch(part.lower(), p) for p in SECRET_GLOBS) else "excluded_dir"

    name = rel_path.name.lower()
    posix = rel_path.as_posix().lower()
    suffix = rel_path.suffix.lower()

    if suffix in SECRET_EXTENSIONS:
        return "secret_ext"
    for pattern in SECRET_GLOBS:
        if fnmatch.fnmatch(name, pattern):
            return "secret_glob"
    if suffix in BINARY_EXTENSIONS:
        return "binary"
    if suffix in DATA_ASSET_EXTENSIONS:
        return "data_asset"
    if rel_path.name in LOCKFILES or name in LOCKFILES_LOWER:
        return "lockfile"
    if not with_tests:
        for pattern in TEST_FILE_GLOBS:
            if fnmatch.fnmatch(name, pattern):
                return "test_or_doc"
    for pattern in BLOAT_GLOBS:
        if fnmatch.fnmatch(name, pattern):
            return "bloat"
    for pattern in GENERATED_PACK_GLOBS:
        if fnmatch.fnmatch(name, pattern):
            return "generated_pack"
    for exclude in extra_excludes:
        ex = exclude.lower()
        if fnmatch.fnmatch(name, ex) or fnmatch.fnmatch(posix, ex):
            return "excluded"
    return None


def is_ignored_file(
    path: Path,
    extra_excludes: set[str],
    root: Path | None = None,
    root_resolved: Path | None = None,
    path_resolved: Path | None = None,
    with_tests: bool = False,
) -> bool:
    """Return True if path or any repo-relative parent dir is a secret, lockfile, binary, or excluded."""
    return (
        withheld_reason(
            path,
            extra_excludes,
            root=root,
            root_resolved=root_resolved,
            path_resolved=path_resolved,
            with_tests=with_tests,
        )
        is not None
    )


def _matches_target(path_abs: Path, target_abs: list[Path]) -> bool:
    if not target_abs:
        return True
    for target in target_abs:
        if path_abs == target or target in path_abs.parents:
            return True
    return False


def _matches_include(rel_posix: str, include_patterns: list[str]) -> bool:
    """Return True if rel_posix matches any --include prefix or glob."""
    if not include_patterns:
        return True
    for raw in include_patterns:
        pat = raw.replace("\\", "/").strip()
        if pat.startswith("./"):
            pat = pat[2:]
        pat = pat.strip("/")
        if not pat:
            return True
        if rel_posix == pat or rel_posix.startswith(pat + "/") or fnmatch.fnmatch(rel_posix, pat):
            return True
    return False


class CollectResult(NamedTuple):
    """Structured result from collect_repo_ex."""

    tree_lines: list[str]
    file_blocks: list[str]
    skipped: list[tuple[str, str]]
    withheld: list[tuple[str, str]]
    skipped_details: list[tuple[str, int, str]] = []
    outside_include: list[str] = []


def list_git_candidates(root: Path) -> list[Path] | None:
    """Return non-ignored repo files via git ls-files, or None if git is unavailable."""
    try:
        proc = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard", "-z"],
            cwd=str(root),
            capture_output=True,
            timeout=10,
        )
    except (subprocess.SubprocessError, OSError):
        return None
    if proc.returncode != 0:
        return None
    raw = proc.stdout.decode("utf-8", errors="replace")
    paths: list[Path] = []
    for entry in raw.split("\0"):
        if entry:
            paths.append(root / entry)
    return paths


def cap_tree(tree_lines: list[str], max_lines: int = 2000) -> list[str]:
    """Truncate tree_lines at max_lines with a summary notice if exceeded."""
    if len(tree_lines) <= max_lines:
        return tree_lines
    omitted_count = len(tree_lines) - max_lines
    return [*tree_lines[:max_lines], f"... ({omitted_count} more files truncated)"]


def collect_repo_ex(
    root: Path,
    targets: list[Path],
    max_bytes: int,
    extra_excludes: set[str],
    redact: bool = True,
    candidates: list[Path] | None = None,
    include_withheld_in_tree: bool = True,
    include_patterns: list[str] | None = None,
    tree_only: bool = False,
    with_tests: bool = False,
) -> CollectResult:
    """Walk root (or git candidates) and return CollectResult."""
    tree_lines: list[str] = []
    file_blocks: list[str] = []
    skipped: list[tuple[str, str]] = []
    withheld: list[tuple[str, str]] = []
    skipped_details: list[tuple[str, int, str]] = []
    outside_include: list[str] = []
    root_resolved = root.resolve()
    target_abs: list[Path] = []
    for t in targets:
        try:
            target_abs.append((t if t.is_absolute() else (root / t)).resolve())
        except (OSError, RuntimeError):
            continue

    if candidates is None:
        candidates = list_git_candidates(root)

    if candidates is not None:
        iter_paths = sorted(candidates, key=lambda p: p.as_posix())
    else:
        iter_paths = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                d
                for d in sorted(dirnames)
                if not is_ignored_dir(d, extra_excludes, with_tests=with_tests)
            ]
            for filename in sorted(filenames):
                iter_paths.append(Path(dirpath) / filename)

    limit_kb = max(1, max_bytes // 1024)

    for full_path in iter_paths:
        try:
            rel_path = full_path.relative_to(root)
        except ValueError:
            continue
        rel_posix = rel_path.as_posix()

        try:
            resolved_target = full_path.resolve()
        except (OSError, RuntimeError):
            skipped.append((rel_posix, "unreadable_or_binary"))
            if include_withheld_in_tree:
                tree_lines.append(f"{rel_posix} (skipped: unreadable/binary)")
                skipped_details.append((rel_posix, 0, "unreadable_or_binary"))
            continue

        reason = withheld_reason(
            full_path,
            extra_excludes,
            root_resolved=root_resolved,
            path_resolved=resolved_target,
            with_tests=with_tests,
        )
        if reason is not None:
            if reason in {"secret_ext", "secret_glob"}:
                withheld.append((rel_posix, reason))
                if include_withheld_in_tree:
                    tree_lines.append(f"{rel_posix} (withheld: {reason})")
            continue

        if full_path.is_symlink() and not resolved_target.is_relative_to(root_resolved):
            skipped.append((rel_posix, "symlink_outside_root"))
            continue

        try:
            file_size = full_path.stat().st_size
        except OSError:
            skipped.append((rel_posix, "unreadable_or_binary"))
            if include_withheld_in_tree:
                tree_lines.append(f"{rel_posix} (skipped: unreadable/binary)")
                skipped_details.append((rel_posix, 0, "unreadable_or_binary"))
            continue

        if (
            full_path.suffix.lower() == ".json"
            and file_size > JSON_MAX_BYTES
            and resolved_target not in target_abs
        ):
            size_kb = max(1, (file_size + 1023) // 1024)
            tree_lines.append(
                f"{rel_posix} (skipped: .json >20KB)" if include_withheld_in_tree else rel_posix
            )
            skipped.append((rel_posix, "json_over_20kb"))
            skipped_details.append((rel_posix, size_kb, ">20KB (.json cap)"))
            continue

        if file_size > max_bytes:
            size_kb = max(1, (file_size + 1023) // 1024)
            tree_lines.append(
                f"{rel_posix} (skipped: >{limit_kb}KB)" if include_withheld_in_tree else rel_posix
            )
            skipped.append((rel_posix, "exceeds_max_bytes"))
            skipped_details.append((rel_posix, size_kb, f">{limit_kb}KB (exceeds --max-bytes)"))
            continue

        if tree_only:
            tree_lines.append(rel_posix)
            continue

        if not _matches_target(resolved_target, target_abs):
            tree_lines.append(rel_posix)
            continue

        if include_patterns and not _matches_include(rel_posix, include_patterns):
            tree_lines.append(rel_posix)
            outside_include.append(rel_posix)
            continue

        try:
            content = full_path.read_text(encoding="utf-8")
            if redact:
                content = redact_secrets(content, filename=rel_posix)
            fence = make_safe_fence(content)
            body = content if content.endswith("\n") else f"{content}\n"
            tree_lines.append(rel_posix)
            file_blocks.append(f"### FILE: {rel_posix}\n{fence}\n{body}{fence}")
        except (UnicodeDecodeError, OSError):
            size_kb = max(1, (file_size + 1023) // 1024)
            tree_lines.append(
                f"{rel_posix} (skipped: unreadable/binary)" if include_withheld_in_tree else rel_posix
            )
            skipped.append((rel_posix, "unreadable_or_binary"))
            skipped_details.append((rel_posix, size_kb, "unreadable_or_binary"))
            continue

    return CollectResult(
        tree_lines=tree_lines,
        file_blocks=file_blocks,
        skipped=skipped,
        withheld=withheld,
        skipped_details=skipped_details,
        outside_include=outside_include,
    )


def collect_repo(
    root: Path,
    targets: list[Path],
    max_bytes: int,
    extra_excludes: set[str],
    redact: bool = True,
) -> tuple[list[str], list[str], list[tuple[str, str]]]:
    """Walk root and return (posix_tree_lines, formatted_file_blocks, skipped_files)."""
    res = collect_repo_ex(
        root=root,
        targets=targets,
        max_bytes=max_bytes,
        extra_excludes=extra_excludes,
        redact=redact,
        include_withheld_in_tree=False,
    )
    return res.tree_lines, res.file_blocks, res.skipped


def _extract_block_rel_path(block: str) -> str:
    """Extract relative POSIX path from a formatted file block header."""
    first_line = block.split("\n", 1)[0]
    if first_line.startswith("### FILE: "):
        return first_line[len("### FILE: "):].strip()
    return "unknown"


def _format_omitted_section(omitted: list[tuple[str, int]]) -> str:
    """Format the ## OMITTED FILES (Budget Reached) section."""
    if not omitted:
        return ""
    lines = ["## OMITTED FILES (Budget Reached)"]
    for rel_posix, size_kb in omitted:
        lines.append(f"- `{rel_posix}` ({size_kb} KB)")
    return "\n".join(lines) + "\n"


def _format_skipped_omitted_section(skipped_details: list[tuple[str, int, str]]) -> str:
    """Format the ## OMITTED FILES (Skipped) section for oversized or unreadable files."""
    if not skipped_details:
        return ""
    lines = ["## OMITTED FILES (Skipped)"]
    for rel_posix, size_kb, reason in skipped_details:
        lines.append(f"- `{rel_posix}` ({size_kb} KB - {reason})")
    return "\n".join(lines) + "\n"


def _format_outside_include_section(outside_include: list[str]) -> str:
    """Format the ## OMITTED FILES (Outside --include scope) section."""
    if not outside_include:
        return ""
    lines = ["## OMITTED FILES (Outside --include scope)"]
    for rel_posix in outside_include:
        lines.append(f"- `{rel_posix}`")
    return "\n".join(lines) + "\n"


def build_pull_command() -> str:
    """Return a portable runnable pack_brain.py pull command for CONTEXT PULL PROTOCOL."""
    return 'python scripts/pack_brain.py --files <paths> [--diff] [--test] --goal "<short goal>"'


_FRONTMATTER_RE = re.compile(r"^\s*---\r?\n(.*?)\r?\n---(?:\r?\n|$)", re.DOTALL)
_FM_NAME_RE = re.compile(r"(?m)^name\s*:\s*(.+?)\s*$")
_FM_DESC_RE = re.compile(r"(?ms)^description\s*:\s*(.*?)(?=\r?\n[A-Za-z0-9_-]+\s*:|\Z)")


def _strip_yaml_quotes(value: str) -> str:
    """Strip matching surrounding single or double quotes from a YAML scalar."""
    v = value.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
        return v[1:-1].strip()
    return v


def discover_antigravity_skills(repo_root: Path) -> list[dict[str, str]]:
    """Discover workspace and global Antigravity skills one level deep from */SKILL.md."""
    scan_roots: list[tuple[Path, str]] = [
        (repo_root / ".agents" / "skills", "workspace"),
        (repo_root / ".agent" / "skills", "workspace"),
        (Path.home() / ".gemini" / "config" / "skills", "global"),
    ]
    skills_by_name: dict[str, dict[str, str]] = {}

    for skills_dir, scope in scan_roots:
        if not skills_dir.is_dir():
            continue
        try:
            entries = sorted(skills_dir.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue

        for entry in entries:
            if not entry.is_dir():
                continue
            skill_md = entry / "SKILL.md"
            if not skill_md.is_file():
                continue
            try:
                raw_text = skill_md.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue

            fm_match = _FRONTMATTER_RE.match(raw_text)
            if not fm_match:
                continue
            frontmatter = fm_match.group(1)

            name_match = _FM_NAME_RE.search(frontmatter)
            name = _strip_yaml_quotes(name_match.group(1)) if name_match else entry.name
            if not name:
                name = entry.name
            name = redact_secrets(name)

            if name.lower() == "pack-for-brain":
                continue

            desc_match = _FM_DESC_RE.search(frontmatter)
            desc = ""
            if desc_match:
                raw_desc = desc_match.group(1).strip()
                if raw_desc.startswith(("|", ">")):
                    raw_desc = raw_desc[1:].strip()
                raw_desc = _strip_yaml_quotes(raw_desc)
                desc = " ".join(raw_desc.split())
                if len(desc) > 200:
                    desc = desc[:197].rstrip() + "..."
                desc = redact_secrets(desc)

            key = name.lower()
            if key not in skills_by_name:
                skills_by_name[key] = {
                    "name": name,
                    "scope": scope,
                    "description": desc,
                }

    return sorted(skills_by_name.values(), key=lambda s: s["name"].lower())


def _format_skills_section(skills: list[dict[str, str]] | None) -> str:
    """Format ## INSTALLED ANTIGRAVITY SKILLS bullet list if skills are present."""
    if not skills:
        return ""
    lines = ["## INSTALLED ANTIGRAVITY SKILLS"]
    for skill in skills:
        desc = skill.get("description", "")
        if desc:
            lines.append(f"- `{skill['name']}` ({skill['scope']}): {desc}")
        else:
            lines.append(f"- `{skill['name']}` ({skill['scope']})")
    return "\n".join(lines) + "\n\n"


def _build_prompt_parts(
    tree_lines: list[str],
    scope_label: str,
    goal: str,
    diff_text: str | None = None,
    test_result: tuple[int, str] | None = None,
    omitted: list[tuple[str, int]] | None = None,
    skipped_details: list[tuple[str, int, str]] | None = None,
    outside_include: list[str] | None = None,
    skills: list[dict[str, str]] | None = None,
) -> tuple[str, str]:
    """Build (prefix, suffix) around ## SOURCE FILES for budget/split assembly."""
    goal_block = f"\n## MY GOAL\n{goal.strip()}\n" if goal.strip() else ""
    pull_cmd = build_pull_command()
    skills_section = _format_skills_section(skills)
    prefix = (
        "You are my Software Architect (Brain). Analyze this codebase and output ONLY a structured Execution Blueprint "
        "for my IDE builder agent (Core/Hydrogen + Brawn worker-code/worker-fast). "
        "Output the complete Execution Blueprint in ONE response. Never split into Part 1 / Part 2 or ask the user to reply 'continue'. "
        "Do NOT write full boilerplate files—output:\n"
        "1. **Architecture & Edge Cases** (concise bullets)\n"
        "2. **Exact File Plan** (path, action: CREATE/MODIFY, exact function/endpoint signatures)\n"
        "3. **Execution Steps tagged by runner:**\n"
        "   - `[CORE]` / `[HYDROGEN]`: cross-file wiring, state/auth logic, IDE plugin tasks, config changes\n"
        "   - `[WORKER-CODE]`: CRUD boilerplate, DTOs, unit tests\n"
        "   - `[WORKER-FAST]`: SQL seeds, README/API docs, Mermaid diagrams\n"
        "   - Check `## INSTALLED ANTIGRAVITY SKILLS`. Whenever a step matches an installed skill, explicitly command the IDE agent to invoke it by exact name: "
        "`[HYDROGEN | SKILL: <skill-name>] — Use the installed Antigravity skill '<skill-name>' (/<skill-name>) to ...`. Never invent skill names that are not listed.\n\n"
        "## CONTEXT PULL PROTOCOL\n"
        "If critical files, diffs, or test outputs are missing and you cannot write an accurate blueprint, "
        "do NOT guess. Respond ONLY with a single runnable command:\n"
        f"`{pull_cmd}`\n\n"
        + skills_section
        + "## FULL REPO TREE\n```\n"
        + "\n".join(cap_tree(tree_lines))
        + "\n```\n"
        + goal_block
        + f"\n## SOURCE FILES ({scope_label})\n"
    )

    suffix_parts: list[str] = []
    if diff_text is not None:
        diff_body = diff_text.strip() or "(no uncommitted changes)"
        diff_fence = make_safe_fence(diff_body)
        suffix_parts.append(f"## GIT DIFF\n{diff_fence}diff\n{diff_body}\n{diff_fence}\n")
    if test_result is not None:
        exit_code, test_out = test_result
        test_body = test_out.strip() or "(no output)"
        test_fence = make_safe_fence(test_body)
        suffix_parts.append(
            f"## TEST OUTPUT (exit code {exit_code})\n{test_fence}\n{test_body}\n{test_fence}\n"
        )
    if skipped_details:
        suffix_parts.append(_format_skipped_omitted_section(skipped_details))
    if outside_include:
        suffix_parts.append(_format_outside_include_section(outside_include))
    if omitted:
        suffix_parts.append(_format_omitted_section(omitted))

    suffix = ("\n\n" + "\n".join(suffix_parts)) if suffix_parts else ""
    return prefix, suffix


def _format_skipped_placeholders(
    skipped_details: list[tuple[str, int, str]] | None,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> str:
    """Return one-line [SKIPPED: ...] placeholders for files exceeding max_bytes."""
    if not skipped_details:
        return ""
    limit_kb = max(1, max_bytes // 1024)
    lines: list[str] = []
    for rel_posix, size_kb, reason in skipped_details:
        if "exceeds --max-bytes" in reason:
            lines.append(f"[SKIPPED: {rel_posix} ({size_kb}KB) — exceeds {limit_kb}KB cap]")
    return "\n".join(lines)


def rank_heaviest_files(file_blocks: list[str], top_n: int = 10) -> list[tuple[str, int]]:
    """Return top_n (rel_posix, est_tokens) pairs sorted descending by estimated token count."""
    ranked: list[tuple[str, int]] = []
    for block in file_blocks:
        if not block.startswith("### FILE: "):
            continue
        ranked.append((_extract_block_rel_path(block), len(block) // 4))
    ranked.sort(key=lambda item: (-item[1], item[0]))
    return ranked[:top_n]


def format_token_manifest(
    est_tokens: int,
    file_blocks: list[str],
    scope_label: str,
) -> str:
    """Build a 5-line top-of-file token manifest for the generated pack."""
    top5 = rank_heaviest_files(file_blocks, top_n=5)
    file_count = sum(1 for b in file_blocks if b.startswith("### FILE: "))
    formatted = [f"{i}. {path} (~{tok:,}t)" for i, (path, tok) in enumerate(top5, start=1)]
    line4 = "  " + (" | ".join(formatted[:3]) if formatted[:3] else "(none)")
    line5 = "  " + (" | ".join(formatted[3:5]) if formatted[3:5] else "=====================")
    return "\n".join(
        [
            "=== PACK MANIFEST ===",
            f"Estimated tokens: ~{est_tokens:,} | Included files: {file_count} | Scope: {scope_label}",
            "Top 5 heaviest included files:",
            line4,
            line5,
        ]
    ) + "\n\n"


def prepend_token_manifest(
    output: str,
    file_blocks: list[str],
    scope_label: str,
) -> tuple[str, int]:
    """Prepend the 5-line token manifest and return (final_output, est_tokens)."""
    draft_manifest = format_token_manifest(len(output) // 4, file_blocks, scope_label)
    est_tokens = (len(output) + len(draft_manifest)) // 4
    manifest = format_token_manifest(est_tokens, file_blocks, scope_label)
    final_output = manifest + output
    return final_output, len(final_output) // 4


def build_prompt(
    tree_lines: list[str],
    file_blocks: list[str],
    scope_label: str,
    goal: str,
    diff_text: str | None = None,
    test_result: tuple[int, str] | None = None,
    omitted: list[tuple[str, int]] | None = None,
    skipped_details: list[tuple[str, int, str]] | None = None,
    outside_include: list[str] | None = None,
    tree_only: bool = False,
    skills: list[dict[str, str]] | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> str:
    """Assemble the Brain-ready Execution Blueprint prompt."""
    prefix, suffix = _build_prompt_parts(
        tree_lines=tree_lines,
        scope_label=scope_label,
        goal=goal,
        diff_text=diff_text,
        test_result=test_result,
        omitted=omitted,
        skipped_details=skipped_details,
        outside_include=outside_include,
        skills=skills,
    )
    if tree_only:
        body = "(omitted: --tree-only mode — request exact files via Context Pull Protocol)"
    else:
        placeholders = _format_skipped_placeholders(skipped_details, max_bytes=max_bytes)
        parts_body = list(file_blocks)
        if placeholders:
            parts_body.append(placeholders)
        body = "\n\n".join(parts_body)
    return prefix + body + suffix


def _omitted_overhead_bytes(omitted: list[tuple[str, int]], has_suffix: bool) -> int:
    """Return extra UTF-8 bytes added to suffix when omitted is non-empty."""
    if not omitted:
        return 0
    sep = 1 if has_suffix else 2
    return sep + len(_format_omitted_section(omitted).encode("utf-8"))


def apply_pack_budget(
    prefix: str,
    file_blocks: list[str],
    suffix: str,
    max_pack_bytes: int,
    reserve_bytes: int = 0,
) -> tuple[list[str], list[tuple[str, int]]]:
    """Greedily include file_blocks within max_pack_bytes; return (included, omitted)."""
    included: list[str] = []
    omitted: list[tuple[str, int]] = []
    base_bytes = len(prefix.encode("utf-8")) + len(suffix.encode("utf-8")) + max(0, reserve_bytes)
    has_suffix = bool(suffix)
    packed_bytes = 0

    for block in file_blocks:
        sep_bytes = 2 if included else 0
        block_bytes = len(block.encode("utf-8"))
        omitted_bytes = _omitted_overhead_bytes(omitted, has_suffix)
        if base_bytes + packed_bytes + sep_bytes + block_bytes + omitted_bytes <= max_pack_bytes:
            included.append(block)
            packed_bytes += sep_bytes + block_bytes
        else:
            rel_posix = _extract_block_rel_path(block)
            size_kb = max(1, (block_bytes + 1023) // 1024)
            omitted.append((rel_posix, size_kb))

    while included and (
        base_bytes + packed_bytes + _omitted_overhead_bytes(omitted, has_suffix) > max_pack_bytes
    ):
        popped = included.pop()
        popped_bytes = len(popped.encode("utf-8"))
        packed_bytes -= popped_bytes + (2 if included else 0)
        omitted.append((_extract_block_rel_path(popped), max(1, (popped_bytes + 1023) // 1024)))

    return included, omitted


def split_pack(
    repo_name: str,
    prefix: str,
    file_blocks: list[str],
    suffix: str,
    part_max_bytes: int,
    max_parts: int = 10,
) -> tuple[list[str], list[tuple[str, int]]]:
    """Split file_blocks on file boundaries into up to max_parts parts."""
    buckets: list[list[str]] = [[]]
    prefix_bytes = len(prefix.encode("utf-8"))
    current_bytes = prefix_bytes + 64  # reserve for Part X/Y header
    overflow: list[tuple[str, int]] = []

    for idx, block in enumerate(file_blocks):
        block_bytes = len(block.encode("utf-8"))
        sep_bytes = 2 if buckets[-1] else 0
        if buckets[-1] and (current_bytes + sep_bytes + block_bytes > part_max_bytes):
            if len(buckets) >= max_parts:
                for rem in file_blocks[idx:]:
                    rem_bytes = len(rem.encode("utf-8"))
                    overflow.append((_extract_block_rel_path(rem), max(1, (rem_bytes + 1023) // 1024)))
                break
            buckets.append([block])
            current_bytes = 64 + block_bytes
        else:
            buckets[-1].append(block)
            current_bytes += sep_bytes + block_bytes

    def _bucket_bytes(idx: int, bkt: list[str]) -> int:
        total = 64 + (prefix_bytes if idx == 0 else 0)
        if bkt:
            total += sum(len(b.encode("utf-8")) for b in bkt) + 2 * (len(bkt) - 1)
        return total

    def _final_suffix(ovf: list[tuple[str, int]]) -> str:
        omitted_sec = _format_omitted_section(ovf)
        if not omitted_sec:
            return suffix
        return suffix + (("\n" + omitted_sec) if suffix else ("\n\n" + omitted_sec))

    # Reserve bytes for final_suffix on the last bucket so it does not exceed part_max_bytes.
    suffix_bytes = len(_final_suffix(overflow).encode("utf-8"))
    if buckets[-1] and _bucket_bytes(len(buckets) - 1, buckets[-1]) + suffix_bytes > part_max_bytes:
        if len(buckets) < max_parts and len(buckets[-1]) > 1:
            moved: list[str] = []
            while len(buckets[-1]) > 1 and (
                _bucket_bytes(len(buckets) - 1, buckets[-1]) > part_max_bytes
                or _bucket_bytes(len(buckets), moved) + suffix_bytes <= part_max_bytes
            ):
                candidate = buckets[-1].pop()
                cand_list = [candidate, *moved]
                if moved and _bucket_bytes(len(buckets), cand_list) + suffix_bytes > part_max_bytes:
                    buckets[-1].append(candidate)
                    break
                moved = cand_list
                if _bucket_bytes(len(buckets) - 1, buckets[-1]) <= part_max_bytes:
                    break
            if moved:
                buckets.append(moved)

        # If the final bucket still exceeds part_max_bytes with final_suffix, move trailing blocks to overflow.
        prepended: list[tuple[str, int]] = []
        while len(buckets[-1]) > 1 and (
            _bucket_bytes(len(buckets) - 1, buckets[-1])
            + len(_final_suffix([*prepended, *overflow]).encode("utf-8"))
            > part_max_bytes
        ):
            popped = buckets[-1].pop()
            popped_bytes = len(popped.encode("utf-8"))
            prepended.insert(0, (_extract_block_rel_path(popped), max(1, (popped_bytes + 1023) // 1024)))
        if prepended:
            overflow = [*prepended, *overflow]

    total_parts = len(buckets)
    parts: list[str] = []
    final_suffix = _final_suffix(overflow)

    for i, bucket in enumerate(buckets, start=1):
        header = f"Part {i}/{total_parts} | Repo: {repo_name}\n\n"
        body_parts: list[str] = [header]
        if i == 1:
            body_parts.append(prefix)
        body_parts.append("\n\n".join(bucket))
        if i == total_parts and final_suffix:
            body_parts.append(final_suffix)
        parts.append("".join(body_parts))

    return parts, overflow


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
                    [
                        ps,
                        "-NoProfile",
                        "-Command",
                        "[Console]::InputEncoding = [System.Text.Encoding]::UTF8; Set-Clipboard -Value ([Console]::In.ReadToEnd())",
                    ],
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


def _slugify(value: str) -> str:
    """Convert a string to a lowercase filesystem-safe slug."""
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip()).strip("-").lower()
    return slug or "pack"


def build_output_path(
    repo_root: Path,
    tag: str | None = None,
    out_path: Path | None = None,
    now: datetime | None = None,
    base_dir: Path | None = None,
    part_index: int | None = None,
) -> Path:
    """Build parallel-safe output path in <desktop_or_cwd>/brain-packs/ or at out_path."""
    if out_path is not None:
        if part_index is not None:
            return out_path.with_name(f"{out_path.stem}-part{part_index}{out_path.suffix}")
        return out_path

    if base_dir is None:
        env_pack_dir = os.environ.get("BRAIN_PACK_DIR", "").strip()
        if env_pack_dir:
            packs_dir = Path(env_pack_dir).expanduser()
        else:
            home = Path.home()
            candidates = [
                home / "OneDrive" / "Desktop",
                home / "Desktop",
                Path.cwd(),
            ]
            base_dir = next((d for d in candidates if d.is_dir()), Path.cwd())
            packs_dir = base_dir / "brain-packs"
    else:
        packs_dir = base_dir / "brain-packs"
    repo_slug = _slugify(repo_root.resolve().name)
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    tag_part = f"-{_slugify(tag)}" if tag and tag.strip() else ""
    part_suffix = f"-part{part_index}" if part_index is not None else ""
    return packs_dir / f"brain-{repo_slug}{tag_part}-{stamp}{part_suffix}.txt"


def _git_exclude_pathspecs() -> list[str]:
    """Return git :(exclude) pathspecs matching secret files, lockfiles, and bloat."""
    patterns: list[str] = []
    for glob in (*SECRET_GLOBS, *BLOAT_GLOBS, *GENERATED_PACK_GLOBS):
        patterns.append(f":(exclude,glob)**/{glob}")
        patterns.append(f":(exclude,glob){glob}")
    for ext in SECRET_EXTENSIONS:
        patterns.append(f":(exclude,glob)**/*{ext}")
        patterns.append(f":(exclude,glob)*{ext}")
    for lf in LOCKFILES:
        patterns.append(f":(exclude,glob)**/{lf}")
        patterns.append(f":(exclude,glob){lf}")
    return patterns


def collect_git_diff(
    root: Path,
    max_chars: int = DIFF_MAX_CHARS,
    redact: bool = True,
    pathspecs: list[str] | None = None,
) -> str | None:
    """Run git diff HEAD with exclude pathspecs, redaction, and truncation. Returns None on failure."""
    cmd = ["git", "diff", "HEAD", "--"]
    if pathspecs:
        cmd.extend(pathspecs)
    cmd.extend(_git_exclude_pathspecs())
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        print(f"Warning: git diff failed: {exc}", file=sys.stderr)
        return None

    if proc.returncode != 0:
        err = (proc.stderr or "").strip()
        print(f"Warning: git diff HEAD exited {proc.returncode}: {err}", file=sys.stderr)
        return None

    diff_text = proc.stdout or ""
    if redact:
        diff_text = redact_secrets(diff_text)
    if len(diff_text) > max_chars:
        diff_text = diff_text[:max_chars] + f"\n... [TRUNCATED: exceeded {max_chars} chars]"
    return diff_text


def run_tests_capture(
    root: Path,
    test_cmd: str | None = None,
    tail_lines: int = TEST_TAIL_LINES,
    timeout: int = TEST_TIMEOUT_SEC,
    redact: bool = True,
) -> tuple[int, str]:
    """Run unit tests (or custom shlex-split command) and return (returncode, tail_output)."""
    if test_cmd and test_cmd.strip():
        try:
            is_windows = os.name == "nt"
            cmd = shlex.split(test_cmd, posix=not is_windows)
            if is_windows:
                cmd = [
                    tok[1:-1] if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'") else tok
                    for tok in cmd
                ]
        except ValueError as exc:
            return 1, f"[ERROR: invalid --test-cmd syntax: {exc}]"
    else:
        cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests"]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
        )
        combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part).strip()
        if redact and combined:
            combined = redact_secrets(combined)
        lines = combined.splitlines()
        if len(lines) > tail_lines:
            lines = lines[-tail_lines:]
        output = "\n".join(lines)
        return proc.returncode, output
    except subprocess.TimeoutExpired as exc:
        out_raw = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err_raw = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        combined = "\n".join(part for part in (out_raw, err_raw) if part).strip()
        if redact and combined:
            combined = redact_secrets(combined)
        lines = combined.splitlines()[-tail_lines:] if combined else []
        msg = "\n".join(lines)
        timeout_note = f"[TIMEOUT: test command exceeded {timeout}s]"
        return 124, f"{msg}\n{timeout_note}".strip()
    except OSError as exc:
        return 1, f"[ERROR: failed to run test command: {exc}]"


def write_fallback_file(
    text: str,
    out_path: Path | None,
    repo_root: Path | None = None,
    tag: str | None = None,
    now: datetime | None = None,
    base_dir: Path | None = None,
    part_index: int | None = None,
) -> Path:
    """Write text as UTF-8 (no BOM) to out_path or <desktop_or_cwd>/brain-packs/."""
    target = build_output_path(
        repo_root=repo_root or Path.cwd(),
        tag=tag,
        out_path=out_path,
        now=now,
        base_dir=base_dir,
        part_index=part_index,
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    if os.name != "nt":
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
    return target


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for pack_brain.py."""
    args = parse_args(argv)
    root = Path.cwd()
    root_resolved = root.resolve()
    raw_targets = list(dict.fromkeys([*(args.targets or []), *(args.files or [])]))
    targets = [Path(t) for t in raw_targets]
    if targets:
        valid_targets: list[Path] = []
        for t in targets:
            candidate = t if t.is_absolute() else (root / t)
            if not candidate.exists():
                print(f"Warning: target does not exist: {t}", file=sys.stderr)
                continue
            if not candidate.resolve().is_relative_to(root_resolved):
                print(f"Warning: target is outside repo root: {t}", file=sys.stderr)
                continue
            valid_targets.append(t)
        if not valid_targets:
            print("Error: no valid targets within repo root.", file=sys.stderr)
            return 1
        targets = valid_targets

    extra_excludes = set(args.exclude or [])
    redact = not args.no_redact
    include_patterns = list(args.include or [])
    skills = [] if args.no_skills else discover_antigravity_skills(root)

    res = collect_repo_ex(
        root=root,
        targets=targets,
        max_bytes=args.max_bytes,
        extra_excludes=extra_excludes,
        redact=redact,
        include_patterns=include_patterns,
        tree_only=args.tree_only,
        with_tests=args.with_tests,
    )
    tree_lines, file_blocks, skipped, withheld, skipped_details, outside_include = (
        res.tree_lines,
        res.file_blocks,
        res.skipped,
        res.withheld,
        res.skipped_details,
        res.outside_include,
    )
    if not args.tree_only and (targets or include_patterns) and not file_blocks:
        for t in targets:
            print(f"Warning: target produced no packable files (ignored or withheld): {t}", file=sys.stderr)
        if include_patterns:
            print(f"Warning: --include produced no packable files: {', '.join(include_patterns)}", file=sys.stderr)
        print("Error: specified targets produced 0 packable files.", file=sys.stderr)
        return 1

    if args.dry_run:
        diff_text = None
        test_result = None
    else:
        diff_pathspecs = [t.as_posix() for t in targets] if targets else None
        diff_text = collect_git_diff(root, redact=redact, pathspecs=diff_pathspecs) if args.diff else None
        test_result = (
            run_tests_capture(root, test_cmd=args.test_cmd, redact=redact)
            if (args.test or args.test_cmd)
            else None
        )

    if args.tree_only:
        scope_label = "TREE ONLY"
    elif include_patterns and raw_targets:
        scope_label = f"{', '.join(raw_targets)} | INCLUDE: {', '.join(include_patterns)}"
    elif include_patterns:
        scope_label = f"INCLUDE: {', '.join(include_patterns)}"
    elif raw_targets:
        scope_label = ", ".join(raw_targets)
    else:
        scope_label = "FULL REPO"

    effective_max_tokens = (
        args.max_tokens
        if args.max_tokens is not None
        else (FULL_MODE_MAX_TOKENS if args.full else None)
    )
    max_pack_bytes = (
        effective_max_tokens * 4 if effective_max_tokens is not None else TARGET_LIMITS[args.target]
    )

    if args.split and not args.tree_only:
        part_kb = args.part_kb if args.part_kb is not None else TARGET_PART_KB[args.target]
        part_max_bytes = part_kb * 1024
        prefix, suffix = _build_prompt_parts(
            tree_lines=tree_lines,
            scope_label=scope_label,
            goal=args.goal,
            diff_text=diff_text,
            test_result=test_result,
            skipped_details=skipped_details,
            outside_include=outside_include,
            skills=skills,
        )
        parts, omitted = split_pack(
            repo_name=root.resolve().name,
            prefix=prefix,
            file_blocks=file_blocks,
            suffix=suffix,
            part_max_bytes=part_max_bytes,
            max_parts=args.max_parts,
        )
        omitted_set = {rel for rel, _ in omitted}
        included_split_blocks = [
            b for b in file_blocks if _extract_block_rel_path(b) not in omitted_set
        ]
        if parts:
            parts[0], _ = prepend_token_manifest(parts[0], included_split_blocks, scope_label)
        total_chars = sum(len(p) for p in parts)
        est_tokens = total_chars // 4

        if args.full and est_tokens > HARD_TOKEN_CEILING:
            top10 = rank_heaviest_files(included_split_blocks, top_n=10)
            print(
                f"Error: --full pack (~{est_tokens:,} tokens) exceeds {HARD_TOKEN_CEILING:,}-token hard ceiling. Aborting dump.",
                file=sys.stderr,
            )
            print("Top 10 largest files by estimated token count:", file=sys.stderr)
            for idx, (rel_posix, tok) in enumerate(top10, start=1):
                print(f"  {idx:2d}. {rel_posix} (~{tok:,} tokens)", file=sys.stderr)
            print(
                "Hint: exclude heavy files with --exclude <glob> or split by domain with --scope <dir> (e.g., --scope src/engine).",
                file=sys.stderr,
            )
            return 1

        if est_tokens > TARGET_TOKEN_BUDGET:
            print(
                f"Warning: pack (~{est_tokens:,} tokens) exceeds {TARGET_TOKEN_BUDGET:,}-token target (hard ceiling: {HARD_TOKEN_CEILING:,}).",
                file=sys.stderr,
            )

        if args.dry_run:
            print(
                f"[DRY-RUN] Tree: {len(tree_lines)} files | Packed {len(file_blocks) - len(omitted)} files "
                f"| Omitted {len(omitted)} files | Parts: {len(parts)} (~{est_tokens} tokens)."
            )
            for rel_posix, reason in skipped:
                print(f"  [SKIP] {rel_posix}: {reason}")
            return 0

        now = datetime.now()
        written_paths: list[Path] = []
        for idx, part_text in enumerate(parts, start=1):
            written_paths.append(
                write_fallback_file(
                    part_text,
                    args.out,
                    repo_root=root,
                    tag=args.tag,
                    now=now,
                    part_index=idx,
                )
            )
        print(
            f"[SPLIT:{len(written_paths)}] Tree: {len(tree_lines)} files | "
            f"Packed {len(file_blocks) - len(omitted)} files | Omitted {len(omitted)} files "
            f"(~{est_tokens} tokens). Saved to: {written_paths[0].parent}"
        )
        for wp in written_paths:
            print(f"  - {wp}")
        return 0

    if args.tree_only:
        included_blocks: list[str] = []
        omitted: list[tuple[str, int]] = []
    else:
        prefix, suffix = _build_prompt_parts(
            tree_lines=tree_lines,
            scope_label=scope_label,
            goal=args.goal,
            diff_text=diff_text,
            test_result=test_result,
            skipped_details=skipped_details,
            outside_include=outside_include,
            skills=skills,
        )
        placeholders = _format_skipped_placeholders(skipped_details, max_bytes=args.max_bytes)
        placeholder_reserve = (len(placeholders.encode("utf-8")) + 2) if placeholders else 0
        included_blocks, omitted = apply_pack_budget(
            prefix, file_blocks, suffix, max_pack_bytes, reserve_bytes=placeholder_reserve
        )

    output = build_prompt(
        tree_lines=tree_lines,
        file_blocks=included_blocks,
        scope_label=scope_label,
        goal=args.goal,
        diff_text=diff_text,
        test_result=test_result,
        omitted=omitted if omitted else None,
        skipped_details=skipped_details if skipped_details else None,
        outside_include=outside_include if outside_include else None,
        tree_only=args.tree_only,
        skills=skills,
        max_bytes=args.max_bytes,
    )
    output, est_tokens = prepend_token_manifest(output, included_blocks, scope_label)

    if args.full and est_tokens > HARD_TOKEN_CEILING:
        top10 = rank_heaviest_files(included_blocks, top_n=10)
        print(
            f"Error: --full pack (~{est_tokens:,} tokens) exceeds {HARD_TOKEN_CEILING:,}-token hard ceiling. Aborting dump.",
            file=sys.stderr,
        )
        print("Top 10 largest files by estimated token count:", file=sys.stderr)
        for idx, (rel_posix, tok) in enumerate(top10, start=1):
            print(f"  {idx:2d}. {rel_posix} (~{tok:,} tokens)", file=sys.stderr)
        print(
            "Hint: exclude heavy files with --exclude <glob> or split by domain with --scope <dir> (e.g., --scope src/engine).",
            file=sys.stderr,
        )
        return 1

    if est_tokens > TARGET_TOKEN_BUDGET:
        print(
            f"Warning: pack (~{est_tokens:,} tokens) exceeds {TARGET_TOKEN_BUDGET:,}-token target (hard ceiling: {HARD_TOKEN_CEILING:,}).",
            file=sys.stderr,
        )

    if args.dry_run:
        print(
            f"[DRY-RUN] Tree: {len(tree_lines)} files | Packed {len(included_blocks)} files "
            f"| Omitted {len(omitted)} files | Skipped {len(skipped)} files (~{est_tokens} tokens)."
        )
        for rel_posix, reason in skipped:
            print(f"  [SKIP] {rel_posix}: {reason}")
        return 0

    over_clipboard = len(output) > args.clipboard_chars
    over_tokens = args.max_tokens is not None and est_tokens > args.max_tokens
    over_full_clipboard_cap = args.full and est_tokens > CLIPBOARD_TOKEN_CAP

    if not args.no_clipboard and not over_clipboard and not over_tokens and not over_full_clipboard_cap:
        ok, method = copy_to_clipboard(output)
        if ok:
            print(
                f"[CLIPBOARD:{method}] Tree: {len(tree_lines)} files | "
                f"Packed {len(included_blocks)} files (~{est_tokens} tokens). Ready to paste!"
            )
            return 0

    out_file = write_fallback_file(output, args.out, repo_root=root, tag=args.tag)
    if over_full_clipboard_cap and not args.no_clipboard:
        notice = (
            f"[Brain-Brawn] Full pack (~{est_tokens} tokens) exceeds {CLIPBOARD_TOKEN_CAP:,}-token "
            f"clipboard cap. Saved to:\n{out_file}"
        )
        ok, method = copy_to_clipboard(notice)
        clip_note = f" Notice copied to clipboard ({method})." if ok else ""
        print(
            f"[FILE] Tree: {len(tree_lines)} files | Packed {len(included_blocks)} files "
            f"(~{est_tokens} tokens). Saved to: {out_file}.{clip_note}"
        )
        return 0

    print(
        f"[FILE] Tree: {len(tree_lines)} files | Packed {len(included_blocks)} files "
        f"(~{est_tokens} tokens). Saved to: {out_file}"
    )
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())

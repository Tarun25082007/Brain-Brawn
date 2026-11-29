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
    "brain-packs",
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
        default=None,
        help="Optional token cap; forces file fallback if exceeded and caps pack budget at max_tokens * 4 bytes",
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
    return args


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
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAWS_SECRET(?:_ACCESS_KEY)?\s*[:=]\s*\S+"),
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
    path: Path,
    extra_excludes: set[str],
    root: Path | None = None,
    root_resolved: Path | None = None,
    path_resolved: Path | None = None,
) -> bool:
    """Return True if path or any repo-relative parent dir is a secret, lockfile, binary, or excluded."""
    rel_path = path
    check_parents = True
    if root is not None or root_resolved is not None:
        try:
            r_res = root_resolved if root_resolved is not None else root.resolve()  # type: ignore[union-attr]
            p_res = path_resolved if path_resolved is not None else path.resolve()
            rel_path = p_res.relative_to(r_res)
        except ValueError:
            rel_path = path
            check_parents = False

    if check_parents:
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
    for pattern in BLOAT_GLOBS:
        if fnmatch.fnmatch(name, pattern):
            return True
    for pattern in GENERATED_PACK_GLOBS:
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
) -> tuple[list[str], list[str], list[tuple[str, str]]]:
    """Walk root and return (posix_tree_lines, formatted_file_blocks, skipped_files)."""
    tree_lines: list[str] = []
    file_blocks: list[str] = []
    skipped: list[tuple[str, str]] = []
    root_resolved = root.resolve()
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
            full_path = Path(dirpath) / filename

            if is_ignored_file(full_path, extra_excludes, root_resolved=root_resolved):
                continue

            try:
                resolved_target = full_path.resolve()
            except OSError:
                skipped.append((rel_posix, "unreadable_or_binary"))
                continue

            if full_path.is_symlink() and not resolved_target.is_relative_to(root_resolved):
                skipped.append((rel_posix, "symlink_outside_root"))
                continue

            tree_lines.append(rel_posix)

            if not _matches_target(resolved_target, target_abs):
                continue

            try:
                if full_path.stat().st_size > max_bytes:
                    skipped.append((rel_posix, "exceeds_max_bytes"))
                    continue
                content = full_path.read_text(encoding="utf-8")
                if redact:
                    content = redact_secrets(content)
                fence = make_safe_fence(content)
                body = content if content.endswith("\n") else f"{content}\n"
                file_blocks.append(f"### FILE: {rel_posix}\n{fence}\n{body}{fence}")
            except (UnicodeDecodeError, OSError):
                skipped.append((rel_posix, "unreadable_or_binary"))
                continue

    return tree_lines, file_blocks, skipped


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


def _build_prompt_parts(
    tree_lines: list[str],
    scope_label: str,
    goal: str,
    diff_text: str | None = None,
    test_result: tuple[int, str] | None = None,
    omitted: list[tuple[str, int]] | None = None,
) -> tuple[str, str]:
    """Build (prefix, suffix) around ## SOURCE FILES for budget/split assembly."""
    goal_block = f"\n## MY GOAL\n{goal.strip()}\n" if goal.strip() else ""
    prefix = (
        "You are my Software Architect (Brain). Analyze this codebase and output ONLY a structured Execution Blueprint "
        "for my IDE builder agent (Core/Hydrogen + Brawn worker-code/worker-fast). Do NOT write full boilerplate files—output:\n"
        "1. **Architecture & Edge Cases** (concise bullets)\n"
        "2. **Exact File Plan** (path, action: CREATE/MODIFY, exact function/endpoint signatures)\n"
        "3. **Execution Steps tagged by runner:**\n"
        "   - `[CORE]` / `[HYDROGEN]`: cross-file wiring, state/auth logic, IDE plugin tasks, config changes\n"
        "   - `[WORKER-CODE]`: CRUD boilerplate, DTOs, unit tests\n"
        "   - `[WORKER-FAST]`: SQL seeds, README/API docs, Mermaid diagrams\n\n"
        "## CONTEXT PULL PROTOCOL\n"
        "If critical files, diffs, or test outputs are missing and you cannot write an accurate blueprint, "
        "do NOT guess. Respond ONLY with a single runnable command:\n"
        "`python scripts/pack_brain.py --files <paths> [--diff] [--test] --goal \"<short goal>\"`\n\n"
        "## FULL REPO TREE\n```\n"
        + "\n".join(tree_lines)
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
    if omitted:
        suffix_parts.append(_format_omitted_section(omitted))

    suffix = ("\n\n" + "\n".join(suffix_parts)) if suffix_parts else ""
    return prefix, suffix


def build_prompt(
    tree_lines: list[str],
    file_blocks: list[str],
    scope_label: str,
    goal: str,
    diff_text: str | None = None,
    test_result: tuple[int, str] | None = None,
    omitted: list[tuple[str, int]] | None = None,
) -> str:
    """Assemble the Brain-ready Execution Blueprint prompt."""
    prefix, suffix = _build_prompt_parts(
        tree_lines=tree_lines,
        scope_label=scope_label,
        goal=goal,
        diff_text=diff_text,
        test_result=test_result,
        omitted=omitted,
    )
    return prefix + "\n\n".join(file_blocks) + suffix


def apply_pack_budget(
    prefix: str,
    file_blocks: list[str],
    suffix: str,
    max_pack_bytes: int,
) -> tuple[list[str], list[tuple[str, int]]]:
    """Greedily include file_blocks within max_pack_bytes; return (included, omitted)."""
    included: list[str] = []
    omitted: list[tuple[str, int]] = []
    base_bytes = len(prefix.encode("utf-8")) + len(suffix.encode("utf-8"))
    packed_bytes = 0

    for block in file_blocks:
        sep_bytes = 2 if included else 0
        block_bytes = len(block.encode("utf-8"))
        if base_bytes + packed_bytes + sep_bytes + block_bytes <= max_pack_bytes and not omitted:
            included.append(block)
            packed_bytes += sep_bytes + block_bytes
        else:
            rel_posix = _extract_block_rel_path(block)
            size_kb = max(1, (block_bytes + 1023) // 1024)
            omitted.append((rel_posix, size_kb))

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
    current_bytes = len(prefix.encode("utf-8")) + 64  # reserve for Part X/Y header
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

    total_parts = len(buckets)
    parts: list[str] = []
    omitted_section = _format_omitted_section(overflow)
    final_suffix = suffix + (("\n" + omitted_section) if omitted_section else "")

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
        home = Path.home()
        candidates = [
            home / "OneDrive" / "Desktop",
            home / "Desktop",
            Path.cwd(),
        ]
        base_dir = next((d for d in candidates if d.is_dir()), Path.cwd())

    packs_dir = base_dir / "brain-packs"
    repo_slug = _slugify(repo_root.resolve().name)
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    tag_part = f"-{_slugify(tag)}" if tag and tag.strip() else ""
    part_suffix = f"-part{part_index}" if part_index is not None else ""
    return packs_dir / f"brain-{repo_slug}{tag_part}-{stamp}{part_suffix}.txt"


def collect_git_diff(
    root: Path,
    max_chars: int = DIFF_MAX_CHARS,
    redact: bool = True,
) -> str | None:
    """Run git diff HEAD with timeout, redaction, and truncation. Returns None on failure."""
    try:
        proc = subprocess.run(
            ["git", "diff", "HEAD"],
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
    cmd = (
        shlex.split(test_cmd)
        if test_cmd and test_cmd.strip()
        else [sys.executable, "-m", "unittest", "discover", "-s", "tests"]
    )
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
        lines = combined.splitlines()
        if len(lines) > tail_lines:
            lines = lines[-tail_lines:]
        output = "\n".join(lines)
        if redact:
            output = redact_secrets(output)
        return proc.returncode, output
    except subprocess.TimeoutExpired as exc:
        out_raw = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err_raw = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        combined = "\n".join(part for part in (out_raw, err_raw) if part).strip()
        lines = combined.splitlines()[-tail_lines:] if combined else []
        msg = "\n".join(lines)
        if redact and msg:
            msg = redact_secrets(msg)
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
    return target


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for pack_brain.py."""
    args = parse_args(argv)
    root = Path.cwd()
    raw_targets = list(dict.fromkeys([*(args.targets or []), *(args.files or [])]))
    targets = [Path(t) for t in raw_targets]
    if targets:
        missing_targets = [
            t for t in targets if not (t if t.is_absolute() else (root / t)).exists()
        ]
        for mt in missing_targets:
            print(f"Warning: target does not exist: {mt}", file=sys.stderr)
        if len(missing_targets) == len(targets):
            print("Error: none of the specified targets exist.", file=sys.stderr)
            return 1

    extra_excludes = set(args.exclude or [])
    redact = not args.no_redact

    tree_lines, file_blocks, skipped = collect_repo(
        root=root,
        targets=targets,
        max_bytes=args.max_bytes,
        extra_excludes=extra_excludes,
        redact=redact,
    )
    diff_text = collect_git_diff(root, redact=redact) if args.diff else None
    test_result = (
        run_tests_capture(root, test_cmd=args.test_cmd, redact=redact)
        if (args.test or args.test_cmd)
        else None
    )

    scope_label = ", ".join(raw_targets) if raw_targets else "FULL REPO"
    max_pack_bytes = (
        args.max_tokens * 4 if args.max_tokens is not None else TARGET_LIMITS[args.target]
    )

    if args.split:
        part_kb = args.part_kb if args.part_kb is not None else TARGET_PART_KB[args.target]
        part_max_bytes = part_kb * 1024
        prefix, suffix = _build_prompt_parts(
            tree_lines=tree_lines,
            scope_label=scope_label,
            goal=args.goal,
            diff_text=diff_text,
            test_result=test_result,
        )
        parts, omitted = split_pack(
            repo_name=root.resolve().name,
            prefix=prefix,
            file_blocks=file_blocks,
            suffix=suffix,
            part_max_bytes=part_max_bytes,
            max_parts=args.max_parts,
        )
        total_chars = sum(len(p) for p in parts)
        est_tokens = total_chars // 4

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

    prefix, suffix = _build_prompt_parts(
        tree_lines=tree_lines,
        scope_label=scope_label,
        goal=args.goal,
        diff_text=diff_text,
        test_result=test_result,
    )
    included_blocks, omitted = apply_pack_budget(prefix, file_blocks, suffix, max_pack_bytes)
    output = build_prompt(
        tree_lines=tree_lines,
        file_blocks=included_blocks,
        scope_label=scope_label,
        goal=args.goal,
        diff_text=diff_text,
        test_result=test_result,
        omitted=omitted if omitted else None,
    )
    est_tokens = len(output) // 4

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
    if not args.no_clipboard and not over_clipboard and not over_tokens:
        ok, method = copy_to_clipboard(output)
        if ok:
            print(
                f"[CLIPBOARD:{method}] Tree: {len(tree_lines)} files | "
                f"Packed {len(included_blocks)} files (~{est_tokens} tokens). Ready to paste!"
            )
            return 0

    out_file = write_fallback_file(output, args.out, repo_root=root, tag=args.tag)
    print(
        f"[FILE] Tree: {len(tree_lines)} files | Packed {len(included_blocks)} files "
        f"(~{est_tokens} tokens). Saved to: {out_file}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

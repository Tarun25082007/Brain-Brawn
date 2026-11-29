# Audit Fix Report

## Executive Summary
- **Total Issues Found:** 5 (0 P0, 1 P1, 2 P2, 2 P3)
- **Fixed:** 4
- **Skipped (Intentional):** 1 (P1 secret-pattern duplication across `scripts/pack_brain.py` and `skills/brawn-worker/worker.py`, retained so both CLI scripts remain zero-dependency standalone files; parity is enforced by `test_redact_secrets_parity` and `test_contains_potential_secrets_parity`)

## Detailed Fix Log
1. **Duplicate `resolve()` calls in `collect_repo` (P2)**
   - **File:** `scripts/pack_brain.py` (lines 192–209, 274–289)
   - **Root Cause:** `is_ignored_file` re-resolved `root` and `path` on every file, and `collect_repo` called `full_path.resolve()` again for `_matches_target`.
   - **Change:** Added optional `root_resolved` and `path_resolved` parameters to `is_ignored_file`, passed `root_resolved` from `collect_repo`, and reused `resolved_target` for both symlink boundary checks and `_matches_target`.
2. **Missing CI/CD Workflow (P2) & Windows Symlink Test Coverage (P3)**
   - **File:** `.github/workflows/ci.yml` (lines 1–24)
   - **Root Cause:** No automated CI pipeline existed to run the test suite across OSes (leaving `test_skips_symlink_outside_root` skipped on Windows).
   - **Change:** Added a GitHub Actions workflow running `python -m unittest discover -s tests -v` across `ubuntu-latest`, `macos-latest`, and `windows-latest` on Python 3.9, 3.11, and 3.12.
3. **Global `sys.stdout.reconfigure` side effect in `main()` (P3)**
   - **File:** `skills/brawn-worker/worker.py` (lines 225–229, 246–249)
   - **Root Cause:** `sys.stdout.reconfigure(encoding="utf-8", errors="replace")` was called inside `main()`, mutating global stdout if `main()` is imported and invoked in-process.
   - **Change:** Moved `sys.stdout.reconfigure` to the `if __name__ == "__main__":` CLI entrypoint.

## Build & Test Verification
- **Command:** `python -m unittest discover -s tests -v`
- **Result:** `Ran 32 tests in 0.260s — OK (skipped=1)` (`test_skips_symlink_outside_root` skipped on Windows due to symlink permissions).

## Remaining Risks / Manual Checks
- `scripts/pack_brain.py` and `skills/brawn-worker/worker.py` still maintain separate `SECRET_PATTERNS` lists to preserve standalone portability; any new secret pattern must be added to both files.
- Push `.github/workflows/ci.yml` to GitHub to verify the Linux/macOS matrix runs `test_skips_symlink_outside_root` without skipping.

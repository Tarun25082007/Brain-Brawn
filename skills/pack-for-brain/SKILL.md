---
name: pack-for-brain
description: Read-only file scout that locates the minimal set of relevant files for a user task and runs pack_brain.py to copy them to the clipboard for an external Browser Brain. Never designs, plans, or edits code.
---

# Pack For Brain (Read-Only File Scout)

## Strict Guardrails
- **DO NOT** design the architecture, suggest implementation steps, write code, or modify any files.
- **DO NOT** read or pass `.env` files, credentials, lockfiles, or mock/seed data dumps.
- Your **ONLY** job is to locate the minimal files needed for the user's request (or select the appropriate packing mode) and pack them.
- **Full review rule:** When the user says full review, **NEVER** manually pick files with `--files` and **NEVER** add `--diff`. Always run `--full` directly.

## Mode Selection Rules
Pick the packing mode automatically based on user intent:

1. **Specific task / bugfix where target files aren't obvious** -> run with `--tree-only --goal "<goal>"` (add `--diff` if uncommitted changes exist, `--test` if tests are failing) so Neon/Brain picks the exact files instead of Hydrogen guessing:
   ```bash
   python scripts/pack_brain.py --tree-only --goal "<user's exact request>"
   ```
2. **Subsystem / layer review or task** (e.g., "review frontend", "audit auth") -> run with `--include <target_dir> --goal "<goal>"`:
   ```bash
   python scripts/pack_brain.py --include <target_dir> --goal "<user's exact request>"
   ```
3. **Full repository review or massive cross-stack task** -> NEVER manually pick files with `--files` and NEVER add `--diff`. Always run `--full` directly:
   ```bash
   python scripts/pack_brain.py --full --goal "<user's exact request>"
   ```
4. **Follow-up pull requested by the Brain** -> run with `--files <exact_paths> --goal "<goal>"`:
   ```bash
   python scripts/pack_brain.py --files <exact_paths> --goal "<user's exact request>"
   ```

## Steps
1. Classify the user's request using the **Mode Selection Rules** above. (Only use fast workspace search to locate exact files when the target files are already obvious or when the Brain requests them.)
2. Run `pack_brain.py` (or your global `pack-brain.py`) from the workspace root with the selected mode flags:

   ```bash
   python "<BRAIN_BRAWN_DIR>/scripts/pack_brain.py" --target neon --tag <slug> --full|--tree-only|--include ... --goal "<user's exact request>"
   ```
   *(If `scripts/pack_brain.py` is not in the current workspace root, use `<BRAIN_BRAWN_DIR>/scripts/pack_brain.py` or your global script path such as `~/.gemini/scripts/pack-brain.py`.)*

## Route 3 Context Pull Flags
- `--tree-only`: Pack only Brain header, `FULL REPO TREE`, `MY GOAL`, and optional diff/test output (no source file bodies).
- `--include <prefixes_or_globs...>`: Keep `FULL REPO TREE` across the entire repo, but only inline source files matching the given prefixes/globs.
- `--full`: Raise token budget to 400,000 tokens (overridable via `--max-tokens`); writes a `.txt` file when exceeding the 65,000-token clipboard cap and copies a short notice + path.
- `--files <paths...>`: Explicit files/folders to pack (merges cleanly with positional targets).
- `--diff`: Include `git diff HEAD` (redacted, truncated at 12,000 chars).
- `--test` / `--test-cmd "<cmd>"`: Run unit tests and include the last 120 lines + exit code.
- `--target {neon,antigravity,aistudio}`: Enforce surface-safe hard pack caps (`neon` 220 KB, `antigravity` 900 KB, `aistudio` 1.5 MB).
- `--tag <slug>`: Namespace fallback files in `<Desktop_or_cwd>/brain-packs/brain-<repo>-<tag>-<timestamp>.txt`.
- `--split`: Split large packs on file boundaries into `...-part1.txt` .. `...-partN.txt`.

## 3-Step Route 3 Context Pull Loop
1. Pack initial context using the appropriate mode (`--tree-only`, `--include`, `--full`, or `--files`).
2. If Brain responds with a 1-line `python scripts/pack_brain.py --files ... [--diff] [--test] --goal "..."` command instead of a blueprint, run that exact command.
3. Paste the updated pack back to Brain to receive the final Execution Blueprint.

---
name: pack-for-brain
description: Read-only file scout that locates the minimal set of relevant files for a user task and runs pack_brain.py to copy them to the clipboard for an external Browser Brain. Never designs, plans, or edits code.
---

# Pack For Brain (Read-Only File Scout)

## Strict Guardrails
- **DO NOT** design the architecture, suggest implementation steps, write code, or modify any files.
- **DO NOT** read or pass `.env` files, credentials, lockfiles, or mock/seed data dumps.
- **No skill auto-invocation:** Skill discovery is disabled so Brain performs all architectural, security, UX, and edge-case reasoning directly without Antigravity skill invocations.
- **Worker scope (Docs Only):** In the Brain prompt, worker delegation (`[WORKER-FAST]`) is restricted strictly to non-code documentation (`README.md`, API docs, changelogs, Mermaid diagrams). Core/Hydrogen handles all application code, boilerplate, refactoring, config, and unit tests.
- Your **ONLY** job is to locate the minimal files needed for the user's request (or select the appropriate packing mode) and pack them.
- **Full review rule:** When the user says full review, **NEVER** manually pick files with `--files` and **NEVER** add `--diff`. Always run `--full` directly.

## Token Budget & Automatic Guardrails
1. **Hard Token Budget & Abort Gate**
   - Tokens are estimated before writing final output (`total_chars / 4`).
   - **Target:** `< 120,000` tokens (warns if exceeded).
   - **Hard ceiling:** `150,000` tokens. If a `--full` pack exceeds `150k` tokens, `pack_brain.py` aborts the dump and prints the top 10 largest files by token count so you can exclude them (`--exclude`) or split the pack by domain (`--scope src/engine` vs `--scope src/ui`).
2. **Aggressive Default Exclusions** (stripped unless explicitly overridden)
   - **Lockfiles & generated files:** `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `*.min.js`, `*.min.css`, `*.map`, `dist/`, `build/`, `.next/`, `out/`, `coverage/`.
   - **Data & assets:** `*.svg`, `*.csv`, `*.sql`, `*.ipynb`, and any `.json` file over `20 KB` (keeps `package.json` / `tsconfig.json`, drops giant fixtures/translations).
   - **Tests & docs:** `*.test.*`, `*.spec.*`, `__tests__/`, and `docs/` are excluded by default unless `--with-tests` is passed.
3. **Single-File Size Cap**
   - Any single file over `50 KB` (`--max-bytes`, default `51,200` bytes) is auto-skipped with an inline one-line placeholder: `[SKIPPED: path/to/file (size) — exceeds 50KB cap]`.
   - Explicit single-file targets (`--files <path>` or positional file targets) allow up to `200 KB` (`204,800` bytes) by default unless `--max-bytes` is explicitly specified.
4. **Top-of-File Token Manifest**
   - Every generated pack starts with a 5-line `=== PACK MANIFEST ===` summary showing total estimated tokens, included file count, scope, and the top 5 heaviest included files.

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
- `--include <prefixes_or_globs...>` / `--scope <prefixes_or_globs...>`: Keep `FULL REPO TREE` across the entire repo, but only inline source files matching the given prefixes/globs.
- `--full`: Pack full repo with a 120k target and 150k hard abort ceiling (prints top 10 heaviest files if exceeded); writes a `.txt` file when exceeding the 65,000-token clipboard cap and copies a short notice + path.
- `--with-tests`: Include test and docs files/directories (`*.test.*`, `*.spec.*`, `__tests__/`, `docs/`) that are excluded by default.
- `--files <paths...>`: Explicit files/folders to pack (merges cleanly with positional targets; explicit single-file targets allow up to `200 KB` unless `--max-bytes` is explicitly set).
- `--diff`: Include `git diff HEAD` (redacted, truncated at 12,000 chars).
- `--test` / `--test-cmd "<cmd>"`: Run unit tests and include the last 120 lines + exit code.
- `--target {neon,antigravity,aistudio}`: Enforce surface-safe hard pack caps (`neon` 220 KB, `antigravity` 900 KB, `aistudio` 1.5 MB).
- `--tag <slug>`: Namespace fallback files in `<Desktop_or_cwd>/brain-packs/brain-<repo>-<tag>-<timestamp>.txt`.
- `--split`: Split large packs on file boundaries into `...-part1.txt` .. `...-partN.txt`.

## 3-Step Route 3 Context Pull Loop
1. Pack initial context using the appropriate mode (`--tree-only`, `--include`, `--full`, or `--files`).
2. If Brain responds with a 1-line `python scripts/pack_brain.py --files ... [--diff] [--test] --goal "..."` command instead of a blueprint, run that exact command.
3. Paste the updated pack back to Brain to receive the final Execution Blueprint.

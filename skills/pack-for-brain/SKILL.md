---
name: pack-for-brain
description: Read-only file scout that locates the minimal set of relevant files for a user task and runs pack_brain.py to copy them to the clipboard for an external Browser Brain. Never designs, plans, or edits code.
---

# Pack For Brain (Read-Only File Scout)

## Strict Guardrails
- **DO NOT** design the architecture, suggest implementation steps, write code, or modify any files.
- **DO NOT** read or pass `.env` files, credentials, lockfiles, or mock/seed data dumps.
- Your **ONLY** job is to locate the minimal files needed for the user's request and pack them.

## Steps
1. Use fast workspace search (file tree, grep, symbol lookup) to find **ONLY** the exact minimal files relevant to the user's request (typically 2 to 8 files: e.g., the specific route, controller, model, component, or type file).
2. Run `scripts/pack_brain.py` from the workspace root:

   ```bash
   python "<BRAIN_BRAWN_DIR>/scripts/pack_brain.py" --target neon --tag auth-fix --goal "<user's exact request>" --files <file1> <file2> ...
   ```
   *(Set `BRAIN_BRAWN_DIR` or replace `<BRAIN_BRAWN_DIR>` with your local clone path, e.g. `~/.gemini/config/skills/pack-for-brain` if installed globally.)*

## Route 3 Context Pull Flags
- `--files <paths...>`: Explicit files/folders to pack (merges cleanly with positional targets).
- `--diff`: Include `git diff HEAD` (redacted, truncated at 12,000 chars).
- `--test` / `--test-cmd "<cmd>"`: Run unit tests and include the last 120 lines + exit code.
- `--target {neon,antigravity,aistudio}`: Enforce surface-safe hard pack caps (`neon` 220 KB, `antigravity` 900 KB, `aistudio` 1.5 MB).
- `--tag <slug>`: Namespace fallback files in `<Desktop_or_cwd>/brain-packs/brain-<repo>-<tag>-<timestamp>.txt`.
- `--split`: Split large packs on file boundaries into `...-part1.txt` .. `...-partN.txt`.

## 3-Step Route 3 Context Pull Loop
1. Pack initial minimal files with `--target neon --tag <slug> --goal "<goal>" --files <paths>`.
2. If Brain responds with a 1-line `python "<BRAIN_BRAWN_DIR>/scripts/pack_brain.py" --files ... [--diff] [--test] --goal "..."` command instead of a blueprint, run that exact command.
3. Paste the updated pack back to Brain to receive the final Execution Blueprint.

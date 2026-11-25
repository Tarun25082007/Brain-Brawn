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
   python "<BRAIN_BRAWN_DIR>/scripts/pack_brain.py" --goal "<user's exact request>" <file1> <file2> ...
   ```
   *(Replace `<BRAIN_BRAWN_DIR>` with your local clone path or `~/.gemini/config/skills/pack-for-brain` if installed globally.)*

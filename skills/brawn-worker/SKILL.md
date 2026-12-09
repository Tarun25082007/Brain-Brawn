---
name: brawn-worker
description: Offload non-code documentation artifacts (READMEs, API references, changelogs, Mermaid architecture diagrams, and prose summaries) to a local OpenAI-compatible gateway (e.g., LiteLLM or Ollama) via worker-fast. Never use for code, boilerplate, refactoring, unit tests, SQL seeds, architectural planning, or tasks containing .env secrets/credentials.
---

# Brawn Docs-Only Background Worker (Optional Phase 2)

Execute non-code documentation tasks via `worker.py` (default alias: `worker-fast`):

```bash
python "<BRAIN_BRAWN_DIR>/skills/brawn-worker/worker.py" worker-fast "<self-contained-prompt>"
```

For multi-line prompts (recommended on Windows PowerShell/cmd to avoid quoting or argv length limits), use `--prompt-file` or `--stdin` (mutually exclusive):

```bash
python "<BRAIN_BRAWN_DIR>/skills/brawn-worker/worker.py" worker-fast --prompt-file prompt.txt
cat prompt.txt | python "<BRAIN_BRAWN_DIR>/skills/brawn-worker/worker.py" worker-fast --stdin
```

## Alias Scope (Docs-Only)
- **`worker-fast`** *(default)*: Strictly non-code documentation — READMEs, API references, changelogs, Mermaid architecture diagrams, and prose summaries.
- **Retired alias:** `worker-code` is retired and rejected by `worker.py`. Write **all** application code, CRUD boilerplate, DTOs, refactoring, SQL seeds, config, and unit tests directly in Core/Hydrogen.

## Environment Variables & Flags
- `BRAWN_API_BASE` (default: `http://127.0.0.1:4000/v1`; non-`/v1` gateways can pass the full `.../chat/completions` URL)
- `BRAWN_API_KEY` (optional for local Ollama; required if your gateway enforces auth)
- `BRAWN_TIMEOUT` (default: `120` seconds; override per call with `--timeout <seconds>` — increase for CPU-only local models)
- `--prompt-file <path>` and `--stdin` cannot be combined.
- Alias validation: aliases must match `^[A-Za-z0-9._:/-]{1,64}$` and cannot be `worker-code`.
- Truncation warning: `worker.py` warns on `stderr` if `finish_reason=length`.

## Execution Rules
1. **Strict Docs-Only Rule:** Never delegate code, boilerplate, refactoring, unit tests, or SQL seeds to `worker.py`.
2. **Strict Privacy Rule:** Never pass `.env` files, API keys, passwords, or private credentials to `worker-fast`. `worker.py` runs a pre-flight secret scanner and blocks obvious secrets unless `--allow-secrets` is passed.
3. **Exact Docs Context:** Always inject exact CLI flags, symbols, and file paths into `worker-fast` prompts when generating `README.md` or docs so it never invents phantom files or flags.
4. Inspect the returned output before applying edits to workspace files.

---
name: brawn-worker
description: Offload heavy code generation, CRUD boilerplate, unit test suites, SQL seed scripts, and README/Mermaid documentation to a local OpenAI-compatible gateway (e.g., LiteLLM or Ollama). Trigger when asked to generate boilerplate, unit tests, or docs/diagrams—do NOT use for multi-file architectural planning, UI skinning, browser debugging, or tasks containing .env secrets/credentials.
---

# Brawn Background Worker (Optional Phase 2)

Execute worker tasks via `worker.py`:

```bash
python "<BRAIN_BRAWN_DIR>/skills/brawn-worker/worker.py" <alias> "<self-contained-prompt>"
```

For multi-line prompts (recommended on Windows PowerShell/cmd to avoid quoting or argv length limits), use `--prompt-file` or `--stdin`:

```bash
python "<BRAIN_BRAWN_DIR>/skills/brawn-worker/worker.py" worker-code --prompt-file prompt.txt
cat prompt.txt | python "<BRAIN_BRAWN_DIR>/skills/brawn-worker/worker.py" worker-code --stdin
```

## Alias Matrix
- **`worker-code`**: Multi-file boilerplate, CRUD endpoints/components, refactoring, and unit test suites (`unittest`, `pytest`, `jest`, `junit`).
- **`worker-fast`**: READMEs, API references, Mermaid architecture diagrams, SQL seed scripts, and concise summaries.

## Environment Variables & Flags
- `BRAWN_API_BASE` (default: `http://127.0.0.1:4000/v1`; non-`/v1` gateways can pass the full `.../chat/completions` URL)
- `BRAWN_API_KEY` (optional for local Ollama; required if your gateway enforces auth)
- `BRAWN_TIMEOUT` (default: `120` seconds; override per call with `--timeout <seconds>` — increase for CPU-only local models)
- Alias validation: aliases must match `^[A-Za-z0-9._:/-]{1,64}$`.
- Truncation warning: `worker.py` warns on `stderr` if `finish_reason=length`.

## Execution Rules
1. **Strict Privacy Rule:** Never pass `.env` files, API keys, passwords, or private credentials to `worker-code` or `worker-fast`. `worker.py` runs a pre-flight secret scanner and blocks obvious secrets unless `--allow-secrets` is passed.
2. Pass only the required interfaces/snippets in `<self-contained-prompt>` to keep token usage lean.
3. **No Open-Ended Enumeration:** Never delegate open-ended enumeration (e.g., "list all binary file extensions") to `worker-code`—cap lists to concise, explicit examples or write them directly in the primary IDE session.
4. **Exact Docs Context:** Always inject exact CLI flags and file paths into `worker-fast` prompts when generating `README.md` or docs so it never invents phantom `requirements.txt` files or flags.
5. Inspect the returned output before applying edits to workspace files.

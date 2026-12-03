# Brain & Brawn

**Keep your IDE agent's context window clean and your architecture sharp.**

`brain-and-brawn` is a lightweight, zero-dependency Python 3.10+ workflow for Antigravity and agentic IDEs that separates **high-level architectural planning (the Brain)** from **local code execution (the Brawn)**.

```mermaid
flowchart LR
    A["File Scout<br/>(pack-for-brain)"] --> B["scripts/pack_brain.py<br/>(Budget & secret guardrails)"]
    B -->|--dry-run| H["Preview Summary<br/>(Files, skipped & tokens)"]
    B --> C["External Brain<br/>(Claude / Gemini / DeepSeek / GLM / Kimi)"]
    C --> D["Execution Blueprint<br/>([CORE] / [HYDROGEN] / [WORKER-*])"]
    D --> E["IDE Core / Hydrogen<br/>(Cross-file wiring & secrets)"]
    D --> F["Local Gateway<br/>(BRAWN_API_BASE)"]
    F --> G["worker-code / worker-fast<br/>(Boilerplate, tests & docs)"]
```

## Quickstart (2 Minutes)

Zero external Python dependencies (`pip install` not required)—uses only the Python 3.10+ standard library on **macOS**, **Linux**, and **Windows**.

### 1. Clone & Pack Context

```bash
git clone https://github.com/your-org/brain-and-brawn.git
cd brain-and-brawn
```

From any repository root, pack only the relevant files (or the whole repo) with your goal:

**macOS / Linux:**
```bash
python3 /path/to/brain-and-brawn/scripts/pack_brain.py --goal "Add rate limiting to login" src/auth.py
# Preview matched/skipped files and token estimate without writing to clipboard or disk:
python3 /path/to/brain-and-brawn/scripts/pack_brain.py --dry-run --goal "Add rate limiting to login" src/auth.py
```

**Windows (PowerShell):**
```powershell
python "C:\path\to\brain-and-brawn\scripts\pack_brain.py" --goal "Add rate limiting to login" src\auth.py
# Preview matched/skipped files and token estimate without writing to clipboard or disk:
python "C:\path\to\brain-and-brawn\scripts\pack_brain.py" --dry-run --goal "Add rate limiting to login" src\auth.py
```

- **Preview (`--dry-run`):** Prints matched file count, skipped files (`exceeds_max_bytes` / `unreadable_or_binary`), and estimated token count without modifying the clipboard or writing `brain-packs/brain-<repo>[-<tag>]-<timestamp>.txt`.

- **Under `--clipboard-chars` (default `30000` chars / ~7.5K tokens) and `--target` (`neon` 220 KB / ~55K tokens default):** Copied straight to your system clipboard (`pbcopy` on macOS, `wl-copy`/`xclip`/`xsel` on Linux, `clip` UTF-16LE / PowerShell `Set-Clipboard` on Windows).
- **Over `--clipboard-chars` (default `30000`, or `--no-clipboard` / `--split`):** Safely written to `<Desktop_or_cwd>/brain-packs/brain-<repo>[-<tag>]-<YYYYMMDD-HHMMSS>.txt` (or `--out`).

#### Packing Modes

- **`--tree-only`:** Pack only the Brain header, `FULL REPO TREE`, `MY GOAL`, and optional `--diff`/`--test` output (no source file bodies) so the Brain picks the exact files to pull.
- **`--include <prefixes_or_globs...>`:** Keep the full repo tree, but only inline source files matching the given relative POSIX prefixes or globs.
- **`--full`:** Raise the token budget to `400,000` tokens (overridable via `--max-tokens`); writes a `.txt` file when exceeding the `65,000`-token clipboard cap and copies a short notice + path to the clipboard (unless `--no-clipboard`).
- **`--files <paths...>`:** Pack explicit files or folders (e.g., for follow-up context pulls requested by the Brain).
- **Skill Discovery:** Automatically discovers Antigravity skills for the Brain prompt unless `--no-skills` is passed.

### 2. Route to Your External Brain & Execute

1. Paste (`Ctrl+V` / `Cmd+V`) into your chosen Browser Brain (**Claude**, **Gemini**, **DeepSeek**, **Z.ai GLM**, or **Kimi**).
2. Paste the returned **Execution Blueprint** into your IDE agent.
3. Your IDE agent executes `[CORE]` / `[HYDROGEN]` steps directly, and optionally offloads `[WORKER-CODE]` / `[WORKER-FAST]` steps via `skills/brawn-worker/worker.py`.

## Environment Variables (`brawn-worker`)

| Variable | Description | Default |
| :--- | :--- | :--- |
| `BRAWN_API_BASE` | OpenAI-compatible base URL (supports `/v1`, versioned paths like `/v4`, or full `/chat/completions` URLs) | `http://127.0.0.1:4000/v1` |
| `BRAWN_API_KEY` | Bearer token for the local gateway (optional for local Ollama) | Unset |
| `BRAWN_TIMEOUT` | Request timeout in seconds | `120` |
| `BRAIN_PACK_DIR` | Override directory for fallback pack files (avoids OneDrive Desktop sync) | `<Desktop_or_cwd>/brain-packs` |
| `BRAIN_BRAWN_DIR` | Local clone path for Brain & Brawn scripts and skills | Repo root |

## Security & Privacy

`brain-and-brawn` enforces a two-layer defense against credential leaks:

1. **Packer Secret Stripping & Inline Redaction (`scripts/pack_brain.py`):** Automatically ignores `.env*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `*secret*`, `*credentials*`, lockfiles, and binary assets, and redacts inline `PRIVATE KEY`, `sk-...`, `AIza...`, `AKIA...`, `AWS_SECRET`, `gh[pousr]_...`, Docker Compose default secrets (`${VAR:-secret}`), and database URI (`mongodb`/`postgres`/`mysql`/`redis`/`amqp`) credentials before anything reaches your clipboard or `brain-packs/brain-<repo>[-<tag>]-<timestamp>.txt`.
2. **Pre-Flight Scanner (`skills/brawn-worker/worker.py`):** Scans prompts for `PRIVATE KEY`, `sk-...`, `AIza...`, `AKIA...`, `AWS_SECRET`, `gh[pousr]_...`, and database URI patterns and blocks execution unless `--allow-secrets` is explicitly passed.

## CLI Reference

### `scripts/pack_brain.py`

| Flag | Description |
| :--- | :--- |
| `--goal` | Task description placed right below the repo tree |
| `--files` | Explicit file/folder paths to pack (merges with positional targets) |
| `--diff` | Include `git diff HEAD` (redacted, truncated at 12,000 chars) |
| `--test` | Run unit tests and include the last 120 lines + exit code |
| `--test-cmd` | Custom test command (parsed with `shlex.split`, `shell=False`) |
| `--tag` | Optional tag slug for parallel-safe `brain-packs/` filenames |
| `--target` | Surface budget preset: `neon` (220 KB, default), `antigravity` (900 KB), `aistudio` (1.5 MB) |
| `--clipboard-chars` | Max characters before falling back from clipboard to file (default: `30000`) |
| `--split` | Split pack across multiple files on file boundaries (always writes to disk) |
| `--part-kb` | Max kilobytes per part when `--split` is used (defaults by `--target`) |
| `--max-parts` | Maximum number of parts when `--split` is used (default: `10`) |
| `--out` | Optional output file path when falling back from clipboard |
| `--max-bytes` | Maximum file size in bytes to include (default: `102400`) |
| `--max-tokens` | Optional token cap; forces file fallback if exceeded and caps pack budget at `max_tokens * 4` bytes |
| `--tree-only` | Pack only Brain header, `FULL REPO TREE`, `MY GOAL`, and optional diff/test output (no source file bodies) |
| `--include` | Keep full repo tree, but only inline source files matching these relative POSIX prefixes or globs |
| `--full` | Raise token budget to `400000` tokens and write `.txt` file when exceeding `65000` tokens |
| `--exclude` | Additional file/glob pattern to exclude (repeatable) |
| `--no-clipboard` | Skip clipboard and write directly to fallback file |
| `--no-redact` | Disable inline secret redaction inside packed file contents |
| `--no-skills` | Skip automatic Antigravity skill discovery |
| `--dry-run` | Preview matched files, skipped files, and estimated token count without copying or writing output |

### `skills/brawn-worker/worker.py`

| Flag | Description |
| :--- | :--- |
| `--prompt-file` | Read the prompt from a UTF-8 file |
| `--stdin` | Read the prompt from standard input |
| `--temperature` | Sampling temperature between `0.0` and `2.0` (default: `0.2`) |
| `--allow-secrets` | Bypass the pre-flight secret scanner |
| `--timeout` | Request timeout in seconds (overrides `BRAWN_TIMEOUT`) |

## Running Tests

```bash
python -m unittest discover -s tests
```

## Templates & Optional Local Gateway

- **IDE Orchestration Rules:** [`templates/GEMINI.md.example`](templates/GEMINI.md.example)
- **Optional Local Router (LiteLLM / Docker):** [`advanced-gateway/README.md`](advanced-gateway/README.md)

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE).

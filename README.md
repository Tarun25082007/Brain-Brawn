# Brain & Brawn

**Keep your IDE agent's context window clean and your architecture sharp.**

`brain-and-brawn` is a lightweight, zero-dependency Python 3.10+ workflow for Antigravity and agentic IDEs that separates **high-level architectural planning (the Brain)** from **local code execution (the Brawn)**.

```mermaid
flowchart LR
    A["File Scout<br/>(pack-for-brain)"] --> B["scripts/pack_brain.py<br/>(Budgets, exclusions & secret redaction)"]
    B -->|--dry-run| H["Preview Summary<br/>(Files, skipped & tokens)"]
    B -->|--tree-only / --include / --full| C["External Brain<br/>(Claude / Gemini / DeepSeek / GLM / Kimi)"]
    C -->|Context Pull Loop| B
    C --> D["Execution Blueprint<br/>([CORE] / [HYDROGEN] / [WORKER-FAST])"]
    D --> E["IDE Core / Hydrogen<br/>(All code, wiring, tests & secrets)"]
    D --> F["Local Gateway<br/>(BRAWN_API_BASE)"]
    F --> G["worker-fast<br/>(READMEs, API docs & Mermaid diagrams)"]
```

## Quickstart (2 Minutes)

Zero external Python dependencies (`pip install` not required)—uses only the Python 3.10+ standard library on **macOS**, **Linux**, and **Windows**.

### 1. Clone & Pack Context

```bash
git clone https://github.com/Tarun25082007/Brain-Brawn.git
cd Brain-Brawn
```

From any repository root, pack only the relevant files (or the whole repo) with your goal:

**macOS / Linux:**
```bash
python3 /path/to/Brain-Brawn/scripts/pack_brain.py --goal "Add rate limiting to login" src/auth.py
# Preview matched/skipped files and token estimate without writing to clipboard or disk:
python3 /path/to/Brain-Brawn/scripts/pack_brain.py --dry-run --goal "Add rate limiting to login" src/auth.py
```

**Windows (PowerShell):**
```powershell
python "C:\path\to\Brain-Brawn\scripts\pack_brain.py" --goal "Add rate limiting to login" src\auth.py
# Preview matched/skipped files and token estimate without writing to clipboard or disk:
python "C:\path\to\Brain-Brawn\scripts\pack_brain.py" --dry-run --goal "Add rate limiting to login" src\auth.py
```

- **Top-of-File Token Manifest:** Every generated pack starts with a 5-line `=== PACK MANIFEST ===` header showing estimated tokens (`~chars / 4`), included file count, scope, and the top 5 heaviest included files.
- **Preview (`--dry-run`):** Prints tree, packed, omitted, and skipped counts, skipped reasons (`exceeds_max_bytes`, `json_over_20kb`, `unreadable_or_binary`, `symlink_outside_root`), and estimated token count without touching the clipboard or disk (and without running `--diff` or `--test` subprocesses).
- **Clipboard Output:** Packs within `--clipboard-chars` (default `30,000` chars) and `--target` (`neon` 220 KB default) are copied straight to your system clipboard (`pbcopy` on macOS, `wl-copy`/`xclip`/`xsel` on Linux, `clip` UTF-16LE / PowerShell `Set-Clipboard` on Windows).
- **File Fallback:** Packs exceeding `--clipboard-chars`, `--max-tokens`, or the `65,000`-token `--full` clipboard cap (or when using `--no-clipboard` / `--split`) are written to `<OneDrive/Desktop or Desktop or cwd>/brain-packs/brain-<repo>[-<tag>]-<YYYYMMDD-HHMMSS>[-partN].txt` (overridable via `BRAIN_PACK_DIR` or `--out`).

#### Packing Modes & Guardrails

- **`--tree-only`:** Pack only the Brain header, `FULL REPO TREE`, `MY GOAL`, and optional `--diff`/`--test` output (no source file bodies) so the Brain picks the exact files to pull. Cannot be combined with `--full` or `--include`.
- **`--include` / `--scope <prefixes_or_globs...>`:** Keep the full repo tree, but only inline source files matching the given relative POSIX prefixes or globs.
- **`--full`:** Raise the byte budget to `400,000` tokens (overridable via `--max-tokens`). Warns on `stderr` above `120,000` tokens and **aborts** above the `150,000`-token hard ceiling (printing the top 10 heaviest files so you can `--exclude` them or narrow with `--scope`). If over `65,000` tokens, writes a `.txt` file and copies a short notice + path to the clipboard (unless `--no-clipboard`).
- **`--files <paths...>` / positional `targets`:** Pack explicit files or folders (e.g., for follow-up context pulls requested by the Brain). Explicit single-file targets allow up to `200 KB` by default unless `--max-bytes` is explicitly set.
- **`--with-tests`:** Include test and docs files/directories (`*.test.*`, `*.spec.*`, `__tests__/`, `docs/`) that are excluded by default.
- **Brain-First Reasoning (No Skills):** Brain performs all architectural, security, UX, and edge-case reasoning directly; Antigravity skill discovery and slash-command skill invocations are disabled.

### 2. Route to Your External Brain & Execute

1. Paste (`Ctrl+V` / `Cmd+V`) into your chosen Browser Brain (**Claude**, **Gemini**, **DeepSeek**, **Z.ai GLM**, or **Kimi**).
2. If the Brain responds with a single-line `python scripts/pack_brain.py --files ...` Context Pull command, run it and paste the updated pack back to the Brain.
3. Paste the returned **Execution Blueprint** into your IDE agent.
4. Your IDE agent executes `[CORE]` / `[HYDROGEN]` steps directly (all code, boilerplate, refactoring, config, and unit tests), and optionally offloads `[WORKER-FAST]` non-code documentation steps via `skills/brawn-worker/worker.py`.

## Environment Variables

| Variable | Used By | Description | Default |
| :--- | :--- | :--- | :--- |
| `BRAIN_PACK_DIR` | `pack_brain.py` | Override directory for fallback pack files (avoids OneDrive Desktop sync) | `<OneDrive/Desktop or Desktop or cwd>/brain-packs` |
| `BRAWN_API_BASE` | `worker.py` | OpenAI-compatible base URL (supports bare hosts, `/v1` or `/vN` paths, or full `.../chat/completions` URLs) | `http://127.0.0.1:4000/v1` |
| `BRAWN_API_KEY` | `worker.py` | Bearer token for the local gateway (optional for local Ollama) | Unset |
| `BRAWN_TIMEOUT` | `worker.py` | Request timeout in seconds (positive integer) | `120` |

> **Note:** `<BRAIN_BRAWN_DIR>` in [`skills/pack-for-brain/SKILL.md`](skills/pack-for-brain/SKILL.md), [`skills/brawn-worker/SKILL.md`](skills/brawn-worker/SKILL.md), and [`templates/GEMINI.md.example`](templates/GEMINI.md.example) is a documentation placeholder for your local clone path, not an environment variable read by the scripts.

## Security & Privacy

`brain-and-brawn` enforces a two-layer defense against credential leaks:

1. **Packer Exclusions & Inline Redaction (`scripts/pack_brain.py`):**
   - **Auto-withheld secrets & dirs:** `.env*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.tfstate*`, `*.tfvars`, `*.jks`, `*.keystore`, `*.ppk`, `*.kdbx`, `id_rsa*`, `id_ed25519*`, `id_ecdsa*`, `id_dsa*`, `.npmrc`, `.pypirc`, `.netrc`, `service-account*.json`, `google-services.json`, `kubeconfig*`, `*secret*`, `*credentials*` (listed in `FULL REPO TREE` as `(withheld: ...)` with no file contents).
   - **Auto-skipped bloat, assets & oversized files:** Lockfiles (`package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `poetry.lock`, `Cargo.lock`, `go.sum`, `bun.lockb`, `Pipfile.lock`, `composer.lock`, `Gemfile.lock`, `npm-shrinkwrap.json`, `brain-context.txt`), `*.min.js`, `*.min.css`, `*.map`, `brain-*.txt`, binary/media/font/archive files (including `.svg`, `.sqlite`, `.db`), data assets (`.csv`, `.sql`, `.ipynb`), `.json` files over `20 KB` (unless explicitly targeted), files over `--max-bytes` (`51,200` bytes / `50 KB` default, or `200 KB` for explicit single-file targets unless `--max-bytes` is explicitly set, replaced with a one-line `[SKIPPED: ...]` placeholder), symlinks outside the repo root, and tests/docs unless `--with-tests` is passed.
   - **Inline redaction (unless `--no-redact`):** Redacts PEM private keys (including truncated/unclosed blocks), `sk-...`, `sk_live_`/`rk_live_`, Slack `xox[abprs]-...`, `github_pat_...`, `gh[pousr]_...`, JWTs (`eyJ...`), SendGrid (`SG....`), npm (`npm_...`), `AIza...`, `AKIA...`, `AWS_SECRET(_ACCESS_KEY)`, database URIs (`mongodb(+srv)`, `postgres(ql)`, `mysql`, `redis`, `amqp`), quoted secret/password/token assignments, unquoted `.env`-style `KEY|SECRET|TOKEN|PASSWORD` assignments, Docker Compose default secrets (`${VAR:-secret}`), and unquoted `.yml`/`.yaml`/`.properties`/`.toml` secret assignments across packed files, `--diff`, and `--test` output.
2. **Pre-Flight Scanner & Network Safety (`skills/brawn-worker/worker.py`):**
   - Scans prompts for private keys, `sk-...`, `sk_live_`/`rk_live_`, Slack tokens, `github_pat_...`, JWTs, SendGrid/npm/Google/AWS keys, `gh[pousr]_...`, database URIs, and secret/password/token assignments, blocking execution (exit code `2`) unless `--allow-secrets` is passed.
   - Performs a 1.5s fast-fail TCP check before HTTP requests and automatically bypasses `HTTP_PROXY`/`HTTPS_PROXY` for loopback gateway hosts (`localhost`, `127.0.0.1`, `127.*`, `::1`).

## CLI Reference

### `scripts/pack_brain.py`

```text
python scripts/pack_brain.py [options] [targets ...]
```

| Argument / Flag | Description |
| :--- | :--- |
| `targets` | Optional positional file or folder paths to pack (defaults to full repo) |
| `--goal` | Task description placed above `## SOURCE FILES` in the prompt |
| `--files` | Explicit file/folder paths to pack (merges with positional `targets`) |
| `--diff` | Include `git diff HEAD` (excluding secret/lockfile/bloat pathspecs, redacted, truncated at `12,000` chars) |
| `--test` | Run `python -m unittest discover -s tests` and include the last `120` lines + exit code |
| `--test-cmd` | Custom test command (parsed with `shlex.split`, `shell=False`, 60s timeout) |
| `--tag` | Optional tag slug for parallel-safe `brain-packs/` filenames |
| `--target` | Surface budget preset: `neon` (`220 KB`, default), `antigravity` (`900 KB`), `aistudio` (`1.5 MB`) |
| `--clipboard-chars` | Max characters before falling back from clipboard to file (default: `30000`) |
| `--split` | Split pack across multiple files on file boundaries (always writes to disk) |
| `--part-kb` | Max kilobytes per part when `--split` is used (defaults: `neon` `220`, `antigravity` `900`, `aistudio` `500`) |
| `--max-parts` | Maximum number of parts when `--split` is used (default: `10`) |
| `--out` | Optional output file path when falling back from clipboard |
| `--max-bytes` | Maximum single-file size in bytes to include (default: `51200` / `50 KB`; explicit single-file targets allow up to `200 KB` unless explicitly set) |
| `--max-tokens` | Optional token cap; forces file fallback if exceeded and caps pack budget at `max_tokens * 4` bytes |
| `--tree-only` | Pack only Brain header, `FULL REPO TREE`, `MY GOAL`, and optional diff/test output (no source file bodies) |
| `--include`, `--scope` | Keep full repo tree, but only inline source files matching these relative POSIX prefixes or globs |
| `--full` | Raise token budget to `400,000` tokens (warns >`120,000`, aborts >`150,000`) and write `.txt` file when exceeding `65,000` tokens |
| `--exclude` | Additional file/glob pattern or directory prefix to exclude (repeatable) |
| `--with-tests` | Include test and docs files/directories (`*.test.*`, `*.spec.*`, `__tests__/`, `docs/`) excluded by default |
| `--no-clipboard` | Skip clipboard and write directly to fallback file |
| `--no-redact` | Disable inline secret redaction inside packed file contents, diff, and test output |
| `--no-skills` | Deprecated no-op kept for CLI compatibility (skill discovery is disabled) |
| `--dry-run` | Preview matched files, skipped files, and estimated token count without copying or writing output |

### `skills/brawn-worker/worker.py`

```text
python skills/brawn-worker/worker.py [alias] [prompt] [options]
```

| Argument / Flag | Description |
| :--- | :--- |
| `alias` | Optional docs-only gateway model alias (default: `worker-fast`; `worker-code` is retired and rejected; must match `^[A-Za-z0-9._:/-]{1,64}$`) |
| `prompt` | Optional self-contained docs-only task prompt (or `-` to read from `stdin`) |
| `--prompt-file` | Read the prompt from a UTF-8 file (`utf-8-sig` supported; mutually exclusive with `--stdin`) |
| `--stdin` | Read the prompt from standard input (mutually exclusive with `--prompt-file`) |
| `--temperature` | Sampling temperature between `0.0` and `2.0` (default: `0.2`) |
| `--allow-secrets` | Bypass the pre-flight secret scanner |
| `--timeout` | Request timeout in seconds (`>= 1`, overrides `BRAWN_TIMEOUT`) |

## Running Tests

```bash
python -W error -m unittest discover -s tests -v
```

CI runs this suite across `ubuntu-latest`, `macos-latest`, and `windows-latest` on Python `3.10`, `3.11`, `3.12`, and `3.13` (see [`.github/workflows/ci.yml`](.github/workflows/ci.yml)).

## Skills, Templates & Optional Local Gateway

- **Context Scout Skill:** [`skills/pack-for-brain/SKILL.md`](skills/pack-for-brain/SKILL.md)
- **Brawn Worker Skill:** [`skills/brawn-worker/SKILL.md`](skills/brawn-worker/SKILL.md)
- **IDE Orchestration Rules:** [`templates/GEMINI.md.example`](templates/GEMINI.md.example)
- **Optional Local Router (LiteLLM):** [`advanced-gateway/README.md`](advanced-gateway/README.md) & [`advanced-gateway/litellm_config.example.yaml`](advanced-gateway/litellm_config.example.yaml)

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE).

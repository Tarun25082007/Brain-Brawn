# Brain & Brawn

**Keep your IDE agent's context window clean and your architecture sharp.**

`brain-and-brawn` is a lightweight, zero-dependency Python 3.9+ workflow for Antigravity and agentic IDEs that separates **high-level architectural planning (the Brain)** from **local code execution (the Brawn)**.

```mermaid
flowchart LR
    A["File Scout<br/>(pack-for-brain)"] --> B["scripts/pack_brain.py<br/>(Strip secrets + 65K guardrail)"]
    B --> C["External Brain<br/>(Claude / Gemini / DeepSeek / GLM / Kimi)"]
    C --> D["Execution Blueprint<br/>([CORE] / [HYDROGEN] / [WORKER-*])"]
    D --> E["IDE Core / Hydrogen<br/>(Cross-file wiring & secrets)"]
    D --> F["Local Gateway<br/>(BRAWN_API_BASE)"]
    F --> G["worker-code / worker-fast<br/>(Boilerplate, tests & docs)"]
```

## Quickstart (2 Minutes)

Zero external Python dependencies (`pip install` not required)—uses only the Python 3.9+ standard library on **macOS**, **Linux**, and **Windows**.

### 1. Clone & Pack Context

```bash
git clone https://github.com/your-org/brain-and-brawn.git
cd brain-and-brawn
```

From any repository root, pack only the relevant files (or the whole repo) with your goal:

**macOS / Linux:**
```bash
python3 /path/to/brain-and-brawn/scripts/pack_brain.py --goal "Add rate limiting to login" src/auth.py
```

**Windows (PowerShell):**
```powershell
python "C:\path\to\brain-and-brawn\scripts\pack_brain.py" --goal "Add rate limiting to login" src\auth.py
```

- **Under ~65K tokens:** Copied straight to your system clipboard (`pbcopy` on macOS, `wl-copy`/`xclip`/`xsel` on Linux, `clip` UTF-16LE / PowerShell `Set-Clipboard` on Windows).
- **Over ~65K tokens (or `--no-clipboard`):** Safely written to `brain-context.txt` (via `--out`, or Desktop / OneDrive Desktop / current directory).

### 2. Route to Your External Brain & Execute

1. Paste (`Ctrl+V` / `Cmd+V`) into your chosen Browser Brain (**Claude**, **Gemini**, **DeepSeek**, **Z.ai GLM**, or **Kimi**).
2. Paste the returned **Execution Blueprint** into your IDE agent.
3. Your IDE agent executes `[CORE]` / `[HYDROGEN]` steps directly, and optionally offloads `[WORKER-CODE]` / `[WORKER-FAST]` steps via `skills/brawn-worker/worker.py`.

## Environment Variables (`brawn-worker`)

| Variable | Description | Default |
| :--- | :--- | :--- |
| `BRAWN_API_BASE` | OpenAI-compatible local gateway base URL | `http://127.0.0.1:4000/v1` |
| `BRAWN_API_KEY` | Bearer token for the local gateway (optional for local Ollama) | Unset |
| `BRAWN_TIMEOUT` | Request timeout in seconds | `120` |

## Security & Privacy

`brain-and-brawn` enforces a two-layer defense against credential leaks:

1. **Packer Secret Stripping (`scripts/pack_brain.py`):** Automatically ignores `.env*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `*secret*`, `*credentials*`, lockfiles, and binary assets before anything reaches your clipboard or `brain-context.txt`.
2. **Pre-Flight Scanner (`skills/brawn-worker/worker.py`):** Scans prompts for `PRIVATE KEY`, `sk-...`, `AKIA...`, `AWS_SECRET`, and `ghp_...` patterns and blocks execution unless `--allow-secrets` is explicitly passed.

## Templates & Optional Local Gateway

- **IDE Orchestration Rules:** [`templates/GEMINI.md.example`](templates/GEMINI.md.example)
- **Optional Local Router (LiteLLM / Docker):** [`advanced-gateway/README.md`](advanced-gateway/README.md)

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE).

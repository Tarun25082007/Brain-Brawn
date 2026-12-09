# Optional Phase 2: Docker & LiteLLM Gateway

This guide explains how to run an optional local [LiteLLM](https://docs.litellm.ai/) gateway for **Brain & Brawn** so your IDE agent can offload docs-only `[WORKER-FAST]` steps (READMEs, API docs, changelogs, Mermaid diagrams) to fast cloud models (or local Ollama).

## 1. Prerequisites & Configuration

Copy `litellm_config.example.yaml` to `litellm_config.yaml` and set the referenced `os.environ/...` variables before starting LiteLLM:

```bash
cp advanced-gateway/litellm_config.example.yaml advanced-gateway/litellm_config.yaml
export UPSTREAM_API_BASE="https://your-upstream-endpoint.com/v1"
export UPSTREAM_API_KEY="your-upstream-api-key"
export LITELLM_MASTER_KEY="your-local-gateway-key"
```

Start the gateway (CLI or Docker):

```bash
litellm --config advanced-gateway/litellm_config.yaml --host 127.0.0.1 --port 4000
```

## 2. Environment Variables (`worker.py`)

Set these variables in the shell where your IDE agent invokes `skills/brawn-worker/worker.py`:

| Variable | Description | Default |
| :--- | :--- | :--- |
| `BRAWN_API_BASE` | OpenAI-compatible gateway base URL | `http://127.0.0.1:4000/v1` |
| `BRAWN_API_KEY` | Bearer token matching `LITELLM_MASTER_KEY` (optional for Ollama) | Unset |
| `BRAWN_TIMEOUT` | Request timeout in seconds | `120` |

## 3. Healthcheck

Verify the gateway is reachable:

```bash
curl http://127.0.0.1:4000/health/liveliness
curl http://127.0.0.1:4000/v1/models -H "Authorization: Bearer $BRAWN_API_KEY"
```

## 4. Example Worker Invocation

```bash
export BRAWN_API_BASE="http://127.0.0.1:4000/v1"
export BRAWN_API_KEY="your-local-gateway-key"
python skills/brawn-worker/worker.py worker-fast "Write a 3-line Mermaid flowchart for an API request."
```

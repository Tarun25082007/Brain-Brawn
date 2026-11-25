#!/usr/bin/env python3
"""Optional Phase 2 worker client for an OpenAI-compatible local gateway."""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_API_BASE = "http://127.0.0.1:4000/v1"
DEFAULT_TIMEOUT = 120

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private_key", re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----")),
    ("openai_or_gateway_sk", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("aws_secret_env", re.compile(r"\bAWS_SECRET(?:_ACCESS_KEY)?\s*[:=]\s*\S+")),
    ("github_pat", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the Brawn worker."""
    parser = argparse.ArgumentParser(
        description="Send a self-contained generation task to a local Brawn gateway."
    )
    parser.add_argument(
        "alias",
        nargs="?",
        default="worker-code",
        help="Model alias configured on the gateway (e.g., worker-code, worker-fast)",
    )
    parser.add_argument(
        "prompt",
        nargs="?",
        default=None,
        help="Self-contained task prompt (or pass '-' with --stdin / --prompt-file)",
    )
    parser.add_argument(
        "--prompt-file",
        type=Path,
        default=None,
        help="Read the prompt from a UTF-8 file",
    )
    parser.add_argument(
        "--stdin",
        action="store_true",
        help="Read the prompt from standard input",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.2,
        help="Sampling temperature (default: 0.2)",
    )
    parser.add_argument(
        "--allow-secrets",
        action="store_true",
        help="Bypass the pre-flight secret scanner",
    )
    return parser.parse_intermixed_args(argv)


def load_prompt(args: argparse.Namespace) -> str:
    """Load prompt text from --prompt-file, --stdin, '-', or positional argument."""
    if args.prompt_file is not None:
        return args.prompt_file.read_text(encoding="utf-8")
    if args.stdin or args.prompt == "-":
        return sys.stdin.read()
    if args.prompt is not None:
        return args.prompt
    return ""


def contains_potential_secrets(text: str) -> list[str]:
    """Return names of any potential secret patterns matched in text."""
    findings: list[str] = []
    for name, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            findings.append(name)
    return findings


def validate_base_url(base_url: str) -> str:
    """Validate that base_url uses http/https and includes a network host."""
    cleaned = (base_url or DEFAULT_API_BASE).strip()
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError(
            f"Invalid BRAWN_API_BASE '{base_url}': must be an http(s) URL with a host."
        )
    return cleaned.rstrip("/")


def build_request(
    base_url: str,
    api_key: str | None,
    model: str,
    prompt: str,
    temperature: float,
) -> urllib.request.Request:
    """Build an OpenAI-compatible chat completions Request."""
    normalized = validate_base_url(base_url)
    if normalized.endswith("/chat/completions"):
        endpoint = normalized
    elif normalized.endswith("/v1"):
        endpoint = f"{normalized}/chat/completions"
    else:
        endpoint = f"{normalized}/v1/chat/completions"

    headers = {"Content-Type": "application/json"}
    if api_key and api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    payload = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
        }
    ).encode("utf-8")

    return urllib.request.Request(endpoint, data=payload, headers=headers)


def call_gateway(req: urllib.request.Request, timeout: int) -> str:
    """Fast-fail TCP check (1.5s) then execute HTTP request and return message content."""
    parsed = urllib.parse.urlparse(req.full_url)
    if parsed.hostname:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.create_connection((parsed.hostname, port), timeout=1.5):
            pass

    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return str(data["choices"][0]["message"]["content"])


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for Brawn worker."""
    args = parse_args(argv)
    prompt = load_prompt(args)
    if not prompt.strip():
        print("Error: empty prompt passed to worker.py", file=sys.stderr)
        return 1

    if not args.allow_secrets:
        findings = contains_potential_secrets(prompt)
        if findings:
            print(
                f"Blocked: potential secret(s) detected ({', '.join(findings)}). "
                "Remove sensitive data or pass --allow-secrets to override.",
                file=sys.stderr,
            )
            return 2

    base_url = os.environ.get("BRAWN_API_BASE", DEFAULT_API_BASE)
    api_key = os.environ.get("BRAWN_API_KEY")
    try:
        timeout = int(os.environ.get("BRAWN_TIMEOUT", str(DEFAULT_TIMEOUT)))
    except ValueError:
        timeout = DEFAULT_TIMEOUT

    try:
        req = build_request(base_url, api_key, args.alias, prompt, args.temperature)
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    try:
        content = call_gateway(req, timeout=timeout)
        print(content)
        return 0
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        print(f"Gateway HTTP {exc.code} from {req.full_url}: {body}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(
            f"Gateway unreachable at {req.full_url} ({exc}). "
            "Start your local gateway (e.g., LiteLLM or Ollama) or set BRAWN_API_BASE.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())

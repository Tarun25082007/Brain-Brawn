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
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("aws_secret_env", re.compile(r"\bAWS_SECRET(?:_ACCESS_KEY)?\s*[:=]\s*\S+")),
    ("github_pat", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("database_uri", re.compile(r"""\b(?:mongodb(?:\+srv)?|postgres(?:ql)?|mysql|redis|amqp)://[^:\s]+:[^@\s]+@[^\s"'`]+""")),
    (
        "inline_secret_assignment",
        re.compile(
            r"""(?i)\b(?:api_key|secret_key|client_secret|password|passwd|auth_token|access_token)\s*[:=]\s*(["'])[^"'\r\n]{8,}\1"""
        ),
    ),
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
    args = parser.parse_intermixed_args(argv)
    if not (0.0 <= args.temperature <= 2.0):
        parser.error("--temperature must be between 0.0 and 2.0")
    return args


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


def parse_timeout(raw: str | None, default: int = DEFAULT_TIMEOUT) -> int:
    """Parse BRAWN_TIMEOUT as a positive integer, falling back to default."""
    if raw is None:
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    return value if value >= 1 else default


def extract_message_content(payload: dict[str, object]) -> str:
    """Extract assistant message content from an OpenAI-compatible JSON payload."""
    if not isinstance(payload, dict):
        raise ValueError("Malformed gateway response: expected a JSON object.")
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValueError("Malformed gateway response: 'choices' must be a non-empty list.")
    first = choices[0]
    if not isinstance(first, dict):
        raise ValueError("Malformed gateway response: 'choices[0]' must be an object.")
    message = first.get("message")
    if not isinstance(message, dict):
        raise ValueError("Malformed gateway response: 'message' must be an object.")
    content = message.get("content")
    if content is None or not isinstance(content, str):
        raise ValueError("Malformed gateway response: 'message.content' is missing or null.")
    return content


def call_gateway(req: urllib.request.Request, timeout: int) -> str:
    """Fast-fail TCP check (1.5s, unless proxy configured) then execute HTTP request and return message content."""
    has_proxy = bool(
        os.environ.get("HTTP_PROXY")
        or os.environ.get("HTTPS_PROXY")
        or os.environ.get("http_proxy")
        or os.environ.get("https_proxy")
    )
    parsed = urllib.parse.urlparse(req.full_url)
    if parsed.hostname and not has_proxy:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.create_connection((parsed.hostname, port), timeout=min(1.5, float(timeout))):
            pass

    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return extract_message_content(data)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for Brawn worker."""
    args = parse_args(argv)
    try:
        prompt = load_prompt(args)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"Error reading prompt: {exc}", file=sys.stderr)
        return 1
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
    timeout = parse_timeout(os.environ.get("BRAWN_TIMEOUT"))

    try:
        req = build_request(base_url, api_key, args.alias, prompt, args.temperature)
    except ValueError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    try:
        content = call_gateway(req, timeout=timeout)
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        print(content)
        return 0
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"Invalid gateway response from {req.full_url}: {exc}", file=sys.stderr)
        return 1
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

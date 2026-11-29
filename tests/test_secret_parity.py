import importlib.util
import sys
import unittest
from pathlib import Path

from tests._helpers import HermeticEnv

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_module_from_path(module_name: str, file_path: Path):
    """Load a Python module from a file path using importlib.util."""
    spec = importlib.util.spec_from_file_location(module_name, str(file_path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load module {module_name} from {file_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


pack_brain = _load_module_from_path("pack_brain", _PROJECT_ROOT / "scripts" / "pack_brain.py")
worker = _load_module_from_path(
    "worker", _PROJECT_ROOT / "skills" / "brawn-worker" / "worker.py"
)

POSITIVE: list[tuple[str, str]] = [
    ("OPENAI_API_KEY assignment", 'OPENAI_API_KEY = "' + "testval_" + "1234567890" + '"'),
    ("DB_PASSWORD assignment", 'DB_PASSWORD = "' + "hunter2_" + "secret99" + '"'),
    ("JSON quoted password", '{"password": "' + "secret_" + "value123" + '"}'),
    ("redis URI without user", "redis://:" + "pw123456" + "@host:6379"),
    ("lowercase aws_secret_access_key", "aws_secret_" + "access_key = " + "wJalrXUtnFEMI/" + "K7MDENG"),
    ("Stripe live key", "stripe = " + "sk_live_" + "1234567890abcdefghij"),
    ("Slack bot token", "slack = " + "xoxb-" + "1234567890-abcdef123456"),
    ("GitHub fine-grained PAT", "gh = " + "github_pat_" + "1234567890abcdefghijklmnop"),
    (
        "JWT token",
        "auth = " + "eyJ" + "hbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0" + "." + "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    ),
    ("OpenSSH private key header", "-----BEGIN OPENSSH PRIVATE " + "KEY-----\nb3BlbnNzaC1rZXktdjE"),
]

NEGATIVE: list[str] = [
    "password = get_password()",
    'name = "hello_world_test"',
    'api_key = "short"',
]


class TestSecretParity(HermeticEnv):
    """Verify pack_brain.redact_secrets and worker.contains_potential_secrets stay in parity."""

    def test_positive_cases_are_redacted_and_flagged(self) -> None:
        for description, secret_string in POSITIVE:
            with self.subTest(description=description):
                redacted = pack_brain.redact_secrets(secret_string)
                self.assertNotEqual(
                    redacted,
                    secret_string,
                    f"redact_secrets did not modify: {description}",
                )
                flagged = worker.contains_potential_secrets(secret_string)
                self.assertTrue(
                    len(flagged) > 0,
                    f"contains_potential_secrets did not flag: {description}",
                )

    def test_negative_cases_are_unchanged_and_not_flagged(self) -> None:
        for negative_string in NEGATIVE:
            with self.subTest(string=negative_string):
                redacted = pack_brain.redact_secrets(negative_string)
                self.assertEqual(
                    redacted,
                    negative_string,
                    f"redact_secrets incorrectly modified: {negative_string}",
                )
                flagged = worker.contains_potential_secrets(negative_string)
                self.assertEqual(
                    flagged,
                    [],
                    f"contains_potential_secrets incorrectly flagged: {negative_string}",
                )


if __name__ == "__main__":
    unittest.main()

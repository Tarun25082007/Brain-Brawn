"""Unit tests for skills/brawn-worker/worker.py."""

import importlib.util
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKER_PATH = REPO_ROOT / "skills" / "brawn-worker" / "worker.py"

spec = importlib.util.spec_from_file_location("brawn_worker", WORKER_PATH)
assert spec is not None and spec.loader is not None
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


class TestBrawnWorker(unittest.TestCase):
    def test_env_auth_header_omitted_when_unset(self) -> None:
        req_no_key = worker.build_request(
            base_url="http://127.0.0.1:4000/v1",
            api_key=None,
            model="worker-code",
            prompt="hello",
            temperature=0.2,
        )
        self.assertEqual(req_no_key.full_url, "http://127.0.0.1:4000/v1/chat/completions")
        self.assertIsNone(req_no_key.get_header("Authorization"))

        req_with_key = worker.build_request(
            base_url="http://127.0.0.1:4000",
            api_key="test-token-value",
            model="worker-fast",
            prompt="hello",
            temperature=0.2,
        )
        self.assertEqual(req_with_key.full_url, "http://127.0.0.1:4000/v1/chat/completions")
        self.assertEqual(req_with_key.get_header("Authorization"), "Bearer test-token-value")

    def test_stdin_and_file_prompt_loading(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prompt_file = Path(tmp) / "prompt.txt"
            prompt_file.write_text("from file", encoding="utf-8")
            args_file = worker.parse_args(["worker-code", "--prompt-file", str(prompt_file)])
            self.assertEqual(worker.load_prompt(args_file), "from file")

        with patch("sys.stdin", io.StringIO("from stdin")):
            args_stdin = worker.parse_args(["worker-fast", "--stdin"])
            self.assertEqual(worker.load_prompt(args_stdin), "from stdin")

        with patch("sys.stdin", io.StringIO("from dash")):
            args_dash = worker.parse_args(["worker-fast", "-"])
            self.assertEqual(worker.load_prompt(args_dash), "from dash")

    def test_secret_scanner_blocks_by_default(self) -> None:
        secret_prompt = "Here is my key: -----BEGIN RSA PRIVATE KEY-----\nabc"
        self.assertIn("private_key", worker.contains_potential_secrets(secret_prompt))

        with patch("sys.stderr", new_callable=io.StringIO) as fake_err, patch(
            "urllib.request.urlopen"
        ) as mock_open:
            rc = worker.main(["worker-code", secret_prompt])
            self.assertEqual(rc, 2)
            self.assertIn("Blocked:", fake_err.getvalue())
            mock_open.assert_not_called()

        mock_resp = MagicMock()
        mock_resp.read.return_value = json.dumps(
            {"choices": [{"message": {"content": "ok"}}]}
        ).encode("utf-8")
        mock_resp.__enter__.return_value = mock_resp

        with patch("socket.create_connection", return_value=MagicMock()), patch(
            "urllib.request.urlopen", return_value=mock_resp
        ), patch("sys.stdout", new_callable=io.StringIO):
            rc_allowed = worker.main(["worker-code", "--allow-secrets", secret_prompt])
            self.assertEqual(rc_allowed, 0)

    def test_http_and_connection_error_handling(self) -> None:
        http_err = urllib.error.HTTPError(
            url="http://127.0.0.1:4000/v1/chat/completions",
            code=401,
            msg="Unauthorized",
            hdrs=None,
            fp=io.BytesIO(b"bad key"),
        )
        with patch("socket.create_connection", return_value=MagicMock()), patch(
            "urllib.request.urlopen", side_effect=http_err
        ), patch("sys.stderr", new_callable=io.StringIO) as fake_err:
            rc = worker.main(["worker-code", "generate unit test"])
            self.assertEqual(rc, 1)
            self.assertIn("Gateway HTTP 401", fake_err.getvalue())

        with patch("socket.create_connection", return_value=MagicMock()), patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.URLError("connection refused"),
        ), patch("sys.stderr", new_callable=io.StringIO) as fake_err:
            rc = worker.main(["worker-code", "generate unit test"])
            self.assertEqual(rc, 1)
            self.assertIn("Gateway unreachable", fake_err.getvalue())

    def test_tcp_fast_fail_before_urlopen(self) -> None:
        with patch(
            "socket.create_connection",
            side_effect=TimeoutError("timed out"),
        ) as mock_conn, patch("urllib.request.urlopen") as mock_open, patch(
            "sys.stderr", new_callable=io.StringIO
        ) as fake_err:
            rc = worker.main(["worker-code", "generate unit test"])
            self.assertEqual(rc, 1)
            mock_conn.assert_called_once_with(("127.0.0.1", 4000), timeout=1.5)
            mock_open.assert_not_called()
            self.assertIn("Gateway unreachable", fake_err.getvalue())

    def test_rejects_non_http_url_schemes(self) -> None:
        for bad_url in (
            "file:///etc/passwd",
            "ftp://127.0.0.1:4000/v1",
            "data:text/plain,hi",
        ):
            with self.assertRaises(ValueError):
                worker.build_request(bad_url, None, "worker-code", "hi", 0.2)

            with patch.dict("os.environ", {"BRAWN_API_BASE": bad_url}), patch(
                "urllib.request.urlopen"
            ) as mock_open, patch("sys.stderr", new_callable=io.StringIO) as fake_err:
                rc = worker.main(["worker-code", "hello"])
                self.assertEqual(rc, 1)
                mock_open.assert_not_called()
                self.assertIn("Invalid BRAWN_API_BASE", fake_err.getvalue())

    def test_contains_potential_secrets_parity(self) -> None:
        """Verify worker.contains_potential_secrets detects google_api_key and database_uri."""
        google_findings = worker.contains_potential_secrets(
            "key = AIzaSyDummyTestKeyValue123456789012345"
        )
        self.assertIn("google_api_key", google_findings)

        db_findings = worker.contains_potential_secrets(
            "url = postgres://user:pass@localhost:5432/db"
        )
        self.assertIn("database_uri", db_findings)

    def test_parse_timeout_bounds(self) -> None:
        """Verify worker.parse_timeout handles invalid inputs and valid integer strings."""
        self.assertEqual(worker.parse_timeout("0"), worker.DEFAULT_TIMEOUT)
        self.assertEqual(worker.parse_timeout("-5"), worker.DEFAULT_TIMEOUT)
        self.assertEqual(worker.parse_timeout("abc"), worker.DEFAULT_TIMEOUT)
        self.assertEqual(worker.parse_timeout(None), worker.DEFAULT_TIMEOUT)
        self.assertEqual(worker.parse_timeout("45"), 45)

    def test_extract_message_content_malformed_payload(self) -> None:
        """Verify worker.extract_message_content raises ValueError for malformed payloads."""
        with self.assertRaises(ValueError):
            worker.extract_message_content({"choices": []})

        with self.assertRaises(ValueError):
            worker.extract_message_content({"choices": [{"message": None}]})

        with self.assertRaises(ValueError):
            worker.extract_message_content({"choices": [{"message": {"content": None}}]})

        valid_payload = {"choices": [{"message": {"content": "Hello World"}}]}
        self.assertEqual(worker.extract_message_content(valid_payload), "Hello World")

    def test_rejects_url_without_host(self) -> None:
        with self.assertRaises(ValueError):
            worker.build_request("http://", None, "worker-code", "hi", 0.2)

        with patch.dict("os.environ", {"BRAWN_API_BASE": "http://"}), patch(
            "urllib.request.urlopen"
        ) as mock_open, patch("sys.stderr", new_callable=io.StringIO) as fake_err:
            rc = worker.main(["worker-code", "hello"])
            self.assertEqual(rc, 1)
            mock_open.assert_not_called()
            self.assertIn("Invalid BRAWN_API_BASE", fake_err.getvalue())

    def test_missing_prompt_file_exits_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "missing.txt"
            with patch("sys.stderr", new_callable=io.StringIO) as fake_err:
                rc = worker.main(["worker-code", "--prompt-file", str(path)])
            self.assertEqual(rc, 1)
            self.assertIn("Error reading prompt:", fake_err.getvalue())

    def test_contains_potential_secrets_inline_assignments(self) -> None:
        self.assertIn(
            "inline_secret_assignment",
            worker.contains_potential_secrets('api_key = "supersecret12345"'),
        )
        self.assertIn(
            "inline_secret_assignment",
            worker.contains_potential_secrets("password: 'my_long_password'"),
        )
        self.assertEqual(worker.contains_potential_secrets('api_key = "short"'), [])
        self.assertEqual(
            worker.contains_potential_secrets('name = "hello_world_test"'), []
        )

    def test_rejects_invalid_temperature(self) -> None:
        with patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit):
                worker.parse_args(["worker-code", "--temperature", "-0.1", "hi"])
            with self.assertRaises(SystemExit):
                worker.parse_args(["worker-code", "--temperature", "2.5", "hi"])

    def test_tcp_fast_fail_respects_short_timeout(self) -> None:
        with patch.dict("os.environ", {"BRAWN_TIMEOUT": "1"}), patch(
            "socket.create_connection", side_effect=TimeoutError("timed out")
        ) as mock_conn, patch("urllib.request.urlopen") as mock_open, patch(
            "sys.stderr", new_callable=io.StringIO
        ) as fake_err:
            rc = worker.main(["worker-code", "hello"])
        self.assertEqual(rc, 1)
        mock_conn.assert_called_once_with(("127.0.0.1", 4000), timeout=1.0)
        mock_open.assert_not_called()
        self.assertIn("Gateway unreachable", fake_err.getvalue())


if __name__ == "__main__":
    unittest.main()

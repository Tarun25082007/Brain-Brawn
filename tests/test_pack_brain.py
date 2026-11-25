"""Unit tests for scripts/pack_brain.py."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import pack_brain


class TestPackBrain(unittest.TestCase):
    def test_ignores_secrets_and_binaries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text("SECRET=123", encoding="utf-8")
            (root / ".env.local").write_text("SECRET=456", encoding="utf-8")
            (root / "cert.pem").write_text("PEM", encoding="utf-8")
            (root / "private.key").write_text("KEY", encoding="utf-8")
            (root / "id_rsa").write_text("RSA", encoding="utf-8")
            (root / "my_secret_config.json").write_text("{}", encoding="utf-8")
            (root / "credentials.json").write_text("{}", encoding="utf-8")
            (root / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (root / "app.py").write_text("print('ok')\n", encoding="utf-8")

            tree_lines, file_blocks = pack_brain.collect_repo(
                root=root,
                targets=[],
                max_bytes=120_000,
                extra_excludes=set(),
            )
            self.assertEqual(tree_lines, ["app.py"])
            self.assertEqual(len(file_blocks), 1)
            self.assertIn("### FILE: app.py", file_blocks[0])

    def test_allows_scripts_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts_dir = root / "scripts"
            scripts_dir.mkdir()
            (scripts_dir / "helper.py").write_text("x = 1\n", encoding="utf-8")

            tree_lines, file_blocks = pack_brain.collect_repo(
                root=root,
                targets=[],
                max_bytes=120_000,
                extra_excludes=set(),
            )
            self.assertIn("scripts/helper.py", tree_lines)
            self.assertEqual(len(file_blocks), 1)

    def test_posix_path_normalization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nested = root / "src" / "auth"
            nested.mkdir(parents=True)
            (nested / "login.py").write_text("def login(): pass\n", encoding="utf-8")

            tree_lines, file_blocks = pack_brain.collect_repo(
                root=root,
                targets=[],
                max_bytes=120_000,
                extra_excludes=set(),
            )
            self.assertEqual(tree_lines, ["src/auth/login.py"])
            self.assertNotIn("\\", tree_lines[0])
            self.assertIn("### FILE: src/auth/login.py", file_blocks[0])

    def test_fallback_file_when_over_token_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "big.txt").write_text("a" * 500, encoding="utf-8")
            out_path = root / "brain-context.txt"

            with patch("pathlib.Path.cwd", return_value=root), patch(
                "scripts.pack_brain.copy_to_clipboard"
            ) as mock_clip:
                rc = pack_brain.main(
                    ["--max-tokens", "10", "--out", str(out_path), "--goal", "test"]
                )

            self.assertEqual(rc, 0)
            mock_clip.assert_not_called()
            self.assertTrue(out_path.exists())
            content = out_path.read_text(encoding="utf-8")
            self.assertIn("## MY GOAL\ntest", content)

    def test_clipboard_dispatch_mocked(self) -> None:
        with patch.object(sys, "platform", "darwin"), patch(
            "shutil.which", side_effect=lambda cmd: "/usr/bin/pbcopy" if cmd == "pbcopy" else None
        ), patch("subprocess.run") as mock_run:
            ok, method = pack_brain.copy_to_clipboard("hello")
            self.assertTrue(ok)
            self.assertEqual(method, "pbcopy")
            mock_run.assert_called_once_with(["pbcopy"], input=b"hello", check=True)

        with patch.object(sys, "platform", "win32"), patch(
            "shutil.which", side_effect=lambda cmd: "clip.exe" if cmd == "clip" else None
        ), patch("subprocess.run") as mock_run:
            ok, method = pack_brain.copy_to_clipboard("hello")
            self.assertTrue(ok)
            self.assertEqual(method, "clip")
            mock_run.assert_called_once_with(
                ["clip"], input="hello".encode("utf-16le"), check=True
            )

        with patch.object(sys, "platform", "linux"), patch.dict(
            "os.environ", {}, clear=True
        ), patch(
            "shutil.which", side_effect=lambda cmd: "/usr/bin/xclip" if cmd == "xclip" else None
        ), patch("subprocess.run") as mock_run:
            ok, method = pack_brain.copy_to_clipboard("hello")
            self.assertTrue(ok)
            self.assertEqual(method, "xclip")
            mock_run.assert_called_once_with(
                ["xclip", "-selection", "clipboard"], input=b"hello", check=True
            )

        with patch.object(sys, "platform", "linux"), patch(
            "shutil.which", return_value=None
        ):
            ok, _ = pack_brain.copy_to_clipboard("hello")
            self.assertFalse(ok)

    def test_prunes_secret_directories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for d in ("secrets", "credentials", ".env.local.d"):
                sub = root / d
                sub.mkdir()
                (sub / "token.txt").write_text("TOP_SECRET", encoding="utf-8")
            (root / "main.py").write_text("print('hi')\n", encoding="utf-8")

            tree_lines, file_blocks = pack_brain.collect_repo(
                root=root, targets=[], max_bytes=120_000, extra_excludes=set()
            )
            self.assertEqual(tree_lines, ["main.py"])
            self.assertEqual(len(file_blocks), 1)
            self.assertNotIn("TOP_SECRET", "\n".join(file_blocks))

    def test_blocks_explicit_target_inside_secret_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            secret_dir = root / "secrets"
            secret_dir.mkdir()
            secret_file = secret_dir / "token.txt"
            secret_file.write_text("TOP_SECRET", encoding="utf-8")

            self.assertTrue(
                pack_brain.is_ignored_file(secret_file, set(), root=root)
            )
            tree_lines, file_blocks = pack_brain.collect_repo(
                root=root,
                targets=[Path("secrets/token.txt")],
                max_bytes=120_000,
                extra_excludes=set(),
            )
            self.assertEqual(tree_lines, [])
            self.assertEqual(file_blocks, [])

    def test_dynamic_markdown_fence_prevents_breakout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tricky = root / "notes.md"
            tricky.write_text("```python\nx = 1\n````\nno trailing newline", encoding="utf-8")

            _, file_blocks = pack_brain.collect_repo(
                root=root, targets=[], max_bytes=120_000, extra_excludes=set()
            )
            self.assertEqual(len(file_blocks), 1)
            block = file_blocks[0]
            self.assertIn("### FILE: notes.md\n`````\n", block)
            self.assertTrue(block.endswith("\nno trailing newline\n`````"))

    def test_redacts_inline_secrets(self) -> None:
        fake_sk = "sk-" + "test1234567890abcdef"
        fake_aiza = "AIza" + "SyDummyTestKeyValue123456789012345"
        fake_mongo = "mongodb+srv://user:pass1234@cluster.example.net/db"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "config.ts"
            src.write_text(
                f'const openaiKey = "{fake_sk}";\n'
                f'const googleKey = "{fake_aiza}";\n'
                f'const dbUri = "{fake_mongo}";\n'
                "const port = 3000;\n",
                encoding="utf-8",
            )

            _, file_blocks = pack_brain.collect_repo(
                root=root, targets=[], max_bytes=120_000, extra_excludes=set()
            )
            self.assertEqual(len(file_blocks), 1)
            packed = file_blocks[0]
            self.assertNotIn(fake_sk, packed)
            self.assertNotIn(fake_aiza, packed)
            self.assertNotIn(fake_mongo, packed)
            self.assertEqual(packed.count("[REDACTED_SECRET]"), 3)
            self.assertIn("const port = 3000;", packed)


if __name__ == "__main__":
    unittest.main()

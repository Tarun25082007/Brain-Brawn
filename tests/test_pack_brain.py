"""Unit tests for scripts/pack_brain.py."""

import io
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

            tree_lines, file_blocks, _ = pack_brain.collect_repo(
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

            tree_lines, file_blocks, _ = pack_brain.collect_repo(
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

            tree_lines, file_blocks, _ = pack_brain.collect_repo(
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

            tree_lines, file_blocks, _ = pack_brain.collect_repo(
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
            tree_lines, file_blocks, _ = pack_brain.collect_repo(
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

            _, file_blocks, _ = pack_brain.collect_repo(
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

            _, file_blocks, _ = pack_brain.collect_repo(
                root=root, targets=[], max_bytes=120_000, extra_excludes=set()
            )
            self.assertEqual(len(file_blocks), 1)
            packed = file_blocks[0]
            self.assertNotIn(fake_sk, packed)
            self.assertNotIn(fake_aiza, packed)
            self.assertNotIn(fake_mongo, packed)
            self.assertEqual(packed.count("[REDACTED_SECRET]"), 3)
            self.assertIn("const port = 3000;", packed)

    def test_redact_secrets_parity(self) -> None:
        gh_pat = "ghp_1234567890abcdefghijklmnopqrstuvwxyz"
        aws_secret = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
        openai_key = "sk-1234567890abcdefghijklmnopqrstuvwxyz"
        google_key = "AIzaSyA1234567890abcdefghijklmnopqrstuv"
        db_uri = "postgres://user:password@localhost:5432/dbname"

        sample = (
            f"GITHUB_TOKEN={gh_pat}\n"
            f"AWS_SECRET={aws_secret}\n"
            f"OPENAI_KEY={openai_key}\n"
            f"GOOGLE_KEY={google_key}\n"
            f"DATABASE_URL={db_uri}\n"
        )
        redacted = pack_brain.redact_secrets(sample)
        for secret in (gh_pat, aws_secret, openai_key, google_key, db_uri):
            self.assertNotIn(secret, redacted)
        self.assertEqual(redacted.count("[REDACTED_SECRET]"), 5)

    def test_collect_repo_reports_skipped_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "oversized.txt").write_text("x" * 2000, encoding="utf-8")
            (root / "binary.dat").write_bytes(b"\x80\x81\xfe\xff")
            (root / "normal.txt").write_text("hello world\n", encoding="utf-8")

            tree_lines, file_blocks, skipped = pack_brain.collect_repo(
                root=root,
                targets=[],
                max_bytes=500,
                extra_excludes=set(),
            )
            self.assertEqual(tree_lines, ["binary.dat", "normal.txt", "oversized.txt"])
            self.assertEqual(len(file_blocks), 1)
            self.assertIn("### FILE: normal.txt", file_blocks[0])
            self.assertIn(("oversized.txt", "exceeds_max_bytes"), skipped)
            self.assertIn(("binary.dat", "unreadable_or_binary"), skipped)

    def test_dry_run_skips_clipboard_and_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("print('ok')\n", encoding="utf-8")

            with patch("pathlib.Path.cwd", return_value=root), patch(
                "scripts.pack_brain.copy_to_clipboard"
            ) as mock_clipboard, patch(
                "scripts.pack_brain.write_fallback_file"
            ) as mock_fallback, patch(
                "sys.stdout", new_callable=io.StringIO
            ) as mock_stdout:
                rc = pack_brain.main(["--dry-run", "--goal", "demo"])

            self.assertEqual(rc, 0)
            mock_clipboard.assert_not_called()
            mock_fallback.assert_not_called()
            self.assertIn("[DRY-RUN]", mock_stdout.getvalue())

    def test_is_ignored_file_external_parent_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "repo"
            root.mkdir()
            external_build = base / "build"
            external_build.mkdir()
            external_file = external_build / "note.txt"
            external_file.write_text("content", encoding="utf-8")

            self.assertFalse(pack_brain.is_ignored_file(external_file, set(), root=root))

    def test_is_ignored_file_with_non_cwd_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            secrets_dir = root / "secrets"
            secrets_dir.mkdir()
            (secrets_dir / "api.txt").write_text("SECRET_VAL", encoding="utf-8")
            src_dir = root / "src"
            src_dir.mkdir()
            (src_dir / "app.py").write_text("ok", encoding="utf-8")

            tree_lines, file_blocks, _ = pack_brain.collect_repo(
                root=root, targets=[], max_bytes=120_000, extra_excludes=set()
            )
            self.assertEqual(tree_lines, ["src/app.py"])
            self.assertNotIn("SECRET_VAL", "\n".join(file_blocks))

    def test_skips_symlink_outside_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            outside_dir = Path(tmp) / "outside"
            root.mkdir()
            outside_dir.mkdir()

            (outside_dir / "secret.txt").write_text("OUTSIDE_SECRET", encoding="utf-8")
            (root / "app.py").write_text("ok", encoding="utf-8")

            try:
                (root / "leak.txt").symlink_to(outside_dir / "secret.txt")
            except OSError:
                self.skipTest("symlinks not permitted")

            tree_lines, file_blocks, skipped = pack_brain.collect_repo(
                root=root, targets=[], max_bytes=120_000, extra_excludes=set()
            )
            self.assertNotIn("leak.txt", tree_lines)
            self.assertIn(("leak.txt", "symlink_outside_root"), skipped)
            self.assertNotIn("OUTSIDE_SECRET", "\n".join(file_blocks))

    def test_missing_explicit_target_returns_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch("pathlib.Path.cwd", return_value=root), patch(
                "sys.stderr", new_callable=io.StringIO
            ) as mock_stderr:
                rc = pack_brain.main(["nonexistent.py"])
                self.assertEqual(rc, 1)
                self.assertIn("nonexistent.py", mock_stderr.getvalue())

    def test_powershell_clipboard_sets_utf8_encoding(self) -> None:
        with patch("sys.platform", "win32"), patch(
            "shutil.which",
            side_effect=lambda x: None if x == "clip" else "powershell.exe",
        ), patch("subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess(args=[], returncode=0)
            ok, method = pack_brain.copy_to_clipboard("hello \u2713")
            self.assertTrue(ok)
            self.assertEqual(method, "powershell")
            call_args = mock_run.call_args
            cmd = call_args[0][0]
            self.assertIn("[Console]::InputEncoding = [System.Text.Encoding]::UTF8", cmd[-1])
            self.assertEqual(call_args[1].get("input"), "hello \u2713".encode("utf-8"))

    def test_rejects_non_positive_limits(self) -> None:
        with patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit):
                pack_brain.parse_args(["--max-bytes", "0"])
            with self.assertRaises(SystemExit):
                pack_brain.parse_args(["--max-tokens", "-5"])

    def test_goal_placed_before_source_files(self) -> None:
        prompt = pack_brain.build_prompt(
            tree_lines=["src/a.py"],
            file_blocks=["### FILE: src/a.py\n```\nprint('hi')\n```"],
            scope_label="src/a.py",
            goal="Implement feature X",
        )
        self.assertIn("## CONTEXT PULL PROTOCOL", prompt)
        self.assertLess(prompt.index("## FULL REPO TREE"), prompt.index("## MY GOAL"))
        self.assertLess(prompt.index("## MY GOAL"), prompt.index("## SOURCE FILES"))

    def test_build_output_path_namespacing_and_brain_packs_dir(self) -> None:
        from datetime import datetime

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo_root = base / "My_Repo"
            repo_root.mkdir()
            fixed_now = datetime(2026, 11, 29, 14, 30, 5)
            out = pack_brain.build_output_path(
                repo_root=repo_root,
                tag="Auth Fix!",
                now=fixed_now,
                base_dir=base,
            )
            self.assertEqual(out.parent, base / "brain-packs")
            self.assertEqual(out.name, "brain-my-repo-auth-fix-20261129-143005.txt")

    def test_files_flag_merges_with_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text("a = 1\n", encoding="utf-8")
            (root / "b.py").write_text("b = 2\n", encoding="utf-8")
            (root / "c.py").write_text("c = 3\n", encoding="utf-8")
            with patch("pathlib.Path.cwd", return_value=root), patch(
                "sys.stdout", new_callable=io.StringIO
            ) as mock_stdout:
                rc = pack_brain.main(["--dry-run", "a.py", "--files", "b.py", "c.py"])
            self.assertEqual(rc, 0)
            self.assertIn("Packed 3 files", mock_stdout.getvalue())

    def test_collect_git_diff_redacts_and_truncates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            long_diff = "api_key = 'sk-1234567890abcdef1234'\n" + ("x" * 13_000)
            with patch("subprocess.run") as mock_run:
                mock_run.return_value = subprocess.CompletedProcess(
                    args=["git", "diff", "HEAD"], returncode=0, stdout=long_diff, stderr=""
                )
                diff = pack_brain.collect_git_diff(root, max_chars=12_000, redact=True)
            self.assertIsNotNone(diff)
            assert diff is not None
            self.assertNotIn("sk-1234567890abcdef1234", diff)
            self.assertIn("[REDACTED_SECRET]", diff)
            self.assertIn("[TRUNCATED: exceeded 12000 chars]", diff)

            with patch("subprocess.run", side_effect=OSError("git not found")), patch(
                "sys.stderr", new_callable=io.StringIO
            ):
                self.assertIsNone(pack_brain.collect_git_diff(root))

    def test_run_tests_capture_tails_redacts_and_handles_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lines = [f"line {i}" for i in range(150)]
            lines.append("token_line: sk-abcdefghijklmnop1234")
            with patch("subprocess.run") as mock_run:
                mock_run.return_value = subprocess.CompletedProcess(
                    args=[], returncode=1, stdout="\n".join(lines), stderr=""
                )
                rc, out = pack_brain.run_tests_capture(root, tail_lines=120, redact=True)
            self.assertEqual(rc, 1)
            self.assertEqual(len(out.splitlines()), 120)
            self.assertNotIn("sk-abcdefghijklmnop1234", out)
            self.assertIn("[REDACTED_SECRET]", out)

            with patch(
                "subprocess.run",
                side_effect=subprocess.TimeoutExpired(cmd="pytest", timeout=60, output=b"partial"),
            ):
                rc_to, out_to = pack_brain.run_tests_capture(root, test_cmd="pytest", timeout=60)
            self.assertEqual(rc_to, 124)
            self.assertIn("[TIMEOUT: test command exceeded 60s]", out_to)

    def test_apply_pack_budget_emits_omitted_manifest(self) -> None:
        blocks = [
            "### FILE: a.py\n```\n" + ("a" * 200) + "\n```",
            "### FILE: b.py\n```\n" + ("b" * 200) + "\n```",
        ]
        included, omitted = pack_brain.apply_pack_budget("PREFIX\n", blocks, "\nSUFFIX", max_pack_bytes=260)
        self.assertEqual(len(included), 1)
        self.assertEqual(len(omitted), 1)
        self.assertEqual(omitted[0][0], "b.py")

    def test_split_pack_respects_file_boundaries_and_max_parts(self) -> None:
        blocks = [
            f"### FILE: f{i}.py\n```\n" + ("x" * 120) + "\n```"
            for i in range(5)
        ]
        parts, overflow = pack_brain.split_pack(
            repo_name="demo",
            prefix="PREFIX\n",
            file_blocks=blocks,
            suffix="\nSUFFIX",
            part_max_bytes=250,
            max_parts=2,
        )
        self.assertLessEqual(len(parts), 2)
        self.assertTrue(parts[0].startswith("Part 1/"))
        self.assertGreater(len(overflow), 0)
        self.assertIn("## OMITTED FILES (Budget Reached)", parts[-1])

    def test_ignores_minified_sourcemap_and_generated_packs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.min.js").write_text("minified", encoding="utf-8")
            (root / "app.min.css").write_text("minified", encoding="utf-8")
            (root / "app.js.map").write_text("map", encoding="utf-8")
            (root / "brain-demo-20261129-120000.txt").write_text("pack", encoding="utf-8")
            packs = root / "brain-packs"
            packs.mkdir()
            (packs / "old.txt").write_text("old", encoding="utf-8")
            (root / "main.py").write_text("ok", encoding="utf-8")

            tree_lines, _, _ = pack_brain.collect_repo(
                root=root, targets=[], max_bytes=120_000, extra_excludes=set()
            )
            self.assertEqual(tree_lines, ["main.py"])

    def test_target_presets_and_clipboard_chars_threshold(self) -> None:
        self.assertEqual(pack_brain.TARGET_LIMITS["neon"], 220_000)
        self.assertEqual(pack_brain.TARGET_LIMITS["antigravity"], 900_000)
        self.assertEqual(pack_brain.TARGET_LIMITS["aistudio"], 1_500_000)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "big.py").write_text("x = '" + ("a" * 500) + "'\n", encoding="utf-8")
            out_file = root / "out.txt"
            with patch("pathlib.Path.cwd", return_value=root), patch.object(
                pack_brain, "copy_to_clipboard"
            ) as mock_clip, patch("sys.stdout", new_callable=io.StringIO):
                rc = pack_brain.main(["--clipboard-chars", "100", "--out", str(out_file)])
            self.assertEqual(rc, 0)
            mock_clip.assert_not_called()
            self.assertTrue(out_file.exists())


if __name__ == "__main__":
    unittest.main()

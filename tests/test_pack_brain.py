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
from tests._helpers import HermeticEnv


class TestPackBrain(HermeticEnv):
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
            ) as mock_clip, patch("sys.stdout", new_callable=io.StringIO):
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
        fake_mongo = "mongodb+srv://user:" + "pass1234@cluster.example.net/db"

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
        gh_pat = "ghp_" + "1234567890abcdefghijklmnopqrstuvwxyz"
        aws_val = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
        openai_key = "sk-" + "1234567890abcdefghijklmnopqrstuvwxyz"
        google_key = "AIza" + "SyA1234567890abcdefghijklmnopqrstuv"
        db_uri = "postgres://user:" + "password@localhost:5432/dbname"

        sample = (
            f"GITHUB_TOKEN={gh_pat}\n"
            + "AWS_" + f"SECRET={aws_val}\n"
            f"OPENAI_KEY={openai_key}\n"
            f"GOOGLE_KEY={google_key}\n"
            f"DATABASE_URL={db_uri}\n"
        )
        redacted = pack_brain.redact_secrets(sample)
        for secret in (gh_pat, aws_val, openai_key, google_key, db_uri):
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
            fake_key = "sk-" + "1234567890abcdef1234"
            long_diff = "api_" + f"key = '{fake_key}'\n" + ("x" * 13_000)
            with patch("subprocess.run") as mock_run:
                mock_run.return_value = subprocess.CompletedProcess(
                    args=["git", "diff", "HEAD"], returncode=0, stdout=long_diff, stderr=""
                )
                diff = pack_brain.collect_git_diff(root, max_chars=12_000, redact=True)
            self.assertIsNotNone(diff)
            assert diff is not None
            self.assertNotIn(fake_key, diff)
            self.assertIn("[REDACTED_SECRET]", diff)
            self.assertIn("[TRUNCATED: exceeded 12000 chars]", diff)

            with patch("subprocess.run", side_effect=OSError("git not found")), patch(
                "sys.stderr", new_callable=io.StringIO
            ):
                self.assertIsNone(pack_brain.collect_git_diff(root))

    def test_run_tests_capture_tails_redacts_and_handles_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_tok = "sk-" + "abcdefghijklmnop1234"
            lines = [f"line {i}" for i in range(150)]
            lines.append(f"token_line: {fake_tok}")
            with patch("subprocess.run") as mock_run:
                mock_run.return_value = subprocess.CompletedProcess(
                    args=[], returncode=1, stdout="\n".join(lines), stderr=""
                )
                rc, out = pack_brain.run_tests_capture(root, tail_lines=120, redact=True)
            self.assertEqual(rc, 1)
            self.assertEqual(len(out.splitlines()), 120)
            self.assertNotIn(fake_tok, out)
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
        included, omitted = pack_brain.apply_pack_budget("PREFIX\n", blocks, "\nSUFFIX", max_pack_bytes=300)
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

    def test_redact_unclosed_pem_header(self) -> None:
        fake_key = "-----BEGIN RSA PRIVATE " + "KEY-----\nMIIEowIBAAKCAQEA"
        redacted = pack_brain.redact_secrets(fake_key)
        self.assertNotIn("MIIEowIBAAKCAQEA", redacted)
        self.assertIn("[REDACTED_SECRET]", redacted)

    def test_apply_pack_budget_packs_smaller_files_after_oversized(self) -> None:
        b1 = "### FILE: a.py\n```python\nprint(1)\n```"
        b2 = "### FILE: huge.py\n```python\n" + ("x" * 2000) + "\n```"
        b3 = "### FILE: c.py\n```python\nprint(3)\n```"
        prefix, suffix = pack_brain._build_prompt_parts(
            tree_lines=["a.py", "huge.py", "c.py"],
            scope_label="FULL REPO",
            goal="test",
        )
        max_pack_bytes = len(prefix.encode("utf-8")) + len(suffix.encode("utf-8")) + len(b1.encode("utf-8")) + len(b3.encode("utf-8")) + 128
        included, omitted = pack_brain.apply_pack_budget(prefix, [b1, b2, b3], suffix, max_pack_bytes)
        self.assertEqual(included, [b1, b3])
        self.assertEqual([path for path, _ in omitted], ["huge.py"])
        assembled = pack_brain.build_prompt(
            tree_lines=["a.py", "huge.py", "c.py"],
            file_blocks=included,
            scope_label="FULL REPO",
            goal="test",
            omitted=omitted,
        )
        self.assertLessEqual(len(assembled.encode("utf-8")), max_pack_bytes)

    def test_split_pack_accounts_for_suffix_bytes(self) -> None:
        b1 = "### FILE: a.py\n```python\n" + ("a" * 80) + "\n```"
        b2 = "### FILE: b.py\n```python\n" + ("b" * 80) + "\n```"
        prefix = "PREFIX\n"
        suffix = "\n\n## GIT DIFF\n" + ("d" * 150) + "\n"
        part_max_bytes = 64 + len(prefix.encode("utf-8")) + len(b1.encode("utf-8")) + 2 + len(b2.encode("utf-8")) + 20
        parts, overflow = pack_brain.split_pack(
            repo_name="repo",
            prefix=prefix,
            file_blocks=[b1, b2],
            suffix=suffix,
            part_max_bytes=part_max_bytes,
            max_parts=5,
        )
        self.assertEqual(overflow, [])
        self.assertGreaterEqual(len(parts), 2)
        for p in parts:
            self.assertLessEqual(len(p.encode("utf-8")), part_max_bytes)

    def test_run_tests_capture_invalid_shlex_quotes(self) -> None:
        rc, out = pack_brain.run_tests_capture(Path("."), test_cmd='python -c "unterminated')
        self.assertEqual(rc, 1)
        self.assertIn("[ERROR: invalid --test-cmd syntax:", out)

    def test_target_outside_root_returns_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            root = parent / "repo"
            root.mkdir()
            (parent / "outside.py").write_text("print('outside')\n", encoding="utf-8")
            with patch("pathlib.Path.cwd", return_value=root), patch(
                "sys.stderr", new_callable=io.StringIO
            ) as mock_stderr:
                rc = pack_brain.main(["../outside.py"])
            self.assertEqual(rc, 1)
            self.assertIn("outside repo root", mock_stderr.getvalue())

    def test_diff_excludes_secret_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch("subprocess.run") as mock_run:
                mock_run.return_value = subprocess.CompletedProcess(
                    args=["git", "diff", "HEAD"], returncode=0, stdout="", stderr=""
                )
                pack_brain.collect_git_diff(root, pathspecs=["src/app.py"])
            cmd = mock_run.call_args[0][0]
            self.assertIn("--", cmd)
            self.assertIn("src/app.py", cmd)
            self.assertTrue(any(p.startswith(":(exclude,glob)") and ".env*" in p for p in cmd))
            self.assertTrue(any(p.startswith(":(exclude,glob)") and "*.pem" in p for p in cmd))

    def test_tail_redaction_covers_cut_pem(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pem_header = "-----BEGIN RSA PRIVATE " + "KEY-----"
            lines = [pem_header, "MIIEowIBAAKCAQEAsecretbody12345"]
            lines.extend(f"ok line {i}" for i in range(130))
            with patch("subprocess.run") as mock_run:
                mock_run.return_value = subprocess.CompletedProcess(
                    args=[], returncode=0, stdout="\n".join(lines), stderr=""
                )
                rc, out = pack_brain.run_tests_capture(root, tail_lines=120, redact=True)
            self.assertEqual(rc, 0)
            self.assertNotIn("MIIEowIBAAKCAQEAsecretbody12345", out)

    def test_withheld_listed_in_tree_without_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("print('hi')\n", encoding="utf-8")
            (root / "secret_scanner.py").write_text("SECRET_BODY = 'abc'\n", encoding="utf-8")
            (root / "cert.pem").write_text("PEM_BODY\n", encoding="utf-8")
            res = pack_brain.collect_repo_ex(
                root=root, targets=[], max_bytes=120_000, extra_excludes=set()
            )
            self.assertIn("app.py", res.tree_lines)
            self.assertIn("secret_scanner.py (withheld: secret_glob)", res.tree_lines)
            self.assertIn("cert.pem (withheld: secret_ext)", res.tree_lines)
            joined = "\n".join(res.file_blocks)
            self.assertNotIn("SECRET_BODY", joined)
            self.assertNotIn("PEM_BODY", joined)

    def test_blocked_explicit_target_warns_and_exits_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            secret_dir = root / "secrets"
            secret_dir.mkdir()
            (secret_dir / "token.txt").write_text("TOP_SECRET", encoding="utf-8")
            with patch("pathlib.Path.cwd", return_value=root), patch(
                "sys.stderr", new_callable=io.StringIO
            ) as mock_stderr:
                rc = pack_brain.main(["secrets/token.txt"])
            self.assertEqual(rc, 1)
            self.assertIn("Warning:", mock_stderr.getvalue())

    def test_dry_run_runs_no_subprocess(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("print(1)\n", encoding="utf-8")
            with patch("pathlib.Path.cwd", return_value=root), patch(
                "pack_brain.collect_git_diff" if False else "scripts.pack_brain.collect_git_diff"
            ) as mock_diff, patch(
                "scripts.pack_brain.run_tests_capture"
            ) as mock_test, patch(
                "scripts.pack_brain.list_git_candidates", return_value=None
            ), patch("sys.stdout", new_callable=io.StringIO):
                rc = pack_brain.main(["--dry-run", "--diff", "--test"])
            self.assertEqual(rc, 0)
            mock_diff.assert_not_called()
            mock_test.assert_not_called()

    def test_budget_reserves_omitted_manifest(self) -> None:
        b1 = "### FILE: a.py\n```\n" + ("a" * 80) + "\n```"
        b2 = "### FILE: b.py\n```\n" + ("b" * 200) + "\n```"
        prefix, suffix = pack_brain._build_prompt_parts(
            tree_lines=["a.py", "b.py"],
            scope_label="FULL REPO",
            goal="budget",
        )
        max_pack_bytes = len(prefix.encode("utf-8")) + len(suffix.encode("utf-8")) + len(b1.encode("utf-8")) + 10
        included, omitted = pack_brain.apply_pack_budget(prefix, [b1, b2], suffix, max_pack_bytes)
        assembled = pack_brain.build_prompt(
            tree_lines=["a.py", "b.py"],
            file_blocks=included,
            scope_label="FULL REPO",
            goal="budget",
            omitted=omitted,
        )
        self.assertLessEqual(len(assembled.encode("utf-8")), max_pack_bytes)

    def test_split_reserves_suffix_on_last_part(self) -> None:
        b1 = "### FILE: a.py\n```\n" + ("a" * 60) + "\n```"
        b2 = "### FILE: b.py\n```\n" + ("b" * 60) + "\n```"
        prefix = "PREFIX\n"
        suffix = "\n\n## GIT DIFF\n" + ("d" * 120) + "\n"
        part_max_bytes = 64 + len(prefix.encode("utf-8")) + len(b1.encode("utf-8")) + len(b2.encode("utf-8")) + 10
        parts, _ = pack_brain.split_pack(
            repo_name="demo",
            prefix=prefix,
            file_blocks=[b1, b2],
            suffix=suffix,
            part_max_bytes=part_max_bytes,
            max_parts=5,
        )
        self.assertGreaterEqual(len(parts), 2)
        self.assertLessEqual(len(parts[-1].encode("utf-8")), part_max_bytes)

    def test_tree_cap_notice(self) -> None:
        lines = [f"file_{i}.py" for i in range(2005)]
        capped = pack_brain.cap_tree(lines, max_lines=2000)
        self.assertEqual(len(capped), 2001)
        self.assertIn("5 more files truncated", capped[-1])

    def test_symlink_loop_does_not_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ok.py").write_text("print(1)\n", encoding="utf-8")
            loop_path = root / "loop.py"
            with patch.object(Path, "resolve", autospec=True) as mock_resolve:
                def _side_effect(self_path: Path) -> Path:
                    if self_path == loop_path:
                        raise RuntimeError("Symlink loop")
                    return Path(str(self_path))
                mock_resolve.side_effect = _side_effect
                res = pack_brain.collect_repo_ex(
                    root=root,
                    targets=[],
                    max_bytes=120_000,
                    extra_excludes=set(),
                    candidates=[root / "ok.py", loop_path],
                )
            self.assertIn("ok.py", res.tree_lines)
            self.assertIn(("loop.py", "unreadable_or_binary"), res.skipped)

    def test_pull_command_is_portable(self) -> None:
        cmd = pack_brain.build_pull_command()
        self.assertEqual(
            cmd,
            'python scripts/pack_brain.py --files <paths> [--diff] [--test] --goal "<short goal>"',
        )

    def test_pack_dir_env_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            custom_dir = Path(tmp) / "custom-packs"
            with patch.dict("os.environ", {"BRAIN_PACK_DIR": str(custom_dir)}):
                out = pack_brain.build_output_path(repo_root=Path(tmp) / "myrepo")
            self.assertEqual(out.parent, custom_dir)

    def test_tree_only_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("SECRET_OR_BODY = 'hello_world'\n", encoding="utf-8")
            out_file = root / "tree.txt"
            with patch("pathlib.Path.cwd", return_value=root), patch(
                "scripts.pack_brain.list_git_candidates", return_value=None
            ), patch("sys.stdout", new_callable=io.StringIO):
                rc = pack_brain.main(
                    ["--tree-only", "--goal", "find auth bug", "--no-clipboard", "--out", str(out_file)]
                )
            self.assertEqual(rc, 0)
            content = out_file.read_text(encoding="utf-8")
            self.assertIn("## FULL REPO TREE", content)
            self.assertIn("src/app.py", content)
            self.assertIn("## MY GOAL\nfind auth bug", content)
            self.assertIn("(omitted: --tree-only mode — request exact files via Context Pull Protocol)", content)
            self.assertNotIn("### FILE: src/app.py", content)
            self.assertNotIn("SECRET_OR_BODY", content)

    def test_include_mode_keeps_full_tree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "frontend").mkdir()
            (root / "backend").mkdir()
            (root / "frontend" / "index.tsx").write_text("export const App = () => 1;\n", encoding="utf-8")
            (root / "backend" / "server.py").write_text("BACKEND_BODY = 42\n", encoding="utf-8")
            out_file = root / "inc.txt"
            with patch("pathlib.Path.cwd", return_value=root), patch(
                "scripts.pack_brain.list_git_candidates", return_value=None
            ), patch("sys.stdout", new_callable=io.StringIO):
                rc = pack_brain.main(
                    ["--include", "frontend", "--goal", "review frontend", "--no-clipboard", "--out", str(out_file)]
                )
            self.assertEqual(rc, 0)
            content = out_file.read_text(encoding="utf-8")
            self.assertIn("frontend/index.tsx", content)
            self.assertIn("backend/server.py", content)
            self.assertIn("### FILE: frontend/index.tsx", content)
            self.assertNotIn("### FILE: backend/server.py", content)
            self.assertNotIn("BACKEND_BODY", content)
            self.assertIn("## OMITTED FILES (Outside --include scope)", content)

    def test_full_mode_writes_txt_above_clipboard_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Create 8 files of 35 KB each (~280 KB = ~70,000 tokens > 65,000 cap, < 150,000 hard ceiling)
            for i in range(8):
                (root / f"mod_{i}.py").write_text(f"# file {i}\n" + ("x" * 35_000) + "\n", encoding="utf-8")
            out_file = root / "full-pack.txt"
            copied: list[str] = []

            def _fake_clip(text: str) -> tuple[bool, str]:
                copied.append(text)
                return True, "mock"

            with patch("pathlib.Path.cwd", return_value=root), patch(
                "scripts.pack_brain.list_git_candidates", return_value=None
            ), patch(
                "scripts.pack_brain.copy_to_clipboard", side_effect=_fake_clip
            ), patch("sys.stdout", new_callable=io.StringIO):
                rc = pack_brain.main(["--full", "--goal", "full audit", "--out", str(out_file)])
            self.assertEqual(rc, 0)
            self.assertTrue(out_file.exists())
            full_text = out_file.read_text(encoding="utf-8")
            self.assertGreater(len(full_text) // 4, 65_000)
            for i in range(8):
                self.assertIn(f"### FILE: mod_{i}.py", full_text)
            self.assertEqual(len(copied), 1)
            self.assertIn(str(out_file), copied[0])
            self.assertLess(len(copied[0]), 1000)

    def test_redacts_unquoted_compose_default_secret(self) -> None:
        sample = "DB_ENCRYPTION_KEY=${DB_ENCRYPTION_KEY:-SecretValue123456}\n"
        redacted = pack_brain.redact_secrets(sample)
        self.assertNotIn("SecretValue123456", redacted)
        self.assertIn("[REDACTED_SECRET]", redacted)

    def test_redacts_unquoted_config_secret_assignments(self) -> None:
        yml = "jwt_secret: MySuperSecretKey12345\n"
        props = "db.password=AnotherLongSecret99\n"
        toml = "api_token = SuperLongTokenValue123\n"
        for fname, text, secret in (
            ("docker-compose.yml", yml, "MySuperSecretKey12345"),
            ("application.properties", props, "AnotherLongSecret99"),
            ("config.toml", toml, "SuperLongTokenValue123"),
        ):
            redacted = pack_brain.redact_secrets(text, filename=fname)
            self.assertNotIn(secret, redacted)
            self.assertIn("[REDACTED_SECRET]", redacted)

    def test_oversized_file_annotated_in_tree_and_omitted_section(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ok.py").write_text("print(1)\n", encoding="utf-8")
            (root / "huge.py").write_text("x" * (105 * 1024), encoding="utf-8")
            out_file = root / "pack.txt"
            with patch("pathlib.Path.cwd", return_value=root), patch(
                "scripts.pack_brain.list_git_candidates", return_value=None
            ), patch("sys.stdout", new_callable=io.StringIO):
                rc = pack_brain.main(["--no-clipboard", "--out", str(out_file)])
            self.assertEqual(rc, 0)
            content = out_file.read_text(encoding="utf-8")
            self.assertIn("huge.py (skipped: >50KB)", content)
            self.assertIn("[SKIPPED: huge.py (105KB) — exceeds 50KB cap]", content)
            self.assertIn("## OMITTED FILES (Skipped)", content)
            self.assertIn("`huge.py`", content)

    def test_ignores_dev_dist_nuxt_out_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for d, fname in (("dev-dist", "workbox-123.js"), (".nuxt", "app.js"), ("out", "index.html")):
                (root / d).mkdir()
                (root / d / fname).write_text("generated", encoding="utf-8")
            (root / "app.py").write_text("ok = True\n", encoding="utf-8")
            res = pack_brain.collect_repo_ex(
                root=root, targets=[], max_bytes=102_400, extra_excludes=set(), candidates=None
            )
            self.assertEqual(res.tree_lines, ["app.py"])

    def test_single_pass_brain_header(self) -> None:
        prompt = pack_brain.build_prompt(
            tree_lines=["a.py"],
            file_blocks=[],
            scope_label="TREE ONLY",
            goal="test",
            tree_only=True,
        )
        self.assertIn(
            "Output the complete Execution Blueprint in ONE response. Never split into Part 1 / Part 2 or ask the user to reply 'continue'.",
            prompt,
        )

    def test_skills_never_discovered_or_injected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            fake_home = base / "home"
            (repo / ".agents" / "skills" / "db-migrate").mkdir(parents=True)
            (fake_home / ".gemini" / "config" / "skills" / "frontend-design").mkdir(parents=True)

            (repo / ".agents" / "skills" / "db-migrate" / "SKILL.md").write_text(
                '---\nname: db-migrate\ndescription: "Workspace migration helper"\n---\n# body\n',
                encoding="utf-8",
            )
            (fake_home / ".gemini" / "config" / "skills" / "frontend-design" / "SKILL.md").write_text(
                "---\nname: frontend-design\ndescription: Distinctive UI design\n---\n",
                encoding="utf-8",
            )
            (repo / "app.py").write_text("print(1)\n", encoding="utf-8")
            out_file = repo / "pack.txt"

            with patch("pathlib.Path.home", return_value=fake_home), patch(
                "pathlib.Path.cwd", return_value=repo
            ), patch(
                "scripts.pack_brain.list_git_candidates", return_value=None
            ), patch("sys.stdout", new_callable=io.StringIO):
                rc = pack_brain.main(["--no-clipboard", "--out", str(out_file)])

            self.assertEqual(rc, 0)
            content = out_file.read_text(encoding="utf-8")
            self.assertNotIn("## INSTALLED ANTIGRAVITY SKILLS", content)
            self.assertNotIn("[HYDROGEN | SKILL:", content)
            self.assertNotIn("- `db-migrate`", content)
            self.assertNotIn("- `frontend-design`", content)
            self.assertIn("Strict No-Skills Policy", content)

    def test_no_skills_flag_accepted_as_noop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            (repo / ".agents" / "skills" / "db-migrate").mkdir(parents=True)
            (repo / ".agents" / "skills" / "db-migrate" / "SKILL.md").write_text(
                "---\nname: db-migrate\ndescription: Workspace migration helper\n---\n",
                encoding="utf-8",
            )
            (repo / "app.py").write_text("print(1)\n", encoding="utf-8")
            out_file = repo / "pack.txt"

            with patch("pathlib.Path.cwd", return_value=repo), patch(
                "scripts.pack_brain.list_git_candidates", return_value=None
            ), patch("sys.stdout", new_callable=io.StringIO):
                rc = pack_brain.main(["--no-skills", "--no-clipboard", "--out", str(out_file)])

            self.assertEqual(rc, 0)
            content = out_file.read_text(encoding="utf-8")
            self.assertNotIn("## INSTALLED ANTIGRAVITY SKILLS", content)
            self.assertNotIn("- `db-migrate`", content)

    def test_brain_prompt_docs_only_worker_and_no_skills(self) -> None:
        prompt = pack_brain.build_prompt(
            tree_lines=["app.py"],
            file_blocks=["### FILE: app.py\n```python\nprint(1)\n```"],
            scope_label="app.py",
            goal="review architecture",
        )
        self.assertIn("[CORE]` / `[HYDROGEN]", prompt)
        self.assertIn("ALL code changes", prompt)
        self.assertIn("unit tests", prompt)
        self.assertIn("[WORKER-FAST]`", prompt)
        self.assertIn("ONLY non-code documentation", prompt)
        self.assertIn("Strict No-Skills Policy", prompt)
        self.assertNotIn("[WORKER-CODE]", prompt)
        self.assertNotIn("worker-code", prompt)
        self.assertNotIn("[HYDROGEN | SKILL:", prompt)

    def test_explicit_file_target_allows_over_50kb_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            big_file = root / "large_module.py"
            big_file.write_text("# line\n" + ("x" * (60 * 1024)), encoding="utf-8")
            out_file = root / "pack.txt"

            with patch("pathlib.Path.cwd", return_value=root), patch(
                "scripts.pack_brain.list_git_candidates", return_value=None
            ), patch("sys.stdout", new_callable=io.StringIO):
                rc = pack_brain.main(
                    ["--files", "large_module.py", "--no-clipboard", "--out", str(out_file)]
                )
            self.assertEqual(rc, 0)
            content = out_file.read_text(encoding="utf-8")
            self.assertIn("### FILE: large_module.py", content)

            stderr_buf = io.StringIO()
            with patch("pathlib.Path.cwd", return_value=root), patch(
                "scripts.pack_brain.list_git_candidates", return_value=None
            ), patch("sys.stderr", stderr_buf):
                rc_small = pack_brain.main(
                    ["--files", "large_module.py", "--max-bytes", "1000"]
                )
            self.assertEqual(rc_small, 1)
            self.assertIn("--max-bytes", stderr_buf.getvalue())

    def test_exclude_directory_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src" / "generated").mkdir(parents=True)
            (root / "src" / "generated" / "client.py").write_text("GEN = 1\n", encoding="utf-8")
            (root / "src" / "app.py").write_text("APP = 1\n", encoding="utf-8")

            res = pack_brain.collect_repo_ex(
                root=root,
                targets=[],
                max_bytes=50 * 1024,
                extra_excludes={"src/generated"},
                candidates=None,
            )
            self.assertIn("src/app.py", res.tree_lines)
            self.assertNotIn("src/generated/client.py", res.tree_lines)
            self.assertNotIn("GEN = 1", "\n".join(res.file_blocks))

    def test_deleted_git_candidate_not_marked_unreadable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "kept.py").write_text("OK = True\n", encoding="utf-8")
            deleted_path = root / "deleted.py"

            res = pack_brain.collect_repo_ex(
                root=root,
                targets=[],
                max_bytes=50 * 1024,
                extra_excludes=set(),
                candidates=[root / "kept.py", deleted_path],
            )
            self.assertEqual(res.tree_lines, ["kept.py"])
            self.assertEqual(res.skipped, [])

    def test_budget_accounts_for_token_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(4):
                (root / f"mod_{i}.py").write_text(f"# mod {i}\n" + ("a" * 1200) + "\n", encoding="utf-8")
            out_file = root / "pack.txt"
            max_tokens = 1000
            with patch("pathlib.Path.cwd", return_value=root), patch(
                "scripts.pack_brain.list_git_candidates", return_value=None
            ), patch("sys.stdout", new_callable=io.StringIO):
                rc = pack_brain.main(
                    ["--max-tokens", str(max_tokens), "--no-clipboard", "--out", str(out_file)]
                )
            self.assertEqual(rc, 0)
            content = out_file.read_text(encoding="utf-8")
            self.assertTrue(content.startswith("=== PACK MANIFEST ==="))
            self.assertLessEqual(len(content.encode("utf-8")), max_tokens * 4)

    def test_symlink_loop_explicit_target_returns_error_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            loop_path = root / "loop.py"
            orig_resolve = Path.resolve

            def _side_effect(self_path: Path) -> Path:
                if self_path == loop_path:
                    raise RuntimeError("Symlink loop")
                return orig_resolve(self_path)

            stderr_buf = io.StringIO()
            with patch("pathlib.Path.cwd", return_value=root), patch.object(
                Path, "resolve", autospec=True, side_effect=_side_effect
            ), patch("sys.stderr", stderr_buf):
                rc = pack_brain.main(["loop.py"])
            self.assertEqual(rc, 1)
            self.assertIn("Warning:", stderr_buf.getvalue())

    def test_full_mode_aborts_above_150k_and_prints_top_10(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Create 16 files of 40 KB each (~640 KB = ~160,000 tokens > 150,000 ceiling)
            for i in range(16):
                size = 40_000 + i * 200
                (root / f"mod_{i:02d}.py").write_text(
                    f"# mod {i}\n" + ("x" * size) + "\n", encoding="utf-8"
                )
            out_file = root / "full-pack.txt"
            stderr_buf = io.StringIO()
            with patch("pathlib.Path.cwd", return_value=root), patch(
                "scripts.pack_brain.list_git_candidates", return_value=None
            ), patch("sys.stdout", new_callable=io.StringIO), patch("sys.stderr", stderr_buf):
                rc = pack_brain.main(["--full", "--no-skills", "--out", str(out_file)])
            self.assertEqual(rc, 1)
            self.assertFalse(out_file.exists())
            err = stderr_buf.getvalue()
            self.assertIn("150,000-token hard ceiling", err)
            self.assertIn("Top 10 largest files", err)
            # Heaviest files mod_15..mod_06 should be listed, mod_00 should not
            self.assertIn("mod_15.py", err)
            self.assertIn("mod_06.py", err)
            self.assertNotIn("mod_00.py", err)

    def test_aggressive_default_exclusions_data_json_tests_docs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
            (root / "src" / "app.test.ts").write_text("test('x', () => {})\n", encoding="utf-8")
            (root / "src" / "app.spec.js").write_text("it('y', () => {})\n", encoding="utf-8")
            (root / "__tests__").mkdir()
            (root / "__tests__" / "unit.py").write_text("assert True\n", encoding="utf-8")
            (root / "docs").mkdir()
            (root / "docs" / "guide.md").write_text("# Guide\n", encoding="utf-8")
            (root / "data.csv").write_text("a,b\n1,2\n", encoding="utf-8")
            (root / "dump.sql").write_text("INSERT INTO x VALUES (1);\n", encoding="utf-8")
            (root / "nb.ipynb").write_text("{}\n", encoding="utf-8")
            (root / "icon.svg").write_text("<svg/>\n", encoding="utf-8")
            (root / "package.json").write_text('{"name": "ok"}\n', encoding="utf-8")
            (root / "fixtures.json").write_text('{"x": "' + ("a" * 25_000) + '"}\n', encoding="utf-8")

            res_default = pack_brain.collect_repo_ex(
                root=root, targets=[], max_bytes=50 * 1024, extra_excludes=set(), candidates=None
            )
            tree_str = "\n".join(res_default.tree_lines)
            blocks_str = "\n".join(res_default.file_blocks)
            self.assertIn("src/app.py", tree_str)
            self.assertIn("package.json", blocks_str)
            for excluded in (
                "app.test.ts",
                "app.spec.js",
                "unit.py",
                "guide.md",
                "data.csv",
                "dump.sql",
                "nb.ipynb",
                "icon.svg",
            ):
                self.assertNotIn(excluded, tree_str)
                self.assertNotIn(excluded, blocks_str)
            self.assertNotIn("### FILE: fixtures.json", blocks_str)
            self.assertIn(("fixtures.json", "json_over_20kb"), res_default.skipped)

            res_with_tests = pack_brain.collect_repo_ex(
                root=root,
                targets=[],
                max_bytes=50 * 1024,
                extra_excludes=set(),
                candidates=None,
                with_tests=True,
            )
            blocks_with_tests = "\n".join(res_with_tests.file_blocks)
            self.assertIn("### FILE: src/app.test.ts", blocks_with_tests)
            self.assertIn("### FILE: src/app.spec.js", blocks_with_tests)
            self.assertIn("### FILE: __tests__/unit.py", blocks_with_tests)
            self.assertIn("### FILE: docs/guide.md", blocks_with_tests)

    def test_top_of_file_token_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(6):
                (root / f"f{i}.py").write_text("x" * ((i + 1) * 500), encoding="utf-8")
            out_file = root / "pack.txt"
            with patch("pathlib.Path.cwd", return_value=root), patch(
                "scripts.pack_brain.list_git_candidates", return_value=None
            ), patch("sys.stdout", new_callable=io.StringIO):
                rc = pack_brain.main(["--no-skills", "--no-clipboard", "--out", str(out_file)])
            self.assertEqual(rc, 0)
            lines = out_file.read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines[0], "=== PACK MANIFEST ===")
            self.assertIn("Estimated tokens: ~", lines[1])
            self.assertIn("Included files: 6", lines[1])
            self.assertEqual(lines[2], "Top 5 heaviest included files:")
            top5_text = lines[3] + "\n" + lines[4]
            for i in range(1, 6):
                self.assertIn(f"f{i}.py", top5_text)
            self.assertNotIn("f0.py", top5_text)

    def test_scope_alias_for_include(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src" / "engine").mkdir(parents=True)
            (root / "src" / "ui").mkdir(parents=True)
            (root / "src" / "engine" / "core.py").write_text("ENGINE=1\n", encoding="utf-8")
            (root / "src" / "ui" / "view.py").write_text("UI=1\n", encoding="utf-8")
            out_file = root / "pack.txt"
            with patch("pathlib.Path.cwd", return_value=root), patch(
                "scripts.pack_brain.list_git_candidates", return_value=None
            ), patch("sys.stdout", new_callable=io.StringIO):
                rc = pack_brain.main(
                    ["--scope", "src/engine", "--no-skills", "--no-clipboard", "--out", str(out_file)]
                )
            self.assertEqual(rc, 0)
            content = out_file.read_text(encoding="utf-8")
            self.assertIn("### FILE: src/engine/core.py", content)
            self.assertNotIn("### FILE: src/ui/view.py", content)


if __name__ == "__main__":
    unittest.main()

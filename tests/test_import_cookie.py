import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "import_cookie.py"
SPEC = importlib.util.spec_from_file_location("lanhu_import_cookie", str(SCRIPT))
importer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(importer)


class CookieImportTests(unittest.TestCase):
    def test_parse_cookie_value(self):
        cookies = importer._parse_cookie("session=test-session; user_token=test-token; other=x")
        self.assertEqual(cookies["session"], "test-session")
        self.assertEqual(cookies["user_token"], "test-token")

    def test_parse_cookie_header(self):
        headers = (
            ":authority: lanhuapp.com\n"
            "accept: */*\n"
            "cookie: session=test-session; user_token=test-token\n"
            "referer: https://lanhuapp.com/\n"
        )
        cookies = importer._parse_cookie(headers)
        self.assertEqual(cookies["session"], "test-session")
        self.assertEqual(cookies["user_token"], "test-token")

    def test_read_clipboard_uses_local_pbpaste(self):
        with patch.object(importer.sys, "platform", "darwin"), patch.object(
            importer.subprocess, "run",
            return_value=SimpleNamespace(stdout="session=test-session; user_token=test-token"),
        ) as run:
            value = importer._read_clipboard()
        self.assertIn("test-session", value)
        self.assertEqual(run.call_args.args[0], ["/usr/bin/pbpaste"])

    def test_save_cookie_permissions_and_account_isolation(self):
        with tempfile.TemporaryDirectory() as root:
            home = Path(root)
            with patch.object(importer.design_config, "design_home", return_value=home):
                first = importer._save_cookie(
                    {"session": "session-a", "user_token": "token-a"},
                    "account_a",
                    "蓝湖账号 A",
                )
                second = importer._save_cookie(
                    {"session": "session-b", "user_token": "token-b"},
                    "account_b",
                    "蓝湖账号 B",
                )
                self.assertNotEqual(first, second)
                self.assertEqual(first.read_text(encoding="utf-8"), "session=session-a; user_token=token-a")
                self.assertEqual(second.read_text(encoding="utf-8"), "session=session-b; user_token=token-b")
                self.assertEqual(first.stat().st_mode & 0o777, 0o600)
                self.assertEqual(first.parent.stat().st_mode & 0o777, 0o700)
                self.assertEqual("account_a", importer.design_config.default_lanhu_account())
                importer.design_config.set_default_lanhu_account("account_b")
                self.assertEqual("account_b", importer.design_config.default_lanhu_account())

if __name__ == "__main__":
    unittest.main()

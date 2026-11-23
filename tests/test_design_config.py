import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock


MODULE = Path(__file__).resolve().parents[1] / "design_config.py"
SPEC = importlib.util.spec_from_file_location("design_config", MODULE)
CONFIG = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CONFIG)


class DesignConfigTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary.name) / "home"
        self.home.mkdir()
        self.environment = mock.patch.dict(os.environ, {"DESIGN_TO_ANDROID_HOME": str(self.home)}, clear=False)
        self.environment.start()
        self.home_patch = mock.patch.object(Path, "home", return_value=self.home)
        self.home_patch.start()

    def tearDown(self):
        self.home_patch.stop()
        self.environment.stop()
        self.temporary.cleanup()

    def test_registers_multiple_lanhu_accounts_with_private_cookie_paths(self):
        first = CONFIG.register_lanhu_account("account_a", "蓝湖账号 A")
        second = CONFIG.register_lanhu_account("account_b", "蓝湖账号 B")
        self.assertNotEqual(first, second)
        self.assertEqual("account_a", CONFIG.default_lanhu_account())
        self.assertEqual(0o700, first.parent.stat().st_mode & 0o777)
        self.assertEqual(0o600, CONFIG.accounts_file().stat().st_mode & 0o777)
        self.assertEqual(["account_a", "account_b"], [item["account_id"] for item in CONFIG.load_lanhu_accounts()])

    def test_switches_default_lanhu_account(self):
        CONFIG.register_lanhu_account("account_a", "A")
        CONFIG.register_lanhu_account("account_b", "B")
        CONFIG.set_default_lanhu_account("account_b")
        self.assertEqual("account_b", CONFIG.default_lanhu_account())

    def test_resolves_explicit_lanhu_account_without_changing_default(self):
        CONFIG.register_lanhu_account("account_a", "A")
        CONFIG.register_lanhu_account("account_b", "B")
        path = CONFIG.lanhu_cookie_path("account_b")
        self.assertEqual("account_a", CONFIG.default_lanhu_account())
        self.assertEqual("account_b", path.parent.name)

    def test_reads_legacy_cookie_as_legacy_default(self):
        legacy = self.home / ".lanhu" / "cookie"
        legacy.parent.mkdir()
        legacy.write_text("session=x; user_token=y")
        self.assertEqual("legacy-default", CONFIG.default_lanhu_account())
        self.assertEqual(legacy, CONFIG.lanhu_cookie_path())

    def test_rejects_unregistered_lanhu_account(self):
        with self.assertRaises(ValueError):
            CONFIG.lanhu_cookie_path("missing")

    def test_prevents_removing_current_default_lanhu_account(self):
        CONFIG.register_lanhu_account("account_a", "A")
        with self.assertRaises(ValueError):
            CONFIG.remove_lanhu_account("account_a")

    def test_registers_and_switches_android_projects(self):
        first = self.home / "android-a"
        second = self.home / "android-b"
        first.mkdir()
        second.mkdir()
        CONFIG.register_android_project("android_a", first)
        CONFIG.register_android_project("android_b", second)
        CONFIG.set_default_android_project("android_b")
        self.assertEqual("android_b", CONFIG.default_android_project())
        self.assertEqual(second.resolve(), CONFIG.resolve_android_project("android_b"))
        self.assertEqual(2, len(CONFIG.load_android_projects()))

    def test_rejects_android_project_path_outside_registry(self):
        with self.assertRaises(ValueError):
            CONFIG.resolve_android_project("missing")

    def test_rejects_nonexistent_android_project(self):
        with self.assertRaises(ValueError):
            CONFIG.register_android_project("missing", self.home / "missing")

    def test_prevents_removing_current_default_android_project(self):
        root = self.home / "android"
        root.mkdir()
        CONFIG.register_android_project("android", root)
        with self.assertRaises(ValueError):
            CONFIG.remove_android_project("android")
    def test_explicit_default_removal_chooses_surviving_default(self):
        first = self.home / "project-first"
        second = self.home / "project-second"
        first.mkdir()
        second.mkdir()
        CONFIG.register_android_project("project_first", first)
        CONFIG.register_android_project("project_second", second)
        CONFIG.remove_android_project("project_first", allow_default=True)
        self.assertEqual(CONFIG.default_android_project(), "project_second")
        CONFIG.remove_android_project("project_second", allow_default=True)
        self.assertIsNone(CONFIG.default_android_project())
        self.assertTrue(first.is_dir() and second.is_dir())


if __name__ == "__main__":
    unittest.main()
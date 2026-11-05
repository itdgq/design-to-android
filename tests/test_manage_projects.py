import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "manage_projects.py"
SPEC = importlib.util.spec_from_file_location("manage_projects", SCRIPT)
MANAGER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MANAGER)


class ManageProjectsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.repo = self.base / "repo"
        bridge = self.repo / "providers" / "lanhu" / "bridge.py"
        bridge.parent.mkdir(parents=True)
        bridge.write_text("# test bridge", encoding="utf-8")
        self.config = self.base / "config.toml"
        self.config.write_text(
            "[mcp_servers.lanhu_design]\n"
            "args = [\"-B\", %s, \"--mode\", \"mcp\"]\n" % MANAGER.install_codex._toml_string(str(bridge))
            + "cwd = %s\n" % MANAGER.install_codex._toml_string(str(self.repo))
            + "env = { LANHU_ALLOWED_PROJECT_ROOTS = \"\" }\n",
            encoding="utf-8",
        )
        self.patches = [
            patch.object(MANAGER.design_config, "design_home", return_value=self.home),
            patch.object(MANAGER, "_repo_root", return_value=self.repo),
            patch.object(MANAGER, "_config_path", return_value=self.config),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temporary.cleanup()

    def test_add_registers_project_and_updates_mcp_allowlist(self):
        android = self.base / "android"
        android.mkdir()
        result = MANAGER.main(["add", "--id", "android_a", "--root", str(android), "--default"])
        self.assertEqual(result, 0)
        projects = MANAGER.design_config.load_android_projects()
        self.assertEqual(projects[0]["project_id"], "android_a")
        self.assertTrue(projects[0]["is_default"])
        config = self.config.read_text(encoding="utf-8")
        self.assertIn(str(android.resolve()), config)
        self.assertTrue(android.is_dir())

    def test_add_multiple_projects_and_remove_non_default_revokes_only_path(self):
        first = self.base / "android_a"
        second = self.base / "android_b"
        first.mkdir()
        second.mkdir()
        self.assertEqual(MANAGER.main(["add", "--id", "android_a", "--root", str(first), "--default"]), 0)
        self.assertEqual(MANAGER.main(["add", "--id", "android_b", "--root", str(second)]), 0)
        self.assertEqual(MANAGER.main(["remove", "--id", "android_b"]), 0)
        projects = MANAGER.design_config.load_android_projects()
        self.assertEqual([item["project_id"] for item in projects], ["android_a"])
        config = self.config.read_text(encoding="utf-8")
        self.assertIn(str(first.resolve()), config)
        self.assertNotIn(str(second.resolve()), config)
        self.assertTrue(second.is_dir())

    def test_remove_default_project_is_refused(self):
        android = self.base / "android"
        android.mkdir()
        MANAGER.main(["add", "--id", "android_a", "--root", str(android), "--default"])
        self.assertEqual(MANAGER.main(["remove", "--id", "android_a"]), 2)
        self.assertTrue(MANAGER.design_config.resolve_android_project("android_a").is_dir())

    def test_alias_cannot_be_repointed_without_replace_flag(self):
        first = self.base / "android_a"
        second = self.base / "android_b"
        first.mkdir()
        second.mkdir()
        MANAGER.main(["add", "--id", "android_a", "--root", str(first), "--default"])
        self.assertEqual(MANAGER.main(["add", "--id", "android_a", "--root", str(second)]), 2)
        self.assertEqual(MANAGER.design_config.resolve_android_project("android_a"), first.resolve())
        self.assertEqual(MANAGER.main(["add", "--id", "android_a", "--root", str(second), "--replace"]), 0)
        self.assertEqual(MANAGER.design_config.resolve_android_project("android_a"), second.resolve())


if __name__ == "__main__":
    unittest.main()
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "install_codex.py"
SPEC = importlib.util.spec_from_file_location("install_codex", SCRIPT)
INSTALLER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALLER)


class InstallCodexTests(unittest.TestCase):
    def _make_skill(self, root, name, body=None):
        folder = root / "skills" / name
        (folder / "agents").mkdir(parents=True, exist_ok=True)
        text = body or (
            "---\nname: %s\ndescription: test\n---\n"
            "<!-- managed-by: design-to-android -->\n"
            "# %s\n" % (name, name)
        )
        (folder / "SKILL.md").write_text(text, encoding="utf-8")
        (folder / "AGENTS.md").write_text("rules\n", encoding="utf-8")
        (folder / "agents" / "openai.yaml").write_text("policy:\n  allow_implicit_invocation: false\n", encoding="utf-8")
        return folder

    def _make_installed_skill(self, path, name, body):
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(body, encoding="utf-8")

    def test_installs_only_design_and_removes_all_known_legacy_copies_without_backups(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            home = Path(directory) / "home"
            source = self._make_skill(root, "design")
            skills = home / ".agents" / "skills"

            old_alias = skills / "lanhu"
            self._make_installed_skill(
                old_alias,
                "lanhu",
                "---\nname: lanhu\n---\n<!-- managed-by: design-to-android -->\n"
                "# Lanhu Compatibility Alias\nUse the local lanhu_design MCP.\n",
            )
            old_alias_backup = skills / "lanhu.backup-20261104"
            self._make_installed_skill(
                old_alias_backup,
                "lanhu",
                "---\nname: lanhu\n---\n<!-- managed-by: design-to-android -->\n"
                "# Lanhu Compatibility Alias\nUse the local lanhu_design MCP.\n",
            )
            old_design_backup = skills / "design.backup-20261104"
            self._make_installed_skill(
                old_design_backup,
                "design",
                "---\nname: design\n---\n<!-- managed-by: design-to-android -->\n"
                "Use the local lanhu_design MCP.\n",
            )
            old_platform_skill = skills / "lanhu-android-design"
            self._make_installed_skill(
                old_platform_skill,
                "lanhu-android-design",
                "---\nname: lanhu-android-design\n---\n"
                "# Lanhu to Android XML\nUse lanhu_design MCP.\n",
            )

            with mock.patch.object(Path, "home", return_value=home):
                paths = INSTALLER._install_skills(root, False)
                self.assertEqual([skills / "design"], paths)
                self.assertTrue(paths[0].is_symlink())
                self.assertEqual(source.resolve(), paths[0].resolve())
                self.assertEqual(["design"], sorted(path.name for path in skills.iterdir()))
                (source / "AGENTS.md").write_text("updated rules\n", encoding="utf-8")
                self.assertEqual("updated rules\n", (paths[0] / "AGENTS.md").read_text(encoding="utf-8"))
                self.assertEqual(INSTALLER._install_skills(root, False), paths)
                self.assertEqual(["design"], sorted(path.name for path in skills.iterdir()))

    def test_migrates_managed_copy_to_link_without_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            home = Path(directory) / "home"
            source = self._make_skill(root, "design")
            destination = home / ".agents" / "skills" / "design"
            self._make_installed_skill(
                destination,
                "design",
                "---\nname: design\n---\n<!-- managed-by: design-to-android -->\n"
                "# Old Design Skill\nlanhu_design\n",
            )
            other_skill = destination.parent / "other"
            other_skill.symlink_to(Path(directory) / "another-skill", target_is_directory=True)
            with mock.patch.object(Path, "home", return_value=home):
                self.assertEqual([destination], INSTALLER._install_skills(root, True))
                self.assertFalse(destination.is_symlink())
                self.assertEqual([destination], INSTALLER._install_skills(root, False))
            self.assertTrue(destination.is_symlink())
            self.assertEqual(source.resolve(), destination.resolve())
            self.assertTrue(other_skill.is_symlink())
            self.assertEqual(["design", "other"], sorted(path.name for path in destination.parent.iterdir()))

    def test_restores_managed_copy_if_link_creation_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            home = Path(directory) / "home"
            self._make_skill(root, "design")
            destination = home / ".agents/skills/design"
            contents = "---\nname: design\n---\n<!-- managed-by: design-to-android -->\nlanhu_design\n"
            self._make_installed_skill(destination, "design", contents)
            with mock.patch.object(Path, "home", return_value=home), mock.patch.object(
                Path, "symlink_to", side_effect=PermissionError("link denied"),
            ):
                with self.assertRaises(PermissionError):
                    INSTALLER._install_skill(root, "design", False)
            self.assertFalse(destination.is_symlink())
            self.assertEqual(contents, (destination / "SKILL.md").read_text(encoding="utf-8"))
            self.assertEqual([destination], list(destination.parent.iterdir()))

    def test_preserves_design_link_pointing_elsewhere(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            home = Path(directory) / "home"
            self._make_skill(root, "design")
            destination = home / ".agents/skills/design"
            old_target = Path(directory) / "missing"
            destination.parent.mkdir(parents=True)
            destination.symlink_to(old_target, target_is_directory=True)
            with mock.patch.object(Path, "home", return_value=home):
                with self.assertRaisesRegex(RuntimeError, "pointing elsewhere"):
                    INSTALLER._install_skill(root, "design", False)
            self.assertEqual(old_target, destination.readlink())

    def test_refuses_to_remove_an_unrelated_legacy_skill(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            home = Path(directory) / "home"
            self._make_skill(root, "design")
            unrelated = home / ".agents/skills/lanhu"
            unrelated.mkdir(parents=True)
            skill_file = unrelated / "SKILL.md"
            skill_file.write_text(
                "---\nname: lanhu\n---\n<!-- managed-by: design-to-android -->\nAn unrelated Skill.\n",
                encoding="utf-8",
            )
            with mock.patch.object(Path, "home", return_value=home):
                with self.assertRaises(RuntimeError):
                    INSTALLER._install_skills(root, False)
            self.assertEqual(
                skill_file.read_text(encoding="utf-8"),
                "---\nname: lanhu\n---\n<!-- managed-by: design-to-android -->\nAn unrelated Skill.\n",
            )

    def test_refuses_to_overwrite_unrelated_skill(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            home = Path(directory) / "home"
            self._make_skill(root, "design")
            existing = home / ".agents/skills/design"
            existing.mkdir(parents=True)
            (existing / "SKILL.md").write_text(
                "---\nname: design\n---\nAn unrelated design skill.\n",
                encoding="utf-8",
            )
            with mock.patch.object(Path, "home", return_value=home):
                with self.assertRaises(RuntimeError):
                    INSTALLER._install_skills(root, False)

    def test_migrates_legacy_defaults_without_deleting_source(self):
        with tempfile.TemporaryDirectory() as directory:
            codex_home = Path(directory) / ".codex"
            codex_home.mkdir()
            legacy = codex_home / INSTALLER.LEGACY_DEFAULTS_FILENAME
            content = "android_project_path=/tmp/project\nandroid_project_path_default=true\nimage_output_path=/tmp/project/app/src/main/res/drawable-xxhdpi\nimage_output_path_default=true\n"
            legacy.write_text(content, encoding="utf-8")
            target = INSTALLER._install_defaults_template(codex_home, False)
            self.assertEqual(target.name, INSTALLER.DEFAULTS_FILENAME)
            self.assertEqual(target.read_text(encoding="utf-8"), content)
            self.assertEqual(legacy.read_text(encoding="utf-8"), content)

    def test_defaults_dry_run_does_not_create_codex_home(self):
        with tempfile.TemporaryDirectory() as directory:
            codex_home = Path(directory) / ".codex"
            target = INSTALLER._install_defaults_template(codex_home, True)
            self.assertIsNone(target)
            self.assertFalse(codex_home.exists())

    def test_install_does_not_create_obsolete_empty_defaults_file(self):
        with tempfile.TemporaryDirectory() as directory:
            codex_home = Path(directory) / ".codex"
            target = INSTALLER._install_defaults_template(codex_home, False)
            self.assertIsNone(target)
            self.assertFalse(codex_home.exists())
    def test_preserves_existing_new_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            codex_home = Path(directory) / ".codex"
            codex_home.mkdir()
            target = codex_home / INSTALLER.DEFAULTS_FILENAME
            target.write_text("android_project_path=/tmp/new\n", encoding="utf-8")
            legacy = codex_home / INSTALLER.LEGACY_DEFAULTS_FILENAME
            legacy.write_text("android_project_path=/tmp/old\n", encoding="utf-8")
            result = INSTALLER._install_defaults_template(codex_home, False)
            self.assertEqual(result.read_text(encoding="utf-8"), "android_project_path=/tmp/new\n")
            self.assertEqual(legacy.read_text(encoding="utf-8"), "android_project_path=/tmp/old\n")

    def test_merges_quoted_mcp_allowlist_key_without_duplicate_or_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            root.mkdir()
            bridge = root / "providers" / "lanhu" / "bridge.py"
            bridge.parent.mkdir(parents=True)
            bridge.write_text("# bridge\n", encoding="utf-8")
            config = Path(directory) / "config.toml"
            old_root = Path("/tmp/old-project")
            new_root = Path("/tmp/new-project")
            config.write_text(
                "[mcp_servers.lanhu_design]\n"
                "command = \"/usr/bin/python3\"\n"
                "args = [\"-B\", %s, \"--mode\", \"mcp\"]\n" % INSTALLER._toml_string(str(bridge))
                + "cwd = %s\n" % INSTALLER._toml_string(str(root))
                + "env = { \"LANHU_COOKIE_FILE\" = \"/tmp/cookie\", "
                + "\"LANHU_ALLOWED_PROJECT_ROOTS\" = %s }\n" % INSTALLER._toml_string(str(old_root)),
                encoding="utf-8",
            )
            INSTALLER._register_mcp(root, "/usr/bin/python3", [old_root, new_root], config, False)
            updated = config.read_text(encoding="utf-8")
            self.assertEqual(updated.count('"LANHU_ALLOWED_PROJECT_ROOTS"'), 1)
            self.assertIn('"LANHU_COOKIE_FILE" = "/tmp/cookie"', updated)
            self.assertIn(str(old_root) + os.pathsep + str(new_root), updated)
            self.assertEqual([], list(config.parent.glob("config.toml.lanhu-backup-*")))

    def test_replaces_mcp_allowlist_without_touching_other_env_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            bridge = root / "providers" / "lanhu" / "bridge.py"
            bridge.parent.mkdir(parents=True)
            bridge.write_text("# bridge\n", encoding="utf-8")
            config = Path(directory) / "config.toml"
            config.write_text(
                "[mcp_servers.lanhu_design]\n"
                "args = [\"-B\", %s, \"--mode\", \"mcp\"]\n" % INSTALLER._toml_string(str(bridge))
                + "cwd = %s\n" % INSTALLER._toml_string(str(root))
                + "env = { \"LANHU_COOKIE_FILE\" = \"/private/cookie\", LANHU_ALLOWED_PROJECT_ROOTS = \"/tmp/old\" }\n",
                encoding="utf-8",
            )
            INSTALLER._replace_mcp_allowed_roots(root, [Path("/tmp/new-a"), Path("/tmp/new-b")], config, False)
            updated = config.read_text(encoding="utf-8")
            self.assertIn('"LANHU_COOKIE_FILE" = "/private/cookie"', updated)
            self.assertIn('LANHU_ALLOWED_PROJECT_ROOTS = "/tmp/new-a' + os.pathsep + '/tmp/new-b"', updated)
            self.assertEqual(updated.count("LANHU_ALLOWED_PROJECT_ROOTS"), 1)

    def test_env_subtable_is_updated_in_place_and_dry_run_preserves_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "config.toml"
            header = '[mcp_servers.lanhu_design]\r\nargs = [%s]\r\n' % INSTALLER._toml_string(str(root / "providers/lanhu/bridge.py"))
            original = (header + "[mcp_servers.lanhu_design.env] # keep\r\n"
                        + "LANHU_ALLOWED_PROJECT_ROOTS = '/old' # selected\r\n"
                        + 'OTHER = "keep"\r\n[mcp_servers.other]\r\nenabled = true\r\n')
            config.write_bytes(original.encode())
            INSTALLER._replace_mcp_allowed_roots(root, [Path("/new")], config, True)
            self.assertEqual(original.encode(), config.read_bytes())
            INSTALLER._replace_mcp_allowed_roots(root, [Path("/new")], config, False)
            self.assertEqual(original.replace("'/old'", '"/new"').encode(), config.read_bytes())
            INSTALLER._register_mcp(root, "python3", [Path("/more")], config, False)
            expected = original.replace("'/old'", '"/new' + os.pathsep + '/more"')
            self.assertEqual(expected.encode(), config.read_bytes())

    def test_invalid_config_is_preserved_on_allowlist_update(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "config.toml"
            original = ('[mcp_servers.lanhu_design]\nargs = [%s]\nenv = {}\n'
                        '[mcp_servers.lanhu_design.env]\nOTHER = "duplicate table"\n') % (
                            INSTALLER._toml_string(str(root / "providers/lanhu/bridge.py")))
            config.write_text(original, encoding="utf-8")
            with self.assertRaises(ValueError):
                INSTALLER._replace_mcp_allowed_roots(root, [Path("/new")], config, False)
            self.assertEqual(original, config.read_text())

    def test_preserves_quoted_mcp_allowlist_when_requested_root_already_exists(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            root.mkdir()
            bridge = root / "providers" / "lanhu" / "bridge.py"
            bridge.parent.mkdir(parents=True)
            bridge.write_text("# bridge\n", encoding="utf-8")
            config = Path(directory) / "config.toml"
            allowed_root = Path("/tmp/already-allowed")
            original = (
                "[mcp_servers.lanhu_design]\n"
                "command = \"/usr/bin/python3\"\n"
                "args = [\"-B\", %s, \"--mode\", \"mcp\"]\n" % INSTALLER._toml_string(str(bridge))
                + "cwd = %s\n" % INSTALLER._toml_string(str(root))
                + "env = { \"LANHU_COOKIE_FILE\" = \"/tmp/cookie\", "
                + "\"LANHU_ALLOWED_PROJECT_ROOTS\" = %s }\n" % INSTALLER._toml_string(str(allowed_root))
            )
            config.write_text(original, encoding="utf-8")
            INSTALLER._register_mcp(root, "/usr/bin/python3", [allowed_root], config, False)
            self.assertEqual(config.read_text(encoding="utf-8"), original)
            self.assertEqual([], list(config.parent.glob("config.toml.lanhu-backup-*")))

    def test_migrates_legacy_mcp_entrypoint_when_allowlist_already_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "lanhu-design-bridge"
            bridge = root / "providers" / "lanhu" / "bridge.py"
            bridge.parent.mkdir(parents=True)
            bridge.write_text("# bridge\n", encoding="utf-8")
            legacy_script = root / "lanhu_bridge.py"
            allowed_root = Path(directory) / "android"
            allowed_root.mkdir()
            config = Path(directory) / "config.toml"
            config.write_text(
                "[mcp_servers.lanhu_design]\n"
                "command = \"/usr/bin/python3\"\n"
                "args = [\"-B\", %s, \"--mode\", \"mcp\"]\n" % INSTALLER._toml_string(str(legacy_script))
                + "cwd = %s\n" % INSTALLER._toml_string(str(root))
                + "env = { LANHU_COOKIE_FILE = \"/tmp/cookie\", LANHU_ALLOWED_PROJECT_ROOTS = %s }\n" % INSTALLER._toml_string(str(allowed_root)),
                encoding="utf-8",
            )

            INSTALLER._register_mcp(root, "/usr/bin/python3", [allowed_root], config, False)
            updated = config.read_text(encoding="utf-8")
            self.assertIn(str(bridge), updated)
            self.assertNotIn(str(legacy_script), updated)
            self.assertIn('LANHU_COOKIE_FILE = "/tmp/cookie"', updated)
            self.assertIn(str(allowed_root), updated)

            INSTALLER._register_mcp(root, "/usr/bin/python3", [allowed_root], config, False)
            self.assertEqual(config.read_text(encoding="utf-8"), updated)

    def test_mcp_entrypoint_migration_dry_run_does_not_write_config(self):
        from contextlib import redirect_stdout
        from io import StringIO

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "lanhu-design-bridge"
            bridge = root / "providers" / "lanhu" / "bridge.py"
            bridge.parent.mkdir(parents=True)
            bridge.write_text("# bridge\n", encoding="utf-8")
            legacy_script = root / "lanhu_bridge.py"
            allowed_root = Path(directory) / "android"
            allowed_root.mkdir()
            additional_root = Path(directory) / "android-b"
            additional_root.mkdir()
            config = Path(directory) / "config.toml"
            original = (
                "[mcp_servers.lanhu_design]\n"
                "args = [\"-B\", %s, \"--mode\", \"mcp\"]\n" % INSTALLER._toml_string(str(legacy_script))
                + "cwd = %s\n" % INSTALLER._toml_string(str(root))
                + "env = { LANHU_ALLOWED_PROJECT_ROOTS = %s }\n" % INSTALLER._toml_string(str(allowed_root))
            )
            config.write_text(original, encoding="utf-8")
            output = StringIO()
            with redirect_stdout(output):
                INSTALLER._register_mcp(root, "/usr/bin/python3", [allowed_root, additional_root], config, True)
            self.assertEqual(config.read_text(encoding="utf-8"), original)
            self.assertIn("DRY RUN: would update the existing lanhu_design MCP entrypoint.", output.getvalue())
            self.assertIn("DRY RUN: would merge requested paths into LANHU_ALLOWED_PROJECT_ROOTS", output.getvalue())

    def test_installer_dry_run_includes_legacy_default_project_in_allowlist_plan(self):
        from contextlib import redirect_stdout
        from io import StringIO

        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "home"
            codex_home = home / ".codex"
            android = Path(directory) / "hemachangting"
            home.mkdir()
            codex_home.mkdir()
            android.mkdir()
            defaults = codex_home / INSTALLER.DEFAULTS_FILENAME
            defaults.write_text(
                "android_project_path=%s\nandroid_project_path_default=true\n" % android,
                encoding="utf-8",
            )
            repo = Path(INSTALLER.__file__).resolve().parents[1]
            bridge = repo / "providers" / "lanhu" / "bridge.py"
            config = codex_home / "config.toml"
            original = (
                "[mcp_servers.lanhu_design]\n"
                "args = [\"-B\", %s, \"--mode\", \"mcp\"]\n" % INSTALLER._toml_string(str(bridge))
                + "cwd = %s\n" % INSTALLER._toml_string(str(repo))
                + "env = { LANHU_ALLOWED_PROJECT_ROOTS = \"\" }\n"
            )
            config.write_text(original, encoding="utf-8")
            output = StringIO()

            with mock.patch.object(Path, "home", return_value=home), \
                    mock.patch.object(INSTALLER, "_codex_home", return_value=codex_home), \
                    mock.patch.object(INSTALLER, "_ensure_pillow"), \
                    mock.patch.object(INSTALLER.design_config, "design_home", return_value=home / ".design-to-android"), \
                    mock.patch("sys.argv", ["install_codex.py", "--dry-run"]), \
                    mock.patch("sys.platform", "darwin"):
                with redirect_stdout(output):
                    INSTALLER.main()

            result = output.getvalue()
            self.assertIn("hemachangting", result)
            self.assertIn(str(android), result)
            self.assertIn("DRY RUN: would merge requested paths into LANHU_ALLOWED_PROJECT_ROOTS", result)
            self.assertEqual(config.read_text(encoding="utf-8"), original)
            self.assertFalse((home / ".design-to-android" / "projects" / "projects.json").exists())

    def test_installer_updates_only_explicitly_requested_project_authorization(self):
        from contextlib import redirect_stdout
        from io import StringIO

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            codex = base / "codex"
            codex.mkdir()
            config = codex / "config.toml"
            repo = SCRIPT.parents[1]
            revoked, removed, requested = (base / name for name in ("revoked", "removed", "requested"))
            for root in (revoked, removed, requested):
                root.mkdir()
            external = base / "independently-authorized"
            original = INSTALLER._mcp_block(repo, "/usr/bin/python3", [external])
            config.write_text(original, encoding="utf-8")
            (codex / INSTALLER.DEFAULTS_FILENAME).write_text(
                "android_project_path=%s\nandroid_project_path_default=true\n" % removed, encoding="utf-8"
            )

            with mock.patch.object(INSTALLER, "_codex_home", return_value=codex), \
                    mock.patch.object(INSTALLER, "_install_skills", return_value=[]), \
                    mock.patch.object(INSTALLER.design_config, "design_home", return_value=base / "design"), \
                    mock.patch("sys.platform", "darwin"), redirect_stdout(StringIO()):
                INSTALLER.design_config.register_android_project("revoked", revoked)
                command = ["install_codex.py", "--skip-webp"]
                with mock.patch("sys.argv", command):
                    INSTALLER.main()
                self.assertEqual(original, config.read_text(encoding="utf-8"))
                registry = INSTALLER.design_config.load_android_projects()
                self.assertEqual(["revoked"], [item["project_id"] for item in registry])

                with mock.patch("sys.argv", command + ["--project", "requested=%s" % requested]):
                    INSTALLER.main()
                data = INSTALLER.design_config.parse_codex_toml(config.read_text(encoding="utf-8"))
                value = INSTALLER.design_config.lanhu_mcp_entry(data, repo)["env"]["LANHU_ALLOWED_PROJECT_ROOTS"]
                self.assertEqual([str(external), str(requested)], value.split(os.pathsep))

    def test_installer_cli_entrypoint_runs_main(self):
        import runpy
        from contextlib import redirect_stdout
        from io import StringIO

        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "home"
            codex_home = home / ".codex"
            design_home = home / ".design-to-android"
            home.mkdir()
            output = StringIO()

            with mock.patch.object(Path, "home", return_value=home), \
                    mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home), "DESIGN_TO_ANDROID_HOME": str(design_home)}, clear=False), \
                    mock.patch("sys.argv", ["install_codex.py", "--skip-webp", "--dry-run"]), \
                    mock.patch("sys.platform", "darwin"), \
                    redirect_stdout(output):
                with self.assertRaises(SystemExit) as result:
                    runpy.run_path(str(SCRIPT), run_name="__main__")

            self.assertIsNone(result.exception.code)
            self.assertIn("Bridge root:", output.getvalue())
            self.assertIn("Setup planned.", output.getvalue())
            self.assertFalse(codex_home.exists())
            self.assertFalse(design_home.exists())
            self.assertFalse((home / ".agents" / "skills" / "design").exists())

    def test_removes_obsolete_config_backups_without_replacing_current_config(self):
        with tempfile.TemporaryDirectory() as directory:
            codex_home = Path(directory) / ".codex"
            codex_home.mkdir()
            current = codex_home / "config.toml"
            current.write_text("[mcp_servers.lanhu_design]\n", encoding="utf-8")
            backup = codex_home / "config.toml.lanhu-backup-20261104"
            backup.write_text("old config\n", encoding="utf-8")
            INSTALLER._remove_config_backups(codex_home, False)
            self.assertTrue(current.is_file())
            self.assertFalse(backup.exists())


if __name__ == "__main__":
    unittest.main()

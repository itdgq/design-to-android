import importlib.util
import json
from io import StringIO
import os
from pathlib import Path
from datetime import datetime, timedelta, timezone
import re
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "design_session.py"
SPEC = importlib.util.spec_from_file_location("design_session", SCRIPT)
SESSIONS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SESSIONS)


class DesignSessionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary.name) / "design-home"
        self.home.mkdir()
        self.document = self.home / "requirements.md"
        self.document.write_text("# Requirements", encoding="utf-8")
        self.home_patch = patch.object(SESSIONS.design_config, "design_home", return_value=self.home)
        self.home_patch.start()
        self.account_a = SESSIONS.design_config.register_lanhu_account("account_a", "账号 A")
        self.account_a.write_text("session=private-session-a; user_token=private-token-a", encoding="utf-8")
        self.account_b = SESSIONS.design_config.register_lanhu_account("account_b", "账号 B")
        self.account_b.write_text("session=private-session-b; user_token=private-token-b", encoding="utf-8")
        self.project_a = self.home / "android-a"
        self.project_b = self.home / "android-b"
        self.project_a.mkdir()
        self.project_b.mkdir()
        SESSIONS.design_config.register_android_project("android_a", self.project_a, set_default=True)
        SESSIONS.design_config.register_android_project("android_b", self.project_b)

    def tearDown(self):
        self.home_patch.stop()
        self.temporary.cleanup()

    def test_status_does_not_create_session_storage(self):
        SESSIONS.environment_status()
        self.assertFalse((self.home / "sessions").exists())

    def test_start_uses_default_selections_and_task_level_webp_defaults(self):
        session = SESSIONS.create_session()
        self.assertRegex(session["session_id"], re.compile(r"^[0-9a-f]{32}$"))
        self.assertEqual("account_a", session["account_id"])
        self.assertEqual("android_a", session["project_id"])
        self.assertTrue(session["convert_to_webp"])
        self.assertEqual(100, session["webp_quality"])
        self.assertEqual("active", session["status"])
        self.assertEqual(str(self.project_a.resolve()), session["project"]["root"])
        self.assertEqual(
            str(self.project_a.resolve() / "app" / "src" / "main" / "res" / "drawable-xxhdpi"),
            session["project"]["image_output_dir"],
        )

    def test_start_reuses_matching_empty_draft_and_cancels_equivalent_duplicates(self):
        first = SESSIONS.create_session()
        second = SESSIONS.create_session()
        reused = SESSIONS.create_session(reuse_empty=True)
        self.assertIn(reused["session_id"], (first["session_id"], second["session_id"]))
        self.assertEqual(1, len(SESSIONS.list_sessions(status="active")))
        other_id = second["session_id"] if reused["session_id"] == first["session_id"] else first["session_id"]
        self.assertEqual("cancelled", SESSIONS.show_session(other_id)["status"])

    def test_reuse_only_cancels_equivalent_duplicates_including_legacy_drafts(self):
        options = {"account_id": "account_a", "convert_to_webp": True, "webp_quality": 100}
        inherited_project = SESSIONS.create_session(**options)
        legacy = SESSIONS.create_session(**options, project_id="android_a")
        path = self.home / "sessions" / (legacy["session_id"] + ".json")
        record = json.loads(path.read_bytes())
        del record["explicit_draft_options"]
        del record["account_explicit"]
        path.write_text(json.dumps(record), encoding="utf-8")
        duplicate = SESSIONS.create_session(**options, project_id="android_a")

        reused = SESSIONS.create_session(**options, project_id="android_a", reuse_empty=True)
        equivalent_ids = {legacy["session_id"], duplicate["session_id"]}
        self.assertIn(reused["session_id"], equivalent_ids)
        self.assertEqual({inherited_project["session_id"], reused["session_id"]},
                         {item["session_id"] for item in SESSIONS.list_sessions("active")})
        self.assertEqual(equivalent_ids - {reused["session_id"]},
                         {item["session_id"] for item in SESSIONS.list_sessions("cancelled")})

    def test_start_reuses_empty_draft_with_matching_nondefault_webp_settings(self):
        original = SESSIONS.create_session()
        SESSIONS.update_session(
            original["session_id"],
            {"convert_to_webp": False, "webp_quality": 88},
        )
        reused = SESSIONS.create_session(
            reuse_empty=True,
            convert_to_webp=False,
            webp_quality=88,
        )
        self.assertEqual(original["session_id"], reused["session_id"])
        self.assertFalse(reused["convert_to_webp"])
        self.assertEqual(88, reused["webp_quality"])

    def test_start_does_not_reuse_nonempty_or_different_configuration(self):
        nonempty = SESSIONS.create_session()
        SESSIONS.update_session(
            nonempty["session_id"],
            {
                "design_url": "https://lanhuapp.com/web/#/item/project/stage?pid=project-a",
                "requirements_path": str(self.document.resolve()),
                "group_name": "会员中心",
                "board_name": "中国移动领取",
            },
        )
        different_settings = SESSIONS.create_session()
        SESSIONS.update_session(
            different_settings["session_id"],
            {"convert_to_webp": False, "webp_quality": 88},
        )
        created = SESSIONS.create_session(reuse_empty=True)
        self.assertNotIn(created["session_id"], (nonempty["session_id"], different_settings["session_id"]))
        self.assertEqual("active", SESSIONS.show_session(nonempty["session_id"])["status"])
        self.assertEqual("active", SESSIONS.show_session(different_settings["session_id"])["status"])

    def test_start_expires_empty_drafts_older_than_seven_days(self):
        old_session = SESSIONS.create_session()
        SESSIONS.update_session(old_session["session_id"], {"account_id": "account_b"})
        path = self.home / "sessions" / (old_session["session_id"] + ".json")
        data = json.loads(path.read_text(encoding="utf-8"))
        old_time = datetime.now(timezone.utc) - timedelta(days=8)
        data["updated_at"] = old_time.isoformat().replace("+00:00", "Z")
        path.write_text(json.dumps(data), encoding="utf-8")
        created = SESSIONS.create_session(reuse_empty=True)
        self.assertNotEqual(old_session["session_id"], created["session_id"])
        self.assertEqual("cancelled", SESSIONS.show_session(old_session["session_id"])["status"])

    def test_account_update_does_not_change_project_or_global_default(self):
        session = SESSIONS.create_session()
        updated = SESSIONS.update_session(session["session_id"], {"account_id": "account_b"})
        self.assertEqual("account_b", updated["account_id"])
        self.assertEqual("android_a", updated["project_id"])
        self.assertEqual("account_a", SESSIONS.design_config.default_lanhu_account())

    def test_project_update_does_not_change_account_and_rederives_image_path(self):
        session = SESSIONS.create_session()
        updated = SESSIONS.update_session(session["session_id"], {"project_id": "android_b"})
        self.assertEqual("account_a", updated["account_id"])
        self.assertEqual("android_b", updated["project_id"])
        self.assertEqual(
            str(self.project_b.resolve() / "app" / "src" / "main" / "res" / "drawable-xxhdpi"),
            updated["project"]["image_output_dir"],
        )
        self.assertEqual("android_a", SESSIONS.design_config.default_android_project())

    def test_task_fields_are_saved_without_credentials(self):
        session = SESSIONS.create_session()
        updated = SESSIONS.update_session(
            session["session_id"],
            {
                "design_url": "https://lanhuapp.com/web/#/item/project/stage?pid=project-a&teamId=team-a",
                "requirements_path": str(self.document.resolve()),
                "group_name": "会员中心",
                "board_name": "中国移动领取",
                "convert_to_webp": False,
                "webp_quality": 88,
                "stage": "inputs_confirmed",
            },
        )
        self.assertEqual("selecting", updated["stage"])
        updated = SESSIONS.update_session(session["session_id"], {"stage": "inputs_confirmed"})
        self.assertEqual("inputs_confirmed", updated["stage"])
        self.assertEqual("会员中心", updated["group_name"])
        self.assertEqual("中国移动领取", updated["board_name"])
        self.assertFalse(updated["convert_to_webp"])
        self.assertEqual(88, updated["webp_quality"])
        stored = (self.home / "sessions" / (session["session_id"] + ".json")).read_text(encoding="utf-8")
        self.assertNotIn("private-session-a", stored)
        self.assertNotIn("private-token-a", stored)
        self.assertNotIn("cookie", stored.lower())

    def test_legacy_document_url_is_not_reused_and_task_can_be_reconfirmed(self):
        session = SESSIONS.create_session()
        path = self.home / "sessions" / (session["session_id"] + ".json")
        legacy = json.loads(path.read_text(encoding="utf-8"))
        legacy.pop("requirements_path")
        legacy.update({
            "requirements_url": "https://company.feishu.cn/docx/old",
            "design_url": "https://lanhuapp.com/web/#/item/project/stage?pid=one",
            "group_name": "旧版分组",
            "board_name": "",
            "stage": "inputs_confirmed",
        })
        path.write_text(json.dumps(legacy), encoding="utf-8")
        before = path.read_bytes()
        restored = SESSIONS.show_session(session["session_id"])
        self.assertIsNone(restored["requirements_path"])
        self.assertNotIn("requirements_url", restored)
        self.assertEqual("旧版分组", restored["group_name"])
        self.assertEqual(before, path.read_bytes())
        confirmed = SESSIONS.update_session(session["session_id"], {
            "requirements_path": str(self.document.resolve()),
        }, confirm_inputs=True, expected_session=restored, expected_project_root=restored["project"]["root"])
        self.assertEqual("inputs_confirmed", confirmed["stage"])
        self.assertEqual(str(self.document.resolve()), confirmed["requirements_path"])

    def test_changing_confirmed_task_input_resets_stage_to_selecting(self):
        session = SESSIONS.create_session()
        SESSIONS.update_session(
            session["session_id"],
            {
                "design_url": "https://lanhuapp.com/web/#/item/project/stage?pid=project-a&teamId=team-a",
                "requirements_path": str(self.document.resolve()),
                "group_name": "会员中心",
                "board_name": "中国移动领取",
            },
        )
        SESSIONS.update_session(session["session_id"], {"stage": "inputs_confirmed"})
        changed = SESSIONS.update_session(session["session_id"], {"webp_quality": 90})
        self.assertEqual("selecting", changed["stage"])

    def test_cannot_confirm_task_with_missing_required_inputs(self):
        session = SESSIONS.create_session()
        with self.assertRaises(ValueError):
            SESSIONS.update_session(session["session_id"], {"stage": "inputs_confirmed"})
    def test_list_omits_design_url_and_only_returns_requested_status(self):
        first = SESSIONS.create_session()
        SESSIONS.update_session(
            first["session_id"],
            {
                "design_url": "https://lanhuapp.com/web/#/item/project/stage?pid=one",
                "requirements_path": str(self.document.resolve()),
                "group_name": "会员中心",
                "board_name": "中国移动领取",
            },
        )
        second = SESSIONS.create_session()
        active = SESSIONS.list_sessions(status="active")
        self.assertEqual(2, len(active))
        self.assertTrue(all("design_url" not in item for item in active))
        first_summary = next(item for item in active if item["session_id"] == first["session_id"])
        self.assertEqual("会员中心", first_summary["group_name"])
        self.assertEqual("中国移动领取", first_summary["board_name"])
        self.assertEqual(0, len(SESSIONS.list_sessions(status="completed")))
        self.assertNotEqual(first["session_id"], second["session_id"])

    def test_close_preserves_history_and_removes_session_from_active_list(self):
        session = SESSIONS.create_session()
        closed = SESSIONS.close_session(session["session_id"], "completed")
        self.assertEqual("completed", closed["status"])
        self.assertEqual(0, len(SESSIONS.list_sessions(status="active")))
        self.assertEqual(1, len(SESSIONS.list_sessions(status="completed")))
        with self.assertRaises(ValueError):
            SESSIONS.update_session(session["session_id"], {"stage": "validated"})

    def test_rejects_unregistered_account_and_project(self):
        session = SESSIONS.create_session()
        with self.assertRaises(ValueError):
            SESSIONS.update_session(session["session_id"], {"account_id": "missing"})
        with self.assertRaises(ValueError):
            SESSIONS.update_session(session["session_id"], {"project_id": "missing"})

    def test_rejects_non_lanhu_and_sensitive_urls(self):
        with self.assertRaises(ValueError):
            SESSIONS._validate_design_url("https://figma.com/file/123")
        with self.assertRaises(ValueError):
            SESSIONS._validate_design_url("https://lanhuapp.com/design?token=secret")
        with self.assertRaises(ValueError):
            SESSIONS._validate_design_url("https://lanhuapp.com/web/#/item/project/stage?pid=project-a&token=secret")
        with self.assertRaises(ValueError):
            SESSIONS._validate_design_url("https://lanhuapp.com/web/#token=secret")
        with self.assertRaises(ValueError):
            SESSIONS._validate_design_url("https://lanhuapp.com/web/?sessionId=secret")
        with self.assertRaises(ValueError):
            SESSIONS._validate_design_url("https://lanhuapp.com/web/?accessKey=secret")

    def test_rejects_invalid_webp_values_and_empty_updates(self):
        session = SESSIONS.create_session()
        with self.assertRaises(ValueError):
            SESSIONS.update_session(session["session_id"], {"webp_quality": 101})
        with self.assertRaises(ValueError):
            SESSIONS.update_session(session["session_id"], {"convert_to_webp": "true"})
        with self.assertRaises(ValueError):
            SESSIONS.update_session(session["session_id"], {})

    def test_session_directory_and_files_have_restrictive_permissions(self):
        session = SESSIONS.create_session()
        directory = self.home / "sessions"
        path = directory / (session["session_id"] + ".json")
        self.assertEqual(0o700, directory.stat().st_mode & 0o777)
        self.assertEqual(0o600, path.stat().st_mode & 0o777)
        self.assertEqual(0o600, (directory / ".lock").stat().st_mode & 0o777)

    def test_rejects_session_path_traversal(self):
        with self.assertRaises(ValueError):
            SESSIONS.show_session("../outside")

    def test_rejects_symlinked_session_directory(self):
        sessions_dir = self.home / "sessions"
        outside = self.home / "outside"
        outside.mkdir()
        sessions_dir.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            SESSIONS.create_session()

    def test_rejects_symlinked_session_file(self):
        session = SESSIONS.create_session()
        path = self.home / "sessions" / (session["session_id"] + ".json")
        outside = self.home / "outside.json"
        outside.write_text(json.dumps({"version": 1}), encoding="utf-8")
        path.unlink()
        path.symlink_to(outside)
        with self.assertRaises(ValueError):
            SESSIONS.show_session(session["session_id"])

    def test_session_size_uses_persisted_utf8_and_can_read_indented_legacy_files(self):
        task = SESSIONS.create_session()
        folder = self.home / "sessions"
        path = folder / (task["session_id"] + ".json")
        record = json.loads(path.read_bytes())
        record["scope_snapshot"] = {"screens": [{"id": str(i), "name": "画板"} for i in range(1200)]}
        legacy = json.dumps(record, indent=2, ensure_ascii=False).encode("utf-8")
        self.assertGreater(len(legacy), SESSIONS.MAX_SESSION_BYTES)
        path.write_bytes(legacy)
        self.assertEqual(record["scope_snapshot"], SESSIONS.show_session(task["session_id"])["scope_snapshot"])
        self.assertEqual(legacy, path.read_bytes())
        SESSIONS._write_session(folder, record)
        persisted = path.read_bytes()
        self.assertLessEqual(len(persisted), SESSIONS.MAX_SESSION_BYTES)
        record["scope_snapshot"]["screens"][0]["name"] = "画" * (SESSIONS.MAX_SESSION_BYTES // 2)
        with self.assertRaisesRegex(ValueError, "存储上限"):
            SESSIONS._write_session(folder, record)
        self.assertEqual(persisted, path.read_bytes())

    def test_bad_session_is_reported_separately_when_listing_and_starting_tasks(self):
        valid = SESSIONS.create_session()
        broken = self.home / "sessions" / ("f" * 32 + ".json")
        broken.write_bytes(b"{")
        with patch("sys.stderr", new_callable=StringIO) as errors:
            active = SESSIONS.list_sessions("active")
            self.assertEqual([valid["session_id"]], [item["session_id"] for item in active])
            self.assertEqual(valid["session_id"], SESSIONS.create_session(reuse_empty=True)["session_id"])
            self.assertIn(broken.name, errors.getvalue())
        self.assertEqual(b"{", broken.read_bytes())

    def test_environment_status_contains_no_cookie_values(self):
        status = SESSIONS.environment_status()
        serialized = json.dumps(status, ensure_ascii=False)
        self.assertIn("account_a", serialized)
        self.assertIn("android_a", serialized)
        self.assertNotIn("private-session-a", serialized)
        self.assertNotIn("private-token-a", serialized)


if __name__ == "__main__":
    unittest.main()
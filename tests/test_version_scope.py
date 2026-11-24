import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from providers.lanhu import bridge
from scripts import design_session

URL = "https://lanhuapp.com/web/#/item/project/stage?pid=project"


class VersionScopeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "android"
        self.root.mkdir()
        self.document = Path(self.temp.name).resolve() / "requirements.md"
        self.document.write_text("# Requirements", encoding="utf-8")
        self.env = patch.dict(os.environ, {
            "DESIGN_TO_ANDROID_HOME": str(Path(self.temp.name) / "home"),
            "LANHU_COOKIE_FILE": str(Path(self.temp.name) / "absent-cookie"),
            "LANHU_ALLOWED_PROJECT_ROOTS": str(self.root),
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        design_session.design_config.register_lanhu_account("work", "工作账号")
        design_session.design_config.register_android_project("android", self.root)
        self.task = design_session.create_session("work", "android")
        self.task = design_session.update_session(self.task["session_id"], {
            "design_url": URL, "requirements_path": str(self.document), "group_name": "版本2", "board_name": "领取",
        }, confirm_inputs=True)
        self.images = {"has_next": False, "images": [
            {"id": "old", "name": "领取", "width": 375, "height": 812, "update_time": "old"},
            {"id": "new", "name": "领取", "width": 375, "height": 812, "update_time": "new", "last_version_num": 2},
            {"id": "other", "name": "会员", "width": 375, "height": 812},
        ]}
        self.sectors = {"sectors": [
            {"id": "v1", "name": "版本1", "parent_id": "", "images": ["old"]},
            {"id": "v2", "name": "版本2", "parent_id": "", "images": ["new"]},
            {"id": "child", "name": "弹窗", "parent_id": "v2", "images": ["other"]},
        ]}
        self.api = patch.object(bridge, "_api_request", side_effect=lambda method, path, **kw:
                                copy.deepcopy(self.sectors if path.endswith("project_sectors") else self.images))
        self.api.start()
        self.addCleanup(self.api.stop)

    def scope(self, task=None):
        return bridge._select_task_scope(bridge.parse_lanhu_url(URL), task or self.task)

    def pin(self):
        return design_session.pin_scope(self.task["session_id"], self.scope(), self.task)

    def test_single_page_uses_membership_not_same_name_in_other_version(self):
        scope = self.scope()
        self.assertEqual(["new"], [x["id"] for x in scope["screens"]])
        self.assertEqual({"new", "other"}, {x["id"] for x in scope["group_screens"]})
        self.assertEqual(["版本2", "弹窗"], scope["groups"][1]["path"])
        self.assertEqual(2, scope["screens"][0]["last_version_num"])

    def test_blank_page_selects_group_and_children_only(self):
        self.task["board_name"] = ""
        self.assertEqual({"new", "other"}, {x["id"] for x in self.scope()["screens"]})

    def test_ambiguous_group_and_page_fail_instead_of_selecting_first(self):
        self.sectors["sectors"][0]["name"] = "版本2"
        with self.assertRaises(bridge.BridgeError) as error:
            self.scope()
        self.assertEqual("ambiguous_group", error.exception.code)
        self.sectors["sectors"][0]["name"] = "版本1"
        self.images["images"][2]["name"] = "领取"
        with self.assertRaises(bridge.BridgeError) as error:
            self.scope()
        self.assertEqual("ambiguous_board", error.exception.code)

    def test_missing_members_partial_response_and_cycle_fail_closed(self):
        for change in ("missing", "partial", "cycle"):
            with self.subTest(change=change):
                images, sectors = copy.deepcopy(self.images), copy.deepcopy(self.sectors)
                if change == "missing":
                    self.sectors["sectors"][1]["images"].append("missing")
                elif change == "partial":
                    self.images["has_next"] = True
                else:
                    self.sectors["sectors"][1]["parent_id"] = "child"
                with self.assertRaises(bridge.BridgeError):
                    self.scope()
                self.images, self.sectors = images, sectors

    def test_pin_does_not_silently_adopt_source_changes(self):
        original = self.pin()
        self.images["images"][1]["last_version_num"] = 3
        changed = self.scope()
        result = design_session.pin_scope(self.task["session_id"], changed, self.task)
        self.assertEqual(original["scope_snapshot"], result["scope_snapshot"])
        args = {"url": URL, "image_id": "new"}
        with self.assertRaises(bridge.BridgeError) as error:
            bridge._require_image_in_scope(args, result)
        self.assertEqual("scope_changed", error.exception.code)
        accepted = design_session.pin_scope(self.task["session_id"], changed, self.task, accept_changes=True)
        self.assertEqual(changed, accepted["scope_snapshot"])

    def test_outside_board_cannot_read_annotations_or_export(self):
        frozen = self.pin()
        for tool in ("lanhu_get_annotations", "lanhu_get_assets", "lanhu_export_assets"):
            with self.subTest(tool=tool), patch.object(bridge, "_design_data") as read:
                with self.assertRaises(bridge.BridgeError) as error:
                    bridge._dispatch_for_account(tool, {"url": URL, "image_id": "other",
                        "confirm_export_permission": True, "convert_to_webp": True}, "mcp", frozen)
                self.assertEqual("image_outside_scope", error.exception.code)
                read.assert_not_called()

    def test_old_task_without_document_cannot_access_remote_data(self):
        data = {**self.task}
        data.pop("requirements_path")
        data["requirements_url"] = "https://company.feishu.cn/docx/old"
        result = type("Result", (), {"returncode": 0, "stdout": json.dumps(data)})()
        with patch.object(bridge.subprocess, "run", return_value=result), patch.object(bridge, "_team_list") as remote:
            for mode in ("mcp", "webcodex"):
                with self.assertRaises(bridge.BridgeError) as error:
                    bridge._dispatch("lanhu_auth_status", {"task_session_id": self.task["session_id"], "account_id": "work"}, mode)
                self.assertEqual("requirements_required", error.exception.code)
            remote.assert_not_called()

    def test_document_is_required_and_accepts_supported_local_files(self):
        for value in (None, "", "https://company.feishu.cn/docx/abc", "relative.md",
                      str(self.root), str(self.root / "missing.pdf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                design_session.validate_requirements_path(value)
        for extension in (".pdf", ".doc", ".docx", ".md", ".markdown", ".txt", ".PDF"):
            document = self.document.with_name("需求 文件" + extension)
            document.write_bytes(b"fixture")
            self.assertEqual(str(document), design_session.validate_requirements_path(str(document)))
        unsupported = self.document.with_suffix(".zip")
        unsupported.write_bytes(b"fixture")
        empty = self.document.with_name("empty.txt")
        empty.touch()
        directory = self.document.with_name("directory.md")
        directory.mkdir()
        for path in (unsupported, empty, directory):
            with self.subTest(path=path), self.assertRaises(ValueError):
                design_session.validate_requirements_path(str(path))

    def test_deleted_document_remains_recoverable_but_blocks_remote(self):
        self.document.unlink()
        saved = design_session.show_session(self.task["session_id"])
        self.assertEqual(str(self.document), saved["requirements_path"])
        result = type("Result", (), {"returncode": 0, "stdout": json.dumps(saved)})()
        with patch.object(bridge.subprocess, "run", return_value=result), patch.object(bridge, "_team_list") as remote:
            for mode in ("mcp", "webcodex"):
                with self.assertRaises(bridge.BridgeError) as error:
                    bridge._dispatch("lanhu_auth_status", {"task_session_id": self.task["session_id"], "account_id": "work"}, mode)
                self.assertEqual("requirements_required", error.exception.code)
            remote.assert_not_called()

    def test_completion_needs_real_evidence_and_prevents_repeat_export(self):
        self.pin()
        source = self.root / "Page.kt"
        source.write_text("existing implementation")
        with self.assertRaises(ValueError):
            design_session.record_page_progress(self.task["session_id"], "new", "existing")
        progress = design_session.record_page_progress(self.task["session_id"], "new", "existing", ["Page.kt"], "已核对需求、按钮入口和返回")
        self.assertEqual(64, len(progress["files"][0]["sha256"]))
        frozen = design_session.show_session(self.task["session_id"])
        with patch.object(bridge, "_export_assets") as export:
            with self.assertRaises(bridge.BridgeError) as error:
                bridge._dispatch_for_account("lanhu_export_assets", {"url": URL, "image_id": "new",
                    "confirm_export_permission": True, "convert_to_webp": True}, "mcp", frozen)
            self.assertEqual("page_already_implemented", error.exception.code)
            export.assert_not_called()
        self.assertEqual("existing implementation", source.read_text())

    def test_evidence_cannot_escape_project_and_inputs_reset_only_task_metadata(self):
        self.pin()
        outside = Path(self.temp.name) / "outside.kt"
        outside.write_text("keep")
        (self.root / "link").symlink_to(outside)
        for path in ("../outside.kt", str(outside), "link", "missing.kt"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                design_session.record_page_progress(self.task["session_id"], "new", "existing", [path], "已核对")
        document2 = self.document.with_name("requirements2.md")
        document2.write_text("# Updated requirements", encoding="utf-8")
        changed = design_session.update_session(self.task["session_id"], {"requirements_path": str(document2)})
        self.assertEqual("selecting", changed["stage"])
        self.assertNotIn("scope_snapshot", changed)
        self.assertEqual("keep", outside.read_text())

    def test_read_scope_returns_real_filtered_list_and_progress(self):
        result = bridge._dispatch_for_account("lanhu_get_screens", {"url": URL}, "mcp", self.task)
        self.assertTrue(result["membership_verified"])
        self.assertFalse(result["scope_changed"])
        self.assertEqual(1, result["screen_count"])
        self.assertEqual(2, result["group_screen_count"])

    def test_version_change_invalidates_only_affected_page_progress(self):
        self.task = design_session.update_session(self.task["session_id"], {"board_name": ""}, confirm_inputs=True)
        self.pin()
        source = self.root / "Page.kt"
        source.write_text("page")
        for image in ("new", "other"):
            design_session.record_page_progress(self.task["session_id"], image, "existing", ["Page.kt"], "已核对入口和需求")
        self.images["images"][1]["last_version_num"] = 3
        result = design_session.pin_scope(self.task["session_id"], self.scope(), self.task, accept_changes=True)
        self.assertEqual({"other"}, set(result["page_progress"]))


if __name__ == "__main__":
    unittest.main()
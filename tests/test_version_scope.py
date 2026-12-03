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
                        "save_dir": "app/src/main/res/drawable-xxhdpi", "convert_to_webp": True}, "mcp", frozen)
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
                    "save_dir": "app/src/main/res/drawable-xxhdpi", "convert_to_webp": True}, "mcp", frozen)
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

    def test_export_settings_preserve_progress_and_content_change_requires_review(self):
        self.pin()
        design_session.record_page_progress(self.task["session_id"], "new", "reference", evidence="同页状态")
        updated = design_session.update_session(self.task["session_id"], {
            "webp_quality": 81, "convert_to_webp": False, "image_output_subpath": "/feature/res/drawable-xxhdpi",
        }, confirm_inputs=True)
        self.assertIn("new", updated["page_progress"])
        self.assertIn("scope_snapshot", updated)
        self.document.write_text("# Updated", encoding="utf-8")
        saved = design_session.show_session(self.task["session_id"])
        self.assertEqual("changed", saved["requirements_status"])
        with self.assertRaises(ValueError):
            design_session.record_page_progress(self.task["session_id"], "new", "pending")
        response = type("Result", (), {"returncode": 0, "stdout": json.dumps(saved)})()
        with patch.object(bridge.subprocess, "run", return_value=response), patch.object(bridge, "_team_list") as remote:
            for mode in ("mcp", "webcodex"):
                with self.assertRaisesRegex(bridge.BridgeError, "复核"):
                    bridge._dispatch("lanhu_auth_status", {"task_session_id": saved["session_id"], "account_id": "work"}, mode)
            remote.assert_not_called()
        confirmed = design_session.update_session(saved["session_id"], {"requirements_path": str(self.document)}, confirm_inputs=True)
        self.assertTrue(confirmed["review_pages"])
        self.assertEqual("pending", confirmed["page_progress"]["new"]["status"])
        self.assertEqual("reference", confirmed["page_progress"]["new"]["status_before_review"])
        self.assertEqual("同页状态", confirmed["page_progress"]["new"]["evidence"])
        self.assertEqual(updated["scope_snapshot"], confirmed["scope_snapshot"])
        self.assertNotEqual(updated["requirements_sha256"], confirmed["requirements_sha256"])

    def test_legacy_task_needs_new_digest_before_reusing_progress(self):
        self.pin()
        design_session.record_page_progress(self.task["session_id"], "new", "reference", evidence="同页状态")
        file = design_session._session_path(design_session._sessions_dir(), self.task["session_id"])
        legacy = json.loads(file.read_text())
        del legacy["requirements_sha256"]
        file.write_text(json.dumps(legacy))
        self.assertEqual("unverified", design_session.show_session(self.task["session_id"])["requirements_status"])
        confirmed = design_session.update_session(self.task["session_id"], {"stage": "inputs_confirmed"})
        self.assertTrue(confirmed["review_pages"])
        self.assertEqual("pending", confirmed["page_progress"]["new"]["status"])
        self.assertEqual("reference", confirmed["page_progress"]["new"]["status_before_review"])
        self.assertEqual("同页状态", confirmed["page_progress"]["new"]["evidence"])

    def test_three_annotation_pages_share_layers_and_recheck_version(self):
        frozen = self.pin()
        info = {"width": 375, "height": 812, "latest_version": "v2",
                "versions": [{"id": "v2", "json_url": "https://lanhuapp.com/layers.json"}]}
        layers = {"info": [{"id": str(i), "name": "图层"} for i in range(3)]}

        def api(method, path, **kwargs):
            return {"/api/project/images": self.images, "/api/project/project_sectors": self.sectors,
                    "/api/project/image": info}[path]

        args = {"url": URL, "image_id": "new", "limit": 1}
        with patch.object(bridge, "_api_request", side_effect=api) as requests, patch.object(bridge, "_public_json", return_value=layers) as download:
            for offset in range(3):
                info["versions"][0]["json_url"] = "https://lanhuapp.com/layers.json?signature=" + str(offset)
                page = bridge._dispatch_for_account("lanhu_get_annotations", {**args, "offset": offset}, "mcp", frozen)
                self.assertEqual(str(offset), page["layers"][0]["id"])
            self.assertEqual(1, download.call_count)
            self.assertEqual(3, sum(call.args[1] == "/api/project/image" for call in requests.call_args_list))
            self.images["images"][1]["last_version_num"] = 3
            with self.assertRaisesRegex(bridge.BridgeError, "版本已变化"):
                bridge._dispatch_for_account("lanhu_get_assets", args, "mcp", frozen)
            changed = design_session.pin_scope(self.task["session_id"], self.scope(), self.task, accept_changes=True)
            bridge._dispatch_for_account("lanhu_get_assets", args, "mcp", changed)
            self.assertEqual(2, download.call_count)

    def test_closing_a_pinned_group_checks_each_screen(self):
        session_id = self.task["session_id"]
        self.task = design_session.update_session(session_id, {"board_name": ""}, confirm_inputs=True)
        self.pin()
        design_session.record_page_progress(session_id, "new", "blocked", evidence="等待接口")
        with self.assertRaises(ValueError) as exc:
            design_session.close_session(session_id)
        self.assertIn("领取（阻塞）", str(exc.exception))
        self.assertIn("会员（未记录）", str(exc.exception))
        self.assertEqual("active", design_session.show_session(session_id)["status"])
        source = self.root / "Page.kt"
        source.write_text("page")
        design_session.record_page_progress(session_id, "new", "implemented", [source.name], "已核对入口")
        design_session.record_page_progress(session_id, "other", "reference", evidence="同页状态")
        self.assertEqual("completed", design_session.close_session(session_id)["status"])

    def test_changed_requirements_need_review_before_completion_but_allow_cancellation(self):
        session_id = self.task["session_id"]
        self.pin()
        design_session.record_page_progress(session_id, "new", "reference", evidence="同页状态")
        self.document.write_text("更新后的需求")
        design_session.update_session(session_id, {"requirements_path": str(self.document)}, confirm_inputs=True)
        with self.assertRaisesRegex(ValueError, "领取（待复核）"):
            design_session.close_session(session_id)
        self.assertEqual("cancelled", design_session.close_session(session_id, "cancelled")["status"])

    def test_export_uses_confirmed_directory_and_options_on_both_transports(self):
        subpath = "/feature/src/main/res/drawable-xxhdpi"
        self.task = design_session.update_session(self.task["session_id"], {
            "image_output_subpath": subpath, "webp_quality": 73,
        }, confirm_inputs=True)
        self.assertEqual(str(self.root.resolve() / subpath[1:]), self.task["project"]["image_output_dir"])
        frozen = self.pin()
        args = {"task_session_id": self.task["session_id"], "url": URL, "image_id": "new",
                "save_dir": subpath[1:], "project_id": "android", "convert_to_webp": True}
        with patch.object(bridge, "_export_assets") as export, patch.object(bridge, "_allowed_project_root", return_value=str(self.root)):
            for mode in ("mcp", "webcodex"):
                for change in ({"save_dir": "app/src/main/res/drawable-xxhdpi"},
                               {"webp_quality": 100}, {"convert_to_webp": False}):
                    with self.subTest(mode=mode, change=change), self.assertRaises(bridge.BridgeError) as exc:
                        bridge._dispatch_for_account("lanhu_export_assets", {**args, **change}, mode, frozen)
                    self.assertEqual("task_session_mismatch", exc.exception.code)
                export.assert_not_called()
                bridge._dispatch_for_account("lanhu_export_assets", args, mode, frozen)
                self.assertEqual(subpath[1:], export.call_args.args[2])
                self.assertEqual((True, 73), export.call_args.args[5:7])
                export.reset_mock()

    def test_reassigned_project_blocks_old_task_until_new_root_and_progress_are_reviewed(self):
        session_id = self.task["session_id"]
        frozen = self.pin()
        (self.root / "Page.kt").write_text("page")
        design_session.record_page_progress(session_id, "new", "implemented", ["Page.kt"], "已核对入口")
        other = self.root.with_name("other")
        other.mkdir()
        design_session.design_config.register_android_project("android", other)
        restored = design_session.show_session(session_id)
        self.assertEqual("selecting", restored["stage"])
        self.assertEqual("changed", restored["project_root_status"])
        with patch.object(design_session, "requirements_status", side_effect=AssertionError("列表不读取需求文档")):
            self.assertEqual(restored["stage"], design_session.list_sessions("active")[0]["stage"])
            self.assertEqual(restored["stage"], design_session.environment_status()["active_sessions"][0]["stage"])
        self.assertEqual(str(self.root.resolve()), restored["confirmed_project_root"])
        self.assertNotIn("image_output_dir", restored["project"])
        with self.assertRaisesRegex(ValueError, "根目录"):
            design_session.record_page_progress(session_id, "new", "pending")
        with self.assertRaisesRegex(ValueError, "根目录"):
            design_session.close_session(session_id)

        args = {"task_session_id": session_id, "account_id": "work", "project_id": "android",
                "url": URL, "image_id": "new", "save_dir": "app/src/main/res/drawable-xxhdpi",
                "convert_to_webp": True}
        with patch.object(bridge, "_export_assets") as export:
            for mode in ("mcp", "webcodex"):
                with self.subTest(mode=mode), self.assertRaisesRegex(bridge.BridgeError, "根目录"):
                    bridge._dispatch("lanhu_export_assets", args, mode)
                with self.assertRaisesRegex(bridge.BridgeError, "根目录"):
                    bridge._dispatch_for_account("lanhu_export_assets", args, mode, frozen)
            export.assert_not_called()
        with self.assertRaisesRegex(ValueError, "根目录"):
            design_session.update_session(session_id, {"stage": "inputs_confirmed"})
        with self.assertRaisesRegex(ValueError, "根目录"):
            design_session.update_session(session_id, {"project_id": "android"}, confirm_inputs=True,
                                          expected_project_root=str(self.root.resolve()))
        confirmed = design_session.update_session(session_id, {"project_id": "android"}, confirm_inputs=True,
                                                  expected_session=restored, expected_project_root=str(other.resolve()))
        self.assertEqual("current", confirmed["project_root_status"])
        self.assertEqual(confirmed["stage"], design_session.list_sessions("active")[0]["stage"])
        self.assertEqual(str(other.resolve()), confirmed["confirmed_project_root"])
        self.assertTrue(confirmed["review_pages"])
        self.assertEqual("pending", confirmed["page_progress"]["new"]["status"])
        self.assertEqual("implemented", confirmed["page_progress"]["new"]["status_before_review"])

    def test_legacy_session_requires_root_confirmation_before_reusing_progress(self):
        session_id = self.task["session_id"]
        self.pin()
        design_session.record_page_progress(session_id, "new", "reference", evidence="同页状态")
        path = design_session.design_config.design_home() / "sessions" / (session_id + ".json")
        legacy = json.loads(path.read_bytes())
        del legacy["confirmed_project_root"]
        path.write_text(json.dumps(legacy))
        before = path.read_bytes()
        self.assertEqual("unverified", design_session.show_session(session_id)["project_root_status"])
        self.assertEqual("selecting", design_session.list_sessions("active")[0]["stage"])
        self.assertEqual(before, path.read_bytes())
        with self.assertRaisesRegex(ValueError, "根目录"):
            design_session.close_session(session_id)
        updated = design_session.update_session(session_id, {"project_id": "android"}, confirm_inputs=True,
                                                expected_project_root=str(self.root.resolve()))
        self.assertTrue(updated["review_pages"])
        self.assertEqual("pending", updated["page_progress"]["new"]["status"])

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
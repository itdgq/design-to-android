import json
from io import StringIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import design_form as form


class DesignFormTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name).resolve()
        self.env = patch.dict(os.environ, {
            "DESIGN_TO_ANDROID_HOME": str(self.home / "home"),
            "LANHU_COOKIE_FILE": str(self.home / "legacy-cookie"),
            "CODEX_HOME": str(self.home / "codex"),
        })
        self.env.start()
        self.root = self.home / "android"
        self.root.mkdir()
        self.config = self.home / "codex/config.toml"
        self.config.parent.mkdir()
        self.mcp_header = ('[mcp_servers.lanhu_design]\nargs = '
                           + json.dumps([str(form.ROOT / 'providers/lanhu/bridge.py')]) + '\n')
        self.config.write_text(self.mcp_header + 'env = { LANHU_ALLOWED_PROJECT_ROOTS = '
                               + json.dumps(str(self.root)) + ' }\n')
        os.environ["LANHU_ALLOWED_PROJECT_ROOTS"] = str(self.root)
        (self.home / "legacy-cookie").write_text("测试占位，不读取内容")
        form.design_config.register_android_project("android", self.root, set_default=True)
        self.snapshot = form.design_session.create_session()
        self.session_file = form.design_config.design_home() / "sessions" / (self.snapshot["session_id"] + ".json")
        self.original = self.session_file.read_bytes()
        self.document = self.home / "需求文档 A.md"
        self.document.write_text("# 需求", encoding="utf-8")
        self.content = {
            "project_name": "项目 A",
            "account_id": "legacy-default", "project_id": "android",
            "01_android_project_root": str(self.root),
            "02_image_output_path": "/app/src/main/res/drawable-xxhdpi",
            "03_convert_to_webp": True, "04_webp_quality": "100",
            "05_design_url": "https://lanhuapp.com/web/#/item/project/stage?pid=test",
            "08_requirements_path": str(self.document),
            "06_group_name": "分组", "07_board_name": "画板",
        }

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def test_defaults_and_prepare_have_no_remote_or_task_writes(self):
        with patch.object(form.bridge, "_open_request", side_effect=AssertionError("不允许远程请求")):
            _, payload = form.prepare_form(self.snapshot["session_id"])
        self.assertEqual(payload["accounts"][0]["label"], "旧版默认账号")
        self.assertTrue(payload["defaults"]["convert_to_webp"])
        self.assertEqual(payload["defaults"]["webp_quality"], 100)
        self.assertEqual(self.original, self.session_file.read_bytes())
        self.assertFalse((self.root / "app").exists())

    def test_submit_confirms_atomically_without_remote_or_output_directory(self):
        with patch.object(form.bridge, "_open_request", side_effect=AssertionError("不允许远程请求")):
            result = form.validate_submission(self.content, self.snapshot)
        self.assertEqual(result["status"], "accepted")
        self.assertTrue(result["inputs_confirmed"])
        session = form.design_session.show_session(self.snapshot["session_id"])
        self.assertEqual(session["stage"], "inputs_confirmed")
        self.assertEqual(session["board_name"], "画板")
        self.assertEqual(session["requirements_path"], self.content["08_requirements_path"])
        self.assertFalse((self.root / "app").exists())
        self.assertNotIn("image_output_path", json.loads(self.session_file.read_text()))

    def test_preview_does_not_confirm(self):
        result = form.validate_submission(self.content, self.snapshot, preview=True)
        self.assertEqual(result["status"], "accepted")
        self.assertFalse(result["inputs_confirmed"])
        self.assertEqual(self.original, self.session_file.read_bytes())

    def test_bad_fields_remain_editable_without_saving(self):
        changes = [
            ("project_name", ""), ("project_name", "x" * 81),
            ("05_design_url", "https://figma.com/test"),
            ("05_design_url", "https://lanhuapp.com/?token=secret"),
            ("02_image_output_path", "/../outside"),
            ("04_webp_quality", "101"), ("03_convert_to_webp", "true"),
            ("06_group_name", ""),
            ("08_requirements_path", ""),
            ("08_requirements_path", "http://docs.example.com/version"),
            ("08_requirements_path", "https://docs.example.com/?token=secret"),
            ("08_requirements_path", "relative.md"),
            ("08_requirements_path", str(self.home / "missing.pdf")),
            ("08_requirements_path", str(self.root)),
            ("account_id", "missing"),
            ("01_android_project_root", str(self.home / "missing-project")),
        ]
        for key, value in changes:
            with self.subTest(field=key):
                content = {**self.content, key: value}
                result = form.validate_submission(content, self.snapshot)
                self.assertEqual(result["status"], "invalid_submission")
                self.assertTrue(result["errors"])
                self.assertEqual(self.original, self.session_file.read_bytes())
        self.assertEqual(form.validate_submission({}, self.snapshot)["status"], "invalid_submission")
        self.assertEqual(form.validate_submission(None, self.snapshot)["status"], "invalid_submission")

    def test_symlink_path_and_revoked_project_rejected(self):
        outside = self.home / "outside"
        outside.mkdir()
        (self.root / "link").symlink_to(outside)
        content = {**self.content, "02_image_output_path": "/link/images"}
        self.assertEqual(form.validate_submission(content, self.snapshot)["status"], "invalid_submission")
        self.config.write_text(self.mcp_header + 'env = { LANHU_ALLOWED_PROJECT_ROOTS = "" }\n')
        with patch.dict(os.environ, {"LANHU_ALLOWED_PROJECT_ROOTS": ""}):
            self.assertEqual(form.validate_submission(self.content, self.snapshot)["status"], "invalid_submission")
        self.assertEqual(self.original, self.session_file.read_bytes())

    def test_changed_or_closed_session_is_not_overwritten(self):
        form.design_session.update_session(self.snapshot["session_id"], {"webp_quality": 80})
        result = form.validate_submission(self.content, self.snapshot)
        self.assertEqual(result["status"], "invalid_submission")
        self.assertEqual(form.design_session.show_session(self.snapshot["session_id"])["webp_quality"], 80)
        form.design_session.close_session(self.snapshot["session_id"], "cancelled")
        self.assertEqual(form.validate_submission(self.content, self.snapshot)["status"], "invalid_submission")

    def test_cancel_decline_timeout_and_launch_error_do_not_confirm(self):
        for status in ["cancelled", "declined", "timeout", "unavailable"]:
            with self.subTest(status=status), patch.object(form, "run_window", return_value={"status": status}):
                result = form.collect_task_inputs(self.snapshot["session_id"])
                self.assertEqual(result["status"], status)
                self.assertEqual(self.original, self.session_file.read_bytes())
        with patch.object(form, "run_window", side_effect=OSError("不允许启动")):
            self.assertEqual(form.collect_task_inputs(self.snapshot["session_id"])["status"], "unavailable")

    def test_allowlist_read_is_scoped_and_supports_env_table(self):
        self.assertEqual(form.configured_allowlist(), str(self.root))
        self.config.write_text('[mcp_servers.other]\nenv = { LANHU_ALLOWED_PROJECT_ROOTS = "/wrong" }\n'
                               + self.mcp_header + '[mcp_servers.lanhu_design.env]\nLANHU_ALLOWED_PROJECT_ROOTS = '
                               + json.dumps(str(self.root)) + '\n')
        self.assertEqual(form.configured_allowlist(), str(self.root))
        self.config.write_text('[mcp_servers.other]\nenv = { LANHU_ALLOWED_PROJECT_ROOTS = "/wrong" }\n')
        with self.assertRaises(ValueError):
            form.configured_allowlist()

    def test_optional_page_selects_whole_group_and_is_remembered(self):
        content = {**self.content, "07_board_name": "", "02_image_output_path": "/assets/custom"}
        result = form.validate_submission(content, self.snapshot)
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(result["scope"], "group")
        self.assertEqual(result["board_name"], "")
        self.assertEqual(result["save_dir"], "assets/custom")
        saved = form.load_preferences()
        self.assertEqual(saved["image_output_subpath"], "/assets/custom")
        self.assertEqual(saved["project_root"], str(self.root))
        self.assertEqual(saved["requirements_path"], self.content["08_requirements_path"])
        next_task = form.design_session.create_session()
        _, payload = form.prepare_form(next_task["session_id"])
        self.assertEqual(payload["defaults"]["group_name"], "分组")
        self.assertEqual(payload["defaults"]["requirements_path"], self.content["08_requirements_path"])
        self.assertEqual(payload["defaults"]["board_name"], "")
        self.assertEqual(payload["defaults"]["image_output_subpath"], "/assets/custom")
        self.assertFalse((self.root / "assets").exists())

    def test_relative_path_does_not_change_when_root_changes(self):
        other = self.home / "other"
        other.mkdir()
        first, subpath = form.output_path(self.root, "/assets/images")
        second, same_subpath = form.output_path(other, subpath)
        self.assertEqual(subpath, same_subpath)
        self.assertEqual(second, str(other / "assets/images"))
        self.assertNotEqual(first, second)

    def test_hints_are_not_automatic_input_or_saved_before_submit(self):
        _, payload = form.prepare_form(self.snapshot["session_id"])
        self.assertEqual(payload["defaults"]["project_root"], "")
        self.assertEqual(payload["defaults"]["image_output_subpath"], "")
        self.assertFalse(form.preferences_path().exists())

    def test_cookie_update_is_local_not_echoed_or_remembered(self):
        secret = "session=fixture-session; user_token=fixture-token; other=unused"
        result = form.validate_submission({**self.content, "cookie_input": secret}, self.snapshot)
        self.assertEqual(result["status"], "accepted")
        self.assertTrue(result["cookie_updated"])
        self.assertEqual((self.home / "legacy-cookie").read_text(), "session=fixture-session; user_token=fixture-token")
        for value in (json.dumps(result), form.preferences_path().read_text(), self.session_file.read_text()):
            self.assertNotIn("fixture-session", value)
            self.assertNotIn("fixture-token", value)
            self.assertNotIn("cookie_input", value)

    def test_bad_cookie_and_preview_never_write_credentials(self):
        target = self.home / "legacy-cookie"
        old = target.read_bytes()
        invalid = form.validate_submission({**self.content, "cookie_input": "unusable-secret"}, self.snapshot)
        self.assertEqual(invalid["status"], "invalid_submission")
        self.assertNotIn("unusable-secret", json.dumps(invalid))
        preview = form.validate_submission({**self.content, "cookie_input": "session=fixture; user_token=fixture"}, self.snapshot, preview=True)
        self.assertEqual(preview["status"], "accepted")
        self.assertFalse(preview["cookie_updated"])
        self.assertEqual(target.read_bytes(), old)
        self.assertEqual(self.session_file.read_bytes(), self.original)

    def test_cookie_save_failure_prevents_confirmation(self):
        with patch.object(form.import_cookie, "save_existing_account_cookie", side_effect=OSError("写入失败")):
            result = form.validate_submission({**self.content, "cookie_input": "session=fixture; user_token=fixture"}, self.snapshot)
        self.assertEqual(result["status"], "invalid_submission")
        self.assertEqual(self.session_file.read_bytes(), self.original)

    def pipe_helper(self, body):
        path = self.home / "fake-window"
        path.write_text("#!/usr/bin/python3\nimport sys,json,time\nconfig=json.loads(input())\n"
                        "print(json.dumps({'action':'ready'}),flush=True)\n" + body)
        path.chmod(0o700)
        return path

    def test_pipe_waits_then_rejects_and_accepts_in_same_execution(self):
        helper = self.pipe_helper(
            "print(json.dumps({'action':'submit','content':{}}),flush=True)\n"
            "assert json.loads(input())['status']=='invalid_submission'\n"
            "print(json.dumps({'action':'submit','content':config['content']}),flush=True)\n"
            "assert json.loads(input())['status']=='accepted'\n")
        with patch.object(form, "build_helper", return_value=helper), patch.object(form.sys, "platform", "darwin"):
            result = form.run_window({"content": self.content},
                                     lambda value: form.validate_submission(value, self.snapshot), timeout=5)
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(form.design_session.show_session(self.snapshot["session_id"])["stage"], "inputs_confirmed")

    def test_pipe_cancel_and_timeout_stop_without_confirmation(self):
        for body, status, timeout in [
            ("print(json.dumps({'action':'cancel'}),flush=True)\n", "cancelled", 5),
            ("time.sleep(5)\n", "timeout", 0.1),
        ]:
            with self.subTest(status=status):
                helper = self.pipe_helper(body)
                with patch.object(form, "build_helper", return_value=helper), patch.object(form.sys, "platform", "darwin"):
                    result = form.run_window({}, lambda value: self.fail("未提交不能校验"), timeout=timeout)
                self.assertEqual(result["status"], status)
                self.assertEqual(self.session_file.read_bytes(), self.original)

    def test_quality_zero_and_disabled_webp_selection_are_remembered(self):
        content = {**self.content, "03_convert_to_webp": False, "04_webp_quality": 0}
        result = form.validate_submission(content, self.snapshot)
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(result["webp_quality"], 0)
        next_task = form.design_session.create_session()
        _, payload = form.prepare_form(next_task["session_id"])
        self.assertEqual(payload["defaults"]["webp_quality"], 0)
        self.assertFalse(payload["defaults"]["convert_to_webp"])
        self.assertEqual(form.bridge._validate_webp_options({"convert_to_webp": True, "webp_quality": 0}), (True, 0))

    def test_explicit_draft_account_survives_saved_defaults_project_selection_and_submit(self):
        self.assertEqual("accepted", form.validate_submission(self.content, self.snapshot)["status"])
        cookie_file = form.design_config.register_lanhu_account("work", "工作账号")
        draft = form.design_session.create_session()
        _, implicit = form.prepare_form(draft["session_id"])
        self.assertEqual("legacy-default", implicit["defaults"]["account_id"])

        reused = form.design_session.create_session(account_id="work", reuse_empty=True)
        self.assertNotEqual(draft["session_id"], reused["session_id"])
        self.assertEqual(draft["session_id"], form.design_session.create_session(reuse_empty=True)["session_id"])
        self.assertEqual(reused["session_id"], form.design_session.create_session(account_id="work", reuse_empty=True)["session_id"])
        snapshot, payload = form.prepare_form(reused["session_id"])
        self.assertEqual("work", payload["defaults"]["account_id"])
        self.assertTrue(payload["cookie_required"])
        project = payload["projects"][0]
        self.assertEqual("work", project["values"]["account_id"])
        self.assertTrue(project["cookie_required"])
        self.assertEqual("invalid_submission", form.validate_submission(self.content, snapshot)["status"])
        cookie_file.write_text("fixture")
        chosen = {**self.content, "account_id": project["values"]["account_id"]}
        self.assertEqual("accepted", form.validate_submission(chosen, snapshot)["status"])
        self.assertEqual("work", form.design_session.show_session(reused["session_id"])["account_id"])

    def test_explicit_account_update_on_empty_draft_overrides_last_settings(self):
        self.assertEqual("accepted", form.validate_submission(self.content, self.snapshot)["status"])
        form.design_config.register_lanhu_account("work", "工作账号")
        draft = form.design_session.create_session()
        form.design_session.update_session(draft["session_id"], {"account_id": "work"})
        _, payload = form.prepare_form(draft["session_id"])
        self.assertEqual("work", payload["defaults"]["account_id"])

    def test_project_and_webp_options_on_empty_draft_override_last_project(self):
        self.assertEqual("accepted", form.validate_submission(self.content, self.snapshot)["status"])
        other = self.home / "android_b"
        other.mkdir()
        form.design_config.register_android_project("android_b", other)
        draft = form.design_session.create_session(project_id="android_b", convert_to_webp=False, webp_quality=0)
        _, payload = form.prepare_form(draft["session_id"])
        defaults = payload["defaults"]
        self.assertEqual("android_b", defaults["project_id"])
        self.assertEqual("android_b", defaults["project_name"])
        self.assertEqual(str(other), defaults["project_root"])
        self.assertFalse(defaults.get("design_url"))
        self.assertFalse(defaults.get("requirements_path"))
        for values in [defaults] + [project["values"] for project in payload["projects"]]:
            self.assertFalse(values["convert_to_webp"])
            self.assertEqual(0, values["webp_quality"])

    def test_explicit_webp_default_is_distinct_from_omitting_it_on_cli(self):
        content = {**self.content, "03_convert_to_webp": False, "04_webp_quality": 37}
        self.assertEqual("accepted", form.validate_submission(content, self.snapshot)["status"])
        drafts = []
        for flags, expected in (([], (False, 37)), (["--convert-to-webp", "true"], (True, 37)),
                                (["--webp-quality", "100"], (False, 100))):
            with self.subTest(flags=flags), patch("sys.stdout", new_callable=StringIO) as output:
                self.assertEqual(0, form.design_session.main(["start", *flags]))
                session_id = json.loads(output.getvalue())["session_id"]
                drafts.append((session_id, flags, expected))
        for session_id, flags, expected in drafts:
            with self.subTest(reuse=flags), patch("sys.stdout", new_callable=StringIO) as output:
                self.assertEqual(0, form.design_session.main(["start", "--reuse-empty", *flags]))
                self.assertEqual(session_id, json.loads(output.getvalue())["session_id"])
                _, payload = form.prepare_form(session_id)
                values = payload["defaults"]
                self.assertEqual(expected, (values["convert_to_webp"], values["webp_quality"]))

    def test_cookie_label_state_uses_local_presence_without_reading_cookie(self):
        _, payload = form.prepare_form(self.snapshot["session_id"])
        self.assertFalse(payload["cookie_required"])
        cookie_file = form.design_config.register_lanhu_account("missing_cookie", "蓝湖账号")
        form.design_session.update_session(self.snapshot["session_id"], {"account_id": "missing_cookie", "group_name": "分组"})
        _, payload = form.prepare_form(self.snapshot["session_id"])
        self.assertTrue(payload["cookie_required"])
        self.assertFalse(cookie_file.exists())

    def test_first_use_only_creates_credentials_after_valid_confirmation(self):
        (self.home / "legacy-cookie").unlink()
        first = form.design_session.create_session()
        snapshot, payload = form.prepare_form(first["session_id"])
        self.assertTrue(payload["cookie_required"])
        self.assertEqual(payload["defaults"]["account_id"], "default")
        self.assertEqual(form.design_config.load_lanhu_accounts(), [])
        content = {**self.content, "account_id": "default"}
        self.assertEqual(form.validate_submission(content, snapshot)["status"], "invalid_submission")
        content["cookie_input"] = "session=fixture-first; user_token=fixture-first"
        preview = form.validate_submission(content, snapshot, preview=True)
        self.assertEqual(preview["status"], "accepted")
        self.assertEqual(form.design_config.load_lanhu_accounts(), [])
        result = form.validate_submission(content, snapshot)
        self.assertEqual(result["status"], "accepted")
        self.assertTrue(result["cookie_updated"])
        _, reopened = form.prepare_form(first["session_id"])
        self.assertFalse(reopened["cookie_required"])
        self.assertNotIn("fixture-first", json.dumps(reopened))

    def test_project_profiles_keep_all_fields_separate(self):
        a = {**self.content, "project_name": "河马畅听", "06_group_name": "河马分组", "04_webp_quality": 0}
        self.assertEqual(form.validate_submission(a, self.snapshot)["status"], "accepted")
        other_root = self.home / "android-b"
        other_root.mkdir()
        form.design_config.register_android_project("android_b", other_root)
        os.environ["LANHU_ALLOWED_PROJECT_ROOTS"] = os.pathsep.join((str(self.root), str(other_root)))
        self.config.write_text(self.mcp_header + "env = { LANHU_ALLOWED_PROJECT_ROOTS = "
                               + json.dumps(os.environ["LANHU_ALLOWED_PROJECT_ROOTS"]) + " }\n")
        next_task = form.design_session.create_session()
        document_b = self.home / "requirements-b.txt"
        document_b.write_text("项目 B 的需求", encoding="utf-8")
        b = {**self.content, "project_name": "鲸鱼畅听", "01_android_project_root": str(other_root),
             "02_image_output_path": "/assets/b", "05_design_url": "https://lanhuapp.com/web/#/item/project/stage?pid=b",
             "08_requirements_path": str(document_b), "06_group_name": "鲸鱼分组", "07_board_name": "", "03_convert_to_webp": False, "04_webp_quality": 37}
        self.assertEqual(form.validate_submission(b, next_task)["status"], "accepted")
        fresh = form.design_session.create_session()
        _, payload = form.prepare_form(fresh["session_id"])
        options = {x["id"]: x["values"] for x in payload["projects"]}
        self.assertEqual(options["android"]["project_name"], "河马畅听")
        self.assertEqual(options["android"]["group_name"], "河马分组")
        self.assertEqual(options["android"]["webp_quality"], 0)
        self.assertEqual(options["android_b"]["project_root"], str(other_root))
        self.assertEqual(options["android_b"]["image_output_subpath"], "/assets/b")
        self.assertEqual(options["android_b"]["design_url"], b["05_design_url"])
        self.assertEqual(options["android_b"]["group_name"], "鲸鱼分组")
        self.assertEqual(options["android_b"]["requirements_path"], str(document_b))
        self.assertEqual(options["android"]["requirements_path"], self.content["08_requirements_path"])
        self.assertEqual(options["android_b"]["board_name"], "")
        self.assertFalse(options["android_b"]["convert_to_webp"])
        self.assertEqual(options["android_b"]["webp_quality"], 37)
        # 恢复已有任务时，不能被另一个项目最后保存的值覆盖。
        _, resumed_a = form.prepare_form(self.snapshot["session_id"])
        self.assertEqual(resumed_a["defaults"]["project_name"], "河马畅听")
        self.assertEqual(resumed_a["defaults"]["group_name"], "河马分组")
        self.assertEqual(resumed_a["defaults"]["requirements_path"], self.content["08_requirements_path"])
        self.assertEqual("android_b", payload["defaults"]["project_id"])
        form.design_session.update_session(fresh["session_id"], {"project_id": "android", "webp_quality": 100})
        reused = form.design_session.create_session(project_id="android", webp_quality=100, reuse_empty=True)
        self.assertEqual(fresh["session_id"], reused["session_id"])
        _, updated = form.prepare_form(reused["session_id"])
        self.assertEqual("河马畅听", updated["defaults"]["project_name"])
        self.assertEqual(str(self.root), updated["defaults"]["project_root"])
        self.assertEqual("河马分组", updated["defaults"]["group_name"])
        self.assertEqual(100, updated["defaults"]["webp_quality"])

    def test_manual_project_name_and_field_edits_are_saved_without_renaming_registry(self):
        result = form.validate_submission({**self.content, "project_name": "手动改名", "06_group_name": "手动改组"}, self.snapshot)
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(result["project_name"], "手动改名")
        self.assertEqual(form.design_config.load_android_projects()[0]["project_id"], "android")
        profile = form.load_project_profiles()["android"]
        self.assertEqual(profile["project_name"], "手动改名")
        self.assertEqual(profile["group_name"], "手动改组")

    def test_new_project_is_registered_on_confirm_and_listed_on_reopen(self):
        new_root = self.home / "haimachangting"
        new_root.mkdir()
        new_session = form.design_session.create_session()
        content = {**self.content, "project_name": "海马畅听", "01_android_project_root": str(new_root)}
        before = self.config.read_bytes()
        preview = form.validate_submission(content, new_session, preview=True)
        self.assertEqual(preview["status"], "accepted")
        self.assertEqual(before, self.config.read_bytes())
        self.assertEqual(len(form.design_config.load_android_projects()), 1)
        self.assertEqual(form.design_session.show_session(new_session["session_id"])["stage"], "selecting")
        result = form.validate_submission(content, new_session)
        self.assertEqual(result["status"], "accepted")
        self.assertTrue(result["project_registered"])
        self.assertEqual(result["project_id"], "haimachangting")
        projects = form.design_config.load_android_projects()
        self.assertEqual(len(projects), 2)
        self.assertTrue(next(item for item in projects if item["project_id"] == "android")["is_default"])
        self.assertIn(str(new_root), form.configured_allowlist())
        next_task = form.design_session.create_session()
        _, payload = form.prepare_form(next_task["session_id"])
        self.assertEqual(next(item for item in payload["projects"] if item["id"] == "haimachangting")["values"]["project_name"], "海马畅听")
        self.assertFalse((new_root / "app").exists())

    def test_new_project_invalid_input_and_stale_session_have_no_registration(self):
        new_root = self.home / "new-android"
        new_root.mkdir()
        new_session = form.design_session.create_session()
        content = {**self.content, "project_name": "新项目", "01_android_project_root": str(new_root)}
        before = self.config.read_bytes()
        invalid = form.validate_submission({**content, "08_requirements_path": ""}, new_session)
        self.assertEqual(invalid["status"], "invalid_submission")
        self.assertEqual(before, self.config.read_bytes())
        self.assertEqual(len(form.design_config.load_android_projects()), 1)
        form.design_session.update_session(new_session["session_id"], {"webp_quality": 50})
        stale = form.validate_submission(content, new_session)
        self.assertEqual(stale["status"], "invalid_submission")
        self.assertEqual(before, self.config.read_bytes())
        self.assertEqual(len(form.design_config.load_android_projects()), 1)

    def test_form_cli_keeps_single_json_result_after_registering_or_removing_project(self):
        project = self.home / "new-project"
        project.mkdir()
        content = {**self.content, "project_name": "新项目", "01_android_project_root": str(project)}
        def submit(payload, validate, **kwargs):
            return validate(content)
        def remove(payload, validate, on_remove_project, **kwargs):
            result = on_remove_project("new-project", str(project))
            self.assertEqual("project_removed", result["status"])
            return {"status": "cancelled"}

        for action, status in ((submit, "accepted"), (remove, "cancelled")):
            args = ["design_form.py", "--session-id", self.snapshot["session_id"]]
            with patch.object(form, "run_window", side_effect=action), patch.object(form.sys, "argv", args):
                with patch("sys.stdout", new_callable=StringIO) as stdout, patch("sys.stderr", new_callable=StringIO) as stderr:
                    self.assertEqual(0, form.main())
            self.assertEqual(status, json.loads(stdout.getvalue())["status"])
            self.assertIn("allowlist", stderr.getvalue())

    def test_new_project_and_credentials_roll_back_if_session_save_fails(self):
        project = self.home / "new-project"
        project.mkdir()
        (self.home / "legacy-cookie").unlink()
        content = {**self.content, "project_name": "新项目", "01_android_project_root": str(project),
                   "account_id": "default", "cookie_input": "session=fixture; user_token=fixture"}
        registry = form.design_config.projects_file()
        before = {p: p.read_bytes() for p in (self.config, registry, self.session_file)}
        save = form.design_session._write_session

        def fail_after_replace(directory, session):
            save(directory, session)
            raise OSError("模拟任务落盘失败")

        with patch.object(form.design_session, "_write_session", side_effect=fail_after_replace):
            result = form.validate_submission(content, self.snapshot)
        self.assertEqual("invalid_submission", result["status"])
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertFalse(form.design_config.accounts_file().exists())
        self.assertFalse(list(form.design_config.design_home().rglob("cookie")))
        self.assertFalse(form.preferences_path().exists())
        self.assertEqual("accepted", form.validate_submission(content, self.snapshot)["status"])

    def test_remove_saved_project_clears_only_its_settings_and_allowlist(self):
        other = self.home / "haimachangting"
        other.mkdir()
        form.design_config.register_android_project("haimachangting", other)
        allowed = os.pathsep.join((str(self.root), str(other)))
        self.config.write_text(self.mcp_header + 'env = { LANHU_ALLOWED_PROJECT_ROOTS = '
                               + json.dumps(allowed) + ' }\n')
        self.assertEqual(form.validate_submission(self.content, self.snapshot)["status"], "accepted")
        other_task = form.design_session.create_session()
        content = {**self.content, "project_name": "海马畅听",
                   "01_android_project_root": str(other), "06_group_name": "海马分组"}
        self.assertEqual(form.validate_submission(content, other_task)["status"], "accepted")
        self.assertEqual(form.load_preferences()["project_id"], "haimachangting")
        removal_task = form.design_session.create_session()
        deleted = form.remove_saved_project("haimachangting", str(other), removal_task)
        self.assertEqual(deleted["status"], "project_removed")
        self.assertEqual([x["project_id"] for x in form.design_config.load_android_projects()], ["android"])
        self.assertEqual(form.configured_allowlist(), str(self.root))
        self.assertTrue(self.root.is_dir())
        self.assertTrue(other.is_dir())
        self.assertFalse((other / "app").exists())
        self.assertNotIn("haimachangting", form.load_project_profiles())
        self.assertEqual(form.load_project_profiles()["android"]["project_name"], "项目 A")
        self.assertEqual(form.load_preferences()["project_id"], "android")
        self.assertEqual(form.design_session.show_session(removal_task["session_id"])["stage"], "selecting")

    def test_cli_removal_clears_last_project_and_rejects_its_open_form(self):
        from scripts import manage_projects
        self.assertEqual("accepted", form.validate_submission(self.content, self.snapshot)["status"])
        other = self.home / "other"
        other.mkdir()
        (other / "Page.kt").write_text("page")
        task = form.design_session.create_session()
        content = {**self.content, "project_name": "其他工程", "01_android_project_root": str(other)}
        self.assertEqual("accepted", form.validate_submission(content, task)["status"])
        draft = form.design_session.create_session()
        opened, payload = form.prepare_form(draft["session_id"])
        self.assertEqual(str(other), payload["defaults"]["project_root"])

        self.assertEqual(0, manage_projects.main(["remove", "--id", "other"]))
        self.assertEqual("android", form.load_preferences()["project_id"])
        self.assertNotIn("other", form.load_project_profiles())
        self.assertEqual("invalid_submission", form.validate_submission(content, opened)["status"])
        _, reopened = form.prepare_form(draft["session_id"])
        self.assertEqual(str(self.root), reopened["defaults"]["project_root"])
        self.assertEqual(str(self.root), form.configured_allowlist())
        self.assertEqual("page", (other / "Page.kt").read_text())

        # 旧版命令行可能只移除了登记，仍留下最后一次表单设置。
        form.design_config._write_json(form.preferences_path(), {"project_id": "other", "project_root": str(other)})
        _, legacy = form.prepare_form(draft["session_id"])
        self.assertEqual("", legacy["defaults"]["project_root"])

    def test_remove_default_project_keeps_other_project_and_fallback(self):
        other = self.home / "another"
        other.mkdir()
        form.design_config.register_android_project("another", other)
        allowed = os.pathsep.join((str(self.root), str(other)))
        self.config.write_text(self.mcp_header + 'env = { LANHU_ALLOWED_PROJECT_ROOTS = '
                               + json.dumps(allowed) + ' }\n')
        deleted = form.remove_saved_project("android", str(self.root), self.snapshot)
        self.assertEqual(deleted["status"], "project_removed")
        self.assertEqual(form.design_config.default_android_project(), "another")
        self.assertEqual(form.configured_allowlist(), str(other))
        self.assertTrue(self.root.is_dir())
        self.assertTrue(other.is_dir())

    def test_remove_rejects_preview_wrong_root_and_stale_session(self):
        other = self.home / "another"
        other.mkdir()
        form.design_config.register_android_project("another", other)
        allowed = os.pathsep.join((str(self.root), str(other)))
        self.config.write_text(self.mcp_header + 'env = { LANHU_ALLOWED_PROJECT_ROOTS = '
                               + json.dumps(allowed) + ' }\n')
        original = self.config.read_bytes()
        self.assertEqual(form.remove_saved_project("another", str(other), self.snapshot, preview=True)["status"], "invalid_submission")
        self.assertEqual(form.remove_saved_project("another", str(self.root), self.snapshot)["status"], "invalid_submission")
        form.design_session.update_session(self.snapshot["session_id"], {"webp_quality": 90})
        self.assertEqual(form.remove_saved_project("another", str(other), self.snapshot)["status"], "invalid_submission")
        self.assertEqual(original, self.config.read_bytes())
        self.assertEqual(len(form.design_config.load_android_projects()), 2)

    def test_popup_remove_roundtrip_does_not_confirm_session(self):
        other = self.home / "remove-me"
        other.mkdir()
        form.design_config.register_android_project("remove_me", other)
        self.config.write_text(self.mcp_header + 'env = { LANHU_ALLOWED_PROJECT_ROOTS = '
                               + json.dumps(os.pathsep.join((str(self.root), str(other)))) + ' }\n')
        helper = self.pipe_helper(
            "print(json.dumps({'action':'remove_project','project_id':'remove_me','project_root':config['root']}),flush=True)\n"
            "assert json.loads(input())['status']=='project_removed'\n"
            "print(json.dumps({'action':'cancel'}),flush=True)\n")
        with patch.object(form, "build_helper", return_value=helper), patch.object(form.sys, "platform", "darwin"):
            result = form.run_window({"root": str(other)}, lambda _: self.fail("不应提交"),
                timeout=5, on_remove_project=lambda project_id, root:
                    form.remove_saved_project(project_id, root, self.snapshot))
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(self.original, self.session_file.read_bytes())
        self.assertEqual(form.configured_allowlist(), str(self.root))
        self.assertTrue(other.is_dir())

    def test_shared_project_root_keeps_authorization_until_last_registration(self):
        form.design_config.register_android_project("same_root", self.root)
        deleted = form.remove_saved_project("same_root", str(self.root), self.snapshot)
        self.assertEqual(deleted["status"], "project_removed")
        self.assertEqual(form.configured_allowlist(), str(self.root))
        self.assertEqual([item["project_id"] for item in form.design_config.load_android_projects()], ["android"])

    def test_shared_root_uses_selected_alias_and_keeps_working_after_window_removal(self):
        form.design_config.register_android_project("same_root", self.root)
        snapshot, payload = form.prepare_form(self.snapshot["session_id"])
        alias = next(item for item in payload["projects"] if item["id"] == "same_root")
        content = {**self.content, "selected_project_id": alias["values"]["project_id"]}
        self.assertEqual("invalid_submission", form.validate_submission(self.content, snapshot, preview=True)["status"])
        preview = form.validate_submission(content, snapshot, preview=True)
        self.assertEqual("accepted", preview["status"])
        self.assertEqual("same_root", preview["project_id"])

        removed = form.remove_saved_project("android", str(self.root), snapshot)
        self.assertEqual("project_removed", removed["status"])
        stale = {**content, "selected_project_id": "android"}
        self.assertEqual("invalid_submission", form.validate_submission(stale, snapshot)["status"])
        manual = form.validate_submission(self.content, snapshot, preview=True)
        self.assertEqual("accepted", manual["status"])
        self.assertEqual("same_root", manual["project_id"])
        result = form.validate_submission(content, snapshot)
        self.assertEqual("accepted", result["status"])
        self.assertEqual("same_root", result["project_id"])
        self.assertEqual(str(self.root), form.configured_allowlist())

    def test_registered_project_without_current_authorization_still_visible_to_delete(self):
        other = self.home / "unauthorized"
        other.mkdir()
        form.design_config.register_android_project("unauthorized", other)
        _, payload = form.prepare_form(self.snapshot["session_id"])
        self.assertIn("unauthorized", {item["id"] for item in payload["projects"]})
        deleted = form.remove_saved_project("unauthorized", str(other), self.snapshot)
        self.assertEqual(deleted["status"], "project_removed")
        self.assertEqual(form.configured_allowlist(), str(self.root))
        self.assertTrue(other.is_dir())

    def test_legacy_preferences_are_project_options_without_migration_writes(self):
        legacy = {"project_id": "android", "project_root": str(self.root), "design_url": self.content["05_design_url"],
        "requirements_url": "https://docs.example.com/requirements",
                  "group_name": "旧版分组", "board_name": "旧版页面", "convert_to_webp": True, "webp_quality": 82,
                  "image_output_subpath": "/legacy", "account_id": "legacy-default"}
        form.design_config._write_json(form.preferences_path(), legacy)
        before = form.preferences_path().read_bytes()
        _, payload = form.prepare_form(self.snapshot["session_id"])
        self.assertEqual(payload["projects"][0]["values"]["group_name"], "旧版分组")
        self.assertEqual(payload["projects"][0]["values"]["image_output_subpath"], "/legacy")
        self.assertEqual(payload["projects"][0]["values"]["requirements_path"], "")
        self.assertEqual(form.preferences_path().read_bytes(), before)


if __name__ == "__main__":
    unittest.main()

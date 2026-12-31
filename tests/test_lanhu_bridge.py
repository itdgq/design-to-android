import io
import itertools
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import importlib.util

BRIDGE_PATH = Path(__file__).resolve().parents[1] / "providers" / "lanhu" / "bridge.py"
SPEC = importlib.util.spec_from_file_location("lanhu_provider_bridge", BRIDGE_PATH)
bridge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bridge)


STAGE_URL = (
    "https://lanhuapp.com/web/#/item/project/stage?"
    "tid=11111111-1111-4111-8111-111111111111&"
    "pid=22222222-2222-4222-8222-222222222222"
)


class LanhuUrlTests(unittest.TestCase):
    def test_stage_url_from_user(self):
        parsed = bridge.parse_lanhu_url(STAGE_URL)
        self.assertEqual(parsed["url_type"], "stage_project")
        self.assertEqual(parsed["team_id"], "11111111-1111-4111-8111-111111111111")
        self.assertEqual(parsed["project_id"], "22222222-2222-4222-8222-222222222222")

    def test_stage_url_supports_camel_case_team_id(self):
        parsed = bridge.parse_lanhu_url(
            "https://lanhuapp.com/web/#/item/project/stage?"
            "teamId=11111111-1111-4111-8111-111111111111&"
            "pid=22222222-2222-4222-8222-222222222222"
        )
        self.assertEqual(parsed["url_type"], "stage_project")
        self.assertEqual(parsed["team_id"], "11111111-1111-4111-8111-111111111111")
        self.assertEqual(parsed["project_id"], "22222222-2222-4222-8222-222222222222")

    def test_detail_url(self):
        parsed = bridge.parse_lanhu_url(
            "https://lanhuapp.com/web/#/item/project/detailDetach?"
            "pid=p1&image_id=img-1"
        )
        self.assertEqual(parsed["url_type"], "screen_detail")
        self.assertEqual(parsed["image_id"], "img-1")

    def test_query_only(self):
        parsed = bridge.parse_lanhu_url("tid=t1&pid=p1&image_id=i1")
        self.assertEqual(parsed["project_id"], "p1")
        self.assertEqual(parsed["image_id"], "i1")

    def test_rejects_non_lanhu_urls(self):
        for url in (
            "https://design.example.com/design/abc123?pid=p1",
            "https://example.com/web/#/item/project/stage?pid=p1",
        ):
            with self.subTest(url=url):
                with self.assertRaises(bridge.BridgeError) as context:
                    bridge.parse_lanhu_url(url)
                self.assertEqual(context.exception.code, "unsupported_provider")


class LanhuParsingTests(unittest.TestCase):
    def test_color_formats(self):
        color = bridge._parse_color({"value": "rgba(17,34,51,0.5)", "swatchName": "primary"})
        self.assertEqual(color["hex"], "#11223380")
        self.assertEqual(color["name"], "primary")
        self.assertEqual(bridge._text_align(2), "center")
        self.assertEqual(bridge._text_align("JUSTIFIED"), "justify")
        white = bridge._parse_color({"r": 1, "g": 1, "b": 1})
        self.assertEqual(white["hex"], "#FFFFFF")
        black = bridge._parse_color({"r": 0, "g": 0, "b": 0, "type": "rgb"})
        self.assertEqual(black["hex"], "#000000")

    def test_sketch_layer_tree_and_text(self):
        layers = bridge._flatten_sketch([
            {
                "id": "root", "name": "页面", "type": "group",
                "left": 0, "top": 0, "width": 375, "height": 812,
                "opacity": 100, "index": 0,
            },
            {
                "id": "title", "parentID": "root", "name": "标题", "type": "text",
                "left": 16, "top": 20, "width": 120, "height": 24,
                "opacity": 100, "index": 1,
                "font": {
                    "content": "会员中心", "size": 18, "font": "PingFang SC",
                    "fontWeight": "semibold", "color": {"value": "#112233"},
                },
            },
        ])
        self.assertEqual(len(layers), 2)
        self.assertEqual(layers[1]["parent_id"], "root")
        self.assertEqual(layers[1]["layer_path"], "页面/标题")
        self.assertEqual(layers[1]["bounds_px"]["width"], 120)
        self.assertEqual(layers[1]["text"]["font_size_px"], 18)
        self.assertEqual(layers[1]["text"]["font_weight"], "600")
        self.assertEqual(layers[1]["text"]["color"]["hex"], "#112233")

    def test_sketch_opacity_is_percentage(self):
        layers = bridge._flatten_sketch([
            {"id": "root", "name": "root", "type": "group", "opacity": 50},
            {"id": "child", "parentID": "root", "name": "child", "type": "rect", "opacity": 1},
        ])
        self.assertEqual(layers[0]["opacity"], 0.5)
        self.assertEqual(layers[1]["opacity"], 0.01)

    def test_artboard_layer_tree(self):
        layers = bridge._flatten_artboard({
            "id": "root", "name": "画板", "type": "FRAME",
            "frame": {"left": 0, "top": 0, "width": 375, "height": 812},
            "layers": [{
                "id": "text", "name": "标题", "type": "TEXT",
                "frame": {"left": 16, "top": 20, "width": 100, "height": 22},
                "characters": "会员中心",
                "style": {"fontSize": 18, "fontFamily": "PingFang SC", "color": "#112233"},
            }],
        })
        self.assertEqual(len(layers), 2)
        self.assertEqual(layers[1]["parent_id"], "root")
        self.assertEqual(layers[1]["bounds_px"]["x"], 16)
        self.assertEqual(layers[1]["text"]["font_size_px"], 18)

    def test_assets_are_taken_from_exportable_layers(self):
        nodes = [
            {"id": "not-exported", "name": "背景", "exportable": False},
            {
                "id": "logo", "name": "Logo", "exportable": True,
                "image": {
                    "size": {"width": 48, "height": 48},
                    "svgUrl": "https://assets.aliyuncs.com/logo.svg",
                    "imageUrl": "https://assets.aliyuncs.com/logo.webp",
                },
            },
        ]
        assets = bridge._asset_records({"info": nodes}, [
            {"id": "logo", "layer_path": "页面/Logo"}
        ])
        self.assertEqual([item["format"] for item in assets], ["png"])
        self.assertEqual(assets[0]["layer_path"], "页面/Logo")
        self.assertNotIn("download_url", bridge._public_asset_metadata(assets[0]))

    def test_chinese_layer_names_are_transliterated_without_hashes(self):
        self.assertEqual(bridge._safe_asset_name("ic_balance", "id-1", "webp"), "ic_balance.webp")
        self.assertEqual(bridge._safe_asset_name("", "a-b-c-def012", "webp"), "lanhu_abcdef012.webp")
        if bridge.sys.platform == "darwin":
            self.assertEqual(bridge._safe_asset_name("支付成功", "some-id", "webp"),
                             "zhi_fu_cheng_gong.webp")
            self.assertEqual(bridge._safe_asset_name("ic_微信", "some-id", "webp"),
                             "ic_wei_xin.webp")

    def test_source_format_detection(self):
        self.assertEqual(bridge._detect_extension(b"\x89PNG\r\n\x1a\nrest", "webp"), "png")
        self.assertEqual(bridge._detect_extension(b"RIFF0000WEBPdata", "png"), "webp")
        self.assertEqual(bridge._detect_extension(b"<?xml version='1.0'?><svg></svg>", "png"), "svg")


class OutputPathTests(unittest.TestCase):
    def test_project_root_allowlist(self):
        with tempfile.TemporaryDirectory() as root:
            previous = os.environ.get("LANHU_ALLOWED_PROJECT_ROOTS")
            os.environ["LANHU_ALLOWED_PROJECT_ROOTS"] = root
            try:
                with patch.object(bridge.design_config, "installed_lanhu_mcp_allowlist", side_effect=ValueError("fixture uses env")):
                    self.assertEqual(bridge._allowed_project_root(root), os.path.realpath(root))
                    with self.assertRaises(bridge.BridgeError):
                        bridge._allowed_project_root(os.path.dirname(root))
            finally:
                if previous is None:
                    os.environ.pop("LANHU_ALLOWED_PROJECT_ROOTS", None)
                else:
                    os.environ["LANHU_ALLOWED_PROJECT_ROOTS"] = previous

    def test_parent_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(bridge.BridgeError):
                bridge._output_directory(root, "../outside")

    def test_symlink_escape_is_rejected_before_creating_outside_directory(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as outside:
            link = Path(root) / "external"
            link.symlink_to(outside, target_is_directory=True)
            with self.assertRaises(bridge.BridgeError):
                bridge._output_directory(root, "external/new-folder")
            self.assertFalse((Path(outside) / "new-folder").exists())


class WebpConversionTests(unittest.TestCase):
    def test_webp_option_requires_an_explicit_boolean(self):
        with self.assertRaises(bridge.BridgeError) as caught:
            bridge._validate_webp_options({})
        self.assertEqual(caught.exception.code, "webp_option_required")
        self.assertEqual(bridge._validate_webp_options({"convert_to_webp": False}), (False, 100))
        self.assertEqual(bridge._validate_webp_options({"convert_to_webp": True, "webp_quality": 82}), (True, 82))

    def test_webp_quality_must_be_an_integer_between_zero_and_one_hundred(self):
        self.assertEqual(bridge._validate_webp_options({"convert_to_webp": True, "webp_quality": 0}), (True, 0))
        for quality in (-1, 101, 82.5, True):
            with self.subTest(quality=quality):
                with self.assertRaises(bridge.BridgeError) as caught:
                    bridge._validate_webp_options({"convert_to_webp": True, "webp_quality": quality})
                self.assertEqual(caught.exception.code, "invalid_webp_quality")

    def test_conversion_replaces_original_with_webp_at_selected_quality(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "logo.png"
            source.write_bytes(b"original-png")
            result = {
                "id": "logo:webp",
                "name": "Logo",
                "format": "png",
                "file_name": "logo.png",
                "relative_path": "logo.png",
                "size_bytes": source.stat().st_size,
                "width_px": 24,
                "height_px": 24,
                "status": "success",
            }
            used_names = {"logo.png"}

            def fake_encode(source_path, source_format, output_path, output_dir, width_px, height_px, quality):
                self.assertEqual(source_format, "png")
                self.assertEqual((width_px, height_px), (24, 24))
                self.assertEqual(quality, 82)
                Path(output_path).write_bytes(b"RIFF0000WEBP")

            with patch.object(bridge, "_encode_webp", side_effect=fake_encode):
                converted = bridge._convert_exported_asset_to_webp(result, root, used_names, 0, 82)

            self.assertEqual(converted["status"], "success")
            self.assertEqual(converted["format"], "webp")
            self.assertEqual(converted["source_format"], "png")
            self.assertEqual(converted["file_name"], "logo.webp")
            self.assertEqual(converted["conversion"]["quality"], 82)
            self.assertFalse(converted["original_retained"])
            self.assertFalse(converted["conversion"]["original_retained"])
            self.assertFalse(source.exists())
            self.assertTrue((Path(root) / "logo.webp").is_file())
            self.assertEqual(used_names, {"logo.webp"})

    def test_conversion_failure_keeps_the_original_file(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "logo.png"
            source.write_bytes(b"original-png")
            result = {
                "id": "logo:webp",
                "name": "Logo",
                "format": "png",
                "file_name": "logo.png",
                "relative_path": "logo.png",
                "size_bytes": source.stat().st_size,
                "width_px": 24,
                "height_px": 24,
                "status": "success",
            }
            used_names = {"logo.png"}
            with patch.object(bridge, "_encode_webp", side_effect=bridge.BridgeError("Pillow missing", "webp_encoder_unavailable")):
                converted = bridge._convert_exported_asset_to_webp(result, root, used_names, 0, 100)
            self.assertEqual(converted["status"], "failed")
            self.assertEqual(converted["conversion"]["status"], "failed")
            self.assertTrue(converted["original_retained"])
            self.assertTrue(source.is_file())
            self.assertFalse((Path(root) / "logo.webp").exists())
            self.assertEqual(used_names, {"logo.png"})

    def test_mcp_and_webcodex_schemas_expose_conversion_options(self):
        for tools in (bridge._MCP_TOOLS, bridge._PLUGIN_TOOLS):
            export_tool = next(tool for tool in tools if tool["name"] == "lanhu_export_assets")
            schema = export_tool["inputSchema"]
            self.assertIn("convert_to_webp", schema["required"])
            self.assertIn("asset_names", schema["required"])
            self.assertIn("task_session_id", schema["required"])
            self.assertIn("account_id", schema["required"])
            self.assertIn("默认勾选", schema["properties"]["convert_to_webp"]["description"])
            self.assertIn("默认 100", schema["properties"]["webp_quality"]["description"])
            self.assertEqual(schema["properties"]["webp_quality"]["type"], "integer")
            remote_tools = [tool for tool in tools if tool["name"] in bridge._TASK_GATED_TOOL_NAMES]
            self.assertEqual(bridge._TASK_GATED_TOOL_NAMES, {tool["name"] for tool in remote_tools})
            for tool in remote_tools:
                self.assertIn("task_session_id", tool["inputSchema"]["required"])
                self.assertIn("account_id", tool["inputSchema"]["required"])
                self.assertIn("task_session_id", tool["description"])
        self.assertEqual(bridge.URL_PROP["title"], "设计稿链接")
        self.assertEqual(bridge.PROJECT_ID_PROP["title"], "Android 项目别名")
        self.assertIn("account_id", next(tool for tool in bridge._MCP_TOOLS if tool["name"] == "lanhu_auth_status")["inputSchema"]["properties"])
        self.assertIn("lanhu_list_accounts", [tool["name"] for tool in bridge._MCP_TOOLS])
        self.assertIn("design_list_android_projects", [tool["name"] for tool in bridge._MCP_TOOLS])
        self.assertEqual(bridge.SAVE_PROP["title"], "图片输出相对目录")

    def test_dispatch_keeps_account_selection_scoped_to_one_call(self):
        with tempfile.TemporaryDirectory() as directory:
            cookie_a = Path(directory) / "account_a.cookie"
            cookie_b = Path(directory) / "account_b.cookie"
            cookie_a.write_text("session=session-a; user_token=token-a", encoding="utf-8")
            cookie_b.write_text("session=session-b; user_token=token-b", encoding="utf-8")
            cookie_paths = {"account_a": cookie_a, "account_b": cookie_b}
            with patch.object(bridge, "_require_confirmed_task_session", return_value={}), patch.object(
                bridge.design_config,
                "lanhu_cookie_path",
                side_effect=lambda account_id: cookie_paths[account_id],
            ), patch.object(
                bridge,
                "_team_list",
                side_effect=lambda: [bridge._read_cookie()["session"]],
            ):
                result = bridge._dispatch("lanhu_auth_status", {"account_id": "account_b"}, "mcp")
        self.assertEqual(result["account_id"], "account_b")
        self.assertEqual(result["teams"], ["session-b"])
        self.assertIsNone(bridge._ACTIVE_LANHU_ACCOUNT.get())

    def test_dispatch_lists_registered_android_projects_without_authentication(self):
        with patch.object(bridge.design_config, "default_android_project", return_value="android_a"), patch.object(
            bridge.design_config,
            "load_android_projects",
            return_value=[{"project_id": "android_a", "root": "/tmp/android_a", "is_default": True, "exists": True}],
        ):
            result = bridge._dispatch("design_list_android_projects", {}, "mcp")
        self.assertEqual(result["default_project"], "android_a")
        self.assertEqual(result["projects"][0]["project_id"], "android_a")

    def test_export_resolves_registered_project_id_before_writing(self):
        session = {"convert_to_webp": False, "webp_quality": 100,
                   "project_id": "android_a", "confirmed_project_root": "/tmp/android_a"}
        with patch.object(bridge, "_require_confirmed_task_session", return_value=session), patch.object(bridge.design_config, "resolve_android_project", return_value=Path("/tmp/android_a")) as resolve, patch.object(
            bridge,
            "_allowed_project_root",
            return_value="/tmp/android_a",
        ), patch.object(bridge, "_require_image_in_scope", return_value="screen-1"), patch.object(bridge, "_export_assets", return_value={"status": "success"}) as export:
            result = bridge._dispatch(
                "lanhu_export_assets",
                {
                    "task_session_id": "a" * 32,
                    "project_id": "android_a",
                    "url": STAGE_URL,
                    "image_id": "screen-1",
                    "save_dir": "app/src/main/res/drawable-xxhdpi",
                    "convert_to_webp": False,
                    "webp_quality": 100,
                    "asset_names": {"card:png": "bg_member_card"},
                },
                "mcp",
            )
        self.assertEqual(result["status"], "success")
        self.assertEqual(export.call_args.args[-1], {"card:png": "bg_member_card"})
        self.assertEqual(export.call_args.kwargs["task_session_id"], "a" * 32)
        resolve.assert_called_once_with("android_a")
        self.assertEqual(export.call_args.args[3], "/tmp/android_a")

    def test_dispatch_rejects_missing_conversion_choice(self):
        with patch.object(bridge, "_require_confirmed_task_session", return_value={}):
            with self.assertRaises(bridge.BridgeError) as caught:
                bridge._dispatch("lanhu_export_assets", {"confirm_export_permission": True}, "mcp")
        self.assertEqual(caught.exception.code, "webp_option_required")



class ProtocolTests(unittest.TestCase):
    def test_webcodex_handshake_and_tools(self):
        response = bridge._webcodex_handle(json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "webcodex-plugin-v1"},
        }).encode("utf-8"))
        self.assertEqual(response["result"]["protocolVersion"], "webcodex-plugin-v1")
        tools = bridge._webcodex_handle(json.dumps({
            "jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {},
        }).encode("utf-8"))
        names = {tool["name"] for tool in tools["result"]["tools"]}
        self.assertIn("lanhu_get_annotations", names)
        self.assertIn("lanhu_export_assets", names)
        self.assertNotIn("design_collect_task_inputs", names)

    def test_native_schema_preserves_required_fields_without_unsupported_keywords(self):
        native = {tool["name"]: tool["inputSchema"] for tool in bridge._PLUGIN_TOOLS}
        mcp = {tool["name"]: tool["inputSchema"] for tool in bridge._MCP_TOOLS}
        auth = native["lanhu_auth_status"]
        self.assertIn("task_session_id", auth["required"])
        self.assertIn("account_id", auth["required"])
        self.assertNotIn("pattern", auth["properties"]["task_session_id"])
        self.assertEqual(auth["properties"]["task_session_id"]["minLength"], 32)
        self.assertIn("pattern", mcp["lanhu_auth_status"]["properties"]["task_session_id"])
        export = native["lanhu_export_assets"]
        self.assertIn("asset_names", export["required"])
        self.assertIs(export["properties"]["asset_names"]["additionalProperties"], True)
        self.assertIsInstance(mcp["lanhu_export_assets"]["properties"]["asset_names"]["additionalProperties"], dict)
        self.assertNotIn("default", export["properties"]["confirm_export_permission"])
        self.assertNotIn("minimum", export["properties"]["webp_quality"])
        self.assertNotIn("maximum", export["properties"]["webp_quality"])
        self.assertEqual(mcp["lanhu_export_assets"]["properties"]["webp_quality"]["maximum"], 100)
        self.assertFalse(export["additionalProperties"])

    def test_export_does_not_require_permission_confirmation(self):
        with patch.object(bridge, "_require_confirmed_task_session", return_value={}):
            with self.assertRaises(bridge.BridgeError) as caught:
                bridge._dispatch("lanhu_export_assets", {}, "mcp")
        self.assertEqual(caught.exception.code, "webp_option_required")

    def test_mcp_elicitation_request_is_flushed_before_waiting_for_response(self):
        class BufferedOutput:
            def __init__(self):
                self.pending = bytearray()
                self.sent = bytearray()
                self.flushed = False

            def write(self, value):
                self.pending.extend(value)
                return len(value)

            def flush(self):
                self.sent.extend(self.pending)
                self.pending.clear()
                self.flushed = True

            def getvalue(self):
                return bytes(self.sent + self.pending)

        class FlushAwareInput(io.BytesIO):
            def __init__(self, output, response):
                super().__init__(response)
                self.output = output

            def readline(self, *args):
                if not self.output.flushed:
                    raise AssertionError("MCP elicitation request was not flushed before waiting for the client response.")
                return super().readline(*args)

        output_stream = BufferedOutput()
        response = {
            "jsonrpc": "2.0",
            "id": "design-to-android-form-1",
            "result": {"action": "accept", "content": {"value": "submitted"}},
        }
        input_stream = FlushAwareInput(
            output_stream,
            json.dumps(response).encode("utf-8") + b"\n",
        )
        capability_token = bridge._MCP_CLIENT_CAPABILITIES.set({"elicitation": {"form": {}}})
        version_token = bridge._MCP_PROTOCOL_VERSION.set("2025-11-25")
        transport_token = bridge._MCP_TRANSPORT.set((input_stream, output_stream))
        try:
            with patch.object(bridge, "_MCP_ELICITATION_SEQUENCE", itertools.count(1)):
                result = bridge._mcp_request_form(
                    "Please enter a value.",
                    {"type": "object", "properties": {"value": {"type": "string"}}},
                )
        finally:
            bridge._MCP_TRANSPORT.reset(transport_token)
            bridge._MCP_PROTOCOL_VERSION.reset(version_token)
            bridge._MCP_CLIENT_CAPABILITIES.reset(capability_token)
        self.assertEqual(result, {"action": "accept", "content": {"value": "submitted"}})
        request = json.loads(output_stream.getvalue().splitlines()[0])
        self.assertEqual(request["method"], "elicitation/create")

    def test_mcp_handshake_and_tools(self):
        response = bridge._mcp_handle(json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26"},
        }).encode("utf-8"))
        self.assertEqual(response["result"]["serverInfo"]["name"], "design-to-android-lanhu")
        instructions = response["result"]["instructions"]
        self.assertIn("scripts/design_form.py", instructions)
        self.assertIn("inputs_confirmed=true", instructions)
        self.assertIn("design_collect_task_inputs is compatibility-only", instructions)
        tools = bridge._mcp_handle(json.dumps({
            "jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {},
        }).encode("utf-8"))
        tool_map = {tool["name"]: tool for tool in tools["result"]["tools"]}
        self.assertIn("lanhu_get_screens", tool_map)
        self.assertIn("lanhu_export_assets", tool_map)
        self.assertIn("design_collect_task_inputs", tool_map)
        self.assertIn("legacy native-form endpoint", tool_map["design_collect_task_inputs"]["description"])
        self.assertIn("正常工作流中请勿调用", tool_map["design_collect_task_inputs"]["description"])
        for name in bridge._TASK_GATED_TOOL_NAMES:
            self.assertIn("task_session_id", tool_map[name]["inputSchema"]["required"])
            self.assertIn("account_id", tool_map[name]["inputSchema"]["required"])

    def test_remote_lanhu_tools_reject_unconfirmed_sessions_on_both_transports(self):
        selecting_session = {
            "platform": "lanhu",
            "status": "active",
            "stage": "selecting",
            "account_id": "account_a",
            "project_id": "android_a",
            "design_url": STAGE_URL,
            "requirements_path": "/tmp/requirements.md",
        }
        result = type("ProcessResult", (), {
            "returncode": 0,
            "stdout": json.dumps(selecting_session),
        })()
        for mode in ("mcp", "webcodex"):
            with self.subTest(mode=mode), patch.object(bridge.subprocess, "run", return_value=result), patch.object(bridge, "_team_list") as team_list:
                with self.assertRaises(bridge.BridgeError) as caught:
                    bridge._dispatch(
                        "lanhu_auth_status",
                        {"task_session_id": "a" * 32, "account_id": "account_a"},
                        mode,
                    )
                self.assertEqual(caught.exception.code, "task_confirmation_required")
                team_list.assert_not_called()

    def test_remote_lanhu_tools_reject_account_mismatch_after_confirmation(self):
        confirmed_session = {
            "platform": "lanhu",
            "status": "active",
            "stage": "inputs_confirmed",
            "account_id": "account_a",
            "project_id": "android_a",
            "design_url": STAGE_URL,
            "requirements_path": "/tmp/requirements.md",
        }
        result = type("ProcessResult", (), {
            "returncode": 0,
            "stdout": json.dumps(confirmed_session),
        })()
        with patch.object(bridge.subprocess, "run", return_value=result):
            with self.assertRaises(bridge.BridgeError) as caught:
                bridge._dispatch(
                    "lanhu_inspect_url",
                    {"task_session_id": "b" * 32, "account_id": "account_b", "url": STAGE_URL},
                    "mcp",
                )
        self.assertEqual(caught.exception.code, "task_session_mismatch")
    def test_legacy_webcodex_export_rejects_wrong_project_root(self):
        confirmed_session = {
            "platform": "lanhu",
            "status": "active",
            "stage": "inputs_confirmed",
            "account_id": "account_a",
            "project_id": "android_a",
            "design_url": STAGE_URL,
            "requirements_path": "/tmp/requirements.md",
            "project": {"registered": True, "root": "/tmp/android_a"},
            "project_root_status": "current",
            "confirmed_project_root": "/tmp/android_a",
        }
        result = type("ProcessResult", (), {
            "returncode": 0,
            "stdout": json.dumps(confirmed_session),
        })()
        arguments = {
            "task_session_id": "c" * 32,
            "account_id": "account_a",
            "url": STAGE_URL,
            "image_id": "screen-1",
            "save_dir": "app/src/main/res/drawable-xxhdpi",
            "confirm_export_permission": True,
            "convert_to_webp": False,
            "webp_quality": 100,
        }
        with patch.object(bridge.subprocess, "run", return_value=result), patch.object(bridge.os, "getcwd", return_value="/tmp/android_b"):
            with self.assertRaises(bridge.BridgeError) as caught:
                bridge._dispatch("lanhu_export_assets", arguments, "webcodex")
        self.assertEqual(caught.exception.code, "task_session_mismatch")
    def test_mcp_design_input_form_round_trip_and_project_switch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root_a = Path(temporary) / "android_a"
            root_b = Path(temporary) / "android_b"
            root_a.mkdir()
            root_b.mkdir()
            document = Path(temporary).resolve() / "requirements.md"
            document.write_text("# Requirements", encoding="utf-8")
            output_path = root_b / "app" / "src" / "main" / "res" / "drawable-custom"
            submitted = {
                "01_android_project_root": str(root_b),
                "02_image_output_path": str(output_path),
                "03_convert_to_webp": False,
                "04_webp_quality": "87",
                "05_design_url": STAGE_URL,
                "08_requirements_path": str(document),
                "06_group_name": "会员中心",
                "07_board_name": "中国移动领取",
            }
            incoming = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-11-25",
                        "capabilities": {
                            "elicitation": {"form": {}},
                            "extensions": {"openai/elicitation": {"form": {}}},
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "method": "notifications/initialized",
                    "params": {},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "design_collect_task_inputs",
                        "arguments": {
                            "project_id": "android_a",
                            "convert_to_webp": True,
                            "webp_quality": 100,
                            "design_url": "",
                            "requirements_path": str(document),
                            "group_name": "",
                            "board_name": "",
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": "design-to-android-form-1",
                    "result": {
                        "action": "accept",
                        "content": submitted,
                    },
                },
            ]
            input_stream = io.BytesIO(
                b"".join(json.dumps(item, ensure_ascii=False).encode("utf-8") + b"\n" for item in incoming)
            )
            output_stream = io.BytesIO()
            project_records = [
                {"project_id": "android_a", "root": str(root_a), "exists": True, "is_default": True},
                {"project_id": "android_b", "root": str(root_b), "exists": True, "is_default": False},
            ]
            with patch.object(bridge.design_config, "load_android_projects", return_value=project_records), patch.object(
                bridge.design_config,
                "resolve_android_project",
                side_effect=lambda project_id: project_roots[project_id],
            ), patch.object(
                bridge.design_config,
                "default_android_project",
                return_value="android_a",
            ), patch.object(
                bridge,
                "_allowed_project_root",
                side_effect=lambda path: str(Path(path).resolve()),
            ), patch.object(
                bridge,
                "_MCP_ELICITATION_SEQUENCE",
                itertools.count(1),
            ), patch.object(bridge, "_api_request") as api_request:
                project_roots = {"android_a": root_a, "android_b": root_b}
                bridge._serve("mcp", input_stream=input_stream, output_stream=output_stream)
            messages = [json.loads(line) for line in output_stream.getvalue().splitlines()]
            self.assertEqual(len(messages), 3)
            self.assertEqual(messages[1]["method"], "openai/elicitation/create")
            schema = messages[1]["params"]["requestedSchema"]
            expected_fields = [
                "01_android_project_root",
                "02_image_output_path",
                "03_convert_to_webp",
                "04_webp_quality",
                "05_design_url",
                "08_requirements_path",
                "06_group_name",
                "07_board_name",
            ]
            self.assertEqual(schema["required"], expected_fields)
            self.assertEqual(list(schema["properties"]), expected_fields)
            project_schema = schema["properties"]["01_android_project_root"]
            self.assertEqual(project_schema["type"], "string")
            self.assertEqual(project_schema["default"], str(root_a.resolve()))
            self.assertEqual(project_schema["x-openai-suggestions"][0]["const"], str(root_a.resolve()))
            self.assertEqual(schema["properties"]["02_image_output_path"]["type"], "string")
            self.assertEqual(
                schema["properties"]["02_image_output_path"]["default"],
                str((root_a / "app" / "src" / "main" / "res" / "drawable-xxhdpi").resolve()),
            )
            self.assertEqual(schema["properties"]["03_convert_to_webp"]["default"], True)
            self.assertEqual(schema["properties"]["04_webp_quality"]["type"], "string")
            self.assertEqual(schema["properties"]["04_webp_quality"]["default"], "100")
            self.assertEqual(schema["properties"]["05_design_url"]["type"], "string")
            self.assertIn(str(root_a.resolve()), messages[1]["params"]["message"])
            self.assertIn(str(root_b.resolve()), messages[1]["params"]["message"])
            self.assertIn("所有字段均可编辑", messages[1]["params"]["message"])
            result = messages[2]["result"]["structuredContent"]
            self.assertEqual(result["status"], "accepted")
            self.assertEqual(result["project_id"], "android_b")
            self.assertEqual(result["project_root"], str(root_b.resolve()))
            self.assertEqual(result["image_output_path"], str(output_path.resolve()))
            self.assertEqual(result["save_dir"], os.path.join("app", "src", "main", "res", "drawable-custom"))
            self.assertFalse(result["convert_to_webp"])
            self.assertEqual(result["webp_quality"], 87)
            self.assertEqual(result["design_url"], STAGE_URL)
            self.assertEqual(result["group_name"], "会员中心")
            self.assertEqual(result["board_name"], "中国移动领取")
            api_request.assert_not_called()

    def test_mcp_discovery_advertises_legacy_forms_for_full_access_compatibility(self):
        capability_token = bridge._MCP_CLIENT_CAPABILITIES.set({})
        version_token = bridge._MCP_PROTOCOL_VERSION.set(None)
        try:
            response = bridge._mcp_handle(json.dumps({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "server/discover",
                "params": {
                    "_meta": {
                        "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                        "io.modelcontextprotocol/clientCapabilities": {
                            "elicitation": {"form": {}},
                            "extensions": {"openai/elicitation": {"form": {}}},
                        },
                    },
                },
            }).encode("utf-8"))
            self.assertEqual(response["result"]["supportedVersions"], ["2025-11-25"])
            self.assertIn("scripts/design_form.py", response["result"]["instructions"])
        finally:
            bridge._MCP_CLIENT_CAPABILITIES.reset(capability_token)
            bridge._MCP_PROTOCOL_VERSION.reset(version_token)

    def test_mcp_modern_requests_do_not_reuse_stale_client_capabilities(self):
        capability_token = bridge._MCP_CLIENT_CAPABILITIES.set({"elicitation": {"form": {}}})
        version_token = bridge._MCP_PROTOCOL_VERSION.set("2026-07-28")
        try:
            missing_metadata = bridge._mcp_handle(json.dumps({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "design_collect_task_inputs", "arguments": {}},
            }).encode("utf-8"))
            self.assertEqual(missing_metadata["error"]["code"], -32602)
            self.assertIsNone(bridge._MCP_PROTOCOL_VERSION.get())
            self.assertEqual(bridge._MCP_CLIENT_CAPABILITIES.get(), {})

            bridge._MCP_PROTOCOL_VERSION.set("2026-07-28")
            bridge._MCP_CLIENT_CAPABILITIES.set({"elicitation": {"form": {}}})
            missing_capabilities = bridge._mcp_handle(json.dumps({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "design_collect_task_inputs",
                    "arguments": {},
                    "_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"},
                },
            }).encode("utf-8"))
            self.assertEqual(missing_capabilities["error"]["code"], -32602)
            self.assertEqual(bridge._MCP_CLIENT_CAPABILITIES.get(), {})
        finally:
            bridge._MCP_CLIENT_CAPABILITIES.reset(capability_token)
            bridge._MCP_PROTOCOL_VERSION.reset(version_token)

    def test_mcp_modern_form_requires_openai_extension_capability(self):
        version_token = bridge._MCP_PROTOCOL_VERSION.set("2026-07-28")
        try:
            capabilities = {"elicitation": {"form": {}}}
            request_meta = {"io.modelcontextprotocol/clientCapabilities": capabilities}
            self.assertFalse(bridge._mcp_form_capability_available(request_meta))

            capabilities["extensions"] = {"openai/elicitation": {"form": {}}}
            self.assertTrue(bridge._mcp_form_capability_available(request_meta))
        finally:
            bridge._MCP_PROTOCOL_VERSION.reset(version_token)

    def test_mcp_design_input_form_reports_unavailable_without_client_capability(self):
        capability_token = bridge._MCP_CLIENT_CAPABILITIES.set({})
        version_token = bridge._MCP_PROTOCOL_VERSION.set("2025-11-25")
        try:
            with tempfile.TemporaryDirectory() as temporary:
                project_root = Path(temporary) / "android"
                project_root.mkdir()
                with patch.object(
                    bridge.design_config,
                    "load_android_projects",
                    return_value=[{"project_id": "android", "root": str(project_root), "exists": True}],
                ), patch.object(
                    bridge.design_config,
                    "resolve_android_project",
                    return_value=project_root,
                ), patch.object(
                    bridge.design_config,
                    "default_android_project",
                    return_value="android",
                ), patch.object(
                    bridge,
                    "_allowed_project_root",
                    return_value=str(project_root.resolve()),
                ):
                    response = bridge._mcp_handle(json.dumps({
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {"name": "design_collect_task_inputs", "arguments": {}},
                    }).encode("utf-8"))
            result = response["result"]["structuredContent"]
            self.assertEqual(result["status"], "unavailable")
            self.assertEqual(result["error_code"], "elicitation_unavailable")
        finally:
            bridge._MCP_CLIENT_CAPABILITIES.reset(capability_token)
            bridge._MCP_PROTOCOL_VERSION.reset(version_token)


    def test_form_image_output_path_must_stay_inside_project_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            project_root = Path(temporary) / "android"
            outside_root = Path(temporary) / "outside"
            project_root.mkdir()
            outside_root.mkdir()
            output_path = project_root / "app" / "src" / "main" / "res" / "drawable-xxhdpi"
            resolved, save_dir = bridge._validate_form_image_output_path(project_root, str(output_path))
            self.assertEqual(resolved, output_path.resolve())
            self.assertEqual(save_dir, os.path.join("app", "src", "main", "res", "drawable-xxhdpi"))
            with self.assertRaises(ValueError):
                bridge._validate_form_image_output_path(project_root, str(outside_root))
            with self.assertRaises(ValueError):
                bridge._validate_form_image_output_path(project_root, "relative/output")
            escape_link = project_root / "outside-link"
            escape_link.symlink_to(outside_root, target_is_directory=True)
            with self.assertRaises(ValueError):
                bridge._validate_form_image_output_path(project_root, str(escape_link / "images"))

    def test_mcp_design_input_form_rejects_sensitive_url_parameters(self):
        with self.assertRaises(ValueError):
            bridge._validate_form_design_url(STAGE_URL + "&access_token=example-secret-value")



if __name__ == "__main__":
    unittest.main()

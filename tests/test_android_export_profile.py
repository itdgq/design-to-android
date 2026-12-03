import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from providers.lanhu import bridge


class AndroidExportProfileTests(unittest.TestCase):
    def setUp(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.state = Path(state.name).resolve()
        env = patch.dict(os.environ, {"DESIGN_TO_ANDROID_HOME": str(self.state)})
        env.start()
        self.addCleanup(env.stop)

    def bitmap(self, size=(1380, 520)):
        image = Image.new("RGBA", size, (255, 160, 80, 128))
        stream = io.BytesIO()
        image.save(stream, "PNG")
        image.close()
        return stream.getvalue()

    def asset(self, size=(1380, 520)):
        return {"id": "card:png", "layer_id": "card", "name": "card", "format": "png",
                "source_kind": "plugin_png_bitmap_4x", "bitmap_base64": base64.b64encode(self.bitmap(size)).decode(),
                "layer_path": "页面/card", "export_profile": dict(bridge.ANDROID_EXPORT_PROFILE)}

    def render(self, root, asset):
        with tempfile.TemporaryDirectory(dir=root) as staging:
            original = bridge._download_original(asset, staging, set(), 0)
            return bridge._render_android_png(original, staging, root, set(), 0, asset, "card")

    def test_png_matches_screenshot_density_and_keeps_alpha(self):
        with tempfile.TemporaryDirectory() as root:
            result = self.render(root, self.asset())
            self.assertEqual((1035, 390), (result["width_px"], result["height_px"]))
            self.assertEqual({"width": 345, "height": 130}, result["logical_size_dp"])
            self.assertTrue(result["dimensions_verified"])
            with Image.open(Path(root) / result["file_name"]) as image:
                self.assertEqual("PNG", image.format)
                self.assertEqual("RGBA", image.mode)
                self.assertEqual(128, image.getpixel((500, 100))[3])
            self.assertEqual("none", result["export_profile"]["png_compression"])
            self.assertFalse(result["export_profile"]["palette_quantization"])

    def test_canvas_rounding_matches_javascript_math_round(self):
        # 6 * .75 = 4.5，应为5，不能使用 Python 的银行家舍入得到4。
        with tempfile.TemporaryDirectory() as root:
            result = self.render(root, self.asset((6, 10)))
            self.assertEqual((5, 8), (result["width_px"], result["height_px"]))

    def test_original_bitmap_precedes_preview_and_svg(self):
        node = {"id": "card", "name": "card", "exportable": True, "width": 690, "height": 260,
                "image": {"bitmap": self.asset()["bitmap_base64"], "imageUrl": "https://assets.aliyuncs.com/preview.webp",
                          "svgUrl": "https://assets.aliyuncs.com/card.svg"}}
        records = bridge._asset_records({"info": [{"width": 750, "height": 1624}, node]}, [])
        self.assertEqual(1, len(records))
        self.assertEqual("card:png", records[0]["id"])
        self.assertEqual("plugin_png_bitmap_4x", records[0]["source_kind"])
        public = json.dumps(bridge._public_asset_metadata(records[0]))
        self.assertNotIn("bitmap_base64", public)
        self.assertNotIn("preview.webp", public)
        with tempfile.TemporaryDirectory() as root, patch.object(bridge, "_open_request", side_effect=AssertionError("不应请求预览图")):
            self.render(root, records[0])

    def test_xxxhd_source_is_preferred_to_webp_preview(self):
        node = {"id": "card", "exportable": True, "image": {
            "png_xxxhd": "https://assets.aliyuncs.com/full.png", "imageUrl": "https://assets.aliyuncs.com/preview.webp"}}
        record = bridge._asset_records({"info": [node]}, [])[0]
        self.assertEqual("https://assets.aliyuncs.com/full.png", record["download_url"])
        self.assertEqual("lanhu_raster_4x", record["source_kind"])

    def test_artboard_images_and_svg_target_use_actual_canvas(self):
        dds = {"artboard": {"id": "root", "frame": {"width": 750, "height": 1624}, "layers": [
            {"id": "vector", "frame": {"width": 690, "height": 260},
             "images": {"svgUrl": "https://assets.aliyuncs.com/card.svg"}}]}}
        record = bridge._asset_records(dds, [])[0]
        self.assertEqual({"width": 1035, "height": 390}, record["target_size_px"])
        self.assertEqual("svg", record["source_kind"])

    def test_source_units_are_preserved_and_converted_once(self):
        profile = bridge._android_canvas_profile(750, 1624)
        layer = {"bounds_px": {"x": 20, "y": 40, "width": 690, "height": 260},
                 "opacity": 0.5, "text": {"font_size_px": 28, "font_weight": "600"},
                 "border_radii_px": [8, 8, 8, 8], "borders": [{"width_px": 2}],
                 "shadows": [{"offset_x_px": 4, "blur_px": 12, "color": {"rgba": "rgba(0,0,0,0.5)"}}]}
        converted = bridge._android_layer_values(layer, profile["dp_per_source_px"])
        self.assertEqual(690, layer["bounds_px"]["width"])
        self.assertEqual(345, converted["bounds_dp"]["width"])
        self.assertEqual(14, converted["text"]["font_size_dp"])
        self.assertEqual(0.5, converted["opacity"])
        self.assertEqual([4, 4, 4, 4], converted["border_radii_dp"])
        self.assertEqual(1, converted["borders"][0]["width_dp"])
        self.assertEqual(6, converted["shadows"][0]["blur_dp"])
        self.assertEqual({"width": 375, "height": 812}, profile["logical_canvas_dp"])

    def test_long_designs_keep_content_height(self):
        self.assertEqual(1200, bridge._android_canvas_profile(750, 2400)["logical_canvas_dp"]["height"])
        for size in ((0, 812), (375, None), (-1, 812)):
            with self.subTest(size=size), self.assertRaises(bridge.BridgeError):
                bridge._android_canvas_profile(*size)

    def test_existing_files_are_never_overwritten(self):
        with tempfile.TemporaryDirectory() as root:
            existing = Path(root) / "card.png"
            existing.write_bytes(b"user-owned-file")
            with self.assertRaises(bridge.BridgeError) as error:
                self.render(root, self.asset())
            self.assertEqual("asset_name_conflict", error.exception.code)
            self.assertEqual(b"user-owned-file", existing.read_bytes())
            self.assertEqual([existing], list(Path(root).iterdir()))

    def test_unknown_density_and_corrupt_image_are_not_published(self):
        for change in ({"source_kind": "unknown"}, {"bitmap_base64": "invalid"}):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as root:
                with self.assertRaises(bridge.BridgeError):
                    self.render(root, {**self.asset(), **change})
                self.assertEqual([], list(Path(root).iterdir()))

    def test_output_limit_fails_before_publish(self):
        with tempfile.TemporaryDirectory() as root:
            asset = self.asset()
            with tempfile.TemporaryDirectory(dir=root) as staging:
                original = bridge._download_original(asset, staging, set(), 0)
                with patch.object(bridge, "MAX_ASSET_BYTES", 100), self.assertRaises(bridge.BridgeError):
                    bridge._render_android_png(original, staging, root, set(), 0, asset, "card")
            self.assertEqual([], list(Path(root).iterdir()))

    def test_webp_keeps_validated_xxhdpi_dimensions_at_selected_quality(self):
        with tempfile.TemporaryDirectory() as root:
            png = self.render(root, self.asset())
            result = bridge._convert_exported_asset_to_webp(png, root, {png["file_name"]}, 0, 73)
            self.assertEqual("success", result["conversion"]["status"])
            self.assertEqual(73, result["conversion"]["quality"])
            self.assertFalse((Path(root) / png["file_name"]).exists())
            with Image.open(Path(root) / result["file_name"]) as image:
                self.assertEqual("WEBP", image.format)
                self.assertEqual((1035, 390), image.size)
                self.assertEqual(128, image.getpixel((500, 100))[3])

    def test_incompatible_android_resource_density_is_rejected_before_writing(self):
        with tempfile.TemporaryDirectory() as root:
            design = ({}, {"id": "screen", "name": "页面", "width_px": 750, "height_px": 1624}, {}, [], [self.asset()])
            with patch.object(bridge, "_design_data", return_value=design):
                for suffix in ("drawable", "drawable-mdpi", "mipmap-xhdpi", "drawable-nodpi"):
                    with self.subTest(suffix=suffix), self.assertRaises(bridge.BridgeError) as error:
                        bridge._export_assets("unused", "screen", "app/src/main/res/" + suffix, str(Path(root).resolve()), task_session_id="a" * 32)
                    self.assertEqual("android_density_mismatch", error.exception.code)
            self.assertEqual([], list(Path(root).iterdir()))

    def test_complete_export_applies_png_profile_before_optional_webp(self):
        for webp in (False, True):
            with self.subTest(webp=webp), tempfile.TemporaryDirectory() as root:
                design = ({}, {"id": "screen", "name": "页面", "width_px": 750, "height_px": 1624}, {}, [], [self.asset()])
                with patch.object(bridge, "_design_data", return_value=design):
                    result = bridge._export_assets("unused", "screen", "images", str(Path(root).resolve()), convert_to_webp=webp, webp_quality=82, asset_names={"card:png": "bg_member_card"}, task_session_id="a" * 32)
                self.assertEqual("success", result["status"])
                asset = result["assets"][0]
                self.assertEqual("webp" if webp else "png", asset["format"])
                self.assertEqual("bg_member_card." + asset["format"], asset["file_name"])
                self.assertEqual((1035, 390), (asset["width_px"], asset["height_px"]))
                self.assertEqual("xxhdpi", result["android_profile"]["density"])
                self.assertFalse(any(p.name.startswith(".lanhu-") for p in (Path(root) / "images").iterdir()))

    def test_batches_keep_separate_manifests_outside_android_resources(self):
        with tempfile.TemporaryDirectory() as root:
            resources = "app/src/main/res/drawable-xxhdpi"
            design = ({}, {"id": "screen", "name": "页面", "width_px": 375, "height_px": 812}, {}, [], [self.asset((8, 8))])
            manifests = []
            with patch.object(bridge, "_design_data", return_value=design):
                for name in ("ic_first", "ic_second"):
                    result = bridge._export_assets("unused", "screen", resources, str(Path(root).resolve()),
                        asset_names={"card:png": name}, task_session_id="a" * 32)
                    manifests.append(Path(result["manifest"]))
            self.assertNotEqual(*manifests)
            self.assertEqual(manifests[0].parent, manifests[1].parent)
            for path, name in zip(manifests, ("ic_first.png", "ic_second.png")):
                self.assertIn(self.state / "exports" / ("a" * 32), path.parents)
                self.assertEqual(name, json.loads(path.read_text())["assets"][0]["file_name"])
            self.assertEqual(["ic_first.png", "ic_second.png"], sorted(p.name for p in (Path(root) / resources).iterdir()))

    def test_export_rejects_missing_invalid_or_conflicting_names(self):
        with tempfile.TemporaryDirectory() as root:
            assets = [self.asset(), {**self.asset(), "id": "other:png"}]
            design = ({}, {"id": "screen", "name": "页面", "width_px": 750, "height_px": 1624}, {}, [], assets)
            with patch.object(bridge, "_design_data", return_value=design):
                for names, code in (
                    (None, "asset_names_required"),
                    ({"card:png": "ic_card"}, "asset_names_required"),
                    ({"card:png": "ic_card", "other:png": "ic_other", "extra": "ic_extra"}, "asset_names_required"),
                    ({"card:png": "lanhu_123", "other:png": "ic_other"}, "invalid_asset_name"),
                    ({"card:png": "../card", "other:png": "ic_other"}, "invalid_asset_name"),
                    ({"card:png": "ic_card", "other:png": "ic_card"}, "asset_name_conflict"),
                ):
                    with self.subTest(names=names), self.assertRaises(bridge.BridgeError) as error:
                        bridge._export_assets("unused", "screen", "images", str(Path(root).resolve()), asset_names=names, task_session_id="a" * 32)
                    self.assertEqual(code, error.exception.code)
                    self.assertFalse((Path(root) / "images").exists())
                output = Path(root) / "images"
                output.mkdir()
                existing = output / "ic_card.webp"
                existing.write_bytes(b"user-owned")
                with self.assertRaises(bridge.BridgeError) as error:
                    bridge._export_assets("unused", "screen", "images", str(Path(root).resolve()),
                                          asset_names={"card:png": "ic_card", "other:png": "ic_other"}, task_session_id="a" * 32)
                self.assertEqual("asset_name_conflict", error.exception.code)
                self.assertEqual([existing], list(output.iterdir()))
                self.assertEqual(b"user-owned", existing.read_bytes())


if __name__ == "__main__":
    unittest.main()
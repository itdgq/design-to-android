# 所有项目统一的 Android 标注与切图标准

用户已统一指定所有项目使用本标准，无需逐项目再次询问或增加配置项：

- 设计标注平台：Android；参考视口：375 × 812 dp。
- 原始交付切图：PNG，xxhdpi（3倍逻辑尺寸），不压缩、不减色。
- 弹窗勾选 WebP 时，在标准 PNG 生成并通过尺寸校验后，按已确认的0–100质量转换。未勾选时保留标准 PNG；转换失败保留 PNG 并报告。
- 输出仍使用窗口确认的图片目录。drawable-xxhdpi 与 mipmap-xxhdpi 的密度都是3倍；不得把3倍图放入其他密度目录来冒充正确配置，也不擅自更改用户选择的路径。

## 标注与单位

Bridge 保留源 canvas_size_px 及原始 *_px 标注，另外返回 android_profile 和各图层的 android_dp。

- dp_per_source_px = 375 / 源画板宽度，来源是用户明确指定的375 dp标准，不使用启发式 scale_hint。
- android_dp 内的 bounds_dp、font_size_dp、line_height_dp、字距、圆角、边框和阴影等尺寸已换算一次，Android 实现直接消费，不能再次乘系数。
- 812 dp 是参考视口高度，不把长内容页强行拉伸或压缩到812 dp；保留内容高度与项目真实滚动行为。
- 例如源画板750×1624、图层690×260时，逻辑画板375×812 dp、图层345×130 dp，xxhdpi切图应为1035×390 px。
- 源尺寸缺失时停止换算并说明，不从缩略图尺寸、文件名或目录猜比例。

## 切图处理与证据

已核对蓝湖网页的实际下载逻辑（2026-11-05）：

- BoardSlice 的 getPngInfo 优先读取插件原始 PNG bitmap；其他栅格源使用 png_xxxhd / imageUrl / url / orgUrl。
- getImageScale(android) 返回1/4；output_android 的 xxhdpi 系数为3；downloadSlice 用 Math.round(原始像素×3/4) 确定宽高，以高质量插值绘入画布并输出 PNG。“不压缩”跳过后续 PNG 减色压缩。
- Bridge 优先使用同一原始 bitmap，避免存在原始PNG时先读取有损预览。栅格源按网页同一比例和舍入规则生成3倍PNG；仅有真实SVG时，依据源画板与图层尺寸栅格化到明确目标像素，不用替代素材。
- PNG 使用RGB/RGBA、compress_level=0、optimize=false，不进行调色板量化；透明通道保留。重采样在本机使用 Pillow LANCZOS，配置及尺寸对应网页，但不能宣称PNG字节或每个像素与浏览器Canvas输出完全相同。
- 切图列表 format=png；列表中的 width_px/height_px 是源图层尺寸，并非已下载文件的像素尺寸。导出结果才返回校验后的实际 width_px/height_px、logical_size_dp、源像素及处理比例；dimensions_verified=true 表示已读回文件核实格式和尺寸。
- 每个图层只输出一个标准PNG素材项，避免把SVG和预览图重复当作两张业务切图。旧任务缓存了旧素材标识时重新读取切图清单，不猜测旧标识对应关系。
- 源密度不明、文件损坏、动画无法保持、格式/尺寸验证失败时明确失败，不把原始非标准图片当作成功交付。所有资源先在确认目录内暂存，校验成功才发布；不覆盖现有同名资源。
- WebP转换保持已校验的xxhdpi尺寸，再次读取最终文件验证；质量100仍是有损最高质量，不能称为无损。

网页实现来源：

- https://lhcdn.lanhuapp.com/web/js/BoardSlice.49ea89aa.js
- https://lhcdn.lanhuapp.com/web/js/downloadSlice-boundle.463c1fad.js

这些是已核对版本的证据链接。蓝湖更新导致数据契约变化时重新核实，不凭旧说明绕过权限或猜测新的源密度。
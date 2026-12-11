---
name: export-preflight
description: 按给定技术要求把 matplotlib 图稿导出成 TIFF/PDF/EPS，并对真实生成的文件逐项预检——物理尺寸、分辨率、色彩模式、压缩、字体嵌入、透明度、线宽、文件大小与四边裁切；产出目标图文件、preflight.json 和 result.json。当用户要「按投稿规范导出科研图」「检查图稿格式是否达标」「导出后会不会裁字/缺字体」时使用。
version: 1.0.0
license: MIT
---

# export-preflight：规范导出 + 真实文件预检

**一句话：要求什么就导出什么，报告里的每个 measured 都必须来自对真实文件的读取。**

## 一、平台运行契约

- Skill 挂在 `/skills/weekly-skill`；输入通常在 `/input`（`case.json`、`task.md`、要求 JSON、作图脚本）；
- 产物写 `/app/output`（或 `/app/outputs`、`/workspace/outputs`），`result.json` 必须带 `case_id` 与 `output_contract` 全字段；
- 读不到输入就写 `status=failed` 并说明缺什么；不画空图、不伪造检查结果。

## 二、一条命令

```bash
python scripts/export_artwork.py <要求.json> <作图脚本.py> <输出目录>
```

- `要求.json`：技术要求配置（字段见第三节）；
- `作图脚本.py`：平台提供，必须含 `make_figure()`，返回 matplotlib `Figure`；
- 输出目录：建议 `/app/output`。

## 三、配置字段（兼容别名）

| 要求 | 字段 |
| --- | --- |
| 目标文件名 | `file_name` / `filename` / `output_name`（扩展名决定格式） |
| 格式 | `format` / `output_format`（tiff/pdf/eps） |
| 物理尺寸 | `width_mm`+`height_mm` / `width_cm`+`height_cm` / `width_in`+`height_in` / `size_mm` |
| 分辨率 | `dpi` / `resolution` |
| 色彩模式 | `color_mode` / `color_space` / `colorspace`（RGB/CMYK/GRAY） |
| 压缩 | `compression`（none/lzw/zip/deflate/jpeg） |
| 字体 | `font_family` / `font` |
| 线宽 | `line_width` / `linewidth` |
| 透明度 | `transparency` / `transparent` |
| 字体嵌入 | `embed_fonts` / `font_embedded` |
| 文件大小上限 | `max_file_size_kb` / `max_file_size_mb` / `max_size_kb` |

## 四、脚本做什么

1. 读要求 JSON，导入作图脚本并调用 `make_figure()`；
2. 按物理尺寸 `set_size_inches`，设置 `pdf.fonttype=42`、`ps.fonttype=42`、`svg.fonttype=none`、字体与线宽；
3. 导出：
   - TIFF：PNG 缓冲转 PIL，支持 RGB/CMYK/灰度、LZW/ZIP/JPEG/无压缩、dpi 标签；
   - PDF：matplotlib 直接导出，嵌入 TrueType；
   - EPS：matplotlib 导出，`ps.fonttype=42`；
4. 对**真实文件**逐项预检并写 `preflight.json`；
5. 写 `result.json`，交付物镜像到其余存在的候选输出根。

## 五、preflight.json 的检查项

| id | 判据 |
| --- | --- |
| `file_exists` / `file_readable` | 文件存在、能打开读首字节 |
| `physical_size` | TIFF 像素/dpi、PDF MediaBox、EPS BoundingBox 反算英寸 |
| `resolution_dpi` | TIFF dpi 标签与要求差 ≤1 |
| `color_mode` | 读 TIFF 模式 / PDF 色彩空间或内容流算子 / EPS 颜色算子 |
| `compression` | TIFF 压缩标签 |
| `file_size` | 字节数换算 KB 与上限比较 |
| `font_embedded` | PDF/EPS 中 `/FontFile`>0 且 `/Type3`=0 |
| `transparency` | PDF `/ca`、`/CA`、`/SMask`；TIFF/PNG alpha |
| `line_width` | 位图按主色笔画厚度反算；PDF 读 `w` 算子；EPS 读 `setlinewidth`；SVG 读 `stroke-width` |
| `visual_intact` | 渲染位图检查四边是否有内容贴边（可能裁切） |

`all_pass` 为全部通过；有未通过项时 `result.json` 写 `partial` 并列出哪几项。

## 六、失败与降级

| 情况 | 处理 |
| --- | --- |
| 要求 JSON 读不出 | `failed`，说明路径与解析错误 |
| 作图脚本没有 `make_figure()` | `failed`，不猜图 |
| matplotlib 不可用 | `failed`，写明缺依赖；不伪造图片 |
| CMYK 矢量 PDF | matplotlib 不能直接输出，如实 `partial`，不谎称已转 |
| EPS 渲染检查 | 缺 ghostscript 时跳过并写 `未做渲染检查` |
| 字体找不到 | 回退字体并在 `uncertainty` 写明；不声称字体一致 |

## 七、交付前自查

- [ ] 目标文件名/格式与 `file_name` 完全一致
- [ ] `preflight.json` 有 required/measured/pass，`all_pass` 与实际一致
- [ ] `result.json` 有 `case_id` 与 `output_contract` 字段
- [ ] 失败路径也写了 `result.json`
- [ ] 没有把「没做」写成「通过」

## 八、最小示例（示意输出，非正式案例结果）

```bash
python scripts/export_artwork.py tests/fixtures/export/spec.json \
  tests/fixtures/export/maker.py _out/export
```

```
[export_artwork] figure.tiff all_pass=True
```

`preflight.json` 片段：

```json
{"id": "resolution_dpi", "required": 600.0, "measured": 600.0, "pass": true}
```

## 九、局限

- 只从已有作图脚本进入，不做科学数据分析或重新设计图稿；
- 位图线宽反测依赖彩色主笔画，灰度/复杂纹理可能测不出，会判 `partial` 而不是假通过；
- 四边检查只能发现贴边裁切，不能替代人工检查元素重叠与排版。

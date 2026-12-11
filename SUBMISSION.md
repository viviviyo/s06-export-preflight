# SUBMISSION

> 作品：`export-preflight` — 规范导出与文件检查
> 提交目录：本目录；入口 `SKILL.md`；GitHub 见 `GITHUB_URL.txt`

## 好任务

科研图在作图软件里预览正常，导出后却可能边缘文字被裁、特殊符号缺失、文件打不开；物理尺寸、分辨率、
色彩模式、字体或线宽不符合投稿要求。人工逐项核对费时，而且「看起来对」不等于「文件里真的对」。

本 Skill 面向「已有 matplotlib 图稿 + 技术要求 → 合规导出件 + 可复核预检报告」这条任务：
读要求、调 `make_figure()`、按格式导出、对真实文件逐项实测，最后给出 `all_pass`。
明确不处理：不做科学数据分析、不重新设计图稿、不把位图插值放大冒充高分辨率。

## 好作品

一句话：**导出与检查分离，检查只读真实文件。**

| 步骤 | 做法 | 产物 |
| --- | --- | --- |
| 读要求 | 兼容 `file_name/format/width_mm/dpi/color_mode/compression/font/line_width/transparency` 等字段别名 | 配置快照 |
| 导出 | TIFF 走 PIL（RGB/CMYK/灰度、LZW/ZIP/JPEG/无压缩）；PDF/EPS 走 matplotlib，字体 42 号嵌入 | 目标图文件 |
| 预检 | 尺寸/分辨率/色彩/压缩/字体/透明度/线宽/文件大小/四边裁切逐项测 | `preflight.json` |
| 交付 | `case_id` + `output_contract` 全字段；失败也写 result.json | `result.json` |

关键判断规则：

1. `measured` 必须来自文件读取：TIFF 读 dpi 标签、PDF 读 MediaBox 与字体字典、EPS 读 BoundingBox。
2. 字体嵌入判据是 `/FontFile>0` 且 `/Type3=0`；Type3 视为未嵌入。
3. 线宽：位图按主色笔画厚度反算，PDF 读 `w` 算子，EPS 读 `setlinewidth`；测不出就判 partial。
4. CMYK 矢量 PDF 无法直接生成时如实报 partial，不谎称已转换。

## 好效果

用自备夹具实际跑过：

- 89×60 mm、600 dpi、LZW、RGB 的 TIFF：预检 **9/9 通过**，`all_pass=True`；
- PDF：`/FontFile=1`、`/Type3=0`，物理尺寸与 MediaBox 一致，四边无贴纸；
- EPS：BoundingBox 尺寸一致，颜色算子识别为 RGB，字体嵌入检查通过；
- `result.json` 继承夹具 `case_id=S06-demo` 与 contract 字段。

仍会失败/受限：CMYK 矢量 PDF（matplotlib 不支持）、缺 ghostscript 时的 EPS 渲染检查、
灰度图的线宽反测。都在 `SKILL.md` 第九节写明，不假装通过。

# export-preflight · 规范导出与文件检查

按技术要求把 matplotlib 图稿导出成 TIFF/PDF/EPS，并对真实文件逐项预检。

> 参赛作品 · 玻尔 Playground 郑大分站赛 第二期 · 科研绘图 S06

## 快速开始

```bash
pip install -r requirements.txt
python scripts/export_artwork.py tests/fixtures/export/spec.json tests/fixtures/export/maker.py _out/export
```

产物：`figure.tiff`（按配置）、`preflight.json`、`result.json`。

## 结构

```
scripts/
├── common.py          路径探测、容错读文件、result.json、输出镜像
└── export_artwork.py  读要求 → 调 make_figure() → 导出 → 实测预检
tests/fixtures/export/ spec.json / maker.py / case.json
```

## 限制

- 只从已有作图脚本进入，不做科学数据分析；
- CMYK 矢量 PDF 无法用 matplotlib 直接输出，会如实报 partial；
- 位图线宽反测依赖彩色主笔画，测不出时判 partial。

MIT

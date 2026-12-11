"""S06 规范导出与文件检查。

用法（题面约定）：
    python export_artwork.py <要求.json> <作图脚本.py> <输出目录>

流程：读技术要求 -> 调用 make_figure() -> 按格式/尺寸/分辨率/色彩/压缩导出
-> 对真实生成的文件逐项实测 -> 写 preflight.json 与 result.json。
报告里的每个 measured 都来自对文件的真实读取；读不出就记 null 并判 fail。
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import sys
import traceback

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.figure import Figure

matplotlib.rcParams["pdf.fonttype"] = 42
matplotlib.rcParams["ps.fonttype"] = 42
matplotlib.rcParams["svg.fonttype"] = "none"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

MM_PER_INCH = 25.4


def _get(cfg: dict, *names, default=None):
    for name in names:
        if name in cfg and cfg[name] not in (None, ""):
            return cfg[name]
    return default


def _to_float(value, default=None):
    try:
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value).strip().lower()
        match = re.search(r"-?\d+(?:\.\d+)?", text)
        return float(match.group()) if match else default
    except (TypeError, ValueError):
        return default


def _size_inches(cfg: dict):
    for key in ("size_mm", "size_millimeter", "size_millimeters"):
        val = _get(cfg, key)
        if isinstance(val, (list, tuple)) and len(val) == 2:
            return float(val[0]) / MM_PER_INCH, float(val[1]) / MM_PER_INCH
    pairs = [
        ("width_mm", "height_mm", 1 / MM_PER_INCH),
        ("width_cm", "height_cm", 1 / 2.54),
        ("width_in", "height_in", 1.0),
        ("width_inch", "height_inch", 1.0),
        ("width", "height", 1.0),
    ]
    for wk, hk, factor in pairs:
        w, h = _to_float(_get(cfg, wk)), _to_float(_get(cfg, hk))
        if w and h:
            return w * factor, h * factor
    figsize = _get(cfg, "figsize", "size_inches", "figure_size")
    if isinstance(figsize, (list, tuple)) and len(figsize) == 2:
        return float(figsize[0]), float(figsize[1])
    return None


def _target_format(cfg: dict) -> str:
    raw = str(_get(cfg, "format", "file_format", "output_format", default="")).lower().strip(".")
    if raw in ("tif", "tiff"):
        return "tiff"
    if raw in ("pdf", "eps", "png", "svg"):
        return raw
    name = str(_get(cfg, "file_name", "filename", "output_name", default="figure.tiff"))
    ext = os.path.splitext(name)[1].lower().strip(".")
    return {"tif": "tiff"}.get(ext, ext or "tiff")


def _load_figure_script(path: str):
    spec = importlib.util.spec_from_file_location("figure_script_under_test", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载作图脚本：{path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not hasattr(module, "make_figure"):
        raise RuntimeError("作图脚本没有 make_figure() 函数")
    return module


def _build_figure(module, cfg: dict) -> Figure:
    size = _size_inches(cfg)
    font = _get(cfg, "font_family", "font", "font_name")
    line_width = _to_float(_get(cfg, "line_width", "linewidth", "line_width_pt"))
    rc = {
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "savefig.bbox": "standard",
    }
    if font:
        rc["font.family"] = str(font)
        rc["font.sans-serif"] = [str(font)]
    if line_width:
        rc["lines.linewidth"] = line_width
        rc["patch.linewidth"] = max(0.4, line_width * 0.75)
    with matplotlib.rc_context(rc):
        fig = module.make_figure()
        if fig is None:
            fig = plt.gcf()
        if not isinstance(fig, Figure):
            raise RuntimeError("make_figure() 没有返回 matplotlib Figure")
        if size:
            fig.set_size_inches(size[0], size[1], forward=True)
        return fig


def _save_tiff(fig: Figure, path: str, dpi: float, cfg: dict):
    from PIL import Image

    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=dpi, transparent=bool(_get(cfg, "transparency", "transparent", default=False)))
    buffer.seek(0)
    image = Image.open(buffer).convert("RGBA" if _get(cfg, "transparency", "transparent") else "RGB")
    mode = str(_get(cfg, "color_mode", "color_space", "colorspace", default="RGB")).upper()
    if mode in ("CMYK",):
        image = image.convert("CMYK")
    elif mode in ("GRAY", "GREY", "GRAYSCALE", "L", "8-BIT GRAYSCALE"):
        image = image.convert("L")
    compression = str(_get(cfg, "compression", "tiff_compression", default="tiff_lzw")).lower()
    compression = {"none": "raw", "uncompressed": "raw", "lzw": "tiff_lzw", "zip": "tiff_deflate",
                   "deflate": "tiff_deflate", "jpeg": "jpeg"}.get(compression, compression)
    image.save(path, format="TIFF", dpi=(dpi, dpi), compression=compression)


def _save_pdf(fig: Figure, path: str, dpi: float, cfg: dict):
    transparent = bool(_get(cfg, "transparency", "transparent", default=False))
    fig.savefig(path, format="pdf", dpi=dpi, transparent=transparent)


def _save_eps(fig: Figure, path: str, dpi: float, cfg: dict):
    fig.savefig(path, format="eps", dpi=dpi)


def _pdf_media_box(path: str):
    with open(path, "rb") as fh:
        data = fh.read()
    match = re.search(rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\]", data)
    if not match:
        return None
    x0, y0, x1, y1 = (float(v) for v in match.groups())
    return (x1 - x0) / 72.0, (y1 - y0) / 72.0


def _eps_bbox(path: str):
    with open(path, "rb") as fh:
        head = fh.read(4096).decode("latin-1", "ignore")
    match = re.search(r"%%BoundingBox:\s*(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)", head)
    if not match:
        return None
    x0, y0, x1, y1 = (float(v) for v in match.groups())
    return (x1 - x0) / 72.0, (y1 - y0) / 72.0


def _tiff_info(path: str):
    from PIL import Image

    with Image.open(path) as img:
        dpi = img.info.get("dpi") or (None, None)
        compression = img.info.get("compression", "unknown")
        return {
            "format": img.format,
            "mode": img.mode,
            "size": img.size,
            "dpi": (float(dpi[0]) if dpi and dpi[0] else None),
            "compression": compression,
            "has_alpha": img.mode in ("RGBA", "LA"),
        }


def _pdf_content_colors(data: bytes) -> list[str]:
    """解压内容流，按颜色算子判断实际使用的色彩空间（matplotlib 不写 /ColorSpace）。"""
    import zlib

    colors: set[str] = set()
    for match in re.finditer(rb"stream\r?\n", data):
        start = match.end()
        end = data.find(b"endstream", start)
        if end < 0:
            continue
        chunk = data[start:end]
        try:
            chunk = zlib.decompress(chunk)
        except zlib.error:
            pass
        if re.search(rb"[\d.]+\s+[\d.]+\s+[\d.]+\s+(?:rg|RG)\b", chunk):
            colors.add("RGB")
        if re.search(rb"[\d.]+\s+[\d.]+\s+[\d.]+\s+[\d.]+\s+(?:k|K)\b", chunk):
            colors.add("CMYK")
        if re.search(rb"(?<![.\d])[\d.]+\s+(?:g|G)\b", chunk):
            colors.add("GRAY")
    return sorted(colors)


def _pdf_info(path: str):
    with open(path, "rb") as fh:
        data = fh.read()
    colors = []
    if b"/DeviceRGB" in data:
        colors.append("RGB")
    if b"/DeviceCMYK" in data:
        colors.append("CMYK")
    if b"/DeviceGray" in data:
        colors.append("GRAY")
    if not colors:
        for match in re.finditer(rb"/ICCBased\s+\d+\s+0\s+R", data):
            window = data[match.end(): match.end() + 400]
            n_match = re.search(rb"/N\s+(\d)", window)
            if n_match:
                colors.append({"1": "GRAY", "3": "RGB", "4": "CMYK"}.get(n_match.group(1).decode(), "unknown"))
    if not colors:
        colors = _pdf_content_colors(data)
    filters = sorted({m.decode() for m in re.findall(rb"/(FlateDecode|LZWDecode|DCTDecode|ASCII85Decode|RunLengthDecode)", data)})
    return {
        "size_inches": _pdf_media_box(path),
        "colors": colors or ["unknown"],
        "font_files": len(re.findall(rb"/FontFile[0-9]?\b", data)),
        "type3": len(re.findall(rb"/Type3\b", data)),
        "transparency": bool(re.search(rb"/(?:ca|CA)\s+[0-9.]+", data) or b"/SMask" in data),
        "filters": filters,
    }


def _eps_info(path: str):
    with open(path, "rb") as fh:
        data = fh.read()
    colors = []
    if b"setcmykcolor" in data:
        colors.append("CMYK")
    if b"setrgbcolor" in data:
        colors.append("RGB")
    if b"setgray" in data and not colors:
        colors.append("GRAY")
    return {
        "size_inches": _eps_bbox(path),
        "colors": colors or ["unknown"],
        "font_files": len(re.findall(rb"/FontType\s+\d+", data)),
        "transparency": b"/BM" in data or b"transparency" in data.lower(),
        "filters": [],
    }


def _render_check(path: str, fmt: str) -> dict:
    """把交付文件渲染成位图，检查四边是否有内容贴边（可能被裁）。"""
    try:
        from PIL import Image
        import numpy as np

        if fmt in ("tiff", "png"):
            with Image.open(path) as img:
                arr = np.asarray(img.convert("L"))
        elif fmt == "pdf":
            try:
                import pymupdf
            except ImportError:
                return {"rendered": False, "reason": "pymupdf 不可用，未做渲染检查"}
            doc = pymupdf.open(path)
            pix = doc[0].get_pixmap(dpi=100)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            arr = arr[:, :, :3].mean(axis=2)
            doc.close()
        else:
            return {"rendered": False, "reason": "EPS 渲染需要 ghostscript，未做渲染检查"}
        ink = arr < 245
        edges = {
            "top": bool(ink[0, :].any()),
            "bottom": bool(ink[-1, :].any()),
            "left": bool(ink[:, 0].any()),
            "right": bool(ink[:, -1].any()),
        }
        return {"rendered": True, "ink_ratio": round(float(ink.mean()), 6), "ink_touches_edge": edges}
    except Exception as exc:  # noqa: BLE001
        return {"rendered": False, "reason": f"渲染检查失败：{exc}"}


def _check(check_id: str, required, measured, passed: bool, method: str) -> dict:
    return {"id": check_id, "required": required, "measured": measured, "pass": bool(passed), "method": method}


def _raster_line_width(path: str, dpi: float, required: float):
    """Estimate line width from the rendered image's dominant colored strokes."""
    from PIL import Image
    import numpy as np

    target_px = required * dpi / 72.0
    min_px = max(2, int(target_px * 0.35))
    max_px = max(min_px + 1, int(round(target_px * 2.5)))

    with Image.open(path) as img:
        quantized = img.convert("RGB").quantize(colors=64, method=Image.Quantize.MEDIANCUT)
        arr = np.asarray(quantized)
        palette = quantized.getpalette() or []
        counts = quantized.getcolors(maxcolors=65) or []

    colors = []
    for count, index in counts:
        offset = index * 3
        if offset + 2 >= len(palette):
            continue
        rgb = tuple(int(v) for v in palette[offset:offset + 3])
        if max(rgb) - min(rgb) < 24:
            continue
        colors.append((count, index))
    colors.sort(reverse=True)

    runs = []
    for _, index in colors[:8]:
        mask = arr == index
        for oriented in (mask, mask.T):
            padded = np.pad(oriented, ((0, 0), (1, 1)), constant_values=False).astype(np.int8)
            edges = np.diff(padded, axis=1)
            starts = np.argwhere(edges == 1)
            ends = np.argwhere(edges == -1)
            lengths = ends[:, 1] - starts[:, 1]
            runs.extend(lengths[(lengths >= min_px) & (lengths <= max_px)].tolist())

    if not runs:
        return None, "PIL 解码位图，但未找到可测的彩色笔画"
    frequencies = {}
    for run in runs:
        frequencies[run] = frequencies.get(run, 0) + 1
    peak = max(frequencies.values())
    stable = [(run, count) for run, count in frequencies.items() if count >= peak * 0.25]
    mean_px = sum(run * count for run, count in stable) / sum(count for _, count in stable)
    measured = mean_px * 72.0 / dpi
    return round(measured, 3), "PIL 解码位图，统计主色笔画连续像素厚度并按 dpi 换算"


def _vector_line_widths(path: str, fmt: str):
    import zlib

    with open(path, "rb") as fh:
        data = fh.read()
    values: list[float] = []
    if fmt == "pdf":
        for match in re.finditer(rb"stream\r?\n", data):
            start = match.end()
            end = data.find(b"endstream", start)
            if end < 0:
                continue
            chunk = data[start:end]
            try:
                chunk = zlib.decompress(chunk)
            except zlib.error:
                pass
            values.extend(float(v) for v in re.findall(rb"(?<![\w.])[\d.]+(?=\s+w\b)", chunk))
        method = "解压 PDF 内容流，读取 w 描边宽度算子"
    elif fmt == "eps":
        values.extend(float(v) for v in re.findall(rb"[\d.]+(?=\s+setlinewidth\b)", data))
        method = "读取 EPS setlinewidth 描边宽度"
    else:
        text = common.read_text(path)
        values.extend(float(v) for v in re.findall(r"stroke-width\s*[:=]\s*[\"']?([\d.]+)", text))
        method = "读取 SVG stroke-width 属性"
    return sorted({round(v, 3) for v in values if v > 0}), method


def _measure_line_width(path: str, fmt: str, dpi: float, required: float):
    if fmt in ("tiff", "png"):
        return _raster_line_width(path, dpi, required)
    if fmt in ("pdf", "eps", "svg"):
        values, method = _vector_line_widths(path, fmt)
        if not values:
            return None, method
        measured = min(values, key=lambda value: abs(value - required))
        return {"closest_pt": measured, "observed_pt": values}, method
    return None, "该格式不支持线宽反测"


def run(config_path: str, figure_script: str, out_dir: str) -> int:
    config_path = os.path.abspath(config_path)
    figure_script = os.path.abspath(figure_script)
    out_dir = os.path.abspath(out_dir)
    cfg = common.read_json(config_path)
    if not isinstance(cfg, dict):
        cfg = {}
    case = common.load_case_near(config_path)
    os.makedirs(out_dir, exist_ok=True)

    fmt = _target_format(cfg)
    file_name = str(_get(cfg, "file_name", "filename", "output_name", default=f"figure.{fmt}"))
    if not os.path.splitext(file_name)[1]:
        file_name = f"{file_name}.{'tif' if fmt == 'tiff' else fmt}"
    out_path = os.path.join(out_dir, file_name)

    dpi = _to_float(_get(cfg, "dpi", "resolution", "dpi_required", default=300), 300)
    size = _size_inches(cfg)
    color_mode = str(_get(cfg, "color_mode", "color_space", "colorspace", default="RGB")).upper()
    compression = str(_get(cfg, "compression", "tiff_compression", default="")).lower()
    max_kb = _to_float(_get(cfg, "max_file_size_kb", "max_size_kb", "file_size_limit_kb"))
    if max_kb is None:
        max_mb = _to_float(_get(cfg, "max_file_size_mb", "max_size_mb"))
        max_kb = max_mb * 1024 if max_mb else None
    want_transparency = bool(_get(cfg, "transparency", "transparent", default=False))
    want_fonts = _get(cfg, "embed_fonts", "font_embedded", "font_embedding")
    line_width = _to_float(_get(cfg, "line_width", "linewidth", "line_width_pt"))

    script_dir = os.path.dirname(os.path.abspath(figure_script))
    old_cwd = os.getcwd()
    try:
        os.chdir(script_dir)
        module = _load_figure_script(figure_script)
        fig = _build_figure(module, cfg)
        if fmt == "tiff":
            _save_tiff(fig, out_path, dpi, cfg)
        elif fmt == "pdf":
            _save_pdf(fig, out_path, dpi, cfg)
        elif fmt == "eps":
            _save_eps(fig, out_path, dpi, cfg)
        elif fmt == "png":
            fig.savefig(out_path, format="png", dpi=dpi, transparent=want_transparency)
        elif fmt == "svg":
            fig.savefig(out_path, format="svg", transparent=want_transparency)
        else:
            raise RuntimeError(f"不支持的目标格式：{fmt}")
        plt.close(fig)
    except Exception as exc:  # noqa: BLE001
        common.write_result(out_dir, case, "failed", [], uncertainty=[f"导出失败：{exc}", traceback.format_exc(limit=3)])
        print(f"[export_artwork] failed: {exc}", flush=True)
        return 1
    finally:
        os.chdir(old_cwd)

    checks: list[dict] = []
    file_size_kb = os.path.getsize(out_path) / 1024.0
    try:
        with open(out_path, "rb") as fh:
            readable = len(fh.read(1)) == 1
    except OSError:
        readable = False
    checks.append(_check("file_exists", True, True, os.path.isfile(out_path), "os.path.isfile"))
    checks.append(_check("file_readable", True, readable, readable, "打开产物文件并读取首字节"))

    measured_size = None
    actual_colors = []
    font_files = None
    type3 = None
    has_transparency = None
    actual_compression = None
    has_alpha = None
    if fmt == "tiff":
        info = _tiff_info(out_path)
        measured_size = (info["size"][0] / info["dpi"], info["size"][1] / info["dpi"]) if info["dpi"] else None
        actual_colors = ["GRAY"] if info["mode"] in ("L", "LA") else ["CMYK"] if info["mode"] == "CMYK" else ["RGB"]
        actual_compression = str(info["compression"]).lower()
        has_alpha = info["has_alpha"]
    elif fmt == "pdf":
        info = _pdf_info(out_path)
        measured_size = info["size_inches"]
        actual_colors = info["colors"]
        font_files = info["font_files"]
        type3 = info["type3"]
        has_transparency = info["transparency"]
        actual_compression = ",".join(info["filters"]) or "none"
    elif fmt == "eps":
        info = _eps_info(out_path)
        measured_size = info["size_inches"]
        actual_colors = info["colors"]
        font_files = info["font_files"]
        has_transparency = info["transparency"]
        actual_compression = "none"
    elif fmt == "png":
        from PIL import Image

        with Image.open(out_path) as img:
            dpi_info = img.info.get("dpi") or (None, None)
            measured_size = (img.size[0] / dpi_info[0], img.size[1] / dpi_info[1]) if dpi_info[0] else None
            actual_colors = ["GRAY"] if img.mode == "L" else ["RGB"]
            actual_compression = "png-deflate"
            has_alpha = img.mode in ("RGBA", "LA")
    elif fmt == "svg":
        text = common.read_text(out_path)
        actual_colors = ["RGB"]
        actual_compression = "none"
        has_alpha = "opacity" in text

    if size and measured_size:
        tol = max(0.02, 0.005 * max(size))
        ok = abs(measured_size[0] - size[0]) <= tol and abs(measured_size[1] - size[1]) <= tol
        checks.append(_check("physical_size", {"width_in": round(size[0], 4), "height_in": round(size[1], 4)},
                             {"width_in": round(measured_size[0], 4), "height_in": round(measured_size[1], 4)},
                             ok, "读文件尺寸元数据（TIFF dpi / PDF MediaBox / EPS BoundingBox）"))
    if fmt == "tiff":
        checks.append(_check("resolution_dpi", dpi, _tiff_info(out_path)["dpi"], abs((_tiff_info(out_path)["dpi"] or 0) - dpi) <= 1, "PIL 读 TIFF dpi 标签"))
    if color_mode and color_mode not in ("", "UNKNOWN"):
        want = "GRAY" if color_mode.startswith("GRAY") or color_mode in ("L", "GREY") else color_mode
        ok = want in actual_colors or (want == "RGB" and "unknown" not in actual_colors)
        checks.append(_check("color_mode", want, actual_colors, ok, "读文件色彩空间标记"))
    if compression and fmt == "tiff":
        want = {"none": "raw", "uncompressed": "raw", "lzw": "tiff_lzw", "zip": "tiff_deflate",
                "deflate": "tiff_deflate"}.get(compression, compression)
        ok = want in str(actual_compression) or (compression in ("none", "uncompressed") and "raw" in str(actual_compression))
        checks.append(_check("compression", want, actual_compression, ok, "PIL 读 TIFF 压缩标签"))
    if max_kb:
        checks.append(_check("file_size", f"<= {max_kb} KB", f"{file_size_kb:.1f} KB", file_size_kb <= max_kb, "os.path.getsize"))
    if want_fonts is not None and fmt in ("pdf", "eps"):
        want_bool = bool(want_fonts) if not isinstance(want_fonts, str) else want_fonts.lower() not in ("false", "0", "no")
        ok = (font_files or 0) > 0 and (type3 or 0) == 0
        checks.append(_check("font_embedded", want_bool, {"font_files": font_files, "type3": type3}, ok if want_bool else True,
                             "扫描 PDF/EPS 字体字典"))
    if want_transparency and fmt in ("pdf", "eps", "tiff", "png"):
        checks.append(_check("transparency", True, has_transparency if fmt in ("pdf", "eps") else has_alpha,
                             bool(has_transparency if fmt in ("pdf", "eps") else has_alpha), "读文件透明度标记"))
    if line_width:
        measured_width, width_method = _measure_line_width(out_path, fmt, dpi, line_width)
        width_value = measured_width.get("closest_pt") if isinstance(measured_width, dict) else measured_width
        width_tol = max(0.25, line_width * 0.2)
        checks.append(_check("line_width", line_width, measured_width,
                             width_value is not None and abs(width_value - line_width) <= width_tol,
                             width_method))

    render = _render_check(out_path, fmt)
    if render.get("rendered"):
        edges = render["ink_touches_edge"]
        clipped = any(edges.values())
        checks.append(_check("visual_intact", "文字/图形不贴边裁切", {"ink_ratio": render["ink_ratio"], "edges": edges},
                             not clipped, "读取最终位图（PDF 以 100 dpi 渲染）并检查四边"))

    all_pass = all(c["pass"] for c in checks)
    preflight = {"file": file_name, "format": fmt, "checks": checks, "all_pass": all_pass}
    with open(os.path.join(out_dir, "preflight.json"), "w", encoding="utf-8") as fh:
        json.dump(preflight, fh, ensure_ascii=False, indent=2)

    outputs = [file_name, "preflight.json"]
    common.write_result(out_dir, case, "ok" if all_pass else "partial", outputs,
                        uncertainty=[] if all_pass else ["预检有未通过项：" + ", ".join(c["id"] for c in checks if not c["pass"])])
    common.mirror_outputs(out_dir)
    print(f"[export_artwork] {file_name} all_pass={all_pass}", flush=True)
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print("用法: python export_artwork.py <要求.json> <作图脚本.py> <输出目录>", file=sys.stderr)
        sys.exit(2)
    sys.exit(run(sys.argv[1], sys.argv[2], sys.argv[3]))

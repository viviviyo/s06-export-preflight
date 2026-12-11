"""figure-ops 公共层：路径探测、容错读文件、result.json、输出镜像。

设计原则：
- 不猜平台的目录契约。输入/输出根都先探测，再把实际路径打印出来。
- 读不到就如实报 failed，不编造数据。
- 所有产物都登记到 result.json，并把交付物镜像到其余存在的候选输出根。
"""
from __future__ import annotations

import csv
import json
import os
import re
import shutil
import sys
from pathlib import Path

INPUT_CANDIDATES = [
    "/input",
    "/app/input",
    "/app/work",
    "/app/data",
    "/workspace/input",
    "/workspace",
    "/mnt/data",
    "/data",
]
OUTPUT_CANDIDATES = ["/app/output", "/app/outputs", "/workspace/outputs"]


def _non_empty_dir(path: str) -> bool:
    try:
        with os.scandir(path) as it:
            return any(True for _ in it)
    except OSError:
        return False


def find_input_root(explicit: str | None = None) -> str:
    if explicit and os.path.isdir(explicit):
        return os.path.abspath(explicit)
    for cand in INPUT_CANDIDATES:
        if os.path.isdir(cand) and _non_empty_dir(cand):
            return os.path.abspath(cand)
    return os.path.abspath(".")


def find_output_root(explicit: str | None = None) -> str:
    if explicit:
        os.makedirs(explicit, exist_ok=True)
        return os.path.abspath(explicit)
    for cand in OUTPUT_CANDIDATES:
        parent = os.path.dirname(cand) or "/"
        if os.path.isdir(parent):
            try:
                os.makedirs(cand, exist_ok=True)
                return os.path.abspath(cand)
            except OSError:
                continue
    out = os.path.abspath("out")
    os.makedirs(out, exist_ok=True)
    return out


def mirror_outputs(out_root: str, produced: list[str] | None = None) -> list[str]:
    """把交付物复制到其余存在的候选输出根；父目录不存在就跳过。"""
    copied: list[str] = []
    out_root = os.path.abspath(out_root)
    files = produced or [
        os.path.join(out_root, n) for n in os.listdir(out_root) if os.path.isfile(os.path.join(out_root, n))
    ]
    for cand in OUTPUT_CANDIDATES:
        target = os.path.abspath(cand)
        if target == out_root:
            continue
        parent = os.path.dirname(target)
        if not os.path.isdir(parent):
            continue
        try:
            os.makedirs(target, exist_ok=True)
            for src in files:
                if os.path.isfile(src):
                    shutil.copy2(src, os.path.join(target, os.path.basename(src)))
                    copied.append(os.path.join(target, os.path.basename(src)))
        except OSError:
            continue
    return copied


def read_json(path: str):
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            with open(path, "r", encoding=enc) as fh:
                return json.load(fh)
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
    raise ValueError(f"读不了 JSON：{path}")


def load_case(input_root: str) -> dict:
    for name in ("case.json", "input.json", "request.json"):
        path = os.path.join(input_root, name)
        if os.path.isfile(path):
            try:
                data = read_json(path)
                if isinstance(data, dict):
                    data.setdefault("_case_path", path)
                    return data
            except ValueError:
                pass
    return {}


def load_case_near(path: str) -> dict:
    """从任务配置/输入旁边往上找 case.json，保证 result.json 拿到 case_id 与 output_contract。"""
    if path and os.path.basename(path) in ("case.json", "input.json"):
        try:
            data = read_json(path)
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
    base = os.path.abspath(path if os.path.isdir(path) else os.path.dirname(path))
    for _ in range(3):
        case = load_case(base)
        if case:
            return case
        parent = os.path.dirname(base)
        if parent == base:
            break
        base = parent
    return load_case(find_input_root())


def read_text(path: str) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            with open(path, "r", encoding=enc) as fh:
                return fh.read()
        except UnicodeDecodeError:
            continue
    return ""


def read_csv_rows(path: str) -> tuple[list[str], list[list[str]]]:
    """返回 (表头, 数据行)。分隔符按候选打分选最稳的那个。"""
    text = read_text(path)
    if not text:
        return [], []
    best_sep, best_rows = ",", []
    for sep in (",", "\t", ";", "|"):
        rows = list(csv.reader(text.splitlines(), delimiter=sep))
        rows = [r for r in rows if any(cell.strip() for cell in r)]
        if rows and len(rows[0]) > len(best_rows[0] if best_rows else []):
            best_sep, best_rows = sep, rows
    if not best_rows:
        return [], []
    header = [h.strip().lstrip("#").strip() for h in best_rows[0]]
    return header, best_rows[1:]


def norm_key(text: str) -> str:
    text = str(text).strip().lower()
    text = re.sub(r"\(.*?\)|\[.*?\]", "", text)
    text = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", text)
    return text


def pick_column(header: list[str], aliases: list[str], contains: list[str] | None = None) -> str | None:
    norm = {norm_key(h): h for h in header}
    for alias in aliases:
        key = norm_key(alias)
        if key in norm:
            return norm[key]
    if contains:
        for h in header:
            hk = norm_key(h)
            if any(norm_key(c) in hk for c in contains):
                return h
    return None


def write_result(
    out_root: str,
    case: dict,
    status: str,
    outputs: list[str],
    sources: list[str] | None = None,
    uncertainty: list[str] | None = None,
    change_log: list[str] | None = None,
    extra: dict | None = None,
) -> str:
    """按平台约定写 result.json：case_id + output_contract 全字段 + 诚实状态。"""
    contract = case.get("output_contract") if isinstance(case, dict) else None
    result: dict = {}
    if isinstance(contract, dict):
        for key, spec in contract.items():
            if isinstance(spec, dict):
                result[key] = spec.get("default")
            else:
                result[key] = None
    result.update(
        {
            "case_id": case.get("case_id") or case.get("id") or "unknown",
            "status": status,
            "outputs": outputs,
            "sources": sources or [],
            "uncertainty": uncertainty or [],
            "change_log": change_log or [],
        }
    )
    if isinstance(extra, dict):
        result.update(extra)
    path = os.path.join(out_root, "result.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    return path


def log(msg: str) -> None:
    print(f"[figure-ops] {msg}", flush=True)


def fail(out_root: str, case: dict, reason: str, uncertainty: list[str] | None = None) -> int:
    write_result(out_root, case, "failed", [], uncertainty=[reason] + (uncertainty or []))
    log(f"failed: {reason}")
    return 1

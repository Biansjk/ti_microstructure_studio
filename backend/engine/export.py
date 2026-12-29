from __future__ import annotations

import csv
import json
import math
import re
import shutil
import sys
import warnings
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs, unquote, urlparse

import numpy as np

from ..config import (
    APP_NAME,
    APP_NAME_EN,
    APP_VERSION,
    CORRELATION_METRICS,
    DEFAULT_PARAMS,
    ENGINES,
    METRICS,
    METRIC_MAP,
    OUTPUT_DIR,
    PARAM_LABELS,
    PARAM_LIMITS,
    PHASE_COLORS,
    PROJECT_ROOT,
    SAMPLE_DIR,
    STAGE_ORDER,
    STAGES,
    STATUS_LABELS,
    TISSUE_ORDER,
    TISSUE_TYPES,
    UPLOAD_IMAGE_DIR,
    merge_params,
)
from . import statistics as stats_mod
from .errors import ProcessingError
from .jsonutil import dumps_safe, json_safe

__all__ = [
    "export_dataset",
    "build_results_payload",
    "write_results_json",
    "export_figures",
    "XLSX_NAME",
    "JSON_NAME",
    "FIGURE_FILES",
    "DATASET_DIR_NAME",
    "DATASET_ZIP_NAME",
    "DATASET_CLASSES",
]

XLSX_NAME = "钛合金显微组织分析结果.xlsx"
JSON_NAME = "analysis_result.json"
FIGURE_DPI = 300
FIGURE_FILES = [
    "fig_phase_composition.png",
    "fig_equiaxed_grain_size.png",
    "fig_secondary_width.png",
    "fig_group_comparison.png",
    "fig_stage_evolution.png",
    "fig_correlation_heatmap.png",
    "fig_montage.png",
]


CORE_COMPARISON_METRICS = [
    "equiaxed_alpha_pct",
    "equiaxed_mean_ecd_um",
    "secondary_alpha_pct",
    "secondary_mean_width_um",
    "beta_pct",
]

STAGE_EVOLUTION_METRICS = [
    "equiaxed_alpha_pct",
    "equiaxed_mean_ecd_um",
    "secondary_alpha_pct",
    "secondary_mean_width_um",
    "beta_pct",
    "alpha_total_pct",
]

GROUP_COLORS: Dict[str, str] = {k: str(v.get("color", "#64748b")) for k, v in TISSUE_TYPES.items()}


def _tissue_color(tissue: str) -> str:

    info = TISSUE_TYPES.get(str(tissue)) or {}
    return str(info.get("color") or "#64748b")
PHASE_LEGEND = [
    ("equiaxed_alpha", "等轴α", PHASE_COLORS["equiaxed_alpha"]),
    ("secondary_alpha", "片层/网篮α", PHASE_COLORS["secondary_alpha"]),
    ("beta", "β相", PHASE_COLORS["beta"]),
]
PHASE_METRIC = {
    "equiaxed_alpha": "equiaxed_alpha_pct",
    "secondary_alpha": "secondary_alpha_pct",
    "beta": "beta_pct",
}
CORR_TICK_LABELS = {
    "equiaxed_alpha_pct": "等轴α含量\n(%)",
    "equiaxed_mean_ecd_um": "等轴α平均\n晶粒尺寸 (µm)",
    "secondary_alpha_pct": "片层/网篮α\n含量 (%)",
    "secondary_mean_width_um": "片层/网篮α\n平均宽度 (µm)",
    "beta_pct": "β相含量\n(%)",
    "alpha_total_pct": "α相总含量\n(%)",
}
CORR_COL_HEADERS = {
    "equiaxed_alpha_pct": "等轴α含量 (%)",
    "equiaxed_mean_ecd_um": "等轴α平均晶粒尺寸 (µm)",
    "secondary_alpha_pct": "片层/网篮α含量 (%)",
    "secondary_mean_width_um": "片层/网篮α平均宽度 (µm)",
    "beta_pct": "β相含量 (%)",
    "alpha_total_pct": "α相总含量 (%)",
}

XLSX_SHEETS = [
    ("说明", "报告说明、统计方法、舍入规则、指标定义与口径声明（本表）。"),
    ("样品汇总", "每个样本一行的关键指标、元数据与 QC 摘要。"),
    ("晶粒明细", "全部等轴α晶粒明细（含边界晶粒标记、面积、ECD、长短轴、圆度、实心度、质心）。"),
    ("二次α宽度统计", "每个样本的片层/网篮α骨架宽度统计、连通域数、平均长度与面积。"),
    ("分组统计", "按组织类型分组的描述统计（n、均值、标准差、中位数、四分位数、CV 等）。"),
    ("组间比较", "固定 EL vs EB 的 Mann–Whitney U、Welch t、Cliff's delta 与效应量（p 值为探索性）；自定义组织类型不进入检验，但参与分组描述统计与阶段趋势。"),
    ("阶段趋势", "按组织类型 × 阶段的描述统计，以及同一视场相邻阶段的配对变化。"),
    ("相关性", "Pearson / Spearman 相关矩阵及双侧 p 值（成对有效 n≥3）。"),
    ("参数", "本次分析的有效参数、默认值与取值范围/说明。"),
    ("QC 与交叉校验", "每个样本的 QC 状态/评分/标志、图像质量指标与 GMM/Otsu 交叉校验结果。"),
]

PARAM_HELP: Dict[str, str] = {
    "engine": "hybrid / gmm / otsu；主分析默认 hybrid；GMM 与 Otsu 仅用于交叉校验。",
    "analysis_max_width": "整数 1200–4096；按最长边缩放的分析分辨率（px）。",
    "crop_bottom_pct": "0–40；裁掉底部信息栏比例（%）；上传带信息栏 SEM 原图建议 13。",
    "scale_override_um_per_px": ">0 或留空；留空时使用样本标尺（scale_um_per_px）。",
    "intensity_normalize": "true / false；p1–p99 百分位拉伸，保证跨图像/阶段亮度可比。",
    "beta_sensitivity": "[-1, 1]；正值提高 β 检出（阈值下调），±1 对应阈值偏移 ∓18 归一化灰度级。",
    "equiaxed_min_thickness_um": "1.0–8.0 µm；等轴α种子最小局部厚度（2×距离变换）。",
    "equiaxed_weak_thickness_um": "0.3–3.0 µm；二次α种子最大局部厚度，须小于等轴α最小厚度（自动收敛）。",
    "min_grain_area_um2": "4–500 µm²；等轴α最小晶粒面积。",
    "min_secondary_area_um2": "0.03–20 µm²；二次α最小连通域面积。",
    "smooth_sigma_px": "0–4 px；预处理高斯平滑 σ。",
    "grain_split_h_um": "0.2–3.0 µm；等轴晶粒 h-maxima 分水岭分割深度。",
    "border_grains_excluded": "true / false；尺寸统计是否剔除接触视场边界的晶粒（grain_count 仍含边界晶粒）。",
    "cross_check": "true / false；是否运行 GMM 与 Otsu 交叉校验。",
    "tissue_type_override": "null / 内置或自定义 tissue_type（如 equiaxed_lamellar / equiaxed_basketweave / custom_xxxxxxxx）；仅覆盖本次分析，不覆盖样本元数据。",
}

GROUP_BY_LABELS = {
    "tissue_type": "组织类型",
    "stage": "阶段",
    "field": "视场",
    "stage_key": "阶段代码",
    "short_name": "样本简称",
    "name": "样本名称",
    "source": "数据来源",
}


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _num(value: Any) -> Optional[float]:
    if value is None or isinstance(value, (bool, np.bool_)):
        return None
    if isinstance(value, (int, float, np.integer, np.floating)):
        try:
            v = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
    elif isinstance(value, str):
        try:
            v = float(value.strip())
        except (TypeError, ValueError):
            return None
    else:
        return None
    if not math.isfinite(v):
        return None
    return v


def _dig(obj: Any, *keys: str) -> Any:
    cur = obj
    for key in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return cur


def _display_width(text: Any) -> int:

    s = str(text)
    if not s:
        return 0
    best = 0
    for line in s.split("\n"):
        w = 0.0
        for ch in line:
            w += 2.0 if ord(ch) > 0x2E7F else 1.0
        best = max(best, w)
    return int(math.ceil(best))


def _display_text(value: Any) -> str:
    if isinstance(value, (bool, np.bool_)):
        return "是" if value else "否"
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (float, np.floating)):
        v = float(value)
        if not math.isfinite(v):
            return ""
        if abs(v - round(v)) < 1e-12 and abs(v) < 1e9:
            return str(int(round(v)))
        return f"{v:.4f}".rstrip("0").rstrip(".")
    return str(value)


def _metric_header(metric: str) -> str:
    info = METRIC_MAP.get(metric) or {}
    label = info.get("label", metric)
    unit = info.get("unit", "")
    return f"{label} ({unit})" if unit else label


def _corr_col_header(metric: str) -> str:
    if metric in CORR_COL_HEADERS:
        return CORR_COL_HEADERS[metric]
    return _metric_header(metric)


def _fmt_p_short(p: Optional[float]) -> str:
    if p is None:
        return "p=n/a"
    if p < 0.001:
        return "p<0.001"
    return f"p={p:.4g}"


def _fmt_signed(value: Optional[float], decimals: int) -> str:
    if value is None:
        return "—"
    v = float(value)
    if v == 0:
        return f"{0.0:.{decimals}f}"
    return f"{v:+.{decimals}f}"


def _p_number_format(value: Any) -> str:

    v = _num(value)
    if v is None or v == 0:
        return "0.0000"
    a = abs(v)
    if a < 0.001:
        return "0.000E+00"
    if a < 0.01:
        return "0.000000"
    if a < 0.1:
        return "0.00000"
    return "0.0000"


def _resolve_params(params: Any, results: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    if params is not None:
        try:
            return json_safe(merge_params(dict(params)))
        except Exception:
            pass
    for r in results:
        if isinstance(r, dict) and isinstance(r.get("params"), dict):
            return json_safe(dict(r["params"]))
    return json_safe(merge_params(None))


def _infer_source(results: Sequence[Dict[str, Any]], source: Optional[str] = None) -> str:
    if source in ("builtin", "uploads", "mixed"):
        return str(source)
    srcs = set()
    for r in results:
        if isinstance(r, dict):
            s = r.get("sample")
            if isinstance(s, dict) and s.get("source"):
                srcs.add(str(s["source"]))
    if len(srcs) == 1:
        return next(iter(srcs))
    if len(srcs) > 1:
        return "mixed"
    return "builtin"


def _file_entry(path: Path, out_dir: Path, kind: str) -> Dict[str, Any]:
    p = Path(path)
    try:
        rel = p.resolve().relative_to(Path(out_dir).resolve()).as_posix()
    except (ValueError, OSError):
        rel = p.name
    size = p.stat().st_size if p.is_file() else 0
    return {"name": p.name, "kind": kind, "size": int(size), "path": str(p.resolve()), "rel": rel}


def _sample_views(results: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:

    valid, _ = stats_mod.validate_results(results)
    views: List[Dict[str, Any]] = []
    for r in valid:
        analysis = r.get("analysis") or {}
        sample = r.get("sample") or {}
        views.append(
            {
                "meta": stats_mod.sample_meta(r),
                "metrics": stats_mod.extract_metrics(r),
                "analysis": analysis,
                "sample": sample,
                "result": r,
            }
        )
    return views


def _tissue_index(tissue: str) -> int:
    return TISSUE_ORDER.index(tissue) if tissue in TISSUE_ORDER else 9


def _stage_index(stage: str) -> int:
    return STAGE_ORDER.index(stage) if stage in STAGE_ORDER else 9


def _order_views(views: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(
        views,
        key=lambda v: (
            _tissue_index(v["meta"]["tissue_type"]),
            _stage_index(v["meta"]["stage"]),
            str(v["meta"]["field"]),
            v["meta"]["id"],
        ),
    )


def _tissue_present(views: Sequence[Dict[str, Any]]) -> List[str]:
    seen = list(dict.fromkeys(v["meta"]["tissue_type"] for v in views))
    ordered = [t for t in TISSUE_ORDER if t in seen]
    return ordered + [t for t in seen if t not in ordered]


def _observed_stages(views: Sequence[Dict[str, Any]]) -> List[str]:
    seen = list(dict.fromkeys(v["meta"]["stage"] for v in views))
    ordered = [s for s in STAGE_ORDER if s in seen]
    return ordered + [s for s in seen if s not in ordered]


def _stage_color(stage: str) -> str:
    for s in STAGES:
        if s.get("value") == stage:
            return str(s.get("color", "#64748b"))
    return "#64748b"


def _qc_flags_text(qc: Dict[str, Any]) -> str:
    flags = qc.get("flags") if isinstance(qc, dict) else None
    if not isinstance(flags, list) or not flags:
        return "无"
    parts = []
    for f in flags:
        if not isinstance(f, dict):
            parts.append(str(f))
            continue
        level = f.get("level") or "info"
        code = f.get("code") or ""
        msg = f.get("message") or ""
        text = f"[{level}] {code}"
        if msg:
            text += f": {msg}"
        parts.append(text)
    return "；".join(parts)


def _export_xlsx(views: Sequence[Dict[str, Any]], stats_obj: Dict[str, Any], out_dir: Path,
                 params: Dict[str, Any], *, source: str, generated_at: str) -> List[Dict[str, Any]]:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    ordered = _order_views(views)
    n = len(ordered)
    metrics = list(stats_mod.METRIC_KEYS)
    font_name = "Microsoft YaHei"

    header_fill = PatternFill("solid", fgColor="1F3864")
    header_font = Font(name=font_name, bold=True, color="FFFFFF", size=10)
    title_font = Font(name=font_name, bold=True, size=16, color="1F3864")
    subtitle_font = Font(name=font_name, size=10, color="475569")
    section_fill = PatternFill("solid", fgColor="DCE6F1")
    section_font = Font(name=font_name, bold=True, size=11, color="1F3864")
    body_font = Font(name=font_name, size=10)
    bold_font = Font(name=font_name, size=10, bold=True)
    note_font = Font(name=font_name, size=9, color="475569")
    key_font = Font(name=font_name, size=9, color="334155")
    label_fill = PatternFill("solid", fgColor="F8FAFC")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    align_center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    align_left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    align_left_top = Alignment(horizontal="left", vertical="top", wrap_text=True)
    align_right = Alignment(horizontal="right", vertical="center")

    def write_header(ws, row: int, headers: Sequence[str], height: float = 34) -> None:
        for ci, h in enumerate(headers, start=1):
            c = ws.cell(row=row, column=ci, value=h)
            c.fill = header_fill
            c.font = header_font
            c.alignment = align_center
            c.border = border
        ws.row_dimensions[row].height = height

    def write_table(ws, headers: Sequence[str], rows: Sequence[Sequence[Any]], *, start_row: int = 1,
                    formats: Optional[Dict[int, Any]] = None, widths: Optional[Dict[int, float]] = None,
                    freeze: Optional[str] = "A2", autofilter: bool = True,
                    header_height: float = 34, max_width: float = 30, min_width: float = 8) -> int:
        write_header(ws, start_row, headers, height=header_height)
        for ri, row in enumerate(rows):
            excel_row = start_row + 1 + ri
            for ci in range(len(headers)):
                val = row[ci] if ci < len(row) else None
                cell = ws.cell(row=excel_row, column=ci + 1)
                if val is not None and val != "":
                    cell.value = val
                cell.font = body_font
                cell.border = border
                if isinstance(val, (int, float, np.integer, np.floating)) and not isinstance(val, bool):
                    cell.alignment = align_right
                    fmt = (formats or {}).get(ci)
                    if fmt is not None:
                        cell.number_format = fmt(val) if callable(fmt) else fmt
                else:
                    cell.alignment = align_left
        for ci, h in enumerate(headers):
            if widths and ci in widths:
                w = float(widths[ci])
            else:
                w = float(max(_display_width(h), 6))
                for row in rows[:200]:
                    if ci < len(row) and row[ci] is not None:
                        w = max(w, float(_display_width(_display_text(row[ci]))))
                w = min(max_width, max(min_width, w + 2.0))
            ws.column_dimensions[get_column_letter(ci + 1)].width = w
        if freeze:
            ws.freeze_panes = freeze
        if autofilter and rows:
            ws.auto_filter.ref = f"A{start_row}:{get_column_letter(len(headers))}{start_row + len(rows)}"
        return start_row + len(rows) + 1

    wb = Workbook()
    wb.properties.title = "钛合金显微组织分析结果"
    wb.properties.creator = "Ti-Microstructure Studio"
    wb.properties.subject = "钛合金显微组织定量分析"
    wb.properties.description = f"generated_at={generated_at}; n_samples={n}; source={source}"


    ws = wb.active
    ws.title = "说明"
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 112
    r = 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
    c = ws.cell(row=r, column=1, value="钛合金显微组织定量分析结果")
    c.font = title_font
    c.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[r].height = 32
    r += 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
    c = ws.cell(row=r, column=1, value=f"{APP_NAME} · {APP_NAME_EN}（v{APP_VERSION}）")
    c.font = subtitle_font
    c.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[r].height = 20
    r += 2

    def add_section(title: str) -> None:
        nonlocal r
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        cell = ws.cell(row=r, column=1, value=title)
        cell.font = section_font
        cell.fill = section_fill
        cell.alignment = Alignment(horizontal="left", vertical="center")
        for ci in (1, 2):
            ws.cell(row=r, column=ci).border = border
        ws.row_dimensions[r].height = 22
        r += 1

    def add_info(label: str, value: Any) -> None:
        nonlocal r
        a = ws.cell(row=r, column=1, value=label)
        a.font = bold_font
        a.fill = label_fill
        a.alignment = align_left_top
        a.border = border
        b = ws.cell(row=r, column=2, value=str(value))
        b.font = body_font
        b.alignment = align_left_top
        b.border = border
        lines = max(1, math.ceil(_display_width(str(value)) / 100.0))
        ws.row_dimensions[r].height = max(20.0, min(140.0, 15.0 * lines + 8.0))
        r += 1

    def add_metric_row(key: str, text: str) -> None:
        nonlocal r
        a = ws.cell(row=r, column=1, value=key)
        a.font = key_font
        a.fill = label_fill
        a.alignment = align_left_top
        a.border = border
        b = ws.cell(row=r, column=2, value=text)
        b.font = body_font
        b.alignment = align_left_top
        b.border = border
        lines = max(1, math.ceil(_display_width(text) / 100.0))
        ws.row_dimensions[r].height = max(18.0, min(80.0, 15.0 * lines + 6.0))
        r += 1

    n_by_tissue: Dict[str, int] = {}
    for v in ordered:
        tt = v["meta"]["tissue_type"]
        n_by_tissue[tt] = n_by_tissue.get(tt, 0) + 1
    tissue_bits = "；".join(
        f"{TISSUE_TYPES.get(t, {}).get('short', t)} {TISSUE_TYPES.get(t, {}).get('label', t)} {cnt} 张"
        for t, cnt in n_by_tissue.items()
    )
    source_label = {
        "builtin": "内置数据集 builtin（准原位 SEM 图像）",
        "uploads": "上传图像 uploads",
        "mixed": "混合数据源（builtin + uploads）",
    }.get(source, str(source))
    eng_key = params.get("engine", "hybrid")
    eng_info = next((e for e in ENGINES if e.get("value") == eng_key), None)
    eng_label = f"{eng_key}（{eng_info['label']}）" if eng_info else str(eng_key)
    p_text = "；".join(
        f"{PARAM_LABELS.get(k, k)}={_param_text(k, params.get(k, DEFAULT_PARAMS.get(k)))}" for k in DEFAULT_PARAMS
    )

    add_info("生成时间", generated_at)
    add_info("数据来源", source_label)
    add_info("样本数量", f"{n} 张（{tissue_bits}）" if tissue_bits else "0 张")
    add_info("分析引擎", eng_label)
    add_info("分析参数", p_text)
    add_info(
        "统计方法",
        "分组描述统计：n、均值、样本标准差（ddof=1）、中位数、Q1/Q3（线性插值）、IQR、最小值、最大值、CV；"
        "组间比较（固定 EL vs EB）：双侧 Mann–Whitney U 检验、双侧 Welch t 检验（不等方差）、Cliff's delta（全部两两比较）与效应量；"
        "阶段趋势：按组织类型 × 阶段汇总，并对同一 field 在相邻阶段配对计算变化（后一阶段 − 前一阶段）；"
        "相关性：Pearson 与 Spearman 相关及双侧 p 值（成对有效 n≥3）。",
    )
    _custom_counts = {}
    for v in ordered:
        tt = v["meta"]["tissue_type"]
        if tt not in ("equiaxed_lamellar", "equiaxed_basketweave"):
            _custom_counts[tt] = _custom_counts.get(tt, 0) + 1
    _custom_count_txt = "".join(
        f"、{TISSUE_TYPES.get(t, {}).get('short', t)} {TISSUE_TYPES.get(t, {}).get('label', t)} {c} 张"
        for t, c in _custom_counts.items()
    )
    add_info(
        "p 值说明（探索性）",
        f"样本量小（EL {sum(1 for v in ordered if v['meta']['tissue_type'] == 'equiaxed_lamellar')} 张、"
        f"EB {sum(1 for v in ordered if v['meta']['tissue_type'] == 'equiaxed_basketweave')} 张{_custom_count_txt}），"
        "所有 p 值仅作探索性、描述性参考，不构成确证性统计推断；p 值保留 4 位有效数字。",
    )
    add_info(
        "舍入与缺失值",
        "四舍五入（ROUND_HALF_UP）：百分比 2 位小数；长度/尺寸（µm）3 位小数；晶粒数等计数均值 2 位小数；"
        "CV 与相关系数 4 位小数；Cliff's delta 3 位小数；p 值 4 位有效数字。n=1 时标准差与 CV 记为 0；n=0 时统计量为空；"
        "缺失指标不静默丢弃，按指标单独记录有效 n；四分位数采用线性插值；相关系数要求成对有效样本 n≥3 且两序列均非常数。",
    )
    add_info(
        "统计口径",
        "等轴α晶粒尺寸为等效圆直径（ECD = 2√(A/π)），默认剔除接触视场边界的晶粒；片层/网篮α宽度为骨架处 2×距离变换的局部厚度样本统计；"
        "相含量为二维截面面积分数；未做 3D 体视学修正。阶段配对仅在同一组织类型内、同一 field 的相邻阶段均有样本时进行。",
    )
    add_section("工作表结构")
    for sheet_name, desc in XLSX_SHEETS:
        add_info(sheet_name, desc)
    add_section("指标定义（CSV 字段键 ↔ 中文名称）")
    for m in METRICS:
        unit = f"，单位 {m['unit']}" if m.get("unit") else ""
        add_metric_row(m["key"], f"{m['label']}{('（' + m['unit'] + '）') if m.get('unit') else ''}：{m.get('description', '')}")
    add_section("相位与分组配色")
    add_info("相位配色", "等轴α #f97316（RGB 249,115,22）；片层/网篮α #3b82f6（RGB 59,130,246）；β相 #10b981（RGB 16,185,129）。图表与纯相图使用同一配色。")
    _all_tissues = _tissue_present(ordered)
    _color_bits = "；".join(
        f"{TISSUE_TYPES.get(t, {}).get('short', t)} {TISSUE_TYPES.get(t, {}).get('label', t)} {_tissue_color(t)}"
        for t in _all_tissues
    )
    add_info("分组配色", _color_bits + "。" if _color_bits else "EL 等轴+片层 #d97706；EB 等轴+网篮 #2563eb。")
    if _custom_counts:
        _custom_bits = "；".join(
            f"{TISSUE_TYPES.get(t, {}).get('label', t)}（简称 {TISSUE_TYPES.get(t, {}).get('short', t)}，二次α称“{TISSUE_TYPES.get(t, {}).get('secondary_label', '二次α')}”，{c} 张）"
            for t, c in _custom_counts.items()
        )
        add_info(
            "自定义组织类型",
            _custom_bits + "。自定义类型沿用同一套三相位（等轴α / 二次α / β相）形态–灰度混合分割与量测算法，仅组织名称、二次α名称、配色与分组不同；"
            "其样本参与分组织描述统计、阶段趋势、批量对比与相组成/晶粒/宽度/分组对比/阶段演化/拼图等图；组间显著性检验仍固定为 EL vs EB（自定义组不进入 p 值/Cliff's δ 检验）。",
        )
    add_section("局限与声明")
    add_info(
        "方法局限",
        "无人工像素级金标准标注；分割基于衬度 + 形态物理先验的无监督/半监督引擎，验证依赖全量视觉复核、跨引擎一致性（GMM/Otsu 交叉校验）、参数敏感性与统计合理性。"
        "GMM/Otsu 仅作交叉校验与冷启动对照，不作为独立真值。上传图像若未提供标尺则按默认 0.05 µm/px 估算并标记未核验，绝对尺寸解释需谨慎。",
    )
    add_info(
        "数据声明",
        "本工作簿全部数值均由实际分割与量测算法计算得到（图表与表格同源），未使用任何人工编造或文献引用数值；p 值探索性、样本量小，结论需结合金相与工艺背景解释。",
    )
    add_info("生成工具", f"{APP_NAME}（{APP_NAME_EN}）v{APP_VERSION}；Python + NumPy/SciPy/OpenCV/scikit-image/matplotlib/openpyxl。")


    ws = wb.create_sheet("样品汇总")
    ws.sheet_view.showGridLines = False
    headers = [
        "样本ID", "样本名称", "视场", "组织类型代码", "组织类型", "二次α名称", "阶段", "阶段代码", "数据来源",
        "视场宽 (µm)", "标尺 (µm/px)", "分析宽度 (px)", "分析高度 (px)", "有效视场面积 (µm²)", "分析引擎",
    ]
    headers += [_metric_header(k) for k in metrics]
    headers += [
        "边界晶粒数 (个)", "有效晶粒数 (个)", "QC 状态", "QC 评分", "交叉校验最大差异 (pp)", "最大差异引擎", "人工修正", "备注",
    ]
    fmt: Dict[int, Any] = {9: "0.0", 10: "0.000000", 11: "0", 12: "0", 13: "0.00"}
    for offset, k in enumerate(metrics):
        unit = METRIC_MAP[k].get("unit", "")
        fmt[15 + offset] = "0.00" if unit == "%" else ("0.000" if unit == "µm" else "0")
    base = 15 + len(metrics)
    fmt.update({base: "0", base + 1: "0", base + 3: "0", base + 4: "0.00"})
    widths: Dict[int, float] = {
        0: 15, 1: 28, 2: 8, 3: 20, 4: 12, 5: 10, 6: 11, 7: 8, 8: 9, 9: 10, 10: 12, 11: 10, 12: 10, 13: 12, 14: 10,
        base + 2: 10, base + 3: 8, base + 4: 14, base + 5: 12, base + 6: 8, base + 7: 22,
    }
    for offset, k in enumerate(metrics):
        widths[15 + offset] = 15 if METRIC_MAP[k].get("unit") == "%" else (16 if METRIC_MAP[k].get("unit") == "µm" else 13)
    rows = []
    for v in ordered:
        meta = v["meta"]
        analysis = v["analysis"]
        result = v["result"]
        sample = v["sample"]
        qc = analysis.get("qc") or {}
        cc = qc.get("cross_check") or {}
        eq = analysis.get("equiaxed_alpha") or {}
        row = [
            meta["id"], meta["name"], meta["field"], meta["tissue_type"], meta["tissue_label"], meta["secondary_label"],
            meta["stage"], meta["stage_key"], meta["source"] or source,
            _num(sample.get("field_width_um")), _num(sample.get("scale_um_per_px")),
            _num(analysis.get("width")), _num(analysis.get("height")), _num(analysis.get("roi_area_um2")),
            str((result.get("engine") or {}).get("key") or ""),
        ]
        row += [v["metrics"][k] for k in metrics]
        row += [
            _num(eq.get("border_grain_count")), _num(eq.get("valid_grain_count")),
            STATUS_LABELS.get(qc.get("status"), str(qc.get("status") or "")), _num(qc.get("score")),
            _num(cc.get("max_delta_pp")), str(cc.get("max_delta_engine") or ""),
            "是" if _dig(result, "manual", "edited") else "否", str(sample.get("notes") or ""),
        ]
        rows.append(row)
    write_table(ws, headers, rows, formats=fmt, widths=widths, freeze="A2", header_height=44)


    ws = wb.create_sheet("晶粒明细")
    ws.sheet_view.showGridLines = False
    headers = [
        "样本ID", "样本名称", "视场", "组织类型代码", "组织类型", "阶段", "晶粒ID", "面积 (µm²)",
        "等效圆直径 ECD (µm)", "长轴 (µm)", "短轴 (µm)", "长宽比", "圆度", "实心度 (solidity)", "边界晶粒",
        "质心 x (µm)", "质心 y (µm)", "质心 x (px)", "质心 y (px)",
    ]
    fmt = {
        7: "0.000", 8: "0.000", 9: "0.000", 10: "0.000", 11: "0.000", 12: "0.000", 13: "0.000",
        15: "0.000", 16: "0.000", 17: "0", 18: "0",
    }
    widths = {0: 15, 1: 26, 2: 8, 3: 20, 4: 12, 5: 10, 6: 8}
    rows = []
    for v in ordered:
        meta = v["meta"]
        grains = _dig(v["analysis"], "equiaxed_alpha", "grains")
        if not isinstance(grains, list):
            continue
        for gi, g in enumerate(grains, start=1):
            if not isinstance(g, dict):
                continue
            rows.append([
                meta["id"], meta["name"], meta["field"], meta["tissue_type"], meta["tissue_label"], meta["stage"],
                _num(g.get("id")) if g.get("id") is not None else gi,
                _num(g.get("area_um2")), _num(g.get("ecd_um")), _num(g.get("major_um")), _num(g.get("minor_um")),
                _num(g.get("aspect_ratio")), _num(g.get("circularity")), _num(g.get("solidity")),
                "是" if g.get("border") else "否",
                _num(g.get("cx_um")), _num(g.get("cy_um")), _num(g.get("cx_px")), _num(g.get("cy_px")),
            ])
    write_table(ws, headers, rows, formats=fmt, widths=widths, freeze="A2")


    ws = wb.create_sheet("二次α宽度统计")
    ws.sheet_view.showGridLines = False
    headers = [
        "样本ID", "样本名称", "视场", "组织类型代码", "组织类型", "二次α名称", "阶段", "骨架样本数 n",
        "平均宽度 (µm)", "中位宽度 (µm)", "宽度标准差 (µm)", "P10 (µm)", "P25 (µm)", "P75 (µm)", "P90 (µm)",
        "IQR (µm)", "CV", "连通域数", "平均长度 (µm)", "骨架总长 (µm)", "二次α面积 (µm²)", "二次α含量 (%)",
    ]
    fmt = {
        7: "0", 8: "0.000", 9: "0.000", 10: "0.000", 11: "0.000", 12: "0.000", 13: "0.000", 14: "0.000",
        15: "0.000", 16: "0.0000", 17: "0", 18: "0.000", 19: "0.0", 20: "0.00", 21: "0.00",
    }
    widths = {0: 15, 1: 26, 2: 8, 3: 20, 4: 12, 5: 10, 6: 11, 7: 10, 21: 12}
    rows = []
    for v in ordered:
        meta = v["meta"]
        sec = v["analysis"].get("secondary_alpha") or {}
        w = sec.get("width") or {}
        rows.append([
            meta["id"], meta["name"], meta["field"], meta["tissue_type"], meta["tissue_label"], meta["secondary_label"],
            meta["stage"], _num(w.get("n")), _num(w.get("mean_um")), _num(w.get("median_um")), _num(w.get("std_um")),
            _num(w.get("p10_um")), _num(w.get("p25_um")), _num(w.get("p75_um")), _num(w.get("p90_um")),
            _num(w.get("iqr_um")), _num(w.get("cv")), _num(sec.get("component_count")), _num(sec.get("mean_length_um")),
            _num(sec.get("total_skeleton_length_um")), _num(sec.get("area_um2")), v["metrics"]["secondary_alpha_pct"],
        ])
    write_table(ws, headers, rows, formats=fmt, widths=widths, freeze="A2")


    ws = wb.create_sheet("分组统计")
    ws.sheet_view.showGridLines = False
    headers = [
        "分组字段", "分组键", "分组名称", "二次α名称", "指标键", "指标名称", "单位", "n",
        "均值", "标准差", "中位数", "Q1", "Q3", "IQR", "最小值", "最大值", "CV",
    ]
    fmt = {7: "0", 8: "0.0000", 9: "0.0000", 10: "0.0000", 11: "0.0000", 12: "0.0000", 13: "0.0000", 14: "0.0000", 15: "0.0000", 16: "0.0000"}
    widths = {0: 12, 1: 18, 2: 14, 3: 10, 4: 28, 5: 24, 6: 8, 7: 6, 16: 10}
    rows = []
    group_by = str(stats_obj.get("group_by") or "tissue_type")
    group_by_label = GROUP_BY_LABELS.get(group_by, group_by)
    for g in stats_obj.get("groups") or []:
        for k in metrics:
            desc = (g.get("metrics") or {}).get(k) or {}
            unit = METRIC_MAP[k].get("unit", "")
            rows.append([
                group_by_label, g.get("key"), g.get("label"), g.get("secondary_label"), k,
                METRIC_MAP[k].get("label", k), unit, desc.get("n"),
                _num(desc.get("mean")), _num(desc.get("std")), _num(desc.get("median")), _num(desc.get("q1")),
                _num(desc.get("q3")), _num(desc.get("iqr")), _num(desc.get("min")), _num(desc.get("max")),
                _num(desc.get("cv")),
            ])


    write_table(ws, headers, rows, formats=fmt, widths=widths, freeze="A2")
    for ri, row in enumerate(rows):
        k = row[4]
        dec = stats_mod.metric_decimals(k)
        nf = "0.00" if dec == 2 else "0.000"
        for ci in (8, 9, 10, 11, 12, 13, 14, 15):
            cell = ws.cell(row=2 + ri, column=ci + 1)
            cell.number_format = nf


    ws = wb.create_sheet("组间比较")
    ws.sheet_view.showGridLines = False
    headers = [
        "指标键", "指标名称", "单位", "组A代码", "组A名称", "组B代码", "组B名称", "n_A", "n_B",
        "均值_A", "均值_B", "差值 (A−B)", "Mann–Whitney U p 值", "Welch t p 值", "Cliff's delta", "效应量", "p 值说明",
    ]
    fmt = {7: "0", 8: "0", 9: "0.0000", 10: "0.0000", 11: "0.0000", 12: _p_number_format, 13: _p_number_format, 14: "0.000"}
    widths = {0: 28, 1: 24, 2: 7, 3: 20, 4: 12, 5: 20, 6: 12, 7: 6, 8: 6, 9: 11, 10: 11, 11: 12, 12: 16, 13: 13, 14: 11, 15: 9, 16: 22}
    rows = []
    for c_ in stats_obj.get("comparisons") or []:
        k = c_.get("metric", "")
        dec = stats_mod.metric_decimals(k)
        fmt_dec = "0.00" if dec == 2 else "0.000"
        for ci in (9, 10, 11):
            fmt[ci] = fmt_dec
        rows.append([
            k, c_.get("label"), c_.get("unit"), c_.get("group_a"), c_.get("group_a_label", ""),
            c_.get("group_b"), c_.get("group_b_label", ""), c_.get("n_a"), c_.get("n_b"),
            _num(c_.get("mean_a")), _num(c_.get("mean_b")), _num(c_.get("diff_a_minus_b")),
            _num(c_.get("p_mannwhitney")), _num(c_.get("p_welch")), _num(c_.get("cliffs_delta")),
            str(c_.get("effect") or ""), str(c_.get("p_note") or ""),
        ])

    write_header(ws, 1, headers, height=44)
    for ri, row in enumerate(rows):
        excel_row = 2 + ri
        k = row[0]
        dec = stats_mod.metric_decimals(k)
        nf = "0.00" if dec == 2 else "0.000"
        for ci, val in enumerate(row):
            cell = ws.cell(row=excel_row, column=ci + 1)
            if val is not None and val != "":
                cell.value = val
            cell.font = body_font
            cell.border = border
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                cell.alignment = align_right
                if ci in (9, 10, 11):
                    cell.number_format = nf
                elif ci in (12, 13):
                    cell.number_format = _p_number_format(val)
                elif ci == 14:
                    cell.number_format = "0.000"
                elif ci in (7, 8):
                    cell.number_format = "0"
            else:
                cell.alignment = align_left
    for ci, w in widths.items():
        ws.column_dimensions[get_column_letter(ci + 1)].width = w
    ws.freeze_panes = "A2"
    if rows:
        ws.auto_filter.ref = f"A1:Q{1 + len(rows)}"


    ws = wb.create_sheet("阶段趋势")
    ws.sheet_view.showGridLines = False
    trend_widths = {0: 16, 1: 12, 2: 28, 3: 24, 4: 8, 5: 12, 6: 12, 7: 9, 8: 13, 9: 48}
    for ci, w in trend_widths.items():
        ws.column_dimensions[get_column_letter(ci + 1)].width = w

    def t_section(title: str, ncols: int) -> None:
        nonlocal r
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncols)
        cell = ws.cell(row=r, column=1, value=title)
        cell.font = section_font
        cell.fill = section_fill
        cell.alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[r].height = 22
        r += 1

    r = 1
    t_section("一、阶段汇总（按组织类型 × 阶段的描述统计；n 为该阶段该指标的有效样本数）", 9)
    block1_headers = ["组织类型代码", "组织类型", "指标键", "指标名称", "单位", "阶段", "n", "均值", "标准差"]
    write_header(ws, r, block1_headers, height=30)
    r += 1
    for trend in stats_obj.get("stage_trends") or []:
        for stg in trend.get("stages") or []:
            for k in metrics:
                desc = (stg.get("metrics") or {}).get(k) or {}
                nf = "0.00" if stats_mod.metric_decimals(k) == 2 else "0.000"
                vals = [
                    trend.get("tissue_type"), trend.get("label"), k, METRIC_MAP[k].get("label", k),
                    METRIC_MAP[k].get("unit", ""), stg.get("stage"), desc.get("n"),
                    _num(desc.get("mean")), _num(desc.get("std")),
                ]
                for ci, val in enumerate(vals):
                    cell = ws.cell(row=r, column=ci + 1)
                    if val is not None and val != "":
                        cell.value = val
                    cell.font = body_font
                    cell.border = border
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        cell.alignment = align_right
                        if ci == 6:
                            cell.number_format = "0"
                        elif ci in (7, 8):
                            cell.number_format = nf
                    else:
                        cell.alignment = align_left
                r += 1
    r += 1
    t_section("二、同视场相邻阶段配对变化（配对 delta = 后一阶段 − 前一阶段；仅当同一 field 在相邻两阶段均有有效样本时配对）", 10)
    block2_headers = ["组织类型代码", "组织类型", "指标键", "指标名称", "单位", "起始阶段", "结束阶段", "配对数 n", "平均变化量", "各场次变化（field: Δ）"]
    write_header(ws, r, block2_headers, height=30)
    r += 1
    for trend in stats_obj.get("stage_trends") or []:
        for pc in trend.get("paired_changes") or []:
            k = pc.get("metric", "")
            dec = stats_mod.metric_decimals(k)
            nf = "0.00" if dec == 2 else "0.000"
            pairs_text = "；".join(
                f"{p.get('field')}: {_fmt_signed(_num(p.get('delta')), dec)}"
                for p in (pc.get("pairs") or []) if isinstance(p, dict)
            )
            vals = [
                trend.get("tissue_type"), trend.get("label"), k, METRIC_MAP[k].get("label", k),
                METRIC_MAP[k].get("unit", ""), pc.get("from"), pc.get("to"), pc.get("n_pairs"),
                _num(pc.get("mean_delta")), pairs_text,
            ]
            for ci, val in enumerate(vals):
                cell = ws.cell(row=r, column=ci + 1)
                if val is not None and val != "":
                    cell.value = val
                cell.font = body_font
                cell.border = border
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    cell.alignment = align_right
                    if ci == 7:
                        cell.number_format = "0"
                    elif ci == 8:
                        cell.number_format = nf
                else:
                    cell.alignment = align_left
            r += 1
    r += 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=10)
    cell = ws.cell(row=r, column=1, value="注：若同一 field 在同一阶段有多个样本，先取该阶段该指标均值再配对；阶段顺序为 初始态 → 阶段一 → 阶段二（自定义阶段按出现顺序追加）；样本量小，配对变化仅作描述性参考。")
    cell.font = note_font
    cell.alignment = align_left_top
    ws.row_dimensions[r].height = 30
    ws.freeze_panes = "A3"


    ws = wb.create_sheet("相关性")
    ws.sheet_view.showGridLines = False
    corr = stats_obj.get("correlations") or {}
    c_metrics = corr.get("metrics") or []
    c_keys = [m.get("key") for m in c_metrics]
    c_labels = [m.get("label", m.get("key")) for m in c_metrics]
    col_headers = ["指标键", "指标名称"] + [_corr_col_header(k) for k in c_keys]
    corr_widths = {0: 28, 1: 26}
    for j in range(len(c_keys)):
        corr_widths[2 + j] = 18
    blocks = [
        ("一、Pearson 相关系数 r（全部样本；成对有效 n≥3）", "pearson", False),
        ("二、Pearson 相关 p 值（双侧；小样本，探索性）", "p_pearson", True),
        ("三、Spearman 秩相关系数 ρ（全部样本；成对有效 n≥3）", "spearman", False),
        ("四、Spearman 相关 p 值（双侧；小样本，探索性）", "p_spearman", True),
    ]
    r = 1
    ncols_corr = 2 + len(c_keys)
    for title, key, is_p in blocks:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=max(ncols_corr, 2))
        cell = ws.cell(row=r, column=1, value=title)
        cell.font = section_font
        cell.fill = section_fill
        cell.alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[r].height = 22
        r += 1
        write_header(ws, r, col_headers, height=46)
        r += 1
        mat = corr.get(key) or []
        for i, k in enumerate(c_keys):
            row_vals = [k, c_labels[i]]
            for j in range(len(c_keys)):
                val = mat[i][j] if i < len(mat) and isinstance(mat[i], list) and j < len(mat[i]) else None
                row_vals.append(val)
            for ci, val in enumerate(row_vals):
                cell = ws.cell(row=r, column=ci + 1)
                if val is not None:
                    cell.value = val
                cell.font = body_font
                cell.border = border
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    cell.alignment = align_right
                    cell.number_format = _p_number_format(val) if is_p else "0.0000"
                else:
                    cell.alignment = align_left
            r += 1
        r += 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=max(ncols_corr, 2))
    cell = ws.cell(row=r, column=1, value="注：相关系数保留 4 位小数、p 值保留 4 位有效数字；成对有效样本 n≥3 且两序列均非常数才计算，否则留空；小样本 p 值仅作探索性参考。")
    cell.font = note_font
    cell.alignment = align_left_top
    ws.row_dimensions[r].height = 30
    for ci, w in corr_widths.items():
        ws.column_dimensions[get_column_letter(ci + 1)].width = w
    ws.freeze_panes = "C1"


    ws = wb.create_sheet("参数")
    ws.sheet_view.showGridLines = False
    param_widths = {0: 28, 1: 34, 2: 28, 3: 22, 4: 76}
    for ci, w in param_widths.items():
        ws.column_dimensions[get_column_letter(ci + 1)].width = w
    r = 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
    cell = ws.cell(row=r, column=1, value="一、分析参数（本次有效取值、默认值与说明）")
    cell.font = section_font
    cell.fill = section_fill
    cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[r].height = 22
    r += 1
    write_header(ws, r, ["参数键", "参数名称", "本次取值", "默认值", "取值范围 / 说明"], height=30)
    r += 1
    param_start = r
    for key in DEFAULT_PARAMS:
        cur_cell, cur_fmt = _param_cell(key, params.get(key, DEFAULT_PARAMS.get(key)))
        default_text = _param_text(key, DEFAULT_PARAMS.get(key))
        vals = [key, PARAM_LABELS.get(key, key), cur_cell, default_text, PARAM_HELP.get(key, "")]
        for ci, val in enumerate(vals):
            cell = ws.cell(row=r, column=ci + 1)
            if val is not None:
                cell.value = val
            cell.font = key_font if ci == 0 else body_font
            cell.border = border
            if isinstance(val, (int, float)) and not isinstance(val, bool) and ci == 2:
                cell.alignment = align_right
                if cur_fmt:
                    cell.number_format = cur_fmt
            else:
                cell.alignment = align_left_top if ci in (2, 4) else align_left
        lines = max(1, math.ceil(_display_width(str(PARAM_HELP.get(key, ""))) / 75.0))
        ws.row_dimensions[r].height = max(20.0, 15.0 * lines + 6.0)
        r += 1
    param_end = r - 1
    ws.auto_filter.ref = f"A{param_start - 1}:E{param_end}"
    r += 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
    cell = ws.cell(row=r, column=1, value="二、引擎说明")
    cell.font = section_font
    cell.fill = section_fill
    cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[r].height = 22
    r += 1
    for ci, h in enumerate(["引擎键", "引擎名称", "说明"], start=1):
        cell = ws.cell(row=r, column=ci, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = align_center
        cell.border = border
    ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=5)
    for ci in (3, 4, 5):
        ws.cell(row=r, column=ci).border = border
        ws.cell(row=r, column=ci).fill = header_fill
    r += 1
    for e in ENGINES:
        vals = [e.get("value"), e.get("label"), e.get("description", "")]
        for ci, val in enumerate(vals, start=1):
            cell = ws.cell(row=r, column=ci, value=val)
            cell.font = body_font
            cell.border = border
            cell.alignment = align_left_top if ci == 3 else align_left
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=5)
        for ci in (4, 5):
            ws.cell(row=r, column=ci).border = border
        ws.row_dimensions[r].height = max(22.0, 15.0 * math.ceil(_display_width(str(e.get("description", ""))) / 74.0) + 8.0)
        r += 1
    r += 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
    cell = ws.cell(row=r, column=1, value="三、补充说明")
    cell.font = section_font
    cell.fill = section_fill
    cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[r].height = 22
    r += 1
    extra_notes = [
        "β 检出灵敏度：∈[-1, 1]，0 为默认；正值提高 β 检出（阈值下调），负值降低；±1 对应阈值偏移 ∓18 归一化灰度级（实际阈值以引擎记录为准）。",
        "分析分辨率：按最长边缩放；默认 2400 px。内置样本原图宽已为 2400 px，故分析尺寸与样本尺寸一致。",
        "边界晶粒：border_grains_excluded=true 时，等轴α尺寸统计剔除接触视场边界的晶粒；grain_count 指标仍含边界晶粒；valid_grain_count 为纳入尺寸统计的晶粒数。",
        "组织类型覆盖：tissue_type_override 仅覆盖本次分析的组织类型，不写回样本元数据；统计与导出分组一律取样本元数据（tissue_type / stage）。",
        "标尺：按样本 scale_um_per_px 或视场宽换算；上传图像未提供标尺时使用默认 0.05 µm/px 并标记 scale_unverified=true，此时绝对尺寸仅供参考。",
        "统计口径：所有统计与图表基于本次传入的 AnalysisResult；若某样本分析失败则不会出现在导出结果中（错误记录见 analysis_result.json 的 errors）。",
    ]
    for note in extra_notes:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
        cell = ws.cell(row=r, column=1, value=note)
        cell.font = body_font
        cell.alignment = align_left_top
        for ci in range(1, 6):
            ws.cell(row=r, column=ci).border = border
        ws.row_dimensions[r].height = max(20.0, 15.0 * math.ceil(_display_width(note) / 160.0) + 8.0)
        r += 1
    ws.freeze_panes = "A3"


    ws = wb.create_sheet("QC 与交叉校验")
    ws.sheet_view.showGridLines = False
    headers = [
        "样本ID", "样本名称", "视场", "组织类型代码", "阶段", "QC 状态", "QC 状态代码", "QC 评分", "QC 标志",
        "图像 p05", "图像 p50", "图像 p95", "动态范围", "饱和比例 (%)", "信噪比 SNR",
        "交叉校验最大差异 (pp)", "最大差异引擎",
        "GMM β含量 (%)", "GMM 等轴α含量 (%)", "GMM 二次α含量 (%)", "GMM β Dice", "GMM 总体一致率 (%)",
        "Otsu β含量 (%)", "Otsu 等轴α含量 (%)", "Otsu 二次α含量 (%)", "Otsu β Dice", "Otsu 总体一致率 (%)",
        "人工修正", "人工修改像素占比 (%)",
    ]
    fmt = {
        7: "0", 9: "0.0", 10: "0.0", 11: "0.0", 12: "0.0", 13: "0.00", 14: "0.00", 15: "0.00",
        17: "0.00", 18: "0.00", 19: "0.00", 20: "0.000", 21: "0.00",
        22: "0.00", 23: "0.00", 24: "0.00", 25: "0.000", 26: "0.00", 28: "0.0000",
    }
    widths = {0: 15, 1: 26, 2: 8, 3: 20, 4: 10, 5: 10, 6: 9, 7: 7, 8: 46, 9: 8, 10: 8, 11: 8, 12: 9, 13: 10, 14: 9, 15: 12, 16: 12, 27: 8}
    rows = []
    for v in ordered:
        meta = v["meta"]
        result = v["result"]
        analysis = v["analysis"]
        qc = analysis.get("qc") or {}
        img = qc.get("image") or {}
        cc = qc.get("cross_check") or {}
        engines = cc.get("engines") or {}
        gmm = engines.get("gmm") or {}
        otsu = engines.get("otsu") or {}
        manual = result.get("manual") or {}
        rows.append([
            meta["id"], meta["name"], meta["field"], meta["tissue_type"], meta["stage"],
            STATUS_LABELS.get(qc.get("status"), str(qc.get("status") or "")), str(qc.get("status") or ""),
            _num(qc.get("score")), _qc_flags_text(qc),
            _num(img.get("p05")), _num(img.get("p50")), _num(img.get("p95")), _num(img.get("dynamic_range")),
            _num(img.get("saturation_pct")), _num(img.get("snr")),
            _num(cc.get("max_delta_pp")), str(cc.get("max_delta_engine") or ""),
            _num(gmm.get("beta_pct")), _num(gmm.get("equiaxed_alpha_pct")), _num(gmm.get("secondary_alpha_pct")),
            _num(gmm.get("beta_dice")), _num(gmm.get("overall_agreement_pct")),
            _num(otsu.get("beta_pct")), _num(otsu.get("equiaxed_alpha_pct")), _num(otsu.get("secondary_alpha_pct")),
            _num(otsu.get("beta_dice")), _num(otsu.get("overall_agreement_pct")),
            "是" if manual.get("edited") else "否", _num(manual.get("edited_pixels_pct")),
        ])
    write_table(ws, headers, rows, formats=fmt, widths=widths, freeze="A2", header_height=46)

    wb.active = 0
    path = out_dir / XLSX_NAME
    wb.save(path)
    return [_file_entry(path, out_dir, "xlsx")]


def _csv_cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, (bool, np.bool_)):
        return "true" if bool(value) else "false"
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        v = float(value)
        if not math.isfinite(v):
            return ""
        return 0.0 if v == 0 else v
    return str(value)


def _write_csv(path: Path, headers: Sequence[str], rows: Sequence[Sequence[Any]], out_dir: Path) -> Dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(list(headers))
        for row in rows:
            writer.writerow([_csv_cell(v) for v in row])
    return _file_entry(path, out_dir, "csv")


def _export_csv(views: Sequence[Dict[str, Any]], stats_obj: Dict[str, Any], out_dir: Path, *, source: str) -> List[Dict[str, Any]]:
    ordered = _order_views(views)
    metrics = list(stats_mod.METRIC_KEYS)
    files: List[Dict[str, Any]] = []


    headers = [
        "sample_id", "name", "short_name", "field", "tissue_type", "tissue_label", "secondary_label", "stage", "stage_key", "source",
        "field_width_um", "scale_um_per_px", "analysis_width_px", "analysis_height_px", "roi_area_um2", "engine",
    ] + metrics + [
        "equiaxed_border_grain_count", "equiaxed_valid_grain_count", "secondary_component_count",
        "secondary_total_skeleton_length_um", "qc_status", "qc_score", "qc_flags",
        "cross_check_max_delta_pp", "cross_check_max_delta_engine", "manual_edited", "manual_edited_pixels_pct", "notes",
    ]
    rows = []
    for v in ordered:
        meta = v["meta"]
        analysis = v["analysis"]
        sample = v["sample"]
        result = v["result"]
        qc = analysis.get("qc") or {}
        cc = qc.get("cross_check") or {}
        eq = analysis.get("equiaxed_alpha") or {}
        sec = analysis.get("secondary_alpha") or {}
        manual = result.get("manual") or {}
        row = [
            meta["id"], meta["name"], meta["short_name"], meta["field"], meta["tissue_type"], meta["tissue_label"],
            meta["secondary_label"], meta["stage"], meta["stage_key"], meta["source"] or source,
            _num(sample.get("field_width_um")), _num(sample.get("scale_um_per_px")),
            _num(analysis.get("width")), _num(analysis.get("height")), _num(analysis.get("roi_area_um2")),
            (result.get("engine") or {}).get("key") or "",
        ]
        row += [v["metrics"][k] for k in metrics]
        row += [
            _num(eq.get("border_grain_count")), _num(eq.get("valid_grain_count")), _num(sec.get("component_count")),
            _num(sec.get("total_skeleton_length_um")), qc.get("status") or "", _num(qc.get("score")),
            _qc_flags_text(qc), _num(cc.get("max_delta_pp")), cc.get("max_delta_engine") or "",
            bool(manual.get("edited")), _num(manual.get("edited_pixels_pct")), str(sample.get("notes") or ""),
        ]
        rows.append(row)
    files.append(_write_csv(out_dir / "samples_summary.csv", headers, rows, out_dir))


    headers = [
        "sample_id", "sample_name", "field", "tissue_type", "tissue_label", "secondary_label", "stage", "stage_key",
        "grain_id", "area_um2", "ecd_um", "major_um", "minor_um", "aspect_ratio", "circularity", "solidity", "border",
        "cx_um", "cy_um", "cx_px", "cy_px",
    ]
    rows = []
    for v in ordered:
        meta = v["meta"]
        grains = _dig(v["analysis"], "equiaxed_alpha", "grains")
        if not isinstance(grains, list):
            continue
        for gi, g in enumerate(grains, start=1):
            if not isinstance(g, dict):
                continue
            rows.append([
                meta["id"], meta["name"], meta["field"], meta["tissue_type"], meta["tissue_label"], meta["secondary_label"],
                meta["stage"], meta["stage_key"], _num(g.get("id")) if g.get("id") is not None else gi,
                _num(g.get("area_um2")), _num(g.get("ecd_um")), _num(g.get("major_um")), _num(g.get("minor_um")),
                _num(g.get("aspect_ratio")), _num(g.get("circularity")), _num(g.get("solidity")), bool(g.get("border")),
                _num(g.get("cx_um")), _num(g.get("cy_um")), _num(g.get("cx_px")), _num(g.get("cy_px")),
            ])
    files.append(_write_csv(out_dir / "grains_equiaxed.csv", headers, rows, out_dir))


    headers = [
        "sample_id", "sample_name", "field", "tissue_type", "tissue_label", "secondary_label", "stage", "stage_key",
        "width_n", "mean_um", "median_um", "std_um", "p10_um", "p25_um", "p75_um", "p90_um", "iqr_um", "cv",
        "component_count", "mean_length_um", "total_skeleton_length_um", "area_um2", "secondary_alpha_pct",
    ]
    rows = []
    for v in ordered:
        meta = v["meta"]
        sec = v["analysis"].get("secondary_alpha") or {}
        w = sec.get("width") or {}
        rows.append([
            meta["id"], meta["name"], meta["field"], meta["tissue_type"], meta["tissue_label"], meta["secondary_label"],
            meta["stage"], meta["stage_key"], _num(w.get("n")), _num(w.get("mean_um")), _num(w.get("median_um")),
            _num(w.get("std_um")), _num(w.get("p10_um")), _num(w.get("p25_um")), _num(w.get("p75_um")),
            _num(w.get("p90_um")), _num(w.get("iqr_um")), _num(w.get("cv")), _num(sec.get("component_count")),
            _num(sec.get("mean_length_um")), _num(sec.get("total_skeleton_length_um")), _num(sec.get("area_um2")),
            v["metrics"]["secondary_alpha_pct"],
        ])
    files.append(_write_csv(out_dir / "secondary_width_stats.csv", headers, rows, out_dir))


    headers = ["sample_id", "field", "tissue_type", "stage", "bin_index", "bin_left_um", "bin_right_um", "bin_width_um", "count"]
    rows = []
    for v in ordered:
        meta = v["meta"]
        hist = _dig(v["analysis"], "histograms", "secondary_width")
        if not isinstance(hist, dict):
            continue
        edges = hist.get("edges_um")
        counts = hist.get("counts")
        if not isinstance(edges, list) or not isinstance(counts, list):
            continue
        for bi, count in enumerate(counts):
            if bi + 1 >= len(edges):
                break
            lo, hi = _num(edges[bi]), _num(edges[bi + 1])
            if lo is None or hi is None:
                continue
            rows.append([meta["id"], meta["field"], meta["tissue_type"], meta["stage"], bi, lo, hi, _num(hist.get("bin_width_um")), count])
    files.append(_write_csv(out_dir / "secondary_width_histogram.csv", headers, rows, out_dir))


    headers = [
        "group_by", "group_key", "group_label", "secondary_label", "metric", "metric_label", "unit",
        "n", "mean", "std", "median", "q1", "q3", "iqr", "min", "max", "cv",
    ]
    group_by = str(stats_obj.get("group_by") or "tissue_type")
    rows = []
    for g in stats_obj.get("groups") or []:
        for k in metrics:
            desc = (g.get("metrics") or {}).get(k) or {}
            rows.append([
                group_by, g.get("key"), g.get("label"), g.get("secondary_label"), k, METRIC_MAP[k].get("label", k),
                METRIC_MAP[k].get("unit", ""), desc.get("n"), _num(desc.get("mean")), _num(desc.get("std")),
                _num(desc.get("median")), _num(desc.get("q1")), _num(desc.get("q3")), _num(desc.get("iqr")),
                _num(desc.get("min")), _num(desc.get("max")), _num(desc.get("cv")),
            ])
    files.append(_write_csv(out_dir / "group_stats.csv", headers, rows, out_dir))


    headers = [
        "metric", "label", "unit", "group_a", "group_b", "group_a_label", "group_b_label", "n_a", "n_b",
        "mean_a", "mean_b", "diff_a_minus_b", "p_mannwhitney", "p_welch", "cliffs_delta", "effect", "p_note",
    ]
    rows = []
    for c_ in stats_obj.get("comparisons") or []:
        rows.append([
            c_.get("metric"), c_.get("label"), c_.get("unit"), c_.get("group_a"), c_.get("group_b"),
            c_.get("group_a_label", ""), c_.get("group_b_label", ""), c_.get("n_a"), c_.get("n_b"),
            _num(c_.get("mean_a")), _num(c_.get("mean_b")), _num(c_.get("diff_a_minus_b")),
            _num(c_.get("p_mannwhitney")), _num(c_.get("p_welch")), _num(c_.get("cliffs_delta")),
            c_.get("effect") or "", c_.get("p_note") or "",
        ])
    files.append(_write_csv(out_dir / "comparisons.csv", headers, rows, out_dir))


    headers = [
        "tissue_type", "label", "secondary_label", "stage", "sample_ids", "metric", "metric_label", "unit", "n", "mean", "std",
    ]
    rows = []
    for trend in stats_obj.get("stage_trends") or []:
        for stg in trend.get("stages") or []:
            for k in metrics:
                desc = (stg.get("metrics") or {}).get(k) or {}
                rows.append([
                    trend.get("tissue_type"), trend.get("label"), trend.get("secondary_label"), stg.get("stage"),
                    ";".join(str(s) for s in (stg.get("sample_ids") or [])), k, METRIC_MAP[k].get("label", k),
                    METRIC_MAP[k].get("unit", ""), desc.get("n"), _num(desc.get("mean")), _num(desc.get("std")),
                ])
    files.append(_write_csv(out_dir / "stage_trends.csv", headers, rows, out_dir))


    headers = [
        "tissue_type", "label", "secondary_label", "metric", "metric_label", "unit",
        "from_stage", "to_stage", "n_pairs", "mean_delta", "pairs",
    ]
    rows = []
    for trend in stats_obj.get("stage_trends") or []:
        for pc in trend.get("paired_changes") or []:
            k = pc.get("metric", "")
            pairs = [p for p in (pc.get("pairs") or []) if isinstance(p, dict)]
            rows.append([
                trend.get("tissue_type"), trend.get("label"), trend.get("secondary_label"), k,
                METRIC_MAP[k].get("label", k), METRIC_MAP[k].get("unit", ""), pc.get("from"), pc.get("to"),
                pc.get("n_pairs"), _num(pc.get("mean_delta")),
                json.dumps([{"field": p.get("field"), "delta": _num(p.get("delta"))} for p in pairs], ensure_ascii=False),
            ])
    files.append(_write_csv(out_dir / "stage_paired_changes.csv", headers, rows, out_dir))


    corr = stats_obj.get("correlations") or {}
    c_metrics = corr.get("metrics") or []
    c_keys = [m.get("key") for m in c_metrics]
    c_labels = [m.get("label", m.get("key")) for m in c_metrics]

    def corr_rows(matrix_key: str) -> Tuple[List[str], List[List[Any]]]:
        mat = corr.get(matrix_key) or []
        out_headers = ["metric", "label"] + c_keys
        out_rows = []
        for i, k in enumerate(c_keys):
            row = [k, c_labels[i]]
            for j in range(len(c_keys)):
                val = mat[i][j] if i < len(mat) and isinstance(mat[i], list) and j < len(mat[i]) else None
                row.append(_num(val))
            out_rows.append(row)
        return out_headers, out_rows

    for fname, key in (
        ("correlations_pearson.csv", "pearson"),
        ("correlations_spearman.csv", "spearman"),
        ("correlations_pearson_p.csv", "p_pearson"),
        ("correlations_spearman_p.csv", "p_spearman"),
    ):
        h, rws = corr_rows(key)
        files.append(_write_csv(out_dir / fname, h, rws, out_dir))

    return files


def build_results_payload(
    results: Sequence[Dict[str, Any]],
    stats_obj: Optional[Dict[str, Any]] = None,
    params: Any = None,
    *,
    source: Optional[str] = None,
    errors: Optional[Sequence[Dict[str, Any]]] = None,
    generated_at: Optional[str] = None,
) -> Dict[str, Any]:

    valid, skipped = stats_mod.validate_results(results)
    if not stats_obj:
        stats_obj = stats_mod.compute_stats(valid, generated_at=generated_at)
    gen_at = generated_at or _now_iso()
    payload: Dict[str, Any] = {
        "generated_at": gen_at,
        "app": APP_NAME,
        "app_en": APP_NAME_EN,
        "version": APP_VERSION,
        "source": _infer_source(valid, source),
        "n_samples": len(valid),
        "params": _resolve_params(params, valid),
        "stats": stats_obj,
        "results": valid,
        "errors": list(errors or []),
    }
    if skipped:
        payload["skipped_results"] = skipped
    return json_safe(payload)


def write_results_json(
    path: Path,
    results: Sequence[Dict[str, Any]],
    stats_obj: Optional[Dict[str, Any]] = None,
    params: Any = None,
    *,
    source: Optional[str] = None,
    errors: Optional[Sequence[Dict[str, Any]]] = None,
    generated_at: Optional[str] = None,
) -> Dict[str, Any]:

    payload = build_results_payload(
        results, stats_obj, params, source=source, errors=errors, generated_at=generated_at
    )
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = dumps_safe(payload, indent=2)
    if not text.endswith("\n"):
        text += "\n"
    p.write_text(text, encoding="utf-8")
    return payload


def _export_json(results: Sequence[Dict[str, Any]], stats_obj: Dict[str, Any], out_dir: Path,
                 params: Dict[str, Any], *, source: str, errors: Sequence[Dict[str, Any]], generated_at: str) -> List[Dict[str, Any]]:
    path = out_dir / JSON_NAME
    write_results_json(path, results, stats_obj, params, source=source, errors=errors, generated_at=generated_at)
    return [_file_entry(path, out_dir, "json")]


def export_dataset(
    results: Sequence[Dict[str, Any]],
    stats: Optional[Dict[str, Any]],
    out_dir: Path,
    formats: Optional[Sequence[str]] = None,
    *,
    params: Any = None,
    source: Optional[str] = None,
    errors: Optional[Sequence[Dict[str, Any]]] = None,
    generated_at: Optional[str] = None,
) -> Dict[str, Any]:


    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    gen_at = generated_at or _now_iso()
    valid, _ = stats_mod.validate_results(results)
    params_resolved = _resolve_params(params, valid)
    src = _infer_source(valid, source)
    errs = [dict(e) for e in (errors or [])]
    if not stats:
        stats = stats_mod.compute_stats(valid, generated_at=gen_at)
    views = _sample_views(valid)

    fmt_list = list(formats) if formats is not None else ["xlsx", "csv", "figures", "json"]
    if isinstance(fmt_list, str):
        fmt_list = [fmt_list]
    norm: List[str] = []
    for f in fmt_list:
        key = str(f).strip().lower()
        if key not in ("xlsx", "csv", "figures", "json", "dataset"):
            raise ValueError(f"不支持的导出格式：{f}（支持 xlsx、csv、figures、json、dataset）")
        if key not in norm:
            norm.append(key)

    files: List[Dict[str, Any]] = []
    if "xlsx" in norm:
        files += _export_xlsx(views, stats, out_dir, params_resolved, source=src, generated_at=gen_at)
    if "csv" in norm:
        files += _export_csv(views, stats, out_dir, source=src)
    if "json" in norm:
        files += _export_json(results, stats, out_dir, params_resolved, source=src, errors=errs, generated_at=gen_at)
    if "figures" in norm:
        files += export_figures(views, stats, out_dir, source=src, generated_at=gen_at)
    if "dataset" in norm:
        files += _export_dataset_format(
            views, out_dir, params_resolved, source=src, generated_at=gen_at, errors=errs
        )

    out_resolved = out_dir.resolve()
    return {
        "files": files,
        "dir": str(out_resolved),
        "n_samples": len(views),
        "formats": norm,
        "generated_at": gen_at,
    }


def _param_cell(key: str, value: Any) -> Tuple[Any, Optional[str]]:

    if value is None:
        if key == "scale_override_um_per_px":
            return ("自动（按样本标尺）", None)
        if key == "tissue_type_override":
            return ("无（按样本元数据）", None)
        return ("—", None)
    if isinstance(value, (bool, np.bool_)):
        return ("是" if bool(value) else "否", None)
    if isinstance(value, (int, float, np.integer, np.floating)):
        v = float(value)
        if key == "analysis_max_width":
            return (int(round(v)), "0")
        if key == "beta_sensitivity":
            return (0.0 if v == 0 else v, "0.000")
        if key == "crop_bottom_pct":
            return (0.0 if v == 0 else v, "0.0")
        return (0.0 if v == 0 else v, "0.00")
    if key == "engine":
        info = next((e for e in ENGINES if e.get("value") == value), None)
        return (f"{value}（{info['label']}）" if info else str(value), None)
    if key == "tissue_type_override":
        info = TISSUE_TYPES.get(str(value))
        return (f"{value}（{info['label']}）" if info else str(value), None)
    return (str(value), None)


def _param_text(key: str, value: Any) -> str:
    cell, fmt = _param_cell(key, value)
    if fmt and isinstance(cell, (int, float)):
        if fmt == "0":
            return str(int(cell))
        dec = len(fmt.split(".")[1]) if "." in fmt else 0
        return f"{float(cell):.{dec}f}"
    return str(cell)


_PLT = None
_MPL_READY = False
_MPL_FONT: Optional[str] = None
_MPL_FONTS: List[str] = []
_MPL_CANDIDATES = [
    "Microsoft YaHei",
    "SimHei",
    "Noto Sans SC",
    "Source Han Sans SC",
    "DengXian",
    "WenQuanYi Micro Hei",
    "PingFang SC",
    "Heiti SC",
    "STHeiti",
    "SimSun",
    "Arial Unicode MS",
]


def _mpl():

    global _PLT, _MPL_READY, _MPL_FONT, _MPL_FONTS
    import matplotlib

    if "matplotlib.pyplot" not in sys.modules:
        try:
            matplotlib.use("Agg", force=True)
        except Exception:
            pass
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    if not _MPL_READY:
        try:
            names = {f.name for f in font_manager.fontManager.ttflist}
        except Exception:
            names = set()
        available = [c for c in _MPL_CANDIDATES if c in names]
        chosen = available[0] if available else None
        matplotlib.rcParams["font.family"] = "sans-serif"
        matplotlib.rcParams["font.sans-serif"] = available + ["DejaVu Sans"]

        matplotlib.rcParams["axes.unicode_minus"] = False
        matplotlib.rcParams.update(
            {
                "font.size": 10,
                "axes.titlesize": 11,
                "axes.labelsize": 9.5,
                "xtick.labelsize": 8.5,
                "ytick.labelsize": 8.5,
                "legend.fontsize": 8.5,
                "figure.facecolor": "white",
                "axes.facecolor": "white",
                "savefig.facecolor": "white",
                "axes.edgecolor": "#64748b",
                "axes.linewidth": 0.8,
                "xtick.color": "#334155",
                "ytick.color": "#334155",
                "text.color": "#0f172a",
                "axes.labelcolor": "#0f172a",
                "axes.titlecolor": "#0f172a",
                "grid.color": "#cbd5e1",
                "legend.frameon": False,
            }
        )
        _MPL_FONT = chosen
        _MPL_FONTS = available
        _MPL_READY = True
    _PLT = plt
    return plt


def mpl_font() -> Optional[str]:

    _mpl()
    return _MPL_FONT


def _save_fig(fig, path: Path) -> None:
    plt = _mpl()
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(
        str(p),
        dpi=FIGURE_DPI,
        bbox_inches="tight",
        facecolor="white",
        edgecolor="none",
        pad_inches=0.2,
    )
    plt.close(fig)


def _placeholder(ax, text: str, *, fontsize: float = 10.5) -> None:
    ax.set_axis_off()
    ax.text(
        0.5, 0.5, text, ha="center", va="center", fontsize=fontsize, color="#64748b",
        transform=ax.transAxes, wrap=True,
    )


def _style_axes(ax, *, grid_axis: str = "y") -> None:
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    if grid_axis:
        ax.grid(axis=grid_axis, alpha=0.25, linestyle="--")
        ax.set_axisbelow(True)


def _resolve_one_artifact(value: Any, output_dir: Optional[Path] = None) -> Optional[Path]:

    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    bases: List[Path] = []
    if output_dir is not None:
        bases.append(Path(output_dir))
    bases += [Path(OUTPUT_DIR), Path(PROJECT_ROOT)]
    if raw.startswith("/api/media/artifact"):
        try:
            parsed = urlparse(raw)
            qs = parse_qs(parsed.query)
            rel = unquote((qs.get("path") or [""])[0] or "")
        except Exception:
            rel = ""
        if not rel:
            return None
        rel_p = Path(rel)
        candidates = [rel_p] if rel_p.is_absolute() else [b / rel_p for b in bases]
        for cand in candidates:
            try:
                if cand.is_file():
                    return cand
            except OSError:
                continue
        return None
    if raw.startswith("/api/media/sample/"):
        return None
    p = Path(raw)
    if p.is_absolute():
        try:
            return p if p.is_file() else None
        except OSError:
            return None
    for base in bases:
        try:
            cand = (base / raw).resolve()
            if cand.is_file():
                return cand
        except (OSError, ValueError):
            continue
    return None


def _resolve_artifacts(result: Any, output_dir: Optional[Path] = None) -> Dict[str, Optional[Path]]:

    out: Dict[str, Optional[Path]] = {}
    if not isinstance(result, dict):
        return out
    keys = ("original", "overlay", "labels", "grains", "confidence")
    ap = result.get("artifact_paths")
    if isinstance(ap, dict):
        for key in keys:
            p = _resolve_one_artifact(ap.get(key), output_dir)
            if p is not None:
                out[key] = p
    arts = result.get("artifacts")
    if isinstance(arts, dict):
        for key in keys:
            if key in out:
                continue
            p = _resolve_one_artifact(arts.get(key), output_dir)
            if p is not None:
                out[key] = p
    return out


def _resolve_sample_image(sample: Any) -> Optional[Path]:
    if not isinstance(sample, dict):
        return None
    name = str(sample.get("filename") or "").strip()
    if not name:
        return None
    p = Path(name)
    cands: List[Path] = []
    if p.is_absolute():
        cands.append(p)
    else:
        cands += [Path(SAMPLE_DIR) / p.name, Path(UPLOAD_IMAGE_DIR) / p.name, Path(OUTPUT_DIR) / p, Path(PROJECT_ROOT) / p]
    for cand in cands:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def _load_preview_image(path: Optional[Path], max_w: int = 1100) -> Optional[np.ndarray]:
    if path is None:
        return None
    try:
        from PIL import Image

        with Image.open(path) as im:
            rgb = im.convert("RGB")
            if rgb.width > max_w:
                f = max_w / float(rgb.width)
                rgb = rgb.resize((max_w, max(1, int(round(rgb.height * f)))), Image.LANCZOS)
            return np.asarray(rgb)
    except Exception:
        return None


def _rebin_hist(edges: Sequence[float], counts: Sequence[float], common_edges: np.ndarray) -> np.ndarray:

    out = np.zeros(len(common_edges) - 1, dtype=float)
    n = min(len(edges) - 1, len(counts))
    for k in range(n):
        c = float(counts[k])
        if c <= 0:
            continue
        lo, hi = float(edges[k]), float(edges[k + 1])
        if hi <= lo:
            continue
        for j in range(len(common_edges) - 1):
            clo, chi = float(common_edges[j]), float(common_edges[j + 1])
            overlap = min(hi, chi) - max(lo, clo)
            if overlap > 0:
                out[j] += c * overlap / (hi - lo)
    return out


def _fig_phase_composition(views: Sequence[Dict[str, Any]], stats_obj: Dict[str, Any], path: Path) -> None:
    plt = _mpl()
    ordered = _order_views(views)
    tissues = _tissue_present(ordered)
    stages = _observed_stages(ordered)
    fig = plt.figure(figsize=(13.8, 8.8))
    gs = fig.add_gridspec(2, 1, height_ratios=[1.0, 1.4], hspace=0.46, top=0.89, bottom=0.135, left=0.075, right=0.985)
    ax1 = fig.add_subplot(gs[0])
    bars: List[Tuple[str, Dict[str, float], int]] = []
    for tissue in tissues:
        for stage in stages:
            sub = [v for v in ordered if v["meta"]["tissue_type"] == tissue and v["meta"]["stage"] == stage]
            if not sub:
                continue
            vals: Dict[str, float] = {}
            for ph, _, _ in PHASE_LEGEND:
                key = PHASE_METRIC[ph]
                vs = [float(v["metrics"][key]) for v in sub if v["metrics"][key] is not None]
                vals[ph] = float(np.mean(vs)) if vs else 0.0
            short = TISSUE_TYPES.get(tissue, {}).get("short", tissue)
            bars.append((f"{short}·{stage}\n(n={len(sub)})", vals, len(sub)))
    if not bars:
        _placeholder(ax1, "无相组成数据")
    else:
        x = np.arange(len(bars))
        bottom = np.zeros(len(bars))
        for ph, label, color in PHASE_LEGEND:
            heights = np.array([b[1][ph] for b in bars], dtype=float)
            ax1.bar(x, heights, bottom=bottom, width=0.60, color=color, edgecolor="white", linewidth=0.6, label=label, zorder=2)
            for i, h in enumerate(heights):
                if h >= 4.0:
                    ax1.text(x[i], bottom[i] + h / 2.0, f"{h:.1f}", ha="center", va="center", fontsize=7.2, color="white", fontweight="bold", zorder=3)
            bottom += heights
        ax1.set_xticks(x)
        ax1.set_xticklabels([b[0] for b in bars], fontsize=8.2)
        ax1.set_ylim(0, 100)
        ax1.set_ylabel("面积分数 (%)")
        ax1.set_title("(a) 组织类型 × 阶段平均相组成", loc="left", fontsize=11.5, fontweight="bold")
        _style_axes(ax1)
        ax1.legend(loc="upper right", ncol=3, frameon=False, fontsize=8.6, bbox_to_anchor=(1.0, 1.13))

    ax2 = fig.add_subplot(gs[1])
    if not ordered:
        _placeholder(ax2, "无样本数据")
    else:
        x = np.arange(len(ordered))
        bottom = np.zeros(len(ordered))
        for ph, label, color in PHASE_LEGEND:
            key = PHASE_METRIC[ph]
            heights = np.array([float(v["metrics"][key] or 0.0) for v in ordered], dtype=float)
            ax2.bar(x, heights, bottom=bottom, width=0.72, color=color, edgecolor="white", linewidth=0.5, label=label, zorder=2)
            bottom += heights
        labels = [f"{v['meta']['short_name']}\n{v['meta']['stage_key'] or v['meta']['stage']}" for v in ordered]
        ax2.set_xticks(x)
        ax2.set_xticklabels(labels, fontsize=7.8)
        ax2.set_ylim(0, 110)
        ax2.set_yticks([0, 20, 40, 60, 80, 100])
        ax2.set_ylabel("面积分数 (%)")
        ax2.set_xlabel("样本（视场 · 阶段）")
        ax2.set_title("(b) 各样本相组成（按组织类型与阶段排序）", loc="left", fontsize=11.5, fontweight="bold")
        _style_axes(ax2)
        tissue_seq = [v["meta"]["tissue_type"] for v in ordered]
        for i in range(1, len(tissue_seq)):
            if tissue_seq[i] != tissue_seq[i - 1]:
                ax2.axvline(i - 0.5, color="#94a3b8", linestyle="--", linewidth=0.9, zorder=1)
        start = 0
        for i in range(1, len(ordered) + 1):
            if i == len(ordered) or tissue_seq[i] != tissue_seq[start]:
                tt = tissue_seq[start]
                info = TISSUE_TYPES.get(tt, {})
                ax2.text(
                    (start + i - 1) / 2.0, 102.0,
                    f"{info.get('short', tt)} {info.get('label', tt)}（n={i - start}）",
                    ha="center", va="bottom", fontsize=9.0, color=info.get("color", "#334155"), fontweight="bold",
                )
                start = i

    fig.suptitle("相组成分析（面积分数，%）", fontsize=14, fontweight="bold", y=0.975)
    fig.text(
        0.5, 0.015,
        "注：相含量为二维截面面积分数；相配色 橙=等轴α、蓝=片层/网篮α、绿=β相；数据来自实测分割结果，未做 3D 体视学修正。",
        ha="center", fontsize=8.4, color="#64748b",
    )
    _save_fig(fig, path)


def _fig_equiaxed_grain_size(views: Sequence[Dict[str, Any]], stats_obj: Dict[str, Any], path: Path) -> None:
    plt = _mpl()
    ordered = _order_views(views)
    tissues = _tissue_present(ordered)
    fig = plt.figure(figsize=(13.8, 5.8))
    gs = fig.add_gridspec(1, 2, width_ratios=[1.0, 1.38], wspace=0.26, left=0.075, right=0.985, top=0.845, bottom=0.17)
    ax_a = fig.add_subplot(gs[0])
    ax_b = fig.add_subplot(gs[1])


    items = []
    for tissue in tissues:
        vals = [
            float(v["metrics"]["equiaxed_mean_ecd_um"])
            for v in ordered
            if v["meta"]["tissue_type"] == tissue and v["metrics"]["equiaxed_mean_ecd_um"] is not None
        ]
        if vals:
            items.append((tissue, vals))
    if not items:
        _placeholder(ax_a, "无等轴α晶粒尺寸数据")
    else:
        positions = list(range(1, len(items) + 1))
        data = [it[1] for it in items]
        colors = [_tissue_color(it[0]) for it in items]
        labels = []
        for tissue, vals in items:
            info = TISSUE_TYPES.get(tissue, {})
            labels.append(f"{info.get('short', tissue)}\n{info.get('label', tissue)}\n(n={len(vals)})")
        bp = ax_a.boxplot(
            data, positions=positions, widths=0.44, patch_artist=True, showfliers=False,
            medianprops={"color": "#0f172a", "linewidth": 1.6},
            whiskerprops={"color": "#475569", "linewidth": 1.0},
            capprops={"color": "#475569", "linewidth": 1.0},
            boxprops={"edgecolor": "#334155", "linewidth": 1.0},
        )
        for patch, color in zip(bp["boxes"], colors):
            patch.set_facecolor(color)
            patch.set_alpha(0.20)
        rng = np.random.default_rng(42)
        for pos, (tissue, vals), color in zip(positions, items, colors):
            jitter = rng.uniform(-0.14, 0.14, size=len(vals))
            ax_a.scatter(pos + jitter, vals, s=44, color=color, edgecolor="white", linewidth=0.8, zorder=5, alpha=0.95)
            mean = float(np.mean(vals))
            sd = float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0
            ax_a.errorbar([pos + 0.30], [mean], yerr=[[sd], [sd]], fmt="o", color="#0f172a", ms=3.5, capsize=3.5, lw=1.1, zorder=6)
            ax_a.text(pos + 0.35, mean, f" {mean:.2f}±{sd:.2f}", va="center", ha="left", fontsize=7.6, color="#0f172a")
        ax_a.set_xticks(positions)
        ax_a.set_xticklabels(labels, fontsize=8.6)
        ax_a.set_xlim(0.5, len(items) + 0.95)
        ax_a.set_ylabel("样本平均 ECD (µm)")
        ax_a.set_title("(a) 样本平均等轴α晶粒尺寸（箱线 + 单样本点）", loc="left", fontsize=11, fontweight="bold")
        _style_axes(ax_a)


    pooled: Dict[str, List[float]] = {}
    for tissue in tissues:
        vals: List[float] = []
        all_vals: List[float] = []
        for v in ordered:
            if v["meta"]["tissue_type"] != tissue:
                continue
            grains = _dig(v["analysis"], "equiaxed_alpha", "grains")
            if not isinstance(grains, list):
                continue
            for g in grains:
                if not isinstance(g, dict):
                    continue
                ecd = _num(g.get("ecd_um"))
                if ecd is None or ecd <= 0:
                    continue
                all_vals.append(ecd)
                if not g.get("border"):
                    vals.append(ecd)
        if not vals and all_vals:
            vals = all_vals
        if vals:
            pooled[tissue] = vals
    if not pooled:
        _placeholder(ax_b, "无晶粒明细数据（无法绘制 ECD 分布）")
    else:
        all_ecds = [x for vs in pooled.values() for x in vs]
        hi = max(all_ecds)
        lo = min(all_ecds)
        span = hi - lo
        bin_w = 1.0 if span <= 18 else (2.0 if span <= 40 else 5.0)
        start = math.floor(lo / bin_w) * bin_w
        bins = np.arange(start, hi + bin_w * 0.999, bin_w)
        if len(bins) < 5:
            bins = np.linspace(max(0.0, lo - bin_w), hi + bin_w, 6)
        for tissue in tissues:
            vals = pooled.get(tissue)
            if not vals:
                continue
            info = TISSUE_TYPES.get(tissue, {})
            color = _tissue_color(tissue)
            weights = np.full(len(vals), 100.0 / len(vals))
            ax_b.hist(
                vals, bins=bins, weights=weights, histtype="stepfilled", alpha=0.26,
                color=color, edgecolor=color, linewidth=1.5, zorder=2,
                label=f"{info.get('short', tissue)} {info.get('label', tissue)}（n={len(vals)} 粒）",
            )
            ax_b.axvline(float(np.mean(vals)), color=color, linestyle="--", linewidth=1.1, alpha=0.85, zorder=3)
        ax_b.set_xlabel("等效圆直径 ECD (µm)")
        ax_b.set_ylabel("晶粒占比 (%)")
        ax_b.set_title("(b) 非边界晶粒 ECD 分布（合并直方图）", loc="left", fontsize=11, fontweight="bold")
        _style_axes(ax_b)
        ax_b.legend(loc="upper right", fontsize=8.2, frameon=False)

    fig.suptitle("等轴α晶粒尺寸分布（ECD = 2√(A/π)，默认剔除边界晶粒）", fontsize=13.5, fontweight="bold", y=0.965)
    fig.text(
        0.5, 0.018,
        "注：(a) 箱线/散点为各样本平均 ECD，误差棒为均值±SD；(b) 直方图为各组织类型全部样本的非边界晶粒合并分布，虚线为合并均值；EL 橙 / EB 蓝。",
        ha="center", fontsize=8.2, color="#64748b",
    )
    _save_fig(fig, path)


def _fig_secondary_width(views: Sequence[Dict[str, Any]], stats_obj: Dict[str, Any], path: Path) -> None:
    plt = _mpl()
    ordered = _order_views(views)
    tissues = _tissue_present(ordered)
    fig = plt.figure(figsize=(13.8, 5.8))
    gs = fig.add_gridspec(1, 2, width_ratios=[1.0, 1.38], wspace=0.26, left=0.075, right=0.985, top=0.845, bottom=0.17)
    ax_a = fig.add_subplot(gs[0])
    ax_b = fig.add_subplot(gs[1])

    items = []
    for tissue in tissues:
        vals = [
            float(v["metrics"]["secondary_mean_width_um"])
            for v in ordered
            if v["meta"]["tissue_type"] == tissue and v["metrics"]["secondary_mean_width_um"] is not None
        ]
        if vals:
            items.append((tissue, vals))
    if not items:
        _placeholder(ax_a, "无二次α宽度数据")
    else:
        positions = list(range(1, len(items) + 1))
        data = [it[1] for it in items]
        colors = [_tissue_color(it[0]) for it in items]
        labels = []
        for tissue, vals in items:
            info = TISSUE_TYPES.get(tissue, {})
            sec_label = info.get("secondary_label", "二次α")
            labels.append(f"{info.get('short', tissue)} {sec_label}\n(n={len(vals)})")
        bp = ax_a.boxplot(
            data, positions=positions, widths=0.44, patch_artist=True, showfliers=False,
            medianprops={"color": "#0f172a", "linewidth": 1.6},
            whiskerprops={"color": "#475569", "linewidth": 1.0},
            capprops={"color": "#475569", "linewidth": 1.0},
            boxprops={"edgecolor": "#334155", "linewidth": 1.0},
        )
        for patch, color in zip(bp["boxes"], colors):
            patch.set_facecolor(color)
            patch.set_alpha(0.20)
        rng = np.random.default_rng(77)
        for pos, (tissue, vals), color in zip(positions, items, colors):
            jitter = rng.uniform(-0.14, 0.14, size=len(vals))
            ax_a.scatter(pos + jitter, vals, s=44, color=color, edgecolor="white", linewidth=0.8, zorder=5, alpha=0.95)
            mean = float(np.mean(vals))
            sd = float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0
            ax_a.errorbar([pos + 0.30], [mean], yerr=[[sd], [sd]], fmt="o", color="#0f172a", ms=3.5, capsize=3.5, lw=1.1, zorder=6)
            ax_a.text(pos + 0.35, mean, f" {mean:.3f}±{sd:.3f}", va="center", ha="left", fontsize=7.6, color="#0f172a")
        ax_a.set_xticks(positions)
        ax_a.set_xticklabels(labels, fontsize=8.8)
        ax_a.set_xlim(0.5, len(items) + 1.05)
        ax_a.set_ylabel("样本平均局部宽度 (µm)")
        ax_a.set_title("(a) 样本平均片层/网篮α宽度（箱线 + 单样本点）", loc="left", fontsize=11, fontweight="bold")
        _style_axes(ax_a)


    hist_data: List[Tuple[Dict[str, Any], List[float], List[float]]] = []
    for v in ordered:
        hist = _dig(v["analysis"], "histograms", "secondary_width")
        if not isinstance(hist, dict):
            continue
        edges_in = hist.get("edges_um")
        counts_in = hist.get("counts")
        if not isinstance(edges_in, list) or not isinstance(counts_in, list) or len(edges_in) < 2 or not counts_in:
            continue
        ec = [_num(x) for x in edges_in]
        cc = [_num(c) for c in counts_in]
        if any(x is None for x in ec) or any(c is None or c <= 0 for c in cc):
            continue
        if any(ec[i + 1] <= ec[i] for i in range(len(ec) - 1)):
            continue
        hist_data.append((v, [float(x) for x in ec], [float(c) for c in cc]))
    if not hist_data:
        _placeholder(ax_b, "无二次α宽度直方图数据")
    else:
        lo = min(h[1][0] for h in hist_data)
        hi = max(h[1][-1] for h in hist_data)
        if hi <= lo:
            hi = lo + 0.1
        common = np.linspace(lo, hi, 31)
        any_plotted = False
        for tissue in tissues:
            acc = np.zeros(len(common) - 1, dtype=float)
            used = 0
            for v, ec, cc in hist_data:
                if v["meta"]["tissue_type"] != tissue:
                    continue
                acc += _rebin_hist(ec, cc, common)
                used += 1
            total = float(acc.sum())
            if used == 0 or total <= 0:
                continue
            share = acc / total * 100.0
            info = TISSUE_TYPES.get(tissue, {})
            color = _tissue_color(tissue)
            ax_b.stairs(share, common, color=color, linewidth=1.7, baseline=0, zorder=4,
                        label=f"{info.get('short', tissue)} {info.get('secondary_label', '二次α')}（{used} 样本，{int(round(total))} 宽度样本）")
            ax_b.stairs(share, common, color=color, fill=True, alpha=0.18, baseline=0, zorder=2)
            any_plotted = True
        if not any_plotted:
            _placeholder(ax_b, "无二次α宽度直方图数据")
        else:
            ax_b.set_xlabel("局部宽度 (µm)")
            ax_b.set_ylabel("宽度样本占比 (%)")
            ax_b.set_xlim(lo, hi)
            ax_b.set_title("(b) 宽度分布（各样本直方图按分箱权重汇总）", loc="left", fontsize=11, fontweight="bold")
            _style_axes(ax_b)
            ax_b.legend(loc="upper right", fontsize=7.6, frameon=False)

    fig.suptitle("片层/网篮α宽度分布（骨架局部厚度，µm）", fontsize=13.5, fontweight="bold", y=0.965)
    fig.text(
        0.5, 0.018,
        "注：宽度为二次α掩膜骨架处 2×距离变换的局部厚度样本；(a) 为各样本平均宽度，误差棒为均值±SD；(b) 由各样本真实宽度直方图重分箱汇总；未做体视学修正。",
        ha="center", fontsize=8.2, color="#64748b",
    )
    _save_fig(fig, path)


def _fig_group_comparison(views: Sequence[Dict[str, Any]], stats_obj: Dict[str, Any], path: Path) -> None:
    plt = _mpl()
    ordered = _order_views(views)
    observed = _tissue_present(ordered)

    group_keys = [t for t in ("equiaxed_lamellar", "equiaxed_basketweave") if t in observed]
    group_keys += [t for t in observed if t not in group_keys]
    if not group_keys:
        group_keys = list(observed)
    group_labels: Dict[str, str] = {}
    for t in group_keys:
        info = TISSUE_TYPES.get(t, {})
        group_labels[t] = f"{info.get('short', t)}\n{info.get('label', t)}"
    comps = {c.get("metric"): c for c in (stats_obj.get("comparisons") or []) if isinstance(c, dict)}
    if "equiaxed_lamellar" in group_keys and "equiaxed_basketweave" in group_keys:
        pair_a, pair_b = "equiaxed_lamellar", "equiaxed_basketweave"
    elif len(group_keys) >= 2:
        pair_a, pair_b = group_keys[0], group_keys[1]
    else:
        pair_a, pair_b = (group_keys[0] if group_keys else None), None
    pair_ok = pair_a == "equiaxed_lamellar" and pair_b == "equiaxed_basketweave"
    custom_present = any(t not in ("equiaxed_lamellar", "equiaxed_basketweave") for t in group_keys)
    positions = list(range(len(group_keys)))
    fig, axes = plt.subplots(2, 3, figsize=(14.6, 8.9))
    fig.subplots_adjust(left=0.06, right=0.985, top=0.86, bottom=0.105, wspace=0.27, hspace=0.44)
    axes_flat = list(axes.ravel())

    for idx, metric in enumerate(CORE_COMPARISON_METRICS):
        ax = axes_flat[idx]
        info = METRIC_MAP.get(metric, {})
        label = info.get("label", metric)
        unit = info.get("unit", "")
        dec = stats_mod.metric_decimals(metric)
        comp = comps.get(metric) or {}
        gstat = []
        for tissue in group_keys:
            vals = [
                float(v["metrics"][metric])
                for v in ordered
                if v["meta"]["tissue_type"] == tissue and v["metrics"][metric] is not None
            ]
            mean = float(np.mean(vals)) if vals else None
            sd = (float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0) if vals else None
            gstat.append((tissue, group_labels[tissue], vals, mean, sd, _tissue_color(tissue)))
        present = [g for g in gstat if g[2]]
        title = f"({chr(97 + idx)}) {label}" + (f"（{unit}）" if unit else "")
        ax.set_title(title, loc="left", fontsize=10.8, fontweight="bold")
        if not present:
            _placeholder(ax, f"无{label}数据")
            ax.set_xticks(positions)
            ax.set_xticklabels([g[1] for g in gstat], fontsize=8.4 if len(group_keys) <= 2 else 7.6)
            continue
        ymax = max(max(g[2]) for g in present)
        ymin = min(min(g[2]) for g in present)
        y0 = 0.0 if ymin >= 0 else ymin - max(ymax - ymin, abs(ymin) * 0.1) * 0.15
        span = max(ymax - y0, 1e-9)
        rng = np.random.default_rng(1000 + idx)
        for pos, (tissue, tick_label, vals, mean, sd, color) in enumerate(gstat):
            if not vals:
                continue
            ax.bar([pos], [mean], width=0.52 if len(group_keys) <= 2 else 0.58, color=color, alpha=0.88, edgecolor="white", linewidth=0.8, zorder=2)
            ax.errorbar([pos], [mean], yerr=[[sd], [sd]], fmt="none", ecolor="#0f172a", elinewidth=1.3, capsize=5, capthick=1.3, zorder=4)
            jitter = rng.uniform(-0.145, 0.145, size=len(vals))
            ax.scatter(pos + jitter, vals, s=32, color="#0f172a", alpha=0.80, zorder=5, linewidths=0)
            ax.text(pos, ymax + span * 0.035, f"{mean:.{dec}f}±{sd:.{dec}f}", ha="center", va="bottom", fontsize=7.3 if len(group_keys) <= 2 else 6.7, color="#0f172a")

        both = pair_ok and len(present) == 2 and present[0][0] == pair_a and present[1][0] == pair_b
        if both:
            p = _num(comp.get("p_mannwhitney"))
            delta = _num(comp.get("cliffs_delta"))
            effect = comp.get("effect") or ""
            if p is None:
                sig_text = "样本不足，未检验"
            else:
                sig_text = _fmt_p_short(p)
                if delta is not None:
                    sig_text += f"  δ={delta:+.2f}（{effect}）"
            pa = next(i for i, g in enumerate(gstat) if g[0] == present[0][0])
            pb = next(i for i, g in enumerate(gstat) if g[0] == present[1][0])
            by = ymax + span * 0.19
            bh = span * 0.035
            ax.plot([pa, pa, pb, pb], [by, by + bh, by + bh, by], color="#475569", linewidth=0.9, zorder=6)
            ax.text((pa + pb) / 2.0, by + bh + span * 0.02, sig_text, ha="center", va="bottom", fontsize=7.4, color="#334155")
        elif pair_ok and comp.get("n_a") is not None and len(group_keys) == 2:
            ax.text(0.5, ymax + span * 0.16, "仅一组有有效数据，未做组间检验", ha="center", va="bottom", fontsize=7.6, color="#64748b", transform=ax.get_yaxis_transform())
        elif len(group_keys) > 2:
            ax.text(0.99, 0.985, "多组仅作描述；显著性检验固定 EL vs EB", transform=ax.transAxes, ha="right", va="top", fontsize=6.6, color="#94a3b8")
        ax.set_xticks(positions)
        ax.set_xticklabels([g[1] for g in gstat], fontsize=8.6 if len(group_keys) <= 2 else 7.6)
        for tick, (tissue, _, _, _, _, color) in zip(ax.get_xticklabels(), gstat):
            tick.set_color(color)
            tick.set_fontweight("bold")
        ax.set_xlim(-0.65, max(1, len(group_keys) - 0.35))
        ax.set_ylim(y0, ymax + span * 0.42)
        ax.set_ylabel(unit if unit else "", fontsize=8.6)
        _style_axes(ax)


    ax = axes_flat[5]
    if pair_b is None:
        ax.set_title("(f) 效应量 Cliff's δ", loc="left", fontsize=10.8, fontweight="bold")
        _placeholder(ax, "仅一个组织类型，无组间比较")
    else:
        s_a = str((TISSUE_TYPES.get(pair_a) or {}).get("short", pair_a))
        s_b = str((TISSUE_TYPES.get(pair_b) or {}).get("short", pair_b))
        ax.set_title(f"(f) 效应量 Cliff's δ（{s_a} − {s_b}）", loc="left", fontsize=10.8, fontweight="bold")
        comps_eff = comps if pair_ok else {}
        deltas = []
        for metric in CORE_COMPARISON_METRICS:
            comp = comps_eff.get(metric) or {}
            deltas.append((metric, _num(comp.get("cliffs_delta")), comp.get("effect") or ""))
        if all(d is None for _, d, _ in deltas):
            _placeholder(ax, "无效应量数据（组间检验固定 EL vs EB；样本不足或为自定义组）")
        else:
            ypos = np.arange(len(deltas))[::-1]
            for y, (metric, d, effect) in zip(ypos, deltas):
                info = METRIC_MAP.get(metric, {})
                if d is None:
                    ax.text(0.02, y, "n/a（样本不足）", va="center", ha="left", fontsize=8.0, color="#94a3b8")
                    continue
                color = _tissue_color(pair_a) if d >= 0 else _tissue_color(pair_b)
                ax.barh([y], [d], height=0.56, color=color, alpha=0.86, edgecolor="white", linewidth=0.6, zorder=2)
                label_txt = f"{d:+.2f}（{effect}）"
                if d >= 0:
                    ax.text(d + 0.04, y, label_txt, va="center", ha="left", fontsize=7.8, color="#0f172a")
                elif abs(d) >= 0.34:

                    ax.text(d + 0.06, y, label_txt, va="center", ha="left", fontsize=7.8, color="white", fontweight="bold")
                else:
                    ax.text(d - 0.04, y, label_txt, va="center", ha="right", fontsize=7.8, color="#0f172a")
            for xv in (-0.474, -0.33, -0.147, 0.147, 0.33, 0.474):
                ax.axvline(xv, color="#94a3b8", linestyle=":", linewidth=0.8, alpha=0.8, zorder=1)
            ax.axvline(0.0, color="#475569", linewidth=0.9, zorder=1)
            ax.set_yticks(ypos)
            ax.set_yticklabels([f"{METRIC_MAP.get(m, {}).get('short', m)}" for m, _, _ in deltas], fontsize=8.6)
            ax.set_xlim(-1.45, 1.45)
            ax.set_xlabel(f"Cliff's δ（正值：{s_a} > {s_b}；负值：{s_a} < {s_b}）", fontsize=8.6)
            _style_axes(ax, grid_axis="x")

    if pair_ok:
        suptitle = "EL（等轴+片层） vs EB（等轴+网篮）关键指标分组对比" + ("（含自定义组织类型）" if custom_present else "")
    elif pair_b is None:
        suptitle = "关键指标分组对比（描述性）"
    else:
        ia = TISSUE_TYPES.get(pair_a, {})
        ib = TISSUE_TYPES.get(pair_b, {})
        suptitle = f"{ia.get('short', pair_a)}（{ia.get('label', pair_a)}） vs {ib.get('short', pair_b)}（{ib.get('label', pair_b)}）关键指标分组对比"
    fig.suptitle(suptitle, fontsize=14, fontweight="bold", y=0.975)
    footnote = "注：柱高为组均值，误差棒为样本标准差（ddof=1），黑点为单样本；p 为双侧 Mann–Whitney U 检验、δ 为 Cliff's delta（全部两两比较）；小样本，p 值为探索性。"
    if custom_present or len(group_keys) > 2:
        footnote += " 自定义/多组织类型并列展示均值与单样本；显著性括号与 Cliff's δ 仅在 EL vs EB 两组数据齐全时绘制，其余情况仅作描述（组间检验表固定 EL vs EB）。"
    fig.text(0.5, 0.015, footnote, ha="center", fontsize=8.3 if not custom_present else 7.8, color="#64748b")
    _save_fig(fig, path)


def _fig_stage_evolution(views: Sequence[Dict[str, Any]], stats_obj: Dict[str, Any], path: Path) -> None:
    plt = _mpl()
    ordered = _order_views(views)
    stages = _observed_stages(ordered)
    tissues = _tissue_present(ordered)
    marker_cycle = ["o", "s", "^", "D", "v", "P", "X"]
    markers = {t: marker_cycle[i % len(marker_cycle)] for i, t in enumerate(tissues)}
    fig, axes = plt.subplots(2, 3, figsize=(14.6, 8.9))
    fig.subplots_adjust(left=0.06, right=0.985, top=0.86, bottom=0.105, wspace=0.27, hspace=0.44)
    axes_flat = list(axes.ravel())
    for idx, metric in enumerate(STAGE_EVOLUTION_METRICS):
        ax = axes_flat[idx]
        info = METRIC_MAP.get(metric, {})
        label = info.get("label", metric)
        unit = info.get("unit", "")
        ax.set_title(f"({chr(97 + idx)}) {label}" + (f"（{unit}）" if unit else ""), loc="left", fontsize=10.8, fontweight="bold")
        if not stages or not tissues:
            _placeholder(ax, "无阶段数据")
            continue
        rng = np.random.default_rng(2000 + idx)
        has_data = False
        for tissue in tissues:
            color = _tissue_color(tissue)
            tinfo = TISSUE_TYPES.get(tissue, {})
            xs: List[int] = []
            means: List[float] = []
            sds: List[float] = []
            for si, stage in enumerate(stages):
                vals = [
                    float(v["metrics"][metric])
                    for v in ordered
                    if v["meta"]["tissue_type"] == tissue and v["meta"]["stage"] == stage and v["metrics"][metric] is not None
                ]
                if not vals:
                    continue
                mean = float(np.mean(vals))
                sd = float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0
                xs.append(si)
                means.append(mean)
                sds.append(sd)
                has_data = True
                jitter = rng.uniform(-0.10, 0.10, size=len(vals))
                ax.scatter(si + jitter, vals, s=22, color=color, alpha=0.55, edgecolors="none", zorder=4)
                ax.scatter([si], [mean], s=54, marker=markers.get(tissue, "o"), color=color, edgecolor="white", linewidth=0.8, zorder=6)
            if xs:
                ax.errorbar(
                    xs, means, yerr=sds, fmt="-", color=color, marker=markers.get(tissue, "o"),
                    markersize=5.5, linewidth=1.8, capsize=4, capthick=1.1, zorder=5,
                    label=f"{tinfo.get('short', tissue)} {tinfo.get('label', tissue)}",
                )
        if has_data:
            ax.set_xticks(range(len(stages)))
            ax.set_xticklabels(stages, fontsize=8.6)
            ax.set_xlim(-0.35, (len(stages) - 0.65) if len(stages) > 1 else 0.65)
            ax.set_ylabel(unit if unit else "", fontsize=8.6)
            ax.set_xlabel("阶段", fontsize=8.6)
            _style_axes(ax)
            ax.legend(loc="best", fontsize=7.4, frameon=True, facecolor="white", edgecolor="#e2e8f0", framealpha=0.92)
        else:
            _placeholder(ax, f"无{label}数据")

    fig.suptitle("阶段演化（按组织类型 × 阶段；均值 ± SD 与单样本点）", fontsize=14, fontweight="bold", y=0.975)
    fig.text(
        0.5, 0.015,
        "注：折线/标记为组织类型在各阶段的均值，误差棒为样本标准差（ddof=1），小点为单样本；阶段顺序 初始态 → 阶段一 → 阶段二（自定义阶段按出现顺序追加）；小样本仅作描述。",
        ha="center", fontsize=8.2, color="#64748b",
    )
    _save_fig(fig, path)


def _fig_correlation_heatmap(views: Sequence[Dict[str, Any]], stats_obj: Dict[str, Any], path: Path) -> None:
    plt = _mpl()
    corr = stats_obj.get("correlations") or {}
    c_metrics = corr.get("metrics") or []
    keys = [m.get("key") for m in c_metrics]
    labels = [CORR_TICK_LABELS.get(k) or str(m.get("label", k)) for k, m in zip(keys, c_metrics)]
    n = len(keys)
    fig, axes = plt.subplots(1, 2, figsize=(15.0, 6.8))
    fig.subplots_adjust(left=0.10, right=0.965, top=0.83, bottom=0.235, wspace=0.36)
    try:
        cmap = plt.get_cmap("RdBu_r").with_extremes(bad="#e2e8f0")
    except AttributeError:
        cmap = plt.get_cmap("RdBu_r").copy()
        cmap.set_bad("#e2e8f0")
    panels = [
        ("pearson", "p_pearson", "(a) Pearson 相关 r"),
        ("spearman", "p_spearman", "(b) Spearman 秩相关 ρ"),
    ]
    for ax, (mkey, pkey, title) in zip(axes, panels):
        ax.set_title(title, loc="left", fontsize=11.8, fontweight="bold", pad=10)
        if n == 0:
            _placeholder(ax, "无相关性数据")
            continue
        mat = corr.get(mkey) or []
        pmat = corr.get(pkey) or []
        arr = np.full((n, n), np.nan, dtype=float)
        parr = np.full((n, n), np.nan, dtype=float)
        for i in range(n):
            for j in range(n):
                v = mat[i][j] if i < len(mat) and isinstance(mat[i], list) and j < len(mat[i]) else None
                p = pmat[i][j] if i < len(pmat) and isinstance(pmat[i], list) and j < len(pmat[i]) else None
                if v is not None:
                    arr[i, j] = float(v)
                if p is not None:
                    parr[i, j] = float(p)
        im = ax.imshow(np.ma.masked_invalid(arr), cmap=cmap, vmin=-1.0, vmax=1.0, aspect="auto", interpolation="nearest")
        ax.set_xticks(range(n))
        ax.set_xticklabels(labels, fontsize=7.6)
        ax.set_yticks(range(n))
        ax.set_yticklabels(labels, fontsize=7.9)
        ax.set_xticks(np.arange(-0.5, n, 1), minor=True)
        ax.set_yticks(np.arange(-0.5, n, 1), minor=True)
        ax.grid(which="minor", color="white", linewidth=1.4)
        ax.tick_params(which="minor", length=0)
        for s in ax.spines.values():
            s.set_visible(False)
        for i in range(n):
            for j in range(n):
                v = arr[i, j]
                if math.isnan(v):
                    ax.text(j, i, "—", ha="center", va="center", fontsize=8.6, color="#64748b")
                    continue
                p = parr[i, j]
                stars = ""
                if i != j and not math.isnan(p):
                    if p < 0.001:
                        stars = "***"
                    elif p < 0.01:
                        stars = "**"
                    elif p < 0.05:
                        stars = "*"
                txt = f"{v:.2f}{stars}"
                color = "white" if abs(v) > 0.55 else "#0f172a"
                ax.text(j, i, txt, ha="center", va="center", fontsize=8.2, color=color, fontweight="bold" if stars else "normal")
        cb = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.03)
        cb.set_label("相关系数", fontsize=8.6)
        cb.ax.tick_params(labelsize=7.6)
        cb.outline.set_visible(False)

    fig.suptitle("指标相关性热图（全部样本；成对有效 n≥3）", fontsize=14, fontweight="bold", y=0.97)
    fig.text(
        0.5, 0.02,
        "注：数值为相关系数（保留 2 位显示），色标范围 [-1, 1]；* p<0.05，** p<0.01，*** p<0.001（双侧）；小样本，p 值为探索性；灰色“—”表示有效样本不足或序列为常数。",
        ha="center", fontsize=8.2, color="#64748b",
    )
    _save_fig(fig, path)


def _fig_montage(views: Sequence[Dict[str, Any]], path: Path, output_dir: Optional[Path] = None) -> None:
    plt = _mpl()
    ordered = _order_views(views)
    selected: List[Dict[str, Any]] = []
    seen = set()
    for v in ordered:
        key = (v["meta"]["tissue_type"], v["meta"]["stage"])
        if key not in seen:
            seen.add(key)
            selected.append(v)
    for v in ordered:
        if len(selected) >= 6:
            break
        if v not in selected:
            selected.append(v)
    selected = selected[:6]

    entries: List[Tuple[Dict[str, Any], Optional[Path], Optional[Path]]] = []
    for v in selected:
        arts = _resolve_artifacts(v["result"], output_dir or OUTPUT_DIR)
        orig = arts.get("original") or _resolve_sample_image(v["sample"])
        overlay = arts.get("overlay")
        entries.append((v, orig, overlay))
    usable = any(o is not None or ov is not None for _, o, ov in entries)

    if not entries or not usable:
        fig = plt.figure(figsize=(10.6, 4.4))
        fig.text(0.5, 0.60, "样本原图与分割叠加拼图", ha="center", va="center", fontsize=15, fontweight="bold", color="#1f3864")
        fig.text(0.5, 0.44, "未找到可用的样本图像或分割产物，无法离线生成拼图。", ha="center", va="center", fontsize=10.5, color="#64748b")
        fig.text(
            0.5, 0.31,
            "完整工作台导出时，本图优先读取 artifacts / artifact_paths 中的 original 与 overlay 图像；仅导出结果 JSON 时无图像可拼。",
            ha="center", va="center", fontsize=8.6, color="#94a3b8",
        )
        _save_fig(fig, path)
        return

    n_entries = len(entries)
    per_row = 3
    nrows = int(math.ceil(n_entries / per_row))
    ncols = per_row * 2
    fig = plt.figure(figsize=(14.8, 2.95 * nrows + 0.9))
    gs = fig.add_gridspec(nrows, ncols, hspace=0.22, wspace=0.05, top=0.885, bottom=0.08, left=0.012, right=0.99)
    for idx, (v, orig_path, overlay_path) in enumerate(entries):
        r = idx // per_row
        c = idx % per_row
        ax_o = fig.add_subplot(gs[r, 2 * c])
        ax_v = fig.add_subplot(gs[r, 2 * c + 1])
        meta = v["meta"]
        img_o = _load_preview_image(orig_path)
        img_v = _load_preview_image(overlay_path)
        if img_o is not None:
            ax_o.imshow(img_o)
            ax_o.set_axis_off()
            ax_o.set_title(f"{meta['id']}（原图）", fontsize=8.2, color="#0f172a", pad=4)
        else:
            ax_o.set_axis_off()
            ax_o.text(0.5, 0.5, "原图不可用", ha="center", va="center", fontsize=9, color="#94a3b8", transform=ax_o.transAxes)
            ax_o.set_title(f"{meta['id']}", fontsize=8.2, color="#0f172a", pad=4)
        if img_v is not None:
            ax_v.imshow(img_v)
            ax_v.set_axis_off()
            ax_v.set_title("分割叠加", fontsize=8.2, color="#0f172a", pad=4)
        else:
            ax_v.set_axis_off()
            ax_v.text(0.5, 0.5, "分割叠加产物不可用", ha="center", va="center", fontsize=9, color="#94a3b8", transform=ax_v.transAxes)
            ax_v.set_title("分割叠加（缺失）", fontsize=8.2, color="#94a3b8", pad=4)

    _montage_tissues = _tissue_present(_order_views(views))
    _montage_names = " / ".join(
        f"{TISSUE_TYPES.get(t, {}).get('short', t)} {TISSUE_TYPES.get(t, {}).get('label', t)}" for t in _montage_tissues
    )
    fig.suptitle(
        "样本原图与分割叠加拼图" + (f"（{_montage_names}）" if _montage_names else ""),
        fontsize=13.5, fontweight="bold", y=0.975,
    )
    fig.text(
        0.5, 0.012,
        "注：优先使用 artifacts 中的 original 与 overlay 产物；纯相配色 橙 #f97316 = 等轴α，蓝 #3b82f6 = 片层/网篮α，绿 #10b981 = β相；图为分析分辨率产物缩略显示。",
        ha="center", fontsize=8.2, color="#64748b",
    )
    _save_fig(fig, path)


def export_figures(
    views: Sequence[Dict[str, Any]],
    stats_obj: Dict[str, Any],
    out_dir: Path,
    *,
    source: str = "builtin",
    generated_at: Optional[str] = None,
) -> List[Dict[str, Any]]:

    out_dir = Path(out_dir)
    fig_dir = out_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    ordered = _order_views(views)
    builders = [
        ("fig_phase_composition.png", lambda p: _fig_phase_composition(ordered, stats_obj, p)),
        ("fig_equiaxed_grain_size.png", lambda p: _fig_equiaxed_grain_size(ordered, stats_obj, p)),
        ("fig_secondary_width.png", lambda p: _fig_secondary_width(ordered, stats_obj, p)),
        ("fig_group_comparison.png", lambda p: _fig_group_comparison(ordered, stats_obj, p)),
        ("fig_stage_evolution.png", lambda p: _fig_stage_evolution(ordered, stats_obj, p)),
        ("fig_correlation_heatmap.png", lambda p: _fig_correlation_heatmap(ordered, stats_obj, p)),
        ("fig_montage.png", lambda p: _fig_montage(ordered, p, OUTPUT_DIR)),
    ]
    files: List[Dict[str, Any]] = []
    for name, fn in builders:
        p = fig_dir / name
        fn(p)
        if not p.is_file() or p.stat().st_size == 0:
            raise RuntimeError(f"图表生成失败：{name}")
        files.append(_file_entry(p, out_dir, "figures"))
    return files


DATASET_DIR_NAME = "ai_training_set"
DATASET_ZIP_NAME = "ai_training_set.zip"
DATASET_TASK = "ti_alloy_3phase_segmentation"
DATASET_TARGET_WIDTH = 2400
DATASET_CLASSES = [
    {"id": 0, "key": "equiaxed_alpha", "label": "等轴α", "rgb": [249, 115, 22], "hex": "#f97316"},
    {"id": 1, "key": "secondary_alpha", "label": "片层/网篮α", "rgb": [59, 130, 246], "hex": "#3b82f6"},
    {"id": 2, "key": "beta", "label": "β相", "rgb": [16, 185, 129], "hex": "#10b981"},
]

DATASET_PALETTE = np.array([c["rgb"] for c in DATASET_CLASSES], dtype=np.int32)
DATASET_SPLIT_RULE = "默认全部 train，请按视场独立划分验证集"
_DATASET_VAL_FIELDS = set()
_DATASET_NOTES = (
    "自动分割/人工修正标签均为伪标签（pseudo-labels），非人工金标准，训练前请逐张复核；"
    "掩膜为分析分辨率并统一缩放到 2400 宽（见 image_size / samples[].image_size），RGB 精确三相位色；"
    "建议损失 CE+Dice、ignore_index=255，并忽略相界与图像边界附近像素；"
    "按 field 划分 train/val 以避免同视场泄漏；小样本，请结合交叉验证、迁移学习与独立验证集评估。"
)


def dataset_split(meta: Dict[str, Any], sample: Dict[str, Any]) -> str:

    src = str((sample or {}).get("source") or meta.get("source") or "builtin")
    if src == "builtin":
        if (meta.get("tissue_type"), meta.get("field")) in _DATASET_VAL_FIELDS:
            return "val"
    return "train"


def _safe_file_stem(sample_id: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(sample_id)).strip("._") or "sample"
    return stem


def _dataset_target_height(analysis: Dict[str, Any], source_img_size: Tuple[int, int]) -> int:
    aw = _num(analysis.get("width"))
    ah = _num(analysis.get("height"))
    if aw and ah and aw > 0 and ah > 0:
        return max(1, int(round(ah * DATASET_TARGET_WIDTH / aw)))
    w, h = source_img_size
    if w > 0 and h > 0:
        return max(1, int(round(h * DATASET_TARGET_WIDTH / w)))
    return 1800


def _dataset_labels_to_rgb(path: Path, target_w: int, target_h: int) -> np.ndarray:

    from PIL import Image

    with Image.open(path) as im:
        arr = np.asarray(im.convert("RGB"), dtype=np.int32)
    h, w = arr.shape[:2]
    flat = arr.reshape(-1, 3)
    idx = np.empty(flat.shape[0], dtype=np.uint8)
    step = 500_000
    for i in range(0, flat.shape[0], step):
        chunk = flat[i : i + step]
        d = ((chunk[:, None, :] - DATASET_PALETTE[None, :, :]) ** 2).sum(axis=2)
        idx[i : i + step] = d.argmin(axis=1).astype(np.uint8)
    labels = Image.fromarray(idx.reshape(h, w), mode="L")
    if (w, h) != (target_w, target_h):
        labels = labels.resize((target_w, target_h), Image.NEAREST)
    pal = np.array([c["rgb"] for c in DATASET_CLASSES], dtype=np.uint8)
    return pal[np.asarray(labels, dtype=np.uint8)]


def _dataset_prepare_image(path: Path, target_w: int, target_h: int):

    from PIL import Image

    with Image.open(path) as im:
        rgb = im.convert("RGB")
        if rgb.size != (target_w, target_h):
            rgb = rgb.resize((target_w, target_h), Image.LANCZOS)
        return rgb


def _dataset_readme(manifest: Dict[str, Any], params: Dict[str, Any], *, source: str, generated_at: str) -> str:
    lines: List[str] = []
    samples = manifest.get("samples") or []
    classes = manifest.get("classes") or []
    n = manifest.get("n_samples", len(samples))
    n_train = manifest.get("n_train", 0)
    n_val = manifest.get("n_val", 0)
    image_size = manifest.get("image_size")
    size_txt = f"{image_size[0]}×{image_size[1]}" if isinstance(image_size, list) and len(image_size) == 2 else "见 samples[].image_size（各样本 2400 宽）"
    manual_ids = [s["id"] for s in samples if s.get("manual_edited")]
    excluded = manifest.get("excluded") or []
    p_lines = "；".join(
        f"{PARAM_LABELS.get(k, k)}={_param_text(k, params.get(k, DEFAULT_PARAMS.get(k)))}" for k in DEFAULT_PARAMS
    )

    lines.append("# 钛合金三相位显微组织分割 · AI 训练集")
    lines.append("")
    lines.append(f"> 由 **{APP_NAME}（{APP_NAME_EN}）v{APP_VERSION}** 导出 · 生成时间 {generated_at}")
    lines.append("> 用途：把本工作台的分割 / 人工修正结果作为**冷启动伪标签**，训练 U-Net / DeepLabV3+ / SegFormer 等有监督分割模型，再回接工作台。")
    lines.append("")
    lines.append("## 0. 重要声明（请先阅读）")
    lines.append("")
    lines.append("- 本数据集中的掩膜是**自动分割标签或人工修正标签（伪标签，pseudo-labels）**，**不是人工像素级金标准**，也未经 EBSD / 独立金相逐像素验证。")
    lines.append("- 训练前请逐张（或至少按 split 分层抽样）复核图像与掩膜；可直接在本工作台的「人工修正」中修订后重新导出 ~BT~dataset~BT~。")
    lines.append("- 掩膜为二维截面分割结果；模型指标仅反映与伪标签/人工复核标签的一致性，不代表真实相含量/尺寸真值。小样本请谨慎解读精度，避免宣称像素级金标准精度。")
    lines.append("- 建议采用迁移学习（ImageNet/显微组织预训练权重）、k 折交叉验证、强几何数据增强与独立外部图验证。")
    lines.append("")
    lines.append("## 1. 目录结构")
    lines.append("")
    lines.append("~FENCE~text")
    lines.append(f"{DATASET_ZIP_NAME}  （解压后得到 {DATASET_DIR_NAME}/ 目录）")
    lines.append(f"└── {DATASET_DIR_NAME}/")
    lines.append("    ├── images/            # 原图（JPEG，质量 93，统一 2400 宽）")
    lines.append("    │   ├── <sample_id>.jpg")
    lines.append("    ├── masks/             # 纯相标签图（PNG，RGB 三精确相位色，与图像同尺寸）")
    lines.append("    │   ├── <sample_id>.png")
    lines.append("    ├── manifest.json      # 机器可读清单（类别、split、样本身份与 QC 信息）")
    lines.append("    └── README.md          # 本说明")
    lines.append("~FENCE~")
    lines.append("")
    lines.append(f"- 样本数：**{n}**（train **{n_train}**，val **{n_val}**）；图像/掩膜尺寸：**{size_txt}**；路径均为相对 ~BT~{DATASET_DIR_NAME}/~BT~ 的 POSIX 路径。")
    lines.append("")
    lines.append("## 2. 类别与颜色映射")
    lines.append("")
    lines.append("| id | key | 中文名称 | HEX | RGB | 说明 |")
    lines.append("|---|---|---|---|---|---|")
    descs = {
        "equiaxed_alpha": "等轴α（等轴状初生α晶粒）",
        "secondary_alpha": "片层α（EL）或网篮α（EB）（二次α，细片层/针状）",
        "beta": "β相（晶间/基体，衬度最亮）",
    }
    for c in classes:
        rgb = c["rgb"]
        lines.append(f"| {c['id']} | ~BT~{c['key']}~BT~ | {c['label']} | ~BT~{c['hex']}~BT~ | ({rgb[0]}, {rgb[1]}, {rgb[2]}) | {descs.get(c['key'], '')} |")
    lines.append("")
    lines.append("- 掩膜为 **RGB 三色 PNG**（不是灰度索引图、无 JPEG 压缩），像素颜色与上表 **完全一致**：等轴α ~BT~#f97316~BT~、片层/网篮α ~BT~#3b82f6~BT~、β相 ~BT~#10b981~BT~。")
    lines.append(f"- 训练时请按**最近颜色**映射为类别 id 0/1/2；~BT~ignore_index = {manifest.get('ignore_index', 255)}~BT~ 为忽略标签预留（当前掩膜无忽略像素；如需忽略相界/图像边界，可在训练时由掩膜自行生成 ignore mask 并置为 255）。")
    lines.append("- 注意：~BT~secondary_alpha~BT~ 在 EL 样本中语义为「片层α」、在 EB 样本中为「网篮α」，共用一个类别 id=1（由 ~BT~tissue_type~BT~ 区分）；若包含自定义组织类型，其二次α语义以样本的 ~BT~secondary_label~BT~ / ~BT~tissue_type~BT~ 为准，类别 id 仍为 1。")
    lines.append("")
    lines.append("## 3. 图像与掩膜规格")
    lines.append("")
    lines.append("- 图像：JPEG（quality≈93），统一缩放到 **2400 px 宽**（保持纵横比）；内置样本原图即为 2400×1800；颜色模式 RGB（原始 SEM 为灰度 / CBS-BSE 衬度）。")
    lines.append("- 掩膜：PNG（无损），**与对应图像严格同尺寸**；仅含三种精确相位 RGB；若原始分析分辨率不是 2400 宽，掩膜用最近邻同步缩放到 2400 宽，保证与图像逐像素对齐。")
    lines.append("- 标尺：~BT~samples[].scale_um_per_px~BT~ 为**原图**标尺（µm/px）；缩放后 2400 宽图像的等效标尺 = ~BT~scale_um_per_px × 原图宽 / 2400~BT~（内置样本原图宽即 2400，故不变）。")
    lines.append("- 分析参数：见 ~BT~manifest.json → provenance.analysis_params~BT~；引擎与导出信息见 ~BT~provenance~BT~。")
    lines.append("")
    lines.append("## 4. 数据划分（train / val）")
    lines.append("")
    lines.append(f"**划分规则**：{manifest.get('split_rule', DATASET_SPLIT_RULE)}。")
    lines.append("")
    lines.append("- 按 **field（同一视场）** 划分，避免同一视场的不同阶段/载荷图像同时进入训练与验证造成信息泄漏。")
    lines.append(DATASET_SPLIT_RULE)
    lines.append(f"- 当前：train {n_train} 张，val {n_val} 张（若 val 为空，请从 train 中按 field 重新划出验证集或使用交叉验证）。")
    lines.append("")
    lines.append("| sample_id | split | 组织类型 | 视场 | 阶段 | 人工修正 | QC 状态 |")
    lines.append("|---|---|---|---|---|---|---|")
    for s in samples:
        lines.append(
            f"| ~BT~{s['id']}~BT~ | {s['split']} | {s.get('tissue_label', s.get('tissue_type', ''))} | {s.get('field', '')} | "
            f"{s.get('stage', '')} | {'是' if s.get('manual_edited') else '否'} | {s.get('qc_status', '')} |"
        )
    lines.append("")
    if manual_ids:
        lines.append(f"- **人工修正样本（{len(manual_ids)} 张）**：{', '.join(manual_ids)}。其掩膜来自人工修正标签，通常比自动标签更可信，可在训练/验证时赋予更高权重或单独统计。")
    else:
        lines.append("- **人工修正样本**：本次导出不含人工修正标签（全部为自动分割伪标签）。建议先用工作台人工修正若干张后再训练/评估。")
    if excluded:
        lines.append(f"- **未纳入样本（{len(excluded)} 张）**：")
        for e in excluded:
            lines.append(f"  - ~BT~{e.get('id')}~BT~：{e.get('reason', '')}")
    lines.append("")
    lines.append("## 5. 标签来源与可信度")
    lines.append("")
    lines.append("- 自动标签：形态–灰度混合引擎（两阶段 Otsu/GMM β 阈值 + 局部厚度分水岭分离等轴α/二次α + 骨架宽度量测）；GMM 与 Otsu 作为交叉校验引擎，结果记录于各样本 QC（~BT~provenance.n_export_errors~BT~ 为导出时分析失败数）。")
    lines.append("- 人工修正标签：工作台「人工修正」后由 ~BT~manual_edited=true~BT~ 标记（~BT~manual_edited_pixels_pct~BT~ 记录改动像素占比）。")
    lines.append("- QC 状态（~BT~qc_status~BT~）：~BT~ok~BT~ 通过 / ~BT~review~BT~ 建议复核 / ~BT~warn~BT~ 需复核；建议训练前优先复核 ~BT~review~BT~ / ~BT~warn~BT~ 样本。")
    lines.append("- 已知局限：无人工金标准；EB（网篮组织）β/网篮α 衬度较弱，交叉校验分歧可能较大；未做 3D 体视学修正；上传图像若未提供标尺则按默认 0.05 µm/px 估算（~BT~scale_unverified~BT~）。")
    lines.append("")
    lines.append("## 6. 使用示例（PyTorch）")
    lines.append("")
    lines.append("以下为最小示例（按需替换模型与增强）。注意：**几何增强必须同时作用于 image 与 mask**，且不要使用会改变相位颜色的强颜色抖动（SEM 衬度是相位判别依据）。")
    lines.append("")
    lines.append("~FENCE~python")
    lines.append("import json")
    lines.append("from pathlib import Path")
    lines.append("import numpy as np")
    lines.append("import torch")
    lines.append("from torch.utils.data import Dataset")
    lines.append("from PIL import Image")
    lines.append("")
    lines.append("ROOT = Path('ai_training_set')  # 解压后的目录")
    lines.append("PALETTE = np.array([[249, 115, 22], [59, 130, 246], [16, 185, 129]], dtype=np.int32)  # class id 0/1/2; int32 avoids overflow")
    lines.append("")
    lines.append("def mask_rgb_to_label(mask_rgb):")
    lines.append("    # RGB 掩膜 -> uint8 类别图 (0=等轴α, 1=片层/网篮α, 2=β)；掩膜为精确调色板，最近颜色即可")
    lines.append("    flat = mask_rgb.reshape(-1, 3).astype(np.int32)")
    lines.append("    out = np.empty(flat.shape[0], dtype=np.uint8)")
    lines.append("    for i in range(0, flat.shape[0], 500_000):")
    lines.append("        chunk = flat[i:i + 500_000]")
    lines.append("        d = ((chunk[:, None, :] - PALETTE[None, :, :]) ** 2).sum(axis=2)")
    lines.append("        out[i:i + 500_000] = d.argmin(axis=1)")
    lines.append("    return out.reshape(mask_rgb.shape[:2])")
    lines.append("")
    lines.append("class TiSegDataset(Dataset):")
    lines.append("    def __init__(self, root='ai_training_set', split='train', transform=None):")
    lines.append("        self.root = Path(root)")
    lines.append("        manifest = json.loads((self.root / 'manifest.json').read_text(encoding='utf-8'))")
    lines.append("        self.items = [s for s in manifest['samples'] if s['split'] == split]")
    lines.append("        self.transform = transform")
    lines.append("")
    lines.append("    def __len__(self):")
    lines.append("        return len(self.items)")
    lines.append("")
    lines.append("    def __getitem__(self, idx):")
    lines.append("        item = self.items[idx]")
    lines.append("        image = np.asarray(Image.open(self.root / item['image']).convert('RGB'))")
    lines.append("        mask_rgb = np.asarray(Image.open(self.root / item['mask']).convert('RGB'))")
    lines.append("        label = mask_rgb_to_label(mask_rgb)  # 0/1/2；可选：把相界/边界像素置 255")
    lines.append("        if self.transform is not None:")
    lines.append("            image, label = self.transform(image, label)  # 几何增强需同步")
    lines.append("        x = torch.from_numpy(image).permute(2, 0, 1).float() / 255.0")
    lines.append("        y = torch.from_numpy(label).long()")
    lines.append("        return x, y")
    lines.append("")
    lines.append("train_ds = TiSegDataset('ai_training_set', 'train')")
    lines.append("val_ds = TiSegDataset('ai_training_set', 'val')")
    lines.append("print(len(train_ds), len(val_ds))")
    lines.append("~FENCE~")
    lines.append("")
    lines.append("**训练建议**")
    lines.append("")
    lines.append("- 模型：U-Net / DeepLabV3+ / SegFormer（~BT~segmentation_models_pytorch~BT~ 或 HuggingFace ~BT~SegFormerForSemanticSegmentation~BT~，~BT~num_labels=3~BT~）；小样本优先 ImageNet 预训练编码器 + 轻量解码器。")
    lines.append("- 分辨率：2400×1800 直接整图训练显存开销大，建议随机裁剪 512×512 / 768×768 patch 训练、整图滑窗推理；保持 train/val 相同的归一化（按图像 p1–p99 或 ImageNet 均值方差）。")
    lines.append("- 损失：交叉熵 CE（~BT~ignore_index=255~BT~）+ Dice / Soft-Dice（按类别或 macro），可加类别权重缓解等轴/二次α/β 不均衡；边界像素可由掩膜的相邻类别差异生成 ignore mask，置为 255。")
    lines.append("- 增强：随机旋转 90°/180°、水平/垂直翻转、小角度旋转、随机裁剪、轻微亮度/对比度扰动；避免强颜色抖动与模糊（会破坏片层/网篮α衬度）。")
    lines.append("- 评估：per-class Dice / IoU、macro Dice、混淆矩阵；按 field 分层报告；与 GMM/Otsu 交叉校验基线对比；小样本建议 3–5 折按 field 分组交叉验证。")
    lines.append("- 伪标签注意事项：自动标签在 EB 网篮组织与相界处误差较大；建议先用少量人工修正样本微调，或做 confidence-aware 训练（参考 QC 状态与跨引擎一致性）。")
    lines.append("")
    lines.append("## 7. 回接工作台")
    lines.append("")
    lines.append("- 本工作台当前为基于衬度 + 形态物理先验的无监督/半监督引擎；后续版本预留 ONNX 有监督模型接口（U-Net / DeepLabV3+ / SegFormer）。")
    lines.append("- 模型推理输出请转换为**三精确相位 RGB** 的纯相图（等轴α ~BT~#f97316~BT~、片层/网篮α ~BT~#3b82f6~BT~、β相 ~BT~#10b981~BT~），即可按工作台「人工修正」标签格式（~BT~/api/refine~BT~）回接并重算特征/统计。")
    lines.append("- 人工修正后的结果可再次导出 ~BT~dataset~BT~，形成「自动/人工标注 → 训练 → 回接 → 修正」的迭代闭环。")
    lines.append("")
    lines.append("## 8. 本次导出信息")
    lines.append("")
    lines.append(f"- 数据源：{manifest.get('source', source)}；生成时间：{generated_at}；应用版本：{APP_NAME} v{APP_VERSION}")
    lines.append(f"- 分析引擎：{params.get('engine', 'hybrid')}；分析参数：{p_lines}")
    lines.append(f"- 样本：{n}（train {n_train} / val {n_val}）；排除：{len(excluded)}；人工修正：{len(manual_ids)}")
    lines.append(f"- 校验：images {n} 张 + masks {n} 张 + manifest.json + README.md；打包为 ~BT~{DATASET_ZIP_NAME}~BT~（标准 ZIP）。")
    lines.append("- 统计与特征口径：等轴α尺寸=等效圆直径（剔除边界晶粒）；二次α宽度=骨架局部厚度；相含量=二维面积分数；未做 3D 体视学修正。")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("*本训练集由 Ti-Microstructure Studio 自动生成，仅用于科研与方法验证；标签为伪标签/人工修正标签，非人工金标准，使用前请复核并遵守本地数据管理要求。*")
    lines.append("")
    text = "\n".join(lines)
    text = text.replace("~FENCE~", chr(96) * 3).replace("~BT~", chr(96))
    return text


def _export_dataset_format(
    views: Sequence[Dict[str, Any]],
    out_dir: Path,
    params: Dict[str, Any],
    *,
    source: str,
    generated_at: str,
    errors: Optional[Sequence[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:

    from PIL import Image

    out_dir = Path(out_dir)
    ordered = _order_views(views)
    ds_dir = out_dir / DATASET_DIR_NAME
    images_dir = ds_dir / "images"
    masks_dir = ds_dir / "masks"
    if ds_dir.exists():
        shutil.rmtree(ds_dir)
    images_dir.mkdir(parents=True, exist_ok=True)
    masks_dir.mkdir(parents=True, exist_ok=True)

    excluded: List[Dict[str, Any]] = []
    used_stems: Dict[str, str] = {}
    pending: List[Dict[str, Any]] = []

    for v in ordered:
        meta = v["meta"]
        sample = v["sample"]
        analysis = v["analysis"]
        result = v["result"]
        sid = meta["id"]
        arts = _resolve_artifacts(result, OUTPUT_DIR)
        labels_path = arts.get("labels")
        orig_path = arts.get("original") or _resolve_sample_image(sample)
        reasons: List[str] = []
        if labels_path is None:
            reasons.append("缺少分割标签产物 labels.png")
        if orig_path is None:
            reasons.append("缺少原图产物 original.jpg 或样本图像")
        if reasons:
            excluded.append({"id": sid, "reason": "；".join(reasons)})
            continue

        stem = _safe_file_stem(sid)
        if stem in used_stems:
            stem = f"{stem}_{len(used_stems) + 1}"
        used_stems[stem] = sid

        try:
            with Image.open(orig_path) as im:
                src_size = (int(im.width), int(im.height))
        except Exception as exc:
            excluded.append({"id": sid, "reason": f"原图无法读取：{type(exc).__name__}: {exc}"})
            continue
        target_h = _dataset_target_height(analysis, src_size)
        target_w = DATASET_TARGET_WIDTH

        try:
            img = _dataset_prepare_image(orig_path, target_w, target_h)
            img_path = images_dir / f"{stem}.jpg"
            img.save(img_path, format="JPEG", quality=93, optimize=True)

            mask_rgb = _dataset_labels_to_rgb(labels_path, target_w, target_h)
            mask_path = masks_dir / f"{stem}.png"
            Image.fromarray(mask_rgb, mode="RGB").save(mask_path, format="PNG", optimize=True)
        except Exception as exc:
            excluded.append({"id": sid, "reason": f"图像/掩膜处理失败：{type(exc).__name__}: {exc}"})
            for p in (images_dir / f"{stem}.jpg", masks_dir / f"{stem}.png"):
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
            continue

        manual = result.get("manual") or {}
        qc = analysis.get("qc") or {}
        pending.append(
            {
                "view": v,
                "image": f"images/{stem}.jpg",
                "mask": f"masks/{stem}.png",
                "image_size": [target_w, target_h],
                "manual_edited": bool(manual.get("edited")),
                "qc_status": str(qc.get("status") or ""),
                "qc_score": _num(qc.get("score")),
                "split": dataset_split(meta, sample),
                "scale_um_per_px": _num(sample.get("scale_um_per_px")),
                "analysis_id": str(result.get("analysis_id") or ""),
            }
        )

    if not pending:
        detail = "；".join(f"{e['id']}：{e['reason']}" for e in excluded[:5])
        raise ProcessingError(
            "无法生成 AI 训练集：没有样本同时具备原图与分割标签产物（labels.png / original.jpg）。"
            + (f" 详情：{detail}" if detail else "")
        )


    samples_out: List[Dict[str, Any]] = []
    for item in pending:
        meta = item["view"]["meta"]
        samples_out.append(
            {
                "id": meta["id"],
                "image": item["image"],
                "mask": item["mask"],
                "tissue_type": meta["tissue_type"],
                "tissue_label": meta["tissue_label"],
                "stage": meta["stage"],
                "field": meta["field"],
                "scale_um_per_px": item["scale_um_per_px"],
                "manual_edited": item["manual_edited"],
                "qc_status": item["qc_status"],
                "split": item["split"],
                "image_size": item["image_size"],
                "qc_score": item["qc_score"],
                "analysis_id": item["analysis_id"],
            }
        )
    sizes = {tuple(s["image_size"]) for s in samples_out}
    image_size_top: Optional[List[int]] = list(next(iter(sizes))) if len(sizes) == 1 else None
    n_train = sum(1 for s in samples_out if s["split"] == "train")
    n_val = sum(1 for s in samples_out if s["split"] == "val")
    manifest: Dict[str, Any] = {
        "version": "1.0",
        "generated_at": generated_at,
        "task": DATASET_TASK,
        "app": APP_NAME,
        "app_version": APP_VERSION,
        "description": "钛合金三相位（等轴α / 片层·网篮α / β相）显微组织语义分割训练集：由 Ti-Microstructure Studio 自动分割与人工修正结果导出，作为冷启动伪标签使用。",
        "classes": [dict(c) for c in DATASET_CLASSES],
        "ignore_index": 255,
        "image_size": image_size_top,
        "image_format": "JPEG (quality 93, RGB, 2400 px wide)",
        "mask_format": "PNG (RGB, lossless, exact phase colours, same size as image)",
        "mask_color_map": {c["hex"]: c["id"] for c in DATASET_CLASSES},
        "n_samples": len(samples_out),
        "n_train": n_train,
        "n_val": n_val,
        "split_rule": DATASET_SPLIT_RULE,
        "samples": samples_out,
        "excluded": excluded,
        "notes": _DATASET_NOTES,
        "provenance": {
            "source": source,
            "engine": params.get("engine", "hybrid"),
            "analysis_params": params,
            "n_export_errors": len(list(errors or [])),
            "frame": "二维截面视场；等轴α尺寸为 ECD（剔除边界晶粒），二次α宽度为骨架局部厚度；未做 3D 体视学修正。",
        },
    }
    manifest_path = ds_dir / "manifest.json"
    manifest_path.write_text(dumps_safe(manifest, indent=2) + "\n", encoding="utf-8")


    readme_path = ds_dir / "README.md"
    readme_path.write_text(_dataset_readme(manifest, params, source=source, generated_at=generated_at), encoding="utf-8")


    zip_path = out_dir / DATASET_ZIP_NAME
    if zip_path.exists():
        try:
            zip_path.unlink()
        except OSError:
            pass
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(ds_dir.rglob("*")):
            if p.is_file():
                arcname = f"{DATASET_DIR_NAME}/{p.relative_to(ds_dir).as_posix()}"
                zf.write(p, arcname)

    return [
        _file_entry(zip_path, out_dir, "dataset"),
        _file_entry(manifest_path, out_dir, "dataset"),
        _file_entry(readme_path, out_dir, "dataset"),
    ]

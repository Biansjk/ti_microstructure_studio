from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("TMS_DATA_DIR", PROJECT_ROOT / "data"))
SAMPLE_DIR = Path(os.environ.get("TMS_SAMPLE_DIR", DATA_DIR / "samples"))
UPLOAD_DIR = Path(os.environ.get("TMS_UPLOAD_DIR", DATA_DIR / "uploads"))
UPLOAD_IMAGE_DIR = UPLOAD_DIR / "images"
OUTPUT_DIR = Path(os.environ.get("TMS_OUTPUT_DIR", PROJECT_ROOT / "output"))
CACHE_DIR = OUTPUT_DIR / "cache"
EXPORT_DIR = OUTPUT_DIR / "exports"
FRONTEND_DIR = PROJECT_ROOT / "frontend"

APP_VERSION = (PROJECT_ROOT / "VERSION").read_text(encoding="utf-8").strip()
APP_NAME = "钛合金显微组织分析工作台"
APP_NAME_EN = "Ti-Microstructure Studio"
DEFAULT_PORT = 8770

PHASE_COLORS: Dict[str, str] = {
    "equiaxed_alpha": "#f97316",
    "secondary_alpha": "#3b82f6",
    "beta": "#10b981",
}
PHASE_RGB: Dict[str, List[int]] = {
    "equiaxed_alpha": [249, 115, 22],
    "secondary_alpha": [59, 130, 246],
    "beta": [16, 185, 129],
}
PHASE_LABELS: Dict[str, str] = {
    "equiaxed_alpha": "等轴α",
    "secondary_alpha": "片层/网篮α",
    "beta": "β相",
}
PHASE_ORDER = ["equiaxed_alpha", "secondary_alpha", "beta"]

TISSUE_TYPES: Dict[str, Dict[str, Any]] = {
    "equiaxed_lamellar": {
        "value": "equiaxed_lamellar",
        "label": "等轴+片层",
        "short": "EL",
        "secondary_label": "片层α",
        "secondary_short": "片层α",
        "color": "#d97706",
        "description": "等轴α + 片层α（片层集落）+ β相。",
    },
    "equiaxed_basketweave": {
        "value": "equiaxed_basketweave",
        "label": "等轴+网篮",
        "short": "EB",
        "secondary_label": "网篮α",
        "secondary_short": "网篮α",
        "color": "#2563eb",
        "description": "等轴α + 网篮α（交织细针/短片层）+ β相。",
    },
}
TISSUE_ORDER = ["equiaxed_lamellar", "equiaxed_basketweave"]


BUILTIN_TISSUE_IDS: List[str] = ["equiaxed_lamellar", "equiaxed_basketweave"]
CUSTOM_TISSUE_PREFIX = "custom_"
CUSTOM_TISSUE_FILE = Path(os.environ.get("TMS_TISSUE_FILE", DATA_DIR / "tissue_types.json"))
CUSTOM_TISSUE_LIMITS: Dict[str, int] = {
    "max_custom": 20,
    "label_max": 24,
    "short_max": 8,
    "secondary_max": 12,
    "description_max": 160,
}
CUSTOM_TISSUE_PALETTE: List[str] = [
    "#0d9488", "#7c3aed", "#db2777", "#65a30d", "#0891b2",
    "#ea580c", "#4f46e5", "#be123c", "#0284c7", "#9333ea",
    "#15803d", "#b45309", "#1d4ed8", "#a21caf", "#0f766e",
]
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _norm_hex_color(value: Any) -> str | None:
    s = str(value or "").strip()
    if not s:
        return None
    if not s.startswith("#"):
        s = "#" + s
    if not _COLOR_RE.match(s):
        return None
    return s.lower()


def _tissue_short_taken(short: str, *, exclude: str | None = None) -> bool:
    key = short.strip().casefold()
    for tid, info in TISSUE_TYPES.items():
        if tid == exclude:
            continue
        if str(info.get("short", "")).strip().casefold() == key:
            return True
    return False


def _next_custom_short() -> str:
    i = 1
    while _tissue_short_taken(f"C{i}"):
        i += 1
    return f"C{i}"


def _next_custom_color() -> str:
    used = {str(v.get("color", "")).lower() for v in TISSUE_TYPES.values()}
    for c in CUSTOM_TISSUE_PALETTE:
        if c.lower() not in used:
            return c
    return CUSTOM_TISSUE_PALETTE[len(custom_tissue_types()) % len(CUSTOM_TISSUE_PALETTE)]


def _custom_public(info: Dict[str, Any]) -> Dict[str, Any]:

    return {
        "value": str(info["value"]),
        "label": str(info["label"]),
        "short": str(info.get("short", "")),
        "secondary_label": str(info.get("secondary_label", "二次α")),
        "secondary_short": str(info.get("secondary_short") or info.get("secondary_label", "二次α")),
        "color": str(info.get("color", "#64748b")),
        "description": str(info.get("description", "")),
        "base_type": str(info.get("base_type", "custom")),
        "is_custom": True,
        "created_at": str(info.get("created_at", "")),
    }


def _normalize_custom_tissue(raw: Dict[str, Any]) -> Dict[str, Any] | None:

    if not isinstance(raw, dict):
        return None
    value = str(raw.get("value") or "").strip()
    label = re.sub(r"\s+", " ", str(raw.get("label") or "").strip())
    if not value or not label or value in BUILTIN_TISSUE_IDS:
        return None
    if len(label) > CUSTOM_TISSUE_LIMITS["label_max"]:
        return None
    secondary = str(raw.get("secondary_label") or "二次α").strip()
    if not secondary:
        secondary = "二次α"
    if len(secondary) > CUSTOM_TISSUE_LIMITS["secondary_max"]:
        secondary = secondary[: CUSTOM_TISSUE_LIMITS["secondary_max"]]
    short = str(raw.get("short") or "").strip()
    if not short:
        short = _next_custom_short()
    if len(short) > CUSTOM_TISSUE_LIMITS["short_max"]:
        short = short[: CUSTOM_TISSUE_LIMITS["short_max"]]
    color = _norm_hex_color(raw.get("color"))
    if not color:
        color = _next_custom_color()
    desc = re.sub(r"\s+", " ", str(raw.get("description") or "").strip())
    if len(desc) > CUSTOM_TISSUE_LIMITS["description_max"]:
        desc = desc[: CUSTOM_TISSUE_LIMITS["description_max"]]
    if not desc:
        desc = f"自定义组织类型：等轴α + {secondary} + β相（沿用三相位形态–灰度混合分割；仅名称/配色/分组不同）。"
    base_type = str(raw.get("base_type") or "custom").strip()
    if base_type not in ("custom", "equiaxed_lamellar", "equiaxed_basketweave"):
        base_type = "custom"
    return {
        "value": value,
        "label": label,
        "short": short,
        "secondary_label": secondary,
        "secondary_short": secondary,
        "color": color,
        "description": desc,
        "base_type": base_type,
        "is_custom": True,
        "created_at": str(raw.get("created_at") or ""),
    }


def _persist_custom_tissue_types() -> None:
    items = [_custom_public(TISSUE_TYPES[k]) for k in TISSUE_ORDER if k in TISSUE_TYPES and TISSUE_TYPES[k].get("is_custom")]
    payload = {"version": 1, "updated_at": datetime.now().isoformat(timespec="seconds"), "custom": items}
    CUSTOM_TISSUE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CUSTOM_TISSUE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(CUSTOM_TISSUE_FILE)


def _load_custom_tissue_types() -> None:

    if not CUSTOM_TISSUE_FILE.is_file():
        return
    try:
        data = json.loads(CUSTOM_TISSUE_FILE.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return
    raw_items = data.get("custom", []) if isinstance(data, dict) else data
    if not isinstance(raw_items, list):
        return
    for raw in raw_items:
        item = _normalize_custom_tissue(raw)
        if not item or item["value"] in TISSUE_TYPES:
            continue
        if item["value"] in BUILTIN_TISSUE_IDS:
            continue
        TISSUE_TYPES[item["value"]] = item
        if item["value"] not in TISSUE_ORDER:
            TISSUE_ORDER.append(item["value"])


def custom_tissue_limits() -> Dict[str, int]:

    return dict(CUSTOM_TISSUE_LIMITS)


def custom_tissue_palette() -> List[str]:

    return list(CUSTOM_TISSUE_PALETTE)


def builtin_tissue_types() -> List[Dict[str, Any]]:

    out: List[Dict[str, Any]] = []
    for k in BUILTIN_TISSUE_IDS:
        info = TISSUE_TYPES.get(k)
        if info:
            d = dict(info)
            d["is_custom"] = False
            out.append(d)
    return out


def custom_tissue_types() -> List[Dict[str, Any]]:

    return [
        _custom_public(TISSUE_TYPES[k])
        for k in TISSUE_ORDER
        if k in TISSUE_TYPES and TISSUE_TYPES[k].get("is_custom")
    ]


def all_tissue_types() -> List[Dict[str, Any]]:

    out: List[Dict[str, Any]] = []
    for k in TISSUE_ORDER:
        info = TISSUE_TYPES.get(k)
        if not info:
            continue
        if info.get("is_custom"):
            out.append(_custom_public(info))
        else:
            d = dict(info)
            d["is_custom"] = False
            out.append(d)
    return out


def is_custom_tissue_type(value: Any) -> bool:
    return bool(value) and value in TISSUE_TYPES and bool(TISSUE_TYPES[value].get("is_custom"))


def add_custom_tissue_type(payload: Dict[str, Any]) -> Dict[str, Any]:


    payload = payload or {}
    existing_custom = custom_tissue_types()
    if len(existing_custom) >= CUSTOM_TISSUE_LIMITS["max_custom"]:
        raise ValueError(f"自定义组织类型已达上限（{CUSTOM_TISSUE_LIMITS['max_custom']} 个）；请先删除不再使用的自定义类型。")
    label = re.sub(r"\s+", " ", str(payload.get("label") or "").strip())
    if not label:
        raise ValueError("请填写组织类型名称（例如：等轴+针状）。")
    if len(label) > CUSTOM_TISSUE_LIMITS["label_max"]:
        raise ValueError(f"组织类型名称过长（最多 {CUSTOM_TISSUE_LIMITS['label_max']} 个字符）。")
    for info in TISSUE_TYPES.values():
        if str(info.get("label", "")).strip().casefold() == label.casefold():
            raise ValueError(f"已存在同名组织类型「{info.get('label', label)}」，请直接选择或更换名称。")
    secondary = re.sub(r"\s+", " ", str(payload.get("secondary_label") or "").strip())
    if not secondary:
        raise ValueError("请填写二次α的名称（例如：片层α / 网篮α / 针状α）。")
    if len(secondary) > CUSTOM_TISSUE_LIMITS["secondary_max"]:
        raise ValueError(f"二次α名称过长（最多 {CUSTOM_TISSUE_LIMITS['secondary_max']} 个字符）。")
    short = str(payload.get("short") or "").strip()
    if not short:
        short = _next_custom_short()
    if len(short) > CUSTOM_TISSUE_LIMITS["short_max"]:
        raise ValueError(f"简称过长（最多 {CUSTOM_TISSUE_LIMITS['short_max']} 个字符）。")
    if _tissue_short_taken(short):
        raise ValueError(f"简称「{short}」已被其他组织类型占用，请更换（或留空自动生成）。")
    color = _norm_hex_color(payload.get("color"))
    if payload.get("color") and not color:
        raise ValueError("标识色格式应为 #RRGGBB（例如 #0d9488）。")
    if not color:
        color = _next_custom_color()
    desc = re.sub(r"\s+", " ", str(payload.get("description") or "").strip())
    if len(desc) > CUSTOM_TISSUE_LIMITS["description_max"]:
        raise ValueError(f"说明过长（最多 {CUSTOM_TISSUE_LIMITS['description_max']} 个字符）。")
    if not desc:
        desc = f"自定义组织类型：等轴α + {secondary} + β相（沿用三相位形态–灰度混合分割；仅名称/配色/分组不同）。"
    base_type = str(payload.get("base_type") or "custom").strip()
    if base_type not in ("custom", "equiaxed_lamellar", "equiaxed_basketweave"):
        base_type = "custom"
    value = CUSTOM_TISSUE_PREFIX + uuid.uuid4().hex[:8]
    while value in TISSUE_TYPES:
        value = CUSTOM_TISSUE_PREFIX + uuid.uuid4().hex[:8]
    item = {
        "value": value,
        "label": label,
        "short": short,
        "secondary_label": secondary,
        "secondary_short": secondary,
        "color": color,
        "description": desc,
        "base_type": base_type,
        "is_custom": True,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    TISSUE_TYPES[value] = item
    TISSUE_ORDER.append(value)
    try:
        _persist_custom_tissue_types()
    except OSError as exc:
        TISSUE_TYPES.pop(value, None)
        try:
            TISSUE_ORDER.remove(value)
        except ValueError:
            pass
        raise ValueError(f"组织类型保存失败：{exc}") from exc
    return _custom_public(item)


def delete_custom_tissue_type(value: str) -> Dict[str, Any]:

    value = str(value or "").strip()
    if value in BUILTIN_TISSUE_IDS:
        raise ValueError("内置组织类型（等轴+片层 / 等轴+网篮）不可删除。")
    if not is_custom_tissue_type(value):
        raise ValueError("未找到该自定义组织类型（可能已被删除）。")
    removed = TISSUE_TYPES.pop(value)
    try:
        TISSUE_ORDER.remove(value)
    except ValueError:
        pass
    try:
        _persist_custom_tissue_types()
    except OSError as exc:
        TISSUE_TYPES[value] = removed
        TISSUE_ORDER.append(value)
        raise ValueError(f"组织类型删除保存失败：{exc}") from exc
    return _custom_public(removed)


_load_custom_tissue_types()

STAGES: List[Dict[str, str]] = [
    {"value": "初始态", "key": "T0", "label": "初始态", "color": "#64748b", "description": "加载前/初始组织"},
    {"value": "阶段一", "key": "T1", "label": "阶段一", "color": "#0ea5e9", "description": "蠕变/加载 阶段一"},
    {"value": "阶段二", "key": "T2", "label": "阶段二", "color": "#8b5cf6", "description": "蠕变/加载 阶段二"},
]
STAGE_ORDER = ["初始态", "阶段一", "阶段二"]

ENGINES: List[Dict[str, str]] = [
    {"value": "hybrid", "label": "形态–灰度混合引擎", "short": "Hybrid", "description": "两阶段阈值分离β + 局部厚度分水岭分离等轴α/片层(网篮)α + 骨架宽度量测；默认主引擎。"},
    {"value": "gmm", "label": "GMM 三簇聚类", "short": "GMM", "description": "一维三组分高斯混合模型；最亮簇为β，其余为α后按厚度细分；用于交叉校验与冷启动对照。"},
    {"value": "otsu", "label": "Otsu 阈值基线", "short": "Otsu", "description": "全局 Otsu 阈值分离β，再按厚度细分α；传统基线，用于对照与交叉校验。"},
]

DEFAULT_PARAMS: Dict[str, Any] = {
    "engine": "hybrid",
    "analysis_max_width": 2400,
    "crop_bottom_pct": 0.0,
    "scale_override_um_per_px": None,
    "intensity_normalize": True,
    "beta_sensitivity": 0.0,
    "equiaxed_min_thickness_um": 2.4,
    "equiaxed_weak_thickness_um": 0.9,
    "min_grain_area_um2": 20.0,
    "min_secondary_area_um2": 0.15,
    "smooth_sigma_px": 1.0,
    "grain_split_h_um": 0.9,
    "border_grains_excluded": True,
    "cross_check": True,
    "tissue_type_override": None,
}

PARAM_LABELS: Dict[str, str] = {
    "engine": "分析引擎",
    "analysis_max_width": "分析分辨率（最长边 px）",
    "crop_bottom_pct": "底部信息栏裁切 (%)",
    "scale_override_um_per_px": "标尺覆盖 (µm/px)",
    "intensity_normalize": "百分位强度归一化（p1–p99）",
    "beta_sensitivity": "β 检出灵敏度（-1 保守 … +1 积极）",
    "equiaxed_min_thickness_um": "等轴α最小局部厚度 (µm)",
    "equiaxed_weak_thickness_um": "等轴α弱厚度门限 (µm)",
    "min_grain_area_um2": "等轴α最小晶粒面积 (µm²)",
    "min_secondary_area_um2": "二次α最小连通域面积 (µm²)",
    "smooth_sigma_px": "平滑 σ (px)",
    "grain_split_h_um": "晶粒分割 h-maxima 深度 (µm)",
    "border_grains_excluded": "尺寸统计剔除边界晶粒",
    "cross_check": "运行 GMM/Otsu 交叉校验",
    "tissue_type_override": "组织类型覆盖",
}

PARAM_LIMITS: Dict[str, List[Any]] = {
    "analysis_max_width": [1200, 4096],
    "crop_bottom_pct": [0.0, 40.0],
    "beta_sensitivity": [-1.0, 1.0],
    "equiaxed_min_thickness_um": [1.0, 8.0],
    "equiaxed_weak_thickness_um": [0.3, 3.0],
    "min_grain_area_um2": [4.0, 500.0],
    "min_secondary_area_um2": [0.03, 20.0],
    "smooth_sigma_px": [0.0, 4.0],
    "grain_split_h_um": [0.2, 3.0],
}


METRICS: List[Dict[str, Any]] = [
    {"key": "equiaxed_alpha_pct", "label": "等轴α含量", "short": "等轴α", "unit": "%", "group": "phase", "description": "等轴α像素面积占有效视场面积百分比（二维面积分数）。"},
    {"key": "equiaxed_mean_ecd_um", "label": "等轴α平均晶粒尺寸", "short": "等轴α尺寸", "unit": "µm", "group": "equiaxed", "description": "等轴α晶粒等效圆直径（ECD=2√(A/π)）的算术平均值，默认剔除接触视场边界的晶粒。"},
    {"key": "equiaxed_median_ecd_um", "label": "等轴α中位晶粒尺寸", "short": "等轴α中位", "unit": "µm", "group": "equiaxed", "description": "等轴α晶粒 ECD 的中位数，对少量粗大晶粒更稳健。"},
    {"key": "grain_count", "label": "等轴α晶粒数", "short": "晶粒数", "unit": "个", "group": "equiaxed", "description": "视场内识别出的等轴α晶粒总数（含边界晶粒）。"},
    {"key": "secondary_alpha_pct", "label": "片层/网篮α含量", "short": "二次α", "unit": "%", "group": "phase", "description": "片层α（EL）或网篮α（EB）像素面积占有效视场面积百分比。"},
    {"key": "secondary_mean_width_um", "label": "片层/网篮α平均宽度", "short": "二次α宽度", "unit": "µm", "group": "secondary", "description": "对二次α掩膜骨架处 2×距离变换得到的局部厚度样本取均值。"},
    {"key": "secondary_median_width_um", "label": "片层/网篮α中位宽度", "short": "二次α中位宽", "unit": "µm", "group": "secondary", "description": "二次α骨架局部厚度的中位数。"},
    {"key": "secondary_mean_length_um", "label": "片层/网篮α平均长度", "short": "二次α长度", "unit": "µm", "group": "secondary", "description": "二次α连通域骨架长度均值（近似）。"},
    {"key": "beta_pct", "label": "β相含量", "short": "β相", "unit": "%", "group": "phase", "description": "β相像素面积占有效视场面积百分比。"},
    {"key": "alpha_total_pct", "label": "α相总含量", "short": "α总量", "unit": "%", "group": "phase", "description": "等轴α与片层/网篮α含量之和。"},
]
METRIC_MAP: Dict[str, Dict[str, Any]] = {m["key"]: m for m in METRICS}
CORE_METRICS = [m["key"] for m in METRICS]
CORRELATION_METRICS = [
    "equiaxed_alpha_pct",
    "equiaxed_mean_ecd_um",
    "secondary_alpha_pct",
    "secondary_mean_width_um",
    "beta_pct",
    "alpha_total_pct",
]

STATUS_LABELS = {"ok": "通过", "review": "建议复核", "warn": "需复核"}
UPLOAD_EXTENSIONS = {".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp"}
MAX_UPLOAD_MB = 200

LITERATURE: List[Dict[str, str]] = [
    {"title": "MaterialAlphaSAM: 面向钛合金初生α相分割的 SAM 域适应方法", "note": "钛合金数据上报告 89.53% IoU / 94.40% F1；适合少样本/弱边界场景，推理开销较大，列为后续增强路线。"},
    {"title": "U-Net / DeepLabV3+ 在 Ti-6Al-4V 层状与双态组织分割中的应用", "note": "文献报告像素级精度约 95–97%；需像素级标注，适合作为后续有监督主力模型。"},
    {"title": "SegFormer 在 TC4 片层集落取向识别中的优势", "note": "约 90% 像素精度 / 0.7 mIoU，等轴α IoU≈0.87；注意力机制对片层集落取向差异更敏感。"},
    {"title": "GMM（K=3）在双相钛合金/TiAl 金相组织无监督分割中的表现", "note": "无标注条件下性能接近 FCN/U-Net/DeepLabV3+，适合作为冷启动与交叉校验；本工作台以 GMM 作为独立校验引擎。"},
    {"title": "基于 OpenCV 的 α 片层厚度自动统计与体视学修正", "note": "骨架化+距离变换提取局部厚度；本工作台采用该思路，未做 3D 体视学修正，结果按二维截面口径解释。"},
]


def merge_params(overrides: Dict[str, Any] | None) -> Dict[str, Any]:

    params = dict(DEFAULT_PARAMS)
    if overrides:
        for k, v in overrides.items():
            if k not in DEFAULT_PARAMS:
                continue
            params[k] = v

    if params.get("engine") not in ("hybrid", "gmm", "otsu"):
        params["engine"] = "hybrid"
    tto = params.get("tissue_type_override")
    if tto in (None, "") or tto not in TISSUE_TYPES:
        params["tissue_type_override"] = None

    for key in ("intensity_normalize", "border_grains_excluded", "cross_check"):
        params[key] = bool(params.get(key, DEFAULT_PARAMS[key]))

    for key, (lo, hi) in PARAM_LIMITS.items():
        try:
            val = float(params.get(key, DEFAULT_PARAMS[key]))
        except (TypeError, ValueError):
            val = float(DEFAULT_PARAMS[key])
        if val != val:
            val = float(DEFAULT_PARAMS[key])
        params[key] = min(hi, max(lo, val))
    params["analysis_max_width"] = int(round(params["analysis_max_width"]))
    params["crop_bottom_pct"] = round(params["crop_bottom_pct"], 2)
    params["beta_sensitivity"] = round(params["beta_sensitivity"], 3)
    for key in ("scale_override_um_per_px",):
        v = params.get(key)
        if v in (None, "", 0, "0"):
            params[key] = None
        else:
            try:
                fv = float(v)
                params[key] = fv if fv > 0 else None
            except (TypeError, ValueError):
                params[key] = None

    if params["equiaxed_weak_thickness_um"] >= params["equiaxed_min_thickness_um"]:
        params["equiaxed_weak_thickness_um"] = max(0.3, round(params["equiaxed_min_thickness_um"] * 0.45, 2))
    return params


def ensure_dirs() -> None:
    for d in (DATA_DIR, SAMPLE_DIR, UPLOAD_DIR, UPLOAD_IMAGE_DIR, OUTPUT_DIR, CACHE_DIR, EXPORT_DIR, FRONTEND_DIR):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import cv2 as cv
import numpy as np
from PIL import Image

try:
    from .. import config as cfg
except ImportError:
    try:
        from backend import config as cfg
    except ImportError:
        import config as cfg

from .errors import ImageReadError, ProcessingError


ENGINE_VERSION = "1.4.4"


RULE_SIGNATURE: Dict[str, Any] = {
    "engine_version": ENGINE_VERSION,
    "hybrid_beta_rule": "two_stage_otsu",
    "hybrid_floor": 70.0,
    "normalization": "p1_p99",
    "sensitivity_offset": 18.0,
    "min_beta_area_um2": 0.12,
    "beta_morph": "open3_close3",
    "alpha_split": "half_res_watershed_on_neg_thickness",
    "secondary_halo_um": 1.8,
    "grain_split": "half_res_hmaxima_watershed",
    "width_rule": "skeleton_no_junction_2x_dt_secondary",
    "width_min_um": 0.03,
    "gmm_rule": "hist_em_k3_1024bins_posterior05",
    "cross_check_split_factor": 3,
    "circularity_rule": "4pi*A/P_hull_crofton^2",
    "solidity_rule": "area/hull_area",
    "refine_cache_priority": True,
}

DEFAULT_FIELD_WIDTH_UM = 100.0
TIF_SUFFIXES = {".tif", ".tiff", ".btf", ".stk"}


@dataclass
class Preprocessed:


    rgb: np.ndarray
    S: np.ndarray
    gray_raw: np.ndarray
    width: int
    height: int
    orig_width: int
    orig_height: int
    scale_um_per_px: float
    field_width_um: float
    crop_bottom_pct: float
    resize_factor: float
    normalization: bool
    norm_lo: float
    norm_hi: float
    image_stats: Dict[str, float]
    meta: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_grayscale(self) -> bool:
        return bool(
            np.array_equal(self.rgb[..., 0], self.rgb[..., 1])
            and np.array_equal(self.rgb[..., 1], self.rgb[..., 2])
        )


def _to_uint8(arr: np.ndarray) -> np.ndarray:

    if arr.dtype == np.uint8:
        return arr
    a = arr.astype(np.float32)
    if arr.dtype == np.uint16:

        lo, hi = np.percentile(a, [0.5, 99.5])
    else:
        lo, hi = np.percentile(a, [1.0, 99.0])
    if not np.isfinite(lo) or not np.isfinite(hi) or hi - lo < 1e-6:
        lo, hi = float(np.nanmin(a)), float(np.nanmax(a))
        if hi - lo < 1e-6:
            return np.zeros(a.shape, np.uint8)
    return np.clip((a - lo) / (hi - lo) * 255.0, 0, 255).astype(np.uint8)


def _read_tiff(path: Path) -> np.ndarray:
    try:
        import tifffile
    except Exception as exc:
        raise ImageReadError(f"TIFF 读取需要 tifffile：{exc}") from exc
    try:
        arr = tifffile.imread(str(path))
    except Exception as exc:
        raise ImageReadError(f"图像读取失败（TIFF）：{path.name}：{exc}") from exc
    arr = np.asarray(arr)

    if arr.ndim == 4:
        arr = arr[0]
    elif arr.ndim == 3 and arr.shape[0] in (3, 4) and arr.shape[-1] not in (3, 4):
        arr = np.moveaxis(arr, 0, -1)
    if arr.ndim == 2:
        return _to_uint8(arr)
    if arr.ndim == 3:
        if arr.shape[-1] == 4:
            arr = arr[..., :3]
        elif arr.shape[-1] == 2:
            arr = arr[..., 0]
        if arr.ndim == 2:
            return _to_uint8(arr)
        if arr.shape[-1] == 3:
            return np.stack([_to_uint8(arr[..., i]) for i in range(3)], axis=-1)
    raise ImageReadError(f"不支持的 TIFF 图像结构：{arr.shape}")


def read_image(path: Path) -> np.ndarray:

    path = Path(path)
    if not path.is_file():
        raise ImageReadError(f"图像文件不存在：{path}")
    suffix = path.suffix.lower()
    try:
        if suffix in TIF_SUFFIXES:
            return _read_tiff(path)
        with Image.open(path) as im:
            im.load()
            if im.mode in ("I;16", "I;16B", "I;16L", "I", "F"):
                arr = np.asarray(im).astype(np.float32)
                g = _to_uint8(arr)
                return np.stack([g, g, g], axis=-1)
            if im.mode == "L":
                g = np.asarray(im, dtype=np.uint8)
                return np.stack([g, g, g], axis=-1)
            rgb = np.asarray(im.convert("RGB"), dtype=np.uint8)
            return rgb
    except ImageReadError:
        raise
    except Exception as exc:
        raise ImageReadError(f"图像读取失败：{path.name}：{exc}") from exc


def resolve_image_path(sample: Dict[str, Any]) -> Path:

    filename = sample.get("filename")
    candidates = []
    for key in ("image_path", "path", "file_path"):
        v = sample.get(key)
        if v:
            p = Path(str(v))
            candidates.append(p if p.is_absolute() else cfg.DATA_DIR / p)
    if filename:
        fn = str(filename)
        source = str(sample.get("source") or "builtin")
        candidates += [
            cfg.SAMPLE_DIR / fn,
            cfg.UPLOAD_IMAGE_DIR / fn,
            cfg.UPLOAD_DIR / fn,
            cfg.DATA_DIR / source / fn,
            cfg.DATA_DIR / source / "images" / fn,
        ]
    for p in candidates:
        try:
            if p.is_file():
                return p
        except OSError:
            continue
    raise ImageReadError(f"找不到样本图像：{sample.get('id') or filename or sample}")


def _image_stats(gray: np.ndarray) -> Dict[str, float]:

    g = gray.astype(np.float32)
    p05, p50, p95 = np.percentile(g, [5, 50, 95])
    std = float(g.std())
    dyn = float(p95 - p05)
    sat = float(((g <= 2) | (g >= 253)).mean() * 100.0)
    snr = float(dyn / (std + 1e-6)) if std > 0 else 0.0
    return {
        "p05": round(float(p05), 1),
        "p50": round(float(p50), 1),
        "p95": round(float(p95), 1),
        "dynamic_range": round(dyn, 1),
        "saturation_pct": round(sat, 2),
        "snr": round(snr, 2),
    }


def effective_crop_pct(sample: Dict[str, Any], params: Dict[str, Any]) -> float:

    try:
        pc = float(params.get("crop_bottom_pct") or 0.0)
    except (TypeError, ValueError):
        pc = 0.0
    if pc > 0:
        return float(min(40.0, max(0.0, pc)))
    try:
        sc = float(sample.get("crop_bottom_pct") or 0.0)
    except (TypeError, ValueError):
        sc = 0.0
    return float(min(40.0, max(0.0, sc)))


def analysis_dimensions(orig_w: int, orig_h: int, crop_pct: float, max_width: int) -> Tuple[int, int]:

    h = orig_h
    if crop_pct > 0:
        h = max(1, int(round(orig_h * (1.0 - crop_pct / 100.0))))
    w = orig_w
    if w > max_width:
        f = max_width / float(w)
        w = max(1, int(round(w * f)))
        h = max(1, int(round(h * f)))
    return int(w), int(h)


def base_scale_um_per_px(sample: Dict[str, Any], params: Dict[str, Any], orig_w: int) -> float:

    ov = params.get("scale_override_um_per_px")
    try:
        if ov not in (None, "", 0, "0"):
            v = float(ov)
            if v > 0:
                return v
    except (TypeError, ValueError):
        pass
    try:
        sc = sample.get("scale_um_per_px")
        if sc not in (None, "", 0, "0"):
            v = float(sc)
            if v > 0:
                return v
    except (TypeError, ValueError):
        pass
    try:
        fw = sample.get("field_width_um")
        if fw not in (None, "", 0, "0") and orig_w > 0:
            v = float(fw) / float(orig_w)
            if v > 0:
                return v
    except (TypeError, ValueError):
        pass
    return DEFAULT_FIELD_WIDTH_UM / float(max(orig_w, 1))


def preprocess(sample: Dict[str, Any], params: Dict[str, Any], image_path: Optional[Path] = None) -> Preprocessed:

    path = Path(image_path) if image_path is not None else resolve_image_path(sample)
    rgb_full = read_image(path)
    orig_h, orig_w = int(rgb_full.shape[0]), int(rgb_full.shape[1])

    crop_pct = effective_crop_pct(sample, params)
    crop_h = max(1, int(round(orig_h * (1.0 - crop_pct / 100.0)))) if crop_pct > 0 else orig_h
    rgb = rgb_full[:crop_h]
    del rgb_full

    max_w = int(params.get("analysis_max_width") or 2400)
    new_w, new_h = analysis_dimensions(orig_w, crop_h, 0.0, max_w)
    resize_factor = new_w / float(orig_w)
    if (new_h, new_w) != (rgb.shape[0], rgb.shape[1]):
        interp = cv.INTER_AREA if resize_factor < 1.0 else cv.INTER_LINEAR
        rgb = cv.resize(rgb, (new_w, new_h), interpolation=interp)
    rgb = np.ascontiguousarray(rgb, dtype=np.uint8)


    if np.array_equal(rgb[..., 0], rgb[..., 1]) and np.array_equal(rgb[..., 1], rgb[..., 2]):
        gray = np.ascontiguousarray(rgb[..., 0])
    else:
        gray = cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)

    img_stats = _image_stats(gray)


    sigma = float(params.get("smooth_sigma_px") or 0.0)
    gfloat = gray.astype(np.float32)
    smooth = cv.GaussianBlur(gfloat, (0, 0), sigma) if sigma > 0 else gfloat

    normalize = bool(params.get("intensity_normalize", True))
    if normalize:
        lo, hi = np.percentile(smooth, [1.0, 99.0])
        lo, hi = float(lo), float(hi)
        if not np.isfinite(lo) or not np.isfinite(hi) or hi - lo < 1e-6:
            lo, hi = float(smooth.min()), float(smooth.max())
            if hi - lo < 1e-6:
                hi = lo + 1.0
        S = np.clip((smooth - lo) / (hi - lo) * 255.0, 0.0, 255.0).astype(np.float32)
    else:
        lo, hi = 0.0, 255.0
        S = np.clip(smooth, 0.0, 255.0).astype(np.float32)

    base_scale = base_scale_um_per_px(sample, params, orig_w)

    scale = float(base_scale) * float(orig_w) / float(new_w)
    scale = round(scale, 8)
    field_width = round(new_w * scale, 3)

    meta = {
        "source_path": str(path),
        "orig_width": orig_w,
        "orig_height": orig_h,
        "crop_bottom_pct": round(crop_pct, 2),
        "resize_factor": round(resize_factor, 6),
        "analysis_width": new_w,
        "analysis_height": new_h,
        "base_scale_um_per_px": round(base_scale, 8),
        "scale_um_per_px": round(scale, 6),
        "field_width_um": field_width,
        "smooth_sigma_px": sigma,
        "intensity_normalize": normalize,
        "norm_percentiles": [1.0, 99.0],
        "norm_lo": round(lo, 3),
        "norm_hi": round(hi, 3),
        "norm_gain": round(255.0 / (hi - lo), 4) if hi - lo > 1e-6 else 1.0,
        "grayscale_source": True,
        "engine_version": ENGINE_VERSION,
    }
    return Preprocessed(
        rgb=rgb,
        S=S,
        gray_raw=gray,
        width=new_w,
        height=new_h,
        orig_width=orig_w,
        orig_height=orig_h,
        scale_um_per_px=scale,
        field_width_um=field_width,
        crop_bottom_pct=round(crop_pct, 2),
        resize_factor=resize_factor,
        normalization=normalize,
        norm_lo=lo,
        norm_hi=hi,
        image_stats=img_stats,
        meta=meta,
    )

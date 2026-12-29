from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import cv2 as cv
import numpy as np
from scipy import ndimage as ndi
from skimage.measure import perimeter_crofton, regionprops
from skimage.morphology import convex_hull_image, skeletonize

try:
    from .. import config as cfg
except ImportError:
    try:
        from backend import config as cfg
    except ImportError:
        import config as cfg

from . import segmentation as seg
from .errors import ParameterError

MIN_WIDTH_UM = seg.MIN_WIDTH_UM
GRAIN_BINS = 16
WIDTH_BINS = 24


def _r(x: Any, nd: int = 2) -> float:

    try:
        v = float(x)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(v):
        return 0.0
    return round(v, nd)


def _i(x: Any) -> int:
    try:
        v = int(round(float(x)))
    except (TypeError, ValueError):
        return 0
    return v if math.isfinite(float(x)) else 0


def phase_fractions_from_counts(n_eq: int, n_sec: int, n_beta: int) -> Tuple[Dict[str, float], Dict[str, float]]:

    total = max(1, int(n_eq) + int(n_sec) + int(n_beta))
    eq_pct = round(100.0 * n_eq / total, 2)
    sec_pct = round(100.0 * n_sec / total, 2)
    beta_pct = round(100.0 - eq_pct - sec_pct, 2)
    if beta_pct < 0.0:
        beta_pct = 0.0
    alpha_total = round(eq_pct + sec_pct, 2)
    fracs = {
        "equiaxed_alpha": eq_pct,
        "secondary_alpha": sec_pct,
        "beta": beta_pct,
        "alpha_total": alpha_total,
    }
    return fracs, {"total": total}


def _phase_areas(n_eq: int, n_sec: int, n_beta: int, scale: float) -> Dict[str, float]:
    px = scale * scale
    return {
        "equiaxed_alpha": _r(n_eq * px, 1),
        "secondary_alpha": _r(n_sec * px, 1),
        "beta": _r(n_beta * px, 1),
    }


def grain_properties(grain_labels: np.ndarray, scale: float) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:

    H, W = grain_labels.shape
    if not (grain_labels > 0).any():
        return [], {"border_ids": set(), "count": 0}
    scale_f = float(scale)
    records: List[Dict[str, Any]] = []
    border_ids = set()
    try:
        props = regionprops(grain_labels)
    except Exception as exc:
        raise ParameterError(f"晶粒区域测量失败：{exc}") from exc
    for rp in props:
        label = int(rp.label)
        area_px = int(rp.area)
        if area_px <= 0:
            continue
        area_um2 = area_px * scale_f * scale_f
        ecd = 2.0 * math.sqrt(area_um2 / math.pi) if area_um2 > 0 else 0.0
        major_px = getattr(rp, "axis_major_length", None)
        if major_px is None:
            major_px = getattr(rp, "major_axis_length", 0.0)
        minor_px = getattr(rp, "axis_minor_length", None)
        if minor_px is None:
            minor_px = getattr(rp, "minor_axis_length", 0.0)
        major = float(major_px) * scale_f
        minor = float(minor_px) * scale_f
        aspect = (major / minor) if minor > 1e-9 else 0.0
        minr, minc, maxr, maxc = rp.bbox


        try:
            crop = grain_labels[minr:maxr, minc:maxc] == label
            filled = ndi.binary_fill_holes(crop)
            filled_area = float(filled.sum())
            if filled_area > 0:
                hull = convex_hull_image(filled)
                hull_area = float(hull.sum())
                hull_perim = float(perimeter_crofton(hull, directions=8)) if hull_area > 0 else 0.0
            else:
                hull_area, hull_perim = 0.0, 0.0
            circ = (4.0 * math.pi * filled_area / (hull_perim * hull_perim)) if hull_perim > 1e-9 else 0.0
            circ = min(1.0, max(0.0, circ))
            solidity = (float(area_px) / hull_area) if hull_area > 0 else 0.0
            solidity = min(1.0, max(0.0, solidity))
        except Exception:
            circ, solidity = 0.0, 0.0
        border = bool(minr <= 0 or minc <= 0 or maxr >= H or maxc >= W)
        cy_px = int(round(float(rp.centroid[0])))
        cx_px = int(round(float(rp.centroid[1])))
        if border:
            border_ids.add(label)
        records.append({
            "src_label": label,
            "area_um2": _r(area_um2, 2),
            "ecd_um": _r(ecd, 2),
            "major_um": _r(major, 2),
            "minor_um": _r(minor, 2),
            "aspect_ratio": _r(aspect, 2),
            "circularity": _r(circ, 2),
            "solidity": _r(solidity, 2),
            "border": border,
            "cx_px": cx_px,
            "cy_px": cy_px,
            "cx_um": _r(cx_px * scale_f, 2),
            "cy_um": _r(cy_px * scale_f, 2),
            "_area_raw": area_um2,
            "_ecd_raw": ecd,
            "_major_raw": major,
            "_minor_raw": minor,
            "_circ_raw": circ,
            "_solidity_raw": solidity,
            "_aspect_raw": aspect,
        })

    records.sort(key=lambda d: (-d["_area_raw"], d["cy_px"], d["cx_px"]))
    grains: List[Dict[str, Any]] = []
    for idx, rec in enumerate(records, 1):
        g = {
            "id": idx,
            "area_um2": rec["area_um2"],
            "ecd_um": rec["ecd_um"],
            "major_um": rec["major_um"],
            "minor_um": rec["minor_um"],
            "aspect_ratio": rec["aspect_ratio"],
            "circularity": rec["circularity"],
            "solidity": rec["solidity"],
            "border": rec["border"],
            "cx_um": rec["cx_um"],
            "cy_um": rec["cy_um"],
            "cx_px": rec["cx_px"],
            "cy_px": rec["cy_px"],
        }
        grains.append(g)
    return grains, {"border_ids": border_ids, "count": len(grains), "_raw": records}


def grain_stats(grains: List[Dict[str, Any]], border_excluded: bool) -> Dict[str, Any]:

    raw = [g for g in grains]

    selected = [g for g in raw if (not g["border"])] if border_excluded else list(raw)
    n = len(selected)
    ecd = np.array([float(g["ecd_um"]) for g in selected], dtype=np.float64)
    area = np.array([float(g["area_um2"]) for g in selected], dtype=np.float64)
    circ = np.array([float(g["circularity"]) for g in selected], dtype=np.float64)
    sol = np.array([float(g.get("solidity", 0.0)) for g in selected], dtype=np.float64)
    asp = np.array([float(g["aspect_ratio"]) for g in selected], dtype=np.float64)
    if n == 0:
        return {
            "count": 0,
            "mean_ecd_um": 0.0,
            "median_ecd_um": 0.0,
            "std_ecd_um": 0.0,
            "min_ecd_um": 0.0,
            "max_ecd_um": 0.0,
            "d10_um": 0.0,
            "d50_um": 0.0,
            "d90_um": 0.0,
            "area_weighted_mean_ecd_um": 0.0,
            "cv": 0.0,
            "mean_circularity": 0.0,
            "mean_solidity": 0.0,
            "mean_aspect_ratio": 0.0,
            "astm_g_equiv": 0.0,
        }
    mean_ecd = float(ecd.mean())
    std_ecd = float(ecd.std(ddof=0))
    d10, d50, d90 = (float(x) for x in np.percentile(ecd, [10.0, 50.0, 90.0]))
    awm = float((area * ecd).sum() / area.sum()) if area.sum() > 0 else 0.0
    cvv = float(std_ecd / mean_ecd) if mean_ecd > 0 else 0.0
    astm = 0.0
    if mean_ecd > 0:
        astm = -6.643856 * math.log10(mean_ecd / 1000.0) - 3.288
    return {
        "count": int(n),
        "mean_ecd_um": _r(mean_ecd, 2),
        "median_ecd_um": _r(d50, 2),
        "std_ecd_um": _r(std_ecd, 2),
        "min_ecd_um": _r(float(ecd.min()), 2),
        "max_ecd_um": _r(float(ecd.max()), 2),
        "d10_um": _r(d10, 2),
        "d50_um": _r(d50, 2),
        "d90_um": _r(d90, 2),
        "area_weighted_mean_ecd_um": _r(awm, 2),
        "cv": _r(cvv, 3),
        "mean_circularity": _r(float(circ.mean()), 2),
        "mean_solidity": _r(float(sol.mean()), 2),
        "mean_aspect_ratio": _r(float(asp.mean()), 2),
        "astm_g_equiv": _r(astm, 2),
    }


def grain_histogram(grains: List[Dict[str, Any]], border_excluded: bool) -> Dict[str, Any]:

    selected = [g for g in grains if (not g["border"])] if border_excluded else list(grains)
    vals = np.array([float(g["ecd_um"]) for g in selected], dtype=np.float64)
    if vals.size == 0:
        return {"edges_um": [0.0, 1.0], "counts": [0], "bin_width_um": 1.0}
    hi = float(np.percentile(vals, 99.0))
    hi = round(max(hi, 1.0), 2)
    edges = np.round(np.linspace(0.0, hi, GRAIN_BINS + 1), 4)
    edges[-1] = round(float(max(float(edges[-1]), float(vals.max()))), 4) if vals.max() > hi else edges[-1]

    clipped = np.clip(vals, 0.0, float(edges[-1]))
    counts, _ = np.histogram(clipped, bins=edges)
    bw = round((float(edges[-1]) - float(edges[0])) / GRAIN_BINS, 4)
    return {
        "edges_um": [float(e) for e in edges],
        "counts": [int(c) for c in counts],
        "bin_width_um": bw,
    }


def _width_summary(vals: np.ndarray) -> Dict[str, Any]:
    n = int(vals.size)
    if n == 0:
        return {
            "n": 0, "mean_um": 0.0, "median_um": 0.0, "std_um": 0.0,
            "p10_um": 0.0, "p25_um": 0.0, "p75_um": 0.0, "p90_um": 0.0,
            "iqr_um": 0.0, "cv": 0.0, "trimmed_mean_um": 0.0,
        }
    mean_v = float(vals.mean())
    std_v = float(vals.std(ddof=0))
    p10, p25, p50, p75, p90 = (float(x) for x in np.percentile(vals, [10.0, 25.0, 50.0, 75.0, 90.0]))
    p1, p99 = (float(x) for x in np.percentile(vals, [1.0, 99.0]))
    trimmed = vals[(vals >= p1) & (vals <= p99)]
    tmean = float(trimmed.mean()) if trimmed.size else mean_v
    return {
        "n": n,
        "mean_um": _r(mean_v, 3),
        "median_um": _r(p50, 3),
        "std_um": _r(std_v, 3),
        "p10_um": _r(p10, 3),
        "p25_um": _r(p25, 3),
        "p75_um": _r(p75, 3),
        "p90_um": _r(p90, 3),
        "iqr_um": _r(p75 - p25, 3),
        "cv": _r(std_v / mean_v if mean_v > 0 else 0.0, 3),
        "trimmed_mean_um": _r(tmean, 3),
    }


def _width_histogram(vals: np.ndarray) -> Dict[str, Any]:
    if vals.size == 0:
        return {"edges_um": [0.0, 0.1], "counts": [0], "bin_width_um": 0.1}
    hi = float(np.percentile(vals, 99.0))
    hi = round(max(hi, 0.12), 3)
    edges = np.round(np.linspace(0.0, hi, WIDTH_BINS + 1), 4)
    if vals.max() > hi:
        edges[-1] = round(float(vals.max()), 4)
    clipped = np.clip(vals, 0.0, float(edges[-1]))
    counts, _ = np.histogram(clipped, bins=edges)
    bw = round((float(edges[-1]) - float(edges[0])) / WIDTH_BINS, 4)
    return {
        "edges_um": [float(e) for e in edges],
        "counts": [int(c) for c in counts],
        "bin_width_um": bw,
    }


def analyze_secondary(sec_mask: np.ndarray, scale: float, params: Dict[str, Any]) -> Dict[str, Any]:

    H, W = sec_mask.shape
    min_sec = float(params.get("min_secondary_area_um2", 0.15))
    min_px = max(2, int(round(min_sec / (scale * scale))))
    empty = {
        "component_count": 0,
        "width": _width_summary(np.empty(0, np.float64)),
        "width_hist": {"edges_um": [0.0, 0.1], "counts": [0], "bin_width_um": 0.1},
        "mean_length_um": 0.0,
        "total_skeleton_length_um": 0.0,
        "skeleton_pixels": 0,
        "junction_pixels_excluded": 0,
        "min_component_px": min_px,
    }
    if not sec_mask.any():
        return empty
    n, cc, st, _ = cv.connectedComponentsWithStats(sec_mask.astype(np.uint8), 8)
    if n <= 1:
        return empty
    keep = np.zeros(n, bool)
    keep[1:] = st[1:, cv.CC_STAT_AREA] >= min_px
    comp_count = int(keep.sum())
    if comp_count == 0:
        return empty
    lut = np.zeros(n, np.int32)
    lut[keep] = np.arange(1, comp_count + 1, dtype=np.int32)
    comp_lab = lut[cc]
    clean = comp_lab > 0

    skel = skeletonize(clean)
    dist = cv.distanceTransform(clean.astype(np.uint8), cv.DIST_L2, 5) * float(scale)
    out = dict(empty)
    out["component_count"] = comp_count
    out["min_component_px"] = min_px
    if not skel.any():
        return out

    sk_u8 = skel.astype(np.uint8)
    sp = np.pad(sk_u8, 1)
    n_orth = sp[:-2, 1:-1] + sp[2:, 1:-1] + sp[1:-1, :-2] + sp[1:-1, 2:]
    n_diag = sp[:-2, :-2] + sp[:-2, 2:] + sp[2:, :-2] + sp[2:, 2:]
    n8 = n_orth + n_diag

    w_pix = 0.5 * (n_orth.astype(np.float32) + math.sqrt(2.0) * n_diag.astype(np.float32))
    w_pix *= sk_u8
    total_len = float(w_pix.sum() * float(scale))
    comp_ids = comp_lab[skel]
    per_comp = np.bincount(comp_ids, weights=w_pix[skel], minlength=comp_count + 1)[1:] * float(scale)
    mean_len = float(per_comp.mean()) if per_comp.size else 0.0


    keep_w = skel & (n8 <= 2)
    w_vals = 2.0 * dist[keep_w]
    w_vals = w_vals[np.isfinite(w_vals)]
    w_vals = w_vals[w_vals >= MIN_WIDTH_UM]
    width_stats = _width_summary(w_vals.astype(np.float64))
    width_hist = _width_histogram(w_vals.astype(np.float64))

    out.update({
        "width": width_stats,
        "width_hist": width_hist,
        "mean_length_um": _r(mean_len, 2),
        "total_skeleton_length_um": _r(total_len, 1),
        "skeleton_pixels": int(skel.sum()),
        "junction_pixels_excluded": int((skel & (n8 >= 3)).sum()),
    })
    return out


def tissue_labels(tissue_type: str) -> Tuple[str, str]:

    info = cfg.TISSUE_TYPES.get(tissue_type) or cfg.TISSUE_TYPES["equiaxed_lamellar"]
    return str(info.get("label", "等轴+片层")), str(info.get("secondary_label", "片层α"))


def analyze_labels(
    labels: np.ndarray,
    width: int,
    height: int,
    scale: float,
    params: Dict[str, Any],
    tissue_type: str,
    grain_labels: Optional[np.ndarray] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:


    if labels.shape != (height, width):
        raise ParameterError(f"标签尺寸与图像不一致：{labels.shape} vs {(height, width)}")
    lab = np.asarray(labels)
    n_eq = int((lab == seg.PHASE_EQ).sum())
    n_sec = int((lab == seg.PHASE_SEC).sum())
    n_beta = int((lab == seg.PHASE_BETA).sum())
    total = int(n_eq + n_sec + n_beta)
    if total <= 0:
        raise ParameterError("标签图为空")
    fracs, _ = phase_fractions_from_counts(n_eq, n_sec, n_beta)
    areas = _phase_areas(n_eq, n_sec, n_beta, scale)

    eq_mask = lab == seg.PHASE_EQ
    sec_mask = lab == seg.PHASE_SEC
    if grain_labels is None:
        grain_labels, _gmeta = seg.split_grains(eq_mask, scale, params)
    grain_labels = grain_labels.astype(np.int32, copy=False)

    grains, _ginfo = grain_properties(grain_labels, scale)
    border_excluded = bool(params.get("border_grains_excluded", True))
    border_count = sum(1 for g in grains if g["border"])
    all_count = len(grains)
    valid_count = all_count - border_count
    stats = grain_stats(grains, border_excluded)
    grain_hist = grain_histogram(grains, border_excluded)

    sec = analyze_secondary(sec_mask, scale, params)
    sec_width = sec["width"]
    sec_hist = sec["width_hist"]

    tissue_label, secondary_label = tissue_labels(tissue_type)
    roi_area = _r(width * height * scale * scale, 1)


    selected = [g for g in grains if (not g["border"])] if border_excluded else list(grains)

    analysis = {
        "width": int(width),
        "height": int(height),
        "scale_um_per_px": round(float(scale), 6),
        "field_width_um": round(float(width) * float(scale), 3),
        "roi_area_um2": roi_area,
        "phase_fractions": fracs,
        "phase_areas_um2": areas,
        "equiaxed_alpha": {
            "label": "等轴α",
            "grain_count": int(all_count),
            "border_grain_count": int(border_count),
            "valid_grain_count": int(valid_count),
            "area_um2": areas["equiaxed_alpha"],
            "stats": stats,
            "grains": grains,
        },
        "secondary_alpha": {
            "label": secondary_label,
            "area_um2": areas["secondary_alpha"],
            "component_count": int(sec["component_count"]),
            "width": sec_width,
            "mean_length_um": sec["mean_length_um"],
            "total_skeleton_length_um": sec["total_skeleton_length_um"],
        },
        "beta": {"label": "β相", "area_um2": areas["beta"]},
        "histograms": {
            "grain_ecd": grain_hist,
            "secondary_width": sec_hist,
        },
    }
    extras = {
        "grain_labels": grain_labels,
        "selected_grains": selected,
        "n_eq": n_eq,
        "n_sec": n_sec,
        "n_beta": n_beta,
        "total": total,
        "grain_meta": _ginfo,
        "secondary": sec,
        "tissue_label": tissue_label,
        "secondary_label": secondary_label,
        "roi_area_um2": roi_area,
        "border_grains_excluded": border_excluded,
    }
    return analysis, extras

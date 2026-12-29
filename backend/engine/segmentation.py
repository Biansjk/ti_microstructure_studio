from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

import cv2 as cv
import numpy as np
from skimage.morphology import h_maxima
from skimage.segmentation import watershed

try:
    from .. import config as cfg
except ImportError:
    try:
        from backend import config as cfg
    except ImportError:
        import config as cfg

from . import gmm as gmm_mod


TWO_STAGE_FLOOR = 70.0
SENSITIVITY_OFFSET = 18.0
MIN_BETA_AREA_UM2 = 0.12
SECONDARY_HALO_UM = 1.8
ALPHA_SPLIT_FACTOR = 2
CROSS_SPLIT_FACTOR = 3
GRAIN_SPLIT_FACTOR = 2
MIN_WIDTH_UM = 0.03
K3 = cv.getStructuringElement(cv.MORPH_ELLIPSE, (3, 3))

PHASE_EQ, PHASE_SEC, PHASE_BETA = 0, 1, 2
PHASE_ORDER = ("equiaxed_alpha", "secondary_alpha", "beta")


def _otsu(vals: np.ndarray, lo: float = 0.0, hi: float = 255.0) -> float:

    v = np.asarray(vals).ravel()
    if v.size == 0:
        return float(lo + (hi - lo) * 0.5)
    v8 = np.clip(v, 0.0, 255.0).astype(np.uint8).reshape(-1, 1)
    t, _ = cv.threshold(v8, 0, 255, cv.THRESH_BINARY + cv.THRESH_OTSU)
    return float(t)


def compute_beta_threshold(S: np.ndarray, engine: str, params: Dict[str, Any]) -> Dict[str, Any]:

    sens = float(params.get("beta_sensitivity", 0.0) or 0.0)
    offset = -SENSITIVITY_OFFSET * sens
    if abs(offset) < 1e-9:
        offset = 0.0
    S8 = np.clip(S, 0.0, 255.0).astype(np.uint8)
    t_global = _otsu(S8)
    meta: Dict[str, Any] = {
        "engine": engine,
        "sensitivity": round(sens, 3),
        "sensitivity_offset": round(offset, 2),
        "otsu_global": round(float(t_global), 2),
        "threshold_floor": TWO_STAGE_FLOOR,
        "normalization": "p1_p99" if params.get("intensity_normalize", True) else "none",
    }
    if engine == "otsu":
        base = float(t_global)
        rule = "global_otsu"
    elif engine == "gmm":
        info = gmm_mod.fit_and_threshold(S, sensitivity=sens, offset_per_unit=SENSITIVITY_OFFSET)
        base = float(info["base_threshold"])
        meta.update({k: info[k] for k in ("gmm_means", "gmm_stds", "gmm_weights", "base_threshold")})
        meta["gmm_threshold"] = round(base, 2)
        rule = "gmm_k3"
    else:
        vals = S[S > TWO_STAGE_FLOOR]
        if vals.size >= 100:
            t2 = _otsu(vals)
        else:
            t2 = float(t_global)
        base = float(t2)
        meta["otsu_stage2"] = round(base, 2)
        rule = "two_stage_otsu"
    threshold = float(base + offset)
    meta["base_threshold"] = round(base, 2)
    meta["beta_threshold"] = round(threshold, 2)
    meta["threshold_rule"] = rule
    return {"threshold": threshold, "base_threshold": base, "offset": offset, "meta": meta}


def clean_beta_mask(beta: np.ndarray, scale: float, min_area_um2: float = MIN_BETA_AREA_UM2) -> np.ndarray:

    b = beta.astype(np.uint8)
    if not b.any():
        return np.zeros(beta.shape, bool)
    b = cv.morphologyEx(b, cv.MORPH_OPEN, K3)
    b = cv.morphologyEx(b, cv.MORPH_CLOSE, K3)
    min_px = max(2, int(round(float(min_area_um2) / (scale * scale))))
    n, cc, st, _ = cv.connectedComponentsWithStats(b, 8)
    if n <= 1:
        return np.zeros(beta.shape, bool)
    keep = np.zeros(n, bool)
    keep[1:] = st[1:, cv.CC_STAT_AREA] >= min_px
    return keep[cc]


def beta_from_engine(
    S: np.ndarray,
    engine: str,
    params: Dict[str, Any],
    scale: float,
    *,
    threshold_info: Optional[Dict[str, Any]] = None,
) -> Tuple[np.ndarray, Dict[str, Any]]:

    if threshold_info is None:
        threshold_info = compute_beta_threshold(S, engine, params)
    beta_raw = S > float(threshold_info["threshold"])
    beta = clean_beta_mask(beta_raw, scale)
    meta = dict(threshold_info["meta"])
    meta["min_beta_area_um2"] = MIN_BETA_AREA_UM2
    meta["beta_raw_pct"] = round(float(beta_raw.mean() * 100.0), 2)
    return beta, meta


def alpha_thickness(alpha: np.ndarray, scale: float) -> np.ndarray:

    d = cv.distanceTransform(alpha.astype(np.uint8), cv.DIST_L2, 5)
    return (2.0 * d * float(scale)).astype(np.float32)


def build_alpha_markers(
    alpha: np.ndarray,
    thick: np.ndarray,
    scale: float,
    params: Dict[str, Any],
) -> Tuple[np.ndarray, int, int, Dict[str, Any]]:

    t_eq = float(params.get("equiaxed_min_thickness_um", 2.4))
    t_weak = float(params.get("equiaxed_weak_thickness_um", 0.9))
    min_grain = float(params.get("min_grain_area_um2", 20.0))
    min_sec = float(params.get("min_secondary_area_um2", 0.15))
    px_um2 = scale * scale
    min_grain_px = max(4, int(round(min_grain / px_um2)))
    min_sec_px = max(2, int(round(min_sec / px_um2)))

    strong = (thick >= t_eq) & alpha
    n, cc, st, _ = cv.connectedComponentsWithStats(strong.astype(np.uint8), 8)
    keep = np.zeros(n, bool)
    keep[1:] = st[1:, cv.CC_STAT_AREA] >= min_grain_px


    lut = np.zeros(n, np.int32)
    lut[keep] = np.arange(1, int(keep.sum()) + 1, dtype=np.int32)
    eq_seed = lut[cc]
    j = int(keep.sum())


    d_to_eq = cv.distanceTransform((eq_seed == 0).astype(np.uint8), cv.DIST_L2, 5) * float(scale)
    thin = (thick < t_weak) & alpha & (d_to_eq > SECONDARY_HALO_UM)
    n2, cc2, st2, _ = cv.connectedComponentsWithStats(thin.astype(np.uint8), 8)
    keep2 = np.zeros(n2, bool)
    keep2[1:] = st2[1:, cv.CC_STAT_AREA] >= min_sec_px
    lut2 = np.zeros(n2, np.int32)
    lut2[keep2] = np.arange(1, int(keep2.sum()) + 1, dtype=np.int32)
    lam_seed = lut2[cc2]
    j2 = int(keep2.sum())

    markers = eq_seed.copy()
    m = lam_seed > 0
    markers[m] = j + lam_seed[m]
    meta = {
        "eq_seeds": j,
        "secondary_seeds": j2,
        "min_grain_px": min_grain_px,
        "min_secondary_px": min_sec_px,
        "secondary_halo_um": SECONDARY_HALO_UM,
        "thick_eq_um": t_eq,
        "thick_weak_um": t_weak,
    }
    return markers, j, j2, meta


def split_alpha(
    alpha: np.ndarray,
    thick: np.ndarray,
    markers: np.ndarray,
    n_eq: int,
    n_sec: int,
    factor: int = ALPHA_SPLIT_FACTOR,
) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:

    H, W = alpha.shape
    meta: Dict[str, Any] = {"alpha_split_factor": int(factor), "n_eq_seeds": int(n_eq), "n_sec_seeds": int(n_sec)}
    if n_eq == 0:

        eq = np.zeros((H, W), bool)
        return eq, alpha.copy(), meta
    if factor > 1:
        h2, w2 = max(1, H // factor), max(1, W // factor)
        a_h = cv.resize(alpha.astype(np.uint8), (w2, h2), interpolation=cv.INTER_NEAREST).astype(bool)
        th_h = cv.resize(thick, (w2, h2), interpolation=cv.INTER_AREA)
        mk_h = cv.resize(markers, (w2, h2), interpolation=cv.INTER_NEAREST).astype(np.int32)
        ws_h = watershed(-th_h, markers=mk_h, mask=a_h)
        ws = cv.resize(ws_h.astype(np.int32), (W, H), interpolation=cv.INTER_NEAREST)
    else:
        ws = watershed(-thick, markers=markers.astype(np.int32), mask=alpha)
    eq = np.isin(ws, np.arange(1, n_eq + 1)) & alpha
    sec = alpha & ~eq
    unlabeled = int((alpha & (ws == 0)).sum())
    meta["unlabeled_alpha_px"] = unlabeled
    return eq, sec, meta


def segment(
    S: np.ndarray,
    engine: str,
    params: Dict[str, Any],
    scale: float,
    *,
    split_factor: int = ALPHA_SPLIT_FACTOR,
    threshold_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:

    beta, threshold_meta = beta_from_engine(S, engine, params, scale, threshold_info=threshold_info)
    alpha = ~beta
    thick = alpha_thickness(alpha, scale)
    markers, n_eq, n_sec, marker_meta = build_alpha_markers(alpha, thick, scale, params)
    eq, sec, split_meta = split_alpha(alpha, thick, markers, n_eq, n_sec, factor=split_factor)
    labels = np.zeros(alpha.shape, dtype=np.uint8)
    labels[sec] = PHASE_SEC
    labels[beta] = PHASE_BETA
    meta = dict(threshold_meta)
    meta.update(marker_meta)
    meta.update(split_meta)
    return {
        "engine": engine,
        "beta": beta,
        "alpha": alpha,
        "thick": thick,
        "eq": eq,
        "sec": sec,
        "labels": labels,
        "n_eq": int(n_eq),
        "n_sec": int(n_sec),
        "meta": meta,
    }


def _merge_small_fragments(ws: np.ndarray, min_px: int) -> Tuple[np.ndarray, int, int]:

    H, W = ws.shape
    merged = 0
    kept = 0
    ids, cnt = np.unique(ws[ws > 0], return_counts=True)
    counts = {int(i): int(c) for i, c in zip(ids, cnt)}
    small = sorted([i for i, c in counts.items() if c < min_px], key=lambda i: counts[i])
    for s in small:
        if counts.get(s, 0) == 0 or counts[s] >= min_px:
            continue
        ys, xs = np.nonzero(ws == s)
        if ys.size == 0:
            continue
        y0, y1 = max(0, int(ys.min()) - 2), min(H, int(ys.max()) + 3)
        x0, x1 = max(0, int(xs.min()) - 2), min(W, int(xs.max()) + 3)
        sub = ws[y0:y1, x0:x1]
        m = (sub == s).astype(np.uint8)
        dil = cv.dilate(m, K3)
        ring = dil.astype(bool) & (sub != s) & (sub > 0)
        if ring.any():
            nb, nbc = np.unique(sub[ring], return_counts=True)
            tgt = int(nb[int(np.argmax(nbc))])
            sub[sub == s] = tgt
            counts[tgt] = counts.get(tgt, 0) + counts[s]
            counts[s] = 0
            merged += 1
        else:

            kept += 1
    return ws, merged, kept


def _compact_labels_by_area(ws: np.ndarray) -> np.ndarray:

    ids, cnt = np.unique(ws[ws > 0], return_counts=True)
    if ids.size == 0:
        return np.zeros(ws.shape, np.int32)
    order = np.argsort(-cnt.astype(np.int64), kind="stable")
    lut = np.zeros(int(ws.max()) + 1, np.int32)
    lut[ids[order]] = np.arange(1, ids.size + 1, dtype=np.int32)
    return lut[ws]


def split_grains(
    eq: np.ndarray,
    scale: float,
    params: Dict[str, Any],
    *,
    factor: int = GRAIN_SPLIT_FACTOR,
) -> Tuple[np.ndarray, Dict[str, Any]]:

    H, W = eq.shape
    h_um = float(params.get("grain_split_h_um", 0.9) or 0.9)
    min_area = float(params.get("min_grain_area_um2", 20.0))
    min_px = max(4, int(round(min_area / (scale * scale))))
    meta: Dict[str, Any] = {
        "grain_split_factor": int(factor),
        "grain_split_h_um": round(h_um, 3),
        "min_grain_area_um2": round(min_area, 3),
        "min_grain_px": min_px,
        "grain_seeds": 0,
        "grain_fragments_merged": 0,
        "grain_fragments_isolated": 0,
        "grain_count": 0,
    }
    if not eq.any():
        return np.zeros((H, W), np.int32), meta

    if factor > 1:
        h2, w2 = max(1, H // factor), max(1, W // factor)
        eq_h = cv.resize(eq.astype(np.uint8), (w2, h2), interpolation=cv.INTER_NEAREST).astype(bool)
        if not eq_h.any():
            return np.zeros((H, W), np.int32), meta
        d = cv.distanceTransform(eq_h.astype(np.uint8), cv.DIST_L2, 5) * (float(factor) * float(scale))
    else:
        eq_h = eq
        d = cv.distanceTransform(eq.astype(np.uint8), cv.DIST_L2, 5) * float(scale)

    hm = h_maxima(d.astype(np.float32), max(h_um, 1e-3)).astype(bool) & eq_h
    n_hm, cc_hm, st_hm, _ = cv.connectedComponentsWithStats(hm.astype(np.uint8), 8)
    if n_hm <= 1:

        n_c, cc_c, st_c, _ = cv.connectedComponentsWithStats(eq_h.astype(np.uint8), 8)
        if n_c > 1:
            mk_h = cc_c.astype(np.int32)
        else:
            mk_h = np.zeros_like(cc_c, dtype=np.int32)
            cy, cx = np.unravel_index(int(np.argmax(d)), d.shape)
            mk_h[cy, cx] = 1
        n_seeds = max(1, n_c - 1)
    else:
        mk_h = np.zeros_like(cc_hm, dtype=np.int32)
        mk_h[hm] = cc_hm[hm]
        n_seeds = n_hm - 1
    meta["grain_seeds"] = int(n_seeds)

    ws_h = watershed(-d, markers=mk_h, mask=eq_h)
    if factor > 1:
        ws = cv.resize(ws_h.astype(np.int32), (W, H), interpolation=cv.INTER_NEAREST)
        ws[~eq] = 0
    else:
        ws = ws_h.astype(np.int32)
        ws[~eq] = 0


    unassigned = eq & (ws == 0)
    if unassigned.any() and (ws > 0).any():
        from scipy import ndimage as ndi

        _dist, (iy, ix) = ndi.distance_transform_edt(ws == 0, return_indices=True)
        ws[unassigned] = ws[iy[unassigned], ix[unassigned]]

    ws, merged, kept = _merge_small_fragments(ws, min_px)
    ws = _compact_labels_by_area(ws)
    ids, cnt = np.unique(ws[ws > 0], return_counts=True)
    meta["grain_fragments_merged"] = int(merged)
    meta["grain_fragments_isolated"] = int(kept)
    meta["grain_count"] = int(ids.size)
    meta["grain_pieces_before_merge"] = int(len(np.unique(ws_h[ws_h > 0])))
    return ws, meta


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -40.0, 40.0)))


def confidence_map(
    S: np.ndarray,
    t_beta: float,
    thick: np.ndarray,
    t_eq: float,
    labels: np.ndarray,
) -> np.ndarray:


    margin_beta = np.abs(S.astype(np.float32) - float(t_beta))
    m_beta = _sigmoid((margin_beta - 5.0) / 4.5)
    margin_sub = np.abs(thick.astype(np.float32) - float(t_eq))
    m_sub = _sigmoid((margin_sub - 0.20) / 0.35)
    conf = np.where(labels == PHASE_BETA, m_beta, m_beta * m_sub)
    return np.clip(conf * 255.0, 0.0, 255.0).astype(np.uint8)

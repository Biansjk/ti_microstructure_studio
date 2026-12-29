from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .features import phase_fractions_from_counts, _r

CROSS_ENGINES = ("gmm", "otsu")


def empty_cross_check() -> Dict[str, Any]:

    return {"max_delta_pp": 0.0, "max_delta_engine": None, "engines": {}}


def _beta_dice(a: np.ndarray, b: np.ndarray) -> float:
    inter = int((a & b).sum())
    denom = int(a.sum()) + int(b.sum())
    if denom <= 0:
        return 0.0
    return 2.0 * inter / denom


def build_cross_check(
    main_labels: np.ndarray,
    main_fracs: Dict[str, float],
    engine_labels: Dict[str, np.ndarray],
) -> Dict[str, Any]:

    engines: Dict[str, Dict[str, float]] = {}
    max_delta = 0.0
    max_engine: Optional[str] = None
    main_beta = main_labels == 2
    for key in CROSS_ENGINES:
        lab = engine_labels.get(key)
        if lab is None:
            continue
        lab = np.asarray(lab)
        n_eq = int((lab == 0).sum())
        n_sec = int((lab == 1).sum())
        n_beta = int((lab == 2).sum())
        fracs, _ = phase_fractions_from_counts(n_eq, n_sec, n_beta)
        dice = _beta_dice(main_beta, lab == 2)
        agree = float((lab == main_labels).mean() * 100.0) if lab.shape == main_labels.shape else 0.0
        entry = {
            "beta_pct": fracs["beta"],
            "equiaxed_alpha_pct": fracs["equiaxed_alpha"],
            "secondary_alpha_pct": fracs["secondary_alpha"],
            "beta_dice": round(float(dice), 4),
            "overall_agreement_pct": round(float(agree), 2),
        }
        engines[key] = entry
        for ph, ek in (("equiaxed_alpha", "equiaxed_alpha_pct"), ("secondary_alpha", "secondary_alpha_pct"), ("beta", "beta_pct")):
            d = abs(float(entry[ek]) - float(main_fracs.get(ph, 0.0)))
            if d > max_delta + 1e-9:
                max_delta = d
                max_engine = key
    return {
        "max_delta_pp": round(float(max_delta), 2),
        "max_delta_engine": max_engine,
        "engines": engines,
    }


def build_qc(
    *,
    image_stats: Dict[str, Any],
    method_meta: Dict[str, Any],
    analysis: Dict[str, Any],
    params: Dict[str, Any],
    sample: Dict[str, Any],
    cross_check: Dict[str, Any],
    is_manual: bool = False,
    manual_pct: float = 0.0,
    effective_tissue_type: str = "equiaxed_lamellar",
    tissue_label: str = "等轴+片层",
    secondary_label: str = "片层α",
    extras: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:

    flags: List[Dict[str, str]] = []
    penalty = 0
    review = False
    warn = False

    def add(code: str, level: str, message: str, pen: int = 0, force_review: bool = False) -> None:
        nonlocal penalty, review, warn
        flags.append({"code": code, "level": level, "message": message})
        penalty += int(pen)
        if level == "warn":
            warn = True
            review = True
        if force_review:
            review = True


    dyn = float(image_stats.get("dynamic_range", 0.0))
    sat = float(image_stats.get("saturation_pct", 0.0))
    snr = float(image_stats.get("snr", 0.0))
    if dyn < 80.0:
        add("image_dynamic_range", "warn", f"灰度动态范围偏低（p95-p05={dyn:.0f}），阈值稳定性可能下降。", 15, True)
    elif dyn < 130.0:
        add("image_dynamic_range", "info", f"灰度动态范围中等（p95-p05={dyn:.0f}），建议关注低衬度区域分割。", 4)
    if sat > 8.0:
        add("image_saturation", "warn", f"高光/暗部饱和像素占 {sat:.1f}%（>8%），可能影响阈值与宽度量测。", 12, True)
    elif sat > 3.0:
        add("image_saturation", "info", f"饱和像素占 {sat:.1f}%（3–8%），存在轻微过曝/死黑。", 4)
    if snr < 2.5:
        add("image_snr", "warn", f"图像对比噪声比偏低（SNR={snr:.2f}），分割置信度下降。", 10, True)
    elif snr < 3.5:
        add("image_snr", "info", f"图像对比噪声比中等（SNR={snr:.2f}）。", 3)


    eqs = analysis.get("equiaxed_alpha", {})
    stats = eqs.get("stats", {})
    all_count = int(eqs.get("grain_count", 0))
    border_count = int(eqs.get("border_grain_count", 0))
    valid_count = int(eqs.get("valid_grain_count", 0))
    n_used = int(stats.get("count", 0))
    if all_count == 0:
        add("grain_count", "warn", "未检出等轴α晶粒：等轴晶粒尺寸统计为空，请检查阈值/种子参数或人工修正。", 25, True)
    elif n_used < 8:
        add("grain_count", "warn", f"参与尺寸统计的等轴α晶粒仅 {n_used} 个（<8），尺寸统计代表性不足。", 15, True)
    elif n_used < 12:
        add("grain_count", "info", f"参与尺寸统计的等轴α晶粒 {n_used} 个（<12），尺寸统计为小样本。", 5, True)
    elif n_used < 15:
        add("grain_count", "info", f"参与尺寸统计的等轴α晶粒 {n_used} 个（<15），建议结合更多视场复核。", 3)
    elif n_used > 120:
        add("grain_count", "warn", f"等轴α晶粒数偏多（{n_used} 个），可能存在过分割或视场过小。", 8, True)
    elif n_used > 80:
        add("grain_count", "info", f"等轴α晶粒数偏多（{n_used} 个），可能包含细小碎晶。", 3)


    if all_count > 0:
        br = border_count / float(all_count)
        if br > 0.60:
            add("border_grains", "warn", f"边界晶粒占比 {br * 100:.0f}%（{all_count} 个中 {border_count} 个接触视场边界）；尺寸统计仅基于 {valid_count} 个内部晶粒，代表性受限。", 8, True)
        elif br > 0.45:
            add("border_grains", "info", f"边界晶粒占比 {br * 100:.0f}%（{border_count}/{all_count}）；已按设置剔除边界晶粒后统计。", 3)


    sec = analysis.get("secondary_alpha", {})
    wn = int(sec.get("width", {}).get("n", 0))
    comps = int(sec.get("component_count", 0))
    if comps == 0 or wn == 0:
        add("secondary_sampling", "warn", "未检出二次α（片层/网篮α）宽度样本：请检查 β 阈值/灵敏度或人工修正。", 15, True)
    elif wn < 500 or comps < 10:
        add("secondary_sampling", "warn", f"二次α宽度样本不足（n={wn}，连通域={comps}），宽度统计不稳定。", 12, True)
    elif wn < 3000:
        add("secondary_sampling", "info", f"二次α宽度样本偏少（n={wn}，连通域={comps}）。", 4)


    engines = cross_check.get("engines", {}) if isinstance(cross_check, dict) else {}
    if engines:
        main_beta = float(analysis.get("phase_fractions", {}).get("beta", 0.0))
        main_eq = float(analysis.get("phase_fractions", {}).get("equiaxed_alpha", 0.0))
        main_sec = float(analysis.get("phase_fractions", {}).get("secondary_alpha", 0.0))
        beta_deltas = {k: abs(float(v.get("beta_pct", 0.0)) - main_beta) for k, v in engines.items()}
        max_beta_delta = max(beta_deltas.values()) if beta_deltas else 0.0
        beta_eng = max(beta_deltas, key=lambda k: beta_deltas[k]) if beta_deltas else "-"
        dice_vals = {k: float(v.get("beta_dice", 0.0)) for k, v in engines.items()}
        min_dice_eng = min(dice_vals, key=lambda k: dice_vals[k]) if dice_vals else "-"
        min_dice = dice_vals.get(min_dice_eng, 0.0)
        nonbeta_max = 0.0
        nonbeta_eng = "-"
        nonbeta_phase = ""
        for k, v in engines.items():
            for ph, ek, zh in (("equiaxed_alpha", "equiaxed_alpha_pct", "等轴α"), ("secondary_alpha", "secondary_alpha_pct", "二次α")):
                base = main_eq if ph == "equiaxed_alpha" else main_sec
                d = abs(float(v.get(ek, 0.0)) - base)
                if d > nonbeta_max:
                    nonbeta_max, nonbeta_eng, nonbeta_phase = d, k, zh
        gmm_txt = ""
        if "gmm" in engines:
            gmm_txt = f"GMM β={engines['gmm']['beta_pct']:.1f}%（Dice {engines['gmm']['beta_dice']:.2f}）"
        otsu_txt = ""
        if "otsu" in engines:
            otsu_txt = f"Otsu β={engines['otsu']['beta_pct']:.1f}%（Dice {engines['otsu']['beta_dice']:.2f}）"
        detail = "、".join([t for t in (gmm_txt, otsu_txt) if t])
        if is_manual:
            add(
                "cross_check", "info",
                f"人工修正标签与自动引擎差异（仅供参考，不计入评分）：{detail}；最大相含量差 {float(cross_check.get('max_delta_pp', 0.0)):.1f} pp。",
                0,
            )
        else:
            if max_beta_delta > 12.0:
                add(
                    "cross_check", "warn",
                    f"跨引擎 β 含量分歧较大：主引擎 β={main_beta:.1f}%，{beta_eng} 相差 {max_beta_delta:.1f} pp（>12 pp）；{detail}。建议结合视觉复核或调整 β 灵敏度。",
                    14, True,
                )
            elif max_beta_delta >= 6.0:
                add(
                    "cross_check", "info",
                    f"跨引擎 β 含量存在分歧（6–12 pp）：主引擎 β={main_beta:.1f}%，{beta_eng} 相差 {max_beta_delta:.1f} pp；{detail}。建议结合视觉复核。",
                    5, True,
                )
            else:
                add(
                    "cross_check", "info",
                    f"跨引擎 β 含量一致：Δβ≤{max_beta_delta:.1f} pp（{detail}）。",
                    1,
                )
            if min_dice < 0.65:
                add(
                    "cross_check_dice", "warn",
                    f"β 空间一致性偏低：{min_dice_eng} 的 β Dice={min_dice:.2f}（<0.65），β 边界/细片层判读存在歧义。",
                    10, True,
                )
            elif min_dice < 0.80:
                add(
                    "cross_check_dice", "info",
                    f"β 空间一致性一般：{min_dice_eng} 的 β Dice={min_dice:.2f}（0.65–0.80）。",
                    3,
                )
            if nonbeta_max > 12.0:
                add(
                    "cross_check_phase", "warn",
                    f"等轴α/二次α跨引擎含量分歧：{nonbeta_eng} 的{nonbeta_phase}相差 {nonbeta_max:.1f} pp（>12 pp），α 亚类拆分对阈值较敏感。",
                    8, True,
                )


    stage = str(sample.get("stage") or "")
    stage_key = str(sample.get("stage_key") or "").upper()
    is_t0 = stage_key in ("T0",) or stage in ("初始态", "初始", "0 h", "0h")
    if not is_t0:
        label = stage or stage_key or "非初始态"
        add(
            "stage_non_initial", "info",
            f"非初始态图像（{label}）：加载后可能存在滑移带/表面浮凸与衬度漂移，β 阈值与等轴α/二次α边界建议结合原始图像复核。",
            3, True,
        )


    if not bool(params.get("intensity_normalize", True)):
        add("normalization_off", "info", "未启用百分位强度归一化：跨阶段/跨图像阈值可比性下降，建议开启。", 4, True)
    if is_manual:
        add("manual_edit", "info", f"已应用人工修正：相对自动分割改动 {manual_pct:.2f}% 像素，特征与 QC 均基于修正标签重新计算。", 0)

    score = int(max(0, min(100, round(100 - penalty))))
    if warn:
        status = "warn"
    elif review or score < 80:
        status = "review"
    else:
        status = "ok"


    image: Dict[str, Any] = {
        "p05": _r(image_stats.get("p05", 0.0), 1),
        "p50": _r(image_stats.get("p50", 0.0), 1),
        "p95": _r(image_stats.get("p95", 0.0), 1),
        "dynamic_range": _r(image_stats.get("dynamic_range", 0.0), 1),
        "saturation_pct": _r(image_stats.get("saturation_pct", 0.0), 2),
        "snr": _r(image_stats.get("snr", 0.0), 2),
    }

    meta_keys = (
        "normalization", "norm_percentiles", "norm_lo", "norm_hi", "norm_gain",
        "beta_threshold", "beta_threshold_rule", "threshold_rule", "base_threshold",
        "otsu_global", "otsu_stage2", "gmm_threshold", "gmm_means", "gmm_stds", "gmm_weights",
        "sensitivity", "sensitivity_offset", "threshold_floor", "min_beta_area_um2",
        "beta_raw_pct", "alpha_split_factor", "eq_seeds", "secondary_seeds",
        "secondary_halo_um", "grain_split_factor", "grain_split_h_um", "min_grain_area_um2",
        "min_secondary_area_um2", "equiaxed_min_thickness_um", "equiaxed_weak_thickness_um",
        "grain_fragments_merged", "grain_fragments_isolated", "grain_seeds",
        "grains_before_merge",
    )
    for k in meta_keys:
        if k in method_meta:
            image[k] = method_meta[k]
    image["beta_threshold_rule"] = method_meta.get("threshold_rule") or method_meta.get("beta_threshold_rule") or "two_stage_otsu"
    image.update({
        "engine": method_meta.get("engine", "hybrid"),
        "engine_version": method_meta.get("engine_version", ""),
        "scale_um_per_px": method_meta.get("scale_um_per_px"),
        "scale_basis": "original scale * (orig_width / analysis_width); scale_override/sample scale preferred",
        "analysis_width": analysis.get("width"),
        "analysis_height": analysis.get("height"),
        "crop_bottom_pct": method_meta.get("crop_bottom_pct", 0.0),
        "smooth_sigma_px": method_meta.get("smooth_sigma_px", 1.0),
        "border_grains_excluded": bool(params.get("border_grains_excluded", True)),
        "effective_tissue_type": effective_tissue_type,
        "tissue_label": tissue_label,
        "secondary_label": secondary_label,
        "width_rule": "skeleton (junction-excluded) 2*distanceTransform(secondary mask), >=0.03 um",
        "cross_check_split_factor": 3,
        "circularity_rule": "4*pi*A/P_hull^2; Crofton perimeter of convex hull of hole-filled grain mask",
        "solidity_rule": "grain area / convex hull area",
        "mean_solidity": _r(analysis.get("equiaxed_alpha", {}).get("stats", {}).get("mean_solidity", 0.0), 2),
        "refine_cache_priority": True,
        "skeleton_junction_excluded": True,
        "skeleton_pixels": int((extras or {}).get("secondary", {}).get("skeleton_pixels", 0)),
        "junction_pixels_excluded": int((extras or {}).get("secondary", {}).get("junction_pixels_excluded", 0)),
        "trimmed_width_um": _r(analysis.get("secondary_alpha", {}).get("width", {}).get("trimmed_mean_um", 0.0), 3),
        "qc_rules_version": "1.0",
    })
    image = {k: v for k, v in image.items() if v is not None}

    return {
        "status": status,
        "score": int(score),
        "flags": flags,
        "image": image,
        "cross_check": cross_check if isinstance(cross_check, dict) else empty_cross_check(),
    }

from __future__ import annotations

import math
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
from scipy import stats as scipy_stats

from ..config import (
    CORRELATION_METRICS,
    METRICS,
    METRIC_MAP,
    STAGE_ORDER,
    TISSUE_ORDER,
    TISSUE_TYPES,
)
from .jsonutil import json_safe

__all__ = [
    "compute_stats",
    "extract_metrics",
    "sample_meta",
    "validate_results",
    "cliffs_delta",
    "cliffs_delta_effect",
    "effect_label",
    "METRIC_KEYS",
    "MIN_CORR_N",
]


METRIC_KEYS: List[str] = [m["key"] for m in METRICS]

METRIC_LABELS: Dict[str, str] = {m["key"]: m["label"] for m in METRICS}
METRIC_UNITS: Dict[str, str] = {m["key"]: m.get("unit", "") for m in METRICS}

MIN_CORR_N = 3


_DECIMALS_BY_UNIT = {"%": 2, "µm": 3, "个": 2}
CV_DECIMALS = 4
CORR_DECIMALS = 4
DELTA_DECIMALS = 3
P_SIG_DIGITS = 4


EFFECT_THRESHOLDS: List[Tuple[float, str]] = [
    (0.147, "可忽略"),
    (0.33, "小"),
    (0.474, "中等"),
]
EFFECT_LARGE = "大"
EFFECT_NONE = None

P_NOTE = "探索性（小样本）"
P_NOTE_INSUFFICIENT = "探索性（样本不足，未检验）"

GROUP_A = "equiaxed_lamellar"
GROUP_B = "equiaxed_basketweave"


def _to_float(value: Any) -> Optional[float]:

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


def _round_half_up(value: Optional[float], decimals: int) -> Optional[float]:

    if value is None:
        return None
    v = float(value)
    if not math.isfinite(v):
        return None
    quant = Decimal(1).scaleb(-decimals)
    out = float(Decimal(str(v)).quantize(quant, rounding=ROUND_HALF_UP))
    if out == 0:
        return 0.0
    return out


def _round_p(value: Optional[float], sig_digits: int = P_SIG_DIGITS) -> Optional[float]:

    if value is None:
        return None
    v = float(value)
    if not math.isfinite(v):
        return None
    if v <= 0:
        return 0.0
    if v >= 1:
        return 1.0
    d = Decimal(str(v))
    exp = d.adjusted()
    decimals = (sig_digits - 1) - exp
    out = float(d.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP))
    if out >= 1.0:
        return 1.0
    if out == 0:
        return 0.0
    return out


def metric_decimals(metric: str) -> int:

    unit = METRIC_UNITS.get(metric, "")
    return _DECIMALS_BY_UNIT.get(unit, 2)


def _round_metric(metric: str, value: Optional[float]) -> Optional[float]:
    return _round_half_up(value, metric_decimals(metric))


def _dig(obj: Any, *keys: str) -> Any:
    cur = obj
    for key in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return cur


def sample_meta(result: Any) -> Dict[str, Any]:

    sample = result.get("sample") if isinstance(result, dict) else None
    if not isinstance(sample, dict):
        sample = {}
    tissue_type = sample.get("tissue_type") or "unknown"
    meta_info = TISSUE_TYPES.get(tissue_type) if isinstance(tissue_type, str) else None
    tissue_label = (
        sample.get("tissue_label")
        or (meta_info or {}).get("label")
        or str(tissue_type)
    )
    secondary_label = (
        (meta_info or {}).get("secondary_label")
        or sample.get("secondary_label")
        or "片层/网篮α"
    )
    sample_id = str(sample.get("id") or result.get("analysis_id") or "unknown") if isinstance(result, dict) else "unknown"
    field = sample.get("field") or sample.get("short_name") or sample_id
    stage = sample.get("stage")
    stage = str(stage) if stage not in (None, "") else "未标注"
    stage_key = sample.get("stage_key")
    stage_key = str(stage_key) if stage_key not in (None, "") else ("CUSTOM" if stage not in STAGE_ORDER else "")
    return {
        "id": sample_id,
        "name": str(sample.get("name") or sample.get("short_name") or sample_id),
        "short_name": str(sample.get("short_name") or field),
        "field": str(field),
        "tissue_type": str(tissue_type),
        "tissue_label": str(tissue_label),
        "secondary_label": str(secondary_label),
        "stage": stage,
        "stage_key": stage_key,
        "source": str(sample.get("source") or ""),
    }


def extract_metrics(result: Any) -> Dict[str, Optional[float]]:


    analysis = result.get("analysis") if isinstance(result, dict) else None
    if not isinstance(analysis, dict):
        analysis = {}
    pf = _dig(analysis, "phase_fractions") or {}
    eq = _dig(analysis, "equiaxed_alpha") or {}
    eq_stats = _dig(eq, "stats") or {}
    sec = _dig(analysis, "secondary_alpha") or {}
    width = _dig(sec, "width") or {}

    eq_pct = _to_float(pf.get("equiaxed_alpha"))
    sec_pct = _to_float(pf.get("secondary_alpha"))
    beta_pct = _to_float(pf.get("beta"))
    alpha_total = _to_float(pf.get("alpha_total"))
    if alpha_total is None and eq_pct is not None and sec_pct is not None:
        alpha_total = eq_pct + sec_pct

    mean_ecd = _to_float(eq_stats.get("mean_ecd_um"))
    median_ecd = _to_float(eq_stats.get("median_ecd_um"))
    if median_ecd is None:
        median_ecd = _to_float(eq_stats.get("d50_um"))

    grain_count = _to_float(eq.get("grain_count"))
    if grain_count is None and isinstance(eq.get("grains"), list):
        grain_count = float(len(eq["grains"]))

    return {
        "equiaxed_alpha_pct": eq_pct,
        "equiaxed_mean_ecd_um": mean_ecd,
        "equiaxed_median_ecd_um": median_ecd,
        "grain_count": grain_count,
        "secondary_alpha_pct": sec_pct,
        "secondary_mean_width_um": _to_float(width.get("mean_um")),
        "secondary_median_width_um": _to_float(width.get("median_um")),
        "secondary_mean_length_um": _to_float(sec.get("mean_length_um")),
        "beta_pct": beta_pct,
        "alpha_total_pct": alpha_total,
    }


def _validate_results(results: Any) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:

    valid: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    if results is None:
        return valid, skipped
    if not isinstance(results, (list, tuple)):
        skipped.append({"index": None, "sample_id": None, "reason": "results 不是列表，已忽略"})
        return valid, skipped
    for idx, result in enumerate(results):
        if not isinstance(result, dict):
            skipped.append({"index": idx, "sample_id": None, "reason": "结果不是对象"})
            continue
        sample = result.get("sample")
        if not isinstance(sample, dict) or not sample.get("id"):
            skipped.append({"index": idx, "sample_id": None, "reason": "缺少 sample.id"})
            continue
        if not isinstance(result.get("analysis"), dict):
            skipped.append({"index": idx, "sample_id": str(sample.get("id")), "reason": "缺少 analysis 分析结果"})
            continue
        valid.append(result)
    return valid, skipped


def validate_results(results: Any) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:

    return _validate_results(results)


def _describe(values: Sequence[float], metric: str) -> Dict[str, Optional[float]]:

    vals = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    n = len(vals)
    out: Dict[str, Optional[float]] = {
        "n": n,
        "mean": None,
        "std": None,
        "median": None,
        "q1": None,
        "q3": None,
        "iqr": None,
        "min": None,
        "max": None,
        "cv": None,
    }
    if n == 0:
        return out
    arr = np.asarray(vals, dtype=float)
    mean = float(np.mean(arr))
    std = float(np.std(arr, ddof=1)) if n > 1 else 0.0
    q1, median, q3 = (float(x) for x in np.percentile(arr, [25.0, 50.0, 75.0]))
    iqr = q3 - q1
    cv = (std / mean) if mean != 0 else None
    dec = metric_decimals(metric)
    out.update(
        {
            "mean": _round_half_up(mean, dec),
            "std": _round_half_up(std, dec),
            "median": _round_half_up(median, dec),
            "q1": _round_half_up(q1, dec),
            "q3": _round_half_up(q3, dec),
            "iqr": _round_half_up(iqr, dec),
            "min": _round_half_up(float(np.min(arr)), dec),
            "max": _round_half_up(float(np.max(arr)), dec),
            "cv": _round_half_up(cv, CV_DECIMALS) if cv is not None else None,
        }
    )
    return out


def _describe_compact(values: Sequence[float], metric: str) -> Dict[str, Any]:

    vals = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    n = len(vals)
    if n == 0:
        return {"mean": None, "std": None, "n": 0}
    arr = np.asarray(vals, dtype=float)
    dec = metric_decimals(metric)
    return {
        "mean": _round_half_up(float(np.mean(arr)), dec),
        "std": _round_half_up(float(np.std(arr, ddof=1)) if n > 1 else 0.0, dec),
        "n": n,
    }


def cliffs_delta(a: Sequence[float], b: Sequence[float]) -> Optional[float]:

    xs = [float(v) for v in a if v is not None and math.isfinite(float(v))]
    ys = [float(v) for v in b if v is not None and math.isfinite(float(v))]
    if not xs or not ys:
        return None
    gt = 0
    lt = 0
    for x in xs:
        for y in ys:
            if x > y:
                gt += 1
            elif x < y:
                lt += 1
    return (gt - lt) / float(len(xs) * len(ys))


def effect_label(delta: Optional[float]) -> Optional[str]:

    if delta is None:
        return EFFECT_NONE
    d = abs(float(delta))
    if not math.isfinite(d):
        return EFFECT_NONE
    for threshold, label in EFFECT_THRESHOLDS:
        if d < threshold:
            return label
    return EFFECT_LARGE


cliffs_delta_effect = effect_label


def _mannwhitney_p(a: Sequence[float], b: Sequence[float]) -> Optional[float]:
    if len(a) == 0 or len(b) == 0:
        return None
    try:
        res = scipy_stats.mannwhitneyu(list(a), list(b), alternative="two-sided", method="auto")
        p = float(res.pvalue)
    except Exception:
        return None
    return _round_p(p)


def _welch_p(a: Sequence[float], b: Sequence[float]) -> Optional[float]:
    if len(a) < 2 or len(b) < 2:
        return None
    arr_a = np.asarray(a, dtype=float)
    arr_b = np.asarray(b, dtype=float)

    if float(np.ptp(arr_a)) == 0.0 and float(np.ptp(arr_b)) == 0.0:
        return None
    try:
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            res = scipy_stats.ttest_ind(arr_a, arr_b, equal_var=False)
        p = float(res.pvalue)
    except Exception:
        return None
    return _round_p(p)


def _pearson_r_p(a: np.ndarray, b: np.ndarray) -> Tuple[Optional[float], Optional[float]]:
    try:
        res = scipy_stats.pearsonr(a, b)
        r = float(res.statistic)
        p = float(res.pvalue)
    except Exception:
        return None, None
    if not math.isfinite(r):
        return None, None
    return _round_half_up(r, CORR_DECIMALS), _round_p(p) if math.isfinite(p) else None


def _spearman_r_p(a: np.ndarray, b: np.ndarray) -> Tuple[Optional[float], Optional[float]]:
    try:
        res = scipy_stats.spearmanr(a, b)
        r = float(res.statistic)
        p = float(res.pvalue)
    except Exception:
        return None, None
    if not math.isfinite(r):
        return None, None
    return _round_half_up(r, CORR_DECIMALS), _round_p(p) if math.isfinite(p) else None


def _tissue_order(observed: Iterable[str]) -> List[str]:
    seen = list(dict.fromkeys(observed))
    ordered = [t for t in TISSUE_ORDER if t in seen]
    ordered += [t for t in seen if t not in ordered]
    return ordered


def _stage_order(observed: Iterable[str]) -> List[str]:
    seen = list(dict.fromkeys(observed))
    ordered = [s for s in STAGE_ORDER if s in seen]
    ordered += [s for s in seen if s not in ordered]
    return ordered


def _group_meta(group_by: str, key: str, members: List[Dict[str, Any]]) -> Dict[str, str]:
    if group_by == "tissue_type" and key in TISSUE_TYPES:
        info = TISSUE_TYPES[key]
        return {
            "key": key,
            "label": str(info["label"]),
            "secondary_label": str(info["secondary_label"]),
        }
    tissue_types = {m["meta"]["tissue_type"] for m in members}
    if len(tissue_types) == 1:
        tt = next(iter(tissue_types))
        info = TISSUE_TYPES.get(tt) or {}
        secondary = info.get("secondary_label") or (members[0]["meta"].get("secondary_label") if members else None) or "片层/网篮α"
    else:
        secondary = "片层/网篮α"
    label = key
    if group_by == "tissue_type":
        label = (members[0]["meta"].get("tissue_label") if members else None) or key
    return {"key": key, "label": str(label), "secondary_label": str(secondary)}


def _group_value(meta: Dict[str, Any], group_by: str) -> str:
    if group_by == "tissue_type":
        return str(meta.get("tissue_type") or "unknown")
    if group_by in ("stage", "field", "stage_key", "secondary_label", "source", "name", "short_name"):
        val = meta.get(group_by)
        return str(val) if val not in (None, "") else "未分组"

    return str(meta.get(group_by) if meta.get(group_by) not in (None, "") else "未分组")


def _group_order(group_by: str, keys: Iterable[str]) -> List[str]:
    seen = list(dict.fromkeys(keys))
    if group_by == "tissue_type":
        return _tissue_order(seen)
    if group_by == "stage":
        return _stage_order(seen)
    return seen


def compute_stats(
    results: List[Dict[str, Any]],
    *,
    group_by: str = "tissue_type",
    generated_at: Optional[str] = None,
) -> Dict[str, Any]:


    group_by = str(group_by or "tissue_type")
    if group_by not in ("tissue_type", "stage", "field", "stage_key", "short_name", "name", "source"):
        group_by = "tissue_type"

    valid, skipped = _validate_results(results)


    records: List[Dict[str, Any]] = []
    for result in valid:
        meta = sample_meta(result)
        records.append({"meta": meta, "metrics": extract_metrics(result), "result": result})


    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for rec in records:
        grouped.setdefault(_group_value(rec["meta"], group_by), []).append(rec)

    groups: List[Dict[str, Any]] = []
    for key in _group_order(group_by, grouped.keys()):
        members = grouped[key]
        gmeta = _group_meta(group_by, key, members)
        metrics_out: Dict[str, Dict[str, Optional[float]]] = {}
        for metric in METRIC_KEYS:
            values = [m["metrics"][metric] for m in members if m["metrics"][metric] is not None]
            metrics_out[metric] = _describe(values, metric)
        groups.append(
            {
                "key": gmeta["key"],
                "label": gmeta["label"],
                "secondary_label": gmeta["secondary_label"],
                "n": len(members),
                "sample_ids": [m["meta"]["id"] for m in members],
                "metrics": metrics_out,
            }
        )


    el_records = [r for r in records if r["meta"]["tissue_type"] == GROUP_A]
    eb_records = [r for r in records if r["meta"]["tissue_type"] == GROUP_B]
    group_a_label = str(TISSUE_TYPES[GROUP_A]["label"])
    group_b_label = str(TISSUE_TYPES[GROUP_B]["label"])

    comparisons: List[Dict[str, Any]] = []
    for metric in METRIC_KEYS:
        a_vals = [float(r["metrics"][metric]) for r in el_records if r["metrics"][metric] is not None]
        b_vals = [float(r["metrics"][metric]) for r in eb_records if r["metrics"][metric] is not None]
        n_a, n_b = len(a_vals), len(b_vals)
        mean_a_raw = float(np.mean(a_vals)) if n_a else None
        mean_b_raw = float(np.mean(b_vals)) if n_b else None
        diff_raw = (mean_a_raw - mean_b_raw) if (mean_a_raw is not None and mean_b_raw is not None) else None
        p_mwu = _mannwhitney_p(a_vals, b_vals)
        p_welch = _welch_p(a_vals, b_vals)
        delta_raw = cliffs_delta(a_vals, b_vals)
        delta_rounded = _round_half_up(delta_raw, DELTA_DECIMALS) if delta_raw is not None else None
        effect = effect_label(delta_raw)
        if n_a == 0 or n_b == 0:
            note = P_NOTE_INSUFFICIENT
        else:
            note = P_NOTE
        comparisons.append(
            {
                "metric": metric,
                "label": METRIC_LABELS.get(metric, metric),
                "unit": METRIC_UNITS.get(metric, ""),
                "group_a": GROUP_A,
                "group_b": GROUP_B,
                "group_a_label": group_a_label,
                "group_b_label": group_b_label,
                "n_a": n_a,
                "n_b": n_b,
                "mean_a": _round_metric(metric, mean_a_raw),
                "mean_b": _round_metric(metric, mean_b_raw),
                "diff_a_minus_b": _round_metric(metric, diff_raw),
                "p_mannwhitney": p_mwu,
                "p_welch": p_welch,
                "cliffs_delta": delta_rounded,
                "effect": effect,
                "p_note": note,
            }
        )


    tissue_observed = [r["meta"]["tissue_type"] for r in records]
    global_stage_order = _stage_order([r["meta"]["stage"] for r in records])
    stage_trends: List[Dict[str, Any]] = []
    for tissue in _tissue_order(tissue_observed):
        t_records = [r for r in records if r["meta"]["tissue_type"] == tissue]
        info = TISSUE_TYPES.get(tissue) or {}
        label = str(info.get("label") or (t_records[0]["meta"].get("tissue_label") if t_records else tissue))
        secondary_label = str(
            info.get("secondary_label")
            or (t_records[0]["meta"].get("secondary_label") if t_records else None)
            or "片层/网篮α"
        )
        observed_stages = {r["meta"]["stage"] for r in t_records}
        stages_obs = [s for s in global_stage_order if s in observed_stages]

        stages_out: List[Dict[str, Any]] = []
        for stage in stages_obs:
            s_records = [r for r in t_records if r["meta"]["stage"] == stage]
            metrics_out = {}
            for metric in METRIC_KEYS:
                values = [r["metrics"][metric] for r in s_records if r["metrics"][metric] is not None]
                metrics_out[metric] = _describe_compact(values, metric)
            stages_out.append(
                {
                    "stage": stage,
                    "n": len(s_records),
                    "sample_ids": [r["meta"]["id"] for r in s_records],
                    "metrics": metrics_out,
                }
            )

        paired: List[Dict[str, Any]] = []
        for stage_from, stage_to in zip(stages_obs[:-1], stages_obs[1:]):
            from_records = [r for r in t_records if r["meta"]["stage"] == stage_from]
            to_records = [r for r in t_records if r["meta"]["stage"] == stage_to]
            fields: List[str] = []
            for rec in from_records + to_records:
                f = rec["meta"]["field"] or rec["meta"]["id"]
                if f not in fields:
                    fields.append(f)
            for metric in METRIC_KEYS:
                dec = metric_decimals(metric)
                pairs: List[Dict[str, Any]] = []
                raw_deltas: List[float] = []
                for f in fields:
                    f_vals = [
                        float(r["metrics"][metric])
                        for r in from_records
                        if (r["meta"]["field"] or r["meta"]["id"]) == f and r["metrics"][metric] is not None
                    ]
                    t_vals = [
                        float(r["metrics"][metric])
                        for r in to_records
                        if (r["meta"]["field"] or r["meta"]["id"]) == f and r["metrics"][metric] is not None
                    ]
                    if not f_vals or not t_vals:
                        continue
                    v_from = float(np.mean(f_vals))
                    v_to = float(np.mean(t_vals))
                    delta = v_to - v_from
                    raw_deltas.append(delta)
                    pairs.append({"field": f, "delta": _round_half_up(delta, dec)})
                if not pairs:
                    continue
                paired.append(
                    {
                        "metric": metric,
                        "from": stage_from,
                        "to": stage_to,
                        "n_pairs": len(pairs),
                        "mean_delta": _round_half_up(float(np.mean(raw_deltas)), dec),
                        "pairs": pairs,
                    }
                )

        stage_trends.append(
            {
                "tissue_type": tissue,
                "label": label,
                "secondary_label": secondary_label,
                "stages": stages_out,
                "paired_changes": paired,
            }
        )


    corr_metrics = [m for m in CORRELATION_METRICS if m in METRIC_MAP]
    n_m = len(corr_metrics)
    pearson: List[List[Optional[float]]] = [[None] * n_m for _ in range(n_m)]
    spearman: List[List[Optional[float]]] = [[None] * n_m for _ in range(n_m)]
    p_pearson: List[List[Optional[float]]] = [[None] * n_m for _ in range(n_m)]
    p_spearman: List[List[Optional[float]]] = [[None] * n_m for _ in range(n_m)]

    series: Dict[str, List[Optional[float]]] = {
        key: [r["metrics"][key] for r in records] for key in corr_metrics
    }
    for i in range(n_m):
        for j in range(i, n_m):
            ki, kj = corr_metrics[i], corr_metrics[j]
            xs: List[float] = []
            ys: List[float] = []
            for a, b in zip(series[ki], series[kj]):
                if a is None or b is None:
                    continue
                xs.append(float(a))
                ys.append(float(b))
            if len(xs) < MIN_CORR_N:
                continue
            xa = np.asarray(xs, dtype=float)
            ya = np.asarray(ys, dtype=float)
            if float(np.ptp(xa)) == 0.0 or float(np.ptp(ya)) == 0.0:
                continue
            if i == j:
                rp, pp, rs, ps = 1.0, 0.0, 1.0, 0.0
            else:
                rp, pp = _pearson_r_p(xa, ya)
                rs, ps = _spearman_r_p(xa, ya)
            pearson[i][j] = pearson[j][i] = _round_half_up(rp, CORR_DECIMALS) if rp is not None else None
            spearman[i][j] = spearman[j][i] = _round_half_up(rs, CORR_DECIMALS) if rs is not None else None
            p_pearson[i][j] = p_pearson[j][i] = pp
            p_spearman[i][j] = p_spearman[j][i] = ps

    correlations = {
        "metrics": [{"key": k, "label": METRIC_LABELS.get(k, k)} for k in corr_metrics],
        "pearson": pearson,
        "spearman": spearman,
        "p_spearman": p_spearman,
        "p_pearson": p_pearson,
        "min_n": MIN_CORR_N,
    }


    n_el = len(el_records)
    n_eb = len(eb_records)
    notes: List[str] = [
        f"p 值为探索性：样本量小（EL {n_el} 张、EB {n_eb} 张），仅作描述性参考，不构成确证性统计推断。",
        "组间比较固定为 EL（等轴+片层） vs EB（等轴+网篮）；Mann–Whitney U 与 Welch t 均为双侧检验；Cliff's delta 基于全部两两比较；|δ|<0.147 可忽略、<0.33 小、<0.474 中等、其余为大。",
        "等轴α尺寸为等效圆直径（ECD=2√(A/π)），默认剔除接触视场边界的晶粒；片层/网篮α宽度为骨架处 2×距离变换的局部厚度样本统计；二维截面口径，未做 3D 体视学修正。",
        "缺失指标不静默丢弃：各指标单独记录有效 n；n=1 时标准差与 CV 记为 0；n=0 时统计量为空；相关系数要求成对有效样本 n≥3 且两序列均非常数。",
        "舍入采用四舍五入：百分比 2 位、µm 3 位、计数 2 位、CV 与相关系数 4 位、Cliff's delta 3 位、p 值 4 位有效数字；四分位数采用线性插值。",
        "阶段趋势按组织类型 × 阶段汇总；paired_changes 仅对同一 field 在相邻阶段均有样本的场次配对（配对 delta = 后一阶段 − 前一阶段），样本量小仅作描述。",
    ]
    if skipped:
        notes.append(f"已跳过 {len(skipped)} 条无效结果（详见 skipped_results），未参与统计。")

    stats_obj: Dict[str, Any] = {
        "generated_at": generated_at or datetime.now().isoformat(timespec="seconds"),
        "n_samples": len(records),
        "group_by": group_by,
        "groups": groups,
        "comparisons": comparisons,
        "stage_trends": stage_trends,
        "correlations": correlations,
        "notes": notes,
        "skipped_results": skipped,
    }
    return json_safe(stats_obj)

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

try:
    from .. import config as cfg
except ImportError:
    try:
        from backend import config as cfg
    except ImportError:
        import config as cfg

from . import artifacts as artifacts_mod
from . import features
from . import preprocess
from . import qc as qc_mod
from . import segmentation
from .errors import ParameterError, ProcessingError
from .jsonutil import dumps_safe, json_safe
from .preprocess import ENGINE_VERSION, RULE_SIGNATURE

CACHE_DIRNAME = "cache"
AUTO_PREFIX = "auto_"
REFINE_PREFIX = "refine_"
AUTO_LABELS_FILE = "auto_labels.npy"
RESULT_FILE = "result.json"


def _sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _safe_name(value: Any) -> str:
    s = str(value or "sample")
    out = "".join(ch if (ch.isalnum() or ch in "._-") else "_" for ch in s)
    return out[:80] or "sample"


def _params_hash(params: Dict[str, Any]) -> str:
    payload = json.dumps({"v": ENGINE_VERSION, "rules": RULE_SIGNATURE, "params": params}, sort_keys=True, ensure_ascii=True, default=str)
    return _sha1(payload)[:8]


def _file_fingerprint(path: Path) -> str:
    st = Path(path).stat()
    return f"{st.st_mtime_ns}:{st.st_size}"


def _cache_root(output_dir: Path) -> Path:
    return Path(output_dir) / CACHE_DIRNAME


def _auto_dir(output_dir: Path, sample_id: str, fp: str, params_hash: str) -> Path:
    key = _sha1(f"{sample_id}|{fp}|{params_hash}|base|{ENGINE_VERSION}|{json.dumps(RULE_SIGNATURE, sort_keys=True)}")[:16]
    return _cache_root(output_dir) / _safe_name(sample_id) / f"{AUTO_PREFIX}{key}"


def _refine_dir(output_dir: Path, sample_id: str, fp: str, params_hash: str, label_fp: str) -> Path:
    key = _sha1(f"{sample_id}|{fp}|{params_hash}|refine|{label_fp}|{ENGINE_VERSION}|{json.dumps(RULE_SIGNATURE, sort_keys=True)}")[:16]
    return _cache_root(output_dir) / _safe_name(sample_id) / f"{REFINE_PREFIX}{key}"


def _artifact_url(rel_path: str) -> str:
    return artifacts_mod.artifact_url(rel_path)


def _engine_label(engine: str) -> str:
    for item in cfg.ENGINES:
        if item.get("value") == engine:
            return str(item.get("label", engine))
    return str(engine)


def _effective_tissue_type(sample: Dict[str, Any], params: Dict[str, Any]) -> str:
    tt = params.get("tissue_type_override") or sample.get("tissue_type") or "equiaxed_lamellar"
    if tt not in cfg.TISSUE_TYPES:
        tt = "equiaxed_lamellar"
    return str(tt)


def _auto_analysis_id(sample_id: str, engine: str, params_hash: str) -> str:
    return f"{sample_id}:{engine}:{params_hash}:base"


def _refine_analysis_id(sample_id: str, engine: str, params_hash: str, label_fp: str) -> str:
    return f"{sample_id}:{engine}:{params_hash}:refine-{label_fp[:8]}"


def _read_json(path: Path) -> Optional[Dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = dumps_safe(payload, indent=1)
    Path(path).write_text(text, encoding="utf-8")


def _artifacts_present(cdir: Path, result: Dict[str, Any]) -> bool:
    ap = result.get("artifact_paths")
    if not isinstance(ap, dict):
        return False
    for name in artifacts_mod.ARTIFACT_NAMES:
        fname = artifacts_mod.ARTIFACT_FILENAMES[name]
        if not (cdir / fname).is_file():
            return False
        rel = ap.get(name)
        if not rel or not str(rel).endswith(fname):
            return False
    return True


def _load_cached(cdir: Path, sample: Dict[str, Any], params: Dict[str, Any], t0: float) -> Optional[Dict[str, Any]]:
    rpath = cdir / RESULT_FILE
    if not rpath.is_file():
        return None
    result = _read_json(rpath)
    if not result or not result.get("ok"):
        return None
    if not _artifacts_present(cdir, result):
        return None
    result["sample"] = copy.deepcopy(sample)
    result["params"] = copy.deepcopy(params)
    result["timing"] = {"elapsed_s": round(time.perf_counter() - t0, 3), "cached": True}
    return result


def _find_refine_cache(
    output_dir: Path,
    sample_id: str,
    file_fp: str,
    params_hash: str,
    engine: str,
) -> Optional[Tuple[Path, Dict[str, Any]]]:


    sid_dir = _cache_root(output_dir) / _safe_name(sample_id)
    if not sid_dir.is_dir():
        return None
    expected_prefix = f"{sample_id}:{engine}:{params_hash}:refine-"
    candidates: List[Tuple[int, Path, Dict[str, Any]]] = []
    for child in sid_dir.iterdir():
        if not child.is_dir() or not child.name.startswith(REFINE_PREFIX):
            continue
        rpath = child / RESULT_FILE
        if not rpath.is_file():
            continue
        result = _read_json(rpath)
        if not result or not result.get("ok"):
            continue
        manual = result.get("manual")
        if not isinstance(manual, dict) or manual.get("edited") is not True:
            continue
        aid = str(result.get("analysis_id") or "")
        if not aid.startswith(expected_prefix):
            continue
        ctx = result.get("refine_context")
        if not isinstance(ctx, dict):
            continue
        if ctx.get("file_fingerprint") != file_fp or ctx.get("params_hash") != params_hash:
            continue
        if not _artifacts_present(child, result):
            continue
        try:
            mtime = rpath.stat().st_mtime_ns
        except OSError:
            continue
        candidates.append((mtime, child, result))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    _, cdir, result = candidates[0]
    return cdir, result


def _save_array(path: Path, arr: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        np.save(fh, arr, allow_pickle=False)


def _load_array(path: Path) -> Optional[np.ndarray]:
    try:
        if not path.is_file():
            return None
        with open(path, "rb") as fh:
            return np.load(fh, allow_pickle=False)
    except Exception:
        return None


def _method_meta(
    pp: preprocess.Preprocessed,
    seg_meta: Dict[str, Any],
    grain_meta: Dict[str, Any],
    params: Dict[str, Any],
    engine: str,
) -> Dict[str, Any]:
    mm: Dict[str, Any] = {}
    mm.update(pp.meta)
    mm.update(seg_meta)
    mm.update({
        "grain_split_factor": grain_meta.get("grain_split_factor"),
        "grain_split_h_um": grain_meta.get("grain_split_h_um"),
        "grain_seeds": grain_meta.get("grain_seeds"),
        "grain_fragments_merged": grain_meta.get("grain_fragments_merged"),
        "grain_fragments_isolated": grain_meta.get("grain_fragments_isolated"),
        "grains_before_merge": grain_meta.get("grain_pieces_before_merge"),
        "min_grain_area_um2": params.get("min_grain_area_um2"),
        "min_secondary_area_um2": params.get("min_secondary_area_um2"),
        "equiaxed_min_thickness_um": params.get("equiaxed_min_thickness_um"),
        "equiaxed_weak_thickness_um": params.get("equiaxed_weak_thickness_um"),
        "beta_sensitivity": params.get("beta_sensitivity"),
        "engine": engine,
        "engine_version": ENGINE_VERSION,
    })
    return mm


def _run_cross_check(
    pp: preprocess.Preprocessed,
    params: Dict[str, Any],
    engine: str,
    main_labels: np.ndarray,
    main_fracs: Dict[str, float],
) -> Dict[str, Any]:
    if not bool(params.get("cross_check", True)):
        return qc_mod.empty_cross_check()
    engine_labels: Dict[str, np.ndarray] = {}
    for eng in qc_mod.CROSS_ENGINES:
        seg_e = segmentation.segment(
            pp.S, eng, params, pp.scale_um_per_px,
            split_factor=segmentation.CROSS_SPLIT_FACTOR,
        )
        engine_labels[eng] = seg_e["labels"]
    return qc_mod.build_cross_check(main_labels, main_fracs, engine_labels)


def analyze_sample(
    sample: Dict[str, Any],
    params: Dict[str, Any],
    output_dir: Path,
    *,
    use_cache: bool = True,
) -> Dict[str, Any]:

    t0 = time.perf_counter()
    output_dir = Path(output_dir)
    params = cfg.merge_params(dict(params or {}))
    sample = copy.deepcopy(sample or {})
    sid = str(sample.get("id") or "sample")
    engine = str(params["engine"])
    tissue_eff = _effective_tissue_type(sample, params)

    image_path = preprocess.resolve_image_path(sample)
    fp = _file_fingerprint(image_path)
    ph = _params_hash(params)
    analysis_id = _auto_analysis_id(sid, engine, ph)
    cdir = _auto_dir(output_dir, sid, fp, ph)

    if use_cache:


        found = _find_refine_cache(output_dir, sid, fp, ph, engine)
        if found is not None:
            _rdir, refined = found
            refined["sample"] = sample
            refined["params"] = params
            refined["timing"] = {"elapsed_s": round(time.perf_counter() - t0, 3), "cached": True}
            return json_safe(refined)
        cached = _load_cached(cdir, sample, params, t0)
        if cached is not None:
            return cached

    pp = preprocess.preprocess(sample, params, image_path=image_path)
    seg = segmentation.segment(pp.S, engine, params, pp.scale_um_per_px)
    labels = seg["labels"]
    grain_labels, grain_meta = segmentation.split_grains(labels == segmentation.PHASE_EQ, pp.scale_um_per_px, params)
    analysis, extras = features.analyze_labels(
        labels, pp.width, pp.height, pp.scale_um_per_px, params, tissue_eff, grain_labels=grain_labels
    )
    cross = _run_cross_check(pp, params, engine, labels, analysis["phase_fractions"])
    t_beta = float(seg["meta"]["beta_threshold"])
    confidence = segmentation.confidence_map(
        pp.S, t_beta, seg["thick"], float(params["equiaxed_min_thickness_um"]), labels
    )
    out_art = artifacts_mod.write_artifacts(
        out_dir=cdir,
        output_dir=output_dir,
        rgb=pp.rgb,
        labels=labels,
        grain_labels=grain_labels,
        border_ids=extras["grain_meta"].get("border_ids", ()),
        confidence=confidence,
        gray=pp.gray_raw,
    )
    method_meta = _method_meta(pp, seg["meta"], grain_meta, params, engine)
    qc_block = qc_mod.build_qc(
        image_stats=pp.image_stats,
        method_meta=method_meta,
        analysis=analysis,
        params=params,
        sample=sample,
        cross_check=cross,
        is_manual=False,
        manual_pct=0.0,
        effective_tissue_type=tissue_eff,
        tissue_label=extras["tissue_label"],
        secondary_label=extras["secondary_label"],
        extras=extras,
    )
    analysis["qc"] = qc_block

    elapsed = time.perf_counter() - t0
    result: Dict[str, Any] = {
        "ok": True,
        "analysis_id": analysis_id,
        "sample": sample,
        "params": params,
        "engine": {"key": engine, "label": _engine_label(engine)},
        "timing": {"elapsed_s": round(elapsed, 3), "cached": False},
        "analysis": analysis,
        "artifacts": out_art["urls"],
        "artifact_paths": out_art["paths"],
        "manual": {"edited": False, "edited_pixels_pct": 0.0},
    }
    try:
        _save_array(cdir / AUTO_LABELS_FILE, labels.astype(np.uint8))
    except OSError:
        pass
    _write_json(cdir / RESULT_FILE, result)
    return json_safe(result)


def _resize_labels_nearest(labels: np.ndarray, height: int, width: int) -> np.ndarray:
    if labels.shape == (height, width):
        return labels
    im = Image.fromarray(labels.astype(np.uint8), mode="L")
    im = im.resize((int(width), int(height)), Image.Resampling.NEAREST)
    return np.asarray(im, dtype=np.uint8)


def _get_auto_labels(
    sample: Dict[str, Any],
    params: Dict[str, Any],
    output_dir: Path,
    pp: preprocess.Preprocessed,
    image_path: Path,
    fp: str,
    ph: str,
    engine: str,
) -> np.ndarray:

    adir = _auto_dir(output_dir, str(sample.get("id") or "sample"), fp, ph)
    cached = _load_array(adir / AUTO_LABELS_FILE)
    if cached is not None and cached.shape == (pp.height, pp.width):
        return cached.astype(np.uint8)
    seg_auto = segmentation.segment(pp.S, engine, params, pp.scale_um_per_px)
    labels = seg_auto["labels"].astype(np.uint8)
    try:
        if adir.is_dir() and (adir / RESULT_FILE).is_file():
            _save_array(adir / AUTO_LABELS_FILE, labels)
    except OSError:
        pass
    return labels


def analyze_labels(
    labels: np.ndarray,
    sample: Dict[str, Any],
    params: Dict[str, Any],
    output_dir: Path,
    *,
    source_analysis: Optional[Dict[str, Any]] = None,
    use_cache: bool = True,
) -> Dict[str, Any]:


    t0 = time.perf_counter()
    output_dir = Path(output_dir)
    params = cfg.merge_params(dict(params or {}))
    sample = copy.deepcopy(sample or {})
    sid = str(sample.get("id") or "sample")
    engine = str(params["engine"])
    tissue_eff = _effective_tissue_type(sample, params)

    image_path = preprocess.resolve_image_path(sample)
    fp = _file_fingerprint(image_path)
    ph = _params_hash(params)
    pp = preprocess.preprocess(sample, params, image_path=image_path)

    lab = np.asarray(labels)
    if lab.ndim != 2:
        raise ProcessingError(f"修正标签必须为二维数组，当前形状：{lab.shape}")
    if lab.dtype != np.uint8:
        lab = np.clip(np.rint(lab.astype(np.float32)), 0, 2).astype(np.uint8)
    if lab.shape != (pp.height, pp.width):
        lab = _resize_labels_nearest(lab, pp.height, pp.width)
    if not np.isin(lab, (0, 1, 2)).all():
        raise ProcessingError("修正标签只能包含 0（等轴α）、1（片层/网篮α）、2（β相）")
    lab = np.ascontiguousarray(lab, dtype=np.uint8)

    label_fp = hashlib.sha1(lab.tobytes() + f"|{lab.shape}".encode("ascii")).hexdigest()
    analysis_id = _refine_analysis_id(sid, engine, ph, label_fp)
    cdir = _refine_dir(output_dir, sid, fp, ph, label_fp)

    if use_cache:
        cached = _load_cached(cdir, sample, params, t0)
        if cached is not None:
            return cached


    auto_labels = _get_auto_labels(sample, params, output_dir, pp, image_path, fp, ph, engine)
    if auto_labels.shape != lab.shape:
        auto_labels = _resize_labels_nearest(auto_labels, pp.height, pp.width)
    edited_pct = round(float((lab != auto_labels).mean() * 100.0), 2)


    grain_labels, grain_meta = segmentation.split_grains(lab == segmentation.PHASE_EQ, pp.scale_um_per_px, params)
    analysis, extras = features.analyze_labels(
        lab, pp.width, pp.height, pp.scale_um_per_px, params, tissue_eff, grain_labels=grain_labels
    )

    tinfo = segmentation.compute_beta_threshold(pp.S, engine, params)
    t_beta = float(tinfo["threshold"])
    alpha_conf = lab < segmentation.PHASE_BETA
    thick_conf = segmentation.alpha_thickness(alpha_conf, pp.scale_um_per_px)
    confidence = segmentation.confidence_map(
        pp.S, t_beta, thick_conf, float(params["equiaxed_min_thickness_um"]), lab
    )
    cross = _run_cross_check(pp, params, engine, lab, analysis["phase_fractions"])

    out_art = artifacts_mod.write_artifacts(
        out_dir=cdir,
        output_dir=output_dir,
        rgb=pp.rgb,
        labels=lab,
        grain_labels=grain_labels,
        border_ids=extras["grain_meta"].get("border_ids", ()),
        confidence=confidence,
        gray=pp.gray_raw,
    )
    seg_meta = dict(tinfo["meta"])
    seg_meta["min_beta_area_um2"] = segmentation.MIN_BETA_AREA_UM2
    method_meta = _method_meta(pp, seg_meta, grain_meta, params, engine)
    qc_block = qc_mod.build_qc(
        image_stats=pp.image_stats,
        method_meta=method_meta,
        analysis=analysis,
        params=params,
        sample=sample,
        cross_check=cross,
        is_manual=True,
        manual_pct=edited_pct,
        effective_tissue_type=tissue_eff,
        tissue_label=extras["tissue_label"],
        secondary_label=extras["secondary_label"],
        extras=extras,
    )
    analysis["qc"] = qc_block

    elapsed = time.perf_counter() - t0
    result: Dict[str, Any] = {
        "ok": True,
        "analysis_id": analysis_id,
        "sample": sample,
        "params": params,
        "engine": {"key": engine, "label": _engine_label(engine)},
        "timing": {"elapsed_s": round(elapsed, 3), "cached": False},
        "analysis": analysis,
        "artifacts": out_art["urls"],
        "artifact_paths": out_art["paths"],
        "manual": {"edited": True, "edited_pixels_pct": edited_pct},
        "refine_context": {
            "file_fingerprint": fp,
            "params_hash": ph,
            "engine": engine,
            "label_hash": label_fp[:16],
            "auto_analysis_id": _auto_analysis_id(sid, engine, ph),
        },
    }
    _write_json(cdir / RESULT_FILE, result)
    return json_safe(result)


def clear_refine_cache(sample_id: str, output_dir: Optional[Path] = None) -> int:


    base = Path(output_dir) if output_dir is not None else Path(cfg.OUTPUT_DIR)
    sid_dir = _cache_root(base) / _safe_name(sample_id)
    removed = 0
    if sid_dir.is_dir():
        for child in list(sid_dir.iterdir()):
            if child.is_dir() and child.name.startswith(REFINE_PREFIX):
                shutil.rmtree(child, ignore_errors=True)
                removed += 1
    return removed

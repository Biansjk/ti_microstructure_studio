from __future__ import annotations

import base64
import io
import logging
import math
import shutil
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field

from . import dataset as ds
from .config import (
    APP_NAME,
    APP_NAME_EN,
    APP_VERSION,
    DEFAULT_PARAMS,
    ENGINES,
    EXPORT_DIR,
    FRONTEND_DIR,
    LITERATURE,
    MAX_UPLOAD_MB,
    METRICS,
    OUTPUT_DIR,
    PARAM_LABELS,
    PARAM_LIMITS,
    PHASE_COLORS,
    PHASE_LABELS,
    PHASE_RGB,
    STAGES,
    STATUS_LABELS,
    TISSUE_TYPES,
    UPLOAD_DIR,
    UPLOAD_EXTENSIONS,
    add_custom_tissue_type,
    all_tissue_types,
    builtin_tissue_types,
    custom_tissue_limits,
    custom_tissue_palette,
    custom_tissue_types,
    delete_custom_tissue_type,
    ensure_dirs,
    is_custom_tissue_type,
    merge_params,
)
from .engine.errors import ProcessingError
from .engine.jsonutil import json_safe

logger = logging.getLogger("ti_microstructure_studio")
ensure_dirs()

app = FastAPI(title=APP_NAME, version=APP_VERSION, docs_url="/docs", redoc_url=None)
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


class AnalyzeRequest(BaseModel):
    source: str = "builtin"
    sample_id: str
    params: Dict[str, Any] = Field(default_factory=dict)


class BatchRequest(BaseModel):
    source: str = "builtin"
    sample_ids: Optional[List[str]] = None
    params: Dict[str, Any] = Field(default_factory=dict)


class RefineRequest(BaseModel):
    source: str = "builtin"
    sample_id: str
    params: Dict[str, Any] = Field(default_factory=dict)
    labels_png_base64: str
    analysis_id: Optional[str] = None


class ResetRefineRequest(BaseModel):
    source: str = "builtin"
    sample_id: str
    params: Dict[str, Any] = Field(default_factory=dict)


class ExportRequest(BaseModel):
    source: str = "builtin"
    sample_ids: Optional[List[str]] = None
    params: Dict[str, Any] = Field(default_factory=dict)
    formats: List[str] = Field(default_factory=lambda: ["xlsx", "csv", "figures", "json"])


class TissueTypeCreate(BaseModel):
    label: str
    short: str = ""
    secondary_label: str = ""
    color: str = ""
    description: str = ""
    base_type: str = "custom"


def _norm_source(source: str) -> str:
    return source if source in ("builtin", "uploads") else "builtin"


def _safe_error(exc: Exception) -> str:
    if isinstance(exc, ProcessingError):
        return str(exc)
    return f"{type(exc).__name__}: {exc}"


def _pipeline():
    from .engine import pipeline

    return pipeline


def _statistics():
    from .engine import statistics

    return statistics


def _export():
    from .engine import export

    return export


def _get_sample_or_404(sample_id: str, source: str) -> Dict[str, Any]:
    sample = ds.get_sample(sample_id, source)
    if not sample:
        raise HTTPException(status_code=404, detail=f"未找到样本：{sample_id}")
    return sample


def _resolve_samples(source: str, sample_ids: Optional[List[str]]) -> List[Dict[str, Any]]:
    all_samples = ds.list_samples(source)
    if not sample_ids:
        return all_samples
    by_id = {s["id"]: s for s in all_samples}
    out = []
    for sid in sample_ids:
        if sid in by_id:
            out.append(by_id[sid])
    return out


def _expected_analysis_size(sample: Dict[str, Any], params: Dict[str, Any]) -> tuple[int, int]:
    try:
        w = int(sample.get("width") or 0)
        h = int(sample.get("height") or 0)
    except (TypeError, ValueError):
        w, h = 0, 0
    if w <= 0 or h <= 0:
        return (0, 0)
    crop = float(params.get("crop_bottom_pct") or 0.0)
    if crop <= 0:
        try:
            crop = float(sample.get("crop_bottom_pct") or 0.0)
        except (TypeError, ValueError):
            crop = 0.0
    if crop > 0:
        h = max(1, int(round(h * (1.0 - min(crop, 40.0) / 100.0))))
    max_w = int(params.get("analysis_max_width") or 2400)
    if w > max_w:
        f = max_w / float(w)
        w = max(1, int(round(w * f)))
        h = max(1, int(round(h * f)))
    return (w, h)


def _decode_labels_png(data: str, target_size: tuple[int, int]) -> np.ndarray:

    raw = data.strip()
    if "," in raw and raw.lower().startswith("data:"):
        raw = raw.split(",", 1)[1]
    try:
        blob = base64.b64decode(raw)
        im = Image.open(io.BytesIO(blob))
        im.load()
    except Exception as exc:
        raise ProcessingError(f"修正标签图无法解码：{exc}") from exc
    if im.width < 2 or im.height < 2:
        raise ProcessingError("修正标签图尺寸过小")
    rgba = im.convert("RGBA")
    arr = np.asarray(rgba)


    rgb = arr[..., :3].astype(np.int32)
    palette = np.array([PHASE_RGB["equiaxed_alpha"], PHASE_RGB["secondary_alpha"], PHASE_RGB["beta"]], dtype=np.int32)

    labels = np.empty(rgb.shape[:2], dtype=np.uint8)
    flat = rgb.reshape(-1, 3)
    out = np.empty(flat.shape[0], dtype=np.uint8)
    step = 500_000
    for i in range(0, flat.shape[0], step):
        chunk = flat[i : i + step]
        d = ((chunk[:, None, :] - palette[None, :, :]) ** 2).sum(axis=2)
        out[i : i + step] = d.argmin(axis=1).astype(np.uint8)
    labels = out.reshape(rgb.shape[:2])
    tw, th = target_size
    if tw > 0 and th > 0 and (im.width != tw or im.height != th):
        pil = Image.fromarray(labels, mode="L").resize((tw, th), Image.NEAREST)
        labels = np.asarray(pil, dtype=np.uint8)
    return labels


@app.get("/", include_in_schema=False)
def index():
    idx = FRONTEND_DIR / "index.html"
    if not idx.is_file():
        return JSONResponse({"ok": False, "detail": "前端尚未构建，请访问 /docs 查看 API"}, status_code=503)
    return FileResponse(idx)


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    ico = FRONTEND_DIR / "favicon.svg"
    if ico.is_file():
        return FileResponse(ico)
    raise HTTPException(status_code=404)


@app.get("/api/health")
def api_health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "version": APP_VERSION,
        "app": APP_NAME,
        "sample_dir": str(ds.SAMPLE_DIR),
        "upload_dir": str(UPLOAD_DIR),
        "output_dir": str(OUTPUT_DIR),
        "n_builtin": len(ds.load_manifest("builtin")),
        "n_uploads": len(ds.load_manifest("uploads")),
    }


@app.get("/api/config")
def api_config() -> JSONResponse:
    cfg = {
        "version": APP_VERSION,
        "app_name": APP_NAME,
        "app_name_en": APP_NAME_EN,
        "default_params": DEFAULT_PARAMS,
        "tissue_types": all_tissue_types(),
        "builtin_tissue_types": builtin_tissue_types(),
        "custom_tissue_types": custom_tissue_types(),
        "tissue_type_limits": custom_tissue_limits(),
        "custom_tissue_palette": custom_tissue_palette(),
        "stages": STAGES,
        "engines": ENGINES,
        "phase_colors": PHASE_COLORS,
        "phase_rgb": PHASE_RGB,
        "phase_labels": PHASE_LABELS,
        "metrics": METRICS,
        "metric_labels": {m["key"]: m["label"] for m in METRICS},
        "param_labels": PARAM_LABELS,
        "param_limits": PARAM_LIMITS,
        "status_labels": STATUS_LABELS,
        "literature": LITERATURE,
        "upload_extensions": sorted(UPLOAD_EXTENSIONS),
        "max_upload_mb": MAX_UPLOAD_MB,
        "default_scale_um_per_px": ds.DEFAULT_SCALE_UM_PER_PX,
    }
    return JSONResponse(json_safe(cfg))


def _tissue_types_payload() -> Dict[str, Any]:
    return {
        "ok": True,
        "tissue_types": all_tissue_types(),
        "builtin": builtin_tissue_types(),
        "custom": custom_tissue_types(),
        "limits": custom_tissue_limits(),
        "palette": custom_tissue_palette(),
    }


@app.get("/api/tissue-types")
def api_tissue_types() -> JSONResponse:
    return JSONResponse(json_safe(_tissue_types_payload()))


@app.post("/api/tissue-types")
def api_create_tissue_type(req: TissueTypeCreate) -> JSONResponse:
    try:
        created = add_custom_tissue_type(req.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("create tissue type failed: %s\n%s", exc, traceback.format_exc())
        raise HTTPException(status_code=500, detail=_safe_error(exc)) from exc
    payload = _tissue_types_payload()
    payload["tissue_type"] = created
    payload["message"] = f"已添加自定义组织类型「{created['label']}」"
    return JSONResponse(json_safe(payload))


@app.delete("/api/tissue-types/{tissue_id}")
def api_delete_tissue_type(tissue_id: str) -> JSONResponse:
    tissue_id = str(tissue_id or "").strip()
    if not is_custom_tissue_type(tissue_id):

        if tissue_id in TISSUE_TYPES:
            raise HTTPException(status_code=400, detail="内置组织类型（等轴+片层 / 等轴+网篮）不可删除。")
        raise HTTPException(status_code=404, detail="未找到该自定义组织类型（可能已被删除）。")
    used = [s for s in ds.list_samples("uploads") if s.get("tissue_type") == tissue_id]
    if used:
        names = "、".join(str(s.get("name") or s.get("id")) for s in used[:4])
        more = f" 等 {len(used)} 个" if len(used) > 4 else ""
        raise HTTPException(
            status_code=409,
            detail=f"该组织类型正被 {len(used)} 个上传样本使用（{names}{more}），请先删除这些样本后再删除组织类型。",
        )
    try:
        removed = delete_custom_tissue_type(tissue_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("delete tissue type failed: %s\n%s", exc, traceback.format_exc())
        raise HTTPException(status_code=500, detail=_safe_error(exc)) from exc
    payload = _tissue_types_payload()
    payload["deleted"] = removed
    payload["message"] = f"已删除自定义组织类型「{removed['label']}」"
    return JSONResponse(json_safe(payload))


@app.get("/api/dataset")
def api_dataset(source: str = Query("builtin")) -> JSONResponse:
    source = _norm_source(source)
    try:
        samples = ds.list_samples(source)
    except ProcessingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return JSONResponse(json_safe({
        "source": source,
        "samples": samples,
        "has_uploads": ds.has_uploads(),
        "n_builtin": len(ds.load_manifest("builtin")),
        "n_uploads": len(ds.load_manifest("uploads")),
        "sample_dir": str(ds.SAMPLE_DIR),
        "upload_dir": str(UPLOAD_DIR),
    }))


@app.post("/api/upload")
async def api_upload(
    files: List[UploadFile] = File(...),
    tissue_type: str = Form("equiaxed_lamellar"),
    stage: str = Form("初始态"),
    scale_um_per_px: str = Form(""),
    field_width_um: str = Form(""),
    crop_bottom_pct: str = Form("0"),
    notes: str = Form(""),
) -> JSONResponse:
    uploaded: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    for f in files:
        try:
            raw = await f.read()
            s = ds.add_upload(
                filename=f.filename or "image.tif",
                raw=raw,
                tissue_type=tissue_type,
                stage=stage,
                scale_um_per_px=scale_um_per_px or None,
                field_width_um=field_width_um or None,
                crop_bottom_pct=crop_bottom_pct or 0.0,
                notes=notes,
            )
            uploaded.append(s)
        except ProcessingError as exc:
            errors.append({"filename": f.filename or "image", "message": str(exc)})
        except Exception as exc:
            logger.exception("upload failed")
            errors.append({"filename": f.filename or "image", "message": _safe_error(exc)})
    return JSONResponse(json_safe({"ok": len(uploaded) > 0, "uploaded": uploaded, "errors": errors}))


@app.delete("/api/upload")
def api_delete_upload(id: str = Query(...)) -> JSONResponse:
    removed = ds.delete_upload(id)
    if not removed:
        raise HTTPException(status_code=404, detail="未找到上传样本")
    return JSONResponse({"ok": True, "deleted": id, "n_uploads": len(ds.load_manifest("uploads"))})


@app.post("/api/uploads/clear")
def api_clear_uploads() -> JSONResponse:
    n = ds.clear_uploads()
    return JSONResponse({"ok": True, "cleared": n})


@app.get("/api/media/sample/{sample_id}")
def api_media_sample(sample_id: str, source: str = Query("builtin")):
    source = _norm_source(source)
    sample = ds.get_sample(sample_id, source)
    if not sample:
        raise HTTPException(status_code=404, detail="未找到样本图像")
    try:
        path = ds.sample_image_path(sample)
    except ProcessingError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    ext = path.suffix.lower()
    media = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".tif": "image/tiff", ".tiff": "image/tiff", ".bmp": "image/bmp"}.get(ext, "application/octet-stream")
    return FileResponse(path, media_type=media)


def _safe_under(base: Path, rel: str) -> Path:
    rel = (rel or "").lstrip("/\\")

    target = (base / rel).resolve()
    try:
        target.relative_to(base.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="非法路径") from exc
    return target


@app.get("/api/media/artifact")
def api_media_artifact(path: str = Query(...)):
    target = _safe_under(OUTPUT_DIR, path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="分析产物不存在")
    ext = target.suffix.lower()
    media = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(ext, "application/octet-stream")
    return FileResponse(target, media_type=media, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/download")
def api_download(path: str = Query(...)):
    target = _safe_under(OUTPUT_DIR, path)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="下载文件不存在")
    return FileResponse(target, filename=target.name, media_type="application/octet-stream")


@app.get("/api/exports")
def api_exports(limit: int = Query(8, ge=1, le=30)) -> JSONResponse:
    items: List[Dict[str, Any]] = []
    if EXPORT_DIR.exists():
        dirs = sorted([d for d in EXPORT_DIR.iterdir() if d.is_dir()], key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
        for d in dirs:
            files = []
            for f in sorted(d.rglob("*")):
                if f.is_file():
                    rel = f.resolve().relative_to(OUTPUT_DIR.resolve()).as_posix()
                    files.append({
                        "name": f.name,
                        "kind": f.suffix.lstrip(".").lower(),
                        "size": f.stat().st_size,
                        "url": "/api/download?path=" + quote(rel),
                    })
            items.append({"dir": d.name, "created": datetime.fromtimestamp(d.stat().st_mtime).isoformat(timespec="seconds"), "files": files})
    return JSONResponse(json_safe({"items": items}))


@app.post("/api/analyze")
def api_analyze(req: AnalyzeRequest) -> JSONResponse:
    source = _norm_source(req.source)
    sample = _get_sample_or_404(req.sample_id, source)
    params = merge_params(req.params)
    try:
        result = _pipeline().analyze_sample(sample, params, OUTPUT_DIR)
    except ProcessingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("analyze failed: %s\n%s", exc, traceback.format_exc())
        raise HTTPException(status_code=500, detail=_safe_error(exc)) from exc
    return JSONResponse(json_safe(result))


@app.post("/api/batch")
def api_batch(req: BatchRequest) -> JSONResponse:
    source = _norm_source(req.source)
    params = merge_params(req.params)
    samples = _resolve_samples(source, req.sample_ids)
    if req.sample_ids:
        missing = [sid for sid in req.sample_ids if not any(s["id"] == sid for s in samples)]
        if missing and not samples:
            raise HTTPException(status_code=404, detail="未找到任何指定样本")
    items: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    for sample in samples:
        try:
            result = _pipeline().analyze_sample(sample, params, OUTPUT_DIR)
            items.append(result)
        except ProcessingError as exc:
            errors.append({"sample_id": sample["id"], "message": str(exc)})
        except Exception as exc:
            logger.error("batch analyze failed for %s: %s\n%s", sample.get("id"), exc, traceback.format_exc())
            errors.append({"sample_id": sample["id"], "message": _safe_error(exc)})
    stats: Dict[str, Any] = {}
    if items:
        try:
            stats = _statistics().compute_stats(items)
        except Exception as exc:
            logger.error("statistics failed: %s\n%s", exc, traceback.format_exc())
            errors.append({"sample_id": "__stats__", "message": f"统计计算失败：{_safe_error(exc)}"})
    return JSONResponse(json_safe({
        "ok": len(items) > 0,
        "source": source,
        "items": items,
        "errors": errors,
        "stats": stats,
        "params": params,
        "n_samples": len(samples),
    }))


@app.post("/api/refine")
def api_refine(req: RefineRequest) -> JSONResponse:
    source = _norm_source(req.source)
    sample = _get_sample_or_404(req.sample_id, source)
    params = merge_params(req.params)
    try:
        target = _expected_analysis_size(sample, params)
        labels = _decode_labels_png(req.labels_png_base64, target)
        pipeline = _pipeline()
        fn = pipeline.analyze_labels
        try:
            result = fn(labels=labels, sample=sample, params=params, output_dir=OUTPUT_DIR)
        except TypeError:
            result = fn(labels, sample, params, OUTPUT_DIR)
    except ProcessingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("refine failed: %s\n%s", exc, traceback.format_exc())
        raise HTTPException(status_code=500, detail=_safe_error(exc)) from exc
    return JSONResponse(json_safe(result))


@app.post("/api/reset_refine")
def api_reset_refine(req: ResetRefineRequest) -> JSONResponse:
    source = _norm_source(req.source)
    sample = _get_sample_or_404(req.sample_id, source)
    params = merge_params(req.params)
    try:
        pipeline = _pipeline()
        clear = getattr(pipeline, "clear_refine_cache", None)
        if callable(clear):
            try:
                clear(sample["id"])
            except Exception:
                logger.warning("clear_refine_cache failed", exc_info=True)
        result = pipeline.analyze_sample(sample, params, OUTPUT_DIR, use_cache=True)
    except ProcessingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("reset refine failed: %s\n%s", exc, traceback.format_exc())
        raise HTTPException(status_code=500, detail=_safe_error(exc)) from exc
    return JSONResponse(json_safe(result))


@app.post("/api/export")
def api_export(req: ExportRequest) -> JSONResponse:
    source = _norm_source(req.source)
    params = merge_params(req.params)
    samples = _resolve_samples(source, req.sample_ids)
    if not samples:
        raise HTTPException(status_code=400, detail="没有可导出的样本")
    items: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    for sample in samples:
        try:
            items.append(_pipeline().analyze_sample(sample, params, OUTPUT_DIR))
        except Exception as exc:
            logger.error("export analyze failed for %s: %s", sample.get("id"), exc)
            errors.append({"sample_id": sample["id"], "message": _safe_error(exc)})
    if not items:
        raise HTTPException(status_code=400, detail="样本分析全部失败，无法导出")
    formats = [f for f in (req.formats or []) if f in ("xlsx", "csv", "figures", "json", "dataset")]
    if not formats:
        formats = ["xlsx"]
    try:
        stats = _statistics().compute_stats(items)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = EXPORT_DIR / f"export_{stamp}"
        i = 1
        while out_dir.exists():
            i += 1
            out_dir = EXPORT_DIR / f"export_{stamp}_{i}"
        out_dir.mkdir(parents=True, exist_ok=True)
        exp = _export().export_dataset(items, stats, out_dir, formats, params=params)

        base = OUTPUT_DIR.resolve()
        files_out = []
        for f in exp.get("files", []):
            p = Path(f.get("path", ""))
            try:
                p_res = p.resolve()
                rel = p_res.relative_to(base).as_posix()
            except Exception:
                rel = ""
            if rel and p_res.is_file():
                files_out.append({
                    "name": f.get("name") or p_res.name,
                    "kind": f.get("kind") or p_res.suffix.lstrip(".").lower(),
                    "size": p_res.stat().st_size,
                    "url": "/api/download?path=" + quote(rel),
                })

        return JSONResponse(json_safe({
            "ok": True,
            "dir": str(out_dir),
            "dir_url": "/api/download?path=" + quote(out_dir.resolve().relative_to(base).as_posix()),
            "files": files_out,
            "n_samples": len(items),
            "errors": errors,
            "formats": formats,
        }))
    except ProcessingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("export failed: %s\n%s", exc, traceback.format_exc())
        raise HTTPException(status_code=500, detail=_safe_error(exc)) from exc


@app.exception_handler(ProcessingError)
async def _processing_error_handler(request, exc: ProcessingError):
    return JSONResponse({"detail": str(exc)}, status_code=400)

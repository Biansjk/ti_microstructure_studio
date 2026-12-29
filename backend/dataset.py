from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image

from .config import (
    MAX_UPLOAD_MB,
    SAMPLE_DIR,
    STAGES,
    STAGE_ORDER,
    TISSUE_TYPES,
    TISSUE_ORDER,
    UPLOAD_DIR,
    UPLOAD_EXTENSIONS,
    UPLOAD_IMAGE_DIR,
)
from .engine.errors import ProcessingError

BUILTIN_MANIFEST = SAMPLE_DIR / "manifest.json"
UPLOAD_MANIFEST = UPLOAD_DIR / "manifest.json"
DEFAULT_SCALE_UM_PER_PX = 0.05

_STAGE_KEY = {s["value"]: s["key"] for s in STAGES}


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _read_json(path: Path, default: Any) -> Any:
    try:

        with path.open("r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except (json.JSONDecodeError, OSError) as exc:
        raise ProcessingError(f"元数据文件无法读取：{path.name}（{exc}）") from exc


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2, allow_nan=False)
    tmp.replace(path)


def _stage_key(stage: str) -> str:
    return _STAGE_KEY.get(stage, "CUSTOM")


def _enrich_sample(raw: Dict[str, Any], source: str) -> Dict[str, Any]:

    s = dict(raw)
    s.setdefault("source", source)
    tt = s.get("tissue_type") or "equiaxed_lamellar"
    if tt not in TISSUE_TYPES:
        tt = "equiaxed_lamellar"
    meta = TISSUE_TYPES[tt]
    s["tissue_type"] = tt
    s["tissue_label"] = meta["label"]
    s["secondary_label"] = meta["secondary_label"]
    s["tissue_short"] = meta["short"]
    s["stage"] = str(s.get("stage") or "初始态")
    s["stage_key"] = str(s.get("stage_key") or _stage_key(s["stage"]))
    s["stage_label"] = s["stage"]
    s.setdefault("field", s.get("short_name") or s.get("id", ""))
    s.setdefault("short_name", s["field"])
    s.setdefault("name", s.get("short_name", s["id"]))
    s.setdefault("notes", "")
    s.setdefault("field_width_um", None)
    s.setdefault("scale_um_per_px", DEFAULT_SCALE_UM_PER_PX)
    s.setdefault("crop_bottom_pct", 0.0)
    s.setdefault("scale_unverified", False)
    s.setdefault("acquisition", {})
    if source == "builtin":
        s["image_url"] = f"/api/media/sample/{s['id']}?source=builtin"
    else:
        s["image_url"] = f"/api/media/sample/{s['id']}?source=uploads"
    s["source"] = source
    return s


def _sort_key(s: Dict[str, Any]) -> Tuple[int, int, str]:
    ti = TISSUE_ORDER.index(s["tissue_type"]) if s.get("tissue_type") in TISSUE_ORDER else 9
    stage = s.get("stage", "")
    si = STAGE_ORDER.index(stage) if stage in STAGE_ORDER else 8
    return (ti, si, str(s.get("field", s.get("id", ""))))


def load_manifest(source: str) -> List[Dict[str, Any]]:
    path = BUILTIN_MANIFEST if source == "builtin" else UPLOAD_MANIFEST
    data = _read_json(path, {"samples": []})
    items = data.get("samples", []) if isinstance(data, dict) else []
    out = []
    for item in items:
        try:
            s = _enrich_sample(item, source)
        except Exception:
            continue
        if source == "builtin":
            img = SAMPLE_DIR / str(s.get("filename", ""))
        else:
            img = UPLOAD_IMAGE_DIR / str(s.get("filename", ""))
        if not img.is_file():
            continue
        if not s.get("width") or not s.get("height"):
            try:
                with Image.open(img) as im:
                    s["width"], s["height"] = im.size
            except Exception:
                continue
        out.append(s)
    out.sort(key=_sort_key)
    return out


def list_samples(source: str = "builtin") -> List[Dict[str, Any]]:
    source = source if source in ("builtin", "uploads") else "builtin"
    return load_manifest(source)


def get_sample(sample_id: str, source: str = "builtin") -> Optional[Dict[str, Any]]:
    for s in load_manifest(source):
        if s["id"] == sample_id:
            return s
    return None


def sample_image_path(sample: Dict[str, Any]) -> Path:
    base = SAMPLE_DIR if sample.get("source") == "builtin" else UPLOAD_IMAGE_DIR

    name = Path(str(sample.get("filename", ""))).name
    path = (base / name).resolve()
    try:
        path.relative_to(base.resolve())
    except ValueError as exc:
        raise ProcessingError("非法样本路径") from exc
    if not path.is_file():
        raise ProcessingError(f"样本图像不存在：{name}")
    return path


def _safe_stem(filename: str) -> str:
    stem = Path(filename).stem
    stem = re.sub(r"[^\w\u4e00-\u9fff.-]+", "-", stem, flags=re.UNICODE).strip("-._ ")
    return stem[:60] or "image"


def _probe_image(path: Path) -> Tuple[int, int]:
    try:
        with Image.open(path) as im:
            return int(im.width), int(im.height)
    except Exception as exc:
        raise ProcessingError(f"无法读取图像 {path.name}：{exc}") from exc


def _clean_upload_manifest(data: Dict[str, Any]) -> Dict[str, Any]:
    samples = []
    for s in data.get("samples", []):
        f = UPLOAD_IMAGE_DIR / str(s.get("filename", ""))
        if f.is_file():
            samples.append(s)
    data["samples"] = samples
    return data


def add_upload(
    *,
    filename: str,
    raw: bytes,
    tissue_type: str,
    stage: str,
    scale_um_per_px: Optional[float] = None,
    field_width_um: Optional[float] = None,
    crop_bottom_pct: float = 0.0,
    notes: str = "",
) -> Dict[str, Any]:

    name = Path(filename or "image").name
    ext = Path(name).suffix.lower()
    if ext not in UPLOAD_EXTENSIONS:
        raise ProcessingError(f"不支持的图像格式：{ext or '无扩展名'}（支持 TIF/TIFF/PNG/JPG/BMP）")
    if len(raw) == 0:
        raise ProcessingError("文件为空")
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        raise ProcessingError(f"文件超过 {MAX_UPLOAD_MB} MB 上限")
    if tissue_type not in TISSUE_TYPES:
        raise ProcessingError("组织类型无效：请选择内置组织类型，或先在“组织类型”中新建自定义类型。")
    stage = str(stage or "初始态").strip()[:40] or "初始态"
    notes = str(notes or "").strip()[:400]

    UPLOAD_IMAGE_DIR.mkdir(parents=True, exist_ok=True)


    digest = hashlib.sha256(raw + b"\x00" + name.encode("utf-8", "ignore")).hexdigest()
    uid = "up_" + digest[:10]
    manifest = _clean_upload_manifest(_read_json(UPLOAD_MANIFEST, {"version": 1, "samples": []}))
    existing = {s["id"]: s for s in manifest.get("samples", [])}


    stored_name = f"{uid}_{_safe_stem(name)}{ext}"
    target = UPLOAD_IMAGE_DIR / stored_name

    for old in UPLOAD_IMAGE_DIR.glob(f"{uid}_*"):
        if old.name != stored_name:
            try:
                old.unlink()
            except OSError:
                pass
    target.write_bytes(raw)
    try:
        width, height = _probe_image(target)
    except Exception:


        try:
            target.unlink()
        except OSError:
            pass
        raise

    try:
        scale = float(scale_um_per_px) if scale_um_per_px not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        scale = None
    try:
        fw = float(field_width_um) if field_width_um not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        fw = None
    unverified = False
    if scale is not None and scale > 0:
        if fw is None:
            fw = round(scale * width, 4)
    elif fw is not None and fw > 0:
        scale = fw / width
    else:
        scale = DEFAULT_SCALE_UM_PER_PX
        fw = round(scale * width, 4)
        unverified = True

    try:
        crop = float(crop_bottom_pct or 0.0)
    except (TypeError, ValueError):
        crop = 0.0
    crop = min(40.0, max(0.0, crop))

    sample_id = uid
    field = _safe_stem(name)
    sample = {
        "id": sample_id,
        "name": name,
        "short_name": field,
        "field": field,
        "tissue_type": tissue_type,
        "stage": stage,
        "stage_key": _stage_key(stage),
        "field_width_um": round(fw, 4) if fw else None,
        "scale_um_per_px": round(scale, 8),
        "width": width,
        "height": height,
        "filename": stored_name,
        "original_filename": name,
        "crop_bottom_pct": crop,
        "scale_unverified": unverified,
        "notes": notes,
        "uploaded_at": _now_iso(),
        "acquisition": {"source_file": name, "uploaded": True},
    }
    existing[sample_id] = sample
    manifest["samples"] = list(existing.values())
    manifest["updated_at"] = _now_iso()
    _write_json(UPLOAD_MANIFEST, manifest)
    return _enrich_sample(sample, "uploads")


def delete_upload(sample_id: str) -> bool:
    manifest = _clean_upload_manifest(_read_json(UPLOAD_MANIFEST, {"version": 1, "samples": []}))
    keep, removed = [], False
    for s in manifest.get("samples", []):
        if s.get("id") == sample_id:
            removed = True
            f = UPLOAD_IMAGE_DIR / str(s.get("filename", ""))
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass
        else:
            keep.append(s)
    if removed:
        manifest["samples"] = keep
        manifest["updated_at"] = _now_iso()
        _write_json(UPLOAD_MANIFEST, manifest)
    return removed


def clear_uploads() -> int:
    manifest = _clean_upload_manifest(_read_json(UPLOAD_MANIFEST, {"version": 1, "samples": []}))
    n = len(manifest.get("samples", []))
    if UPLOAD_IMAGE_DIR.exists():
        for f in UPLOAD_IMAGE_DIR.iterdir():
            if f.is_file():
                try:
                    f.unlink()
                except OSError:
                    pass
    _write_json(UPLOAD_MANIFEST, {"version": 1, "samples": [], "updated_at": _now_iso()})
    return n


def has_uploads() -> bool:
    return len(load_manifest("uploads")) > 0


def upload_counts() -> Dict[str, Any]:
    return {"n_uploads": len(load_manifest("uploads")), "n_builtin": len(load_manifest("builtin")), "upload_dir": str(UPLOAD_IMAGE_DIR)}

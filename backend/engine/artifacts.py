from __future__ import annotations

import io
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import quote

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

PHASE_KEYS = ("equiaxed_alpha", "secondary_alpha", "beta")
PHASE_RGB_ORDER = np.array(
    [cfg.PHASE_RGB["equiaxed_alpha"], cfg.PHASE_RGB["secondary_alpha"], cfg.PHASE_RGB["beta"]],
    dtype=np.uint8,
)
ARTIFACT_NAMES = ("original", "overlay", "labels", "grains", "confidence")
ARTIFACT_FILENAMES = {
    "original": "original.jpg",
    "overlay": "overlay.png",
    "labels": "labels.png",
    "grains": "grains.png",
    "confidence": "confidence.png",
}
OVERLAY_ORIGINAL_WEIGHT = 0.42
OVERLAY_PHASE_WEIGHT = 0.58
OVERLAY_SHADES = 85
GRAIN_COLOR_COUNT = 64
GRAIN_BG_LEVELS = 96
GRAIN_BG_DARKEN = 0.42
GRAIN_BORDER_LIGHTEN = 0.45
JPEG_QUALITY = 93
PNG_COMPRESSION = 1


def _hsv_to_rgb(h: float, s: float, v: float) -> Tuple[int, int, int]:
    h = h % 1.0
    i = int(h * 6.0) % 6
    f = h * 6.0 - int(h * 6.0)
    p = v * (1.0 - s)
    q = v * (1.0 - f * s)
    t = v * (1.0 - (1.0 - f) * s)
    r, g, b = [
        (v, t, p), (q, v, p), (p, v, t),
        (p, q, v), (t, p, v), (v, p, q),
    ][i]
    return int(round(r * 255)), int(round(g * 255)), int(round(b * 255))


def grain_palette(n: int = GRAIN_COLOR_COUNT) -> np.ndarray:

    out = np.zeros((n, 3), np.uint8)
    for i in range(n):
        hue = (i * 0.6180339887498949) % 1.0
        out[i] = _hsv_to_rgb(hue, 0.72, 0.96)
    return out


def grain_color_index(grain_id: int, n: int = GRAIN_COLOR_COUNT) -> int:

    return (int(grain_id) - 1) % int(n)


def grain_border_color(color: Sequence[int], lighten: float = GRAIN_BORDER_LIGHTEN) -> Tuple[int, int, int]:

    return tuple(int(round(c * (1.0 - lighten) + 255.0 * lighten)) for c in color)


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(data)


def _bgr_view(image: np.ndarray) -> np.ndarray:

    arr = np.ascontiguousarray(image, dtype=np.uint8)
    if arr.ndim == 3 and arr.shape[2] == 3:
        return cv.cvtColor(arr, cv.COLOR_RGB2BGR)
    if arr.ndim == 3 and arr.shape[2] == 4:
        return cv.cvtColor(arr, cv.COLOR_RGBA2BGRA)
    return arr


def _encode_jpeg(image: np.ndarray, quality: int = JPEG_QUALITY) -> bytes:
    ok, buf = cv.imencode(".jpg", _bgr_view(image), [cv.IMWRITE_JPEG_QUALITY, int(quality)])
    if not ok:
        raise RuntimeError("JPEG 编码失败")
    return buf.tobytes()


def _encode_png(image: np.ndarray, compression: int = PNG_COMPRESSION) -> bytes:
    ok, buf = cv.imencode(".png", _bgr_view(image), [cv.IMWRITE_PNG_COMPRESSION, int(compression)])
    if not ok:
        raise RuntimeError("PNG 编码失败")
    return buf.tobytes()


def _encode_palette_png(index: np.ndarray, palette: np.ndarray) -> bytes:

    im = Image.fromarray(index.astype(np.uint8), mode="P")
    pal = np.zeros((256, 3), np.uint8)
    n = min(256, palette.shape[0])
    pal[:n] = palette[:n]
    im.putpalette(pal.ravel().tolist())
    buf = io.BytesIO()


    im.save(buf, format="PNG", compress_level=6)
    return buf.getvalue()


def render_original(rgb: np.ndarray) -> bytes:

    return _encode_jpeg(np.ascontiguousarray(rgb, dtype=np.uint8), JPEG_QUALITY)


def render_labels(labels: np.ndarray) -> Tuple[bytes, np.ndarray]:

    rgb = PHASE_RGB_ORDER[labels.astype(np.uint8)]
    return _encode_png(rgb, PNG_COMPRESSION), rgb


def render_overlay(rgb: np.ndarray, labels: np.ndarray, gray: Optional[np.ndarray] = None) -> bytes:

    is_gray = bool(
        np.array_equal(rgb[..., 0], rgb[..., 1]) and np.array_equal(rgb[..., 1], rgb[..., 2])
    )
    if is_gray:
        g = rgb[..., 0]
        n_shade = OVERLAY_SHADES
        shade = (g.astype(np.uint16) * n_shade // 256).astype(np.uint8)
        idx = np.clip(labels.astype(np.int32) * n_shade + shade.astype(np.int32), 0, 254).astype(np.uint8)
        palette = np.zeros((256, 3), np.uint8)
        for p in range(3):
            base = PHASE_RGB_ORDER[p].astype(np.float32)
            for k in range(n_shade):
                grey_val = (k + 0.5) / n_shade * 255.0
                col = OVERLAY_PHASE_WEIGHT * base + OVERLAY_ORIGINAL_WEIGHT * grey_val
                palette[p * n_shade + k] = np.clip(np.round(col), 0, 255).astype(np.uint8)
        return _encode_palette_png(idx, palette)

    out = (
        rgb.astype(np.float32) * OVERLAY_ORIGINAL_WEIGHT
        + PHASE_RGB_ORDER[labels.astype(np.uint8)].astype(np.float32) * OVERLAY_PHASE_WEIGHT
    )
    return _encode_png(np.clip(np.round(out), 0, 255).astype(np.uint8), PNG_COMPRESSION)


def render_grains(
    rgb: np.ndarray,
    grain_labels: np.ndarray,
    border_ids: Iterable[int] = (),
    gray: Optional[np.ndarray] = None,
) -> bytes:

    H, W = grain_labels.shape
    if gray is None:
        if np.array_equal(rgb[..., 0], rgb[..., 1]) and np.array_equal(rgb[..., 1], rgb[..., 2]):
            gray = rgb[..., 0]
        else:
            gray = cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)
    n_bg = GRAIN_BG_LEVELS
    n_col = GRAIN_COLOR_COUNT
    base = n_bg
    colors = grain_palette(n_col)
    palette = np.zeros((256, 3), np.uint8)

    for k in range(n_bg):
        val = GRAIN_BG_DARKEN * (k + 0.5) / n_bg * 255.0
        palette[k] = np.clip(np.round(val), 0, 255).astype(np.uint8)
    for c in range(n_col):
        palette[base + 2 * c] = colors[c]
        palette[base + 2 * c + 1] = np.array(grain_border_color(colors[c]), np.uint8)
    lvl = (gray.astype(np.uint16) * n_bg // 256).astype(np.uint8)
    idx = lvl.copy()
    mask = grain_labels > 0
    if mask.any():
        gids = grain_labels[mask].astype(np.int64)
        cidx = (gids - 1) % n_col
        bset = set(int(b) for b in border_ids)
        if bset:
            border_mask = np.isin(gids, np.fromiter(bset, dtype=np.int64))
        else:
            border_mask = np.zeros(gids.shape, bool)
        idx[mask] = (base + 2 * cidx + border_mask.astype(np.int64)).astype(np.uint8)
    return _encode_palette_png(idx, palette)


def render_confidence(conf: np.ndarray) -> bytes:

    c = np.clip(conf, 0, 255).astype(np.uint8)
    return _encode_png(c, PNG_COMPRESSION)


def artifact_url(rel_path: str) -> str:

    return "/api/media/artifact?path=" + quote(str(rel_path).replace("\\", "/"), safe="/")


def write_artifacts(
    *,
    out_dir: Path,
    output_dir: Path,
    rgb: np.ndarray,
    labels: np.ndarray,
    grain_labels: np.ndarray,
    border_ids: Iterable[int],
    confidence: np.ndarray,
    gray: Optional[np.ndarray] = None,
) -> Dict[str, Any]:

    out_dir = Path(out_dir)
    output_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    data: Dict[str, bytes] = {}
    data["original"] = render_original(rgb)
    data["overlay"] = render_overlay(rgb, labels, gray)
    labels_png, _labels_rgb = render_labels(labels)
    data["labels"] = labels_png
    data["grains"] = render_grains(rgb, grain_labels, border_ids, gray)
    data["confidence"] = render_confidence(confidence)
    paths: Dict[str, str] = {}
    urls: Dict[str, str] = {}
    sizes: Dict[str, int] = {}
    for name in ARTIFACT_NAMES:
        fname = ARTIFACT_FILENAMES[name]
        target = out_dir / fname
        _write_bytes(target, data[name])
        try:
            rel = target.resolve().relative_to(output_dir.resolve()).as_posix()
        except ValueError:
            rel = f"{out_dir.name}/{fname}"
        paths[name] = rel
        urls[name] = artifact_url(rel)
        sizes[name] = len(data[name])
    return {"paths": paths, "urls": urls, "sizes": sizes}

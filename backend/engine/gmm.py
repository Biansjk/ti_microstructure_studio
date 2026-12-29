from __future__ import annotations

from typing import Any, Dict, Tuple

import numpy as np


GMM_K = 3
GMM_ITERS = 80
GMM_HIST_BINS = 1024
GMM_SEED = 0


def fit_gmm_1d(
    x: np.ndarray,
    k: int = GMM_K,
    iters: int = GMM_ITERS,
    seed: int = GMM_SEED,
    max_samples: int = 200_000,
    bins: int = GMM_HIST_BINS,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:

    x = np.asarray(x, dtype=np.float64).ravel()
    if x.size == 0:
        raise ValueError("GMM 拟合需要非空像素数组")
    counts, edges = np.histogram(x, bins=int(bins), range=(0.0, 256.0))
    centers = 0.5 * (edges[:-1] + edges[1:])
    nz = counts > 0
    xb = centers[nz].astype(np.float64)
    cb = counts[nz].astype(np.float64)
    total = float(cb.sum())
    if xb.size < k:

        mu0 = float((xb * cb).sum() / max(total, 1.0))
        sd0 = float(np.sqrt(max(((xb - mu0) ** 2 * cb).sum() / max(total, 1.0), 0.0))) + 1.0
        return np.full(k, mu0), np.full(k, sd0), np.full(k, 1.0 / k)
    cdf = np.cumsum(cb) / total
    mu = np.interp(np.linspace(15.0, 85.0, k) / 100.0, cdf, xb).astype(np.float64)
    mean = float((xb * cb).sum() / total)
    var = float(((xb - mean) ** 2 * cb).sum() / total)
    sd = np.full(k, float(np.sqrt(max(var, 0.0))) / 3.0 + 2.0, dtype=np.float64)
    w = np.full(k, 1.0 / k, dtype=np.float64)
    for _ in range(int(iters)):
        logp = -0.5 * ((xb[:, None] - mu[None, :]) / sd[None, :]) ** 2 - np.log(sd[None, :]) + np.log(w[None, :] + 1e-12)
        logp -= logp.max(axis=1, keepdims=True)
        p = np.exp(logp)
        p /= p.sum(axis=1, keepdims=True)
        nk = (p * cb[:, None]).sum(axis=0) + 1e-9
        mu = (p * cb[:, None] * xb[:, None]).sum(axis=0) / nk
        sd = np.sqrt((p * cb[:, None] * (xb[:, None] - mu[None, :]) ** 2).sum(axis=0) / nk) + 1e-3
        w = nk / total
    order = np.argsort(mu)
    return mu[order], sd[order], w[order]


def _posterior_at(grid: np.ndarray, mu: np.ndarray, sd: np.ndarray, w: np.ndarray) -> np.ndarray:

    logp = -0.5 * ((grid[:, None] - mu[None, :]) / sd[None, :]) ** 2 - np.log(sd[None, :]) + np.log(w[None, :] + 1e-12)
    logp -= logp.max(axis=1, keepdims=True)
    p = np.exp(logp)
    p /= p.sum(axis=1, keepdims=True)
    return p


def gmm_beta_threshold(mu: np.ndarray, sd: np.ndarray, w: np.ndarray, k: int = GMM_K) -> float:

    if mu.size < 2:
        return 255.0
    beta_idx = int(np.argmax(mu))
    grid = np.arange(0.0, 256.001, 0.25)
    p = _posterior_at(grid, mu, sd, w)
    p_beta = p[:, beta_idx]

    below = np.where(p_beta < 0.5)[0]
    if below.size == 0:
        return 0.0
    last_below = int(below[-1])
    if last_below >= grid.size - 1:
        return 255.0
    return float(0.5 * (grid[last_below] + grid[last_below + 1]))


def gmm_beta_mask(S: np.ndarray, threshold: float) -> np.ndarray:

    return S > float(threshold)


def fit_and_threshold(S: np.ndarray, sensitivity: float = 0.0, offset_per_unit: float = 18.0) -> Dict[str, Any]:

    mu, sd, w = fit_gmm_1d(S)
    base_t = gmm_beta_threshold(mu, sd, w)
    t = float(base_t - offset_per_unit * float(sensitivity))
    return {
        "threshold": t,
        "base_threshold": float(base_t),
        "gmm_means": [round(float(v), 2) for v in mu],
        "gmm_stds": [round(float(v), 2) for v in sd],
        "gmm_weights": [round(float(v), 4) for v in w],
        "sensitivity_offset": round(-offset_per_unit * float(sensitivity), 2),
        "rule": "gmm_k3",
    }

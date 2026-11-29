"""Concave trail-formation penalty and its MM majorizer (plan §2, §4.1).

Batch objective for a frozen wave bank:

    (1/B) sum_b J_ops(tau_b) + lam * sum_c ((G rho)(c) + eps)^alpha,  0 < alpha < 1

with ``rho = mean_b drho_b``. The tangent of the concave penalty at the accepted
occupancy ``rho_k`` gives per-cell weights

    w_k = G^T [ lam * alpha * (G rho_k + eps)^(alpha - 1) ]

which decouple the waves: each solves ``J_ops(tau_b) + <w_k, drho_b>``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import gaussian_filter

Array = NDArray[np.float64]


@dataclass(frozen=True)
class PenaltyParams:
    lam: float
    alpha: float
    eps: float

    def __post_init__(self) -> None:
        if not 0.0 < self.alpha < 1.0:
            raise ValueError("alpha must be in (0, 1) for a concave penalty")
        if self.eps <= 0.0:
            raise ValueError("eps must be > 0")
        if self.lam < 0.0:
            raise ValueError("lam must be >= 0")


@dataclass(frozen=True)
class GaussianSmoother:
    """Horizontal Gaussian blur per altitude band, on ``(nz, ny, nx)`` arrays.

    Zero padding (``mode="constant"``) with a symmetric kernel makes the operator
    self-adjoint, so ``adjoint`` is the same filter and ``G^T`` in the MM weights
    is exact.
    """

    sigma_cells: float

    def __call__(self, rho: Array) -> Array:
        if self.sigma_cells <= 0:
            return rho
        s = self.sigma_cells
        return gaussian_filter(rho, sigma=(0.0, s, s), mode="constant")

    def adjoint(self, v: Array) -> Array:
        return self(v)


def penalty_value(rho: Array, p: PenaltyParams, G: GaussianSmoother | None = None) -> float:
    """``lam * sum_c ((G rho)(c) + eps)^alpha``."""
    g = G(rho) if G is not None else rho
    return float(p.lam * np.sum((g + p.eps) ** p.alpha))


def mm_weights(rho: Array, p: PenaltyParams, G: GaussianSmoother | None = None) -> Array:
    """Touching-majorizer cell weights at occupancy ``rho``."""
    g = G(rho) if G is not None else rho
    grad = p.lam * p.alpha * (g + p.eps) ** (p.alpha - 1.0)
    return G.adjoint(grad) if G is not None else grad


def surrogate_cost(j_ops: float, w: Array, drho: Array) -> float:
    """Per-wave decoupled cost ``J_ops + <w, drho>``."""
    return float(j_ops + np.vdot(w, drho))


def mm_accept(
    feasible: bool, j_new: float, drho_new: Array, j_inc: float, drho_inc: Array, w: Array
) -> bool:
    """Fixed-objective MM acceptance (§4.1 Stage 2 step 4).

    Accept a candidate only if it is feasible and does not raise the touching
    surrogate relative to the incumbent; this keeps the true objective
    non-increasing even with an approximate inner solver.
    """
    return feasible and surrogate_cost(j_new, w, drho_new) <= surrogate_cost(j_inc, w, drho_inc)


def ema_update(rho: Array, rho_new: Array, eta: float) -> Array:
    """Damped footprint update for the exploration stage only (§4.1 Stage 1 step 4)."""
    if not 0.0 < eta <= 1.0:
        raise ValueError("eta must be in (0, 1]")
    return (1.0 - eta) * rho + eta * rho_new

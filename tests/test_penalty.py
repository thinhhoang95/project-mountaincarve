from __future__ import annotations

import numpy as np
import pytest

from mountaincarve.penalty import (
    GaussianSmoother,
    PenaltyParams,
    ema_update,
    mm_accept,
    mm_weights,
    penalty_value,
)

P = PenaltyParams(lam=2.0, alpha=0.6, eps=0.05)


@pytest.fixture
def rng() -> np.random.Generator:
    return np.random.default_rng(0)


def test_params_reject_nonconcave() -> None:
    with pytest.raises(ValueError):
        PenaltyParams(lam=1.0, alpha=1.0, eps=0.1)


def test_empty_cells_are_expensive_corridors_cheap() -> None:
    w = mm_weights(np.array([[[0.0, 5.0]]]), P)
    assert w[0, 0, 0] == pytest.approx(P.lam * P.alpha * P.eps ** (P.alpha - 1))
    # ratio = ((5 + eps) / eps) ** (1 - alpha) = 101 ** 0.4 ~ 6.3
    assert w[0, 0, 0] / w[0, 0, 1] == pytest.approx(((5.0 + P.eps) / P.eps) ** (1 - P.alpha))


@pytest.mark.parametrize("sigma", [0.0, 1.5])
def test_weights_are_gradient(rng: np.random.Generator, sigma: float) -> None:
    G = GaussianSmoother(sigma)
    rho = rng.uniform(0, 2, size=(2, 6, 7))
    d = rng.normal(size=rho.shape)
    h = 1e-6
    fd = (penalty_value(rho + h * d, P, G) - penalty_value(rho - h * d, P, G)) / (2 * h)
    assert np.vdot(mm_weights(rho, P, G), d) == pytest.approx(fd, rel=1e-5)


def test_smoother_adjoint(rng: np.random.Generator) -> None:
    G = GaussianSmoother(1.2)
    x, y = rng.normal(size=(2, 3, 8, 9))
    assert np.vdot(G(x), y) == pytest.approx(np.vdot(x, G.adjoint(y)))


def test_smoother_keeps_altitude_bands_separate() -> None:
    rho = np.zeros((3, 9, 9))
    rho[1, 4, 4] = 1.0
    out = GaussianSmoother(1.0)(rho)
    assert out[0].sum() == 0 and out[2].sum() == 0


def test_tangent_majorizes(rng: np.random.Generator) -> None:
    G = GaussianSmoother(1.0)
    rho_k = rng.uniform(0, 2, size=(2, 5, 5))
    w = mm_weights(rho_k, P, G)
    for _ in range(20):
        rho = rng.uniform(0, 2, size=rho_k.shape)
        bound = penalty_value(rho_k, P, G) + np.vdot(w, rho - rho_k)
        assert penalty_value(rho, P, G) <= bound + 1e-9


def test_mm_accept() -> None:
    w = np.array([1.0, 0.1])
    on_trunk, off_trunk = np.array([0.0, 3.0]), np.array([3.0, 0.0])
    assert mm_accept(True, 10.0, on_trunk, 10.0, off_trunk, w)
    assert not mm_accept(False, 0.0, on_trunk, 10.0, off_trunk, w)
    assert not mm_accept(True, 10.0, off_trunk, 10.0, on_trunk, w)


def test_ema() -> None:
    assert ema_update(np.array([0.0]), np.array([1.0]), 0.4)[0] == pytest.approx(0.4)
    with pytest.raises(ValueError):
        ema_update(np.array([0.0]), np.array([1.0]), 0.0)

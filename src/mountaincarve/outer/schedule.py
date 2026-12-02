"""Homotopy / annealing schedule and Phase 1 configuration (plan §4.1, §5)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AnnealStep:
    """Parameters for one Stage-1 annealed exploration iteration."""

    iteration: int
    stage: str  # "explore_A" or "explore_B"
    lam: float
    alpha: float
    eps: float
    sigma_nm: float
    eta: float
    batch_size: int
    structural_cost_scale: float = 0.0
    trust_fraction: float = 1.0


@dataclass(frozen=True)
class Phase1Config:
    """Configuration for the two-stage Phase 1 outer loop (plan §4.1, §5)."""

    # Stage 1: Annealed exploration (heuristic continuation)
    explore_iters: int = 14
    stage_a_frac: float = 0.25  # first ~25% of explore iters have lam ~ 0
    sigma_start_nm: float = 4.0
    sigma_end_nm: float = 0.5
    alpha_start: float = 0.85
    eps_start: float = 0.5
    ema_eta: float = 0.4
    min_batch_size: int = 6

    # Stage 2: Fixed-objective MM final stage (guaranteed monotone descent)
    mm_iters: int = 8
    lam_final: float = 15.0
    alpha_final: float = 0.50
    eps_final: float = 0.05
    mm_sigma_nm: float = 0.0  # 0.0 => G = I (unsmoothed raw occupancy)
    mm_rho_tol: float = 0.02  # stop when ||rho_k+1 - rho_k||_1 / ||rho_k||_1 < 2%
    mm_obj_tol: float = 1e-3

    # Motif archive
    motif_max_per_bucket: int = 8
    motif_decay: float = 0.8  # per-outer-iteration decay of motif use weight
    motif_max_stale_iters: int = 8
    motif_structural_only: bool = True  # exclude tactical Vector/Arc from MotifArchive

    # Per-wave archive of complete feasible solutions for exact-objective coordinate pass
    wave_archive_size: int = 12

    # Pre-MM retry of unsolved waves (zero toll, then widened search at zero toll)
    retry_beam_factor: float = 2.0
    retry_cand_factor: float = 1.5
    retry_topk_factor: float = 1.5


def build_explore_schedule(cfg: Phase1Config, n_waves: int) -> list[AnnealStep]:
    """Generate the Stage-A + Stage-B continuation schedule (plan §5 Trick 3)."""
    if cfg.explore_iters <= 0:
        return []
    n_a = max(1, int(round(cfg.explore_iters * cfg.stage_a_frac)))
    n_b = max(1, cfg.explore_iters - n_a)
    steps: list[AnnealStep] = []

    for i in range(cfg.explore_iters):
        if i < n_a:
            steps.append(
                AnnealStep(
                    iteration=i,
                    stage="explore_A",
                    lam=0.0,
                    alpha=cfg.alpha_start,
                    eps=cfg.eps_start,
                    sigma_nm=cfg.sigma_start_nm,
                    eta=cfg.ema_eta,
                    batch_size=n_waves if i == 0 else min(n_waves, max(1, cfg.min_batch_size)),
                )
            )
        else:
            frac = (i - n_a + 1) / n_b  # in (0, 1]
            lam = cfg.lam_final * frac
            alpha = cfg.alpha_start + frac * (cfg.alpha_final - cfg.alpha_start)
            eps = cfg.eps_start + frac * (cfg.eps_final - cfg.eps_start)
            sigma = cfg.sigma_start_nm + frac * (cfg.sigma_end_nm - cfg.sigma_start_nm)
            b_sz = min(
                n_waves,
                max(
                    cfg.min_batch_size,
                    int(round(cfg.min_batch_size + frac * (n_waves - cfg.min_batch_size))),
                ),
            )
            steps.append(
                AnnealStep(
                    iteration=i,
                    stage="explore_B",
                    lam=lam,
                    alpha=alpha,
                    eps=eps,
                    sigma_nm=sigma,
                    eta=cfg.ema_eta,
                    batch_size=b_sz,
                    structural_cost_scale=frac,
                    trust_fraction=1.0-frac,
                )
            )
    return steps

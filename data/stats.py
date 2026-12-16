#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run-level statistics for the v4 simulation and the experiments.

WHY THIS FILE EXISTS
    The v4 paper treated every refresh cycle as an independent Bernoulli
    trial and quoted cycle-level Wilson intervals (external review of v8, item 6).  Cycles
    from one one-hour run share the channel history, the crash schedule and
    the RNG stream, so the independent unit is the *run* (a cluster), not the
    cycle.  For a zero cell the difference is not cosmetic: 0/29,000 cycles
    with a cycle-level Wilson limit of 0.013% becomes 0/1,000 runs with an
    exact one-sided 95% upper bound of 0.30% on the probability that a
    one-hour run contains any erasure -- a factor of about 23.

    Every function here is pure standard library, deterministic given a seed,
    and covered by ``python data/stats.py --self-test``.

ESTIMANDS AND FORMULAS
    Let R independent runs (clusters) be indexed i = 1..R, with e_i events
    (e.g. erased cycles, or a 0/1 "any erasure") and m_i trials in run i
    (e.g. cycles in the run, or 1 for a per-run indicator).

    * Cluster (ratio) estimator: r = sum(e_i) / sum(m_i), which is the
      per-cycle erasure rate when e_i = erased cycles and m_i = cycles.
    * Cluster-robust standard error of r (linearised ratio estimator):
          SE_cluster(r)^2 = R/(R-1) * sum_i (e_i - r m_i)^2 / (sum_i m_i)^2.
    * Naive binomial SE (cycles treated as independent):
          SE_naive(r)^2 = r (1-r) / sum_i m_i.
    * Design effect: DEFF = SE_cluster^2 / SE_naive^2.  DEFF = 1 under
      independent cycles; DEFF > 1 under positive within-run correlation.
      With e_i = 0 for every run both variances are 0 and DEFF is undefined
      (returned as None).
    * Approximate intra-cluster correlation for equal cluster sizes m:
          ICC = (DEFF - 1) / (m - 1);  DEFF = 1 + (m - 1) ICC.
    * Cluster bootstrap: resample the R runs with replacement B times
      (default B = 2000), recompute r or the mean of the resampled clusters,
      and take the percentile interval (linear interpolation, type 7) at
      2.5% and 97.5%.  The seed is fixed so the interval is deterministic.
      NOTE: when every cluster is zero the bootstrap distribution is the
      point mass at 0 and the percentile interval is [0, 0].  That is not an
      upper confidence bound; use the exact one-sided bound for zero cells.
    * Run-level "any event" proportion: q_hat = (# runs with e_i > 0) / R,
      with Wilson and Clopper-Pearson intervals on the R runs.  This is the
      honest headline for a cell with rare events.
    * Zero-cell bound: if 0 of R runs contain an event, the exact one-sided
      95% Clopper-Pearson upper bound on q = P(run contains event) is
           q_upper = 1 - (1 - conf)^(1/R)   (conf = 0.95 -> 1 - 0.05^(1/R)),
      and the two-sided 95% bound is 1 - 0.025^(1/R).  For R = 1000:
      one-sided 0.299%, two-sided 0.368%.
    * Wilson score interval (two-sided, or one-sided upper):
          centre = (p + z^2/(2n)) / (1 + z^2/n),
          half   = z sqrt(p(1-p)/n + z^2/(4n^2)) / (1 + z^2/n),
      with z = Phi^{-1}(1 - alpha/2) two-sided, z = Phi^{-1}(1 - alpha)
      one-sided.  For k = 0 the two-sided upper limit is z^2 / (n + z^2).
    * Clopper-Pearson exact interval: lower = BetaInv(alpha/2; k, n-k+1)
      (0 if k = 0), upper = BetaInv(1-alpha/2; k+1, n-k) (1 if k = n); the
      one-sided upper bound is BetaInv(conf; k+1, n-k).  The regularised
      incomplete beta function is evaluated by a continued fraction and
      inverted by bisection (no SciPy dependency).

    Comparisons that the generators must be able to print:
      * naive cycle-level Wilson 95% upper limit for 0 events in N cycles
        (two-sided): z^2 / (N + z^2);
      * run-level exact one-sided 95% upper bound for 0 events in R runs:
        1 - 0.05^(1/R);
      * their ratio (how much the cycle-level independence assumption
        understates the run-level bound).
    Both are exposed by ``cluster_audit``.

USAGE
    python data/stats.py --self-test          # deterministic test suite
    python data/stats.py --demo               # print the worked examples
    from stats import cluster_audit, cluster_bootstrap_ratio, ...
"""

import argparse
import math
import random
import statistics
import sys

__all__ = [
    "DEFAULT_SEED", "DEFAULT_NBOOT", "normal_ppf",
    "wilson_interval", "wilson_upper", "wilson_lower",
    "clopper_pearson_interval", "clopper_pearson_upper",
    "clopper_pearson_lower", "zero_event_upper",
    "cluster_robust_se_ratio", "cluster_design_effect",
    "icc_from_deff", "cluster_bootstrap_ratio", "cluster_bootstrap_mean",
    "cluster_bootstrap_proportion", "percentile_ci", "percentile", "describe",
    "any_event_summary", "cluster_audit",
]

DEFAULT_SEED = 20261213
DEFAULT_NBOOT = 2000
DEFAULT_CONF = 0.95


# --------------------------------------------------------------------------
# Normal quantile (stdlib)
# --------------------------------------------------------------------------
def normal_ppf(q):
    """Standard normal quantile Phi^{-1}(q) for 0 < q < 1."""
    if not 0.0 < q < 1.0:
        raise ValueError("q must be in (0, 1)")
    return statistics.NormalDist().inv_cdf(q)


# --------------------------------------------------------------------------
# Wilson score interval
# --------------------------------------------------------------------------
def wilson_interval(k, n, conf=DEFAULT_CONF):
    """Two-sided Wilson score interval for k successes in n trials."""
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= k <= n:
        raise ValueError("k must be in [0, n]")
    z = normal_ppf(1.0 - (1.0 - conf) / 2.0)
    p = k / n
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def wilson_upper(k, n, conf=DEFAULT_CONF):
    """One-sided upper Wilson score limit for k successes in n trials."""
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= k <= n:
        raise ValueError("k must be in [0, n]")
    z = normal_ppf(conf)
    p = k / n
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return min(1.0, centre + half)


def wilson_lower(k, n, conf=DEFAULT_CONF):
    """One-sided lower Wilson score limit for k successes in n trials."""
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= k <= n:
        raise ValueError("k must be in [0, n]")
    z = normal_ppf(conf)
    p = k / n
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return max(0.0, centre - half)


# --------------------------------------------------------------------------
# Clopper-Pearson exact interval (incomplete beta)
# --------------------------------------------------------------------------
def _betacf(a, b, x):
    """Continued fraction for the regularised incomplete beta function."""
    maxit = 400
    eps = 3.0e-14
    fpmin = 1.0e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, maxit + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def _betainc(a, b, x):
    """Regularised incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = (math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
             + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(lbeta) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbeta) * _betacf(b, a, 1.0 - x) / b


def _beta_ppf(q, a, b):
    """Inverse of the regularised incomplete beta function (bisection).

    Deterministic, dependency-free, absolute x tolerance ~1e-15.  Special
    cases a = 1 and b = 1 are solved in closed form so zero-event bounds are
    exact: I_x(1, n) = 1 - (1-x)^n.
    """
    if q <= 0.0:
        return 0.0
    if q >= 1.0:
        return 1.0
    if a == 1.0:
        return 1.0 - (1.0 - q) ** (1.0 / b)
    if b == 1.0:
        return q ** (1.0 / a)
    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if _betainc(a, b, mid) < q:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-15:
            break
    return 0.5 * (lo + hi)


def clopper_pearson_interval(k, n, conf=DEFAULT_CONF):
    """Two-sided exact (Clopper-Pearson) interval for k successes in n trials."""
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= k <= n:
        raise ValueError("k must be in [0, n]")
    alpha = 1.0 - conf
    lo = 0.0 if k == 0 else _beta_ppf(alpha / 2.0, k, n - k + 1)
    hi = 1.0 if k == n else _beta_ppf(1.0 - alpha / 2.0, k + 1, n - k)
    return lo, hi


def clopper_pearson_upper(k, n, conf=DEFAULT_CONF):
    """One-sided exact upper limit for k successes in n trials."""
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= k <= n:
        raise ValueError("k must be in [0, n]")
    if k == n:
        return 1.0
    return _beta_ppf(conf, k + 1, n - k)


def clopper_pearson_lower(k, n, conf=DEFAULT_CONF):
    """One-sided exact lower limit for k successes in n trials."""
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= k <= n:
        raise ValueError("k must be in [0, n]")
    if k == 0:
        return 0.0
    return _beta_ppf(1.0 - conf, k, n - k + 1)


def zero_event_upper(n, conf=DEFAULT_CONF):
    """Exact one-sided upper bound on a proportion with 0 events in n trials.

    1 - (1 - conf)^(1/n); with conf = 0.95 this is 1 - 0.05^(1/n).
    For 0/1000 runs: 0.002991 (0.299%).
    """
    if n <= 0:
        raise ValueError("n must be positive")
    return 1.0 - (1.0 - conf) ** (1.0 / n)


# --------------------------------------------------------------------------
# Cluster-level summaries
# --------------------------------------------------------------------------
def _check_clusters(events, sizes):
    if len(events) != len(sizes):
        raise ValueError("events and sizes must have the same length")
    if not events:
        raise ValueError("need at least one cluster")
    if any(e < 0 for e in events):
        raise ValueError("events must be non-negative")
    if any(m <= 0 for m in sizes):
        raise ValueError("cluster sizes must be positive")


def cluster_robust_se_ratio(events, sizes):
    """Linearised cluster-robust SE of r = sum(e_i) / sum(m_i).

    SE^2 = R/(R-1) * sum_i (e_i - r m_i)^2 / (sum_i m_i)^2.
    With R = 1 the factor is undefined and the SE is returned as 0.0 (a
    single cluster contains no between-cluster information).
    """
    _check_clusters(events, sizes)
    R = len(events)
    if R < 2:
        return 0.0
    total = float(sum(sizes))
    r = float(sum(events)) / total
    ss = sum((e - r * m) ** 2 for e, m in zip(events, sizes))
    return math.sqrt((R / (R - 1.0)) * ss) / total


def cluster_design_effect(events, sizes):
    """DEFF = Var_cluster(r) / Var_naive(r) for a ratio estimator.

    Returns None when the naive variance is zero (all events zero or all
    trials events), because DEFF is then undefined.  A DEFF near 1 means the
    cycle-level independence assumption happens to be harmless for that cell;
    DEFF > 1 means it understates the run-level uncertainty.
    """
    _check_clusters(events, sizes)
    R = len(events)
    total = float(sum(sizes))
    k = float(sum(events))
    r = k / total
    var_bin = r * (1.0 - r) / total
    if var_bin <= 0.0 or R < 2:
        return None
    se = cluster_robust_se_ratio(events, sizes)
    return (se * se) / var_bin


def icc_from_deff(deff, mean_cluster_size):
    """Approximate intra-cluster correlation: ICC = (DEFF - 1)/(m - 1)."""
    if deff is None or mean_cluster_size <= 1:
        return None
    return (deff - 1.0) / (mean_cluster_size - 1.0)


def _percentile(sorted_values, q):
    """Linear-interpolation percentile (type 7) of a sorted list."""
    if not sorted_values:
        raise ValueError("empty sample")
    if q <= 0.0:
        return sorted_values[0]
    if q >= 1.0:
        return sorted_values[-1]
    pos = q * (len(sorted_values) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_values[lo]
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def percentile_ci(values, conf=DEFAULT_CONF):
    """Percentile interval of a sample (not a bootstrap; for raw replicates)."""
    if not values:
        raise ValueError("empty sample")
    v = sorted(values)
    alpha = 1.0 - conf
    return _percentile(v, alpha / 2.0), _percentile(v, 1.0 - alpha / 2.0)


def percentile(values, q):
    """Type-7 (linear interpolation) percentile of a sample; q in [0, 1].

    Public wrapper so the table/figure generators use one documented
    convention for p95/median instead of an ad-hoc order statistic.
    """
    if not values:
        raise ValueError("empty sample")
    return _percentile(sorted(float(v) for v in values), q)


def describe(values, qs=(0.95,)):
    """Descriptive summary: n, mean, median, requested quantiles, min, max."""
    vals = [float(v) for v in values]
    if not vals:
        return {"n": 0, "mean": None, "median": None, "min": None,
                "max": None, "quantiles": {}}
    out = {
        "n": len(vals),
        "mean": math.fsum(vals) / len(vals),
        "median": percentile(vals, 0.5),
        "min": min(vals),
        "max": max(vals),
        "quantiles": {q: percentile(vals, q) for q in qs},
    }
    return out


def _bootstrap_indices(R, nboot, seed):
    rng = random.Random(seed)
    for _ in range(nboot):
        yield [rng.randrange(R) for _ in range(R)]


def cluster_bootstrap_ratio(events, sizes, nboot=DEFAULT_NBOOT,
                            seed=DEFAULT_SEED, conf=DEFAULT_CONF):
    """Cluster bootstrap percentile CI for the ratio sum(e_i)/sum(m_i).

    Resamples runs with replacement (B = nboot), recomputes the ratio, and
    returns a dict with the point estimate and the percentile interval.  All
    clusters zero -> interval [0.0, 0.0]; use ``zero_event_upper`` for a
    zero-cell upper bound instead of this interval.
    """
    _check_clusters(events, sizes)
    R = len(events)
    total = float(sum(sizes))
    est = float(sum(events)) / total
    boot = []
    for idx in _bootstrap_indices(R, nboot, seed):
        k = 0.0
        n = 0.0
        for j in idx:
            k += events[j]
            n += sizes[j]
        boot.append(k / n if n > 0 else 0.0)
    boot.sort()
    alpha = 1.0 - conf
    return {
        "estimate": est,
        "lo": _percentile(boot, alpha / 2.0),
        "hi": _percentile(boot, 1.0 - alpha / 2.0),
        "conf": conf,
        "nboot": nboot,
        "seed": seed,
        "n_clusters": R,
        "n_total": total,
        "n_events": int(sum(events)),
    }


def cluster_bootstrap_mean(values, nboot=DEFAULT_NBOOT, seed=DEFAULT_SEED,
                           conf=DEFAULT_CONF):
    """Cluster bootstrap percentile CI for the mean of per-run values.

    Each element of ``values`` is one independent run's statistic (e.g. hours
    of downtime per 24 h, or a per-run window mean); runs are resampled with
    replacement and the mean over the resampled runs is reported.
    """
    if not values:
        raise ValueError("need at least one value")
    R = len(values)
    vals = [float(v) for v in values]
    est = math.fsum(vals) / R
    boot = []
    for idx in _bootstrap_indices(R, nboot, seed):
        boot.append(math.fsum(vals[j] for j in idx) / R)
    boot.sort()
    alpha = 1.0 - conf
    return {
        "estimate": est,
        "lo": _percentile(boot, alpha / 2.0),
        "hi": _percentile(boot, 1.0 - alpha / 2.0),
        "conf": conf,
        "nboot": nboot,
        "seed": seed,
        "n_clusters": R,
    }


def cluster_bootstrap_proportion(indicators, nboot=DEFAULT_NBOOT,
                                 seed=DEFAULT_SEED, conf=DEFAULT_CONF):
    """Cluster bootstrap for a 0/1 per-run proportion (mean of indicators)."""
    return cluster_bootstrap_mean(indicators, nboot=nboot, seed=seed,
                                  conf=conf)


def any_event_summary(events, sizes=None, conf=DEFAULT_CONF):
    """Run-level proportion of clusters containing at least one event.

    Reports k/R, Wilson and Clopper-Pearson intervals on the R independent
    runs, the two-sided CP interval, and -- when k = 0 -- the exact one-sided
    upper bound 1 - (1-conf)^(1/R).  Also reports the naive cycle-level
    two-sided Wilson upper limit for 0 events if a cycle denominator is given,
    so the reader can see how much the independence assumption shrinks it
    (row-level rate is not the same estimand; see module docstring).
    """
    if not events:
        raise ValueError("need at least one cluster")
    R = len(events)
    hit = [1 if e > 0 else 0 for e in events]
    k = sum(hit)
    wlo, whi = wilson_interval(k, R, conf)
    clo, chi = clopper_pearson_interval(k, R, conf)
    out = {
        "n_clusters": R,
        "k_runs": k,
        "rate": k / R,
        "wilson_lo": wlo,
        "wilson_hi": whi,
        "cp_lo": clo,
        "cp_hi": chi,
        "cp_upper_one_sided": clopper_pearson_upper(k, R, conf),
        "zero_event_upper_one_sided": (zero_event_upper(R, conf)
                                       if k == 0 else None),
        "zero_event_upper_two_sided": None,
    }
    if k == 0:
        # two-sided exact CP upper for 0 events = 1 - (alpha/2)^(1/R)
        alpha = 1.0 - conf
        out["zero_event_upper_two_sided"] = 1.0 - (alpha / 2.0) ** (1.0 / R)
    if sizes is not None:
        total = int(sum(sizes))
        if total > 0:
            out["n_total"] = total
            out["naive_wilson_upper_zero_two_sided"] = (
                wilson_interval(0, total, conf)[1] if k == 0 else None)
            out["naive_wilson_upper_zero_one_sided"] = (
                wilson_upper(0, total, conf) if k == 0 else None)
            if k == 0 and out["naive_wilson_upper_zero_two_sided"] > 0:
                out["zero_upper_ratio_naive_to_run"] = (
                    out["zero_event_upper_one_sided"]
                    / out["naive_wilson_upper_zero_two_sided"])
    return out


def cluster_audit(events, sizes, nboot=DEFAULT_NBOOT, seed=DEFAULT_SEED,
                  conf=DEFAULT_CONF):
    """One-call audit of a (cluster, event, size) cell.

    Returns:
      * ratio estimate and cluster bootstrap percentile interval;
      * naive two-sided Wilson interval (cycles independent) for contrast;
      * cluster-robust SE, naive SE, DEFF and approximate ICC;
      * run-level 'any event' summary (Wilson/CP/exact zero bound);
      * for zero cells, the naive cycle-level Wilson upper limit and the
        factor by which it understates the run-level exact bound.

    DEFF = None when the cell has no events: the variance is zero under both
    models, so the design effect is not estimable from that cell.  The
    zero-cell contrast is instead reported as a ratio of upper limits.
    """
    _check_clusters(events, sizes)
    R = len(events)
    total = int(sum(sizes))
    k = int(sum(events))
    ratio = cluster_bootstrap_ratio(events, sizes, nboot=nboot, seed=seed,
                                    conf=conf)
    se_cl = cluster_robust_se_ratio(events, sizes)
    p = k / total
    se_naive = math.sqrt(p * (1.0 - p) / total) if total > 0 else 0.0
    deff = cluster_design_effect(events, sizes)
    mean_m = total / R
    any_ev = any_event_summary(events, sizes, conf=conf)
    out = {
        "n_clusters": R,
        "n_total": total,
        "n_events": k,
        "rate": p,
        "se_cluster": se_cl,
        "se_naive": se_naive,
        "deff": deff,
        "icc_approx": icc_from_deff(deff, mean_m),
        "mean_cluster_size": mean_m,
        "ratio_bootstrap": ratio,
        "any_event": any_ev,
    }
    if total > 0 and 0 <= k <= total:
        out["naive_wilson"] = wilson_interval(k, total, conf)
    if k == 0:
        out["zero_upper_ratio_naive_to_run"] = (
            zero_event_upper(R, conf) / wilson_interval(0, total, conf)[1])
    return out


# --------------------------------------------------------------------------
# Self-test
# --------------------------------------------------------------------------
def _approx(a, b, tol=1e-9, what=""):
    if abs(a - b) > tol:
        raise AssertionError("%s: %r != %r (tol %g)" % (what, a, b, tol))


def self_test():
    """Deterministic checks of every formula and of the bootstrap plumbing."""
    checks = []

    def ok(name, fn):
        fn()
        checks.append(name)

    # -- normal quantile
    ok("normal_ppf", lambda: (
        _approx(normal_ppf(0.975), 1.959963984540054, 1e-9, "z_0.975"),
        _approx(normal_ppf(0.95), 1.6448536269514722, 1e-9, "z_0.95")))

    # -- Wilson: zero cell closed form, k = n symmetry
    def t_wilson():
        lo, hi = wilson_interval(0, 29000)
        _approx(lo, 0.0, 1e-15, "wilson lo zero")
        _approx(hi, 1.959963984540054 ** 2 / (29000 + 1.959963984540054 ** 2),
                1e-15, "wilson hi zero")
        _approx(hi, 0.0001324465528, 1e-10, "wilson 0/29000 upper")
        lo, hi = wilson_interval(10, 10)
        _approx(hi, 1.0, 1e-15, "wilson k=n hi")
        _approx(lo, 1.0 - wilson_interval(0, 10)[1], 1e-15, "wilson symmetry")
        _approx(wilson_lower(10, 10), 1.0 - wilson_upper(0, 10), 1e-15,
                "wilson one-sided symmetry")
        _approx(wilson_upper(0, 29000),
                1.6448536269514722 ** 2 / (29000 + 1.6448536269514722 ** 2),
                1e-15, "wilson one-sided zero")
        # interval contains point estimate
        lo, hi = wilson_interval(67, 28549)
        assert lo < 67 / 28549 < hi
    ok("wilson", t_wilson)

    # -- zero-event exact bound: closed form and CP consistency
    def t_zero():
        _approx(zero_event_upper(1000), 1.0 - 0.05 ** (1.0 / 1000), 1e-15,
                "zero bound R=1000")
        _approx(zero_event_upper(1000), 0.002991249545095331, 1e-12,
                "zero bound 0.299%")
        _approx(zero_event_upper(400), 1.0 - 0.05 ** (1.0 / 400), 1e-15,
                "zero bound R=400")
        _approx(zero_event_upper(29000), 1.0 - 0.05 ** (1.0 / 29000), 1e-15,
                "zero bound cycles")
        _approx(clopper_pearson_upper(0, 1000), zero_event_upper(1000),
                1e-15, "CP upper zero == closed form")
        _approx(clopper_pearson_interval(0, 1000)[1],
                1.0 - 0.025 ** (1.0 / 1000), 1e-12, "CP two-sided zero")
        _approx(clopper_pearson_interval(0, 1000)[0], 0.0, 0.0, "CP lo")
        _approx(clopper_pearson_interval(1000, 1000)[1], 1.0, 0.0, "CP k=n")
        _approx(zero_event_upper(1000) / wilson_interval(0, 29000)[1],
                22.58, 0.05, "zero-cell ratio ~23")
    ok("zero_event_bound", t_zero)

    # -- Clopper-Pearson vs known values (k=67, n=28549) and Wilson ordering
    def t_cp():
        lo, hi = clopper_pearson_interval(67, 28549)
        # CP is conservative: wider than Wilson on both sides here
        wlo, whi = wilson_interval(67, 28549)
        assert lo < wlo and hi > whi, (lo, wlo, hi, whi)
        assert 0.0018 < lo < 0.0024 and 0.0028 < hi < 0.0033, (lo, hi)
        _approx(clopper_pearson_upper(67, 28549), hi, 2e-3, "CP upper ~2s")
        # exact one-sided upper < two-sided upper
        assert clopper_pearson_upper(67, 28549) < hi
        # a small exact case computable by hand: 1 success in 2 trials
        lo1, hi1 = clopper_pearson_interval(1, 2)
        _approx(lo1, 0.012579, 1e-5, "CP 1/2 lo")
        _approx(hi1, 0.987421, 1e-5, "CP 1/2 hi")
        # 5/10: exact CP [0.1871, 0.8129]
        lo2, hi2 = clopper_pearson_interval(5, 10)
        _approx(lo2, 0.187086, 1e-4, "CP 5/10 lo")
        _approx(hi2, 0.812914, 1e-4, "CP 5/10 hi")
        # CP lower at k=0 is 0; CP upper at k=n is 1
        assert clopper_pearson_lower(0, 50) == 0.0
        assert clopper_pearson_upper(50, 50) == 1.0
    ok("clopper_pearson", t_cp)

    # -- cluster robust SE / DEFF: construct perfect clustering
    def t_deff():
        # 100 clusters x 5 trials; 10 clusters have all 5 events, 90 have none.
        # r = 50/500 = 0.1; naive var = 0.1*0.9/500 = 1.8e-4
        # cluster var = R/(R-1) * sum (e - r m)^2 / 500^2
        #             = 100/99 * (10*4.5^2 + 90*0.5^2)/250000
        #             = 100/99 * 225 / 250000 = 9.0909e-4 -> DEFF = 5.0505
        e = [5] * 10 + [0] * 90
        m = [5] * 100
        deff = cluster_design_effect(e, m)
        _approx(deff, (100 / 99.0) * 225 / 250000 / (0.1 * 0.9 / 500),
                1e-9, "DEFF structured")
        _approx(deff, 5.050505, 1e-4, "DEFF structured value")
        _approx(icc_from_deff(deff, 5.0), (deff - 1) / 4.0, 1e-12, "ICC")
        # independent-ish data: DEFF near 1
        import random as _r
        rng = _r.Random(1)
        e2 = [sum(1 for _ in range(5) if rng.random() < 0.31) for _ in range(4000)]
        m2 = [5] * 4000
        d2 = cluster_design_effect(e2, m2)
        assert 0.7 < d2 < 1.4, d2
        # all-zero: DEFF undefined, SE zero
        assert cluster_design_effect([0] * 1000, [29] * 1000) is None
        _approx(cluster_robust_se_ratio([0] * 1000, [29] * 1000), 0.0, 0.0,
                "SE zero")
    ok("design_effect", t_deff)

    # -- cluster bootstrap: deterministic, brackets estimate, zero handling
    def t_boot():
        import random as _r
        rng = _r.Random(11)
        e, m = [], []
        for _ in range(200):
            mm = 29
            ee = sum(1 for _ in range(mm) if rng.random() < 0.002)
            e.append(ee)
            m.append(mm)
        a = cluster_bootstrap_ratio(e, m, nboot=500, seed=7)
        b = cluster_bootstrap_ratio(e, m, nboot=500, seed=7)
        assert a == b, "bootstrap must be deterministic"
        assert a["lo"] <= a["estimate"] <= a["hi"], a
        # zero cell: degenerate percentile interval; exact bound is separate
        z = cluster_bootstrap_ratio([0] * 1000, [29] * 1000, nboot=200)
        assert z["lo"] == 0.0 and z["hi"] == 0.0 and z["estimate"] == 0.0
        # mean bootstrap
        vals = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
        mb = cluster_bootstrap_mean(vals, nboot=500, seed=3)
        assert mb["lo"] <= 4.5 <= mb["hi"], mb
        _approx(mb["estimate"], 4.5, 1e-15, "mean")
        # proportion bootstrap
        ind = [1] * 65 + [0] * 935
        pb = cluster_bootstrap_proportion(ind, nboot=500, seed=3)
        _approx(pb["estimate"], 0.065, 1e-15, "prop")
        assert 0.04 < pb["lo"] < 0.065 < pb["hi"] < 0.10
    ok("cluster_bootstrap", t_boot)

    # -- any-event summary: zero cell vs naive cycle-level limit
    def t_any():
        ev = [0] * 1000
        s = any_event_summary(ev, [29] * 1000)
        assert s["k_runs"] == 0 and s["rate"] == 0.0
        _approx(s["zero_event_upper_one_sided"], 1.0 - 0.05 ** (1 / 1000),
                1e-15, "run zero bound")
        _approx(s["naive_wilson_upper_zero_two_sided"],
                1.959963984540054 ** 2 / (29000 + 1.959963984540054 ** 2),
                1e-12, "naive cycle bound")
        assert s["naive_wilson_upper_zero_two_sided"] < s["zero_event_upper_one_sided"]
        _approx(s["zero_upper_ratio_naive_to_run"], 22.58, 0.05, "ratio")
        # burst p=30 in v4: 65 runs of 1000 have >= 1 erasure
        ev2 = [1] * 65 + [0] * 935
        s2 = any_event_summary(ev2, [28.549] * 1000)
        _approx(s2["rate"], 0.065, 1e-15, "any-event rate")
        assert 0.051 < s2["wilson_lo"] < 0.052
        assert 0.081 < s2["wilson_hi"] < 0.083
        assert s2["zero_event_upper_one_sided"] is None
    ok("any_event_summary", t_any)

    # -- cluster_audit: full contrast on a zero cell and a non-zero cell
    def t_audit():
        a = cluster_audit([0] * 1000, [29] * 1000, nboot=200, seed=5)
        assert a["n_events"] == 0 and a["n_total"] == 29000
        assert a["deff"] is None
        assert a["any_event"]["zero_event_upper_one_sided"] is not None
        _approx(a["zero_upper_ratio_naive_to_run"], 22.58, 0.05, "audit ratio")
        _approx(a["any_event"]["zero_event_upper_one_sided"], 0.00299125,
                1e-8, "audit zero bound")
        b = cluster_audit([5] * 10 + [0] * 90, [5] * 100, nboot=200, seed=5)
        _approx(b["rate"], 0.1, 1e-15, "audit rate")
        _approx(b["deff"], 5.050505, 1e-4, "audit deff")
        # bootstrap interval brackets the estimate for a non-degenerate cell
        assert b["ratio_bootstrap"]["lo"] <= b["rate"] <= b["ratio_bootstrap"]["hi"]
    ok("cluster_audit", t_audit)

    # -- percentile interpolation
    def t_pct():
        _approx(_percentile([1, 2, 3, 4], 0.5), 2.5, 1e-15, "median")
        _approx(_percentile([1, 2, 3, 4], 0.25), 1.75, 1e-15, "q1")
        lo, hi = percentile_ci([1, 2, 3, 4, 5])
        assert lo < hi
    ok("percentile", t_pct)

    print("stats self-test: %d/%d passed" % (len(checks), len(checks)))
    return True


def demo():
    """Print the two worked examples that motivate the module docstring."""
    print("zero cell: 0 events in R=1000 runs, 29,000 cycles")
    s = any_event_summary([0] * 1000, [29] * 1000)
    print("  run-level: 0/1000 runs; exact one-sided 95%% upper = %.4f%%"
          % (100 * s["zero_event_upper_one_sided"]))
    print("  naive cycle-level: 0/29000 cycles; two-sided Wilson upper = %.4f%%"
          % (100 * s["naive_wilson_upper_zero_two_sided"]))
    print("  ratio (naive understatement) = %.2fx"
          % s["zero_upper_ratio_naive_to_run"])
    print("  two-sided exact run upper = %.4f%%"
          % (100 * s["zero_event_upper_two_sided"]))
    # worked burst cell from the v4 tree, used here only to show the API
    ev = [1] * 65 + [0] * 935
    sizes = [29] * 65 + [29] * 935
    a = cluster_audit(ev, sizes, nboot=2000, seed=DEFAULT_SEED)
    r = a["ratio_bootstrap"]
    print("worked example: 65/1000 runs with >=1 erasure")
    print("  run-level any-event: %d/%d = %.2f%%, Wilson [%.2f, %.2f]%%"
          % (a["any_event"]["k_runs"], a["any_event"]["n_clusters"],
             100 * a["any_event"]["rate"], 100 * a["any_event"]["wilson_lo"],
             100 * a["any_event"]["wilson_hi"]))
    print("  cluster bootstrap rate CI: [%.3f, %.3f]%%"
          % (100 * r["lo"], 100 * r["hi"]))


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Run-level statistics helpers for the v4 paper (stdlib only).")
    ap.add_argument("--self-test", action="store_true",
                    help="run deterministic formula/bootstrap tests")
    ap.add_argument("--demo", action="store_true",
                    help="print worked zero-cell and cluster examples")
    args = ap.parse_args(argv)
    if args.self_test:
        try:
            self_test()
        except AssertionError as exc:
            print("SELF-TEST FAILED: %s" % exc, file=sys.stderr)
            return 1
        return 0
    if args.demo:
        demo()
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())

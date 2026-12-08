"""评测统计判定（AI_EVAL_DESIGN §5.5/§7.6）：pass@k、置信区间、分层切片。

口径：
- 小样本（每 skill 20 例）不得用「均分 100%」冒充可靠：报告必须带 Wilson 或
  Clopper-Pearson 区间（NIST AI 800-2「分析并报告不确定性」）。
- 关键 skill 支持 pass@1 / pass@k：单次 run 的噪声不得被读成回归/进步。
- 分层切片按 intent / difficulty / failure_mode，避免整体均分掩盖某一层退化。
- 本模块纯函数、无 IO；runner 与 dispatcher 共用同一份统计实现。
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

Z95 = 1.959963984540054


def wilson_interval(successes: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score 区间（小样本二项比例的推荐口径；n=0 返回 (0,1) 表示无信息）。"""
    if n <= 0:
        return (0.0, 1.0)
    p = successes / n
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    margin = (z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def _betacf(a: float, b: float, x: float) -> float:
    """正则化不完全 Beta 函数的连分式（Numerical Recipes §6.4）。"""
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    if abs(d) < 1e-30:
        d = 1e-30
    d = 1.0 / d
    h = d
    for m in range(1, 201):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1.0 + aa / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1.0 + aa / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-12:
            break
    return h


def _betai(a: float, b: float, x: float) -> float:
    """正则化不完全 Beta I_x(a,b)（双侧精确区间的底层函数）。"""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def _beta_quantile(q: float, a: float, b: float) -> float:
    """Beta 分布分位数的二分反解（避免引入 scipy 依赖）。"""
    lo, hi = 0.0, 1.0
    for _ in range(120):
        mid = (lo + hi) / 2.0
        if _betai(a, b, mid) < q:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def clopper_pearson(successes: int, n: int, alpha: float = 0.05) -> tuple[float, float]:
    """Clopper-Pearson 精确区间（保守口径；n=0 返回 (0,1)）。"""
    if n <= 0:
        return (0.0, 1.0)
    k = max(0, min(int(successes), int(n)))
    lo = 0.0 if k == 0 else _beta_quantile(alpha / 2.0, k, n - k + 1)
    hi = 1.0 if k == n else _beta_quantile(1.0 - alpha / 2.0, k + 1, n - k)
    return (lo, hi)


def bootstrap_ci(values: list[bool] | list[float], n_boot: int = 2000,
                 alpha: float = 0.05, seed: int = 0) -> tuple[float, float]:
    """非参数 bootstrap 均值区间；固定 seed 保证可复现（进 run_envelope 的 runtime）。"""
    if not values:
        return (0.0, 1.0)
    rng = random.Random(seed)
    n = len(values)
    means = []
    for _ in range(max(1, int(n_boot))):
        acc = 0.0
        for _ in range(n):
            acc += float(values[rng.randrange(n)])
        means.append(acc / n)
    means.sort()
    lo_idx = int((alpha / 2.0) * (len(means) - 1))
    hi_idx = int((1.0 - alpha / 2.0) * (len(means) - 1))
    return (means[lo_idx], means[hi_idx])


def pass_at_k(n: int, c: int, k: int) -> float:
    """pass@k 无偏估计（Chen et al./Codex 口径）：1 - C(n-c,k)/C(n,k)。

    n=采样的独立 run 数，c=其中通过的 run 数；k>n 时退化为「至少通过一次」的概率。
    """
    if n <= 0:
        return 0.0
    c = max(0, min(int(c), int(n)))
    k = max(1, int(k))
    if n - c < k:
        return 1.0
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)


@dataclass
class SliceStat:
    key: str
    total: int
    passed: int
    pass_rate: float
    ci_low: float
    ci_high: float


@dataclass
class CaseStats:
    total: int
    passed: int
    pass_rate: float
    wilson: tuple[float, float]
    clopper_pearson: tuple[float, float]
    bootstrap: tuple[float, float]
    pass_at_1: float
    pass_at_k: dict[int, float] = field(default_factory=dict)
    slices: dict[str, list[SliceStat]] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "total": self.total, "passed": self.passed,
            "pass_rate": round(self.pass_rate, 4),
            "wilson_95": [round(self.wilson[0], 4), round(self.wilson[1], 4)],
            "clopper_pearson_95": [round(self.clopper_pearson[0], 4),
                                   round(self.clopper_pearson[1], 4)],
            "bootstrap_95": [round(self.bootstrap[0], 4), round(self.bootstrap[1], 4)],
            "pass_at_1": round(self.pass_at_1, 4),
            "pass_at_k": {f"k={k}": round(v, 4) for k, v in sorted(self.pass_at_k.items())},
            "slices": {name: [{"key": s.key, "total": s.total, "passed": s.passed,
                               "pass_rate": round(s.pass_rate, 4),
                               "wilson_95": [round(s.ci_low, 4), round(s.ci_high, 4)]}
                              for s in items]
                       for name, items in self.slices.items()},
        }


def summarize(cases: list[dict], *, pass_key: str = "pass", ks: tuple[int, ...] = (1, 3),
              strata: tuple[str, ...] = ("intent", "difficulty", "failure_mode"),
              seed: int = 0) -> CaseStats:
    """把 case 级结果汇总为带不确定性的报告（G2/G3 报告体）。"""
    total = len(cases)
    flags = [bool(c.get(pass_key)) for c in cases]
    passed = sum(1 for f in flags if f)
    rate = (passed / total) if total else 0.0
    pass_at = {k: pass_at_k(total, passed, k) for k in ks}
    slices: dict[str, list[SliceStat]] = {}
    for name in strata:
        grouped: dict[str, list[bool]] = {}
        for c in cases:
            key = str(c.get(name) or "unspecified")
            grouped.setdefault(key, []).append(bool(c.get(pass_key)))
        items = []
        for key, vals in sorted(grouped.items()):
            n = len(vals)
            ok = sum(1 for v in vals if v)
            lo, hi = wilson_interval(ok, n)
            items.append(SliceStat(key=key, total=n, passed=ok,
                                   pass_rate=(ok / n) if n else 0.0,
                                   ci_low=lo, ci_high=hi))
        slices[name] = items
    return CaseStats(
        total=total, passed=passed, pass_rate=rate,
        wilson=wilson_interval(passed, total),
        clopper_pearson=clopper_pearson(passed, total),
        bootstrap=bootstrap_ci(flags, seed=seed),
        pass_at_1=pass_at.get(1, rate),
        pass_at_k={k: v for k, v in pass_at.items() if k > 1},
        slices=slices,
    )

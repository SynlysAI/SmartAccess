"""配对符号检验（paired sign test）：候选是否**真的**比基线好。

每个 case 产生一对 (基线, 候选) 结果：候选过而基线不过 = win，反之 = loss，其余 = tie。
在"候选与基线无差异"的原假设下 wins ~ Binomial(decided, 0.5)，用双侧精确检验：
``p = 2 · P(X ≤ min(wins, losses))``。``decided < min_decided`` 时功效不足，判 ``inconclusive``
并标记 ``underpowered``——不把样本不足说成"没有差异"。
"""

from __future__ import annotations

from dataclasses import dataclass
from math import comb

DEFAULT_ALPHA = 0.05
DEFAULT_MIN_DECIDED = 6


@dataclass(frozen=True, slots=True)
class SignTest:
    """配对符号检验结论。"""

    wins: int
    losses: int
    ties: int
    decided: int
    p_value: float
    alpha: float
    min_decided: int
    verdict: str  # established | refuted | inconclusive
    underpowered: bool = False

    def to_dict(self) -> dict:
        return {
            "wins": self.wins,
            "losses": self.losses,
            "ties": self.ties,
            "decided": self.decided,
            "p_value": self.p_value,
            "alpha": self.alpha,
            "min_decided": self.min_decided,
            "verdict": self.verdict,
            "underpowered": self.underpowered,
        }


def two_sided_binomial_p(wins: int, losses: int) -> float:
    """``p = 2 · P(X ≤ min(w, l))``，``X ~ Binomial(w + l, 0.5)``；截断到 1。"""

    decided = wins + losses
    if decided == 0:
        return 1.0
    k = min(wins, losses)
    tail = sum(comb(decided, i) for i in range(k + 1)) / (2**decided)
    return min(1.0, 2.0 * tail)


def paired_sign_test(
    wins: int,
    losses: int,
    *,
    alpha: float = DEFAULT_ALPHA,
    min_decided: int = DEFAULT_MIN_DECIDED,
) -> SignTest:
    """对 win/loss 计数做配对符号检验。"""

    if wins < 0 or losses < 0:
        raise ValueError("wins and losses must be non-negative")
    decided = wins + losses
    p_value = two_sided_binomial_p(wins, losses)
    underpowered = decided < min_decided
    if underpowered:
        verdict = "inconclusive"
    elif p_value < alpha and wins > losses:
        verdict = "established"
    elif p_value < alpha and losses > wins:
        verdict = "refuted"
    else:
        verdict = "inconclusive"
    return SignTest(
        wins=wins,
        losses=losses,
        ties=0,
        decided=decided,
        p_value=p_value,
        alpha=alpha,
        min_decided=min_decided,
        verdict=verdict,
        underpowered=underpowered,
    )

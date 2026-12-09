"""Production promotion policy: validation-only, with a minimum improvement margin.

A challenger replaces the production model (the incumbent) only when, on the
same validation windows,

  * its pooled validation WAPE is at least ``margin_wape_points`` lower than the
    incumbent's, and
  * (if ``require_every_window``) it is lower in every validation window.

Otherwise the improvement is treated as inconclusive and the incumbent stays.
Test-window metrics are never an input: ``decide`` only accepts validation
scores, and callers pass nothing else.

The default margin (0.25 WAPE points) was fixed before the independent benchmark
was run, from the size of window-to-window swings between models on the public
data's validation windows (0.1-0.2 points), not from test results.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

DEFAULT_MARGIN_WAPE = 0.25


@dataclass(frozen=True)
class PolicyConfig:
    margin_wape_points: float = DEFAULT_MARGIN_WAPE
    require_every_window: bool = True

    def describe(self) -> str:
        s = f"promote only if validation WAPE improves by at least {self.margin_wape_points:.2f} points"
        return s + (" and improves in every validation window" if self.require_every_window else "")


def _ok(x) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x)


def decide(validation: dict[str, dict], incumbent: str | None, config: PolicyConfig = PolicyConfig()) -> dict:
    """Choose the production model from validation scores.

    validation: {model: {"wape": pooled validation WAPE, "windows": [WAPE per validation window]}}
                Every model must have been scored on the same validation windows.
    incumbent:  the model currently in production (a key of ``validation``), or None.

    Returns {outcome: promote | retain, selected, incumbent, challenger, improvement_points,
             window_improvements, ranking, reason, config}.
    """
    scored = {m: v for m, v in validation.items() if _ok(v.get("wape"))}
    if not scored:
        raise ValueError("no model has a defined validation WAPE")
    ranking = sorted(scored, key=lambda m: scored[m]["wape"])
    best = ranking[0]
    out = {"incumbent": incumbent, "challenger": best, "ranking": ranking, "improvement_points": None,
           "window_improvements": None, "config": asdict(config)}

    if incumbent is None:
        return {**out, "outcome": "promote", "selected": best,
                "reason": f"No production model yet: {best} has the lowest validation WAPE "
                          f"({scored[best]['wape']:.2f}%)."}
    if incumbent not in scored:
        return {**out, "outcome": "retain", "selected": incumbent,
                "reason": f"The production model ({incumbent}) was not scored on these validation windows, so no "
                          "like-for-like improvement can be shown; it stays in production."}
    if best == incumbent:
        return {**out, "outcome": "retain", "selected": incumbent, "improvement_points": 0.0,
                "reason": f"The production model ({incumbent}) has the lowest validation WAPE "
                          f"({scored[incumbent]['wape']:.2f}%)."}

    inc, ch = scored[incumbent], scored[best]
    gain = inc["wape"] - ch["wape"]
    wins = None
    if inc.get("windows") and ch.get("windows") and len(inc["windows"]) == len(ch["windows"]):
        wins = [a - b for a, b in zip(inc["windows"], ch["windows"])]
    out.update(improvement_points=gain, window_improvements=wins)
    detail = (f"{best} {ch['wape']:.2f}% vs {incumbent} {inc['wape']:.2f}% on validation: "
              f"{gain:.2f} points better")
    if wins is not None:
        detail += " (per window: " + ", ".join(f"{w:+.2f}" for w in wins) + ")"
    if gain < config.margin_wape_points:
        return {**out, "outcome": "retain", "selected": incumbent,
                "reason": f"Inconclusive: {detail}, below the {config.margin_wape_points:.2f}-point margin. "
                          f"{incumbent} stays in production."}
    if config.require_every_window and (wins is None or not all(w > 0 for w in wins)):
        return {**out, "outcome": "retain", "selected": incumbent,
                "reason": f"Inconclusive: {detail}, but not better in every validation window. "
                          f"{incumbent} stays in production."}
    return {**out, "outcome": "promote", "selected": best,
            "reason": f"Promoted: {detail}, at least the {config.margin_wape_points:.2f}-point margin"
                      + (" and better in every validation window." if config.require_every_window else ".")}

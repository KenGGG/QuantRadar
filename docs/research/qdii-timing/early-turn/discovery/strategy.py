"""Interpretable return and downside hypotheses with matured-label fitting."""
from __future__ import annotations

import numpy as np
import pandas as pd


FEATURES = {
    "recovery": ("drawdown_252", "rebound_63", "ret_21", "ma50_slope_10", "recovery_interaction"),
    "trend": ("ma50_distance", "ma50_slope_10", "ret_63", "ret_126", "range_pos_63"),
    "stress": ("drawdown_252", "vol_ratio_10_63", "ret_5", "ret_21", "stress_interaction"),
    "combined": ("recovery_interaction", "stress_interaction", "ma50_distance", "ret_126", "range_pos_63"),
}
OBJECTIVES = {
    "return": (0.25, 0.50, 0.25, 0.0),
    "risk": (0.40, 0.40, 0.20, 0.75),
    "fast": (0.65, 0.25, 0.10, 0.35),
}
SEEDS = (
    "recovery:risk:asymmetric", "recovery:return:asymmetric",
    "trend:return:asymmetric", "trend:risk:staged",
    "stress:risk:asymmetric", "stress:fast:staged",
    "combined:risk:asymmetric", "combined:return:staged",
)


def seed_rules():
    return SEEDS


def explain(rule):
    family, objective, actions = rule.split(":")
    hypotheses = {
        "recovery": "Prior weakness plus a rebound and improving slope distinguish reversal from a falling knife.",
        "trend": "Price and slope persistence can participate in an advance without relying on an exact trough.",
        "stress": "Volatility acceleration with negative near-term momentum signals downside before a large drawdown.",
        "combined": "A rebound after weakness and stress during deterioration have distinct roles in exposure decisions.",
    }
    return {
        "family": family, "objective": objective, "actions": actions,
        "hypothesis": hypotheses[family],
        "features": list(FEATURES[family]),
        "return_weights_3_6_12m": list(OBJECTIVES[objective][:3]),
        "downside_penalty": OBJECTIVES[objective][-1],
    }


def propose_round(rows, round_number=2):
    """Respond to prior development failures by changing hypothesis structure."""
    proposals = []
    ranked = sorted(rows, key=lambda x: (-float(x["score"]), x["rule"]))
    for row in ranked[:2]:
        parent = row["rule"]
        if ":" not in parent:
            continue
        family, objective, actions = parent.split(":")
        text = str(row.get("failure", row.get("reason", ""))).lower()
        if any(k in text for k in ("capture", "return", "participat", "收益", "捕获")):
            remedies = [
                (family, "fast", "staged", "Front-weight the matured objective and allow early partial participation."),
                ("recovery", objective, "persistent", "Separate improving rebounds from one-day false starts."),
            ]
        elif any(k in text for k in ("down", "draw", "loss", "回撤", "下行")):
            remedies = [
                ("combined", "risk", "stress_gate", "Require separate observed stress evidence before taking risk."),
                ("stress", "risk", "staged", "Convert joint stress and forward downside into graduated de-risking."),
            ]
        else:
            remedies = [
                (family, objective, "persistent", "Require repeated entry evidence while allowing a rapid risk exit."),
                ("combined", "risk", "stress_gate", "Test recovery with a separate stress veto instead of one score threshold."),
            ]
        for f, o, a, rationale in remedies:
            child = f"{f}:{o}:{a}"
            if child != parent:
                proposals.append(dict(rule=child, parent=parent, rationale=rationale,
                                      round=round_number, observed_failure=text))
    seen = {x["rule"] for x in rows}
    distinct = []
    for item in proposals:
        if item["rule"] not in seen:
            distinct.append(item)
            seen.add(item["rule"])
    return distinct


def _features(data, family):
    x = data.copy(deep=False)
    x = x.assign(
        recovery_interaction=(-x.drawdown_252) * x.rebound_63,
        stress_interaction=(x.vol_ratio_10_63 - 1) * x.ret_21.clip(upper=0),
    )
    return x.loc[:, FEATURES[family]]


def _fit(x, y):
    """Fit a fixed-penalty standardized linear model; no search on penalties."""
    center = x.mean(axis=0)
    scale = x.std(axis=0).replace(0, 1)
    standardized = ((x - center) / scale).to_numpy().clip(-5, 5)
    average = float(y.mean())
    ridge = 4.0 * np.eye(standardized.shape[1])
    beta = np.linalg.solve(standardized.T @ standardized + ridge,
                           standardized.T @ (y.to_numpy() - average))
    return center, scale, average, beta


def _actions(score, stress, mode):
    target = np.zeros(len(score))
    state = 0.0
    consecutive = 0
    for i, (signal, stressed) in enumerate(zip(score, stress, strict=True)):
        if not np.isfinite(signal):
            consecutive = 0
            target[i] = state
            continue
        consecutive = consecutive + 1 if signal > .012 else 0
        if mode == "staged":
            if signal < -.010:
                state = 0.0
            elif signal >= .035:
                state = 1.0
            elif signal > .004:
                state = 0.5
        elif signal < -.010 or (mode == "stress_gate" and stressed):
            state = 0.0
        elif signal > .012 and (mode != "persistent" or consecutive >= 3):
            state = 1.0
        target[i] = state
    return target


def fit_predict(data, rule, fit_end, predict_start=None, fit_start=None):
    """Return causal post-close targets and fold-local fitting diagnostics.

    The training sample uses one observation per completed month and only rows
    whose entire forward return/downside path had matured before fit_end.
    The account starts in cash at its prediction boundary and carries state
    forward through each successive observation in that prediction interval.
    """
    fit_end = pd.Timestamp(fit_end)
    predict_start = fit_end if predict_start is None else pd.Timestamp(predict_start)
    if predict_start < fit_end:
        raise ValueError("prediction start precedes fit end")
    live = data.loc[data.index >= predict_start]
    if rule in ("hold", "hold50"):
        return pd.Series(1.0 if rule == "hold" else .5, index=live.index), {}
    if rule in ("ma200", "trend", "daily20", "monthly20"):
        if rule in ("ma200", "trend"):
            weight = (data.close > data.close.rolling(200).mean()).astype(float)
        else:
            from signals import target

            weight = target(data.close, rule)
        return weight.reindex(live.index), {}

    family, objective, actions = rule.split(":")
    x = _features(data, family)
    cols = [f"{kind}_fwd_{h}m" for h in (3, 6, 12) for kind in ("ret", "down")]
    maturity = [f"mature_{h}m" for h in (3, 6, 12)]
    available = (data[maturity].apply(pd.to_datetime) < fit_end).all(axis=1)
    train = pd.concat([x, data[cols]], axis=1).loc[available & (data.index < fit_end)]
    if fit_start is not None:
        train = train.loc[pd.Timestamp(fit_start):]
    train = train.groupby(train.index.to_period("M")).tail(1).dropna()
    info = explain(rule)
    info.update(train_rows=len(train), train_last=str(train.index.max()), fit_end=str(fit_end.date()))
    if len(train) < 36:
        info["failure"] = "fewer than 36 mature monthly observations"
        return pd.Series(0.0, index=live.index), info

    weights = np.array(OBJECTIVES[objective][:3])
    downside_penalty = OBJECTIVES[objective][-1]
    returns = train[[f"ret_fwd_{h}m" for h in (3, 6, 12)]].to_numpy() @ weights
    downside = train[[f"down_fwd_{h}m" for h in (3, 6, 12)]].to_numpy() @ weights
    # Downside is expressed as a non-positive simple return.
    objective_value = pd.Series((returns + downside_penalty * downside).clip(-.7, 1.2),
                                index=train.index)
    names = list(FEATURES[family])
    center, scale, average, beta = _fit(train[names], objective_value)
    score = ((x.loc[live.index] - center) / scale).to_numpy().clip(-5, 5) @ beta + average
    stressed = (live.vol_ratio_10_63 > 1.25) & (live.ret_21 < -.04)
    exposure = _actions(score, stressed, actions)
    info.update(max_maturity=str(data.loc[train.index, maturity].max().max()),
                intercept=average, coefficients=dict(zip(names, map(float, beta), strict=True)),
                mean_exposure=float(exposure.mean()) if len(exposure) else None)
    return pd.Series(exposure, index=live.index), info

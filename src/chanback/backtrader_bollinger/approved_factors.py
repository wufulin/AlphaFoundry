from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Mapping

import numpy as np
import pandas as pd


VOLATILITY_SHORT_WINDOW = 20
VOLATILITY_REFERENCE_WINDOW = 60
VOLATILITY_ANNUALIZATION = 252
VOLATILITY_MIN_MULTIPLIER = 0.5
VOLATILITY_MAX_MULTIPLIER = 1.0
MOMENTUM_SHORT_HORIZON = 20
MOMENTUM_LONG_HORIZON = 60
DRAWDOWN_LOOKBACK = 252
DRAWDOWN_LONG_GATE = -0.20
COMMON_WARMUP_BARS = DRAWDOWN_LOOKBACK + 1

APPROVED_CARD_IDS = (
    "hyp_volatility_state",
    "hyp_momentum_persistence",
    "hyp_drawdown_state",
)
REGISTERED_CANDIDATE_IDS = (
    "baseline",
    "volatility_state_sizing",
    "momentum_persistence_confirmation",
    "drawdown_state_gate",
)

_IMPLEMENTATION_SPECS = (
    {
        "card_id": "hyp_volatility_state",
        "primitive_id": "realized_volatility_regime",
        "implementation_id": "volatility_state_sizing",
        "role": "position_sizing",
        "direction_scope": "both",
        "required_columns": ["close"],
        "timing": "close[t-1] and earlier",
        "parameters": {
            "short_window": VOLATILITY_SHORT_WINDOW,
            "reference_window": VOLATILITY_REFERENCE_WINDOW,
            "annualization": VOLATILITY_ANNUALIZATION,
            "minimum_multiplier": VOLATILITY_MIN_MULTIPLIER,
            "maximum_multiplier": VOLATILITY_MAX_MULTIPLIER,
        },
        "calculation_code": "lagged_reference_vol_over_lagged_short_vol",
        "policy_code": "clip_ratio_and_never_lever",
        "output_columns": [
            "volatility_short",
            "volatility_reference",
            "volatility_size_multiplier",
            "volatility_ready",
        ],
    },
    {
        "card_id": "hyp_momentum_persistence",
        "primitive_id": "momentum_persistence",
        "implementation_id": "momentum_persistence_confirmation",
        "role": "entry_confirmation",
        "direction_scope": "both",
        "required_columns": ["close"],
        "timing": "close[t-1] and earlier",
        "parameters": {
            "short_horizon": MOMENTUM_SHORT_HORIZON,
            "long_horizon": MOMENTUM_LONG_HORIZON,
        },
        "calculation_code": "lagged_return_sign_agreement",
        "policy_code": "confirm_only_when_both_horizons_match_side",
        "output_columns": [
            "momentum_return_short",
            "momentum_return_long",
            "momentum_direction",
            "momentum_ready",
        ],
    },
    {
        "card_id": "hyp_drawdown_state",
        "primitive_id": "drawdown_state",
        "implementation_id": "drawdown_state_gate",
        "role": "regime_filter",
        "direction_scope": "long",
        "required_columns": ["close"],
        "timing": "close[t-1] and earlier",
        "parameters": {
            "lookback": DRAWDOWN_LOOKBACK,
            "long_gate": DRAWDOWN_LONG_GATE,
        },
        "calculation_code": "lagged_close_over_lagged_rolling_peak_minus_one",
        "policy_code": "block_long_below_registered_drawdown_gate",
        "output_columns": [
            "drawdown_from_peak",
            "drawdown_long_allowed",
            "drawdown_ready",
        ],
    },
)
IMPLEMENTATION_SPEC_BY_ID = MappingProxyType(
    {row["implementation_id"]: row for row in _IMPLEMENTATION_SPECS}
)


@dataclass(frozen=True)
class FactorPolicyDecision:
    candidate_id: str
    side: str
    entry_allowed: bool
    position_size_multiplier: float
    reason_code: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "side": self.side,
            "entry_allowed": self.entry_allowed,
            "position_size_multiplier": self.position_size_multiplier,
            "reason_code": self.reason_code,
        }


def implementation_spec_rows() -> list[dict[str, Any]]:
    return deepcopy(list(_IMPLEMENTATION_SPECS))


def compute_approved_factor_frame(bars: pd.DataFrame) -> pd.DataFrame:
    required = {"ts", "close"}
    missing = sorted(required - set(bars.columns))
    if missing:
        raise ValueError(f"approved factors require columns: {', '.join(missing)}")

    work = bars.loc[:, ["ts", "close"]].copy()
    work["ts"] = pd.to_datetime(work["ts"], utc=True, errors="raise")
    work["close"] = pd.to_numeric(work["close"], errors="raise")
    work = work.sort_values("ts", kind="stable").reset_index(drop=True)
    if work["ts"].duplicated().any():
        raise ValueError("approved factors require unique timestamps")
    closes = work["close"].to_numpy(dtype=float)
    if not np.isfinite(closes).all() or (closes <= 0).any():
        raise ValueError("approved factors require finite positive closes")

    close = work["close"].astype(float)
    lagged_close = close.shift(1)
    lagged_log_return = np.log(close).diff().shift(1)
    volatility_short = (
        lagged_log_return.rolling(
            VOLATILITY_SHORT_WINDOW,
            min_periods=VOLATILITY_SHORT_WINDOW,
        ).std(ddof=1)
        * np.sqrt(VOLATILITY_ANNUALIZATION)
    )
    volatility_reference = (
        lagged_log_return.rolling(
            VOLATILITY_REFERENCE_WINDOW,
            min_periods=VOLATILITY_REFERENCE_WINDOW,
        ).std(ddof=1)
        * np.sqrt(VOLATILITY_ANNUALIZATION)
    )
    volatility_ready = (
        volatility_short.gt(0)
        & volatility_reference.gt(0)
        & np.isfinite(volatility_short)
        & np.isfinite(volatility_reference)
    )
    raw_multiplier = volatility_reference / volatility_short
    volatility_size_multiplier = raw_multiplier.clip(
        lower=VOLATILITY_MIN_MULTIPLIER,
        upper=VOLATILITY_MAX_MULTIPLIER,
    ).where(volatility_ready)

    momentum_return_short = (
        lagged_close / lagged_close.shift(MOMENTUM_SHORT_HORIZON) - 1.0
    )
    momentum_return_long = (
        lagged_close / lagged_close.shift(MOMENTUM_LONG_HORIZON) - 1.0
    )
    momentum_ready = (
        momentum_return_short.notna()
        & momentum_return_long.notna()
        & np.isfinite(momentum_return_short)
        & np.isfinite(momentum_return_long)
    )
    momentum_direction = np.select(
        [
            momentum_ready
            & momentum_return_short.gt(0)
            & momentum_return_long.gt(0),
            momentum_ready
            & momentum_return_short.lt(0)
            & momentum_return_long.lt(0),
        ],
        [1, -1],
        default=0,
    ).astype(int)

    lagged_peak = lagged_close.rolling(
        DRAWDOWN_LOOKBACK,
        min_periods=DRAWDOWN_LOOKBACK,
    ).max()
    drawdown_from_peak = lagged_close / lagged_peak - 1.0
    drawdown_ready = drawdown_from_peak.notna() & np.isfinite(drawdown_from_peak)
    drawdown_long_allowed = (
        drawdown_ready & drawdown_from_peak.ge(DRAWDOWN_LONG_GATE)
    )

    all_factors_ready = (
        volatility_ready & momentum_ready & drawdown_ready
    )
    return pd.DataFrame(
        {
            "ts": work["ts"],
            "volatility_short": volatility_short,
            "volatility_reference": volatility_reference,
            "volatility_size_multiplier": volatility_size_multiplier,
            "volatility_ready": volatility_ready.astype(bool),
            "momentum_return_short": momentum_return_short,
            "momentum_return_long": momentum_return_long,
            "momentum_direction": momentum_direction,
            "momentum_ready": momentum_ready.astype(bool),
            "drawdown_from_peak": drawdown_from_peak,
            "drawdown_long_allowed": drawdown_long_allowed.astype(bool),
            "drawdown_ready": drawdown_ready.astype(bool),
            "all_factors_ready": all_factors_ready.astype(bool),
        }
    )


def evaluate_candidate_policy(
    factor_row: Mapping[str, Any],
    candidate_id: str,
    side: str,
) -> FactorPolicyDecision:
    if candidate_id not in REGISTERED_CANDIDATE_IDS:
        raise ValueError(f"unknown approved factor candidate: {candidate_id}")
    if side not in {"long", "short"}:
        raise ValueError("factor policy side must be long or short")
    if not bool(factor_row.get("all_factors_ready", False)):
        return FactorPolicyDecision(
            candidate_id,
            side,
            False,
            0.0,
            "common_factor_warmup",
        )
    if candidate_id == "baseline":
        return FactorPolicyDecision(candidate_id, side, True, 1.0, "control")
    if candidate_id == "volatility_state_sizing":
        multiplier = float(factor_row["volatility_size_multiplier"])
        if not np.isfinite(multiplier):
            raise ValueError("volatility multiplier is unavailable after warmup")
        return FactorPolicyDecision(
            candidate_id,
            side,
            True,
            multiplier,
            "lagged_volatility_scaled",
        )
    if candidate_id == "momentum_persistence_confirmation":
        direction = int(factor_row["momentum_direction"])
        allowed = direction == (1 if side == "long" else -1)
        return FactorPolicyDecision(
            candidate_id,
            side,
            allowed,
            1.0 if allowed else 0.0,
            "momentum_confirmed" if allowed else "momentum_rejected",
        )

    allowed = side == "short" or bool(factor_row["drawdown_long_allowed"])
    return FactorPolicyDecision(
        candidate_id,
        side,
        allowed,
        1.0 if allowed else 0.0,
        "drawdown_gate_passed" if allowed else "drawdown_gate_rejected",
    )

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


BASE_PARAMETER_NAMES = frozenset(
    {
        "bb_period",
        "bb_devfactor",
        "bandwidth_lookback",
        "bandwidth_quantile",
        "volume_sma_period",
        "volume_multiplier",
    }
)


@dataclass(frozen=True)
class FactorProfile:
    profile_id: str
    dimension: str
    hypothesis: str
    falsification: str
    overrides: tuple[tuple[str, Any], ...] = ()

    @property
    def params(self) -> dict[str, Any]:
        return dict(self.overrides)

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "dimension": self.dimension,
            "hypothesis": self.hypothesis,
            "falsification": self.falsification,
            "overrides": self.params,
        }


FACTOR_PROFILES = (
    FactorProfile(
        profile_id="baseline",
        dimension="control",
        hypothesis="The frozen stage-one strategy is the control condition.",
        falsification="Any promoted profile must improve development robustness relative to this control.",
    ),
    FactorProfile(
        profile_id="long_only",
        dimension="direction",
        hypothesis="TSLA's long-run positive drift makes lower-band short breakouts structurally harmful.",
        falsification="Reject when development robustness does not improve after disabling shorts.",
        overrides=(("allow_short", False),),
    ),
    FactorProfile(
        profile_id="short_trend_gate",
        dimension="direction",
        hypothesis="Short breakouts work only when price and the slow trend are both falling.",
        falsification="Reject when gating shorts does not improve development robustness over baseline.",
        overrides=(("trend_filter", "short_sma"),),
    ),
    FactorProfile(
        profile_id="directional_trend_gate",
        dimension="trend",
        hypothesis="Band breakouts are more durable when price and the slow trend agree with direction.",
        falsification="Reject when symmetric trend gating does not improve development robustness.",
        overrides=(("trend_filter", "directional_sma"),),
    ),
    FactorProfile(
        profile_id="volume_off",
        dimension="volume",
        hypothesis="A fixed relative-volume threshold rejects useful TSLA volatility expansions.",
        falsification="Reject when removing confirmation does not improve development robustness.",
        overrides=(("volume_confirmation", "off"),),
    ),
    FactorProfile(
        profile_id="volume_zscore_0",
        dimension="volume",
        hypothesis="Volume above its recent mean is a more stable confirmation than a fixed multiplier.",
        falsification="Reject when a zero z-score threshold does not improve development robustness.",
        overrides=(
            ("volume_confirmation", "zscore"),
            ("volume_zscore_threshold", 0.0),
        ),
    ),
    FactorProfile(
        profile_id="volume_zscore_05",
        dimension="volume",
        hypothesis="A moderate positive volume surprise filters false breakouts without over-thinning trades.",
        falsification="Reject when a 0.5 z-score threshold does not improve development robustness.",
        overrides=(
            ("volume_confirmation", "zscore"),
            ("volume_zscore_threshold", 0.5),
        ),
    ),
)

_PROFILE_BY_ID = {profile.profile_id: profile for profile in FACTOR_PROFILES}
_ALLOWED_OVERRIDE_KEYS = {
    "allow_short",
    "trend_filter",
    "volume_confirmation",
    "volume_zscore_threshold",
}


def resolve_factor_profiles(profile_ids: tuple[str, ...]) -> list[FactorProfile]:
    if not profile_ids:
        raise ValueError("factor_experiments.profiles must contain at least one profile")
    unknown = sorted(set(profile_ids) - set(_PROFILE_BY_ID))
    if unknown:
        raise ValueError(f"unknown factor profiles: {', '.join(unknown)}")
    profiles = [_PROFILE_BY_ID[profile_id] for profile_id in profile_ids]
    for profile in profiles:
        _validate_profile(profile)
    return profiles


def validate_base_params(params: dict[str, Any]) -> None:
    missing = sorted(BASE_PARAMETER_NAMES - set(params))
    extra = sorted(set(params) - BASE_PARAMETER_NAMES)
    if missing or extra:
        details = []
        if missing:
            details.append(f"missing={','.join(missing)}")
        if extra:
            details.append(f"unsupported={','.join(extra)}")
        raise ValueError(f"factor base_params must be the frozen stage-one parameter set ({'; '.join(details)})")

    if int(params["bb_period"]) < 2:
        raise ValueError("bb_period must be at least 2")
    if float(params["bb_devfactor"]) <= 0:
        raise ValueError("bb_devfactor must be positive")
    if int(params["bandwidth_lookback"]) < 2:
        raise ValueError("bandwidth_lookback must be at least 2")
    quantile = float(params["bandwidth_quantile"])
    if not 0 < quantile <= 1:
        raise ValueError("bandwidth_quantile must be in (0, 1]")
    if int(params["volume_sma_period"]) < 2:
        raise ValueError("volume_sma_period must be at least 2")
    if float(params["volume_multiplier"]) < 0:
        raise ValueError("volume_multiplier must be non-negative")


def factor_library_rows(profile_ids: tuple[str, ...]) -> list[dict[str, Any]]:
    return [profile.to_dict() for profile in resolve_factor_profiles(profile_ids)]


def _validate_profile(profile: FactorProfile) -> None:
    overrides = profile.params
    unknown = sorted(set(overrides) - _ALLOWED_OVERRIDE_KEYS)
    if unknown:
        raise ValueError(f"profile {profile.profile_id} has unsupported overrides: {', '.join(unknown)}")
    if overrides.get("trend_filter", "off") not in {"off", "short_sma", "directional_sma"}:
        raise ValueError(f"profile {profile.profile_id} has invalid trend_filter")
    if overrides.get("volume_confirmation", "relative") not in {"relative", "zscore", "off"}:
        raise ValueError(f"profile {profile.profile_id} has invalid volume_confirmation")
    if float(overrides.get("volume_zscore_threshold", 0.0)) < 0:
        raise ValueError(f"profile {profile.profile_id} has negative volume_zscore_threshold")

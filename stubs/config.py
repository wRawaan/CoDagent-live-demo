from dataclasses import dataclass


@dataclass(frozen=True)
class RiskConfig:
    prior_rto_rate: float = 0.25
    prior_weight_orders: int = 3
    history_max_pts: float = 50.0
    area_max_pts: float = 30.0
    area_pts_per_pct: float = 0.75
    value_max_pts: float = 20.0
    value_inr_per_pt: float = 150.0
    medium_threshold: int = 30
    high_threshold: int = 60


@dataclass(frozen=True)
class OfferPolicyConfig:
    high_value_inr: int = 1000
    low_value_inr: int = 500
    expected_saving_fraction: float = 0.5


risk_config = RiskConfig()
offer_config = OfferPolicyConfig()

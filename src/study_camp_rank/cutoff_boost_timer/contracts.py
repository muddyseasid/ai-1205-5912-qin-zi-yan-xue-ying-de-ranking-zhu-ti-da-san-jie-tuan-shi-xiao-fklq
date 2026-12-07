"""Data contracts for half-open cutoff timing and near-group urgency boosting."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from study_camp_rank.parent_click_estimator.contracts import ParentClickEstimateItem


@dataclass(frozen=True)
class CutoffTimerConfig:
    """Parameters governing half-open cutoff filtering and urgency boosting."""

    urgent_horizon_sec: float = 7200.0
    near_group_gap: int = 2
    max_urgency_boost: float = 0.28
    near_group_boost: float = 0.16
    low_seat_threshold: int = 3
    formed_group_boost: float = 0.20
    max_flow_risk_penalty: float = 0.30

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CutoffBoostedCamp:
    """Camp candidate annotated with cutoff status, remaining time, and boosted score."""

    estimated: ParentClickEstimateItem
    window_status: str
    eligible: bool
    seconds_to_cutoff: float
    party_size: int
    group_gap: int
    fillable_by_party: int
    group_formed: bool
    near_group_eligible: bool
    seats_can_fill_gap: bool
    flow_risk: float
    urgency_boost: float
    near_group_boost: float
    scarcity_boost: float
    formed_group_boost: float
    flow_risk_penalty: float
    total_boost: float
    boosted_score: float
    config_hash: str

    @property
    def camp_id(self) -> str:
        return self.estimated.profile.camp_id

    @property
    def subject_theme(self) -> str:
        return self.estimated.profile.subject_theme

    def to_dict(self) -> dict[str, Any]:
        return {
            "camp_id": self.camp_id,
            "subject_theme": self.subject_theme,
            "age_band": self.estimated.profile.age_band,
            "window_status": self.window_status,
            "eligible": self.eligible,
            "seconds_to_cutoff": self.seconds_to_cutoff,
            "party_size": self.party_size,
            "remaining_seats": self.estimated.profile.remaining_seats,
            "enrolled_count": self.estimated.profile.enrolled_count,
            "min_group_size": self.estimated.profile.min_group_size,
            "group_gap": self.group_gap,
            "fillable_by_party": self.fillable_by_party,
            "group_formed": self.group_formed,
            "near_group_eligible": self.near_group_eligible,
            "seats_can_fill_gap": self.seats_can_fill_gap,
            "flow_risk": self.flow_risk,
            "urgency_boost": self.urgency_boost,
            "near_group_boost": self.near_group_boost,
            "scarcity_boost": self.scarcity_boost,
            "formed_group_boost": self.formed_group_boost,
            "flow_risk_penalty": self.flow_risk_penalty,
            "total_boost": self.total_boost,
            "boosted_score": self.boosted_score,
            "config_hash": self.config_hash,
            "estimated": self.estimated.to_dict(),
        }


@dataclass(frozen=True)
class CutoffBoostBatch:
    """Output batch separating eligible active camps from expired/sold-out exclusions."""

    eligible_items: tuple[CutoffBoostedCamp, ...]
    excluded_items: tuple[CutoffBoostedCamp, ...]
    config_hash: str
    cache_hits: int
    cache_misses: int
    degraded_mode: bool = False
    degraded_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "eligible_items": [item.to_dict() for item in self.eligible_items],
            "excluded_items": [item.to_dict() for item in self.excluded_items],
            "config_hash": self.config_hash,
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "degraded_mode": self.degraded_mode,
            "degraded_reason": self.degraded_reason,
        }

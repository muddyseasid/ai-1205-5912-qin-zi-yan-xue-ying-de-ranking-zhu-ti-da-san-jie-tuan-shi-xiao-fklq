"""Half-open [open, cutoff) registration window enforcement and urgency boosting."""

from __future__ import annotations

from study_camp_rank.cutoff_boost_timer.contracts import (
    CutoffBoostedCamp,
    CutoffTimerConfig,
)
from study_camp_rank.parent_click_estimator.contracts import ParentClickEstimateItem


def _excluded_item(
    item: ParentClickEstimateItem,
    now_epoch: float,
    config_hash: str,
    window_status: str,
    party_size: int,
    zero_score: bool,
) -> CutoffBoostedCamp:
    """Build a zero-boost, ineligible annotation for filtered-out camps."""
    prof = item.profile
    group_gap = max(0, prof.min_group_size - prof.enrolled_count)
    fillable = max(0, min(party_size, prof.remaining_seats))
    return CutoffBoostedCamp(
        estimated=item,
        window_status=window_status,
        eligible=False,
        seconds_to_cutoff=round(prof.cutoff_epoch - now_epoch, 2),
        party_size=party_size,
        group_gap=group_gap,
        fillable_by_party=fillable,
        group_formed=group_gap <= 0,
        near_group_eligible=False,
        seats_can_fill_gap=False,
        flow_risk=0.0,
        urgency_boost=0.0,
        near_group_boost=0.0,
        scarcity_boost=0.0,
        formed_group_boost=0.0,
        flow_risk_penalty=0.0,
        total_boost=0.0,
        boosted_score=0.0 if zero_score else item.estimator_score,
        config_hash=config_hash,
    )


def evaluate_cutoff_window(
    item: ParentClickEstimateItem,
    now_epoch: float,
    config: CutoffTimerConfig,
    config_hash: str,
    party_size: int = 1,
) -> CutoffBoostedCamp:
    """Evaluate [open_epoch, cutoff_epoch) membership and compute urgency boost."""
    safe_party = max(1, int(party_size))
    prof = item.profile
    if now_epoch < prof.open_epoch:
        return _excluded_item(item, now_epoch, config_hash, "not_open", safe_party, zero_score=False)

    # Half-open boundary: now_epoch == cutoff_epoch is strictly expired.
    if now_epoch >= prof.cutoff_epoch:
        return _excluded_item(item, now_epoch, config_hash, "expired", safe_party, zero_score=True)

    if prof.remaining_seats <= 0:
        return _excluded_item(item, now_epoch, config_hash, "sold_out", safe_party, zero_score=True)

    # A family order needs enough remaining seats for every child in the party; camps that
    # cannot host the whole party are not bookable and must never receive urgency uplift.
    if prof.remaining_seats < safe_party:
        return _excluded_item(
            item, now_epoch, config_hash, "insufficient_party_seats", safe_party, zero_score=True
        )

    seconds_remaining = prof.cutoff_epoch - now_epoch
    horizon = max(60.0, float(config.urgent_horizon_sec))
    urgency_boost = 0.0
    if seconds_remaining <= horizon:
        urgency_ratio = max(0.0, min(1.0, 1.0 - (seconds_remaining / horizon)))
        urgency_boost = config.max_urgency_boost * urgency_ratio

    # Group-gap economics: how many seats the camp still needs, and how many this order
    # can actually contribute given the remaining inventory.
    group_gap = max(0, prof.min_group_size - prof.enrolled_count)
    fillable_by_party = max(0, min(safe_party, prof.remaining_seats))
    group_formed = group_gap <= 0
    seats_can_fill_gap = group_gap == 0 or fillable_by_party >= group_gap

    # Near-group exposure only counts when the remaining seats can actually close the gap.
    near_gap_limit = max(0, int(config.near_group_gap))
    near_group_eligible = (
        not group_formed and 0 < group_gap <= near_gap_limit and seats_can_fill_gap
    )
    near_group_boost = config.near_group_boost if near_group_eligible else 0.0

    # Scarcity is a ranking signal only when the tight inventory can still form the group;
    # a camp short of fillable seats must not get a scarcity-driven rush to the top.
    scarcity_boost = 0.0
    if seats_can_fill_gap and prof.remaining_seats <= max(1, int(config.low_seat_threshold)):
        denom = float(max(2, int(config.low_seat_threshold) + 1))
        scarcity_boost = 0.05 * max(0.0, 1.0 - float(prof.remaining_seats) / denom)

    # Already-formed camps get a deterministic fulfillment boost: they carry no refund risk.
    formed_group_boost = float(config.formed_group_boost) if group_formed else 0.0

    # Flow (group-failure) risk: unformed camps that cannot close their gap before cutoff.
    # The risk rises with the unfillable share of the gap and with cutoff urgency.
    flow_risk = 0.0
    if not group_formed and group_gap > 0:
        unfillable_ratio = max(0.0, (group_gap - fillable_by_party) / float(group_gap))
        urgency_factor = 1.0
        if seconds_remaining <= horizon:
            urgency_factor = 1.0 - max(0.0, min(1.0, seconds_remaining / horizon))
        flow_risk = round(unfillable_ratio * (0.6 + 0.4 * urgency_factor), 6)
    flow_risk_penalty = float(config.max_flow_risk_penalty) * flow_risk

    # OOD-rejected camps cannot receive aggressive urgency uplift (safety).
    if item.ood_rejected:
        urgency_boost *= 0.25
        near_group_boost *= 0.25
        scarcity_boost *= 0.25
        formed_group_boost *= 0.25

    total_boost = (
        urgency_boost
        + near_group_boost
        + scarcity_boost
        + formed_group_boost
        - flow_risk_penalty
    )
    boosted_score = item.estimator_score + total_boost
    return CutoffBoostedCamp(
        estimated=item,
        window_status="active",
        eligible=True,
        seconds_to_cutoff=round(seconds_remaining, 2),
        party_size=safe_party,
        group_gap=group_gap,
        fillable_by_party=fillable_by_party,
        group_formed=group_formed,
        near_group_eligible=near_group_eligible,
        seats_can_fill_gap=seats_can_fill_gap,
        flow_risk=flow_risk,
        urgency_boost=round(urgency_boost, 6),
        near_group_boost=round(near_group_boost, 6),
        scarcity_boost=round(scarcity_boost, 6),
        formed_group_boost=round(formed_group_boost, 6),
        flow_risk_penalty=round(flow_risk_penalty, 6),
        total_boost=round(total_boost, 6),
        boosted_score=round(boosted_score, 6),
        config_hash=config_hash,
    )

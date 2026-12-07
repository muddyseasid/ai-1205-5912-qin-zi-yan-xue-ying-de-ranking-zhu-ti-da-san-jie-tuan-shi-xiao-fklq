"""Regression tests for flow-risk-adjusted subject weights and quota invalidation."""

from __future__ import annotations

import unittest

from study_camp_rank.camp_profile_encoder import CampProfileEncoderService
from study_camp_rank.cutoff_boost_timer import CutoffBoostTimerService
from study_camp_rank.group_seat_conserver import (
    GroupSeatConserverService,
    SeatConserverConfig,
)
from study_camp_rank.parent_click_estimator import ParentClickEstimatorService


def _camp(camp_id, subject, remaining_seats, min_group_size, enrolled_count):
    return {
        "camp_id": camp_id,
        "subject_theme": subject,
        "age_band": "7-9",
        "remaining_seats": remaining_seats,
        "min_group_size": min_group_size,
        "enrolled_count": enrolled_count,
        "open_ts": "2026-12-01T00:00:00Z",
        "cutoff_ts": "2026-12-05T10:30:00Z",
    }


class TestFlowRiskSubjectWeights(unittest.TestCase):
    """Flow (group-failure) risk must discount theme weights before quota allocation."""

    def setUp(self) -> None:
        self.encoder = CampProfileEncoderService()
        self.estimator = ParentClickEstimatorService()
        self.timer = CutoffBoostTimerService()
        self.session = self.encoder.encode_session(
            {"session_id": "S-RISK", "query_now_ts": "2026-12-05T10:00:00Z", "slate_size": 6}
        )

    def _cutoff(self, camps, party_size=1):
        session = self.encoder.encode_session(
            {
                "session_id": "S-RISK",
                "query_now_ts": "2026-12-05T10:00:00Z",
                "slate_size": 6,
                "party_size": party_size,
            }
        )
        encoded = self.encoder.encode_catalog(camps)
        estimated = self.estimator.estimate(encoded, session)
        return session, self.timer.evaluate_batch(estimated, session)

    def test_high_risk_subject_gets_lower_weight_and_quota(self) -> None:
        """A subject whose camps cannot close their gap is discounted vs. formed subjects."""
        conserver = GroupSeatConserverService(
            config=SeatConserverConfig(
                default_max_cap=6,
                flow_risk_weight_sensitivity=0.9,
                config_hash="risk-v1",
            )
        )
        # Astronomy: formed camps (zero flow risk). Marine: gap of 3 but only 1 seat each.
        camps = [
            _camp("AST-1", "astronomy", 4, 8, 8),
            _camp("AST-2", "astronomy", 4, 8, 8),
            _camp("AST-3", "astronomy", 4, 8, 8),
            _camp("AST-4", "astronomy", 4, 8, 8),
            _camp("ME-1", "marine_ecology", 1, 10, 7),
            _camp("ME-2", "marine_ecology", 1, 10, 7),
        ]
        session, cutoff = self._cutoff(camps)
        plan = conserver.plan_quotas(cutoff, session)
        by_subj = {a.subject_theme: a for a in plan.allocations}
        self.assertGreater(by_subj["marine_ecology"].flow_risk, 0.0)
        self.assertEqual(by_subj["astronomy"].flow_risk, 0.0)
        self.assertLess(
            by_subj["marine_ecology"].risk_adjusted_weight,
            by_subj["astronomy"].risk_adjusted_weight,
        )
        self.assertGreater(
            plan.allocated_by_subject["astronomy"],
            plan.allocated_by_subject["marine_ecology"],
        )
        self.assertTrue(conserver.verify_conservation(plan))

    def test_quota_conservation_still_holds_with_risk_adjustment(self) -> None:
        """Risk weighting never breaks strict slot conservation."""
        conserver = GroupSeatConserverService()
        camps = [
            _camp(f"AST-{i}", "astronomy", 1, 10, 7) for i in range(3)
        ] + [
            _camp(f"NH-{i}", "natural_history", 4, 8, 8) for i in range(3)
        ]
        session, cutoff = self._cutoff(camps)
        plan = conserver.plan_quotas(cutoff, session)
        self.assertTrue(plan.quota_conserved)
        self.assertEqual(plan.actual_allocated_total, plan.target_allocated_total)

    def test_broadcast_updates_hash_and_invalidates_quota_plan(self) -> None:
        """A new config_hash stamps quota plans so old scatter layouts cannot be reused."""
        conserver = GroupSeatConserverService(
            config=SeatConserverConfig(config_hash="hash-a")
        )
        camps = [_camp("AST-1", "astronomy", 4, 8, 8), _camp("ME-1", "marine_ecology", 4, 8, 8)]
        session, cutoff = self._cutoff(camps)
        plan_a = conserver.plan_quotas(cutoff, session)
        self.assertEqual(plan_a.config_hash, "hash-a")

        conserver.apply_strategy_config(
            "hash-b",
            {"subject_weights": {"marine_ecology": 0.95}, "flow_risk_weight_sensitivity": 0.8},
        )
        self.assertEqual(conserver.config_hash, "hash-b")
        plan_b = conserver.plan_quotas(cutoff, session)
        self.assertEqual(plan_b.config_hash, "hash-b")
        self.assertAlmostEqual(conserver.config.flow_risk_weight_sensitivity, 0.8, places=4)


if __name__ == "__main__":
    unittest.main()

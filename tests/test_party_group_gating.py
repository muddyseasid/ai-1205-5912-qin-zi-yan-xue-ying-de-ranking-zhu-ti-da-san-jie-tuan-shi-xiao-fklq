"""Regression tests for party-size booking, group-formation gating, and flow risk."""

from __future__ import annotations

import unittest

from study_camp_rank.camp_profile_encoder import CampProfileEncoderService
from study_camp_rank.cutoff_boost_timer import (
    CutoffBoostTimerService,
    CutoffTimerConfig,
)
from study_camp_rank.parent_click_estimator import ParentClickEstimatorService


def _camp(
    camp_id: str,
    remaining_seats: int,
    min_group_size: int,
    enrolled_count: int,
    subject: str = "astronomy",
    cutoff_ts: str = "2026-12-05T11:30:00Z",
) -> dict:
    return {
        "camp_id": camp_id,
        "subject_theme": subject,
        "remaining_seats": remaining_seats,
        "min_group_size": min_group_size,
        "enrolled_count": enrolled_count,
        "open_ts": "2026-12-01T00:00:00Z",
        "cutoff_ts": cutoff_ts,
    }


class TestPartySizeAndGroupGating(unittest.TestCase):
    """Family orders must fit whole parties and only fillable group gaps earn boosts."""

    def setUp(self) -> None:
        self.encoder = CampProfileEncoderService()
        self.estimator = ParentClickEstimatorService()
        self.timer = CutoffBoostTimerService(
            config=CutoffTimerConfig(near_group_gap=2),
            config_hash="party-v1",
        )

    def _evaluate(self, camps, party_size: int = 1):
        session = self.encoder.encode_session(
            {
                "session_id": "S-PARTY",
                "query_now_ts": "2026-12-05T10:00:00Z",
                "party_size": party_size,
            }
        )
        self.assertEqual(session.party_size, party_size)
        encoded = self.encoder.encode_catalog(camps)
        estimated = self.estimator.estimate(encoded, session)
        return session, self.timer.evaluate_batch(estimated, session)

    def test_party_larger_than_remaining_seats_is_excluded(self) -> None:
        """A 3-child family cannot book a camp with only 2 seats and gets no urgency boost."""
        _, batch = self._evaluate(
            [_camp("TIGHT", remaining_seats=2, min_group_size=10, enrolled_count=8)],
            party_size=3,
        )
        self.assertEqual(len(batch.eligible_items), 0)
        excluded = batch.excluded_items[0]
        self.assertEqual(excluded.window_status, "insufficient_party_seats")
        self.assertEqual(excluded.total_boost, 0.0)
        self.assertEqual(excluded.party_size, 3)
        self.assertEqual(excluded.fillable_by_party, 2)

    def test_single_child_still_eligible_when_party_fits(self) -> None:
        """The same 2-seat camp stays bookable for a one-child order."""
        _, batch = self._evaluate(
            [_camp("TIGHT", remaining_seats=2, min_group_size=10, enrolled_count=8)],
            party_size=1,
        )
        self.assertEqual({c.camp_id for c in batch.eligible_items}, {"TIGHT"})

    def test_near_group_boost_denied_when_seats_cannot_fill_gap(self) -> None:
        """Gap of 2 with only 1 seat left must not receive near-group or scarcity boost."""
        _, batch = self._evaluate(
            [_camp("UNFILLABLE", remaining_seats=1, min_group_size=10, enrolled_count=8)],
            party_size=1,
        )
        item = batch.eligible_items[0]
        self.assertEqual(item.group_gap, 2)
        self.assertFalse(item.seats_can_fill_gap)
        self.assertFalse(item.near_group_eligible)
        self.assertEqual(item.near_group_boost, 0.0)
        self.assertEqual(item.scarcity_boost, 0.0)
        # Urgency alone may remain, but the formation-driven rushes are stripped.
        self.assertGreater(item.flow_risk, 0.0)
        self.assertGreater(item.flow_risk_penalty, 0.0)

    def test_near_group_boost_granted_when_party_closes_gap(self) -> None:
        """A 2-child party filling a 2-seat gap makes the camp near-group eligible."""
        _, batch = self._evaluate(
            [_camp("FILLABLE", remaining_seats=2, min_group_size=10, enrolled_count=8)],
            party_size=2,
        )
        item = batch.eligible_items[0]
        self.assertTrue(item.seats_can_fill_gap)
        self.assertTrue(item.near_group_eligible)
        self.assertGreater(item.near_group_boost, 0.0)
        self.assertGreater(item.scarcity_boost, 0.0)
        self.assertEqual(item.flow_risk, 0.0)
        self.assertEqual(item.flow_risk_penalty, 0.0)

    def test_formed_camp_receives_fulfillment_boost_and_outranks_unformed(self) -> None:
        """Already-formed camps earn formed_group_boost and sort ahead of unformed camps."""
        _, batch = self._evaluate(
            [
                _camp("FORMED", remaining_seats=4, min_group_size=8, enrolled_count=8),
                _camp(
                    "UNFORMED",
                    remaining_seats=2,
                    min_group_size=10,
                    enrolled_count=8,
                    cutoff_ts="2026-12-05T10:30:00Z",
                ),
            ],
            party_size=1,
        )
        by_id = {c.camp_id: c for c in batch.eligible_items}
        self.assertTrue(by_id["FORMED"].group_formed)
        self.assertGreater(by_id["FORMED"].formed_group_boost, 0.0)
        self.assertFalse(by_id["UNFORMED"].group_formed)
        self.assertEqual(batch.eligible_items[0].camp_id, "FORMED")

    def test_distortion_scenario_two_short_one_seat_does_not_top_ranking(self) -> None:
        """The reported distortion: 2 seats short but 1 left cannot overtake a formed camp."""
        _, batch = self._evaluate(
            [
                _camp("HEALTHY-FORMED", remaining_seats=5, min_group_size=8, enrolled_count=8),
                _camp(
                    "DISTORTED",
                    remaining_seats=1,
                    min_group_size=10,
                    enrolled_count=8,
                    cutoff_ts="2026-12-05T10:10:00Z",
                ),
            ],
            party_size=1,
        )
        ranking = [c.camp_id for c in batch.eligible_items]
        self.assertEqual(ranking[0], "HEALTHY-FORMED")
        distorted = next(c for c in batch.eligible_items if c.camp_id == "DISTORTED")
        self.assertEqual(distorted.near_group_boost, 0.0)
        self.assertEqual(distorted.scarcity_boost, 0.0)


if __name__ == "__main__":
    unittest.main()

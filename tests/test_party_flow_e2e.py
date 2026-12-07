"""End-to-end regression for family-party gating and weight-broadcast invalidation."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from study_camp_rank.camp_strategy_store import StrategyPublishRequest
from study_camp_rank.cli import CampRerankRuntime


def _camp(camp_id, subject, remaining_seats, min_group_size, enrolled_count, cutoff_ts):
    return {
        "camp_id": camp_id,
        "title": camp_id,
        "subject_theme": subject,
        "age_band": "7-9",
        "remaining_seats": remaining_seats,
        "min_group_size": min_group_size,
        "enrolled_count": enrolled_count,
        "open_ts": "2026-12-01T00:00:00Z",
        "cutoff_ts": cutoff_ts,
    }


class TestPartyAndWeightBroadcastEndToEnd(unittest.TestCase):
    """The wired runtime must enforce party gating and invalidate quotas/scatter on republish."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "party_e2e.db"
        self.runtime = CampRerankRuntime(db_path=self.db_path)
        self.camps = [
            _camp("FORMED-AST", "astronomy", 5, 8, 8, "2026-12-05T15:00:00Z"),
            _camp("TWO-SHORT-ONE-SEAT", "marine_ecology", 1, 10, 8, "2026-12-05T10:20:00Z"),
            _camp("FAMILY-FIT", "natural_history", 4, 10, 8, "2026-12-05T12:00:00Z"),
            _camp("FAMILY-UNFIT", "field_robotics", 2, 10, 8, "2026-12-05T12:30:00Z"),
        ]

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_party_gating_excludes_unfit_camp_from_ranked_slate(self) -> None:
        """A 3-child party drops the 2-seat camp and surfaces the status in audit summaries."""
        result = self.runtime.rerank(
            raw_camps=self.camps,
            raw_session={
                "session_id": "SES-FAMILY",
                "query_now_ts": "2026-12-05T10:00:00Z",
                "slate_size": 6,
                "party_size": 3,
            },
        )
        ranked_ids = {slot["camp_id"] for slot in result["ranked_slots"]}
        self.assertNotIn("FAMILY-UNFIT", ranked_ids)
        self.assertIn("FAMILY-FIT", ranked_ids)
        statuses = {item["camp_id"]: item["window_status"] for item in result["excluded_summaries"]}
        self.assertEqual(statuses["FAMILY-UNFIT"], "insufficient_party_seats")
        for slot in result["ranked_slots"]:
            self.assertEqual(slot["party_size"], 3)
            self.assertGreaterEqual(slot["remaining_seats"], 3)

    def test_distorted_camp_kept_but_not_boosted_to_top(self) -> None:
        """The 1-seat/2-short camp stays eligible for one child but cannot take rank one."""
        result = self.runtime.rerank(
            raw_camps=self.camps,
            raw_session={
                "session_id": "SES-SOLO",
                "query_now_ts": "2026-12-05T10:00:00Z",
                "slate_size": 4,
                "party_size": 1,
            },
        )
        ranked = result["ranked_slots"]
        self.assertEqual(ranked[0]["camp_id"], "FORMED-AST")
        distorted = next(s for s in ranked if s["camp_id"] == "TWO-SHORT-ONE-SEAT")
        self.assertEqual(distorted["near_group_boost"], 0.0)
        self.assertEqual(distorted["scarcity_boost"], 0.0)
        self.assertGreater(distorted["flow_risk"], 0.0)

    def test_weight_republish_changes_quota_hash_and_rebuilds_scatter(self) -> None:
        """Republishing seat_conserver weights stamps a new hash and busts the scatter cache."""
        session = {
            "session_id": "SES-HASH",
            "query_now_ts": "2026-12-05T10:00:00Z",
            "slate_size": 4,
        }
        before = self.runtime.rerank(raw_camps=self.camps, raw_session=dict(session))
        old_hash = before["config_hash"]
        self.assertEqual(before["quota_plan"]["config_hash"], old_hash)
        self.assertEqual(self.runtime.scatter_guard.cache_size, 1)

        active = self.runtime.strategy_store.get_active_strategy()
        self.runtime.strategy_store.publish_strategy(
            StrategyPublishRequest(
                expected_version=active.revision,
                strategy_name="weight_rebalance_v2",
                params={"seat_conserver": {"subject_weights": {"astronomy": 0.6}}},
            )
        )
        after = self.runtime.rerank(raw_camps=self.camps, raw_session=dict(session))
        self.assertNotEqual(after["config_hash"], old_hash)
        self.assertEqual(after["quota_plan"]["config_hash"], after["config_hash"])
        self.assertEqual(self.runtime.seat_conserver.config_hash, after["config_hash"])

        # Re-running the identical request under the new hash rebuilds the scatter layout
        # (miss) and then memoizes it (hit), proving the old-hash layout was discarded.
        self.runtime.scatter_guard._slate_cache.clear()
        encoded = self.runtime.encoder.encode_catalog(self.camps)
        normalized_session = self.runtime.encoder.encode_session(dict(session))
        cutoff = self.runtime.cutoff_timer.evaluate_batch(
            self.runtime.estimator.estimate(encoded, normalized_session),
            normalized_session,
        )
        quota = self.runtime.seat_conserver.plan_quotas(cutoff, normalized_session)
        first = self.runtime.scatter_guard.rerank(cutoff, quota)
        second = self.runtime.scatter_guard.rerank(cutoff, quota)
        self.assertFalse(first.cache_hit)
        self.assertTrue(second.cache_hit)
        self.assertEqual(first.config_hash, after["config_hash"])


if __name__ == "__main__":
    unittest.main()

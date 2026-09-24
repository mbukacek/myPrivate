"""Tests for support_week_dst_model.py — pure logic, no network."""
import unittest

from support_week_dst_model import compute_week_dst_points


def _real_league_points_by_abbr() -> dict:
    # This league's actual D/ST-relevant scoring rules, pulled live 2026-09-09 (a subset of
    # scoring_models_year.xlsx's league_scoring_rules — see support_week_dst_model.py's docstring).
    return {
        'PA0': 5.0, 'PA1': 4.0, 'PA7': 3.0, 'PA14': 1.0, 'PA18': 0.5, 'PA28': -1.0, 'PA35': -3.0, 'PA46': -5.0,
        'YA199': 3.0, 'YA299': 2.0, 'YA399': -1.0, 'YA449': -3.0, 'YA499': -5.0, 'YA549': -6.0, 'YA550': -7.0,
        'SK': 1.0, 'INT': 2.0, 'FR': 2.0, 'SF': 2.0, 'BLKK': 2.0, 'PRTD': 6.0, 'KR': 0.1, 'PR': 0.1,
    }


class ComputeWeekDstPointsTests(unittest.TestCase):
    def test_applies_real_league_point_values_to_a_real_breakdown(self):
        # Broncos D/ST, week 1 (real pull 2026-09-09)
        week_breakdown = {
            'defensive0PointsAllowed': 0.1, 'defensive7To13PointsAllowed': 0.3,
            'defensiveSacks': 2.5, 'defensiveInterceptions': 0.8, 'defensiveFumbles': 0.5,
            'defensivePlusSpecialTeamsTouchdowns': 0.15, 'defensiveTotalTackles': 45.0,  # unmapped, ignored
        }
        points = compute_week_dst_points(week_breakdown, _real_league_points_by_abbr())
        expected = 0.1 * 5.0 + 0.3 * 3.0 + 2.5 * 1.0 + 0.8 * 2.0 + 0.5 * 2.0 + 0.15 * 6.0
        self.assertAlmostEqual(points, expected)

    def test_under_100_yards_allowed_band_is_scored(self):
        # Regression (found 2026-09-14): this league DOES score YA100 (+5.0), and ESPN's
        # breakdown does carry 'defensiveLessThan100YardsAllowed' (seen in week 1 actuals) — the
        # band was left unmapped on the wrong assumption that ESPN never publishes it.
        points_by_abbr = {**_real_league_points_by_abbr(), 'YA100': 5.0}
        points = compute_week_dst_points({'defensiveLessThan100YardsAllowed': 0.05}, points_by_abbr)
        self.assertAlmostEqual(points, 0.05 * 5.0)

    def test_unmapped_fields_contribute_nothing(self):
        points = compute_week_dst_points({'defensiveTotalTackles': 100.0, 'defensivePassesDefensed': 5.0}, _real_league_points_by_abbr())
        self.assertEqual(points, 0.0)

    def test_missing_rule_in_settings_contributes_zero_not_an_error(self):
        points = compute_week_dst_points({'defensiveSacks': 3.0}, {})
        self.assertEqual(points, 0.0)

    def test_does_not_double_count_touchdowns_across_individual_and_consolidated_fields(self):
        # A breakdown carrying BOTH the consolidated field and an individual return-TD field
        # (interceptionReturnTouchdowns) should only score the consolidated one — the individual
        # field isn't in DST_COUNTING_STAT_TO_ABBR at all, by design (see module docstring).
        week_breakdown = {'defensivePlusSpecialTeamsTouchdowns': 0.2, 'interceptionReturnTouchdowns': 0.2}
        points = compute_week_dst_points(week_breakdown, _real_league_points_by_abbr())
        self.assertAlmostEqual(points, 0.2 * 6.0)


if __name__ == '__main__':
    unittest.main()

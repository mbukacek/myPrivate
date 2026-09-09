"""Tests for support_week_ctp_model.py — pure logic, no network."""
import unittest

import pandas as pd

from support_week_ctp_model import build_week_ctp_rows, build_week_kicker_dst_rows, compute_week_core_pts


class ComputeWeekCorePtsTests(unittest.TestCase):
    def test_qb_uses_score_qb_core(self):
        row = pd.Series({
            'pos': 'QB', 'proj_pass_yd': 250.0, 'proj_pass_td': 2.0, 'proj_interceptions': 1.0,
            'proj_sacks': 2.0, 'proj_rush_yd': 20.0, 'proj_rush_td': 0.0,
        })
        # .05*250 + 6*2 - 2*1 - 1*2 + .1*20 + 6*0 = 12.5+12-2-2+2 = 22.5
        self.assertAlmostEqual(compute_week_core_pts(row), 22.5)

    def test_skill_position_uses_score_skill_core(self):
        row = pd.Series({'pos': 'WR', 'proj_rush_yd': 0.0, 'proj_rec_yd': 100.0, 'proj_rush_td': 0.0, 'proj_rec_td': 1.0})
        # .1*100 + 6*1 = 16.0
        self.assertAlmostEqual(compute_week_core_pts(row), 16.0)

    def test_missing_metrics_default_to_zero_not_an_error(self):
        row = pd.Series({'pos': 'RB', 'proj_rush_yd': None, 'proj_rec_yd': None, 'proj_rush_td': None, 'proj_rec_td': None})
        self.assertEqual(compute_week_core_pts(row), 0.0)

    def test_a_stat_that_pandas_upcast_to_nan_scores_as_zero_not_nan(self):
        # Regression (found 2026-09-09, live): stacking a None-valued row next to a real-valued
        # one in a DataFrame upcasts that whole column to float64, turning None into NaN — which
        # `value or 0.0` does NOT catch (NaN is truthy). This silently NaN'd out DeVonta Smith's
        # (no rushing line) whole week_core. Two rows, not one, is the point — it's what actually
        # reproduces the upcast.
        two_row_df = pd.DataFrame([
            {'pos': 'RB', 'proj_rush_yd': 50.0, 'proj_rec_yd': 0.0, 'proj_rush_td': 1.0, 'proj_rec_td': 0.0},
            {'pos': 'WR', 'proj_rush_yd': None, 'proj_rec_yd': 68.0, 'proj_rush_td': None, 'proj_rec_td': 0.0},
        ])
        pure_receiver_row = two_row_df.iloc[1]
        self.assertTrue(pd.isna(pure_receiver_row['proj_rush_yd']))  # confirms the upcast happened

        self.assertAlmostEqual(compute_week_core_pts(pure_receiver_row), 6.8)  # .1*68


class BuildWeekCtpRowsTests(unittest.TestCase):
    def test_combines_core_and_live_fumble_points(self):
        week_proj_current = pd.DataFrame([{
            'player_id': '1', 'player_name': 'Puka Nacua', 'pos': 'WR', 'team': 'CzechMate', 'nfl_team': 'LAR',
            'week': 1, 'proj_rush_yd': 0.0, 'proj_rec_yd': 100.0, 'proj_rush_td': 0.0, 'proj_rec_td': 1.0,
            'proj_fumbles_lost': 0.5, 'source_data_as_of': '2026-09-09',
        }])
        result = build_week_ctp_rows(week_proj_current, fumble_point_value=-2.0, return_point_rates=(0.1, 6.0), as_of_date='2026-09-09')
        self.assertEqual(len(result), 1)
        row = result.iloc[0]
        self.assertAlmostEqual(row['week_core'], 16.0)
        self.assertAlmostEqual(row['week_fumble_pts'], -1.0)
        self.assertAlmostEqual(row['week_return_pts'], 0.0)
        self.assertAlmostEqual(row['week_ctp'], 15.0)
        self.assertEqual(row['quality'], 'WEEK_CTP_CORE_ONLY')

    def test_scores_live_return_production_at_the_leagues_real_rates(self):
        # KaVontae Turpin, week 1 scale — see support_offense_model.py's own regression test for
        # the season-level version of this same fix.
        week_proj_current = pd.DataFrame([{
            'player_id': '3676833', 'player_name': 'KaVontae Turpin', 'pos': 'WR', 'team': 'CzechMate', 'nfl_team': 'DAL',
            'week': 1, 'proj_rush_yd': 0.0, 'proj_rec_yd': 0.0, 'proj_rush_td': 0.0, 'proj_rec_td': 0.0,
            'proj_fumbles_lost': 0.0, 'proj_return_yd': 120.0, 'proj_return_td': 0.03, 'source_data_as_of': '2026-09-09',
        }])
        result = build_week_ctp_rows(week_proj_current, fumble_point_value=-2.0, return_point_rates=(0.1, 6.0), as_of_date='2026-09-09')
        row = result.iloc[0]
        # 120*0.1 + 0.03*6.0 = 12.0 + 0.18 = 12.18
        self.assertAlmostEqual(row['week_return_pts'], 12.18)
        self.assertAlmostEqual(row['week_ctp'], 12.18)

    def test_non_offense_positions_are_excluded(self):
        week_proj_current = pd.DataFrame([
            {'player_id': '1', 'player_name': 'Some Kicker', 'pos': 'K', 'team': 'CzechMate', 'nfl_team': 'HOU',
             'week': 1, 'proj_rush_yd': None, 'proj_rec_yd': None, 'proj_rush_td': None, 'proj_rec_td': None,
             'proj_fumbles_lost': None, 'source_data_as_of': '2026-09-09'},
        ])
        result = build_week_ctp_rows(week_proj_current, fumble_point_value=-2.0, return_point_rates=(0.1, 6.0), as_of_date='2026-09-09')
        self.assertEqual(len(result), 0)


class BuildWeekKickerDstRowsTests(unittest.TestCase):
    def _points_by_abbr(self) -> dict:
        return {'FG0': 2.0, 'PAT': 1.0, 'PA0': 5.0, 'SK': 1.0}

    def test_scores_a_kicker_row(self):
        raw_week_scores = pd.DataFrame([{
            'player_id': '1', 'player_name': 'Some Kicker', 'pos': 'K', 'team': 'CzechMate', 'nfl_team': 'HOU',
            'madeFieldGoalsFromUnder40': 1.0, 'madeExtraPoints': 2.0,
        }])
        result = build_week_kicker_dst_rows(raw_week_scores, week=1, points_by_abbr=self._points_by_abbr(), source_data_as_of='2026-09-09', as_of_date='2026-09-09')
        self.assertEqual(len(result), 1)
        row = result.iloc[0]
        self.assertAlmostEqual(row['week_ctp'], 1.0 * 2.0 + 2.0 * 1.0)
        self.assertEqual(row['quality'], 'WEEK_K_ESPN_BREAKDOWN')
        self.assertEqual(row['week'], 1)

    def test_scores_a_dst_row(self):
        raw_week_scores = pd.DataFrame([{
            'player_id': '-16034', 'player_name': 'Texans D/ST', 'pos': 'D/ST', 'team': 'CzechMate', 'nfl_team': 'HOU',
            'defensive0PointsAllowed': 0.2, 'defensiveSacks': 3.0,
        }])
        result = build_week_kicker_dst_rows(raw_week_scores, week=1, points_by_abbr=self._points_by_abbr(), source_data_as_of='2026-09-09', as_of_date='2026-09-09')
        self.assertEqual(len(result), 1)
        row = result.iloc[0]
        self.assertAlmostEqual(row['week_ctp'], 0.2 * 5.0 + 3.0 * 1.0)
        self.assertEqual(row['quality'], 'WEEK_DST_ESPN_BREAKDOWN')

    def test_offense_rows_are_excluded(self):
        raw_week_scores = pd.DataFrame([{
            'player_id': '1', 'player_name': 'Puka Nacua', 'pos': 'WR', 'team': 'CzechMate', 'nfl_team': 'LAR',
            'receivingYards': 100.0,
        }])
        result = build_week_kicker_dst_rows(raw_week_scores, week=1, points_by_abbr=self._points_by_abbr(), source_data_as_of='2026-09-09', as_of_date='2026-09-09')
        self.assertEqual(len(result), 0)


if __name__ == '__main__':
    unittest.main()

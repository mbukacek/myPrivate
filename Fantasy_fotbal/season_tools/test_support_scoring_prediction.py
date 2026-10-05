"""Tests for support_scoring_prediction.py — pure logic, no network."""
import json
import unittest

import pandas as pd

from support_scoring_prediction import (
    build_kicker_dst_row, build_offense_row, build_prediction_rows, decompose_offense_core, get_report_columns,
    team_or_market_label,
)


def _scoring_context() -> dict:
    return {
        'fumble_point_value': -2.0, 'return_point_rates': (0.1, 6.0),
        'points_by_abbr': {'FG0': 2.0, 'PAT': 1.0, 'DEF_TD': 6.0, 'INT_TD': 6.0},
    }


class TeamOrMarketLabelTests(unittest.TestCase):
    def test_owned_player_gets_their_fantasy_team_name(self):
        self.assertEqual(team_or_market_label('CzechMate', 'ONTEAM'), 'CzechMate')

    def test_unowned_player_gets_a_friendly_status_label(self):
        self.assertEqual(team_or_market_label(None, 'FREEAGENT'), 'Free Agent')
        self.assertEqual(team_or_market_label(None, 'WAIVERS'), 'Waiver')

    def test_unknown_status_falls_back_to_raw_value_or_na(self):
        self.assertEqual(team_or_market_label(None, None), 'N/A')
        self.assertEqual(team_or_market_label(float('nan'), 'SOMETHING_NEW'), 'SOMETHING_NEW')


class DecomposeOffenseCoreTests(unittest.TestCase):
    def test_qb_passing_and_turnovers_collapse_into_other_rushing_stays_separate(self):
        parts = decompose_offense_core('QB', pass_yd=250, pass_td=2, interceptions=1, sacks=3, rush_yd=40, rush_td=1, rec_yd=0, rec_td=0)

        self.assertAlmostEqual(parts['run_Y_pts'], 4.0)
        self.assertAlmostEqual(parts['run_TD_pts'], 6.0)
        self.assertEqual(parts['rec_Y_pts'], 0.0)
        self.assertEqual(parts['rec_TD_pts'], 0.0)
        self.assertAlmostEqual(parts['other_pts'], 0.05 * 250 + 6 * 2 - 2 * 1 - 1 * 3)
        # exact decomposition: parts sum back to the whole core formula
        total = sum(parts.values())
        self.assertAlmostEqual(total, 0.05 * 250 + 6 * 2 - 2 * 1 - 1 * 3 + 0.1 * 40 + 6 * 1)

    def test_skill_position_splits_rush_and_rec_cleanly(self):
        parts = decompose_offense_core('RB', pass_yd=0, pass_td=0, interceptions=0, sacks=0, rush_yd=50, rush_td=1, rec_yd=30, rec_td=0.5)

        self.assertAlmostEqual(parts['run_Y_pts'], 5.0)
        self.assertAlmostEqual(parts['run_TD_pts'], 6.0)
        self.assertAlmostEqual(parts['rec_Y_pts'], 3.0)
        self.assertAlmostEqual(parts['rec_TD_pts'], 3.0)
        self.assertEqual(parts['other_pts'], 0.0)
        self.assertAlmostEqual(sum(parts.values()), 0.1 * (50 + 30) + 6 * (1 + 0.5))


class BuildOffenseRowTests(unittest.TestCase):
    def test_fumbles_fold_into_other_and_return_is_its_own_column(self):
        row = {
            'pos': 'RB', 'proj_rush_yd': 149.94, 'proj_rec_yd': 25.35, 'proj_rush_td': 0.47, 'proj_rec_td': 0.08,
            'proj_fumbles_lost': 0.1, 'proj_return_yd': 10.0, 'proj_return_td': 0.0,
            'raw_proj_json': json.dumps({'24': 74.97, '40': 149.94}),  # no '42' -> rec_yd falls back
        }
        result = build_offense_row(row, fumble_point_value=-2.0, return_point_rates=(0.1, 6.0))

        self.assertAlmostEqual(result['run_Y_pts'], round(0.1 * 74.97, 2))  # corrected, not the doubled 149.94
        self.assertAlmostEqual(result['rec_Y_pts'], round(0.1 * 25.35, 2))  # unaffected fallback
        self.assertAlmostEqual(result['other_pts'], round(-2.0 * 0.1, 2))  # fumbles only, no QB stats
        self.assertAlmostEqual(result['return_pt'], 1.0)


class BuildKickerDstRowTests(unittest.TestCase):
    def test_kicker_score_lands_entirely_in_other_pts(self):
        row = {'pos': 'K', 'raw_proj_json': json.dumps({'80': 1.0, '86': 2.0})}  # 80=madeFieldGoalsFromUnder40, 86=madeExtraPoints
        result = build_kicker_dst_row(row, {'FG0': 2.0, 'PAT': 1.0})

        self.assertEqual(result['rec_Y_pts'], 0.0)
        self.assertEqual(result['return_pt'], 0.0)
        self.assertGreater(result['other_pts'], 0.0)

    def test_empty_breakdown_is_all_zero(self):
        result = build_kicker_dst_row({'pos': 'D/ST', 'raw_proj_json': None}, {'DEF_TD': 6.0})
        self.assertEqual(sum(result.values()), 0.0)


class BuildPredictionRowsTests(unittest.TestCase):
    def test_end_to_end_sorted_by_week_ctp_and_columns_match_schema(self):
        pool = pd.DataFrame([
            {
                'player_id': 111, 'player_name': 'Big QB', 'pos': 'QB', 'nfl_team': 'BUF', 'opponent': 'MIA', 'injury_status': 'ACTIVE',
                'proj_pass_yd': 250, 'proj_pass_td': 2, 'proj_interceptions': 0, 'proj_sacks': 1,
                'proj_rush_yd': 20, 'proj_rush_td': 0, 'proj_fumbles_lost': 0, 'proj_return_yd': 0, 'proj_return_td': 0,
                'raw_proj_json': None, 'source_data_as_of': '2026-09-26', 'fantasy_team': 'CzechMate', 'espn_status': 'ONTEAM',
            },
            {
                'player_id': 222, 'player_name': 'Deep Bench WR', 'pos': 'WR', 'nfl_team': 'NYJ', 'opponent': 'NE', 'injury_status': 'ACTIVE',
                'proj_pass_yd': None, 'proj_pass_td': None, 'proj_interceptions': None, 'proj_sacks': None,
                'proj_rush_yd': 0, 'proj_rush_td': 0, 'proj_rec_yd': 5, 'proj_rec_td': 0, 'proj_fumbles_lost': 0,
                'proj_return_yd': 0, 'proj_return_td': 0, 'raw_proj_json': None, 'source_data_as_of': '2026-09-26',
                'fantasy_team': None, 'espn_status': 'FREEAGENT',
            },
        ])

        result = build_prediction_rows(pool, _scoring_context())

        self.assertListEqual(list(result.columns), get_report_columns() + ['player_id'])
        self.assertEqual(result.iloc[0]['player_name'], 'Big QB')  # higher week_ctp sorts first
        self.assertEqual(result.iloc[0]['team'], 'CzechMate')
        self.assertEqual(result.iloc[0]['player_id'], '111')
        self.assertEqual(result.iloc[1]['team'], 'Free Agent')
        self.assertNotIn('week', result.columns)

    def test_empty_pool_returns_empty_frame_with_schema_columns(self):
        result = build_prediction_rows(pd.DataFrame(), _scoring_context())
        self.assertListEqual(list(result.columns), get_report_columns() + ['player_id'])
        self.assertEqual(len(result), 0)


if __name__ == '__main__':
    unittest.main()

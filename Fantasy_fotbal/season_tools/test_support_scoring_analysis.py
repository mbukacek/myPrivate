"""Tests for support_scoring_analysis.py — pure logic, no network."""
import unittest

import pandas as pd

from support_scoring_analysis import build_analysis_rows, get_report_columns


class BuildAnalysisRowsTests(unittest.TestCase):
    def test_owned_and_unowned_players_get_the_right_team_label_and_opponent(self):
        week_actual_calc = pd.DataFrame([
            {'player_id': 1, 'player_name': 'Josh Allen', 'pos': 'QB', 'nfl_team': 'BUF', 'fantasy_team': 'CzechMate',
             'week': 3, 'game_state': 'final', 'pts_total': 47.8, 'pts_yardage': 20.0, 'pts_td': 24.0, 'pts_bonus': 0.0,
             'pts_turnover': 0.0, 'pts_return': 0.0, 'pts_kicking': 0.0, 'pts_dst': 0.0, 'pts_other': 3.8,
             'espn_actual_pts': 47.8, 'diff_vs_espn': 0.0, 'quality': 'MATCHES_ESPN', 'source_data_as_of': '2026-09-29'},
            {'player_id': 2, 'player_name': 'Some FA', 'pos': 'WR', 'nfl_team': 'NYJ', 'fantasy_team': None,
             'week': 3, 'game_state': 'final', 'pts_total': 5.0, 'pts_yardage': 5.0, 'pts_td': 0.0, 'pts_bonus': 0.0,
             'pts_turnover': 0.0, 'pts_return': 0.0, 'pts_kicking': 0.0, 'pts_dst': 0.0, 'pts_other': 0.0,
             'espn_actual_pts': 5.0, 'diff_vs_espn': 0.0, 'quality': 'MATCHES_ESPN', 'source_data_as_of': '2026-09-29'},
        ])
        context = {
            '1': {'opponent': 'LAC', 'espn_status': 'ONTEAM'},
            '2': {'opponent': 'NE', 'espn_status': 'FREEAGENT'},
        }

        result = build_analysis_rows(week_actual_calc, context)

        self.assertListEqual(list(result.columns), get_report_columns())
        self.assertNotIn('player_id', result.columns)
        self.assertNotIn('week', result.columns)
        by_name = result.set_index('player_name')
        self.assertEqual(by_name.loc['Josh Allen', 'team'], 'CzechMate')
        self.assertEqual(by_name.loc['Josh Allen', 'opponent'], 'LAC')
        self.assertEqual(by_name.loc['Some FA', 'team'], 'Free Agent')
        self.assertEqual(result.iloc[0]['player_name'], 'Josh Allen')  # sorted by pts_total desc

    def test_empty_input_is_a_no_op(self):
        result = build_analysis_rows(pd.DataFrame(), {})
        self.assertListEqual(list(result.columns), get_report_columns())
        self.assertEqual(len(result), 0)


if __name__ == '__main__':
    unittest.main()

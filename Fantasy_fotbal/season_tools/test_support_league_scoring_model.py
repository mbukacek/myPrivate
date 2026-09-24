"""Tests for support_league_scoring_model.py — pure logic, no network. Stat lines are real week 1
2026 ESPN pulls (2026-09-14), trimmed to the statIds that matter; expected totals are ESPN's own
published appliedTotal for that same line."""
import json
import unittest

import pandas as pd

from support_league_scoring_model import build_scoring_table, build_week_actual_calc_rows, score_stat_line, stat_category
from support_schema import get_workbook_schema


def _scoring_table() -> dict:
    # This league's real values for these statIds (mSettings pull 2026-09-14). PA35/YA449 are
    # worth 0 by default and only score through the D/ST override — exactly as ESPN stores them.
    items = pd.DataFrame([
        {'stat_id': 3, 'points': 0.05, 'points_dst': 0.05},
        {'stat_id': 4, 'points': 6.0, 'points_dst': 6.0},
        {'stat_id': 15, 'points': 0.5, 'points_dst': 0.5},
        {'stat_id': 17, 'points': 1.0, 'points_dst': 1.0},
        {'stat_id': 20, 'points': -2.0, 'points_dst': -2.0},
        {'stat_id': 24, 'points': 0.1, 'points_dst': 0.1},
        {'stat_id': 25, 'points': 6.0, 'points_dst': 6.0},
        {'stat_id': 42, 'points': 0.1, 'points_dst': 0.1},
        {'stat_id': 43, 'points': 6.0, 'points_dst': 6.0},
        {'stat_id': 45, 'points': 0.5, 'points_dst': 0.5},
        {'stat_id': 64, 'points': -1.0, 'points_dst': -1.0},
        {'stat_id': 86, 'points': 1.0, 'points_dst': 1.0},
        {'stat_id': 99, 'points': 1.0, 'points_dst': 1.0},
        {'stat_id': 114, 'points': 0.1, 'points_dst': 0.1},
        {'stat_id': 124, 'points': 0.0, 'points_dst': -3.0},
        {'stat_id': 133, 'points': 0.0, 'points_dst': -3.0},
        {'stat_id': 198, 'points': 4.0, 'points_dst': 4.0},
    ])
    return build_scoring_table(items)


def _josh_allen_week1() -> dict:
    # 334 pass yd, 2 pass TD (one 40+), 300-399 game, 23 rush yd, 2 rush TD, sacked twice;
    # '0'/'23' (attempts) aren't scored at all.
    return {'0': 29.0, '3': 334.0, '4': 2.0, '15': 1.0, '17': 1.0, '23': 6.0, '24': 23.0, '25': 2.0, '64': 2.0}


def _texans_dst_week1() -> dict:
    # 2 sacks, 36 points allowed (35-45 band), 409 yards allowed (400-449 band), 202 kick return yd;
    # '120' (points allowed count) isn't scored — only the band is.
    return {'99': 2.0, '124': 1.0, '133': 1.0, '114': 202.0, '120': 36.0}


class ScoreStatLineTests(unittest.TestCase):
    def test_qb_line_matches_espns_own_total_including_bonuses(self):
        result = score_stat_line(_josh_allen_week1(), 'QB', _scoring_table())
        self.assertAlmostEqual(result['pts_total'], 42.5)
        self.assertAlmostEqual(result['pts_yardage'], 16.7 + 2.3)
        self.assertAlmostEqual(result['pts_td'], 24.0)
        self.assertAlmostEqual(result['pts_bonus'], 1.5)
        self.assertAlmostEqual(result['pts_turnover'], -2.0)

    def test_receptions_are_not_scored_non_ppr(self):
        # Dallas Goedert: 4 rec (statId 53, no rule), 77 yd, 2 TD (one 40+) -> ESPN 20.2
        result = score_stat_line({'42': 77.0, '43': 2.0, '45': 1.0, '53': 4.0}, 'TE', _scoring_table())
        self.assertAlmostEqual(result['pts_total'], 20.2)

    def test_dst_uses_the_slot_16_override(self):
        result = score_stat_line(_texans_dst_week1(), 'D/ST', _scoring_table())
        self.assertAlmostEqual(result['pts_total'], 16.2)  # ESPN: 16.2
        self.assertAlmostEqual(result['pts_return'], 20.2)
        self.assertAlmostEqual(result['pts_dst'], 2.0 - 3.0 - 3.0)

    def test_the_same_bands_are_worthless_without_the_dst_override(self):
        # Regression guard for the 2026-09-14 reconciliation: scoring D/ST with the flat points
        # left every D/ST up to 14.5 off ESPN.
        result = score_stat_line(_texans_dst_week1(), 'WR', _scoring_table())
        self.assertAlmostEqual(result['pts_total'], 22.2)

    def test_kicker_band_stat_id_outside_espn_apis_name_map_still_scores(self):
        # Ka'imi Fairbairn: statId 198 (FG made 50-59) has no name in espn_api's PLAYER_STATS_MAP;
        # 74 (made 50+) is a stat ESPN tracks but this league doesn't score. ESPN: 8.0
        result = score_stat_line({'198': 1.0, '74': 1.0, '86': 4.0}, 'K', _scoring_table())
        self.assertAlmostEqual(result['pts_total'], 8.0)
        self.assertAlmostEqual(result['pts_kicking'], 8.0)

    def test_missing_values_are_skipped_not_propagated_as_nan(self):
        result = score_stat_line({'42': float('nan'), '43': 1.0}, 'WR', _scoring_table())
        self.assertAlmostEqual(result['pts_total'], 6.0)


class StatCategoryTests(unittest.TestCase):
    def test_representative_stat_ids(self):
        self.assertEqual(stat_category(3), 'yardage')
        self.assertEqual(stat_category(43), 'td')
        self.assertEqual(stat_category(56), 'bonus')
        self.assertEqual(stat_category(72), 'turnover')
        self.assertEqual(stat_category(115), 'return')
        self.assertEqual(stat_category(201), 'kicking')
        self.assertEqual(stat_category(130), 'dst')
        self.assertEqual(stat_category(44), 'other')  # 2-pt conversion


class BuildWeekActualCalcRowsTests(unittest.TestCase):
    def _stats_row(self, player_id, name, pos, stats):
        return {
            'player_id': player_id, 'player_name': name, 'pos': pos, 'nfl_team': 'BUF', 'fantasy_team': 'CzechMate',
            'week': 1, 'game_state': 'final', 'raw_stats_json': json.dumps(stats), 'source_data_as_of': '2026-09-14',
        }

    def test_reconciles_each_row_against_espns_total(self):
        week_stats = pd.DataFrame([
            self._stats_row('3918298', 'Josh Allen', 'QB', _josh_allen_week1()),
            self._stats_row('-16034', 'Texans D/ST', 'D/ST', _texans_dst_week1()),
            self._stats_row('999', 'Nobody', 'WR', {'42': 10.0}),
        ])
        result = build_week_actual_calc_rows(week_stats, {'3918298': 42.5, '-16034': 16.3}, _scoring_table(), '2026-09-14')

        self.assertListEqual(list(result.columns), get_workbook_schema('scoring_calc_week')['week_actual_calc']['columns'])
        by_id = result.set_index('player_id')
        self.assertEqual(by_id.loc['3918298', 'quality'], 'MATCHES_ESPN')
        self.assertEqual(by_id.loc['-16034', 'quality'], 'DIFFERS_FROM_ESPN')
        self.assertAlmostEqual(by_id.loc['-16034', 'diff_vs_espn'], -0.1)
        self.assertEqual(by_id.loc['999', 'quality'], 'NO_ESPN_TOTAL')


if __name__ == '__main__':
    unittest.main()

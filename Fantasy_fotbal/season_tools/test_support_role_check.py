import unittest

import pandas as pd

from support_role_check import (
    build_league_rates, build_player_week_history, build_returns_by_player_week, build_role_check_rows, build_team_return_volume,
    declared_roles, expected_points, opportunity_point_values, summarize_player,
)


def _points():
    return {'rush_yd': 0.1, 'rec_yd': 0.1, 'rush_td': 6.0, 'rec_td': 6.0, 'kr_yd': 0.1, 'pr_yd': 0.1, 'kr_td': 6.0, 'pr_td': 6.0}


def _rates():
    flat = {'rec_ypt': 8.0, 'rec_tdpt': 0.05, 'rush_ypc': 4.0, 'rush_tdpc': 0.03}
    return {'RB': flat, 'WR': flat, 'TE': flat, 'kr_ypr': 25.0, 'pr_ypr': 6.0}


def _game(week, **kw):
    row = {'player_id': '1', 'week': week, 'team': 'HOU', 'pts_total': 5.0, 'pts_td': 0.0, 'pts_return': 0.0, 'pts_yardage': 5.0,
           'offense_pct': 0.8, 'target_share': 0.2, 'wopr': 0.4, 'targets': 6, 'carries': 0, 'rb_carry_share': None,
           'kr_n': 0, 'kr_yds': 0, 'pr_n': 0, 'pr_yds': 0, 'team_kr_n': 3, 'team_pr_n': 2, 'missed_prev_week': False}
    row.update(kw)
    return row


class RoleCheckTest(unittest.TestCase):
    def test_point_values_read_league_rules(self):
        rules = pd.DataFrame({'rule_name': ['RY — Rushing Yards', 'REY — Receiving Yards', 'KR — Kickoff Return Yards', 'RETD — TD Reception'],
                              'value': [0.1, 0.1, 0.1, 6]})
        values = opportunity_point_values(rules)
        self.assertEqual(values['kr_yd'], 0.1)
        self.assertEqual(values['rec_td'], 6.0)
        self.assertEqual(values['pr_yd'], 0.0)   # absent rule counts 0

    def test_returns_and_team_volume_from_pbp(self):
        pbp = pd.DataFrame([
            {'week': 1, 'play_type': 'kickoff', 'posteam': 'DAL', 'defteam': 'NYG', 'kickoff_returner_player_id': 'A', 'punt_returner_player_id': None, 'return_yards': 30},
            {'week': 1, 'play_type': 'kickoff', 'posteam': 'DAL', 'defteam': 'NYG', 'kickoff_returner_player_id': None, 'punt_returner_player_id': None, 'return_yards': 0},
            {'week': 1, 'play_type': 'punt', 'posteam': 'NYG', 'defteam': 'DAL', 'kickoff_returner_player_id': None, 'punt_returner_player_id': 'A', 'return_yards': 12},
        ])
        returns = build_returns_by_player_week(pbp)
        row = returns[returns['gsis_id'] == 'A'].iloc[0]
        self.assertEqual((row['kr_n'], row['kr_yds'], row['pr_n'], row['pr_yds']), (1, 30, 1, 12))
        volume = build_team_return_volume(pbp)
        dal = volume[volume['team'] == 'DAL'].iloc[0]
        self.assertEqual((dal['team_kr_n'], dal['team_pr_n']), (1, 1))   # touchback has no returner; punt returned by defteam

    def test_league_rates_pool_sums(self):
        stats = pd.DataFrame([{'pos': 'WR', 'targets': 10, 'rec_yd': 100, 'rec_td': 1, 'rush_att': 0, 'rush_yd': 0, 'rush_td': 0},
                              {'pos': 'WR', 'targets': 30, 'rec_yd': 220, 'rec_td': 1, 'rush_att': 0, 'rush_yd': 0, 'rush_td': 0}])
        returns = pd.DataFrame([{'kr_n': 4, 'kr_yds': 100, 'pr_n': 2, 'pr_yds': 10}])
        rates = build_league_rates(stats, returns)
        self.assertAlmostEqual(rates['WR']['rec_ypt'], 8.0)
        self.assertAlmostEqual(rates['WR']['rec_tdpt'], 0.05)
        self.assertAlmostEqual(rates['kr_ypr'], 25.0)

    def test_expected_points(self):
        # 10 targets * 8 yd * 0.1 + 10 * 0.05 * 6 + 2 KR * 25 * 0.1 = 8 + 3 + 5
        self.assertAlmostEqual(expected_points('WR', 10, 0, 2, 0, _rates(), _points()), 16.0)

    def test_history_marks_missed_previous_week_and_rb_share(self):
        usage = pd.DataFrame([
            {'player_id': '1', 'gsis_id': 'g1', 'pos': 'RB', 'team': 'DAL', 'week': 1, 'offense_snaps': 30, 'st_snaps': 0, 'carries': 15, 'targets': 2, 'offense_pct': 0.6, 'target_share': 0.05, 'wopr': 0.1},
            {'player_id': '2', 'gsis_id': 'g2', 'pos': 'RB', 'team': 'DAL', 'week': 1, 'offense_snaps': 10, 'st_snaps': 5, 'carries': 5, 'targets': 0, 'offense_pct': 0.2, 'target_share': 0.0, 'wopr': 0.0},
            {'player_id': '2', 'gsis_id': 'g2', 'pos': 'RB', 'team': 'DAL', 'week': 3, 'offense_snaps': 10, 'st_snaps': 5, 'carries': 5, 'targets': 0, 'offense_pct': 0.2, 'target_share': 0.0, 'wopr': 0.0},
            {'player_id': '1', 'gsis_id': 'g1', 'pos': 'RB', 'team': 'DAL', 'week': 2, 'offense_snaps': 30, 'st_snaps': 0, 'carries': 20, 'targets': 2, 'offense_pct': 0.6, 'target_share': 0.05, 'wopr': 0.1},
        ])
        history = build_player_week_history(pd.DataFrame(), usage, pd.DataFrame(), pd.DataFrame())
        first = history[(history['player_id'] == '1') & (history['week'] == 1)].iloc[0]
        self.assertAlmostEqual(first['rb_carry_share'], 0.75)
        back = history[(history['player_id'] == '2') & (history['week'] == 3)].iloc[0]
        self.assertTrue(back['missed_prev_week'])   # DAL played week 2, player 2 did not
        self.assertFalse(first['missed_prev_week'])

    def test_declared_roles(self):
        chart = pd.DataFrame([
            {'player_id': '1', 'pos_abb': 'WR', 'pos_rank': 2}, {'player_id': '1', 'pos_abb': 'KR', 'pos_rank': 4},
            {'player_id': '2', 'pos_abb': 'KR', 'pos_rank': 1}, {'player_id': '2', 'pos_abb': 'PR', 'pos_rank': 1},
        ])
        roles = declared_roles(chart)
        self.assertEqual(roles['1']['pos_rank'], 'WR2')
        self.assertEqual(roles['1']['kr_rank'], 4)
        self.assertEqual((roles['2']['kr_rank'], roles['2']['pr_rank']), (1, 1))

    def test_td_dependent_catches_the_hutchinson_case(self):
        # Week 11 2026 regression: WR2 with snaps, but TDs in 3 straight games and ~3 offense pts without them.
        games = pd.DataFrame([
            _game(6, pts_total=6.2, pts_td=0, pts_return=5.2, targets=3),
            _game(7, pts_total=16.3, pts_td=6, pts_return=7.4, targets=6),
            _game(9, pts_total=11.7, pts_td=6, pts_return=2.8, targets=5),
            _game(10, pts_total=11.8, pts_td=6, pts_return=0.0, targets=9),
        ])
        summary = summarize_player('WR', games, {'pos_rank': 'WR2'}, _rates(), _points(), espn_proj=8.2)
        self.assertIn('TD_DEPENDENT', summary['role_flags'])
        self.assertAlmostEqual(summary['td_share_l4'], 0.59, places=2)

    def test_returner_is_not_td_dependent_and_flags_lost_return_role(self):
        games = pd.DataFrame([
            _game(8, pts_total=14.0, pts_td=6, pts_return=13.0, targets=0, kr_n=5, team_kr_n=5),
            _game(9, pts_total=12.0, pts_td=0, pts_return=12.0, targets=0, kr_n=4, team_kr_n=4),
            _game(10, pts_total=2.0, pts_td=0, pts_return=2.0, targets=1, kr_n=0, pr_n=2, team_kr_n=3, missed_prev_week=True),
        ])
        summary = summarize_player('WR', games, {'pos_rank': 'WR4', 'kr_rank': 1}, _rates(), _points())
        flags = summary['role_flags']
        self.assertIn('RETURNER', flags)
        self.assertIn('RETURN_ROLE_LOST', flags)
        self.assertIn('BACK_FROM_ABSENCE', flags)
        self.assertNotIn('TD_DEPENDENT', flags)

    def test_return_role_back_and_undeclared(self):
        games = pd.DataFrame([
            _game(9, pts_total=10.0, pts_return=10.0, kr_n=4, targets=0),
            _game(10, pts_total=1.0, pts_return=0.0, kr_n=0, targets=0),
            _game(11, pts_total=14.0, pts_return=14.0, kr_n=5, targets=0),
        ])
        flags = summarize_player('RB', games, {'pos_rank': 'RB3', 'kr_rank': 3}, _rates(), _points())['role_flags']
        self.assertIn('RETURN_ROLE_BACK', flags)
        self.assertIn('RETURN_ROLE_UNDECLARED', flags)

    def test_role_mismatch_for_wr2_without_targets_but_not_for_returner(self):
        quiet = pd.DataFrame([_game(w, target_share=0.08, targets=2) for w in (8, 9, 10)])
        self.assertIn('ROLE_MISMATCH', summarize_player('WR', quiet, {'pos_rank': 'WR2'}, _rates(), _points())['role_flags'])
        returner = pd.DataFrame([_game(w, target_share=0.08, targets=2, pts_total=15, pts_return=13, kr_n=6) for w in (8, 9, 10)])
        self.assertNotIn('ROLE_MISMATCH', summarize_player('WR', returner, {'pos_rank': 'WR2', 'kr_rank': 1}, _rates(), _points())['role_flags'])

    def test_targets_falling_and_small_sample(self):
        games = pd.DataFrame([_game(8, targets=8), _game(9, targets=9), _game(10, targets=3)])
        self.assertIn('TARGETS_FALLING', summarize_player('WR', games, {}, _rates(), _points())['role_flags'])
        one = pd.DataFrame([_game(10)])
        self.assertIn('SMALL_SAMPLE', summarize_player('WR', one, {}, _rates(), _points())['role_flags'])

    def test_rows_use_only_weeks_before_target(self):
        history = pd.DataFrame([_game(9, targets=6), _game(10, targets=6), _game(11, targets=1)])
        players = pd.DataFrame([{'player_id': '1', 'player_name': 'X', 'pos': 'WR', 'nfl_team': 'HOU'},
                                {'player_id': '9', 'player_name': 'Kicker', 'pos': 'K', 'nfl_team': 'HOU'}])
        rows = build_role_check_rows(players, history, {}, _rates(), _points(), target_week=11)
        self.assertEqual(len(rows), 1)                       # K skipped
        self.assertEqual(rows.iloc[0]['last_game_week'], 10)  # week 11 not leaked into the pre-game view
        self.assertEqual(rows.iloc[0]['targets_by_game'], '6-6')


if __name__ == '__main__':
    unittest.main()

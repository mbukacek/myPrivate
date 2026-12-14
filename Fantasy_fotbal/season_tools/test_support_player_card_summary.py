"""Tests for support_player_card_summary.py and the return helpers of support_player_card.py — pure logic."""
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from support_player_card import (
    build_identity_table, compute_roster_rank, count_remaining_games, extract_returns, get_team_by_week, reconcile_returns, return_counts,
)
from support_player_card_loader import find_future_table, select_players
from support_player_card_summary import build_summary_table, get_league_phases, get_summary_columns, get_summary_styles


def _kick(week, kind, returner, team, yards, **flags):
    row = {'week': week, 'season_type': 'REG', 'play_type': kind, 'return_team': team, 'return_yards': yards,
           'kickoff_returner_player_id': returner if kind == 'kickoff' else None,
           'punt_returner_player_id': returner if kind == 'punt' else None,
           'touchback': 0, 'kickoff_fair_catch': 0, 'punt_fair_catch': 0, 'kickoff_out_of_bounds': 0, 'punt_out_of_bounds': 0}
    row.update(flags)
    return row


class ReturnsTests(unittest.TestCase):
    def setUp(self):
        self.pbp = pd.DataFrame([
            _kick(1, 'kickoff', 'g1', 'AAA', 25), _kick(1, 'punt', 'g1', 'AAA', 8), _kick(2, 'kickoff', 'g1', 'AAA', 30),
            _kick(2, 'kickoff', 'g2', 'BBB', 20),
            _kick(1, 'kickoff', None, 'AAA', 0, touchback=1),                       # touchback: no return
            _kick(1, 'punt', 'g1', 'AAA', 0, punt_fair_catch=1),                    # fair catch: no return
            _kick(1, 'kickoff', None, 'AAA', 0, kickoff_out_of_bounds=1),           # out of bounds: no return
            _kick(1, 'punt', 'g1', 'AAA', 0),                                       # tackled on the spot: a 0-yard return
            _kick(19, 'kickoff', 'g1', 'AAA', 40, season_type='POST'),
        ])
        self.returns = extract_returns(self.pbp)

    def test_only_real_regular_season_returns_are_kept(self):
        self.assertEqual(len(self.returns), 5)
        self.assertIsNone(extract_returns(None))

    def test_counts_and_yards_by_team_and_by_returner_in_given_weeks(self):
        self.assertEqual(return_counts(self.returns, [1, 2], team='AAA'), (4, 63.0))
        self.assertEqual(return_counts(self.returns, [1], gsis_id='g1'), (3, 33.0))
        self.assertEqual(return_counts(self.returns, [3], gsis_id='g1'), (0, 0.0))
        self.assertEqual(return_counts(None, [1], team='AAA'), (None, None))

    def test_reconcile_with_weekly_stats(self):
        stats = pd.DataFrame([{'player_id': 1, 'week': 1, 'return_yd': 33}, {'player_id': 1, 'week': 2, 'return_yd': 31}])
        self.assertListEqual(reconcile_returns(self.returns, stats, '1', 'g1'), [(2, 30, 31)])


class RosterRankAndSelectionTests(unittest.TestCase):
    def setUp(self):
        def stat(player_id, name, team, pos, week, att=0, targets=0):
            return {'player_id': player_id, 'player_name': name, 'team': team, 'pos': pos, 'week': week, 'rush_att': att, 'targets': targets}
        self.stats = pd.DataFrame([
            stat(1, 'Wide One', 'AAA', 'WR', 4, targets=8), stat(2, 'Wide Two', 'AAA', 'WR', 4, targets=5), stat(3, 'Wide Three', 'AAA', 'WR', 4, targets=2),
            stat(4, 'Wide Tie', 'AAA', 'WR', 4, targets=1), stat(5, 'Other Team', 'BBB', 'WR', 4, targets=9),
            stat(6, 'Back', 'AAA', 'RB', 4, att=10), stat(7, 'Ghost', 'AAA', 'WR', 1, targets=3),
        ])
        self.usage = pd.DataFrame([
            {'player_id': 1, 'team': 'AAA', 'pos': 'WR', 'week': 4, 'offense_snaps': 60}, {'player_id': 2, 'team': 'AAA', 'pos': 'WR', 'week': 4, 'offense_snaps': 50},
            {'player_id': 3, 'team': 'AAA', 'pos': 'WR', 'week': 4, 'offense_snaps': 30}, {'player_id': 4, 'team': 'AAA', 'pos': 'WR', 'week': 4, 'offense_snaps': 30},
            {'player_id': 5, 'team': 'BBB', 'pos': 'WR', 'week': 4, 'offense_snaps': 70}, {'player_id': 6, 'team': 'AAA', 'pos': 'RB', 'week': 4, 'offense_snaps': 40},
            {'player_id': 7, 'team': 'AAA', 'pos': 'WR', 'week': 1, 'offense_snaps': 55},   # long ago: outside the last 3 games
        ])
        self.games = pd.DataFrame([{'week': w, 'home_team': 'AAA', 'away_team': 'BBB', 'game_type': 'REG', 'home_score': 1.0, 'away_score': 0.0}
                                   for w in (1, 2, 3, 4)])

    def test_rank_is_by_snaps_in_the_last_three_games_within_team_and_position(self):
        rank = lambda player_id: compute_roster_rank(self.stats, self.usage, self.games, player_id)
        self.assertEqual(rank('1'), 'WR1')
        self.assertEqual(rank('2'), 'WR2')
        self.assertEqual(rank('3'), 'WR3')        # tie on snaps with player 4 -> more touches wins
        self.assertEqual(rank('4'), 'WR4')
        self.assertEqual(rank('5'), 'WR1')        # other team
        self.assertEqual(rank('6'), 'RB1')
        self.assertEqual(rank('7'), 'WR-')        # no snaps in weeks 2-4
        self.assertEqual(rank('99'), '')

    def test_role_gets_the_return_flag(self):
        identity = pd.DataFrame([{'player_name': 'X', 'nfl_team': 'AAA', 'fantasy_team': 'T', 'fantasy_position': 'WR', 'roster_rank': 'WR3'}])
        rushing = pd.DataFrame({'week': [1, 2, 3], 'state': ['played'] * 3, 'team_total_yd': [1, 1, 1], 'team_rush_yd': [1, 1, 1], 'team_carries': [1, 1, 1],
                                'player_rush_yd': [0, 0, 0], 'player_carries': [0, 0, 0], 'player_rush_td': [0, 0, 0], 'player_carry_share': [0, 0, 0],
                                'player_vs_team_ypc': [None] * 3, 'player_vs_opp_ypc': [None] * 3})
        receiving = pd.DataFrame({'week': [1, 2, 3], 'state': ['played'] * 3, 'team_targets': [1, 1, 1], 'player_snap_pct': [0.5] * 3,
                                  'player_rec_yd': [0] * 3, 'player_rec_td': [0] * 3, 'player_targets': [1] * 3, 'player_target_share': [0.1] * 3,
                                  'player_catch_rate': [None] * 3, 'player_vs_team_ypt': [None] * 3, 'player_vs_opp_ypt': [None] * 3})
        returns = extract_returns(pd.DataFrame([_kick(2, 'punt', 'g1', 'AAA', 5)]))
        phases = {'regular': 0, 'playoff': 0, 'final': 0}
        team_by_week = {1: 'AAA', 2: 'AAA', 3: 'AAA'}
        with_return = build_summary_table(identity, rushing, receiving, returns, 'g1', team_by_week, {}, None, phases).iloc[0]
        without = build_summary_table(identity, rushing, receiving, returns, 'g2', team_by_week, {}, None, phases).iloc[0]
        self.assertEqual(with_return['roster_role'], 'WR3 - Ret')
        self.assertEqual(without['roster_role'], 'WR3')
        self.assertEqual(with_return['fantasy_position'], 'WR')

    def test_select_players_by_scope(self):
        pool = pd.DataFrame([
            {'player_id': 1, 'espn_status': 'ONTEAM', 'fantasy_team': 'CzechMate'},
            {'player_id': 2, 'espn_status': 'ONTEAM', 'fantasy_team': 'Rivals'},
            {'player_id': 3, 'espn_status': 'FREEAGENT', 'fantasy_team': None},
            {'player_id': 4, 'espn_status': 'WAIVERS', 'fantasy_team': None},
            {'player_id': 99, 'espn_status': 'FREEAGENT', 'fantasy_team': None},   # no stats this season
        ])
        pick = lambda scope: [player_id for player_id, _ in select_players(self.stats, pool, scope, 'CzechMate')]
        self.assertListEqual(pick('my_team'), ['1'])
        self.assertListEqual(sorted(pick('free')), ['3', '4'])
        self.assertEqual(len(pick('all')), 7)
        self.assertListEqual(select_players(self.stats, None, 'free', 'CzechMate'), [])
        self.assertEqual(select_players(self.stats, None, 'all', 'CzechMate')[0], ('6', 'Back'))   # sorted by name


class OwnerFromRostersTests(unittest.TestCase):
    """Regression (2026-10-06): Tetairoa McMillan (Repeaters, CAR bye in week 5) showed as 'unknown (not in ESPN pool)'
    because pool_proj_current lists only players ESPN projects for the upcoming week; the rosters are the authority."""

    def setUp(self):
        self.stats = pd.DataFrame([{'player_id': pid, 'player_name': name, 'team': 'CAR', 'pos': 'WR', 'week': 1, 'rush_att': 0, 'targets': 1}
                                   for pid, name in ((1, 'Bye Rostered'), (2, 'Pool Free'), (3, 'Nobody Listed'), (4, 'Our Injured'))])
        self.pool = pd.DataFrame([{'player_id': 2, 'pos': 'WR', 'espn_status': 'FREEAGENT', 'fantasy_team': None}])
        self.rosters = pd.DataFrame([
            {'team': 'Repeaters', 'player_id': 1, 'player_name': 'Bye Rostered', 'pos': 'WR', 'roster_slot': 'BE'},
            {'team': 'CzechMate', 'player_id': 4, 'player_name': 'Our Injured', 'pos': 'WR', 'roster_slot': 'IR'},
        ])

    def owner(self, player_id, name, rosters):
        return build_identity_table(name, self.stats, player_id, self.pool, '', rosters).iloc[0]['fantasy_team']

    def test_rostered_player_missing_from_the_pool_gets_his_fantasy_team(self):
        self.assertEqual(self.owner('1', 'Bye Rostered', self.rosters), 'Repeaters')
        self.assertEqual(self.owner('4', 'Our Injured', self.rosters), 'CzechMate')

    def test_not_rostered_players_are_free_with_the_pool_status_when_there_is_one(self):
        self.assertEqual(self.owner('2', 'Pool Free', self.rosters), 'Free Agent')
        self.assertEqual(self.owner('3', 'Nobody Listed', self.rosters), 'Free (no ESPN projection)')

    def test_without_rosters_the_old_pool_only_behaviour_remains(self):
        self.assertEqual(self.owner('1', 'Bye Rostered', None), 'unknown (not in ESPN pool)')

    def test_scopes_use_the_rosters_so_bye_and_ir_players_are_not_lost(self):
        pick = lambda scope: [player_id for player_id, _ in select_players(self.stats, self.pool, scope, 'CzechMate', self.rosters)]
        self.assertListEqual(pick('my_team'), ['4'])
        self.assertListEqual(sorted(pick('free')), ['2', '3'])
        self.assertEqual(len(pick('all')), 4)


class ScheduleHelpersTests(unittest.TestCase):
    def test_team_by_week_and_remaining_games(self):
        stats = pd.DataFrame([{'player_id': 1, 'team': 'AAA', 'week': 1}, {'player_id': 1, 'team': 'AAA', 'week': 3}])
        self.assertDictEqual(get_team_by_week(stats, '1'), {1: 'AAA', 2: 'AAA', 3: 'AAA', 4: 'AAA'})
        games = pd.DataFrame([{'week': w, 'home_team': 'AAA', 'away_team': 'BBB', 'game_type': 'REG', 'home_score': None, 'away_score': None}
                              for w in (3, 4, 6, 7)])
        self.assertEqual(count_remaining_games(games, 'AAA', 3, 6), 2)    # weeks 4 and 6, not 3 and not 7


class SummaryTableTests(unittest.TestCase):
    def test_league_calendar(self):
        self.assertDictEqual(get_league_phases(), {'regular': (None, 13), 'playoff': (13, 16), 'final': (16, 18)})

    def setUp(self):
        weeks = [1, 2, 3, 4, 5]
        states = ['played', 'played', 'bye', 'played', 'projection'] + []
        self.rushing = pd.DataFrame({
            'week': weeks, 'state': states,
            'team_total_yd': [300, 200, None, 400, 999], 'team_rush_yd': [100, 80, None, 120, 999], 'team_carries': [25, 20, None, 30, 99],
            'player_rush_yd': [60, 0, None, 90, 5], 'player_carries': [15, 0, None, 20, 5], 'player_rush_td': [1, 0, None, 1, 0.5],
            'player_carry_share': [0.6, 0.0, None, 0.5, 0.2], 'player_vs_team_ypc': [1.2, None, None, 0.8, 1.0],
            'player_vs_opp_ypc': [1.0, None, None, 2.0, 1.0],
        })
        self.receiving = pd.DataFrame({
            'week': weeks, 'state': states, 'team_targets': [30, 20, None, 40, 99],
            'player_snap_pct': [0.8, None, None, 0.6, None], 'player_rec_yd': [30, 0, None, 50, 7], 'player_rec_td': [0, 0, None, 1, 0],
            'player_targets': [5, 0, None, 8, 3], 'player_target_share': [0.2, 0.0, None, 0.25, 0.1],
            'player_catch_rate': [0.6, None, None, 0.5, 0.7], 'player_vs_team_ypt': [1.0, None, None, 1.5, 1.0],
            'player_vs_opp_ypt': [2.0, None, None, 1.0, 1.0],
        })
        self.identity = pd.DataFrame([{'player_name': 'Star Back', 'nfl_team': 'AAA', 'fantasy_team': 'CzechMate'}])
        pbp = pd.DataFrame([_kick(1, 'kickoff', 'g1', 'AAA', 20), _kick(2, 'kickoff', 'g9', 'AAA', 10), _kick(4, 'punt', 'g1', 'AAA', 6),
                            _kick(4, 'kickoff', 'g9', 'BBB', 50)])
        self.returns = extract_returns(pbp)
        self.team_by_week = {week: 'AAA' for week in weeks}
        self.row = build_summary_table(self.identity, self.rushing, self.receiving, self.returns, 'g1', self.team_by_week,
                                       {1: 10.0, 4: 8.0}, 170.0, {'regular': 8, 'playoff': 3, 'final': 2}).iloc[0]

    def test_columns_and_styles_line_up(self):
        table = build_summary_table(self.identity, self.rushing, self.receiving, self.returns, 'g1', self.team_by_week, {}, None, {'regular': 0, 'playoff': 0, 'final': 0})
        self.assertListEqual(list(table.columns), get_summary_columns())
        self.assertSetEqual(set(get_summary_styles()), set(get_summary_columns()))

    def test_team_per_game_levels_use_played_games_only(self):
        self.assertAlmostEqual(self.row['team_total_yd_per_game'], 300.0)          # (300 + 200 + 400) / 3
        self.assertAlmostEqual(self.row['team_rush_yd_per_game'], 100.0)
        self.assertAlmostEqual(self.row['team_pass_yd_per_game'], 200.0)
        self.assertAlmostEqual(self.row['team_rush_vs_pass_yd'], 0.5)
        self.assertAlmostEqual(self.row['team_carries_per_game'], 25.0)
        self.assertAlmostEqual(self.row['team_targets_per_game'], 30.0)
        self.assertAlmostEqual(self.row['team_carries_vs_targets'], 25 / 30)

    def test_last_three_games_skip_the_bye_and_the_projection_and_count_missed_games_as_zero(self):
        # last 3 played games: weeks 1, 2, 4
        self.assertEqual(self.row['player_games_last3'], 2)                         # week 2: no carries / targets / snaps
        self.assertAlmostEqual(self.row['player_rush_yd_avg_last3'], 50.0)         # (60 + 0 + 90) / 3
        self.assertAlmostEqual(self.row['player_rush_td_sum_last3'], 2.0)
        self.assertAlmostEqual(self.row['player_carry_share_avg_last3'], (0.6 + 0 + 0.5) / 3)
        self.assertAlmostEqual(self.row['player_snap_pct_avg_last3'], (0.8 + 0 + 0.6) / 3)
        self.assertAlmostEqual(self.row['player_rec_yd_avg_last3'], 80 / 3)

    def test_unpublished_snap_week_is_left_out_not_counted_as_zero(self):
        row = build_summary_table(self.identity, self.rushing, self.receiving, self.returns, 'g1', self.team_by_week,
                                  {}, None, {'regular': 0, 'playoff': 0, 'final': 0}, snaps_unknown_weeks={2}).iloc[0]
        self.assertAlmostEqual(row['player_snap_pct_avg_last3'], (0.8 + 0.6) / 2)
        self.assertAlmostEqual(self.row['player_rec_td_sum_last3'], 1.0)
        self.assertAlmostEqual(self.row['player_target_share_avg_last3'], 0.45 / 3)

    def test_rate_columns_average_only_the_games_where_they_exist(self):
        self.assertAlmostEqual(self.row['player_vs_team_ypc_avg_last3'], 1.0)      # (1.2 + 0.8) / 2
        self.assertAlmostEqual(self.row['player_vs_opp_ypc_avg_last3'], 1.5)
        self.assertAlmostEqual(self.row['player_catch_rate_avg_last3'], 0.55)
        self.assertAlmostEqual(self.row['player_vs_team_ypt_avg_last3'], 1.25)
        self.assertAlmostEqual(self.row['player_vs_opp_ypt_avg_last3'], 1.5)

    def test_returns_team_and_player(self):
        self.assertEqual(self.row['team_returns_sum_last3'], 3)                    # AAA: weeks 1, 2, 4 (BBB's return ignored)
        self.assertEqual(self.row['player_returns_sum_last3'], 2)
        self.assertAlmostEqual(self.row['player_return_yd_avg_last3'], 26 / 3)

    def test_fantasy_points_total_last_three_and_rest_of_season(self):
        self.assertAlmostEqual(self.row['fantasy_pts_total'], 18.0)                # a game without points counts 0
        self.assertAlmostEqual(self.row['fantasy_pts_avg_last3'], 6.0)             # (10 + 0 + 8) / 3
        self.assertEqual(self.row['fantasy_ros_games_regular'], 8)
        self.assertAlmostEqual(self.row['fantasy_pts_ros_regular_ctp'], 170.0 / 17 * 8)
        self.assertAlmostEqual(self.row['fantasy_pts_ros_playoff_ctp'], 170.0 / 17 * 3)
        self.assertAlmostEqual(self.row['fantasy_pts_ros_final_ctp'], 170.0 / 17 * 2)
        self.assertTrue(pd.isna(self.row['fantasy_pts_ros_regular']))      # no ESPN week-by-week projection passed

    def test_ros_points_are_the_sum_of_espns_weekly_projections_by_phase(self):
        phases = {'regular': 8, 'playoff': 3, 'final': 2}
        future = {5: 10.0, 6: 8.0, 12: 7.0, 13: 9.0, 14: 6.0, 16: 5.0, 17: 4.0, 18: 3.0, 4: 99.0}   # week 4 is played: ignored; 15 missing = bye
        row = build_summary_table(self.identity, self.rushing, self.receiving, self.returns, 'g1', self.team_by_week, {}, 170.0, phases, future).iloc[0]
        self.assertAlmostEqual(row['fantasy_pts_ros_regular'], 10 + 8 + 7 + 9)   # weeks 5-13
        self.assertAlmostEqual(row['fantasy_pts_ros_playoff'], 6 + 5)            # weeks 14-16
        self.assertAlmostEqual(row['fantasy_pts_ros_final'], 4 + 3)              # weeks 17-18

    def test_without_pbp_ctp_or_points_the_dependent_cells_stay_blank(self):
        row = build_summary_table(self.identity, self.rushing, self.receiving, None, 'g1', self.team_by_week, {}, None, {'regular': 8, 'playoff': 3, 'final': 2}).iloc[0]
        self.assertTrue(pd.isna(row['team_returns_sum_last3']))
        self.assertTrue(pd.isna(row['player_returns_sum_last3']))
        self.assertTrue(pd.isna(row['fantasy_pts_ros_regular_ctp']))
        self.assertEqual(row['fantasy_pts_total'], 0.0)


class FutureTableTests(unittest.TestCase):
    """Regression 2026-10-26: with Monday night of week 7 still to play ESPN's current week was 7, so pool_proj_future
    sat in the w_07 file while w_08 had only the empty schema tab — every rest-of-season projection came out blank."""

    def _write(self, folder, week, rows):
        with pd.ExcelWriter(Path(folder) / f'2_proj_espn_global_w_{week:02d}.xlsx') as writer:
            pd.DataFrame(rows, columns=['player_id', 'week', 'proj_fantasy_pts_published']).to_excel(writer, sheet_name='pool_proj_future', index=False)

    def test_skips_an_empty_tab_of_the_next_week_and_takes_the_newest_filled_one(self):
        with tempfile.TemporaryDirectory() as folder:
            self._write(folder, 6, [('1', 6, 1.0)])
            self._write(folder, 7, [('1', 7, 5.0), ('1', 8, 6.0)])
            self._write(folder, 8, [])
            table = find_future_table(Path(folder), last_played=7)
            self.assertEqual(sorted(table['week']), [7, 8])

    def test_none_when_no_file_has_projections(self):
        with tempfile.TemporaryDirectory() as folder:
            self._write(folder, 8, [])
            self.assertIsNone(find_future_table(Path(folder), last_played=7))


if __name__ == '__main__':
    unittest.main()





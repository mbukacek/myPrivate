"""Tests for support_week_review.py — pure logic, no network."""
import json
import unittest

import pandas as pd

from support_week_review import (
    build_estimate_history, build_free_agent_rows, build_player_flags, build_player_rows, build_team_rows, compute_our_week_ctp,
    find_optimal_lineup, get_player_review_columns, select_last_estimate,
)


def _scoring_context() -> dict:
    return {'fumble_point_value': -2.0, 'return_point_rates': (0.1, 6.0), 'points_by_abbr': {'FG0': 2.0, 'PAT': 1.0, 'SK': 1.0}}


class FindOptimalLineupTests(unittest.TestCase):
    def _player(self, player_id, pos, slot, pts):
        return {'player_id': player_id, 'pos': pos, 'slot': slot, 'actual_pts': pts}

    def test_bench_player_who_outscored_a_starter_makes_the_best_lineup_and_ir_never_does(self):
        # CzechMate week 1 shape: Christian Watson (29.2) sat while Chimere Dike (4.4) started.
        roster = pd.DataFrame([
            self._player('qb', 'QB', 'QB', 42.5), self._player('k', 'K', 'K', 8.0), self._player('dst', 'D/ST', 'D/ST', 16.2),
            self._player('rb1', 'RB', 'RB', 19.2), self._player('rb2', 'RB', 'RB', 12.5), self._player('rb3', 'RB', 'BE', 11.9),
            self._player('rb4', 'RB', 'RB/WR/TE', 5.0),
            self._player('wr1', 'WR', 'WR', 7.4), self._player('wr2', 'WR', 'WR', 4.4), self._player('wr3', 'WR', 'BE', 29.2),
            self._player('wr4', 'WR', 'WR/TE', 13.0), self._player('te1', 'TE', 'BE', 3.0),
            self._player('ir', 'RB', 'IR', 50.0),
        ])
        chosen = find_optimal_lineup(roster, 'actual_pts')

        self.assertEqual(len(chosen), 10)
        self.assertIn('wr3', chosen)
        self.assertIn('rb3', chosen)
        self.assertNotIn('ir', chosen)
        self.assertIn('rb4', chosen)  # two flex spots: rb3 (11.9) and rb4 (5.0) ...
        self.assertNotIn('wr2', chosen)  # ... beat the 4.4 WR who actually started
        self.assertNotIn('te1', chosen)  # WR/TE goes to a 7.4 WR, not the 3.0 TE


class SelectLastEstimateTests(unittest.TestCase):
    def _history(self):
        return pd.DataFrame([
            {'pulled_at': '2026-09-09T08:30:00Z', 'estimate_source': 'lineup', 'proj_pts': 10.0},
            {'pulled_at': '2026-09-12T10:00:00Z', 'estimate_source': 'lineup', 'proj_pts': 11.0},
            {'pulled_at': '2026-09-12T10:00:00Z', 'estimate_source': 'pool', 'proj_pts': 11.5},
            {'pulled_at': '2026-09-14T08:00:00Z', 'estimate_source': 'pool', 'proj_pts': 0.0},
            {'pulled_at': '2026-09-15T08:00:00Z', 'estimate_source': 'pool', 'proj_pts': 1.0},
        ])

    def test_latest_before_kickoff_and_pool_wins_a_tie(self):
        estimate, timing = select_last_estimate(self._history(), '2026-09-13T17:00:00Z')
        self.assertEqual(timing, 'pre_kickoff')
        self.assertEqual(estimate['proj_pts'], 11.5)

    def test_without_a_pre_kickoff_row_the_earliest_later_row_is_used(self):
        estimate, timing = select_last_estimate(self._history(), '2026-09-01T00:00:00Z')
        self.assertEqual(timing, 'after_kickoff')
        self.assertEqual(estimate['proj_pts'], 10.0)

    def test_no_history(self):
        self.assertEqual(select_last_estimate(pd.DataFrame(columns=['pulled_at', 'estimate_source', 'proj_pts']), '2026-09-13T17:00:00Z'), (None, 'no_estimate'))


class BuildEstimateHistoryTests(unittest.TestCase):
    def test_lineup_rows_take_the_latest_league_scored_total_pulled_before_them(self):
        pool_log = pd.DataFrame([{'log_id': 1, 'player_id': '1', 'pulled_at': '2026-09-14T08:00:00Z', 'proj_fantasy_pts_published': 9.0, 'proj_rec_yd': 60.0, 'raw_proj_json': '{"42": 60.0}'}])
        week_proj_log = pd.DataFrame([
            {'log_id': 1, 'team': 'A', 'player_id': '1', 'pulled_at': '2026-09-09T10:40:00Z', 'proj_rec_yd': 70.0},
            {'log_id': 2, 'team': 'B', 'player_id': '1', 'pulled_at': '2026-09-09T10:40:00Z', 'proj_rec_yd': 70.0},  # same player on two teams' logs
        ])
        week_score_log = pd.DataFrame([{'player_id': '1', 'pulled_at': '2026-09-09T08:30:00Z', 'week_score_pts': 9.7}])

        history = build_estimate_history(pool_log, week_proj_log, week_score_log)

        self.assertEqual(len(history), 2)
        lineup = history[history['estimate_source'] == 'lineup'].iloc[0]
        self.assertEqual(lineup['proj_pts'], 9.7)
        self.assertEqual(lineup['proj_rec_yd'], 70.0)
        self.assertEqual(history[history['estimate_source'] == 'pool'].iloc[0]['proj_pts'], 9.0)

    def test_a_lineup_rows_own_published_total_beats_an_older_score_log_total(self):
        # Regression (found 2026-09-14, live): pairing a 20:42 raw-stat pull with the 08:30
        # week_score_log total left Ray Davis at ESPN 11.0 vs our CTP 1.5 for one "estimate".
        week_proj_log = pd.DataFrame([
            {'team': 'A', 'player_id': '7', 'pulled_at': '2026-09-09T20:42:00Z', 'proj_rush_yd': 5.0, 'proj_fantasy_pts_published': 1.6},
        ])
        week_score_log = pd.DataFrame([{'player_id': '7', 'pulled_at': '2026-09-09T08:30:00Z', 'week_score_pts': 10.97}])

        history = build_estimate_history(pd.DataFrame(), week_proj_log, week_score_log)

        self.assertEqual(history.iloc[0]['proj_pts'], 1.6)


class BuildFreeAgentRowsTests(unittest.TestCase):
    def test_estimate_timing_uses_the_players_own_kickoff(self):
        calc = pd.DataFrame([
            {'player_id': '1', 'player_name': 'Bryce Young', 'pos': 'QB', 'nfl_team': 'CAR', 'pts_total': 41.55, 'pts_td': 24.0, 'pts_return': 0.0, 'pts_bonus': 2.5},
            {'player_id': '2', 'player_name': 'Rostered Guy', 'pos': 'WR', 'nfl_team': 'CAR', 'pts_total': 50.0, 'pts_td': 0.0, 'pts_return': 0.0, 'pts_bonus': 0.0},
        ])
        stats = pd.DataFrame([{'player_id': '1', 'kickoff_utc': '2026-09-13T17:00:00Z'}, {'player_id': '2', 'kickoff_utc': '2026-09-13T17:00:00Z'}])
        history = pd.DataFrame([
            {'player_id': '1', 'pulled_at': '2026-09-12T10:00:00Z', 'estimate_source': 'pool', 'proj_pts': 19.3},
            {'player_id': '1', 'pulled_at': '2026-09-14T08:00:00Z', 'estimate_source': 'pool', 'proj_pts': 25.0},
        ])

        result = build_free_agent_rows(calc, stats, history, rostered_ids={'2'})

        self.assertEqual(len(result), 1)
        row = result.iloc[0]
        self.assertEqual(row['estimate_timing'], 'pre_kickoff')
        self.assertEqual(row['exp_espn_pts'], 19.3)
        self.assertAlmostEqual(row['delta_vs_espn_exp'], 22.25)


class ComputeOurWeekCtpTests(unittest.TestCase):
    def test_offense_uses_the_week_ctp_methodology(self):
        estimate = {'proj_rec_yd': 100.0, 'proj_rec_td': 1.0, 'proj_fumbles_lost': 0.5, 'pulled_at': '2026-09-09T08:30:00Z'}
        player = {'player_id': '1', 'player_name': 'Puka Nacua', 'pos': 'WR', 'team': 'CzechMate', 'nfl_team': 'LAR', 'week': 1}
        self.assertAlmostEqual(compute_our_week_ctp(estimate, player, _scoring_context()), 15.0)  # 10 + 6 - 1

    def test_kicker_needs_the_raw_projection(self):
        player = {'player_id': '2', 'player_name': 'K', 'pos': 'K'}
        # statId 80 = madeFieldGoalsFromUnder40, 86 = madeExtraPoints
        self.assertAlmostEqual(compute_our_week_ctp({'raw_proj_json': json.dumps({'80': 1.5, '86': 2.0})}, player, _scoring_context()), 5.0)
        self.assertIsNone(compute_our_week_ctp({'raw_proj_json': None}, player, _scoring_context()))


class BuildPlayerFlagsTests(unittest.TestCase):
    def _player(self, **overrides):
        player = {
            'pos': 'WR', 'game_state': 'final', 'has_stats': True, 'actual_pts': 29.2, 'exp_espn_pts': 7.8,
            'pts_td': 18.0, 'proj_rec_td': 0.3, 'rec_td': 3.0, 'proj_rec_yd': 50.0, 'rec_yd': 112.0,
            'proj_targets': 5.0, 'targets': 6.0, 'is_starter': False, 'in_optimal_lineup': True,
            'estimate_timing': 'pre_kickoff', 'first_estimate_pts': 7.5, 'injury_status': 'ACTIVE',
        }
        player.update(overrides)
        return player

    def test_benched_boom(self):
        flags = build_player_flags(self._player())
        for flag in ('BOOM', 'TD_HEAVY', 'YARDS_UP', 'BENCHED_BOOM'):
            self.assertIn(flag, flags)
        self.assertNotIn('BUST', flags)

    def test_did_not_play(self):
        flags = build_player_flags(self._player(has_stats=False, actual_pts=0.0, is_starter=True, in_optimal_lineup=False))
        self.assertIn('DNP', flags)
        self.assertIn('STARTED_NOT_OPTIMAL', flags)
        self.assertNotIn('BUST', flags)  # a DNP is explained by DNP, not double-counted as a bust

    def test_pending_game_gets_no_performance_flags(self):
        flags = build_player_flags(self._player(game_state='not_started', has_stats=False, actual_pts=None))
        self.assertEqual(flags, ['GAME_PENDING'])


class BuildPlayerAndTeamRowsTests(unittest.TestCase):
    def test_end_to_end_for_one_small_team(self):
        roster = pd.DataFrame([
            {'team': 'CzechMate', 'week': 1, 'player_id': '10', 'player_name': 'Starter WR', 'pos': 'WR', 'nfl_team': 'LAR', 'slot': 'WR', 'is_starter': True},
            {'team': 'CzechMate', 'week': 1, 'player_id': '11', 'player_name': 'Bench WR', 'pos': 'WR', 'nfl_team': 'GB', 'slot': 'BE', 'is_starter': False},
            {'team': 'CzechMate', 'week': 1, 'player_id': '12', 'player_name': 'Monday WR', 'pos': 'WR', 'nfl_team': 'DEN', 'slot': 'BE', 'is_starter': False},
        ])
        stats = pd.DataFrame([
            {'player_id': '10', 'nfl_team': 'LAR', 'opponent': 'DET', 'kickoff_utc': '2026-09-13T20:25:00Z', 'rec_yd': 44.0, 'targets': 9.0},
            {'player_id': '11', 'nfl_team': 'GB', 'opponent': 'MIN', 'kickoff_utc': '2026-09-13T20:25:00Z', 'rec_yd': 112.0, 'rec_td': 3.0, 'targets': 6.0},
        ])
        calc = pd.DataFrame([
            {'player_id': '10', 'pts_total': 4.4, 'pts_td': 0.0, 'espn_actual_pts': 4.4, 'quality': 'MATCHES_ESPN'},
            {'player_id': '11', 'pts_total': 29.2, 'pts_td': 18.0, 'espn_actual_pts': 29.2, 'quality': 'MATCHES_ESPN'},
        ])
        pool = pd.DataFrame([{'player_id': '12', 'nfl_team': 'DEN', 'opponent': 'KC', 'kickoff_utc': '2026-09-15T00:15:00Z', 'injury_status': 'ACTIVE'}])
        history = pd.DataFrame([
            {'player_id': '10', 'pulled_at': '2026-09-09T08:30:00Z', 'estimate_source': 'lineup', 'proj_pts': 13.4, 'proj_rec_yd': 80.0, 'proj_targets': 7.0},
            {'player_id': '11', 'pulled_at': '2026-09-09T08:30:00Z', 'estimate_source': 'lineup', 'proj_pts': 7.8, 'proj_rec_yd': 50.0, 'proj_rec_td': 0.3},
            {'player_id': '12', 'pulled_at': '2026-09-09T08:30:00Z', 'estimate_source': 'lineup', 'proj_pts': 7.8, 'proj_rec_yd': 55.0},
        ])
        players = build_player_rows(roster, stats, calc, pool, history, pd.DataFrame(), _scoring_context(), '2026-09-14T09:00:00Z')

        self.assertListEqual(list(players.columns), get_player_review_columns())
        by_id = players.set_index('player_id')
        self.assertEqual(by_id.loc['11', 'estimate_timing'], 'pre_kickoff')
        self.assertIn('BENCHED_BOOM', by_id.loc['11', 'flags'])
        self.assertIn('BUST', by_id.loc['10', 'flags'])
        self.assertEqual(by_id.loc['12', 'game_state'], 'not_started')
        self.assertTrue(pd.isna(by_id.loc['12', 'actual_pts']))
        self.assertEqual(by_id.loc['12', 'flags'], 'GAME_PENDING')
        self.assertTrue(by_id.loc['11', 'auto_summary'].startswith('29,2 b.'))
        self.assertNotIn('snapů', by_id.loc['11', 'auto_summary'])  # no usage row -> no snap text, no NaN crash

        matchups = pd.DataFrame([{'team_home': 'CzechMate', 'team_away': "Joseph's Scary Team", 'score_home': 134.0, 'score_away': 103.05, 'winner': 'UNDECIDED'}])
        team = build_team_rows(players, matchups).iloc[0]
        self.assertEqual(team['starters_actual'], 4.4)
        self.assertEqual(team['optimal_actual'], 33.6)  # a 3-WR roster fits the lineup whole
        self.assertEqual(team['pts_left_on_bench'], 29.2)
        self.assertEqual(team['boom_count'], 1)  # player 11's BENCHED_BOOM isn't a second BOOM
        self.assertEqual(team['bust_count'], 1)
        self.assertEqual(team['result'], 'vede (rozehráno)')

    def test_result_is_final_once_every_starter_on_both_sides_has_played(self):
        # 2026-09-15: all week 1 games were over, but ESPN still reported winner UNDECIDED, so the
        # review kept saying "vede (rozehráno)".
        def row(team, name, pts, state='final'):
            return {'team': team, 'player_name': name, 'is_starter': True, 'in_optimal_lineup': True, 'actual_pts': pts,
                    'exp_espn_pts': 10.0, 'exp_our_ctp': 10.0, 'game_state': state, 'delta_vs_espn_exp': pts - 10.0, 'flags': ''}
        players = pd.DataFrame([row('Bahama Knight', 'A', 158.55), row('Cheaters always win', 'B', 145.9)])
        matchups = pd.DataFrame([{'team_home': 'Bahama Knight', 'team_away': 'Cheaters always win', 'score_home': 158.55, 'score_away': 145.9, 'winner': 'UNDECIDED'}])

        teams = build_team_rows(players, matchups).set_index('team')

        self.assertEqual(teams.loc['Bahama Knight', 'result'], 'výhra (dohráno, ESPN ještě nepotvrdilo)')
        self.assertEqual(teams.loc['Cheaters always win', 'result'], 'prohra (dohráno, ESPN ještě nepotvrdilo)')

        players.loc[1, 'game_state'] = 'not_started'
        self.assertEqual(build_team_rows(players, matchups).set_index('team').loc['Bahama Knight', 'result'], 'vede (rozehráno)')

    def test_kicker_with_only_a_lineup_estimate_gets_our_ctp_from_the_pool_log(self):
        roster = pd.DataFrame([{'team': 'CzechMate', 'week': 1, 'player_id': '20', 'player_name': "Ka'imi Fairbairn", 'pos': 'K', 'nfl_team': 'HOU', 'slot': 'K', 'is_starter': True}])
        stats = pd.DataFrame([{'player_id': '20', 'nfl_team': 'HOU', 'opponent': 'BUF', 'kickoff_utc': '2026-09-13T17:00:00Z', 'pat_made': 4.0}])
        calc = pd.DataFrame([{'player_id': '20', 'pts_total': 8.0, 'espn_actual_pts': 8.0, 'quality': 'MATCHES_ESPN'}])
        history = pd.DataFrame([
            {'player_id': '20', 'pulled_at': '2026-09-09T08:30:00Z', 'estimate_source': 'lineup', 'proj_pts': 7.6, 'raw_proj_json': None},
            {'player_id': '20', 'pulled_at': '2026-09-14T08:00:00Z', 'estimate_source': 'pool', 'proj_pts': 7.6, 'raw_proj_json': json.dumps({'80': 1.0, '86': 3.0})},
        ])
        players = build_player_rows(roster, stats, calc, pd.DataFrame(), history, pd.DataFrame(), _scoring_context(), '2026-09-14T09:00:00Z')

        row = players.iloc[0]
        self.assertEqual(row['estimate_source'], 'lineup')  # the pre-kickoff estimate still decides exp_espn_pts
        self.assertAlmostEqual(row['exp_our_ctp'], 5.0)  # FG0 2 + 3 PAT


if __name__ == '__main__':
    unittest.main()

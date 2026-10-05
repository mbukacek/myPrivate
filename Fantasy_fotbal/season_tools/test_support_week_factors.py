"""Tests for support_week_factors.py — pure logic, no network."""
import unittest

import pandas as pd

from support_week_factors import (
    build_week_factors_rows, compute_execution_delta, compute_opponent_global_delta, compute_opponent_position_delta,
    compute_position_dvp_zscores, compute_recent_actual_rates, compute_status_delta, compute_strategy_delta,
    compute_team_defense_zscores, compute_team_role_delta, compute_team_run_pass_zscores, compute_team_strategy_delta,
    get_report_columns,
)


class ComputeStatusDeltaTests(unittest.TestCase):
    def test_active_is_zero(self):
        self.assertEqual(compute_status_delta('ACTIVE', 10.0), 0.0)

    def test_questionable_discounts_a_quarter(self):
        self.assertEqual(compute_status_delta('QUESTIONABLE', 10.0), round(10.0 * (0.75 - 1.0), 2))

    def test_out_zeroes_the_baseline_entirely(self):
        self.assertEqual(compute_status_delta('OUT', 10.0), -10.0)

    def test_unknown_status_treated_as_healthy(self):
        self.assertEqual(compute_status_delta('SOME_NEW_TAG', 10.0), 0.0)

    def test_none_avg_ctp_is_zero(self):
        self.assertEqual(compute_status_delta('OUT', None), 0.0)


class ComputeTeamDefenseZscoresTests(unittest.TestCase):
    def test_zscores_normal_spread(self):
        team_stats = pd.DataFrame([
            {'team': 'AAA', 'week': 1, 'points_against': 30.0}, {'team': 'AAA', 'week': 2, 'points_against': 30.0},
            {'team': 'BBB', 'week': 1, 'points_against': 10.0}, {'team': 'BBB', 'week': 2, 'points_against': 10.0},
        ])
        z = compute_team_defense_zscores(team_stats)
        self.assertGreater(z['AAA'], 0)  # allows a lot -> soft matchup
        self.assertLess(z['BBB'], 0)  # allows little -> tough matchup

    def test_no_variance_is_neutral_not_a_crash(self):
        team_stats = pd.DataFrame([{'team': 'AAA', 'week': 1, 'points_against': 20.0}, {'team': 'BBB', 'week': 1, 'points_against': 20.0}])
        self.assertEqual(compute_team_defense_zscores(team_stats), {'AAA': 0.0, 'BBB': 0.0})

    def test_empty_input(self):
        self.assertEqual(compute_team_defense_zscores(pd.DataFrame()), {})


class ComputeOpponentGlobalDeltaTests(unittest.TestCase):
    def test_positive_zscore_gives_positive_delta(self):
        self.assertGreater(compute_opponent_global_delta(1.0, 10.0), 0)

    def test_missing_inputs_are_zero(self):
        self.assertEqual(compute_opponent_global_delta(None, 10.0), 0.0)
        self.assertEqual(compute_opponent_global_delta(1.0, None), 0.0)


class ComputePositionDvpZscoresTests(unittest.TestCase):
    def test_soft_matchup_vs_wr_gets_a_positive_zscore(self):
        game_results = pd.DataFrame([
            {'week': 1, 'home_team': 'SOFT', 'away_team': 'TEAM_A'},
            {'week': 1, 'home_team': 'HARD', 'away_team': 'TEAM_B'},
        ])
        player_stats = pd.DataFrame([
            {'player_id': 1, 'pos': 'WR', 'team': 'TEAM_A', 'week': 1, 'rush_yd': 0, 'rush_td': 0, 'rec_yd': 150, 'rec_td': 2},
            {'player_id': 2, 'pos': 'WR', 'team': 'TEAM_B', 'week': 1, 'rush_yd': 0, 'rush_td': 0, 'rec_yd': 20, 'rec_td': 0},
        ])
        z = compute_position_dvp_zscores(player_stats, game_results)
        self.assertGreater(z[('SOFT', 'WR')], z[('HARD', 'WR')])

    def test_empty_inputs(self):
        self.assertEqual(compute_position_dvp_zscores(pd.DataFrame(), pd.DataFrame()), {})


class ComputeOpponentPositionDeltaTests(unittest.TestCase):
    def test_missing_zscore_is_zero(self):
        self.assertEqual(compute_opponent_position_delta(None, 10.0), 0.0)


class ComputeStrategyDeltaTests(unittest.TestCase):
    def test_favored_team_boosts_its_rb(self):
        self.assertGreater(compute_strategy_delta('RB', -7.0, 10.0), 0)  # -7 = favored by a TD

    def test_underdog_team_boosts_its_wr(self):
        self.assertGreater(compute_strategy_delta('WR', 7.0, 10.0), 0)  # +7 = underdog by a TD

    def test_favored_team_dampens_its_wr(self):
        self.assertLess(compute_strategy_delta('WR', -7.0, 10.0), 0)

    def test_kicker_and_dst_get_zero(self):
        self.assertEqual(compute_strategy_delta('K', -7.0, 10.0), 0.0)
        self.assertEqual(compute_strategy_delta('D/ST', -7.0, 10.0), 0.0)


class ComputeTeamRoleDeltaTests(unittest.TestCase):
    def test_rising_snap_share_is_positive(self):
        self.assertGreater(compute_team_role_delta(0.3, 0.7, 10.0), 0)

    def test_missing_usage_is_zero(self):
        self.assertEqual(compute_team_role_delta(None, 0.7, 10.0), 0.0)


class ComputeTeamRunPassZscoresTests(unittest.TestCase):
    def test_run_heavy_team_gets_positive_zscore(self):
        stats = pd.DataFrame([
            {'team': 'GROUND', 'week': 1, 'rush_att': 40, 'pass_att': 15},
            {'team': 'AIR', 'week': 1, 'rush_att': 10, 'pass_att': 45},
        ])
        z = compute_team_run_pass_zscores(stats)
        self.assertGreater(z['GROUND'], z['AIR'])

    def test_empty_input(self):
        self.assertEqual(compute_team_run_pass_zscores(pd.DataFrame()), {})


class ComputeTeamStrategyDeltaTests(unittest.TestCase):
    def test_run_heavy_team_boosts_its_rb(self):
        self.assertGreater(compute_team_strategy_delta('RB', 1.0, 10.0), 0)

    def test_run_heavy_team_dampens_its_wr(self):
        self.assertLess(compute_team_strategy_delta('WR', 1.0, 10.0), 0)

    def test_kicker_gets_zero(self):
        self.assertEqual(compute_team_strategy_delta('K', 1.0, 10.0), 0.0)


class ComputeRecentActualRatesTests(unittest.TestCase):
    def test_averages_across_games_played(self):
        stats = pd.DataFrame([
            {'player_id': 1, 'pos': 'RB', 'team': 'AAA', 'week': 1, 'rush_yd': 100, 'rush_td': 1, 'rec_yd': 0, 'rec_td': 0},
            {'player_id': 1, 'pos': 'RB', 'team': 'AAA', 'week': 2, 'rush_yd': 0, 'rush_td': 0, 'rec_yd': 0, 'rec_td': 0},
        ])
        rates = compute_recent_actual_rates(stats)
        self.assertAlmostEqual(rates['1'], (16.0 + 0.0) / 2)  # week1: .1*100+6*1=16, week2: 0

    def test_empty_input(self):
        self.assertEqual(compute_recent_actual_rates(pd.DataFrame()), {})


class ComputeExecutionDeltaTests(unittest.TestCase):
    def test_hot_streak_is_positive(self):
        self.assertGreater(compute_execution_delta(15.0, 10.0), 0)

    def test_cold_streak_is_negative(self):
        self.assertLess(compute_execution_delta(5.0, 10.0), 0)

    def test_missing_inputs_are_zero(self):
        self.assertEqual(compute_execution_delta(None, 10.0), 0.0)


class BuildWeekFactorsRowsTests(unittest.TestCase):
    def test_end_to_end_reconciles_and_excludes_kicker_dst(self):
        prediction_rows = pd.DataFrame([
            {'player_name': 'A. Player', 'pos': 'RB', 'nfl_team': 'MIN', 'opponent': 'TB', 'team': 'CzechMate',
             'injury_status': 'QUESTIONABLE', 'week_ctp': 8.0, 'player_id': '3042519'},
            {'player_name': 'Some Kicker', 'pos': 'K', 'nfl_team': 'HOU', 'opponent': 'IND', 'team': 'CzechMate',
             'injury_status': 'ACTIVE', 'week_ctp': 7.0, 'player_id': '999'},
        ])
        ctp_season_by_id = {'3042519': 170.0}  # /17 = 10.0 avg_ctp
        defense_zscores = {'TB': 0.5}
        dvp_zscores = {('TB', 'RB'): -0.5}
        market_lines = pd.DataFrame([{'nfl_team': 'MIN', 'team_spread': 3.5}])
        usage_prev = pd.DataFrame([{'player_id': '3042519', 'offense_pct': 0.5}])
        usage_latest = pd.DataFrame([{'player_id': '3042519', 'offense_pct': 0.8}])
        run_pass_zscores = {'MIN': 0.8}
        recent_actual_rates = {'3042519': 12.5}

        result = build_week_factors_rows(
            prediction_rows, ctp_season_by_id, defense_zscores, dvp_zscores, market_lines, usage_prev, usage_latest,
            run_pass_zscores, recent_actual_rates,
        )

        self.assertListEqual(list(result.columns), get_report_columns())
        self.assertEqual(len(result), 1)  # kicker excluded
        row = result.iloc[0]
        self.assertEqual(row['avg_ctp'], 10.0)
        self.assertNotEqual(row['team_strategy_delta'], 0.0)
        self.assertNotEqual(row['execution_delta'], 0.0)
        # reconciliation: other_delta fills whatever the named factors don't explain
        total = (
            row['status_delta'] + row['oponent_delta_global'] + row['oponent_delta_spec'] + row['strategy_delta']
            + row['tym_delta'] + row['team_strategy_delta'] + row['execution_delta'] + row['other_delta']
        )
        self.assertAlmostEqual(total, row['w_ctp'] - row['avg_ctp'], places=2)

    def test_missing_season_ctp_leaves_avg_ctp_and_other_delta_none(self):
        prediction_rows = pd.DataFrame([{
            'player_name': 'No Season Data', 'pos': 'WR', 'nfl_team': 'NYJ', 'opponent': 'NE', 'team': 'Free Agent',
            'injury_status': 'ACTIVE', 'week_ctp': 5.0, 'player_id': '1',
        }])
        result = build_week_factors_rows(prediction_rows, {}, {}, {}, pd.DataFrame(), pd.DataFrame(), pd.DataFrame())
        self.assertIsNone(result.iloc[0]['avg_ctp'])
        self.assertIsNone(result.iloc[0]['other_delta'])


if __name__ == '__main__':
    unittest.main()

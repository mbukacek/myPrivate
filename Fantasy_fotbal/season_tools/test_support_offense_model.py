"""Tests for support_offense_model.py — pure logic, no network. Uses small synthetic fixtures
shaped like the real engine payload / live projections DataFrame, not live pulls.
"""
import unittest

import pandas as pd

from support_offense_model import (
    build_live_offense_payload, build_live_offense_row, build_prior_index,
    fumble_points_per_lost, return_points_per_unit,
)

NO_RETURNS = (0.0, 0.0)


def _engine_payload_fixture() -> dict:
    return {
        'league_specific_model': {'yardage_distribution': {'cv': {'WR_rush_yards': 1.2, 'WR_rec_yards': 0.72}}},
        'qb_projections': [],
        'rb_projections': [],
        'wr_projections': [{
            'player': 'Puka Nacua', 'team': 'LAR',
            'league_specific': {
                'td40_exp': 1.5, 'td50_exp': 0.6, 'bonus_pts': 1.4,
                'fumbles_lost_exp': 1.3, 'fumble_pts': -2.6,
                'return_history': {'observed': False, 'kr_yd': 0}, 'return_bonus_pts': 0.0,
            },
        }],
        'te_projections': [],
    }


class BuildPriorIndexTests(unittest.TestCase):
    def test_carries_forward_only_the_non_refreshable_fields(self):
        index = build_prior_index(_engine_payload_fixture())
        prior = index['pukanacua|LAR']
        self.assertEqual(prior['td40_exp'], 1.5)
        self.assertEqual(prior['td50_exp'], 0.6)
        self.assertEqual(prior['bonus_pts'], 1.4)
        # fumbles and returns are both refreshed live elsewhere (see build_live_offense_row),
        # never carried forward from the draft-day snapshot
        self.assertNotIn('fumbles_lost_exp', prior)
        self.assertNotIn('fumble_pts', prior)
        self.assertNotIn('return_bonus_pts', prior)
        self.assertNotIn('return_history', prior)


class FumblePointsPerLostTests(unittest.TestCase):
    def test_reads_the_leagues_own_fuml_value(self):
        settings = pd.DataFrame([
            {'abbr': 'FUML', 'label': 'Total Fumbles Lost', 'id': 72, 'points': -2.0},
            {'abbr': 'PAT', 'label': 'Each PAT Made', 'id': 86, 'points': 1.0},
        ])
        self.assertEqual(fumble_points_per_lost(settings), -2.0)

    def test_missing_fuml_returns_zero_not_an_error(self):
        settings = pd.DataFrame([{'abbr': 'PAT', 'label': 'Each PAT Made', 'id': 86, 'points': 1.0}])
        self.assertEqual(fumble_points_per_lost(settings), 0.0)


class ReturnPointsPerUnitTests(unittest.TestCase):
    def test_reads_the_leagues_own_kr_and_krtd_values(self):
        settings = pd.DataFrame([
            {'abbr': 'KR', 'label': 'Kickoff Return Yards', 'id': 18, 'points': 0.1},
            {'abbr': 'KRTD', 'label': 'Kickoff Return TD', 'id': 19, 'points': 6.0},
        ])
        self.assertEqual(return_points_per_unit(settings), (0.1, 6.0))

    def test_missing_rules_return_zero_not_an_error(self):
        self.assertEqual(return_points_per_unit(pd.DataFrame([{'abbr': 'PAT', 'points': 1.0}])), (0.0, 0.0))


class BuildLiveOffenseRowTests(unittest.TestCase):
    def test_maps_live_proj_columns_onto_engine_field_names(self):
        source_row = pd.Series({
            'player_id': '4426515', 'player_name': 'Puka Nacua', 'pos': 'WR', 'team': 'LAR',
            'proj_rush_yd': 106.0, 'proj_rush_td': 1.0, 'proj_rec_yd': 1590.0, 'proj_rec_td': 10.0,
            'proj_fumbles_lost': 2.0,
        })
        prior_index = build_prior_index(_engine_payload_fixture())
        row = build_live_offense_row(source_row, prior_index, fumble_point_value=-2.0, return_point_rates=NO_RETURNS, games=17)

        self.assertEqual(row['player_id'], '4426515')
        self.assertEqual(row['rush_yd'], 106.0)
        self.assertEqual(row['rec_yd'], 1590.0)
        self.assertEqual(row['games'], 17)
        # carried-forward prior still present alongside the freshly-computed fumble figures
        self.assertEqual(row['league_specific']['td40_exp'], 1.5)
        self.assertEqual(row['league_specific']['fumbles_lost_exp'], 2.0)
        self.assertEqual(row['league_specific']['fumble_pts'], -4.0)

    def test_scores_live_return_production_at_the_leagues_real_rates(self):
        # Regression (found 2026-09-09, live): KaVontae Turpin, an individual return specialist,
        # was invisible to this whole engine — his CTP sat at 45.2 (core offense production
        # alone) when his own live breakdown carries ~1808 kickoff + ~238 punt return yards, worth
        # roughly +208pts under this league's real KR/KRTD rules alone.
        source_row = pd.Series({
            'player_id': '3676833', 'player_name': 'KaVontae Turpin', 'pos': 'WR', 'team': 'DAL',
            'proj_rush_yd': 6.1, 'proj_rush_td': 0.0, 'proj_rec_yd': 13.3, 'proj_rec_td': 0.0,
            'proj_fumbles_lost': 0.0, 'proj_return_yd': 2045.7, 'proj_return_td': 0.54,
        })
        prior_index = build_prior_index(_engine_payload_fixture())
        row = build_live_offense_row(source_row, prior_index, fumble_point_value=-2.0, return_point_rates=(0.1, 6.0), games=17)

        # 2045.7 * 0.1 + 0.54 * 6.0 = 204.57 + 3.24 = 207.81
        self.assertAlmostEqual(row['league_specific']['return_bonus_pts'], 207.81, places=1)

    def test_a_stat_that_pandas_upcast_to_nan_scores_as_zero_not_nan(self):
        # Regression (found 2026-09-09, live): a WR with NO rushing line at all gets None from
        # ESPN's own breakdown — but once that column sits in a DataFrame ALONGSIDE another row
        # that DOES have a rushing value, pandas silently upcasts the whole column to float64 and
        # turns every None into NaN. `value or 0.0` doesn't catch NaN (NaN is truthy in Python),
        # so this used to poison the whole row's score to NaN — confirmed live for 197 of 437
        # offense players (any pure-receiving WR/TE) before the fix. Two rows here, not one, is
        # the point: it reproduces the real upcast, which a single-row Series never would.
        two_row_df = pd.DataFrame([
            {'player_id': '1', 'player_name': 'Has Rushing', 'pos': 'RB', 'team': 'LAR', 'proj_rush_yd': 50.0, 'proj_rush_td': 0.0, 'proj_rec_yd': 10.0, 'proj_rec_td': 0.0, 'proj_fumbles_lost': 0.0},
            {'player_id': '2', 'player_name': 'Pure Receiver', 'pos': 'WR', 'team': 'LAR', 'proj_rush_yd': None, 'proj_rush_td': None, 'proj_rec_yd': 800.0, 'proj_rec_td': 5.0, 'proj_fumbles_lost': None},
        ])
        source_row = two_row_df.iloc[1]
        self.assertTrue(pd.isna(source_row['proj_rush_yd']))  # confirms the upcast actually happened in this fixture

        prior_index = build_prior_index(_engine_payload_fixture())
        row = build_live_offense_row(source_row, prior_index, fumble_point_value=-2.0, return_point_rates=NO_RETURNS, games=17)

        self.assertEqual(row['rush_yd'], 0.0)
        self.assertEqual(row['league_specific']['fumbles_lost_exp'], 0.0)
        self.assertFalse(pd.isna(row['rec_yd']))

    def test_player_outside_draft_day_universe_gets_zero_priors_not_a_lookup_error(self):
        source_row = pd.Series({
            'player_id': '9999', 'player_name': 'Waiver Wire Rookie', 'pos': 'WR', 'team': 'SEA',
            'proj_rush_yd': 20.0, 'proj_rush_td': 0.0, 'proj_rec_yd': 300.0, 'proj_rec_td': 2.0,
            'proj_fumbles_lost': 0.5,
        })
        prior_index = build_prior_index(_engine_payload_fixture())
        row = build_live_offense_row(source_row, prior_index, fumble_point_value=-2.0, return_point_rates=NO_RETURNS, games=17)

        self.assertEqual(row['league_specific']['td40_exp'], 0.0)
        self.assertEqual(row['league_specific']['fumble_pts'], -1.0)


class BuildLiveOffensePayloadTests(unittest.TestCase):
    def test_groups_rows_by_position_and_carries_the_model_config_through(self):
        live_projections = pd.DataFrame([
            {
                'player_id': '4426515', 'player_name': 'Puka Nacua', 'pos': 'WR', 'team': 'LAR',
                'proj_rush_yd': 106.0, 'proj_rush_td': 1.0, 'proj_rec_yd': 1590.0, 'proj_rec_td': 10.0,
                'proj_fumbles_lost': 1.0,
            },
            {
                'player_id': '-16034', 'player_name': 'Texans D/ST', 'pos': 'D/ST', 'team': 'HOU',
                'proj_rush_yd': None, 'proj_rush_td': None, 'proj_rec_yd': None, 'proj_rec_td': None,
                'proj_fumbles_lost': None,
            },
        ])
        engine_payload = _engine_payload_fixture()
        payload = build_live_offense_payload(live_projections, engine_payload, fumble_point_value=-2.0, return_point_rates=NO_RETURNS)

        self.assertEqual(len(payload['wr_projections']), 1)
        self.assertEqual(payload['wr_projections'][0]['player'], 'Puka Nacua')
        # D/ST isn't part of this offense payload — it has its own board (run_update_ctp.build_dst_ctp)
        self.assertEqual(len(payload['qb_projections']) + len(payload['rb_projections']) + len(payload['te_projections']), 0)
        self.assertIs(payload['league_specific_model'], engine_payload['league_specific_model'])

    def test_feeds_cleanly_into_the_real_engine_scoring_functions(self):
        # Integration guard: the shape this module produces must actually satisfy
        # fantasy_2026_engine_v031.all_offense, not just look plausible in isolation.
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'fantasy_2026_v2.1_sources'))
        from fantasy_2026_engine_v031 import all_offense

        live_projections = pd.DataFrame([{
            'player_id': '4426515', 'player_name': 'Puka Nacua', 'pos': 'WR', 'team': 'LAR',
            'proj_rush_yd': 100.0, 'proj_rush_td': 1.0, 'proj_rec_yd': 1500.0, 'proj_rec_td': 10.0,
            'proj_fumbles_lost': 1.0,
        }])
        payload = build_live_offense_payload(live_projections, _engine_payload_fixture(), fumble_point_value=-2.0, return_point_rates=NO_RETURNS)
        board = all_offense(payload)

        self.assertEqual(len(board), 1)
        row = board.iloc[0]
        # core = .1*(rush_yd+rec_yd) + 6*(rush_td+rec_td) = .1*1600 + 6*11 = 226.0
        self.assertAlmostEqual(row['custom_core_pts_calc'], 226.0)
        self.assertGreater(row['custom_total_pts_calc'], row['custom_core_pts_calc'])


if __name__ == '__main__':
    unittest.main()

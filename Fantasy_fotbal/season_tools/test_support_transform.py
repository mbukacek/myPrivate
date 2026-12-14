"""Tests for support_transform.py — one raw sample per source, checked against the expected
normalized row. No network: all fixtures are small in-memory DataFrames/dicts.
"""
import json
import unittest

import pandas as pd

from support_ids import build_player_index
from support_schema import get_workbook_schema
from support_transform import (
    add_log_ids,
    compute_game_state,
    dedupe_transaction_log,
    drop_logged_transactions,
    missing_snap_team_weeks,
    transform_nflverse_depth_charts_to_changes,
    transform_nflverse_depth_charts_to_current,
    transform_nflverse_injuries_to_report,
    transform_espn_week_lineups_to_starters,
    transform_espn_week_pool_to_actual_score,
    transform_espn_week_pool_to_proj,
    transform_espn_week_pool_to_stats,
    transform_nflverse_to_player_usage_weekly,
    transform_engine_payload_to_projections_long,
    transform_espn_injuries_to_injury_log, select_injured_missing_from_feed,
    transform_espn_projections_to_official_model,
    transform_espn_scoring_settings_to_rules,
    transform_espn_scoring_settings_to_rules_log,
    transform_espn_player_card_news_to_current,
    transform_espn_week_market_lines_to_current,
    transform_nflverse_kicking_to_hard_stats,
    transform_nflverse_to_player_stats_weekly,
    transform_projections_to_external_general,
    transform_week_box_score_to_proj,
    transform_week_box_score_to_proj_log,
    transform_week_score_to_current,
    transform_week_score_to_log,
)


def _player_index_fixture() -> pd.DataFrame:
    raw = pd.DataFrame([
        {'espn_id': '111', 'full_name': 'Josh Allen', 'team': 'BUF', 'position': 'QB'},
        {'espn_id': '222', 'full_name': 'Jahmyr Gibbs', 'team': 'DET', 'position': 'RB'},
    ])
    return build_player_index(raw)


class TransformNflverseTests(unittest.TestCase):
    def test_output_matches_schema_columns(self):
        raw_stats = pd.DataFrame([{
            'player_display_name': 'Josh Allen', 'position': 'QB', 'recent_team': 'BUF',
            'season': 2024, 'week': 1,
            'attempts': 30, 'completions': 20, 'passing_yards': 250, 'passing_tds': 2,
            'interceptions': 1, 'sacks': 3, 'sack_fumbles_lost': 0,
            'carries': 5, 'rushing_yards': 40, 'rushing_tds': 1, 'rushing_fumbles_lost': 1,
            'targets': 0, 'receptions': 0, 'receiving_yards': 0, 'receiving_tds': 0, 'receiving_fumbles_lost': 0,
        }])

        result = transform_nflverse_to_player_stats_weekly(raw_stats, _player_index_fixture(), 'nflverse test', '2026-09-07T00:00:00Z')

        expected_columns = get_workbook_schema('stats_nflverse_year')['player_stats_weekly']['columns']
        self.assertListEqual(list(result.columns), expected_columns)
        self.assertEqual(len(result), 1)
        row = result.iloc[0]
        self.assertEqual(row['player_id'], '111')
        self.assertEqual(row['pass_yd'], 250)
        self.assertEqual(row['fumbles_lost'], 1.0)  # 0 sack + 1 rushing + 0 receiving
        self.assertEqual(row['source'], 'nflverse test')

    def test_reads_the_stats_player_release_column_names(self):
        # Regression (found 2026-09-14): nflverse moved weekly stats from player_stats/
        # player_stats.csv (frozen since 2025-05) to stats_player/stats_player_week_<season>.csv,
        # renaming recent_team -> team, interceptions -> passing_interceptions and
        # sacks -> sacks_suffered. Reading only the old names silently blanked those columns.
        raw_stats = pd.DataFrame([{
            'player_display_name': 'Josh Allen', 'position': 'QB', 'team': 'BUF',
            'season': 2026, 'week': 1,
            'attempts': 29, 'completions': 20, 'passing_yards': 334, 'passing_tds': 2,
            'passing_interceptions': 1, 'sacks_suffered': 2, 'sack_fumbles_lost': 0,
            'carries': 6, 'rushing_yards': 23, 'rushing_tds': 2, 'rushing_fumbles_lost': 0,
            'targets': 0, 'receptions': 0, 'receiving_yards': 0, 'receiving_tds': 0, 'receiving_fumbles_lost': 0,
            'kickoff_return_yards': 20, 'punt_return_yards': 10,
        }])

        result = transform_nflverse_to_player_stats_weekly(raw_stats, _player_index_fixture(), 'nflverse test', '2026-09-14T00:00:00Z')

        row = result.iloc[0]
        self.assertEqual(row['player_id'], '111')
        self.assertEqual(row['team'], 'BUF')
        self.assertEqual(row['interceptions'], 1)
        self.assertEqual(row['sacks'], 2)
        self.assertEqual(row['return_yd'], 30)


class WeeklyStatsCrosswalkTests(unittest.TestCase):
    """Regression (2026-10-06): nflverse 'Josh Palmer' vs ESPN 'Joshua Palmer' made the name resolver return
    UNRESOLVED::joshpalmer|BUF; player_usage_weekly (crosswalk first) had the right id, player_stats_weekly did not,
    so every join on player_id (fantasy points, CTP, usage) lost him."""

    def _raw(self):
        def row(gsis, name, team):
            return {'player_id': gsis, 'player_display_name': name, 'position': 'WR', 'team': team, 'season': 2026, 'week': 1,
                    'attempts': 0, 'completions': 0, 'passing_yards': 0, 'passing_tds': 0, 'passing_interceptions': 0, 'sacks_suffered': 0,
                    'carries': 0, 'rushing_yards': 0, 'rushing_tds': 0, 'targets': 2, 'receptions': 1, 'receiving_yards': 34, 'receiving_tds': 1}
        return pd.DataFrame([row('00-0036988', 'Josh Palmer', 'BUF'), row('00-0040001', 'Gabe Davis Jr.', 'BUF'), row('00-0050000', 'Nobody Known', 'BUF')])

    def _index(self):
        return build_player_index(pd.DataFrame([
            {'espn_id': '4242433', 'full_name': 'Joshua Palmer', 'team': 'BUF', 'position': 'WR'},
            {'espn_id': '777', 'full_name': 'Gabe Davis', 'team': 'BUF', 'position': 'WR'},
        ]))

    def test_name_resolver_alone_leaves_the_spelling_mismatch_unresolved(self):
        result = transform_nflverse_to_player_stats_weekly(self._raw(), self._index(), 'nflverse test', '2026-10-06T00:00:00Z')
        self.assertTrue(result.set_index('player_name').loc['Josh Palmer', 'player_id'].startswith('UNRESOLVED::'))

    def test_crosswalk_gives_the_exact_espn_id_and_the_name_resolver_stays_the_fallback(self):
        players = pd.DataFrame([
            {'gsis_id': '00-0036988', 'pfr_id': 'PalmJo01', 'espn_id': '4242433.0'},
            {'gsis_id': '00-0040001', 'pfr_id': 'DaviGa01', 'espn_id': None},         # not in the crosswalk: fall back to the name
        ])
        result = transform_nflverse_to_player_stats_weekly(self._raw(), self._index(), 'nflverse test', '2026-10-06T00:00:00Z', players).set_index('player_name')
        self.assertEqual(result.loc['Josh Palmer', 'player_id'], '4242433')
        self.assertEqual(result.loc['Gabe Davis Jr.', 'player_id'], '777')
        self.assertTrue(result.loc['Nobody Known', 'player_id'].startswith('UNRESOLVED::'))
        self.assertEqual(result.loc['Josh Palmer', 'rec_td'], 1)


class ComputeGameStateTests(unittest.TestCase):
    def test_states_around_kickoff(self):
        kickoff = '2026-09-13T17:00:00Z'
        self.assertEqual(compute_game_state(kickoff, False, '2026-09-13T16:59:00Z'), 'not_started')
        self.assertEqual(compute_game_state(kickoff, False, '2026-09-13T18:30:00Z'), 'in_progress')
        self.assertEqual(compute_game_state(kickoff, False, '2026-09-13T21:00:00Z'), 'final')
        self.assertEqual(compute_game_state(kickoff, True, '2026-09-13T18:30:00Z'), 'final')

    def test_no_kickoff_means_no_game(self):
        self.assertEqual(compute_game_state(None, False, '2026-09-13T18:30:00Z'), 'no_game')
        self.assertEqual(compute_game_state(float('nan'), False, '2026-09-13T18:30:00Z'), 'no_game')


def _week_pool_fixture() -> pd.DataFrame:
    # Shape of support_sources.parse_espn_week_player_pool; statIds as ESPN sends them (strings).
    return pd.DataFrame([
        {
            'player_id': '3918298', 'player_name': 'Josh Allen', 'pos': 'QB', 'nfl_team': 'BUF', 'opponent': 'HOU',
            'kickoff_utc': '2026-09-13T17:00:00Z', 'stats_official': False, 'fantasy_team': 'CzechMate',
            'espn_status': 'ONTEAM', 'injury_status': 'ACTIVE', 'week': 1,
            'actual_stats': {'3': 334.0, '4': 2.0, '24': 23.0, '114': 20.0, '115': 10.0}, 'actual_pts': 42.5,
            'proj_stats': {'3': 250.5, '4': 1.8}, 'proj_pts': 22.587,
        },
        {
            'player_id': '4431452', 'player_name': 'Bo Nix', 'pos': 'QB', 'nfl_team': 'DEN', 'opponent': 'KC',
            'kickoff_utc': '2026-09-15T00:15:00Z', 'stats_official': False, 'fantasy_team': None,
            'espn_status': 'FREEAGENT', 'injury_status': 'ACTIVE', 'week': 1,
            'actual_stats': None, 'actual_pts': None, 'proj_stats': {'3': 240.0}, 'proj_pts': 15.0,
        },
    ])


class TransformEspnWeekPoolTests(unittest.TestCase):
    def test_stats_rows_cover_only_players_with_actuals_and_map_stat_ids(self):
        result = transform_espn_week_pool_to_stats(_week_pool_fixture(), 'ESPN test', '2026-09-14T08:00:00Z')

        self.assertListEqual(list(result.columns), get_workbook_schema('stats_espn_week')['week_stats_current']['columns'])
        self.assertEqual(len(result), 1)
        row = result.iloc[0]
        self.assertEqual(row['pass_yd'], 334.0)
        self.assertEqual(row['rush_yd'], 23.0)
        self.assertIsNone(row['rec_yd'])  # ESPN omits a zero stat
        self.assertEqual(row['return_yd'], 30.0)
        self.assertEqual(row['kick_return_yd'], 20.0)
        self.assertEqual(row['game_state'], 'final')
        self.assertEqual(json.loads(row['raw_stats_json'])['3'], 334.0)

    def test_proj_rows_include_players_without_actuals(self):
        result = transform_espn_week_pool_to_proj(_week_pool_fixture(), 'ESPN test', '2026-09-14T08:00:00Z')

        self.assertListEqual(list(result.columns), get_workbook_schema('proj_espn_week')['pool_proj_current']['columns'])
        by_id = result.set_index('player_id')
        self.assertEqual(by_id.loc['3918298', 'proj_pass_yd'], 250.5)
        self.assertEqual(by_id.loc['3918298', 'proj_fantasy_pts_published'], 22.59)
        self.assertEqual(by_id.loc['4431452', 'game_state'], 'not_started')

    def test_actual_score_rows_and_log_ids(self):
        result = add_log_ids(transform_espn_week_pool_to_actual_score(_week_pool_fixture(), 'ESPN test', '2026-09-14T08:00:00Z'), 7)

        self.assertListEqual(list(result.columns), get_workbook_schema('scoring_external_week')['week_actual_log']['columns'])
        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0]['espn_actual_pts'], 42.5)
        self.assertEqual(result.iloc[0]['log_id'], 7)


class TransformEspnWeekMarketLinesTests(unittest.TestCase):
    def test_adds_provenance_and_keeps_schema_column_order(self):
        raw = pd.DataFrame([
            {'nfl_team': 'DAL', 'week': 3, 'opponent': 'BAL', 'home_away': 'home', 'kickoff_utc': '2026-09-27T20:25Z',
             'provider': 'DraftKings', 'team_spread': 3.5, 'over_under': 52.5, 'implied_team_points': 24.5},
            {'nfl_team': 'BAL', 'week': 3, 'opponent': 'DAL', 'home_away': 'away', 'kickoff_utc': '2026-09-27T20:25Z',
             'provider': 'DraftKings', 'team_spread': -3.5, 'over_under': 52.5, 'implied_team_points': 28.0},
        ])

        result = transform_espn_week_market_lines_to_current(raw, 'ESPN test', '2026-09-24T15:00:00Z')

        self.assertListEqual(list(result.columns), get_workbook_schema('proj_espn_week')['market_lines_current']['columns'])
        by_team = result.set_index('nfl_team')
        self.assertEqual(by_team.loc['DAL', 'implied_team_points'], 24.5)
        self.assertEqual(by_team.loc['DAL', 'source_data_as_of'], '2026-09-24')
        self.assertEqual(by_team.loc['DAL', 'source'], 'ESPN test')

    def test_empty_input_is_a_no_op(self):
        result = transform_espn_week_market_lines_to_current(pd.DataFrame(), 'ESPN test', '2026-09-24T15:00:00Z')

        self.assertEqual(len(result), 0)


class TransformEspnPlayerCardNewsTests(unittest.TestCase):
    def test_adds_week_and_provenance_and_keeps_schema_column_order(self):
        raw = pd.DataFrame([
            {'player_id': '4360310', 'player_name': 'Trevor Lawrence', 'category': 'News', 'text': 'Threw 3 TDs.'},
            {'player_id': '4360310', 'player_name': 'Trevor Lawrence', 'category': 'Spin', 'text': 'Yardage trending down.'},
        ])

        result = transform_espn_player_card_news_to_current(raw, 4, 'ESPN test', '2026-09-29T12:00:00Z')

        self.assertListEqual(list(result.columns), get_workbook_schema('news_espn_week')['player_news_current']['columns'])
        by_category = result.set_index('category')
        self.assertEqual(by_category.loc['News', 'week'], 4)
        self.assertEqual(by_category.loc['News', 'source_data_as_of'], '2026-09-29')
        self.assertEqual(by_category.loc['News', 'source'], 'ESPN test')

    def test_empty_input_is_a_no_op(self):
        result = transform_espn_player_card_news_to_current(pd.DataFrame(), 4, 'ESPN test', '2026-09-29T12:00:00Z')
        self.assertEqual(len(result), 0)


class TransformEspnWeekLineupsTests(unittest.TestCase):
    def test_bench_and_ir_are_not_starters(self):
        raw = pd.DataFrame([
            {'team': 'CzechMate', 'week': 1, 'player_id': '1', 'player_name': 'A', 'pos': 'WR', 'nfl_team': 'LAR', 'slot': 'WR', 'projected_points': 10.0, 'actual_points': 7.4},
            {'team': 'CzechMate', 'week': 1, 'player_id': '2', 'player_name': 'B', 'pos': 'WR', 'nfl_team': 'DAL', 'slot': 'BE', 'projected_points': 9.0, 'actual_points': 13.0},
            {'team': 'CzechMate', 'week': 1, 'player_id': '3', 'player_name': 'C', 'pos': 'RB', 'nfl_team': 'CLE', 'slot': 'IR', 'projected_points': 0.0, 'actual_points': 0.0},
        ])
        result = transform_espn_week_lineups_to_starters(raw, '2026-09-14T08:00:00Z')

        self.assertListEqual(list(result.columns), get_workbook_schema('5_roster_espn_league_y')['starters_by_week']['columns'])
        self.assertListEqual(list(result['is_starter']), [True, False, False])


class TransformNflverseUsageTests(unittest.TestCase):
    def test_crosswalks_by_gsis_then_falls_back_to_name(self):
        raw_stats = pd.DataFrame([
            {'player_id': '00-0034857', 'player_display_name': 'Josh Allen', 'position': 'QB', 'team': 'BUF', 'season': 2026, 'week': 1,
             'carries': 6, 'targets': 0, 'target_share': None, 'air_yards_share': None, 'wopr': None, 'receiving_air_yards': 0},
            {'player_id': '00-0039999', 'player_display_name': 'Jahmyr Gibbs', 'position': 'RB', 'team': 'DET', 'season': 2026, 'week': 1,
             'carries': 18, 'targets': 4, 'target_share': 0.12, 'air_yards_share': 0.01, 'wopr': 0.19, 'receiving_air_yards': 3},
        ])
        players = pd.DataFrame([
            {'gsis_id': '00-0034857', 'pfr_id': 'AlleJo02', 'espn_id': '3918298'},
            {'gsis_id': '00-0039999', 'pfr_id': 'GibbJa01', 'espn_id': None},
        ])
        snaps = pd.DataFrame([
            {'pfr_player_id': 'AlleJo02', 'week': 1, 'offense_snaps': 64, 'offense_pct': 1.0, 'st_snaps': 0, 'st_pct': 0.0},
        ])

        result = transform_nflverse_to_player_usage_weekly(raw_stats, snaps, players, _player_index_fixture(), 'nflverse test', '2026-09-14T08:00:00Z')

        self.assertListEqual(list(result.columns), get_workbook_schema('stats_nflverse_year')['player_usage_weekly']['columns'])
        by_gsis = result.set_index('gsis_id')
        self.assertEqual(by_gsis.loc['00-0034857', 'player_id'], '3918298')  # exact crosswalk
        self.assertEqual(by_gsis.loc['00-0034857', 'offense_pct'], 1.0)
        self.assertEqual(by_gsis.loc['00-0039999', 'player_id'], '222')  # name fallback (fixture index)
        self.assertTrue(pd.isna(by_gsis.loc['00-0039999', 'offense_snaps']))


class TransformEspnInjuriesTests(unittest.TestCase):
    def test_log_id_increments_from_start_and_status_is_uppercased(self):
        raw_injuries = pd.DataFrame([
            {'espn_athlete_id': '1', 'player_name': 'Josh Allen', 'team': 'BUF',
             'status': 'Questionable', 'injury_type': 'Shoulder', 'report_date': '2026-09-06', 'note': 'test note'},
            {'espn_athlete_id': '2', 'player_name': 'Jahmyr Gibbs', 'team': 'DET',
             'status': 'Active', 'injury_type': None, 'report_date': '2026-09-06', 'note': None},
        ])

        result = transform_espn_injuries_to_injury_log(raw_injuries, _player_index_fixture(), start_log_id=5, source_name='ESPN test')

        expected_columns = get_workbook_schema('3_news_espn_global_y')['injury_log']['columns']
        self.assertListEqual(list(result.columns), expected_columns)
        self.assertListEqual(list(result['log_id']), [5, 6])
        self.assertEqual(result.iloc[0]['status'], 'QUESTIONABLE')
        # The feed's own extracted espn_athlete_id ('1') is used directly, not the Sleeper
        # crosswalk's id ('111') — see the function docstring for why.
        self.assertEqual(result.iloc[0]['player_id'], '1')

    def test_falls_back_to_sleeper_resolver_when_direct_id_is_missing(self):
        raw_injuries = pd.DataFrame([{
            'espn_athlete_id': None, 'player_name': 'Josh Allen', 'team': 'BUF',
            'status': 'Out', 'injury_type': 'Ankle', 'report_date': '2026-09-06', 'note': None,
        }])

        result = transform_espn_injuries_to_injury_log(raw_injuries, _player_index_fixture(), start_log_id=1, source_name='ESPN test')

        self.assertEqual(result.iloc[0]['player_id'], '111')  # from the Sleeper-based fixture index

    def test_expected_return_and_long_note_are_kept(self):
        # 2026-12-08 regression: expected_return was always None and the long comment (where the
        # season-ending news lived) was dropped whenever a short comment existed.
        raw_injuries = pd.DataFrame([
            {'espn_athlete_id': '1', 'player_name': 'Chimere Dike', 'team': 'TEN', 'status': 'Injured Reserve',
             'injury_type': 'Shoulder', 'expected_return': '2027-02-15', 'report_date': '2026-12-05T21:15Z',
             'note': 'Placed on IR.', 'long_note': 'Dike will be sidelined for the rest of the 2026 season.'},
            {'espn_athlete_id': '2', 'player_name': 'KaVontae Turpin', 'team': 'DAL', 'status': 'Out',
             'injury_type': 'Toe', 'expected_return': None, 'report_date': '2026-12-08T12:19Z', 'note': 'out', 'long_note': 'out'},
        ])
        result = transform_espn_injuries_to_injury_log(raw_injuries, _player_index_fixture(), start_log_id=1, source_name='ESPN test')
        self.assertEqual(result.iloc[0]['expected_return'], '2027-02-15')
        self.assertEqual(result.iloc[0]['note'], 'Placed on IR. || Dike will be sidelined for the rest of the 2026 season.')
        self.assertEqual(result.iloc[1]['note'], 'out')   # long == short: not repeated
        self.assertIsNone(result.iloc[1]['expected_return'])


class SelectInjuredMissingFromFeedTests(unittest.TestCase):
    def test_only_rostered_non_active_players_absent_from_feed(self):
        log = pd.DataFrame([
            {'player_id': '10', 'status': 'QUESTIONABLE', 'report_date': '2026-11-01T10:00Z'},
            {'player_id': '10', 'status': 'INJURED RESERVE', 'report_date': '2026-11-15T16:00Z'},   # Puka: IR, then gone from feed
            {'player_id': '20', 'status': 'OUT', 'report_date': '2026-11-15T16:00Z'},
            {'player_id': '20', 'status': 'ACTIVE', 'report_date': '2026-11-20T16:00Z'},           # recovered
            {'player_id': '30', 'status': 'OUT', 'report_date': '2026-11-15T16:00Z'},              # still in feed
            {'player_id': 40.0, 'status': 'DOUBTFUL', 'report_date': '2026-11-15T16:00Z'},          # not rostered
        ])
        missing = select_injured_missing_from_feed(['30', None], log, ['10', '20', '30'])
        self.assertListEqual(missing, ['10'])
        self.assertListEqual(select_injured_missing_from_feed([], pd.DataFrame(), ['10']), [])


class TransformEnginePayloadTests(unittest.TestCase):
    def test_qb_projection_maps_into_projections_long(self):
        payload = {
            'as_of': '2026-08-30',
            'qb_projections': [{
                'player': 'Josh Allen', 'team': 'BUF', 'games': 17,
                'pass_att': 509, 'comp': 340, 'pass_yd': 3946, 'pass_td': 26, 'int': 12, 'sacks': 36,
                'rush_att': 116, 'rush_yd': 580, 'rush_td': 12,
                'espn_proj_ffpt': 369, 'projection_quality': 'FULL_ESPN_CLAY',
            }],
            'rb_projections': [], 'wr_projections': [], 'te_projections': [],
        }

        result = transform_engine_payload_to_projections_long(payload, _player_index_fixture(), 'engine test', '2026-09-07T00:00:00Z')

        expected_columns = get_workbook_schema('2_proj_all_global_y')['projections_long']['columns']
        self.assertListEqual(list(result.columns), expected_columns)
        self.assertEqual(len(result), 1)
        row = result.iloc[0]
        self.assertEqual(row['player_id'], '111')
        self.assertEqual(row['season'], '2026')
        # engine field name -> our canonical name mapping (comp -> pass_cmp, int -> interceptions)
        self.assertEqual(row['proj_pass_yd'], 3946)
        self.assertEqual(row['proj_pass_cmp'], 340)
        self.assertEqual(row['proj_interceptions'], 12)
        self.assertEqual(row['proj_rush_yd'], 580)
        # not present at this level of the source JSON (lives in league_specific priors instead)
        self.assertIsNone(row['proj_fumbles_lost'])
        self.assertIsNone(row['proj_return_yd'])
        self.assertEqual(row['proj_fantasy_pts_published'], 369)
        self.assertEqual(row['quality'], 'FULL_ESPN_CLAY')
        self.assertEqual(row['source_data_as_of'], '2026-08-30')


class TransformNflverseKickingTests(unittest.TestCase):
    def test_bands_collapse_to_the_three_this_leagues_scoring_actually_uses(self):
        raw_kicking = pd.DataFrame([{
            'player_id': '00-1234567', 'player_display_name': 'Josh Allen', 'team': 'BUF', 'season': 2024,
            'games': 8,
            'fg_att': 12, 'fg_made': 10,
            'fg_made_0_19': 2, 'fg_made_20_29': 3, 'fg_made_30_39': 3, 'fg_made_40_49': 2, 'fg_made_50_59': 0, 'fg_made_60_': 0,
            'fg_missed_0_19': 0, 'fg_missed_20_29': 0, 'fg_missed_30_39': 1, 'fg_missed_40_49': 1, 'fg_missed_50_59': 0, 'fg_missed_60_': 0,
            'pat_att': 20, 'pat_made': 19, 'pat_missed': 1,
        }])

        result = transform_nflverse_kicking_to_hard_stats(raw_kicking, _player_index_fixture(), 'nflverse kicking test', '2026-09-08T00:00:00Z')

        expected_columns = get_workbook_schema('stats_nflverse_year')['kicker_stats_season']['columns']
        self.assertListEqual(list(result.columns), expected_columns)
        row = result.iloc[0]
        self.assertEqual(row['fg_made_0_39'], 2 + 3 + 3)  # 0-19 + 20-29 + 30-39
        self.assertEqual(row['fg_made_40_49'], 2)
        self.assertEqual(row['fg_made_50_plus'], 0)  # 50-59 + 60+
        self.assertEqual(row['fg_missed_0_39'], 1)
        self.assertEqual(row['player_id'], '111')  # resolved via the crosswalk fixture (Josh Allen -> 111)


class TransformEspnProjectionsTests(unittest.TestCase):
    def test_yardage_fields_are_scaled_to_a_season_but_counts_are_not(self):
        # Real values pulled live 2026-09-08 for Josh Allen: passingYards=232.19 is a per-game
        # rate (*17 games = 3947, matching the known season total) while passingAttempts=508.29
        # is already a season total — see fetch_espn_player_projections' docstring.
        raw = pd.DataFrame([{
            'espn_id': '3918298', 'full_name': 'Josh Allen', 'team': 'BUF', 'position': 'QB',
            'projected_total_points': 434.59,
            'passingAttempts': 508.29, 'passingCompletions': 340.0, 'passingYards': 232.19,
            'passingTouchdowns': 26.32, 'passingInterceptions': 11.61, 'passingTimesSacked': 36.22,
            'rushingAttempts': 116.42, 'rushingYards': 34.14, 'rushingTouchdowns': 12.47,
        }])

        result = transform_espn_projections_to_official_model(raw, 'ESPN live test', '2026-09-08T06:00:00Z', games_target=17)

        expected_columns = get_workbook_schema('2_proj_all_global_y')['projections_current']['columns']
        self.assertListEqual(list(result.columns), expected_columns)
        row = result.iloc[0]
        self.assertEqual(row['player_id'], '3918298')
        self.assertAlmostEqual(row['proj_pass_yd'], 232.19 * 17, places=1)
        self.assertAlmostEqual(row['proj_pass_att'], 508.29)  # NOT scaled — already a season total
        self.assertAlmostEqual(row['proj_pass_td'], 26.32)
        self.assertEqual(row['proj_fantasy_pts_published'], 434.59)
        self.assertEqual(row['quality'], 'ESPN_LIVE_API')
        self.assertEqual(row['source_data_as_of'], '2026-09-08')

    def test_combines_kickoff_and_punt_returns_into_one_metric(self):
        # Regression (found 2026-09-09): KaVontae Turpin, an individual return specialist, was
        # invisible to the engine entirely — his own per-player breakdown carries kickoff/punt
        # return yards and TDs that were never being read at all. Real values pulled live
        # 2026-09-09.
        raw = pd.DataFrame([{
            'espn_id': '3676833', 'full_name': 'KaVontae Turpin', 'team': 'DAL', 'position': 'WR',
            'projected_total_points': 253.43,
            'kickoffReturnYards': 1807.69472, 'puntReturnYards': 238.0417462,
            'kickoffReturnTouchdowns': 0.246341219, 'puntReturnTouchdowns': 0.292742306,
        }])
        result = transform_espn_projections_to_official_model(raw, 'ESPN live test', '2026-09-09T06:00:00Z', games_target=17)
        row = result.iloc[0]
        # NOT scaled by games_target — already season totals, unlike passingYards/rushingYards/
        # receivingYards (a *17 read of 1807.7 would be an absurd 30,731-yard season).
        self.assertAlmostEqual(row['proj_return_yd'], 1807.69472 + 238.0417462)
        self.assertAlmostEqual(row['proj_return_td'], 0.246341219 + 0.292742306)

    def test_missing_return_fields_contribute_zero_not_none(self):
        raw = pd.DataFrame([{'espn_id': '1', 'full_name': 'Non Returner', 'team': 'BUF', 'position': 'WR', 'projected_total_points': 100.0}])
        result = transform_espn_projections_to_official_model(raw, 'ESPN live test', '2026-09-09T06:00:00Z')
        self.assertEqual(result.iloc[0]['proj_return_yd'], 0)
        self.assertEqual(result.iloc[0]['proj_return_td'], 0)

    def test_dst_rows_only_carry_the_point_total_not_offense_metrics(self):
        raw = pd.DataFrame([{
            'espn_id': '-16034', 'full_name': 'Texans D/ST', 'team': 'HOU', 'position': 'D/ST',
            'projected_total_points': 314.4, 'defensiveSacks': 43.4,  # present in the raw pull, not an offense metric
        }])

        result = transform_espn_projections_to_official_model(raw, 'ESPN live test', '2026-09-08T06:00:00Z')

        row = result.iloc[0]
        self.assertEqual(row['proj_fantasy_pts_published'], 314.4)
        self.assertIsNone(row['proj_pass_yd'])
        self.assertEqual(row['quality'], 'DST_ESPN_LIVE')


class TransformEspnScoringSettingsTests(unittest.TestCase):
    def test_maps_each_category_to_a_rule_row(self):
        raw_settings = pd.DataFrame([
            {'abbr': 'FG0', 'label': 'FG Made (0-39 yards)', 'id': 80, 'points': 2.0},
            {'abbr': 'PAT', 'label': 'Each PAT Made', 'id': 86, 'points': 1.0},
        ])

        result = transform_espn_scoring_settings_to_rules(raw_settings, 'ESPN live test', '2026-09-08T00:00:00Z')

        self.assertEqual(len(result), 2)
        self.assertIn('FG0', result.iloc[0]['rule_name'])
        self.assertEqual(result.iloc[0]['value'], 2.0)
        self.assertIn('2026-09-08T00:00:00Z', result.iloc[0]['note'])

    def test_log_shape_has_explicit_pulled_at_and_incrementing_log_id(self):
        raw_settings = pd.DataFrame([
            {'abbr': 'FG0', 'label': 'FG Made (0-39 yards)', 'id': 80, 'points': 2.0},
            {'abbr': 'PAT', 'label': 'Each PAT Made', 'id': 86, 'points': 1.0},
        ])

        result = transform_espn_scoring_settings_to_rules_log(raw_settings, start_log_id=5, pulled_at='2026-09-08T00:00:00Z', source_name='ESPN live test')

        self.assertListEqual(list(result['log_id']), [5, 6])
        self.assertEqual(result.iloc[0]['pulled_at'], '2026-09-08T00:00:00Z')
        self.assertEqual(result.iloc[1]['value'], 1.0)


class TransformWeekScoreTests(unittest.TestCase):
    def _raw_fixture(self) -> pd.DataFrame:
        return pd.DataFrame([{
            'team': 'CzechMate', 'player_id': '4426515', 'player_name': 'Puka Nacua',
            'pos': 'WR', 'nfl_team': 'LAR', 'slot': 'WR', 'week_score_pts': 9.71,
        }])

    def test_current_shape_carries_the_week_and_this_leagues_score(self):
        result = transform_week_score_to_current(self._raw_fixture(), week=1, source_name='ESPN box score test', pulled_at='2026-09-09T00:00:00Z')

        self.assertEqual(len(result), 1)
        row = result.iloc[0]
        self.assertEqual(row['week'], 1)
        self.assertEqual(row['week_score_pts'], 9.71)
        self.assertEqual(row['source_data_as_of'], '2026-09-09')
        self.assertEqual(row['source'], 'ESPN box score test')
        expected_columns = get_workbook_schema('scoring_external_week')['week_score_current']['columns']
        self.assertEqual(list(result.columns), expected_columns)

    def test_log_shape_has_explicit_log_id_and_matches_schema(self):
        result = transform_week_score_to_log(self._raw_fixture(), week=1, start_log_id=7, source_name='ESPN box score test', pulled_at='2026-09-09T00:00:00Z')

        self.assertEqual(list(result['log_id']), [7])
        self.assertEqual(result.iloc[0]['week_score_pts'], 9.71)
        expected_columns = get_workbook_schema('scoring_external_week')['week_score_log']['columns']
        self.assertEqual(list(result.columns), expected_columns)


class TransformProjectionsToExternalGeneralTests(unittest.TestCase):
    def test_extracts_just_the_published_total_per_source(self):
        projections_current = pd.DataFrame([
            {'player_id': '1', 'player_name': 'Josh Allen', 'pos': 'QB', 'team': 'BUF', 'source': 'espn_live',
             'season': '2026', 'proj_fantasy_pts_published': 434.6, 'source_data_as_of': '2026-09-08', 'pulled_at': '2026-09-08T00:00:00Z'},
        ])
        result = transform_projections_to_external_general(projections_current)
        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0]['external_general_pts'], 434.6)
        self.assertNotIn('proj_fantasy_pts_published', result.columns)

    def test_rows_with_no_published_total_are_dropped(self):
        projections_current = pd.DataFrame([
            {'player_id': '1', 'player_name': 'Nobody', 'pos': 'WR', 'team': 'FA', 'source': 'manual',
             'season': '2026', 'proj_fantasy_pts_published': None, 'source_data_as_of': '2026-09-08', 'pulled_at': '2026-09-08T00:00:00Z'},
        ])
        result = transform_projections_to_external_general(projections_current)
        self.assertEqual(len(result), 0)

    def test_empty_input_returns_empty(self):
        result = transform_projections_to_external_general(pd.DataFrame())
        self.assertEqual(len(result), 0)


class TransformWeekBoxScoreToProjTests(unittest.TestCase):
    def test_maps_the_flattened_breakdown_with_no_scaling(self):
        # DeVonta Smith, week 1 (real pull 2026-09-09) — no *17 here, unlike the season version.
        raw = pd.DataFrame([{
            'player_id': '4241478', 'player_name': 'DeVonta Smith', 'pos': 'WR', 'nfl_team': 'PHI',
            'team': 'Team Minion', 'slot': 'WR', 'week_score_pts': 9.71,
            'receivingYards': 68.26363654, 'receivingTouchdowns': 0.443681387,
            'receivingReceptions': 5.328142248, 'lostFumbles': 0.033334055,
        }])
        result = transform_week_box_score_to_proj(raw, week=1, source_name='box score test', pulled_at='2026-09-09T00:00:00Z')

        self.assertEqual(len(result), 1)
        row = result.iloc[0]
        self.assertEqual(row['week'], 1)
        self.assertAlmostEqual(row['proj_rec_yd'], 68.26363654)
        self.assertAlmostEqual(row['proj_rec_td'], 0.443681387)
        self.assertAlmostEqual(row['proj_fumbles_lost'], 0.033334055)
        self.assertIsNone(row['proj_pass_yd'])  # not a QB, key absent from the breakdown
        self.assertEqual(row['proj_fantasy_pts_published'], 9.71)

    def test_combines_kickoff_and_punt_returns_into_one_metric(self):
        raw = pd.DataFrame([{
            'player_id': '3676833', 'player_name': 'KaVontae Turpin', 'pos': 'WR', 'nfl_team': 'DAL',
            'team': 'CzechMate', 'slot': 'WR', 'week_score_pts': 20.0,
            'kickoffReturnYards': 62.0, 'puntReturnYards': 14.0,
            'kickoffReturnTouchdowns': 0.02, 'puntReturnTouchdowns': 0.03,
        }])
        result = transform_week_box_score_to_proj(raw, week=1, source_name='box score test', pulled_at='2026-09-09T00:00:00Z')
        row = result.iloc[0]
        self.assertAlmostEqual(row['proj_return_yd'], 76.0)
        self.assertAlmostEqual(row['proj_return_td'], 0.05)

    def test_empty_breakdown_produces_all_none_metrics_not_an_error(self):
        # A player with no games this week (e.g. suspended) — box_scores() itself already
        # returns an empty projected_breakdown for them (see support_sources' own docstring).
        raw = pd.DataFrame([{
            'player_id': '4404222', 'player_name': 'Josh Jacobs', 'pos': 'RB', 'nfl_team': 'GB',
            'team': 'Champa Bay', 'slot': 'BE', 'week_score_pts': 0.0,
        }])
        result = transform_week_box_score_to_proj(raw, week=1, source_name='box score test', pulled_at='2026-09-09T00:00:00Z')

        row = result.iloc[0]
        self.assertIsNone(row['proj_rush_yd'])
        self.assertEqual(row['proj_fantasy_pts_published'], 0.0)

    def test_column_order_matches_schema(self):
        raw = pd.DataFrame([{
            'player_id': '1', 'player_name': 'X', 'pos': 'WR', 'nfl_team': 'BUF',
            'team': 'CzechMate', 'slot': 'WR', 'week_score_pts': 1.0,
        }])
        result = transform_week_box_score_to_proj(raw, week=1, source_name='src', pulled_at='2026-09-09T00:00:00Z')
        expected_columns = get_workbook_schema('proj_espn_week')['week_proj_current']['columns']
        self.assertListEqual(list(result.columns), expected_columns)

    def test_log_variant_adds_incrementing_log_id_and_matches_schema(self):
        raw = pd.DataFrame([
            {'player_id': '1', 'player_name': 'X', 'pos': 'WR', 'nfl_team': 'BUF', 'team': 'CzechMate', 'slot': 'WR', 'week_score_pts': 1.0},
            {'player_id': '2', 'player_name': 'Y', 'pos': 'RB', 'nfl_team': 'BUF', 'team': 'CzechMate', 'slot': 'RB', 'week_score_pts': 2.0},
        ])
        result = transform_week_box_score_to_proj_log(raw, week=1, start_log_id=5, source_name='src', pulled_at='2026-09-09T00:00:00Z')
        self.assertListEqual(list(result['log_id']), [5, 6])
        expected_columns = get_workbook_schema('proj_espn_week')['week_proj_log']['columns']
        self.assertListEqual(list(result.columns), expected_columns)


class TransactionDedupTests(unittest.TestCase):
    def _rows(self, *entries):
        return pd.DataFrame([{'log_id': log_id, 'date': date, 'team': 'CzechMate', 'action': action, 'player_id': player_id,
                              'player_name': 'x', 'counter_team': None, 'note': None, 'source': 's'}
                             for log_id, date, action, player_id in entries])

    def test_drops_transactions_already_logged_even_with_other_id_type(self):
        logged = self._rows((1, '2026-10-27T08:57:30Z', 'DROPPED', 3042519))
        fetched = self._rows((10, '2026-10-27T08:57:30Z', 'DROPPED', '3042519'), (11, '2026-10-28T07:23:36Z', 'WAIVER ADDED', 4686472))
        result = drop_logged_transactions(fetched, logged)
        self.assertListEqual(list(result['player_id']), [4686472])

    def test_drops_repeats_within_one_fetch_and_keeps_all_without_a_log(self):
        fetched = self._rows((10, 'd1', 'FA ADDED', -16003), (11, 'd1', 'FA ADDED', -16003), (12, 'd1', 'DROPPED', -16034))
        result = drop_logged_transactions(fetched, pd.DataFrame())
        self.assertEqual(len(result), 2)

    def test_dedupe_log_keeps_the_earliest_log_id(self):
        logged = self._rows((962, 'd1', 'DROPPED', 7), (786, 'd1', 'DROPPED', 7), (5, 'd2', 'DROPPED', 7))
        result = dedupe_transaction_log(logged)
        self.assertListEqual(list(result['log_id']), [5, 786])


class TransformNflverseInjuriesTests(unittest.TestCase):
    def test_practice_status_with_espn_id_regular_season_only(self):
        raw = pd.DataFrame([
            {'season': 2026, 'game_type': 'REG', 'team': 'GB', 'week': 8, 'gsis_id': 'G1', 'position': 'WR', 'full_name': 'Christian Watson',
             'report_primary_injury': 'Ribs', 'report_status': 'Questionable', 'practice_primary_injury': 'Ribs',
             'practice_status': 'Limited Participation in Practice'},
            {'season': 2026, 'game_type': 'PRE', 'team': 'GB', 'week': 1, 'gsis_id': 'G1', 'position': 'WR', 'full_name': 'Christian Watson',
             'report_primary_injury': None, 'report_status': None, 'practice_primary_injury': None, 'practice_status': None},
        ])
        players = pd.DataFrame([{'gsis_id': 'G1', 'espn_id': '4248528.0'}])
        result = transform_nflverse_injuries_to_report(raw, players, 2026, 'src', 'now')
        self.assertListEqual(list(result.columns), get_workbook_schema('stats_nflverse_year')['injury_report_weekly']['columns'])
        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0]['player_id'], '4248528')
        self.assertEqual(result.iloc[0]['practice_status'], 'Limited Participation in Practice')


class TransformNflverseDepthChartTests(unittest.TestCase):
    def _snapshot(self, dt, team, pos_abb, gsis_id, name, rank):
        return {'dt': dt, 'team': team, 'player_name': name, 'espn_id': 100 + rank, 'gsis_id': gsis_id,
                'pos_abb': pos_abb, 'pos_slot': 5, 'pos_rank': rank}

    def _raw(self):
        return pd.DataFrame([
            self._snapshot('2026-08-20T07:00:00Z', 'DEN', 'KR', 'A', 'Harvey', 1),   # before September: ignored
            self._snapshot('2026-09-01T07:00:00Z', 'DEN', 'KR', 'A', 'Harvey', 1),
            self._snapshot('2026-09-01T07:00:00Z', 'DEN', 'KR', 'B', 'Mims', 2),
            self._snapshot('2026-09-01T07:00:00Z', 'DEN', 'LT', 'C', 'Tackle', 1),   # not a fantasy position
            self._snapshot('2026-09-02T03:00:00Z', 'DEN', 'KR', 'A', 'Harvey', 1),   # earlier snapshot of the day: ignored
            self._snapshot('2026-09-02T07:00:00Z', 'DEN', 'KR', 'B', 'Mims', 1),
            self._snapshot('2026-09-02T07:00:00Z', 'DEN', 'PR', 'B', 'Mims', 1),
        ])

    def test_current_is_the_latest_day_fantasy_positions(self):
        result = transform_nflverse_depth_charts_to_current(self._raw(), 2026, 'src', 'now')
        self.assertListEqual(list(result.columns), get_workbook_schema('stats_nflverse_year')['depth_chart_current']['columns'])
        self.assertListEqual(sorted(result['pos_abb']), ['KR', 'PR'])
        self.assertTrue((result['depth_date'] == '2026-09-02').all())

    def test_changes_initial_up_new_removed(self):
        result = transform_nflverse_depth_charts_to_changes(self._raw(), 2026, 'src', 'now')
        self.assertListEqual(list(result.columns), get_workbook_schema('stats_nflverse_year')['depth_chart_changes']['columns'])
        by_key = {(row['depth_date'], row['pos_abb'], row['player_name']): row['change'] for _, row in result.iterrows()}
        self.assertEqual(by_key, {
            ('2026-09-01', 'KR', 'Harvey'): 'initial', ('2026-09-01', 'KR', 'Mims'): 'initial',
            ('2026-09-02', 'KR', 'Mims'): 'up', ('2026-09-02', 'PR', 'Mims'): 'new', ('2026-09-02', 'KR', 'Harvey'): 'removed',
        })


class MissingSnapTeamWeeksTests(unittest.TestCase):
    def test_lists_team_weeks_without_any_snap_share(self):
        usage = pd.DataFrame([
            {'week': 8, 'team': 'SEA', 'offense_pct': None}, {'week': 8, 'team': 'SEA', 'offense_pct': None},
            {'week': 8, 'team': 'DEN', 'offense_pct': 0.29}, {'week': 8, 'team': 'DEN', 'offense_pct': None},
        ])
        self.assertListEqual(missing_snap_team_weeks(usage), [(8, 'SEA')])


if __name__ == '__main__':
    unittest.main()

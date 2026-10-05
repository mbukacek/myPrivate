"""Tests for the pure/local parts of support_sources.py — load_env_file and read_manual_import.
Everything else in that module makes a real network call and is exercised by hand against the
live sources instead (see the project's own run logs), not here.
"""
import os
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from support_sources import (
    default_week_window, load_env_file, parse_espn_bye_weeks, parse_espn_matchup_schedule, parse_espn_player_card_news,
    parse_espn_pro_schedule, parse_espn_scoring_items, parse_espn_week_market_lines, parse_espn_week_player_pool,
    read_manual_import, summarize_nflverse_kicking_season,
)


class LoadEnvFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.env_path = Path(self.tmp_dir.name) / '.env'
        self._saved_test_key = os.environ.pop('SEASON_TOOLS_TEST_KEY', None)

    def tearDown(self):
        os.environ.pop('SEASON_TOOLS_TEST_KEY', None)
        if self._saved_test_key is not None:
            os.environ['SEASON_TOOLS_TEST_KEY'] = self._saved_test_key
        self.tmp_dir.cleanup()

    def test_loads_key_value_pairs_and_skips_comments_and_blanks(self):
        self.env_path.write_text('# comment\nSEASON_TOOLS_TEST_KEY=hello\n\nOTHER=1\n', encoding='utf-8')
        load_env_file(self.env_path)
        self.assertEqual(os.environ.get('SEASON_TOOLS_TEST_KEY'), 'hello')

    def test_does_not_override_a_real_env_var_already_set(self):
        os.environ['SEASON_TOOLS_TEST_KEY'] = 'real_value'
        self.env_path.write_text('SEASON_TOOLS_TEST_KEY=from_file\n', encoding='utf-8')
        load_env_file(self.env_path)
        self.assertEqual(os.environ.get('SEASON_TOOLS_TEST_KEY'), 'real_value')

    def test_missing_file_is_a_silent_no_op(self):
        missing_path = Path(self.tmp_dir.name) / 'does_not_exist.env'
        load_env_file(missing_path)  # must not raise


class ReadManualImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_renames_columns_per_map_csv(self):
        csv_path = Path(self.tmp_dir.name) / 'export.csv'
        pd.DataFrame([
            {'Player': 'Josh Allen', 'Team': 'BUF', 'FPTS': 369.2},
            {'Player': 'Jahmyr Gibbs', 'Team': 'DET', 'FPTS': 305.1},
        ]).to_csv(csv_path, index=False)

        column_map = {'Player': 'player', 'Team': 'team', 'FPTS': 'proj_fantasy_pts_published'}
        result = read_manual_import(csv_path, column_map)

        self.assertListEqual(list(result.columns), ['player', 'team', 'proj_fantasy_pts_published'])
        self.assertEqual(result.iloc[0]['player'], 'Josh Allen')

    def test_renames_columns_per_map_xlsx(self):
        xlsx_path = Path(self.tmp_dir.name) / 'export.xlsx'
        pd.DataFrame([{'Player': 'Josh Allen', 'Team': 'BUF'}]).to_excel(xlsx_path, index=False)

        result = read_manual_import(xlsx_path, {'Player': 'player', 'Team': 'team'})

        self.assertListEqual(list(result.columns), ['player', 'team'])


class DefaultWeekWindowTests(unittest.TestCase):
    def test_offsets_are_clipped_to_the_season(self):
        self.assertListEqual(default_week_window(1, None, (-1, 0)), [1])
        self.assertListEqual(default_week_window(5, None, (-1, 0)), [4, 5])
        self.assertListEqual(default_week_window(18, None, (0, 1)), [18])

    def test_requested_week_wins(self):
        self.assertListEqual(default_week_window(5, 2, (-1, 0)), [2])


class ParseEspnProScheduleTests(unittest.TestCase):
    def test_week_game_per_team_with_utc_kickoff_and_bye_omitted(self):
        # Real shape (get_pro_schedule, 2026-09-14): DEN (7) at KC (12), Monday night week 1.
        game = {'awayProTeamId': 7, 'homeProTeamId': 12, 'date': 1789431300000, 'statsOfficial': False}
        raw = {'settings': {'proTeams': [
            {'id': 12, 'proGamesByScoringPeriod': {'1': [game]}},
            {'id': 7, 'proGamesByScoringPeriod': {'1': [game]}},
            {'id': 34, 'proGamesByScoringPeriod': {'2': [game]}},  # no week 1 game
        ]}}

        schedule = parse_espn_pro_schedule(raw, 1)

        self.assertSetEqual(set(schedule), {12, 7})
        self.assertEqual(schedule[12]['opponent'], 'DEN')
        self.assertEqual(schedule[7]['opponent'], 'KC')
        self.assertEqual(schedule[7]['kickoff_utc'], '2026-09-15T00:15:00Z')


class ParseEspnWeekPlayerPoolTests(unittest.TestCase):
    def test_picks_this_weeks_actual_and_projected_lines(self):
        entries = [
            {'onTeamId': 18, 'status': 'ONTEAM', 'player': {
                'id': 3918298, 'fullName': 'Josh Allen', 'defaultPositionId': 1, 'proTeamId': 2, 'injuryStatus': 'ACTIVE',
                'stats': [
                    {'scoringPeriodId': 1, 'statSourceId': 0, 'statSplitTypeId': 1, 'appliedTotal': 42.5, 'stats': {'3': 334.0}},
                    {'scoringPeriodId': 1, 'statSourceId': 1, 'statSplitTypeId': 1, 'appliedTotal': 22.6, 'stats': {'3': 250.0}},
                    {'scoringPeriodId': 0, 'statSourceId': 0, 'statSplitTypeId': 0, 'appliedTotal': 42.5, 'stats': {'3': 334.0}},
                ],
            }},
            {'onTeamId': 0, 'status': 'FREEAGENT', 'player': {
                'id': 1, 'fullName': 'Some Punter', 'defaultPositionId': 7, 'proTeamId': 2, 'stats': [],
            }},
            {'onTeamId': 0, 'status': 'FREEAGENT', 'player': {
                'id': 2, 'fullName': 'Idle Receiver', 'defaultPositionId': 3, 'proTeamId': 2, 'injuryStatus': 'OUT', 'stats': [],
            }},
        ]
        schedule = {2: {'opponent': 'HOU', 'kickoff_utc': '2026-09-13T17:00:00Z', 'stats_official': False}}

        result = parse_espn_week_player_pool(entries, 1, {18: 'CzechMate'}, schedule).set_index('player_id')

        self.assertListEqual(sorted(result.index), ['2', '3918298'])  # punter position dropped
        self.assertEqual(result.loc['3918298', 'pos'], 'QB')
        self.assertEqual(result.loc['3918298', 'nfl_team'], 'BUF')
        self.assertEqual(result.loc['3918298', 'fantasy_team'], 'CzechMate')
        self.assertEqual(result.loc['3918298', 'actual_pts'], 42.5)
        self.assertEqual(result.loc['3918298', 'proj_stats'], {'3': 250.0})
        self.assertIsNone(result.loc['2', 'fantasy_team'])
        self.assertIsNone(result.loc['2', 'actual_stats'])


class ParseEspnWeekPlayerPoolSeasonTests(unittest.TestCase):
    def test_season_lines_are_told_apart_by_season_id_and_waiver_data_rides_along(self):
        # Real shape (Dallas Goedert, week 2 request, 2026-09-14): the season-long lines of BOTH
        # 2025 and 2026 come back, distinguishable only by seasonId.
        entries = [{'onTeamId': 0, 'status': 'WAIVERS', 'waiverProcessDate': 1789542000000, 'rosterLocked': True, 'lineupLocked': True, 'player': {
            'id': 3121023, 'fullName': 'Dallas Goedert', 'defaultPositionId': 4, 'proTeamId': 21, 'injuryStatus': 'ACTIVE',
            'ownership': {'percentOwned': 91.79, 'percentChange': 0.02, 'percentStarted': 62.75},
            'stats': [
                {'seasonId': 2026, 'scoringPeriodId': 2, 'statSourceId': 1, 'statSplitTypeId': 1, 'appliedTotal': 6.4, 'stats': {'42': 45.0}},
                {'seasonId': 2025, 'scoringPeriodId': 0, 'statSourceId': 0, 'statSplitTypeId': 0, 'appliedTotal': 126.1, 'stats': {'42': 700.0}},
                {'seasonId': 2026, 'scoringPeriodId': 0, 'statSourceId': 0, 'statSplitTypeId': 0, 'appliedTotal': 20.2, 'stats': {'42': 77.0}},
                {'seasonId': 2025, 'scoringPeriodId': 0, 'statSourceId': 1, 'statSplitTypeId': 0, 'appliedTotal': 93.21, 'stats': {'42': 600.0}},
                {'seasonId': 2026, 'scoringPeriodId': 0, 'statSourceId': 1, 'statSplitTypeId': 0, 'appliedTotal': 107.89, 'stats': {'42': 650.0}},
            ],
        }}]

        row = parse_espn_week_player_pool(entries, 2, {}, {}, season=2026).iloc[0]

        self.assertEqual(row['season_proj_stats'], {'42': 650.0})
        self.assertEqual(row['season_actual_stats'], {'42': 77.0})
        self.assertEqual(row['prev_season_actual_stats'], {'42': 700.0})
        self.assertEqual(row['proj_stats'], {'42': 45.0})
        self.assertEqual(row['waiver_process_utc'], '2026-09-16T07:00:00Z')
        self.assertEqual(row['pct_owned'], 91.79)
        self.assertTrue(row['roster_locked'])


class ParseEspnScoringItemsTests(unittest.TestCase):
    def test_dst_override_including_an_explicit_zero(self):
        items = [
            {'statId': 3, 'points': 0.05},
            {'statId': 124, 'points': 0.0, 'pointsOverrides': {'16': -3.0}},
            {'statId': 99, 'points': 1.0, 'pointsOverrides': {'16': 0.0}},
        ]
        result = parse_espn_scoring_items(items).set_index('stat_id')

        self.assertEqual(result.loc[3, 'points_dst'], 0.05)
        self.assertEqual(result.loc[124, 'points_dst'], -3.0)
        self.assertEqual(result.loc[99, 'points_dst'], 0.0)
        self.assertEqual(result.loc[3, 'abbr'], 'PY')


class ParseEspnMatchupScheduleTests(unittest.TestCase):
    def test_live_decided_future_and_bye(self):
        schedule = [
            {'id': 1, 'matchupPeriodId': 1, 'winner': 'UNDECIDED',
             'home': {'teamId': 14, 'totalPoints': 0.0, 'totalPointsLive': 96.8, 'totalProjectedPointsLive': 114.9},
             'away': {'teamId': 7, 'totalPoints': 0.0, 'totalPointsLive': 146.0, 'totalProjectedPointsLive': 150.1}},
            {'id': 2, 'matchupPeriodId': 2, 'winner': 'HOME', 'home': {'teamId': 14, 'totalPoints': 120.5}, 'away': {'teamId': 7, 'totalPoints': 99.0}},
            {'id': 3, 'matchupPeriodId': 3, 'winner': 'UNDECIDED', 'home': {'teamId': 14, 'totalPoints': 0.0}, 'away': {'teamId': 7, 'totalPoints': 0.0}},
            {'id': 4, 'matchupPeriodId': 3, 'winner': 'UNDECIDED', 'home': {'teamId': 18, 'totalPoints': 0.0}},
        ]
        result = parse_espn_matchup_schedule(schedule, {14: 'Team Minion', 7: 'Champa Bay', 18: 'CzechMate'}, {1: 1, 2: 2, 3: 3}).set_index('matchup_id')

        self.assertEqual(result.loc[1, 'score_home'], 96.8)
        self.assertFalse(result.loc[1, 'result_locked'])
        self.assertEqual(result.loc[2, 'score_away'], 99.0)
        self.assertTrue(result.loc[2, 'result_locked'])
        self.assertTrue(pd.isna(result.loc[3, 'score_home']))  # not played: no fake 0.0
        self.assertIsNone(result.loc[4, 'team_away'])


class ParseEspnWeekMarketLinesTests(unittest.TestCase):
    def test_signed_spread_and_implied_points_per_team(self):
        # Real shape (site.api.espn.com scoreboard, week 3 2026, DAL vs BAL, confirmed live
        # 2026-09-24): 'spread'/'details' are phrased for whichever side is favored, but
        # pointSpread.{home,away}.close.line already carries the correct sign per team.
        events = [{
            'date': '2026-09-27T20:25Z',
            'competitions': [{
                'date': '2026-09-27T20:25Z',
                'competitors': [
                    {'homeAway': 'home', 'team': {'abbreviation': 'DAL'}},
                    {'homeAway': 'away', 'team': {'abbreviation': 'BAL'}},
                ],
                'odds': [{
                    'provider': {'name': 'DraftKings'},
                    'details': 'BAL -3.5',
                    'spread': 3.5,
                    'overUnder': 52.5,
                    'pointSpread': {
                        'home': {'close': {'line': '+3.5'}},
                        'away': {'close': {'line': '-3.5'}},
                    },
                }],
            }],
        }]

        result = parse_espn_week_market_lines(events, 3).set_index('nfl_team')

        self.assertEqual(result.loc['DAL', 'opponent'], 'BAL')
        self.assertEqual(result.loc['DAL', 'team_spread'], 3.5)
        self.assertEqual(result.loc['DAL', 'implied_team_points'], 24.5)
        self.assertEqual(result.loc['BAL', 'team_spread'], -3.5)
        self.assertEqual(result.loc['BAL', 'implied_team_points'], 28.0)
        self.assertEqual(result.loc['DAL', 'provider'], 'DraftKings')

    def test_missing_odds_still_emits_both_team_rows_with_blank_fields(self):
        events = [{
            'competitions': [{
                'date': '2026-10-04T17:00Z',
                'competitors': [
                    {'homeAway': 'home', 'team': {'abbreviation': 'TEN'}},
                    {'homeAway': 'away', 'team': {'abbreviation': 'NE'}},
                ],
                'odds': [],
            }],
        }]

        result = parse_espn_week_market_lines(events, 4).set_index('nfl_team')

        self.assertListEqual(sorted(result.index), ['NE', 'TEN'])
        self.assertIsNone(result.loc['TEN', 'team_spread'])
        self.assertIsNone(result.loc['TEN', 'implied_team_points'])


class ParseEspnPlayerCardNewsTests(unittest.TestCase):
    def test_extracts_each_labelled_blurb(self):
        # Real shape (Trevor Lawrence player card, confirmed live 2026-09-29): server-rendered,
        # label and text as separate elements inside one <p class="FantasyNews__item">.
        html = (
            '<div><p class="FantasyNews__item pt4 n6 nws">'
            '<b class="FantasyNews__label">News<!-- -->: </b>'
            '<span class="FantasyNews__relDate">11 hours ago</span>'
            '<span class="FantasyNews__content">Lawrence completed 19 of 29 passes for 182 yards with three touchdowns.</span>'
            '</p>'
            '<p class="FantasyNews__item pt4 n6">'
            '<b class="FantasyNews__label">Spin<!-- -->: </b>'
            '<span>Lawrence&#x27;s passing yardage continued its downward trend.</span>'
            '</p>'
            '<p class="FantasyNews__item pt4 n6 prjctn">'
            '<b class="FantasyNews__label">ESPN Fantasy Projection<!-- -->: </b>'
            '<span>Well positioned for mid-to-back-end QB1 production.</span>'
            '</p></div>'
        )

        result = parse_espn_player_card_news(html, '4360310', 'Trevor Lawrence').set_index('category')

        self.assertListEqual(sorted(result.index), ['ESPN Fantasy Projection', 'News', 'Spin'])
        self.assertEqual(result.loc['News', 'player_id'], '4360310')
        self.assertEqual(result.loc['News', 'player_name'], 'Trevor Lawrence')
        self.assertIn('three touchdowns', result.loc['News', 'text'])
        self.assertNotEqual(result.loc['News', 'text'], '11 hours ago')  # relDate span, not the content
        self.assertIn('QB1 production', result.loc['ESPN Fantasy Projection', 'text'])

    def test_page_with_no_blurbs_is_an_empty_frame_not_an_error(self):
        result = parse_espn_player_card_news('<div>no fantasy news here</div>', '1', 'Nobody')
        self.assertEqual(len(result), 0)
        self.assertListEqual(list(result.columns), ['player_id', 'player_name', 'category', 'text'])


class SummarizeNflverseKickingSeasonTests(unittest.TestCase):
    def _weekly_row(self, name, position, week, fg_made, season_type='REG'):
        return {
            'player_id': f'00-{name}', 'player_display_name': name, 'position': position, 'team': 'HOU',
            'season': 2025, 'week': week, 'season_type': season_type,
            'fg_made': fg_made, 'fg_att': fg_made, 'pat_made': 1, 'pat_att': 1, 'fg_made_list': '45;50',
        }

    def test_only_kicker_rows_in_the_regular_season_are_summed_per_player(self):
        # Regression (found 2026-09-14): the stats_player release puts kickers in the same file as
        # every position, with fg_/pat_ columns (zeros) on everyone — without the position filter
        # every offensive player would become a zero-attempt kicker row.
        weekly = pd.DataFrame([
            self._weekly_row('Fairbairn', 'K', 1, 2),
            self._weekly_row('Fairbairn', 'K', 2, 3),
            self._weekly_row('Fairbairn', 'K', 19, 4, season_type='POST'),
            self._weekly_row('Nacua', 'WR', 1, 0),
        ])

        result = summarize_nflverse_kicking_season(weekly, 2025)

        self.assertEqual(len(result), 1)
        row = result.iloc[0]
        self.assertEqual(row['player_display_name'], 'Fairbairn')
        self.assertEqual(row['games'], 2)
        self.assertEqual(row['fg_made'], 5)
        self.assertNotIn('fg_made_list', result.columns)  # text column, not summable


class ParseEspnByeWeeksTests(unittest.TestCase):
    def test_bye_weeks_are_keyed_by_the_same_abbreviations_as_nfl_team(self):
        raw = {'settings': {'proTeams': [
            {'id': 12, 'abbrev': 'KC', 'byeWeek': 5},
            {'id': 9, 'abbrev': 'GB', 'byeWeek': 9},
            {'id': 0, 'abbrev': 'FA', 'byeWeek': 0},  # ESPN's placeholder team
        ]}}
        self.assertEqual(parse_espn_bye_weeks(raw), {'KC': 5, 'GB': 9})


if __name__ == '__main__':
    unittest.main()

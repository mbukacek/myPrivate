"""Tests for support_kicker_model.py — pure logic, no network. Uses a small synthetic scoring
map matching the real ESPN league settings shape (abbr/points), not the live pull itself.
"""
import unittest

import pandas as pd

from support_kicker_model import (
    MIN_GAMES_FOR_PERSONAL_HISTORY, build_league_average_profile, build_points_by_abbr,
    compute_kicker_points, filter_players_with_current_team, get_espn_kicker_scoring_map,
    map_espn_week_breakdown_to_bands, project_kicker_season,
)


def _real_league_points_by_abbr() -> dict:
    # This league's actual kicker scoring rules, pulled live 2026-09-08 (espn_api
    # league.settings.scoring_format) — see run_update_ctp.py's league_scoring_rules output for
    # the full authoritative set; this is just the kicker-relevant subset for test fixtures.
    return {'FG0': 2.0, 'FG40': 3.0, 'FG50': 4.0, 'FG60': 4.0, 'FGM': -1.0, 'FGM0': -1.0, 'PAT': 1.0, 'PATM': -0.5}


class GetEspnKickerScoringMapTests(unittest.TestCase):
    def test_covers_every_kicker_stats_season_band(self):
        band_names = set(get_espn_kicker_scoring_map().keys())
        self.assertEqual(band_names, {
            'fg_made_0_39', 'fg_made_40_49', 'fg_made_50_plus',
            'fg_missed_0_39', 'fg_missed_40_49', 'fg_missed_50_plus',
            'pat_made', 'pat_missed',
        })


class BuildPointsByAbbrTests(unittest.TestCase):
    def test_builds_a_flat_dict_from_the_settings_dataframe(self):
        settings = pd.DataFrame([
            {'abbr': 'FG0', 'label': 'FG Made (0-39 yards)', 'id': 80, 'points': 2.0},
            {'abbr': 'PAT', 'label': 'Each PAT Made', 'id': 86, 'points': 1.0},
        ])
        result = build_points_by_abbr(settings)
        self.assertEqual(result, {'FG0': 2.0, 'PAT': 1.0})


class ProjectKickerSeasonTests(unittest.TestCase):
    def test_scales_a_partial_season_up_to_a_full_season(self):
        # 8 games played, made 10 FGs in the 0-39 band -> 17-game pace is 21.25
        history_row = pd.Series({
            'games': 8, 'fg_made_0_39': 10, 'fg_made_40_49': 2, 'fg_made_50_plus': 1,
            'fg_missed_0_39': 1, 'fg_missed_40_49': 1, 'fg_missed_50_plus': 0,
            'pat_made': 20, 'pat_missed': 0,
        })
        result = project_kicker_season(history_row, games_target=17)
        self.assertAlmostEqual(result['fg_made_0_39'], 10 * 17 / 8)
        self.assertAlmostEqual(result['pat_made'], 20 * 17 / 8)

    def test_zero_games_returns_all_zero_rather_than_dividing_by_zero(self):
        history_row = pd.Series({'games': 0, 'fg_made_0_39': 0})
        result = project_kicker_season(history_row, games_target=17)
        self.assertTrue(all(v == 0.0 for v in result.values()))


class BuildLeagueAverageProfileTests(unittest.TestCase):
    def test_averages_per_game_rate_across_qualifying_kickers_only(self):
        history_df = pd.DataFrame([
            {  # qualifies: enough games
                'games': MIN_GAMES_FOR_PERSONAL_HISTORY, 'fg_made_0_39': MIN_GAMES_FOR_PERSONAL_HISTORY,
                'fg_made_40_49': 0, 'fg_made_50_plus': 0, 'fg_missed_0_39': 0, 'fg_missed_40_49': 0,
                'fg_missed_50_plus': 0, 'pat_made': 0, 'pat_missed': 0,
            },
            {  # does not qualify: too few games, must be excluded from the average
                'games': 1, 'fg_made_0_39': 100, 'fg_made_40_49': 0, 'fg_made_50_plus': 0,
                'fg_missed_0_39': 0, 'fg_missed_40_49': 0, 'fg_missed_50_plus': 0,
                'pat_made': 0, 'pat_missed': 0,
            },
        ])
        result = build_league_average_profile(history_df, games_target=17)
        # only the qualifying kicker (1 fg_made_0_39 per game) should count -> 17-game pace = 17
        self.assertAlmostEqual(result['fg_made_0_39'], 17.0)

    def test_no_qualifying_kickers_returns_all_zero(self):
        history_df = pd.DataFrame([{'games': 1, 'fg_made_0_39': 5}])
        result = build_league_average_profile(history_df, games_target=17)
        self.assertTrue(all(v == 0.0 for v in result.values()))


class FilterPlayersWithCurrentTeamTests(unittest.TestCase):
    def test_drops_the_literal_string_none_not_just_python_none(self):
        # espn_api's own quirk: a teamless player's 'team' is the STRING 'None', not Python
        # None/NaN — a plain .notna() filter would miss this and let them through (regression:
        # Austin Seibert, 'team'='None', briefly ranked #1 kicker before this filter existed).
        player_index = pd.DataFrame([
            {'player_id': '1', 'full_name': 'Has A Team', 'team': 'DAL', 'position': 'K'},
            {'player_id': '2', 'full_name': 'No Team String', 'team': 'None', 'position': 'K'},
            {'player_id': '3', 'full_name': 'No Team Empty', 'team': '', 'position': 'K'},
            {'player_id': '4', 'full_name': 'No Team NaN', 'team': None, 'position': 'K'},
        ])
        result = filter_players_with_current_team(player_index)
        self.assertEqual(list(result['player_id']), ['1'])


class ComputeKickerPointsTests(unittest.TestCase):
    def test_applies_real_league_point_values(self):
        # 15 FG 0-39, 3 FG 40-49, 1 FG 50+, 1 missed 0-39, 34 PAT made, 1 PAT missed
        projected = {
            'fg_made_0_39': 15, 'fg_made_40_49': 3, 'fg_made_50_plus': 1,
            'fg_missed_0_39': 1, 'fg_missed_40_49': 0, 'fg_missed_50_plus': 0,
            'pat_made': 34, 'pat_missed': 1,
        }
        points = compute_kicker_points(projected, _real_league_points_by_abbr())
        expected = 15 * 2.0 + 3 * 3.0 + 1 * 4.0 + 1 * -1.0 + 34 * 1.0 + 1 * -0.5
        self.assertAlmostEqual(points, expected)

    def test_missing_abbr_in_settings_contributes_zero_not_an_error(self):
        points = compute_kicker_points({'fg_made_0_39': 10}, {})
        self.assertEqual(points, 0.0)


class MapEspnWeekBreakdownToBandsTests(unittest.TestCase):
    def test_maps_real_espn_week_field_names(self):
        # Brandon Aubrey, week 1 (real pull 2026-09-09)
        week_breakdown = {
            'madeFieldGoalsFrom50Plus': 0.3, 'missedFieldGoalsFrom50Plus': 0.1,
            'madeFieldGoalsFrom40To49': 0.5, 'madeFieldGoalsFromUnder40': 0.9,
            'madeExtraPoints': 2.1, 'missedExtraPoints': 0.05,
        }
        bands = map_espn_week_breakdown_to_bands(week_breakdown)
        self.assertEqual(bands['fg_made_50_plus'], 0.3)
        self.assertEqual(bands['fg_missed_50_plus'], 0.1)
        self.assertEqual(bands['fg_made_40_49'], 0.5)
        self.assertEqual(bands['fg_made_0_39'], 0.9)
        self.assertEqual(bands['pat_made'], 2.1)
        self.assertEqual(bands['fg_missed_0_39'], 0.0)  # not present this week — zero, not an error

    def test_feeds_cleanly_into_compute_kicker_points(self):
        week_breakdown = {'madeFieldGoalsFromUnder40': 1.0, 'madeExtraPoints': 2.0}
        points = compute_kicker_points(map_espn_week_breakdown_to_bands(week_breakdown), _real_league_points_by_abbr())
        self.assertAlmostEqual(points, 1.0 * 2.0 + 2.0 * 1.0)


if __name__ == '__main__':
    unittest.main()

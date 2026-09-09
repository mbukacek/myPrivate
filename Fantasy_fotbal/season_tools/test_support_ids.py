"""Tests for support_ids.py — player name/team normalization and player_id resolution."""
import unittest

import pandas as pd

from support_ids import build_player_index, normalize_name, normalize_team, resolve_player_id, resolve_player_ids


class NormalizeNameTests(unittest.TestCase):
    def test_strips_suffix_and_punctuation(self):
        self.assertEqual(normalize_name('James Cook III'), normalize_name('James Cook'))
        self.assertEqual(normalize_name("Ja'Marr Chase"), 'jamarrchase')

    def test_empty_input(self):
        self.assertEqual(normalize_name(None), '')
        self.assertEqual(normalize_name(''), '')


class NormalizeTeamTests(unittest.TestCase):
    def test_known_alias(self):
        self.assertEqual(normalize_team('LA'), 'LAR')
        self.assertEqual(normalize_team('wsh'), 'WAS')

    def test_unmapped_team_passes_through(self):
        self.assertEqual(normalize_team('BUF'), 'BUF')

    def test_empty_input(self):
        self.assertEqual(normalize_team(None), '')


class BuildPlayerIndexTests(unittest.TestCase):
    def test_drops_rows_without_espn_id(self):
        raw = pd.DataFrame([
            {'espn_id': '12345', 'full_name': 'Josh Allen', 'team': 'BUF', 'position': 'QB'},
            {'espn_id': None, 'full_name': 'Nobody Fromtail', 'team': 'BUF', 'position': 'WR'},
        ])
        index = build_player_index(raw)
        self.assertEqual(len(index), 1)
        self.assertEqual(index.iloc[0]['player_id'], '12345')
        self.assertEqual(index.iloc[0]['name_key'], normalize_name('Josh Allen'))


class ResolvePlayerIdTests(unittest.TestCase):
    def setUp(self):
        raw = pd.DataFrame([
            {'espn_id': '111', 'full_name': 'Josh Allen', 'team': 'BUF', 'position': 'QB'},
            {'espn_id': '222', 'full_name': 'James Cook III', 'team': 'BUF', 'position': 'RB'},
            {'espn_id': '333', 'full_name': 'Michael Thomas', 'team': 'NO', 'position': 'WR'},
            {'espn_id': '444', 'full_name': 'Michael Thomas', 'team': 'HOU', 'position': 'WR'},
        ])
        self.player_index = build_player_index(raw)

    def test_exact_match(self):
        result = resolve_player_id('Josh Allen', 'BUF', self.player_index)
        self.assertEqual(result['player_id'], '111')
        self.assertEqual(result['match_confidence'], 'name_team')
        self.assertFalse(result['unresolved_espn_id'])

    def test_alias_match_draft_toolchain_spelling(self):
        # Draft toolchain's own ALIAS table spells this player 'James Cook' (stats_extract.py);
        # Sleeper spells it 'James Cook III'. resolve_player_id must bridge that via the alias map.
        result = resolve_player_id('James Cook', 'BUF', self.player_index)
        self.assertEqual(result['player_id'], '222')
        self.assertFalse(result['unresolved_espn_id'])

    def test_team_disambiguates_duplicate_name(self):
        result = resolve_player_id('Michael Thomas', 'HOU', self.player_index)
        self.assertEqual(result['player_id'], '444')
        self.assertEqual(result['match_confidence'], 'name_team')

    def test_ambiguous_name_without_team_match_falls_back(self):
        # Neither NO nor HOU matches a made-up team, but a name match still exists — should not
        # silently pick the wrong one without flagging lower confidence.
        result = resolve_player_id('Michael Thomas', 'SEA', self.player_index)
        self.assertIn(result['player_id'], ('333', '444'))
        self.assertEqual(result['match_confidence'], 'name_only')

    def test_unresolved_returns_placeholder(self):
        result = resolve_player_id('Nobody At All', 'BUF', self.player_index)
        self.assertTrue(result['player_id'].startswith('UNRESOLVED::'))
        self.assertTrue(result['unresolved_espn_id'])
        self.assertEqual(result['match_confidence'], 'unresolved')


class ResolvePlayerIdsTests(unittest.TestCase):
    def test_adds_expected_columns(self):
        raw = pd.DataFrame([{'espn_id': '111', 'full_name': 'Josh Allen', 'team': 'BUF', 'position': 'QB'}])
        player_index = build_player_index(raw)
        df = pd.DataFrame([{'name': 'Josh Allen', 'team': 'BUF'}])

        result = resolve_player_ids(df, player_index, name_col='name', team_col='team')

        self.assertIn('player_id', result.columns)
        self.assertIn('match_confidence', result.columns)
        self.assertIn('unresolved_espn_id', result.columns)
        self.assertEqual(result.iloc[0]['player_id'], '111')


if __name__ == '__main__':
    unittest.main()

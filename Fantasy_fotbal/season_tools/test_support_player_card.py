"""Tests for support_player_card.py (+ the card writer in support_report_excel) — pure logic, no network."""
import tempfile
import unittest
from pathlib import Path

import openpyxl
import pandas as pd

from support_player_card import (
    build_receiving_table, build_rushing_table, build_identity_table, carry_median, carry_std, extract_rush_plays,
    extract_targets, find_player_ids, get_receiving_columns, get_receiving_styles, get_rushing_columns,
    get_rushing_styles, reconcile_rush_plays, reconcile_targets, team_snaps, team_total_yards,
)
from support_player_card_notes import build_soft_comments
from support_report_excel import write_card_sheet


def _stat(player_id, name, team, week, att=0, yd=0, rush_td=0, pass_td=0, targets=0, rec=0, rec_yd=0, rec_td=0, pass_att=0, pos='RB'):
    return {'player_id': player_id, 'player_name': name, 'pos': pos, 'team': team, 'week': week, 'rush_att': att, 'pass_att': pass_att,
            'rush_yd': yd, 'rush_td': rush_td, 'pass_td': pass_td, 'targets': targets, 'rec': rec, 'rec_yd': rec_yd,
            'rec_td': rec_td}


def _game(week, home, away, home_score=10.0, away_score=7.0):
    return {'week': week, 'home_team': home, 'away_team': away, 'home_score': home_score, 'away_score': away_score, 'game_type': 'REG'}


def _play(play_type, week, yards, team='AAA', **extra):
    row = {'week': week, 'season_type': 'REG', 'play_type': play_type, 'posteam': team, 'yards_gained': yards, 'rush_attempt': 0,
           'rusher_player_id': None, 'pass_attempt': 0, 'complete_pass': 0, 'receiver_player_id': None, 'air_yards': None,
           'yards_after_catch': None}
    row.update(extra)
    return row


def _carries(gsis_id, week, yards, team='AAA'):
    return [_play('run', week, y, team, rush_attempt=1, rusher_player_id=gsis_id) for y in yards]


def _pass(receiver, week, yards, air, complete=True, team='AAA'):
    return _play('pass', week, yards if complete else 0, team, pass_attempt=1, complete_pass=int(complete),
                 receiver_player_id=receiver, air_yards=air, yards_after_catch=(yards - air) if complete else None)


def _pool(team, player_id, **projected):
    row = {'player_id': player_id, 'nfl_team': team, 'espn_status': 'ONTEAM', 'fantasy_team': 'CzechMate',
           'proj_rush_att': 0.0, 'proj_rush_yd': 0.0, 'proj_rush_td': 0.0, 'proj_pass_yd': 0.0, 'proj_pass_td': 0.0,
           'proj_targets': 0.0, 'proj_rec': 0.0, 'proj_rec_yd': 0.0, 'proj_rec_td': 0.0}
    row.update(projected)
    return row


class CardFixture(unittest.TestCase):
    def setUp(self):
        # AAA plays BBB in w1, CCC in w2, bye w3 (BBB-CCC play), BBB again in w4 (not yet played).
        self.stats = pd.DataFrame([
            _stat(1, 'Star Back', 'AAA', 1, 10, 50, rush_td=1, targets=4, rec=3, rec_yd=30, rec_td=1),
            _stat(2, 'Backup', 'AAA', 1, 5, 10, rush_td=1),
            _stat(5, 'Passer', 'AAA', 1, att=1, yd=-2, pass_td=2),   # his one carry is a kneel-down
            _stat(6, 'Wideout', 'AAA', 1, targets=6, rec=4, rec_yd=60, rec_td=1),
            _stat(3, 'Rival Back', 'BBB', 1, 20, 100, targets=2, rec=1, rec_yd=9),
            _stat(1, 'Star Back', 'AAA', 2, 20, 40),
            _stat(4, 'Other Back', 'CCC', 2, 10, 60, targets=5, rec=4, rec_yd=40),
            _stat(3, 'Rival Back', 'BBB', 3, 10, 30), _stat(4, 'Other Back', 'CCC', 3, 10, 20),
        ])
        self.games = pd.DataFrame([
            _game(1, 'AAA', 'BBB'), _game(2, 'CCC', 'AAA'), _game(3, 'BBB', 'CCC'),
            _game(4, 'AAA', 'BBB', float('nan'), float('nan')),
        ])
        self.projections = pd.DataFrame([
            _pool('AAA', 1, proj_rush_att=16.0, proj_rush_yd=64.0, proj_rush_td=0.5, proj_targets=3.0, proj_rec=2.0, proj_rec_yd=20.0, proj_rec_td=0.25),
            _pool('AAA', 2, proj_rush_att=4.0, proj_rush_yd=16.0, proj_rush_td=0.25),
            _pool('AAA', 5, proj_pass_yd=200.0, proj_pass_td=1.5),
            _pool('AAA', 6, proj_targets=7.0, proj_rec=5.0, proj_rec_yd=70.0, proj_rec_td=0.75),
            _pool('BBB', 3, proj_rush_att=20.0, proj_rush_yd=80.0, proj_rush_td=1.0),
        ])
        self.pbp = pd.DataFrame(
            _carries('g1', 1, [2, 4, 6, 8, 30]) + _carries('g1', 2, [5]) + _carries('g9', 1, [100, 90]) + _carries('g8', 1, [50], 'BBB')
            + [_pass('g1', 1, 10, 4), _pass('g1', 1, 12, 2), _pass('g1', 1, 8, 8), _pass('g1', 1, 0, 6, complete=False),
               _pass('g6', 1, 30, 20), _pass('g6', 1, 20, 10), _pass('g6', 1, 5, 5), _pass('g6', 1, 5, 1),
               _pass('g6', 1, 0, 9, complete=False), _pass('g6', 1, 0, 3, complete=False)]
            + [_play('pass', 1, -7), _play('qb_kneel', 1, -2, rush_attempt=1, rusher_player_id='g5'),
               _play('qb_spike', 1, 0, pass_attempt=1), _play('punt', 1, 45), _play('pass', 2, 10, 'BBB')]
        )


class RushingTableTests(CardFixture):
    def setUp(self):
        super().setUp()
        self.table = build_rushing_table(self.stats, self.games, '1', self.projections, self.pbp, 'g1').set_index('week')

    def test_columns_and_newest_week_first_including_upcoming(self):
        table = build_rushing_table(self.stats, self.games, '1')
        self.assertListEqual(list(table.columns), get_rushing_columns())
        self.assertListEqual(list(table['week']), [4, 3, 2, 1])
        self.assertEqual(self.table.loc[4, 'state'], 'projection')
        self.assertEqual(self.table.loc[3, 'state'], 'bye')
        self.assertEqual(self.table.loc[3, 'opponent'], 'BYE')
        self.assertTrue(pd.isna(self.table.loc[3, 'player_carries']))

    def test_every_week_stands_on_its_own_no_accumulation(self):
        self.assertEqual(self.table.loc[1, 'player_rush_yd'], 50)
        self.assertEqual(self.table.loc[2, 'player_rush_yd'], 40)
        self.assertEqual(self.table.loc[2, 'player_carries'], 20)
        self.assertAlmostEqual(self.table.loc[2, 'player_ypc'], 2.0)
        self.assertEqual(self.table.loc[2, 'team_carries'], 20)

    def test_team_columns_shares_and_ratios_are_player_over_team(self):
        self.assertEqual(self.table.loc[1, 'team_carries'], 15)
        self.assertEqual(self.table.loc[1, 'team_rush_yd'], 60)
        self.assertAlmostEqual(self.table.loc[1, 'player_carry_share'], 10 / 15)
        self.assertAlmostEqual(self.table.loc[1, 'player_rush_yd_share'], 50 / 60)
        self.assertAlmostEqual(self.table.loc[1, 'player_vs_team_ypc'], (50 / 10) / (60 / 15))

    def test_touchdowns_player_team_rushing_and_team_offensive(self):
        self.assertEqual(self.table.loc[1, 'player_rush_td'], 1)
        self.assertEqual(self.table.loc[1, 'team_rush_td'], 2)
        self.assertEqual(self.table.loc[1, 'team_total_td'], 4)  # 2 rushing + 2 passing

    def test_team_total_yards_is_net_pass_run_kneel_spike_of_that_team_and_week(self):
        # w1 AAA: carries 240, completions 10+12+8+30+20+5+5 = 90, sack -7; kneel (-2), spike, punt and BBB carry ignored
        self.assertEqual(self.table.loc[1, 'team_total_yd'], 323)
        self.assertEqual(team_total_yards(self.pbp, 'BBB', 2), 10)
        self.assertIsNone(team_total_yards(None, 'AAA', 1))
        self.assertIsNone(team_total_yards(self.pbp, 'AAA', 4))

    def test_team_snaps_total_rush_and_pass(self):
        # w1 AAA: 7 runs; 10 targeted passes + 1 sack = 11 pass plays; kneel, spike and punt are not snaps
        self.assertEqual(team_snaps(self.pbp, 'AAA', 1, 'rush'), 7)
        self.assertEqual(team_snaps(self.pbp, 'AAA', 1, 'pass'), 11)
        self.assertEqual(team_snaps(self.pbp, 'AAA', 1, 'total'), 18)
        self.assertEqual(self.table.loc[1, 'team_snap_total'], 18)
        self.assertEqual(self.table.loc[1, 'team_snap_rush'], 7)
        self.assertIsNone(team_snaps(None, 'AAA', 1, 'total'))
        self.assertTrue(pd.isna(self.table.loc[4, 'team_snap_total']))

    def test_std_is_per_carry_within_the_week_and_ignores_other_players(self):
        self.assertAlmostEqual(self.table.loc[1, 'player_ypc_std'], 130.0 ** 0.5)
        self.assertTrue(pd.isna(self.table.loc[2, 'player_ypc_std']))
        self.assertTrue(pd.isna(self.table.loc[4, 'player_ypc_std']))
        self.assertIsNone(carry_std(None, 'g1', 1))

    def test_medians_are_per_carry_player_vs_whole_team_of_that_week(self):
        self.assertAlmostEqual(self.table.loc[1, 'player_median_yd'], 6.0)
        self.assertAlmostEqual(self.table.loc[1, 'team_median_yd'], 8.0)
        self.assertAlmostEqual(self.table.loc[1, 'player_vs_team_median'], 0.75)
        self.assertTrue(pd.isna(self.table.loc[4, 'player_median_yd']))
        self.assertIsNone(carry_median(None, 1, gsis_id='g1'))

    def test_opponent_allowed_uses_all_played_games_whichever_week_it_is_faced(self):
        # BBB gave up 60 yd / 15 att (w1 vs AAA) and 20 / 10 (w3 vs CCC) -> 80 yd / 25 att, in w1 and in w4 alike
        self.assertAlmostEqual(self.table.loc[1, 'opp_ypc_allowed'], 80 / 25)
        self.assertAlmostEqual(self.table.loc[4, 'opp_ypc_allowed'], 80 / 25)
        self.assertEqual(self.table.loc[1, 'opp_rush_yd_allowed_per_game'], 40)   # 80 yd over BBB's 2 played games
        # CCC gave up 40 yd / 20 att (w2 vs AAA) and 30 / 10 (w3 vs BBB)
        self.assertAlmostEqual(self.table.loc[2, 'opp_ypc_allowed'], 70 / 30)
        self.assertTrue(pd.isna(self.table.loc[3, 'opp_ypc_allowed']))
        self.assertEqual(self.table.loc[2, 'opponent'], '@CCC')

    def test_projection_row_uses_player_and_team_projection_sums(self):
        row = self.table.loc[4]
        self.assertEqual(row['player_carries'], 16.0)
        self.assertAlmostEqual(row['player_ypc'], 4.0)
        self.assertAlmostEqual(row['player_rush_td'], 0.5)
        self.assertEqual(row['team_carries'], 20.0)
        self.assertEqual(row['team_rush_yd'], 80.0)
        self.assertEqual(row['team_total_yd'], 280.0)
        self.assertAlmostEqual(row['team_total_td'], 2.25)
        self.assertAlmostEqual(row['player_rush_yd_share'], 64 / 80)

    def test_projection_row_matches_teams_across_espn_and_nflverse_codes(self):
        stats = self.stats.replace('AAA', 'LA')
        games = self.games.replace('AAA', 'LA')
        projections = self.projections.replace('AAA', 'LAR')
        row = build_rushing_table(stats, games, '1', projections).set_index('week').loc[4]
        self.assertEqual(row['team_carries'], 20.0)

    def test_team_without_any_projected_player_stays_blank_not_zero(self):
        projections = self.projections[self.projections['nfl_team'] != 'AAA']
        row = build_rushing_table(self.stats, self.games, '1', projections).set_index('week').loc[4]
        self.assertTrue(pd.isna(row['team_carries']))

    def test_without_projection_or_pbp_the_dependent_columns_stay_blank(self):
        table = build_rushing_table(self.stats, self.games, '1').set_index('week')
        self.assertTrue(pd.isna(table.loc[4, 'player_carries']))
        # no pbp -> the kneel cannot be taken out of the stats: BBB gave up 58 yd / 16 att (w1) + 20 / 10 (w3)
        self.assertAlmostEqual(table.loc[4, 'opp_ypc_allowed'], 78 / 26)
        self.assertTrue(pd.isna(table.loc[1, 'team_total_yd']))
        self.assertTrue(pd.isna(table.loc[1, 'player_median_yd']))

    def test_team_played_but_player_has_no_row_counts_as_zero_game(self):
        stats = self.stats[~((self.stats['player_id'] == 1) & (self.stats['week'] == 2))]
        table = build_rushing_table(stats, self.games, '1').set_index('week')
        self.assertEqual(table.loc[2, 'player_carries'], 0)
        self.assertTrue(pd.isna(table.loc[2, 'player_ypc']))

    def test_find_player_ids_is_exact_and_case_insensitive(self):
        self.assertListEqual(find_player_ids(self.stats, ' star back '), ['1'])
        self.assertListEqual(find_player_ids(self.stats, 'Star'), [])

    def test_extract_rush_plays_keeps_only_regular_season_carries_with_a_rusher(self):
        pbp = pd.DataFrame([
            _play('run', 1, 5, rush_attempt=1, rusher_player_id='g1'),
            _play('pass', 1, 20),
            _play('run', 1, 3, rush_attempt=1),
            _play('run', 19, 9, rush_attempt=1, rusher_player_id='g1', season_type='POST'),
        ])
        result = extract_rush_plays(pbp)
        self.assertListEqual(list(result.columns), ['week', 'posteam', 'rusher_gsis_id', 'yards_gained'])
        self.assertEqual(len(result), 1)

    def test_kneels_are_taken_out_of_team_and_own_carries_and_yards(self):
        # stats count the kneel as a carry (team w1: 10 + 5 + 1 = 16 carries / 58 yd); the card shows 15 / 60
        self.assertEqual(self.table.loc[1, 'team_carries'], 15)
        self.assertEqual(self.table.loc[1, 'team_rush_yd'], 60)
        self.assertAlmostEqual(self.table.loc[1, 'team_median_yd'], 8.0)
        passer = build_rushing_table(self.stats, self.games, '5', None, self.pbp, 'g5').set_index('week')
        self.assertEqual(passer.loc[1, 'player_carries'], 0)
        self.assertEqual(passer.loc[1, 'player_rush_yd'], 0)
        # what the opponent allowed does not carry the kneel either: BBB faced AAA in w1
        self.assertEqual(self.table.loc[1, 'opp_rush_yd_allowed_per_game'], 40)   # 80 yd over BBB's 2 played games
        self.assertEqual(len(extract_rush_plays(self.pbp)), 9)
        self.assertEqual(len(extract_rush_plays(self.pbp, include_kneels=True)), 10)
        self.assertListEqual(reconcile_rush_plays(extract_rush_plays(self.pbp, include_kneels=True), self.stats, '5', 'g5'), [])

    def test_reconcile_reports_only_weeks_where_plays_and_stats_differ(self):
        differences = reconcile_rush_plays(extract_rush_plays(self.pbp), self.stats, '1', 'g1')
        self.assertListEqual(differences, [(1, 5, 50, 10, 50), (2, 1, 5, 20, 40)])
        self.assertListEqual(reconcile_rush_plays(None, self.stats, '1', 'g1'), [])


class ReceivingTableTests(CardFixture):
    def setUp(self):
        super().setUp()
        self.usage = pd.DataFrame([{'player_id': 1, 'week': 1, 'offense_pct': 0.5, 'wopr': 0.25}])
        self.table = build_receiving_table(self.stats, self.games, '1', self.projections, self.pbp, 'g1', self.usage).set_index('week')

    def test_columns_and_newest_week_first(self):
        table = build_receiving_table(self.stats, self.games, '1')
        self.assertListEqual(list(table.columns), get_receiving_columns())
        self.assertListEqual(list(table['week']), [4, 3, 2, 1])

    def test_targets_and_receptions_both_player_and_team_for_that_week_only(self):
        self.assertEqual(self.table.loc[1, 'player_targets'], 4)
        self.assertEqual(self.table.loc[1, 'player_receptions'], 3)
        self.assertEqual(self.table.loc[1, 'player_rec_yd'], 30)
        self.assertEqual(self.table.loc[1, 'team_targets'], 10)   # 4 + 6, both AAA
        self.assertEqual(self.table.loc[1, 'player_rec_td'], 1)
        self.assertEqual(self.table.loc[1, 'team_rec_td'], 2)

    def test_shares_rates_and_per_play_ratios(self):
        self.assertAlmostEqual(self.table.loc[1, 'player_target_share'], 4 / self.table.loc[1, 'team_targets'])
        self.assertAlmostEqual(self.table.loc[1, 'player_catch_rate'], 3 / 4)
        self.assertAlmostEqual(self.table.loc[1, 'player_ypr'], 10.0)
        self.assertAlmostEqual(self.table.loc[1, 'player_ypt'], 7.5)
        self.assertAlmostEqual(self.table.loc[1, 'player_vs_team_ypr'], 10.0 / self.table.loc[1, 'team_ypr'])
        self.assertAlmostEqual(self.table.loc[1, 'player_rec_yd_share'], 30 / self.table.loc[1, 'team_rec_yd'])

    def test_air_yards_yac_and_adot_from_play_by_play(self):
        # player targets: air 4, 2, 8, 6 (the incompletion counts) -> 20 / 4 targets = 5.0; yac on completions: 6 + 10 + 0 = 16
        self.assertAlmostEqual(self.table.loc[1, 'player_adot'], 5.0)
        self.assertEqual(self.table.loc[1, 'player_yac'], 16)
        # receiving yards = air yards of the completions (4+2+8 = 14) + yac (16)
        self.assertEqual(self.table.loc[1, 'player_rec_yd'], 30)

    def test_medians_and_std_are_per_reception(self):
        self.assertAlmostEqual(self.table.loc[1, 'player_median_yd'], 10.0)       # 10, 12, 8
        self.assertAlmostEqual(self.table.loc[1, 'team_median_yd'], 10.0)         # 8,10,12,30,20,5,5 -> 5,5,8,10,12,20,30
        self.assertAlmostEqual(self.table.loc[1, 'player_vs_team_median'], 1.0)
        self.assertAlmostEqual(self.table.loc[1, 'player_ypr_std'], 2.0)
        self.assertTrue(pd.isna(self.table.loc[2, 'player_median_yd']))

    def test_snap_share_wopr_and_pass_snaps(self):
        self.assertAlmostEqual(self.table.loc[1, 'player_snap_pct'], 0.5)
        self.assertAlmostEqual(self.table.loc[1, 'player_wopr'], 0.25)
        self.assertTrue(pd.isna(self.table.loc[2, 'player_snap_pct']))
        self.assertEqual(self.table.loc[1, 'team_snap_pass'], 11)

    def test_opponent_allowed_receiving(self):
        # BBB gave up (w1 vs AAA: 30+60 = 90 yd on 4+6 targets, 3+4 rec) and (w3 vs CCC: 0)
        self.assertEqual(self.table.loc[1, 'opp_rec_yd_allowed_per_game'], 45)   # 90 yd over BBB's 2 played games
        self.assertAlmostEqual(self.table.loc[1, 'opp_ypt_allowed'], 90 / 10)
        self.assertAlmostEqual(self.table.loc[1, 'opp_ypr_allowed'], 90 / 7)

    def test_projection_row_uses_projections(self):
        row = self.table.loc[4]
        self.assertEqual(row['player_targets'], 3.0)
        self.assertEqual(row['player_receptions'], 2.0)
        self.assertEqual(row['team_targets'], 10.0)
        self.assertEqual(row['team_receptions'], 7.0)
        self.assertEqual(row['team_rec_yd'], 90.0)
        self.assertAlmostEqual(row['player_ypr'], 10.0)
        self.assertAlmostEqual(row['player_target_share'], 0.3)
        self.assertTrue(pd.isna(row['player_adot']))

    def test_extract_targets_and_reconcile(self):
        targets = extract_targets(self.pbp)
        self.assertEqual(len(targets), 10)
        self.assertEqual(int(targets['complete'].sum()), 7)
        # g1 plays: 4 targets / 3 rec / 30 yd == stats; g6 has no gsis mapping in this check
        self.assertListEqual(reconcile_targets(targets, self.stats, '1', 'g1'), [(2, (0, 0, 0), (0, 0, 0))][:0])
        self.assertListEqual(reconcile_targets(targets, self.stats, '6', 'g6'), [])
        self.assertListEqual(reconcile_targets(None, self.stats, '1', 'g1'), [])


class SummaryAndWriterTests(CardFixture):
    def test_summary_owner_free_agent_waivers_and_unknown(self):
        pool = pd.DataFrame([
            {'player_id': 1, 'espn_status': 'ONTEAM', 'fantasy_team': 'CzechMate'},
            {'player_id': 2, 'espn_status': 'FREEAGENT', 'fantasy_team': None},
            {'player_id': 5, 'espn_status': 'WAIVERS', 'fantasy_team': None},
        ])
        self.assertEqual(build_identity_table('Star Back', self.stats, '1', pool).iloc[0]['fantasy_team'], 'CzechMate')
        self.assertEqual(build_identity_table('Backup', self.stats, '2', pool).iloc[0]['fantasy_team'], 'Free Agent')
        self.assertEqual(build_identity_table('Passer', self.stats, '5', pool).iloc[0]['fantasy_team'], 'Waivers')
        unknown = build_identity_table('Wideout', self.stats, '6', pool).iloc[0]
        self.assertTrue(unknown['fantasy_team'].startswith('unknown'))
        self.assertEqual(unknown['nfl_team'], 'AAA')

    def test_card_sheet_format_ints_are_ints_projection_keeps_decimals_and_headers_are_styled(self):
        table = build_rushing_table(self.stats, self.games, '1', self.projections, self.pbp, 'g1')
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        write_card_sheet(wb, 'Rushing', table, get_rushing_styles())
        sheet = wb['Rushing']
        headers = [cell.value for cell in sheet[1]]
        column = {name: openpyxl.utils.get_column_letter(index) for index, name in enumerate(headers, start=1)}
        projection_row, played_row = 2, 5  # newest first: w4 projection, w3 bye, w2, w1
        self.assertEqual(sheet[f"{column['week']}{projection_row}"].value, 4)
        self.assertEqual(sheet[f"{column['player_carries']}{projection_row}"].number_format, '0.0')
        self.assertEqual(sheet[f"{column['player_carries']}{played_row}"].number_format, '0')
        self.assertIsInstance(sheet[f"{column['player_carries']}{played_row}"].value, int)
        self.assertEqual(sheet[f"{column['player_carry_share']}{played_row}"].number_format, '0%')
        self.assertEqual(sheet[f"{column['player_ypc']}{played_row}"].number_format, '0.0')
        self.assertEqual(sheet[f"{column['team_carries']}1"].fill.fgColor.theme, 3)
        self.assertEqual(sheet[f"{column['player_carry_share']}{played_row}"].fill.fgColor.theme, 9)
        self.assertEqual(sheet[f"{column['player_ypc']}{played_row}"].fill.fgColor.theme, 5)
        self.assertIsNone(sheet[f"{column['player_carries']}1"].fill.fill_type)
        self.assertEqual(sheet[f"{column['player_carries']}1"].alignment.text_rotation, 90)
        self.assertEqual(sheet.freeze_panes, 'B2')
        self.assertEqual(sheet.sheet_view.zoomScale, 115)
        self.assertGreater(sheet.row_dimensions[1].height, 100)

    def test_receiving_sheet_colours_and_dropped_air_yard_columns(self):
        table = build_receiving_table(self.stats, self.games, '1', self.projections, self.pbp, 'g1')
        for dropped in ('team_air_yd', 'player_air_yd', 'player_air_yd_share'):
            self.assertNotIn(dropped, table.columns)
        self.assertLess(list(table.columns).index('player_rec_yd'), list(table.columns).index('player_yac'))
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        write_card_sheet(wb, 'Receiving', table, get_receiving_styles())
        sheet = wb['Receiving']
        column = {cell.value: cell.column_letter for cell in sheet[1]}
        self.assertTrue(sheet[f"{column['player_vs_team_ypr']}3"].fill.fgColor.rgb.endswith('92D050'))
        self.assertEqual(sheet[f"{column['player_catch_rate']}3"].fill.fgColor.theme, 9)
        self.assertAlmostEqual(sheet[f"{column['player_catch_rate']}3"].fill.fgColor.tint, 0.4, places=2)
        self.assertEqual(sheet[f"{column['player_vs_team_ypr']}3"].number_format, '0.00')

    def test_styles_cover_exactly_the_columns_of_both_tables(self):
        self.assertSetEqual(set(get_rushing_styles()), set(get_rushing_columns()))
        self.assertSetEqual(set(get_receiving_styles()), set(get_receiving_columns()))


class OpponentRatiosTests(CardFixture):
    def test_rushing_ratios_against_what_the_opponent_normally_allows(self):
        table = build_rushing_table(self.stats, self.games, '1', self.projections, self.pbp, 'g1').set_index('week')
        # w1: player ypc 5.0 vs BBB's 80 / 25 = 3.2; team rush yd 60 vs BBB's 40 per game
        self.assertAlmostEqual(table.loc[1, 'player_vs_opp_ypc'], 5.0 / 3.2)
        self.assertAlmostEqual(table.loc[1, 'team_vs_opp_rush_yd'], 60 / 40)
        self.assertAlmostEqual(table.loc[4, 'team_vs_opp_rush_yd'], 80 / 40)   # projection row, same opponent
        self.assertTrue(pd.isna(table.loc[3, 'player_vs_opp_ypc']))            # bye

    def test_receiving_ratios_against_what_the_opponent_normally_allows(self):
        table = build_receiving_table(self.stats, self.games, '1', self.projections, self.pbp, 'g1').set_index('week')
        self.assertAlmostEqual(table.loc[1, 'player_vs_opp_ypr'], 10.0 / (90 / 7))
        self.assertAlmostEqual(table.loc[1, 'player_vs_opp_ypt'], 7.5 / (90 / 10))
        self.assertAlmostEqual(table.loc[1, 'team_vs_opp_rec_yd'], table.loc[1, 'team_rec_yd'] / 45)


class SoftCommentTests(unittest.TestCase):
    def setUp(self):
        self.stats = pd.DataFrame([
            _stat(1, 'Star Back', 'AAA', 1, 15, 60), _stat(1, 'Star Back', 'AAA', 2, 18, 70),
            _stat(2, 'Mason', 'AAA', 1, 12, 40),
            _stat(3, 'Slot', 'AAA', 1, targets=6, rec=4, rec_yd=40, pos='WR'),
            _stat(8, 'Murray', 'AAA', 1, 2, 5, pass_att=25, pos='QB'),
            _stat(9, 'Fringe', 'AAA', 1, 1, 2),
        ])
        self.games = pd.DataFrame([
            dict(_game(1, 'AAA', 'BBB', 30.0, 10.0), game_date='2026-09-10'),
            dict(_game(2, 'CCC', 'AAA', 10.0, 7.0), game_date='2026-09-17'),
            dict(_game(3, 'AAA', 'BBB', float('nan'), float('nan')), game_date='2026-09-24'),
        ])
        self.usage = pd.DataFrame([
            {'player_id': 1, 'week': 1, 'offense_pct': 0.4}, {'player_id': 1, 'week': 2, 'offense_pct': 0.8},
            {'player_id': 2, 'week': 1, 'offense_pct': 0.5}, {'player_id': 3, 'week': 1, 'offense_pct': 0.7},
            {'player_id': 8, 'week': 1, 'offense_pct': 1.0},
        ])
        self.injuries = pd.DataFrame([
            {'player_id': 2, 'report_date': '2026-09-12T10:00Z', 'status': 'INJURED RESERVE'},
            {'player_id': 3, 'report_date': '2026-08-20T10:00Z', 'status': 'QUESTIONABLE'},   # stale by week 2
            {'player_id': 1, 'report_date': '2026-09-16T10:00Z', 'status': 'QUESTIONABLE'},
        ])
        self.lines = pd.DataFrame([{'nfl_team': 'AAA', 'week': 3, 'team_spread': -3.0, 'over_under': 45.0, 'implied_team_points': 24.0}])
        self.projections = pd.DataFrame([_pool('AAA', 1)])
        self.projections['injury_status'] = 'ACTIVE'

    def comments(self, mode):
        return build_soft_comments('1', mode, self.stats, self.usage, self.injuries, self.games, self.projections, self.lines)

    def test_blowout_and_low_snap_share_are_stated_for_a_normal_week(self):
        comment = self.comments('rushing')[1]
        self.assertIn('nízký podíl snapů (40%)', comment)
        self.assertIn('rozhodnutý zápas (výhra o 20)', comment)
        self.assertNotIn('spoluhráč', comment)

    def test_absent_teammates_with_status_or_reason_unknown_and_own_status(self):
        comment = self.comments('rushing')[2]
        self.assertIn('hráč QUESTIONABLE před zápasem', comment)
        self.assertIn('Mason (RB, IR)', comment)
        self.assertIn('Murray (QB, důvod v datech není)', comment)
        self.assertNotIn('Slot', comment)      # a receiver with no carries is not a rushing role
        self.assertNotIn('Fringe', comment)    # one carry is no role

    def test_receiving_mode_names_pass_catchers_and_a_stale_questionable_is_ignored(self):
        comment = self.comments('receiving')[2]
        self.assertIn('Slot (WR, důvod v datech není)', comment)
        self.assertNotIn('Mason', comment)

    def test_projection_row_lists_flagged_teammates_and_the_betting_line(self):
        comment = self.comments('rushing')[3]
        self.assertIn('spoluhráči ve zdravotním seznamu: Mason (RB, IR)', comment)
        self.assertIn('kurzy: spread -3, O/U 45, implied body týmu 24', comment)

    def test_player_not_in_data_gives_no_comments(self):
        self.assertDictEqual(build_soft_comments('99', 'rushing', self.stats, self.usage, self.injuries, self.games), {})

    def test_missing_injury_log_and_lines_still_works(self):
        comments = build_soft_comments('1', 'rushing', self.stats, self.usage, None, self.games)
        self.assertIn('rozhodnutý zápas', comments[1])


if __name__ == '__main__':
    unittest.main()







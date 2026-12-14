"""Tests for support_week_focus.py — pure logic, no network."""
import json
import unittest

import pandas as pd

from support_week_focus import (
    build_focus_note, build_lock_note, build_role_note, build_week_focus_rows, canonical_yards, classify_kickoff_slate_day,
    compute_depth_ranks, format_kickoff_prague, format_lineup_slot, get_report_columns, injury_news_by_player, practice_by_player,
    returner_by_player,
)


class InjuryNewsTests(unittest.TestCase):
    def test_latest_non_active_entry_with_return_date(self):
        log = pd.DataFrame([
            {'player_id': '1', 'status': 'INJURED RESERVE', 'injury_type': 'Knee', 'expected_return': None, 'report_date': '2026-11-15T16:00Z'},
            {'player_id': '1', 'status': 'INJURED RESERVE', 'injury_type': 'Knee - MCL (Surgery)', 'expected_return': '2027-02-15', 'report_date': '2026-11-22T01:25Z'},
            {'player_id': 2.0, 'status': 'ACTIVE', 'injury_type': None, 'expected_return': None, 'report_date': '2026-11-22T01:25Z'},
        ])
        news = injury_news_by_player(log)
        self.assertEqual(news['1']['expected_return'], '2027-02-15')
        self.assertIn('Knee - MCL (Surgery)', news['1']['injury_detail'])
        self.assertNotIn('2', news)

    def test_focus_note_flags_return_after_fantasy_season(self):
        note = build_focus_note({'expected_return': '2027-02-15', 'injury_status': 'INJURY_RESERVE'})
        self.assertIn('po konci fantasy sezóny', note)
        self.assertNotIn('po konci', build_focus_note({'expected_return': '2026-12-20', 'injury_status': 'OUT'}))


class RoleCheckOnFocusTests(unittest.TestCase):
    def test_lock_note_only_for_early_slates_and_warns_on_risky_role(self):
        self.assertIsNone(build_lock_note(None, 'Ne 29.11. 19:00', 'TD_DEPENDENT'))
        plain = build_lock_note('THU', 'Pá 20.11. 02:15', '')
        self.assertIn('Uzávěrka už Pá 20.11. 02:15', plain)
        self.assertNotIn('Riziková', plain)
        risky = build_lock_note('THU', 'Pá 20.11. 02:15', 'TD_DEPENDENT, XFP_GAP')
        self.assertIn('Riziková role (TD_DEPENDENT)', risky)

    def test_focus_note_reads_role_flags(self):
        note = build_focus_note({'role_flags': 'TD_DEPENDENT', 'offense_no_td_l4': 3.14})
        self.assertIn('~3,1 b./zápas', note)
        note = build_focus_note({'role_flags': 'RETURNER, RETURN_ROLE_LOST, BACK_FROM_ABSENCE'})
        self.assertIn('počet returnů', note)
        self.assertIn('první zápas po absenci', note)


class PracticeAndReturnerTests(unittest.TestCase):
    def test_practice_this_week_else_latest_earlier_week_marked(self):
        report = pd.DataFrame([
            {'player_id': 1.0, 'week': 8, 'practice_status': 'Did Not Participate In Practice'},
            {'player_id': 1.0, 'week': 9, 'practice_status': 'Full Participation in Practice'},
            {'player_id': 2, 'week': 8, 'practice_status': 'Limited Participation in Practice'},
            {'player_id': 3, 'week': 10, 'practice_status': 'Full Participation in Practice'},   # a later week: ignored
            {'player_id': 4, 'week': 7, 'practice_status': 'Limited Participation in Practice'},  # two weeks old: stale
        ])
        self.assertDictEqual(practice_by_player(report, 9), {'1': 'Full', '2': 'Limited (T8)'})

    def test_returner_labels_join_kick_and_punt(self):
        depth = pd.DataFrame([
            {'player_id': 7, 'pos_abb': 'PR', 'pos_rank': 2}, {'player_id': 7, 'pos_abb': 'KR', 'pos_rank': 1},
            {'player_id': 8, 'pos_abb': 'WR', 'pos_rank': 1},
        ])
        self.assertDictEqual(returner_by_player(depth), {'7': 'KR1 · PR2'})

    def test_focus_note_reads_practice_and_returner_depth(self):
        full = build_focus_note({'injury_status': 'QUESTIONABLE', 'practice': 'Full'})
        self.assertIn('trénoval naplno', full)
        stale = build_focus_note({'injury_status': 'QUESTIONABLE', 'practice': 'DNP (T8)'})
        self.assertNotIn('Netrénoval', stale)
        backup = build_focus_note({'pos': 'WR', 'proj_return_yd': 60, 'returner_depth': 'KR3'})
        self.assertIn('role returnera nejistá', backup)
        starter = build_focus_note({'pos': 'WR', 'proj_return_yd': 60, 'returner_depth': 'KR1 · PR1'})
        self.assertNotIn('nejistá', starter)
        defense = build_focus_note({'pos': 'D/ST', 'proj_return_yd': 60})
        self.assertNotIn('nejistá', defense)


class CanonicalYardsTests(unittest.TestCase):
    def test_prefers_canonical_stat_id_over_the_colliding_one(self):
        # Real shape (Aaron Jones Sr., week 3 2026): statId 24 (canonical rushingYards) is the
        # true value; the espn_api PLAYER_STATS_MAP collision with statId 40 is what corrupted
        # pool_proj_current's own proj_rush_yd column to double this.
        raw = json.dumps({'23': 17.89, '24': 74.97, '40': 149.94})

        self.assertEqual(canonical_yards(raw, '24', fallback=149.94), 74.97)

    def test_falls_back_when_raw_json_missing_the_stat_id(self):
        self.assertEqual(canonical_yards(json.dumps({'23': 5.0}), '24', fallback=42.0), 42.0)

    def test_falls_back_when_raw_json_is_empty(self):
        self.assertEqual(canonical_yards(None, '24', fallback=42.0), 42.0)
        self.assertEqual(canonical_yards('', '24', fallback=42.0), 42.0)


class FormatLineupSlotTests(unittest.TestCase):
    def test_bench_and_flex_get_friendly_labels(self):
        self.assertEqual(format_lineup_slot('BE'), 'BENCH')
        self.assertEqual(format_lineup_slot('RB/WR/TE'), 'FLEX')

    def test_other_slots_pass_through_unchanged(self):
        for slot in ('QB', 'RB', 'WR', 'WR/TE', 'D/ST', 'K', 'IR'):
            self.assertEqual(format_lineup_slot(slot), slot)

    def test_missing_slot_is_none(self):
        self.assertIsNone(format_lineup_slot(None))


class KickoffTimeTests(unittest.TestCase):
    def test_prague_time_handles_late_kickoff_crossing_midnight(self):
        # Real shape: Rams @ Broncos SNF, 2026-09-28T00:20Z -> 02:20 CEST Monday in Prague.
        self.assertEqual(format_kickoff_prague('2026-09-28T00:20:00Z'), 'Po 28.9. 02:20')

    def test_missing_kickoff_is_none(self):
        self.assertIsNone(format_kickoff_prague(None))
        self.assertIsNone(format_kickoff_prague(float('nan')))

    def test_slate_day_uses_us_eastern_not_prague_calendar_day(self):
        # Same instant as above: Prague already reads Monday, but the NFL schedules this as a
        # Sunday night game (US Eastern Sunday 20:20) — not a Monday-night slate.
        self.assertIsNone(classify_kickoff_slate_day('2026-09-28T00:20:00Z'))

    def test_thursday_night_football_is_classified(self):
        # Christian Watson week 3: 2026-09-25T00:15Z -> Thu 20:15 ET (TNF).
        self.assertEqual(classify_kickoff_slate_day('2026-09-25T00:15:00Z'), 'THU')

    def test_regular_sunday_afternoon_is_unclassified(self):
        self.assertIsNone(classify_kickoff_slate_day('2026-09-27T17:00:00Z'))

    def test_missing_kickoff_is_unclassified(self):
        self.assertIsNone(classify_kickoff_slate_day(None))


class ComputeDepthRanksTests(unittest.TestCase):
    def test_rb_ranked_by_carries_wr_by_target_share(self):
        usage = pd.DataFrame([
            {'player_id': '1', 'team': 'CLE', 'pos': 'RB', 'carries': 15.0, 'target_share': 0.05},
            {'player_id': '2', 'team': 'CLE', 'pos': 'RB', 'carries': 3.0, 'target_share': 0.10},
            {'player_id': '3', 'team': 'CLE', 'pos': 'WR', 'carries': 0.0, 'target_share': 0.30},
            {'player_id': '4', 'team': 'CLE', 'pos': 'WR', 'carries': 0.0, 'target_share': 0.10},
            {'player_id': '5', 'team': 'DAL', 'pos': 'RB', 'carries': 20.0, 'target_share': 0.02},
        ])
        ranks = compute_depth_ranks(usage)

        self.assertEqual(ranks['1'], 'RB1')
        self.assertEqual(ranks['2'], 'RB2')
        self.assertEqual(ranks['3'], 'WR1')
        self.assertEqual(ranks['4'], 'WR2')
        self.assertEqual(ranks['5'], 'RB1')  # separate team, its own ranking

    def test_empty_usage_is_a_no_op(self):
        self.assertEqual(compute_depth_ranks(pd.DataFrame()), {})


class BuildRoleNoteTests(unittest.TestCase):
    def test_qb_kicker_dst_get_fixed_labels(self):
        self.assertEqual(build_role_note('QB', None, None, None, None, False), 'QB1 (starter)')
        self.assertEqual(build_role_note('K', None, None, None, None, False), 'Kicker')
        self.assertEqual(build_role_note('D/ST', None, None, None, None, False), 'Týmová obrana')

    def test_leads_with_depth_tag_and_returner(self):
        note = build_role_note('WR', 0.27, 0.67, 0.05, 'WR1', True)
        self.assertTrue(note.startswith('WR1, Returner —'))
        self.assertIn('67 %', note)
        self.assertIn('↑', note)
        self.assertIn('27 %', note)

    def test_returner_only_no_depth_rank(self):
        note = build_role_note('WR', None, 0.10, None, None, True)
        self.assertTrue(note.startswith('Returner —'))

    def test_no_tags_falls_back_to_bare_detail(self):
        note = build_role_note('RB', None, 0.12, None, None, False)
        self.assertFalse(note.startswith('—'))
        self.assertIn('záloha/hloubka', note)

    def test_no_usage_data_at_all_with_no_tags(self):
        self.assertEqual(build_role_note('WR', None, None, None, None, False), 'bez dat o snapech')

    def test_no_usage_data_but_has_a_tag(self):
        self.assertEqual(build_role_note('WR', None, None, None, 'WR2', False), 'WR2')


class BuildFocusNoteTests(unittest.TestCase):
    def test_questionable_takes_priority(self):
        note = build_focus_note({'injury_status': 'QUESTIONABLE'})
        self.assertIn('Questionable', note)

    def test_role_trending_up(self):
        note = build_focus_note({'offense_pct_prev': 0.27, 'offense_pct_latest': 0.67})
        self.assertIn('Role roste', note)

    def test_big_play_catch_hint_for_low_volume_high_ypc_receiver(self):
        note = build_focus_note({'pos': 'WR', 'proj_rec': 2.5, 'proj_rec_yd': 40.0})
        self.assertIn('big-play catche', note)

    def test_no_big_play_hint_for_high_volume_possession_receiver(self):
        note = build_focus_note({'pos': 'WR', 'proj_rec': 7.0, 'proj_rec_yd': 60.0})
        self.assertNotIn('big-play catche', note)

    def test_committee_backfield_hint(self):
        note = build_focus_note({'pos': 'RB', 'offense_pct_latest': 0.5})
        self.assertIn('běhové snapy', note)

    def test_no_committee_hint_for_clear_lead_back(self):
        note = build_focus_note({'pos': 'RB', 'offense_pct_latest': 0.8})
        self.assertNotIn('běhové snapy', note)

    def test_return_heavy_scorer_flagged(self):
        note = build_focus_note({'week_ctp': 14.0, 'week_return_pts': 12.0})
        self.assertIn('returnů', note)

    def test_high_scoring_environment(self):
        note = build_focus_note({'team_implied_points': 28.0, 'nfl_team': 'BAL'})
        self.assertIn('Vysoko skórující', note)

    def test_underdog_flag_needs_a_real_gap(self):
        note = build_focus_note({'team_implied_points': 17.0, 'opponent_implied_points': 28.0, 'nfl_team': 'DAL'})
        self.assertIn('underdog', note)

    def test_no_underdog_flag_for_a_small_gap(self):
        note = build_focus_note({'team_implied_points': 24.5, 'opponent_implied_points': 28.0, 'nfl_team': 'DAL'})
        self.assertNotIn('underdog', note)

    def test_falls_back_to_neutral_when_nothing_triggers(self):
        self.assertEqual(build_focus_note({}), 'Bez zvláštních signálů, sledovat běžně.')


class BuildWeekFocusRowsTests(unittest.TestCase):
    def test_end_to_end_one_player(self):
        roster_week = pd.DataFrame([{
            'team': 'CzechMate', 'week': 3, 'player_id': 3042519, 'player_name': 'Aaron Jones Sr.',
            'pos': 'RB', 'nfl_team': 'MIN', 'slot': 'RB', 'is_starter': True, 'projected_points': 12.30,
        }])
        pool_proj = pd.DataFrame([{
            'player_id': '3042519', 'opponent': 'TB', 'kickoff_utc': '2026-09-28T22:05:00Z',
            'injury_status': 'QUESTIONABLE', 'proj_fantasy_pts_published': 12.30,
            'proj_rush_att': 17.89, 'proj_rush_yd': 149.94, 'proj_rush_td': 0.47,
            'proj_targets': 2.24, 'proj_rec': 1.70, 'proj_rec_yd': 25.35, 'proj_rec_td': 0.08,
            'proj_return_yd': 0.0,
            'raw_proj_json': json.dumps({'24': 74.97, '40': 149.94, '42': 12.68, '61': 25.35}),
        }])
        usage_prev = pd.DataFrame([{'player_id': '3042519', 'team': 'MIN', 'pos': 'RB', 'offense_pct': 0.55, 'target_share': 0.05, 'carries': 12.0}])
        usage_latest = pd.DataFrame([
            {'player_id': '3042519', 'team': 'MIN', 'pos': 'RB', 'offense_pct': 0.81, 'target_share': 0.10, 'carries': 18.0},
            {'player_id': '9999999', 'team': 'MIN', 'pos': 'RB', 'offense_pct': 0.15, 'target_share': 0.01, 'carries': 2.0},
        ])
        market_lines = pd.DataFrame([
            {'nfl_team': 'MIN', 'implied_team_points': 21.0},
            {'nfl_team': 'TB', 'implied_team_points': 21.5},
        ])
        week_ctp = pd.DataFrame([{'player_id': '3042519', 'week_ctp': 20.64, 'week_return_pts': 0.0}])

        result = build_week_focus_rows(
            roster_week, pool_proj, usage_prev, usage_latest, market_lines, week_ctp, jersey_by_id={'3042519': '33'},
        )

        self.assertListEqual(list(result.columns), get_report_columns() + ['slate_day'])
        row = result.set_index('player_name').loc['Aaron Jones Sr.']
        self.assertEqual(row['lineup_slot'], 'RB')
        self.assertEqual(row['jersey'], '33')
        self.assertEqual(row['opponent'], 'TB')
        self.assertEqual(row['injury_status'], 'QUESTIONABLE')
        self.assertEqual(row['proj_fantasy_pts'], 12.30)
        # the yards-doubling workaround: proj_rush_yd/proj_rec_yd come from the canonical statId,
        # not the (here deliberately doubled) named field pool_proj carries.
        self.assertEqual(row['proj_rush_yd'], 74.97)
        self.assertEqual(row['proj_rec_yd'], 12.68)
        self.assertNotIn('proj_pass_att', result.columns)
        self.assertNotIn('proj_return_td', result.columns)
        self.assertTrue(row['role_note'].startswith('RB1 —'))
        self.assertIn('Questionable', row['focus_note'])
        self.assertIn('Role roste', row['focus_note'])
        self.assertEqual(row['kickoff_prg'], 'Út 29.9. 00:05')

    def test_empty_roster_returns_empty_frame_with_schema_columns(self):
        empty = pd.DataFrame(columns=['team', 'week', 'player_id', 'player_name', 'pos', 'nfl_team', 'slot', 'is_starter', 'projected_points'])
        result = build_week_focus_rows(empty, pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), {})

        self.assertListEqual(list(result.columns), get_report_columns() + ['slate_day'])
        self.assertEqual(len(result), 0)


if __name__ == '__main__':
    unittest.main()

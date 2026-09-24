"""Tests for support_free_agent_model.py — pure logic, no network."""
import unittest

import pandas as pd

from support_free_agent_model import (
    apply_transaction_status, attach_bye_weeks, attach_fit, attach_prior_week_usage, build_bye_calendar, build_bye_gaps, build_entry_thresholds, build_free_agent_focus, build_ir_options, build_player_outlook, build_position_summary, build_prior_week_usage, classify_fit, build_verdict, build_week_history, choose_target_week, decision_deadline,
    evaluate_candidate, format_prague_time, optimal_lineup,
)
from support_league_scoring_model import build_scoring_table


def _player(player_id, pos, week_value, ros_value, slot='BE', name=None):
    return {'player_id': player_id, 'player_name': name or player_id, 'pos': pos, 'roster_slot': slot, 'week_value': week_value, 'ros_value': ros_value}


def _our_roster() -> pd.DataFrame:
    return pd.DataFrame([
        _player('qb', 'QB', 26.0, 26.0, 'QB'), _player('k', 'K', 7.5, 7.5, 'K'), _player('dst', 'D/ST', 8.0, 6.0, 'D/ST'),
        _player('rb1', 'RB', 13.0, 13.0, 'RB'), _player('rb2', 'RB', 12.0, 11.0, 'RB'), _player('rb3', 'RB', 9.0, 9.0),
        _player('rb4', 'RB', 7.0, 7.0), _player('wr1', 'WR', 14.0, 14.0, 'WR'), _player('wr2', 'WR', 9.0, 10.0, 'WR'),
        _player('wr3', 'WR', 8.0, 8.0), _player('wr4', 'WR', 6.0, 7.5), _player('wr5', 'WR', 4.0, 4.0, name='Weak WR'),
        _player('te1', 'TE', 5.0, 5.0), _player('rb5', 'RB', 3.0, 3.0, name='Weak RB'),
        _player('ir', 'RB', 0.0, 15.0, 'IR', name='Injured RB'),
    ])


class ChooseTargetWeekTests(unittest.TestCase):
    def test_current_week_until_its_first_kickoff_then_the_next(self):
        self.assertEqual(choose_target_week(2, '2026-09-18T00:15:00Z', '2026-09-16T08:00:00Z'), 2)
        self.assertEqual(choose_target_week(1, '2026-09-10T00:20:00Z', '2026-09-14T12:00:00Z'), 2)
        self.assertEqual(choose_target_week(18, '2027-01-01T00:00:00Z', '2027-01-05T00:00:00Z'), 18)


class ApplyTransactionStatusTests(unittest.TestCase):
    def test_status_and_locks_come_from_the_transaction_period(self):
        # Real values 2026-09-14: requested for week 2 ESPN said FREEAGENT/unlocked, for the
        # transaction period (week 1) WAIVERS/locked.
        outlook = pd.DataFrame([
            {'player_id': '1', 'player_name': 'Deebo Samuel Sr.', 'espn_status': 'FREEAGENT', 'waiver_process_utc': None, 'roster_locked': False, 'fantasy_team': None},
            {'player_id': '2', 'player_name': 'Not In Pull', 'espn_status': 'FREEAGENT', 'waiver_process_utc': None, 'roster_locked': False, 'fantasy_team': None},
        ])
        transaction_pool = pd.DataFrame([
            {'player_id': '1', 'espn_status': 'WAIVERS', 'waiver_process_utc': '2026-09-16T07:00:00Z', 'roster_locked': True, 'fantasy_team': None},
        ])
        result = apply_transaction_status(outlook, transaction_pool).set_index('player_id')

        self.assertEqual(result.loc['1', 'espn_status'], 'WAIVERS')
        self.assertTrue(result.loc['1', 'roster_locked'])
        self.assertEqual(result.loc['1', 'waiver_process_utc'], '2026-09-16T07:00:00Z')
        self.assertEqual(result.loc['2', 'espn_status'], 'FREEAGENT')


class FormatPragueTimeTests(unittest.TestCase):
    def test_summer_time_and_weekday(self):
        self.assertEqual(format_prague_time('2026-09-16T07:00:00Z'), 'st 16. 9. 09:00')
        self.assertEqual(format_prague_time('2026-11-02T18:00:00Z'), 'po 2. 11. 19:00')  # CET after DST ends
        self.assertIsNone(format_prague_time(None))


class OptimalLineupTests(unittest.TestCase):
    def test_total_of_the_best_legal_lineup(self):
        players = [('qb', 'QB', 20.0), ('qb2', 'QB', 18.0), ('rb1', 'RB', 10.0), ('rb2', 'RB', 9.0), ('rb3', 'RB', 8.0),
                   ('wr1', 'WR', 12.0), ('wr2', 'WR', 11.0), ('te', 'TE', 7.0), ('k', 'K', 6.0), ('dst', 'D/ST', 5.0)]
        chosen, total = optimal_lineup(players)
        self.assertNotIn('qb2', chosen)  # no second QB slot
        self.assertEqual(total, 20 + 10 + 9 + 12 + 11 + 7 + 8 + 6 + 5)  # WR/TE -> TE, flex -> rb3 (one flex left empty)


class EvaluateCandidateTests(unittest.TestCase):
    def test_a_better_wr_is_added_for_the_weakest_bench_player_and_ir_is_never_the_drop(self):
        candidate = _player('fa', 'WR', 15.0, 12.0, name='Good FA')
        evaluation = evaluate_candidate(candidate, _our_roster())

        self.assertEqual(evaluation['replaces_same_pos'], 'Weak WR')
        self.assertAlmostEqual(evaluation['same_pos_ros_delta'], 8.0)
        # week: WR 15,14 / WR/TE 9 / flex 9,8 = 80 vs WR 14,9 / WR/TE 8 / flex 9,7 = 72 -> +8
        # season: WR 14,12 / WR/TE 10 / flex 9,8 = 77 vs WR 14,10 / WR/TE 8 / flex 9,7.5 = 72.5 -> +4.5
        self.assertAlmostEqual(evaluation['lineup_gain_week'], 8.0)
        self.assertAlmostEqual(evaluation['lineup_gain_ros_per_game'], 4.5)
        self.assertEqual(evaluation['best_drop_ros'], 'Weak RB')  # any bench player gives the same gain; the least valuable goes
        self.assertNotEqual(evaluation['best_drop_week'], 'Injured RB')

    def test_a_player_worse_than_everyone_gains_nothing_and_names_no_drop(self):
        evaluation = evaluate_candidate(_player('fa', 'TE', 2.0, 2.0), _our_roster())
        self.assertEqual(evaluation['lineup_gain_week'], 0.0)
        self.assertEqual(evaluation['lineup_gain_ros_per_game'], 0.0)
        self.assertLess(evaluation['same_pos_ros_delta'], 0)
        # Regression (first report, 2026-09-14): every zero-gain QB/RB/K/D-ST showed "Jordan Addison"
        # as the drop, which read like advice to cut him.
        self.assertIsNone(evaluation['best_drop_week'])
        self.assertIsNone(evaluation['best_drop_ros'])

    def test_locked_players_are_not_offered_as_the_drop_now(self):
        # Regression (2026-09-14, a real failed add/drop): Jordan Addison was recommended as the drop
        # although his week 1 game had been played, so ESPN had him roster-locked.
        roster = _our_roster()
        roster['roster_locked'] = roster['player_name'].isin(['Weak RB', 'Weak WR'])
        evaluation = evaluate_candidate(_player('fa', 'WR', 15.0, 12.0), roster)

        self.assertEqual(evaluation['best_drop_ros'], 'Weak RB')  # the best plan ignores the lock ...
        self.assertEqual(evaluation['best_drop_now'], 'te1')  # ... the executable one doesn't
        self.assertAlmostEqual(evaluation['lineup_gain_ros_now'], 4.5)

        candidate = {**_player('fa', 'WR', 15.0, 12.0), 'espn_status': 'WAIVERS', 'injury_status': 'ACTIVE'}
        verdict = build_verdict(candidate, evaluation, 2, waiver_rank=6, team_count=10)
        self.assertIn('Weak RB je teď zamčený', verdict)
        self.assertIn('hned jde uvolnit jen te1', verdict)

    def test_marginal_verdict_only_quotes_the_side_that_gains(self):
        # Regression (2026-09-14): a season-only gain printed "týden 2 +0,0 b. (za None)".
        candidate = {**_player('fa', 'WR', 5.0, 8.1), 'espn_status': 'FREEAGENT', 'injury_status': 'ACTIVE'}
        evaluation = {'lineup_gain_ros_per_game': 0.6, 'lineup_gain_week': 0.0, 'best_drop_week': None, 'best_drop_ros': 'Weak WR', 'best_drop_now': 'Weak WR',
                      'week_gain_with_ros_drop': 0.0, 'same_pos_ros_delta': 4.1, 'replaces_same_pos': 'Weak WR'}
        verdict = build_verdict(candidate, evaluation, 2, waiver_rank=6, team_count=10)
        self.assertEqual(verdict, 'Okrajové zlepšení: sezóna +0,6 b./zápas (za Weak WR).')

    def test_verdict_warns_when_returns_carry_the_projection(self):
        candidate = {**_player('fa', 'WR', 15.0, 12.0), 'espn_status': 'FREEAGENT', 'proj_return_share': 0.55, 'injury_status': 'ACTIVE'}
        verdict = build_verdict(candidate, evaluate_candidate(candidate, _our_roster()), 2, waiver_rank=6, team_count=10)
        self.assertIn('55 % projekce tvoří returny', verdict)


class DecisionDeadlineAndVerdictTests(unittest.TestCase):
    def test_waiver_claim_deadline_in_prague_time_and_priority(self):
        candidate = {**_player('w', 'TE', 6.4, 6.3), 'espn_status': 'WAIVERS', 'waiver_process_utc': '2026-09-16T07:00:00Z',
                     'next_kickoff_utc': '2026-09-20T17:00:00Z', 'injury_status': 'ACTIVE'}
        availability, deadline = decision_deadline(candidate, '2026-09-14T12:00:00Z')
        self.assertEqual(availability, 'waiver')
        self.assertEqual(deadline, 'claim do st 16. 9. 09:00')

        evaluation = evaluate_candidate(candidate, _our_roster())
        verdict = build_verdict(candidate, evaluation, 2, waiver_rank=6, team_count=10)
        self.assertIn('naše pořadí 6/10', verdict)

    def test_free_agent_deadline_is_his_kickoff(self):
        candidate = {'espn_status': 'FREEAGENT', 'next_kickoff_utc': '2026-09-18T00:15:00Z'}
        self.assertEqual(decision_deadline(candidate, '2026-09-14T12:00:00Z'), ('volný – přidat ihned', 'před výkopem pá 18. 9. 02:15'))


class BuildPlayerOutlookTests(unittest.TestCase):
    def test_week_and_season_values_are_league_scored(self):
        table = build_scoring_table(pd.DataFrame([
            {'stat_id': 42, 'points': 0.1, 'points_dst': 0.1}, {'stat_id': 43, 'points': 6.0, 'points_dst': 6.0},
        ]))
        pool = pd.DataFrame([{
            'player_id': '1', 'player_name': 'Some WR', 'pos': 'WR', 'nfl_team': 'GB', 'fantasy_team': None, 'espn_status': 'FREEAGENT',
            'injury_status': 'ACTIVE', 'opponent': 'CHI', 'kickoff_utc': '2026-09-20T17:00:00Z',
            'proj_stats': {'42': 60.0, '43': 0.5, '58': 6.0}, 'season_proj_stats': {'42': 850.0, '43': 6.0},
            'season_actual_stats': {'42': 147.0, '43': 2.0}, 'prev_season_actual_stats': None, 'waiver_process_utc': None,
            'pct_owned': 12.0, 'pct_owned_change': 8.5, 'pct_started': 3.0,
        }])
        context = {'fumble_point_value': -2.0, 'return_point_rates': (0.1, 6.0), 'points_by_abbr': {}}

        row = build_player_outlook(pool, table, {'1': 101.0}, context, week=2).iloc[0]

        self.assertAlmostEqual(row['week_proj_pts'], 9.0)
        self.assertAlmostEqual(row['week_our_ctp'], 9.0)
        self.assertAlmostEqual(row['season_proj_pts'], 121.0)
        self.assertAlmostEqual(row['season_proj_per_game'], 7.12)
        self.assertAlmostEqual(row['season_actual_pts'], 26.7)
        self.assertEqual(row['proj_opportunities'], 6.0)
        self.assertEqual(row['our_season_ctp'], 101.0)
        self.assertAlmostEqual(row['rank_score'], 16.12)


class BuildWeekHistoryTests(unittest.TestCase):
    def test_text_marks_estimates_logged_only_after_kickoff(self):
        week_inputs = {1: {
            'calc': pd.DataFrame([{'player_id': '1', 'pts_total': 20.2}, {'player_id': '2', 'pts_total': 4.0}]),
            'stats': pd.DataFrame([{'player_id': '1', 'kickoff_utc': '2026-09-13T17:00:00Z'}, {'player_id': '2', 'kickoff_utc': '2026-09-13T17:00:00Z'}]),
            'estimates': pd.DataFrame([
                {'player_id': '1', 'pulled_at': '2026-09-14T08:00:00Z', 'estimate_source': 'pool', 'proj_pts': 6.8},
                {'player_id': '2', 'pulled_at': '2026-09-12T08:00:00Z', 'estimate_source': 'pool', 'proj_pts': 7.0},
            ]),
        }}
        history = build_week_history(week_inputs)

        self.assertEqual(history['1']['history'], 'W1 20,2 (odhad* 6,8)')
        self.assertEqual(history['2']['history'], 'W1 4,0 (odhad 7,0)')
        self.assertAlmostEqual(history['2']['last_week_delta'], -3.0)


class FitTests(unittest.TestCase):
    def _roster(self) -> pd.DataFrame:
        # CzechMate shape: no TE at all, one K, one D/ST, both MIN backs sharing a bye week.
        return pd.DataFrame([
            {'player_name': 'Josh Allen', 'pos': 'QB', 'roster_slot': 'QB', 'bye_week': 7, 'week_value': 26.0, 'ros_value': 26.0},
            {'player_name': 'Fairbairn', 'pos': 'K', 'roster_slot': 'K', 'bye_week': 6, 'week_value': 7.5, 'ros_value': 7.1},
            {'player_name': 'Texans D/ST', 'pos': 'D/ST', 'roster_slot': 'D/ST', 'bye_week': 6, 'week_value': 17.9, 'ros_value': 18.6},
            {'player_name': 'Mason', 'pos': 'RB', 'roster_slot': 'BE', 'bye_week': 9, 'week_value': 9.5, 'ros_value': 9.0},
            {'player_name': 'Jones', 'pos': 'RB', 'roster_slot': 'BE', 'bye_week': 9, 'week_value': 8.6, 'ros_value': 8.0},
            {'player_name': 'Injured', 'pos': 'TE', 'roster_slot': 'IR', 'bye_week': 5, 'week_value': 0.0, 'ros_value': 0.0},
        ])

    def test_bye_gaps_only_count_weeks_where_everyone_at_the_position_is_off(self):
        gaps = build_bye_gaps(self._roster())
        self.assertEqual(gaps['RB'], [9])  # both active RBs share week 9
        self.assertEqual(gaps['K'], [6])
        self.assertNotIn('TE', gaps)  # the only TE sits on IR, so he is not counted at all

    def test_fit_prefers_a_lineup_upgrade_then_an_unfilled_position_then_a_bye_hole(self):
        roster = self._roster()
        counts = roster[roster['roster_slot'] != 'IR']['pos'].value_counts().to_dict()
        gaps = build_bye_gaps(roster)

        upgrade = classify_fit({'pos': 'WR', 'lineup_gain_ros_per_game': 5.75, 'lineup_gain_week': 5.3, 'best_drop_ros': 'Addison',
                                'best_drop_week': 'Addison', 'same_pos_ros_delta': 8.9, 'season_proj_per_game': 15.4, 'bye_week': 8}, counts, gaps, 2)
        missing_pos = classify_fit({'pos': 'TE', 'lineup_gain_ros_per_game': 0.0, 'lineup_gain_week': 0.0, 'same_pos_ros_delta': 0.0,
                                    'season_proj_per_game': 6.5, 'bye_week': 8}, counts, gaps, 2)
        bye_cover = classify_fit({'pos': 'RB', 'lineup_gain_ros_per_game': 0.0, 'lineup_gain_week': 0.0, 'same_pos_ros_delta': -1.0,
                                  'season_proj_per_game': 7.0, 'bye_week': 11}, counts, gaps, 2)
        useless = classify_fit({'pos': 'RB', 'lineup_gain_ros_per_game': 0.0, 'lineup_gain_week': 0.0, 'same_pos_ros_delta': -4.0,
                                'season_proj_per_game': 2.0, 'bye_week': 9}, counts, gaps, 2)

        self.assertGreater(upgrade[0], missing_pos[0])
        self.assertGreater(missing_pos[0], bye_cover[0])
        self.assertGreater(bye_cover[0], useless[0])
        self.assertIn('zlepší sezónní sestavu', upgrade[1])
        self.assertIn('na pozici TE nemáme nikoho', missing_pos[1])
        self.assertIn('pokryje bye týden 9', bye_cover[1])
        self.assertEqual(useless[1], 'pro naši soupisku bez přínosu')

    def test_focus_sheet_keeps_only_free_agents_that_fit(self):
        roster = self._roster()
        evaluated = pd.DataFrame([
            {'player_id': '1', 'player_name': 'Volny TE', 'pos': 'TE', 'nfl_team': 'PHI', 'espn_status': 'FREEAGENT', 'bye_week': 8,
             'lineup_gain_ros_per_game': 0.0, 'lineup_gain_week': 0.0, 'same_pos_ros_delta': 0.0, 'season_proj_per_game': 6.5, 'rank_score': 12.0},
            {'player_id': '2', 'player_name': 'Na waiveru', 'pos': 'WR', 'nfl_team': 'SF', 'espn_status': 'WAIVERS', 'bye_week': 8,
             'lineup_gain_ros_per_game': 5.75, 'lineup_gain_week': 5.3, 'same_pos_ros_delta': 8.9, 'season_proj_per_game': 15.4, 'rank_score': 31.0},
            {'player_id': '3', 'player_name': 'Bez prinosu', 'pos': 'RB', 'nfl_team': 'LV', 'espn_status': 'FREEAGENT', 'bye_week': 9,
             'lineup_gain_ros_per_game': 0.0, 'lineup_gain_week': 0.0, 'same_pos_ros_delta': -4.0, 'season_proj_per_game': 2.0, 'rank_score': 4.0},
        ])
        focus = build_free_agent_focus(attach_fit(evaluated, roster, week=2))

        self.assertListEqual(list(focus['player_name']), ['Volny TE'])  # waiver player and no-fit player dropped
        self.assertEqual(focus.iloc[0]['pos_rank'], 1)

    def test_attach_bye_weeks_maps_by_nfl_team(self):
        outlook = pd.DataFrame([{'player_id': '1', 'nfl_team': 'KC'}, {'player_id': '2', 'nfl_team': 'GB'}])
        result = attach_bye_weeks(outlook, {'KC': 5})
        self.assertEqual(result.iloc[0]['bye_week'], 5)
        self.assertTrue(pd.isna(result.iloc[1]['bye_week']))  # a team without a bye entry stays empty


class InjuredReserveTests(unittest.TestCase):
    def test_an_ir_status_player_is_never_the_drop_and_shows_up_as_an_ir_option(self):
        # 2026-09-17: Jordan Mason went on IR and the report offered him as the drop, ahead of a
        # far weaker Addison — while two IR slots sat empty.
        roster = _our_roster()
        roster['injury_status'] = ['ACTIVE'] * len(roster)
        roster.loc[roster['player_name'] == 'Weak RB', 'injury_status'] = 'INJURY_RESERVE'

        evaluation = evaluate_candidate(_player('fa', 'WR', 15.0, 12.0), roster)
        self.assertNotEqual(evaluation['best_drop_ros'], 'Weak RB')

        options = build_ir_options(roster)
        self.assertEqual(options['free_slots'], 1)  # the fixture already has one IR slot used
        self.assertListEqual(options['players'], ['Weak RB'])


class FreeAgentFocusCapTests(unittest.TestCase):
    def test_no_position_can_crowd_out_the_list(self):
        rows = [{'player_id': str(i), 'player_name': f'TE {i}', 'pos': 'TE', 'nfl_team': 'PHI', 'espn_status': 'FREEAGENT',
                 'fit_score': 70 + i, 'rank_score': 10.0} for i in range(6)]
        rows.append({'player_id': 'wr', 'player_name': 'WR fit', 'pos': 'WR', 'nfl_team': 'SF', 'espn_status': 'FREEAGENT',
                     'fit_score': 60.0, 'rank_score': 20.0})
        focus = build_free_agent_focus(pd.DataFrame(rows), top_n=10, max_per_pos=3)

        self.assertEqual(list(focus['pos']).count('TE'), 3)
        self.assertIn('WR fit', list(focus['player_name']))


class ByeCalendarTests(unittest.TestCase):
    def _roster(self) -> pd.DataFrame:
        # CzechMate's real shape (2026-09-17): the only QB is off in week 7, K and D/ST are both
        # Houston (week 8), and five skill players share week 11.
        rows = [
            ('Josh Allen', 'QB', 7, 26.3), ('Fairbairn', 'K', 8, 7.1), ('Texans D/ST', 'D/ST', 8, 18.6),
            ('Javonte Williams', 'RB', 14, 13.5), ('Kyren Williams', 'RB', 11, 11.9), ('Judkins', 'RB', 11, 11.8),
            ('Price', 'RB', 11, 9.7), ('Jones', 'RB', 6, 8.0), ('Mason', 'RB', 6, 9.0), ('Nacua', 'WR', 11, 14.0), ('Turpin', 'WR', 14, 14.9),
            ('Dike', 'WR', 9, 14.6), ('Watson', 'WR', 11, 8.0), ('Waddle', 'WR', 10, 8.2), ('Addison', 'WR', 6, 6.6),
        ]
        return pd.DataFrame([
            {'player_name': name, 'pos': pos, 'bye_week': bye, 'ros_value': value, 'roster_slot': 'BE'}
            for name, pos, bye, value in rows
        ])

    def test_weeks_we_cannot_field_a_lineup_are_flagged_separately_from_merely_thin_weeks(self):
        calendar = build_bye_calendar(self._roster()).set_index('week')

        self.assertFalse(calendar.loc[7, 'can_fill_lineup'])  # no second QB
        self.assertEqual(calendar.loc[7, 'unfilled_slots'], 'QB')
        self.assertFalse(calendar.loc[8, 'can_fill_lineup'])  # K and D/ST are both Houston
        self.assertEqual(calendar.loc[8, 'unfilled_slots'], 'K, D/ST')
        self.assertTrue(calendar.loc[11, 'can_fill_lineup'])  # five out, still legal
        self.assertEqual(calendar.loc[11, 'out_count'], 5)
        self.assertLess(calendar.loc[11, 'delta_vs_full'], 0)
        self.assertEqual(calendar.loc[6, 'delta_vs_full'], 0.0)  # both week 6 players are bench anyway

    def test_a_pickup_whose_bye_lands_on_an_already_broken_week_costs_nothing_there(self):
        roster = self._roster()
        with_lane = pd.concat([
            roster[roster['player_name'] != 'Addison'],
            pd.DataFrame([{'player_name': 'Jaylin Lane', 'pos': 'WR', 'bye_week': 7, 'ros_value': 13.9, 'roster_slot': 'BE'}]),
        ], ignore_index=True)
        before = build_bye_calendar(roster).set_index('week')
        after = build_bye_calendar(with_lane).set_index('week')

        self.assertEqual(after.loc[7, 'lineup_value'], before.loc[7, 'lineup_value'])  # week 7 unchanged
        self.assertGreater(after.loc[11, 'lineup_value'], before.loc[11, 'lineup_value'])  # helps the thin week


class PositionLimitTests(unittest.TestCase):
    def test_position_summary_marks_a_full_position_and_the_verdict_says_who_must_go(self):
        roster = _our_roster()
        roster['injury_status'] = 'ACTIVE'
        summary = build_position_summary(roster, {'WR': 5, 'RB': 6, 'D/ST': 2}).set_index('pos')

        self.assertEqual(summary.loc['WR', 'na_soupisce'], 5)
        self.assertTrue(summary.loc['WR', 'at_limit'])  # five WRs against a limit of five
        self.assertFalse(summary.loc['RB', 'at_limit'])

        candidate = {**_player('fa', 'WR', 15.0, 12.0), 'espn_status': 'FREEAGENT', 'injury_status': 'ACTIVE'}
        evaluation = evaluate_candidate(candidate, roster)
        self.assertEqual(evaluation['best_drop_same_pos'], 'Weak WR')  # the spot comes from a WR

        verdict = build_verdict(candidate, evaluation, 2, waiver_rank=5, team_count=10,
                                position_summary={record['pos']: record for record in build_position_summary(roster, {'WR': 5}).to_dict('records')})
        self.assertIn('Na pozici WR máme plný stav (5/5', verdict)
        self.assertIn('Weak WR', verdict)


class EntryThresholdTests(unittest.TestCase):
    def test_threshold_is_the_weakest_startable_spot_not_the_weakest_player(self):
        roster = _our_roster()  # flex spots end up held by 9.0 and 8.0 players
        thresholds = build_entry_thresholds(roster, positions=('WR', 'TE', 'QB'))

        # a newcomer has to beat the weakest lineup spot he is eligible for, not the worst bench man
        self.assertAlmostEqual(thresholds['WR'], 7.6, places=1)  # the weakest startable spot is a 7.5 flex
        self.assertAlmostEqual(thresholds['TE'], 7.6, places=1)
        self.assertGreater(thresholds['QB'], 26.0)  # our QB is 26.0, a backup QB never starts

    def test_a_position_we_cannot_start_returns_none(self):
        roster = _our_roster()
        self.assertIsNone(build_entry_thresholds(roster, positions=('QB',), ceiling=10.0)['QB'])


class PlayoffTests(unittest.TestCase):
    def _roster(self) -> pd.DataFrame:
        # Two starters (Javonte, Turpin) really do share a week 14 bye — the first playoff round.
        rows = [
            ('Josh Allen', 'QB', 7, 26.3), ('Fairbairn', 'K', 8, 7.1), ('Texans D/ST', 'D/ST', 8, 18.6),
            ('Javonte Williams', 'RB', 14, 13.5), ('Turpin', 'WR', 14, 14.9), ('Kyren Williams', 'RB', 11, 11.9),
            ('Nacua', 'WR', 11, 14.0), ('Dike', 'WR', 9, 14.6),
        ]
        return pd.DataFrame([
            {'player_name': name, 'pos': pos, 'bye_week': bye, 'ros_value': value, 'roster_slot': 'BE'}
            for name, pos, bye, value in rows
        ])

    def test_bye_calendar_marks_playoff_weeks(self):
        calendar = build_bye_calendar(self._roster(), playoff_weeks=(14, 15, 16, 17, 18)).set_index('week')
        self.assertTrue(calendar.loc[14, 'je_playoff'])
        self.assertFalse(calendar.loc[11, 'je_playoff'])

    def test_a_playoff_bye_costs_fit_and_covering_a_playoff_hole_earns_it(self):
        roster = self._roster()
        counts = roster['pos'].value_counts().to_dict()
        gaps = build_bye_gaps(roster)
        playoff = (14, 15, 16, 17, 18)

        base = {'pos': 'WR', 'lineup_gain_ros_per_game': 0.0, 'lineup_gain_week': 0.0, 'same_pos_ros_delta': 2.0,
                'season_proj_per_game': 9.0, 'replaces_same_pos': 'Dike'}
        clean = classify_fit({**base, 'bye_week': 9}, counts, gaps, 2, playoff_weeks=playoff)
        playoff_bye = classify_fit({**base, 'bye_week': 15}, counts, gaps, 2, playoff_weeks=playoff)

        self.assertGreater(clean[0], playoff_bye[0])
        self.assertIn('bye v play off týdnu 15', playoff_bye[1])

    def test_covering_a_position_that_is_empty_in_a_playoff_week_earns_a_bonus(self):
        # QB Allen is off in week 7 (regular season), so a backup QB gets no playoff bonus;
        # move his bye into the playoffs and the same candidate does.
        roster = self._roster()
        counts = roster['pos'].value_counts().to_dict()
        candidate = {'pos': 'QB', 'bye_week': 9, 'season_proj_per_game': 18.0, 'lineup_gain_ros_per_game': 0.0,
                     'lineup_gain_week': 0.0, 'same_pos_ros_delta': 0.0}
        playoff = (14, 15, 16, 17, 18)

        regular_gap = classify_fit(candidate, counts, build_bye_gaps(roster), 2, playoff_weeks=playoff)
        roster.loc[roster['player_name'] == 'Josh Allen', 'bye_week'] = 15
        playoff_gap = classify_fit(candidate, counts, build_bye_gaps(roster), 2, playoff_weeks=playoff)

        self.assertNotIn('play off bye', regular_gap[1])
        self.assertIn('pokryje play off bye v týdnu 15', playoff_gap[1])
        self.assertGreater(playoff_gap[0], regular_gap[0])


class BenchValueTests(unittest.TestCase):
    def test_a_pickup_that_never_starts_is_still_scored_against_our_weakest_player(self):
        # Corrected 2026-09-17: a bench add was scored purely on lineup gain, so a clear upgrade of
        # the last roster spot looked worthless.
        roster = _our_roster()
        roster['injury_status'] = 'ACTIVE'
        candidate = _player('fa', 'TE', 6.0, 6.0)  # below every lineup spot

        evaluation = evaluate_candidate(candidate, roster)
        self.assertEqual(evaluation['lineup_gain_ros_per_game'], 0.0)
        self.assertEqual(evaluation['worst_roster_player'], 'Weak RB')  # 3.0, the weakest of all
        self.assertAlmostEqual(evaluation['bench_upgrade'], 3.0)

        score, reason = classify_fit({**candidate, **evaluation, 'season_proj_per_game': 6.0, 'bye_week': 9},
                                     roster['pos'].value_counts().to_dict(), {}, week=2)
        self.assertGreater(score, 0)
        self.assertIn('zlepší lavičku o +3,0 b./zápas proti Weak RB', reason)


class PriorWeekUsageTests(unittest.TestCase):
    def test_projected_volume_of_the_previous_week_next_to_the_target_week(self):
        prior = pd.DataFrame([
            {'player_id': '1', 'pos': 'WR', 'proj_rush_att': 0.2, 'proj_targets': 3.0},
            {'player_id': '2', 'pos': 'QB', 'proj_pass_att': 30.0, 'proj_rush_att': 4.0},
            {'player_id': '3', 'pos': 'D/ST', 'proj_rush_att': None, 'proj_targets': None},
        ])
        usage = build_prior_week_usage(prior)
        self.assertAlmostEqual(usage['1'], 3.2)
        self.assertAlmostEqual(usage['2'], 34.0)
        self.assertIsNone(usage['3'])

        outlook = pd.DataFrame([
            {'player_id': '1', 'proj_opportunities': 5.4},  # role growing
            {'player_id': '9', 'proj_opportunities': 8.0},  # no week-1 projection at all
        ])
        result = attach_prior_week_usage(outlook, usage).set_index('player_id')
        self.assertAlmostEqual(result.loc['1', 'proj_opp_trend'], 2.2)
        self.assertTrue(pd.isna(result.loc['9', 'proj_opp_trend']))


if __name__ == '__main__':
    unittest.main()

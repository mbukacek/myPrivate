import unittest

import pandas as pd

from support_recommendation_review import build_recommendation_review


class RecommendationReviewTest(unittest.TestCase):
    def test_misses_get_cause_from_pre_week_flags(self):
        players = pd.DataFrame([
            {'player_id': '1', 'player_name': 'Hutch', 'pos': 'WR', 'slot': 'WR/TE', 'is_starter': True, 'in_optimal_lineup': False, 'actual_pts': 1.3},
            {'player_id': '2', 'player_name': 'Turpin', 'pos': 'WR', 'slot': 'BE', 'is_starter': False, 'in_optimal_lineup': True, 'actual_pts': 23.5},
            {'player_id': '3', 'player_name': 'Dike', 'pos': 'WR', 'slot': 'WR', 'is_starter': True, 'in_optimal_lineup': True, 'actual_pts': 20.0},
            {'player_id': '4', 'player_name': 'Puka', 'pos': 'WR', 'slot': 'IR', 'is_starter': False, 'in_optimal_lineup': False, 'actual_pts': None},
            {'player_id': '5', 'player_name': 'Other', 'pos': 'RB', 'slot': 'BE', 'is_starter': False, 'in_optimal_lineup': False, 'actual_pts': 3.0},
        ])
        recs = pd.DataFrame([
            {'player_name': 'Hutch', 'recommendation': 'start', 'reason': 'WR2'},
            {'player_name': 'Turpin', 'recommendation': 'BENCH', 'reason': 'snaps'},
            {'player_name': 'Dike', 'recommendation': 'START', 'reason': 'KR1'},
        ])
        flags = {'1': 'TD_DEPENDENT, XFP_GAP', '2': 'RETURNER, BACK_FROM_ABSENCE, RETURN_ROLE_LOST'}
        rows, summary = build_recommendation_review(players, recs, flags)
        self.assertEqual(len(rows), 4)   # IR left out
        hutch = rows[rows['player_name'] == 'Hutch'].iloc[0]
        self.assertTrue(hutch['outcome'].startswith('CHYBA'))
        self.assertIn('TD výkyv', hutch['probable_cause'])
        turpin = rows[rows['player_name'] == 'Turpin'].iloc[0]
        self.assertIn('návrat role', turpin['probable_cause'])
        self.assertIn('útočných snapů', turpin['probable_cause'])
        self.assertEqual(rows[rows['player_name'] == 'Other'].iloc[0]['outcome'], 'nepokryto doporučením')
        self.assertEqual(summary['recommended_pts'], 21.3)
        self.assertEqual(summary['optimal_pts'], 43.5)
        self.assertEqual(summary['recommendation_loss'], 22.2)
        self.assertEqual(summary['errors'], 2)

    def test_without_recommendations_no_loss_is_claimed(self):
        players = pd.DataFrame([{'player_id': '1', 'player_name': 'A', 'pos': 'WR', 'slot': 'WR', 'is_starter': True, 'in_optimal_lineup': True, 'actual_pts': 10}])
        rows, summary = build_recommendation_review(players, pd.DataFrame(), {})
        self.assertIsNone(summary['recommendation_loss'])
        self.assertEqual(summary['actual_pts'], 10)


if __name__ == '__main__':
    unittest.main()

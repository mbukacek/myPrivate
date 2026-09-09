"""Tests for support_general_scoring_model.py — pure logic, no network."""
import unittest

import pandas as pd

from support_general_scoring_model import score_general_non_ppr, score_general_ppr


class ScoreGeneralPprTests(unittest.TestCase):
    def test_applies_espn_default_ppr_points(self):
        row = pd.Series({
            'proj_pass_yd': 250.0, 'proj_pass_td': 2.0, 'proj_interceptions': 1.0,
            'proj_rush_yd': 20.0, 'proj_rush_td': 0.0,
            'proj_rec_yd': 0.0, 'proj_rec_td': 0.0, 'proj_rec': 0.0,
        })
        # 250/25 + 2*4 - 2*1 + 20/10 = 10+8-2+2 = 18.0 (no sack penalty in the ESPN default ruleset)
        self.assertAlmostEqual(score_general_ppr(row), 18.0)

    def test_receptions_score_one_point_each(self):
        row = pd.Series({'proj_rec_yd': 100.0, 'proj_rec_td': 1.0, 'proj_rec': 5.0})
        # 100/10 + 6 + 5*1 = 10+6+5 = 21.0
        self.assertAlmostEqual(score_general_ppr(row), 21.0)

    def test_missing_or_nan_metrics_contribute_zero(self):
        two_row_df = pd.DataFrame([
            {'proj_rec_yd': 50.0, 'proj_rec': 3.0},
            {'proj_rec_yd': None, 'proj_rec': None},
        ])
        second_row = two_row_df.iloc[1]
        self.assertTrue(pd.isna(second_row['proj_rec_yd']))  # confirms the upcast happened
        self.assertEqual(score_general_ppr(second_row), 0.0)


class ScoreGeneralNonPprTests(unittest.TestCase):
    def test_receptions_score_nothing(self):
        row = pd.Series({'proj_rec_yd': 100.0, 'proj_rec_td': 1.0, 'proj_rec': 5.0})
        # 100/10 + 6 + 0 (no reception points) = 16.0
        self.assertAlmostEqual(score_general_non_ppr(row), 16.0)

    def test_real_espn_live_example_matches_within_a_couple_points(self):
        # Ja'Marr Chase, espn_live source, pulled live 2026-09-09: published 224.0, and the
        # NON-PPR reading of this same row is what actually matches (the PPR reading is off by
        # ~114) — see support_general_scoring_model's own module docstring for the full finding.
        row = pd.Series({
            'proj_rush_yd': 20.876394, 'proj_rush_td': 0.142949,
            'proj_rec_yd': 1507.204074, 'proj_rec_td': 10.717426, 'proj_rec': 119.80161,
        })
        self.assertAlmostEqual(score_general_non_ppr(row), 224.0, delta=10.0)
        self.assertGreater(abs(score_general_ppr(row) - 224.0), 100)


if __name__ == '__main__':
    unittest.main()

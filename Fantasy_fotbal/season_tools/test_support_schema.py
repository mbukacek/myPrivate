"""Tests for support_schema.py — structural guards on the schema itself, independent of any
particular workbook file. Two concerns: Excel's hard sheet-name-length limit, and the "one
canonical stat-metric order, used everywhere" rule (see feedback_schema_consistency memory).
"""
import unittest

from support_schema import get_all_workbook_names, get_stat_metric_columns, get_workbook_schema

# The five period-scoped workbook families are intentionally absent from get_all_workbook_names()
# (each is split one workbook per season/week, created on demand — see support_schema.py's own
# docstring), so they're checked explicitly here too.
PERIOD_SCOPED_KEYS = ['stats_nflverse_year', 'stats_espn_week', 'proj_espn_week', 'news_espn_week', 'scoring_calc_week', 'scoring_external_week', 'roster_espn_draft']
ALL_SCHEMA_KEYS = get_all_workbook_names() + PERIOD_SCOPED_KEYS


class TabNameLengthTests(unittest.TestCase):
    def test_no_tab_name_exceeds_excels_31_character_limit(self):
        # Excel silently refuses/repairs a workbook with a >31-char sheet name (caught the hard
        # way once already: 'player_stats_season_current_2026' was 32 chars, renamed to
        # 'player_stats_current_2026'). Guard every workbook's schema against a repeat.
        for workbook in ALL_SCHEMA_KEYS:
            for tab_name in get_workbook_schema(workbook):
                self.assertLessEqual(len(tab_name), 31, f'{workbook}/{tab_name} exceeds 31 characters')


class CanonicalMetricOrderTests(unittest.TestCase):
    def test_player_stats_weekly_uses_canonical_metric_order(self):
        columns = get_workbook_schema('stats_nflverse_year')['player_stats_weekly']['columns']
        metric_set = set(get_stat_metric_columns())
        metrics_in_columns = [c for c in columns if c in metric_set]
        self.assertEqual(metrics_in_columns, get_stat_metric_columns())

    def test_projections_long_uses_canonical_metric_order_with_proj_prefix(self):
        columns = get_workbook_schema('2_proj_all_global_y')['projections_long']['columns']
        prefixed = [f'proj_{metric}' for metric in get_stat_metric_columns()]
        prefixed_set = set(prefixed)
        metrics_in_columns = [c for c in columns if c in prefixed_set]
        self.assertEqual(metrics_in_columns, prefixed)

    def test_projections_long_covers_the_full_metric_set_not_a_subset(self):
        # Caught once already: projections_long used to carry only 6 of the 16 metrics, in a
        # different order than player_stats_weekly. Every canonical metric must appear.
        columns = set(get_workbook_schema('2_proj_all_global_y')['projections_long']['columns'])
        for metric in get_stat_metric_columns():
            self.assertIn(f'proj_{metric}', columns)

    def test_week_proj_current_uses_canonical_metric_order_with_proj_prefix(self):
        columns = get_workbook_schema('proj_espn_week')['week_proj_current']['columns']
        prefixed = [f'proj_{metric}' for metric in get_stat_metric_columns()]
        prefixed_set = set(prefixed)
        metrics_in_columns = [c for c in columns if c in prefixed_set]
        self.assertEqual(metrics_in_columns, prefixed)

    def test_weekly_whole_pool_tables_use_canonical_metric_order(self):
        stats_columns = get_workbook_schema('stats_espn_week')['week_stats_current']['columns']
        metric_set = set(get_stat_metric_columns())
        self.assertEqual([c for c in stats_columns if c in metric_set], get_stat_metric_columns())

        proj_columns = get_workbook_schema('proj_espn_week')['pool_proj_current']['columns']
        prefixed = [f'proj_{metric}' for metric in get_stat_metric_columns()]
        self.assertEqual([c for c in proj_columns if c in set(prefixed)], prefixed)


if __name__ == '__main__':
    unittest.main()

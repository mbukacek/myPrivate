"""Tests for support_validate.py — each check must actually catch its planted bad-data case."""
import unittest

import pandas as pd

from support_validate import (
    check_allowed_values, check_duplicate_primary_key, check_referential_player_id,
    check_schema, check_value_range, has_blocking_errors, validate_dataframe,
)


class CheckSchemaTests(unittest.TestCase):
    def test_missing_column_is_an_error(self):
        df = pd.DataFrame([{'team': 'BUF'}])  # missing player_id, source, pulled_at, ...
        findings = check_schema(df, 'stats_nflverse_year', '_sources_log')
        self.assertTrue(any(f['severity'] == 'error' for f in findings))

    def test_matching_columns_produce_no_findings(self):
        df = pd.DataFrame(columns=['source_name', 'url', 'pull_method', 'last_pulled_at', 'coverage_note'])
        findings = check_schema(df, 'stats_nflverse_year', '_sources_log')
        self.assertEqual(findings, [])

    def test_extra_column_is_a_warning_not_an_error(self):
        df = pd.DataFrame(columns=['source_name', 'url', 'pull_method', 'last_pulled_at', 'coverage_note', 'oops'])
        findings = check_schema(df, 'stats_nflverse_year', '_sources_log')
        self.assertTrue(all(f['severity'] == 'warning' for f in findings))
        self.assertTrue(len(findings) > 0)


class CheckDuplicatePrimaryKeyTests(unittest.TestCase):
    def test_duplicate_key_is_caught(self):
        df = pd.DataFrame([
            {'team': 'BUF', 'pos': 'QB', 'depth_rank': 1, 'player_id': '1', 'player_name': 'A', 'as_of_date': 'x', 'source': 'y'},
            {'team': 'BUF', 'pos': 'QB', 'depth_rank': 1, 'player_id': '2', 'player_name': 'B', 'as_of_date': 'x', 'source': 'y'},
        ])
        findings = check_duplicate_primary_key(df, '3_news_espn_global_y', 'depth_charts_current')
        self.assertTrue(any(f['check'] == 'duplicate_primary_key' for f in findings))

    def test_unique_keys_produce_no_findings(self):
        df = pd.DataFrame([
            {'team': 'BUF', 'pos': 'QB', 'depth_rank': 1, 'player_id': '1', 'player_name': 'A', 'as_of_date': 'x', 'source': 'y'},
            {'team': 'BUF', 'pos': 'QB', 'depth_rank': 2, 'player_id': '2', 'player_name': 'B', 'as_of_date': 'x', 'source': 'y'},
        ])
        findings = check_duplicate_primary_key(df, '3_news_espn_global_y', 'depth_charts_current')
        self.assertEqual(findings, [])


class CheckReferentialPlayerIdTests(unittest.TestCase):
    def test_unresolved_placeholder_is_flagged(self):
        df = pd.DataFrame([{'player_id': 'UNRESOLVED::nobody|BUF'}, {'player_id': '111'}])
        findings = check_referential_player_id(df)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]['severity'], 'warning')

    def test_no_player_id_column_produces_no_findings(self):
        self.assertEqual(check_referential_player_id(pd.DataFrame([{'x': 1}])), [])


class CheckValueRangeTests(unittest.TestCase):
    def test_below_minimum_is_an_error(self):
        df = pd.DataFrame([{'ctp': -5.0}, {'ctp': 200.0}])
        findings = check_value_range(df, 'ctp', minimum=0)
        self.assertTrue(any(f['severity'] == 'error' for f in findings))

    def test_within_range_produces_no_findings(self):
        df = pd.DataFrame([{'ctp': 5.0}, {'ctp': 200.0}])
        self.assertEqual(check_value_range(df, 'ctp', minimum=0, maximum=500), [])


class CheckAllowedValuesTests(unittest.TestCase):
    def test_invalid_status_is_caught(self):
        df = pd.DataFrame([{'status': 'OUT'}, {'status': 'MAYBE_PLAYING'}])
        findings = check_allowed_values(df, 'status', {'OUT', 'ACTIVE'})
        self.assertTrue(any(f['severity'] == 'error' for f in findings))

    def test_all_valid_values_produce_no_findings(self):
        df = pd.DataFrame([{'status': 'OUT'}, {'status': 'ACTIVE'}])
        self.assertEqual(check_allowed_values(df, 'status', {'OUT', 'ACTIVE'}), [])


class HasBlockingErrorsTests(unittest.TestCase):
    def test_error_blocks(self):
        self.assertTrue(has_blocking_errors([{'severity': 'error'}]))

    def test_warning_alone_does_not_block(self):
        self.assertFalse(has_blocking_errors([{'severity': 'warning'}]))

    def test_empty_findings_do_not_block(self):
        self.assertFalse(has_blocking_errors([]))


class ValidateDataframeBundleTests(unittest.TestCase):
    def test_bundles_schema_and_duplicate_checks(self):
        df = pd.DataFrame([{'source_name': 'x', 'url': 'y'}])  # missing several columns
        findings = validate_dataframe(df, 'stats_nflverse_year', '_sources_log')
        checks_run = {f['check'] for f in findings}
        self.assertIn('schema', checks_run)


if __name__ == '__main__':
    unittest.main()

"""Integration test — round-trips through a temp copy of a real workbook.

Mirrors the draft toolchain's own verify.py oracle pattern: write, reload, and assert the
written state matches what was intended, not just that no exception was raised.
"""
import tempfile
import unittest
from pathlib import Path

import openpyxl
import pandas as pd

from support_workbook_io import (
    append_rows, append_rows_if_changed, create_workbook, ensure_tabs_exist, latest_rows_by_key,
    next_log_id, read_tab, replace_snapshot, upsert_snapshot,
)


class WorkbookRoundtripTests(unittest.TestCase):
    def setUp(self):
        # ignore_cleanup_errors: on Windows, a just-written file can stay transiently locked
        # (antivirus/indexer scan) past the moment openpyxl's own handles are closed — harmless
        # for the test itself, since every assertion below runs before tearDown is reached.
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = Path(self.tmp_dir.name) / 'data_soft_intel.xlsx'
        create_workbook(self.path, '3_news_espn_global_y')

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_new_workbook_has_all_tabs_with_headers_only(self):
        for tab in ('injury_log', 'transactions_log', 'depth_charts_current', 'watchlist_notes'):
            df = read_tab(self.path, tab)
            self.assertEqual(len(df), 0)

    def test_append_only_grows_never_replaces(self):
        first = pd.DataFrame([{
            'log_id': 1, 'player_id': '111', 'player_name': 'Josh Allen', 'team': 'BUF',
            'report_date': '2026-09-01', 'status': 'QUESTIONABLE', 'injury_type': 'Shoulder',
            'expected_return': None, 'source': 'test', 'note': 'first pull',
        }])
        append_rows(self.path, '3_news_espn_global_y', 'injury_log', first)

        second = pd.DataFrame([{
            'log_id': 2, 'player_id': '111', 'player_name': 'Josh Allen', 'team': 'BUF',
            'report_date': '2026-09-08', 'status': 'ACTIVE', 'injury_type': None,
            'expected_return': None, 'source': 'test', 'note': 'second pull',
        }])
        appended_count = append_rows(self.path, '3_news_espn_global_y', 'injury_log', second)

        result = read_tab(self.path, 'injury_log')
        self.assertEqual(appended_count, 1)
        self.assertEqual(len(result), 2)  # both the stale and the fresh report survive
        self.assertListEqual(list(result['status']), ['QUESTIONABLE', 'ACTIVE'])

    def test_append_skips_rows_whose_primary_key_already_exists(self):
        row = pd.DataFrame([{
            'log_id': 1, 'player_id': '111', 'player_name': 'Josh Allen', 'team': 'BUF',
            'report_date': '2026-09-01', 'status': 'QUESTIONABLE', 'injury_type': 'Shoulder',
            'expected_return': None, 'source': 'test', 'note': 'first pull',
        }])
        append_rows(self.path, '3_news_espn_global_y', 'injury_log', row)
        appended_count = append_rows(self.path, '3_news_espn_global_y', 'injury_log', row)  # re-run, same log_id

        self.assertEqual(appended_count, 0)
        self.assertEqual(len(read_tab(self.path, 'injury_log')), 1)

    def test_snapshot_replaces_wholesale(self):
        first = pd.DataFrame([
            {'team': 'BUF', 'pos': 'QB', 'depth_rank': 1, 'player_id': '111',
             'player_name': 'Josh Allen', 'as_of_date': '2026-09-01', 'source': 'test'},
        ])
        replace_snapshot(self.path, '3_news_espn_global_y', 'depth_charts_current', first)

        second = pd.DataFrame([
            {'team': 'DET', 'pos': 'RB', 'depth_rank': 1, 'player_id': '222',
             'player_name': 'Jahmyr Gibbs', 'as_of_date': '2026-09-08', 'source': 'test'},
        ])
        replace_snapshot(self.path, '3_news_espn_global_y', 'depth_charts_current', second)

        result = read_tab(self.path, 'depth_charts_current')
        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0]['team'], 'DET')  # the stale BUF row is gone, not accumulated

    def test_next_log_id_continues_from_max(self):
        row = pd.DataFrame([{
            'log_id': 7, 'player_id': '111', 'player_name': 'Josh Allen', 'team': 'BUF',
            'report_date': '2026-09-01', 'status': 'OUT', 'injury_type': 'Shoulder',
            'expected_return': None, 'source': 'test', 'note': None,
        }])
        append_rows(self.path, '3_news_espn_global_y', 'injury_log', row)

        self.assertEqual(next_log_id(self.path, 'injury_log'), 8)

    def test_next_log_id_starts_at_one_when_empty(self):
        self.assertEqual(next_log_id(self.path, 'injury_log'), 1)

    def test_autofilter_is_set_on_a_fresh_tab(self):
        wb = openpyxl.load_workbook(self.path)
        self.assertEqual(wb['injury_log'].auto_filter.ref, 'A1:J1')  # header-only, 10 columns
        wb.close()

    def test_ensure_tabs_exist_adds_only_the_missing_tab(self):
        # Simulate a workbook created before its schema gained a new tab: drop 'team_stats',
        # then check ensure_tabs_exist restores it without touching the others' existing data.
        row = pd.DataFrame([{
            'log_id': 1, 'player_id': '111', 'player_name': 'Josh Allen', 'team': 'BUF',
            'report_date': '2026-09-01', 'status': 'OUT', 'injury_type': 'Shoulder',
            'expected_return': None, 'source': 'test', 'note': None,
        }])
        append_rows(self.path, '3_news_espn_global_y', 'injury_log', row)

        wb = openpyxl.load_workbook(self.path)
        del wb['transactions_log']
        wb.save(self.path)
        wb.close()

        added = ensure_tabs_exist(self.path, '3_news_espn_global_y')

        self.assertEqual(added, ['transactions_log'])
        self.assertEqual(len(read_tab(self.path, 'transactions_log')), 0)  # recreated, header only
        self.assertEqual(len(read_tab(self.path, 'injury_log')), 1)  # untouched, data survives

    def test_ensure_tabs_exist_is_a_no_op_when_nothing_is_missing(self):
        added = ensure_tabs_exist(self.path, '3_news_espn_global_y')
        self.assertEqual(added, [])

    def test_autofilter_range_grows_with_appended_rows(self):
        row = pd.DataFrame([{
            'log_id': 1, 'player_id': '111', 'player_name': 'Josh Allen', 'team': 'BUF',
            'report_date': '2026-09-01', 'status': 'OUT', 'injury_type': 'Shoulder',
            'expected_return': None, 'source': 'test', 'note': None,
        }])
        append_rows(self.path, '3_news_espn_global_y', 'injury_log', row)

        wb = openpyxl.load_workbook(self.path)
        self.assertEqual(wb['injury_log'].auto_filter.ref, 'A1:J2')  # header + 1 data row
        wb.close()


class LatestRowsByKeyTests(unittest.TestCase):
    def test_keeps_only_the_most_recent_row_per_key(self):
        df = pd.DataFrame([
            {'player_id': '1', 'status': 'QUESTIONABLE', 'report_date': '2026-09-01'},
            {'player_id': '1', 'status': 'OUT', 'report_date': '2026-09-05'},
            {'player_id': '2', 'status': 'ACTIVE', 'report_date': '2026-09-02'},
        ])
        result = latest_rows_by_key(df, ['player_id'], 'report_date')
        self.assertEqual(len(result), 2)
        self.assertEqual(result[result['player_id'] == '1'].iloc[0]['status'], 'OUT')

    def test_empty_input_returns_empty(self):
        result = latest_rows_by_key(pd.DataFrame(), ['player_id'], 'report_date')
        self.assertEqual(len(result), 0)


class UpsertSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = Path(self.tmp_dir.name) / 'data_soft_intel.xlsx'
        create_workbook(self.path, '3_news_espn_global_y')

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_merges_by_key_without_wiping_other_writers_rows(self):
        first_writer = pd.DataFrame([
            {'team': 'BUF', 'pos': 'QB', 'depth_rank': 1, 'player_id': '1', 'player_name': 'A', 'as_of_date': 'x', 'source': 'writer1'},
        ])
        upsert_snapshot(self.path, '3_news_espn_global_y', 'depth_charts_current', first_writer, key_cols=['team', 'pos', 'depth_rank'])

        second_writer = pd.DataFrame([
            {'team': 'DET', 'pos': 'RB', 'depth_rank': 1, 'player_id': '2', 'player_name': 'B', 'as_of_date': 'x', 'source': 'writer2'},
        ])
        upsert_snapshot(self.path, '3_news_espn_global_y', 'depth_charts_current', second_writer, key_cols=['team', 'pos', 'depth_rank'])

        result = read_tab(self.path, 'depth_charts_current')
        self.assertEqual(len(result), 2)  # writer2's call did not wipe writer1's row
        self.assertSetEqual(set(result['team']), {'BUF', 'DET'})

    def test_same_key_replaces_rather_than_duplicates(self):
        row = pd.DataFrame([
            {'team': 'BUF', 'pos': 'QB', 'depth_rank': 1, 'player_id': '1', 'player_name': 'A', 'as_of_date': 'x', 'source': 'writer1'},
        ])
        upsert_snapshot(self.path, '3_news_espn_global_y', 'depth_charts_current', row, key_cols=['team', 'pos', 'depth_rank'])

        updated = pd.DataFrame([
            {'team': 'BUF', 'pos': 'QB', 'depth_rank': 1, 'player_id': '999', 'player_name': 'Someone Else', 'as_of_date': 'y', 'source': 'writer1'},
        ])
        upsert_snapshot(self.path, '3_news_espn_global_y', 'depth_charts_current', updated, key_cols=['team', 'pos', 'depth_rank'])

        result = read_tab(self.path, 'depth_charts_current')
        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0]['player_id'], '999')


class AppendRowsIfChangedTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = Path(self.tmp_dir.name) / 'data_soft_intel.xlsx'
        create_workbook(self.path, '3_news_espn_global_y')

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _injury_row(self, log_id, player_id, status, report_date):
        return pd.DataFrame([{
            'log_id': log_id, 'player_id': player_id, 'player_name': 'Josh Allen', 'team': 'BUF',
            'report_date': report_date, 'status': status, 'injury_type': 'Shoulder',
            'expected_return': None, 'source': 'test', 'note': 'n/a',
        }])

    def test_first_entry_for_a_key_is_always_appended(self):
        written = append_rows_if_changed(
            self.path, '3_news_espn_global_y', 'injury_log', self._injury_row(1, '111', 'OUT', '2026-09-01'),
            key_cols=['player_id'], compare_cols=['status', 'injury_type'], order_col='report_date',
        )
        self.assertEqual(written, 1)

    def test_unchanged_reconfirmation_is_skipped(self):
        append_rows_if_changed(
            self.path, '3_news_espn_global_y', 'injury_log', self._injury_row(1, '111', 'OUT', '2026-09-01'),
            key_cols=['player_id'], compare_cols=['status', 'injury_type'], order_col='report_date',
        )
        written = append_rows_if_changed(
            self.path, '3_news_espn_global_y', 'injury_log', self._injury_row(2, '111', 'OUT', '2026-09-05'),
            key_cols=['player_id'], compare_cols=['status', 'injury_type'], order_col='report_date',
        )
        self.assertEqual(written, 0)
        self.assertEqual(len(read_tab(self.path, 'injury_log')), 1)

    def test_genuine_status_change_is_appended(self):
        append_rows_if_changed(
            self.path, '3_news_espn_global_y', 'injury_log', self._injury_row(1, '111', 'QUESTIONABLE', '2026-09-01'),
            key_cols=['player_id'], compare_cols=['status', 'injury_type'], order_col='report_date',
        )
        written = append_rows_if_changed(
            self.path, '3_news_espn_global_y', 'injury_log', self._injury_row(2, '111', 'OUT', '2026-09-05'),
            key_cols=['player_id'], compare_cols=['status', 'injury_type'], order_col='report_date',
        )
        self.assertEqual(written, 1)
        self.assertEqual(len(read_tab(self.path, 'injury_log')), 2)


if __name__ == '__main__':
    unittest.main()

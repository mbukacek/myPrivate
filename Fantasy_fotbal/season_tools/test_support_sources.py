"""Tests for the pure/local parts of support_sources.py — load_env_file and read_manual_import.
Everything else in that module makes a real network call and is exercised by hand against the
live sources instead (see the project's own run logs), not here.
"""
import os
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from support_sources import load_env_file, read_manual_import


class LoadEnvFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.env_path = Path(self.tmp_dir.name) / '.env'
        self._saved_test_key = os.environ.pop('SEASON_TOOLS_TEST_KEY', None)

    def tearDown(self):
        os.environ.pop('SEASON_TOOLS_TEST_KEY', None)
        if self._saved_test_key is not None:
            os.environ['SEASON_TOOLS_TEST_KEY'] = self._saved_test_key
        self.tmp_dir.cleanup()

    def test_loads_key_value_pairs_and_skips_comments_and_blanks(self):
        self.env_path.write_text('# comment\nSEASON_TOOLS_TEST_KEY=hello\n\nOTHER=1\n', encoding='utf-8')
        load_env_file(self.env_path)
        self.assertEqual(os.environ.get('SEASON_TOOLS_TEST_KEY'), 'hello')

    def test_does_not_override_a_real_env_var_already_set(self):
        os.environ['SEASON_TOOLS_TEST_KEY'] = 'real_value'
        self.env_path.write_text('SEASON_TOOLS_TEST_KEY=from_file\n', encoding='utf-8')
        load_env_file(self.env_path)
        self.assertEqual(os.environ.get('SEASON_TOOLS_TEST_KEY'), 'real_value')

    def test_missing_file_is_a_silent_no_op(self):
        missing_path = Path(self.tmp_dir.name) / 'does_not_exist.env'
        load_env_file(missing_path)  # must not raise


class ReadManualImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_renames_columns_per_map_csv(self):
        csv_path = Path(self.tmp_dir.name) / 'export.csv'
        pd.DataFrame([
            {'Player': 'Josh Allen', 'Team': 'BUF', 'FPTS': 369.2},
            {'Player': 'Jahmyr Gibbs', 'Team': 'DET', 'FPTS': 305.1},
        ]).to_csv(csv_path, index=False)

        column_map = {'Player': 'player', 'Team': 'team', 'FPTS': 'proj_fantasy_pts_published'}
        result = read_manual_import(csv_path, column_map)

        self.assertListEqual(list(result.columns), ['player', 'team', 'proj_fantasy_pts_published'])
        self.assertEqual(result.iloc[0]['player'], 'Josh Allen')

    def test_renames_columns_per_map_xlsx(self):
        xlsx_path = Path(self.tmp_dir.name) / 'export.xlsx'
        pd.DataFrame([{'Player': 'Josh Allen', 'Team': 'BUF'}]).to_excel(xlsx_path, index=False)

        result = read_manual_import(xlsx_path, {'Player': 'player', 'Team': 'team'})

        self.assertListEqual(list(result.columns), ['player', 'team'])


if __name__ == '__main__':
    unittest.main()

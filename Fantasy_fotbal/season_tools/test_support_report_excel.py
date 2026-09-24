"""Tests for support_report_excel.py — layout rules for wide report tables (written to a temp file)."""
import tempfile
import unittest
from pathlib import Path

import openpyxl
import pandas as pd

from support_report_excel import get_anchor_columns, is_narrow_column, prepare_wide_layout, save_report_workbook, write_report_sheet


def _wide_players() -> pd.DataFrame:
    row = {'team': 'CzechMate', 'week': 1, 'slot': 'WR', 'player_id': '4426515', 'player_name': 'Puka Nacua', 'pos': 'WR',
           'nfl_team': 'LAR', 'actual_pts': 7.4, 'exp_espn_pts': 14.15, 'delta_vs_espn_exp': -6.75, 'is_starter': True,
           'injury_status': 'ACTIVE', 'estimate_source': 'lineup', 'auto_summary': '7,4 b. (odhad 14,2, -6,8). ' * 3}
    return pd.DataFrame([row, {**row, 'player_name': 'Josh Allen', 'pos': 'QB', 'nfl_team': 'BUF', 'actual_pts': 42.5}])


class WideLayoutTests(unittest.TestCase):
    def test_wide_player_table_anchors_only_name_position_and_nfl_team(self):
        ordered, freeze, narrow = prepare_wide_layout(_wide_players(), freeze='H2')

        self.assertListEqual(list(ordered.columns[:3]), ['player_name', 'pos', 'nfl_team'])
        self.assertEqual(freeze, 'D2')
        for column in ('actual_pts', 'week', 'is_starter', 'slot', 'injury_status'):
            self.assertIn(column, narrow)
        self.assertNotIn('player_name', narrow)
        self.assertNotIn('auto_summary', narrow)

    def test_team_level_table_anchors_the_team(self):
        teams = pd.DataFrame([{f'col{i}': i for i in range(12)} | {'team': 'CzechMate'}])
        self.assertEqual(get_anchor_columns(teams), ['team'])
        _, freeze, _ = prepare_wide_layout(teams, freeze='A2')
        self.assertEqual(freeze, 'B2')

    def test_narrow_tables_are_left_alone(self):
        small = pd.DataFrame([{'item': 'Tým', 'value': 'CzechMate'}])
        ordered, freeze, narrow = prepare_wide_layout(small, freeze='A2')
        self.assertListEqual(list(ordered.columns), ['item', 'value'])
        self.assertEqual(freeze, 'A2')
        self.assertEqual(narrow, set())

    def test_long_text_is_not_narrow(self):
        self.assertFalse(is_narrow_column(pd.Series(['claim do st 16. 9. 09:00 (na waiveru)']), 'decision_deadline'))
        self.assertTrue(is_narrow_column(pd.Series(['FREEAGENT', 'WAIVERS']), 'espn_status'))


class WriteReportSheetTests(unittest.TestCase):
    def test_rotated_bottom_left_headers_and_freeze_in_the_written_file(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path = Path(tmp) / 'report.xlsx'
            wb = openpyxl.Workbook()
            wb.remove(wb.active)
            write_report_sheet(wb, 'Players', _wide_players(), freeze='H2', delta_columns=('delta_vs_espn_exp',))
            wb.save(path)
            wb.close()

            sheet = openpyxl.load_workbook(path)['Players']
            headers = {cell.value: cell for cell in sheet[1]}
            self.assertEqual(sheet['A1'].value, 'player_name')
            self.assertEqual(sheet.freeze_panes, 'D2')
            actual = headers['actual_pts'].alignment
            self.assertEqual((actual.text_rotation, actual.horizontal, actual.vertical), (90, 'left', 'bottom'))
            self.assertEqual(headers['player_name'].alignment.text_rotation, 0)
            self.assertEqual(headers['auto_summary'].alignment.text_rotation, 0)
            self.assertGreater(sheet.row_dimensions[1].height, 60)


class SaveReportWorkbookTests(unittest.TestCase):
    def test_a_locked_report_is_saved_next_to_the_original(self):
        class LockedWorkbook:
            def __init__(self):
                self.saved, self.closed = [], False

            def save(self, path):
                if Path(path).name == 'week_review_w_01.xlsx':
                    raise PermissionError(13, 'Permission denied')
                self.saved.append(Path(path))

            def close(self):
                self.closed = True

        wb = LockedWorkbook()
        written = save_report_workbook(wb, Path('C:/reports/week_review_w_01.xlsx'))

        self.assertTrue(written.name.startswith('week_review_w_01_'))
        self.assertEqual(written.suffix, '.xlsx')
        self.assertEqual(wb.saved, [written])
        self.assertTrue(wb.closed)


if __name__ == '__main__':
    unittest.main()

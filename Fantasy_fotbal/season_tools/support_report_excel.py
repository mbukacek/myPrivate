"""Shared helpers for the analytic Excel reports (run_analyze_week_review.py,
run_analyze_free_agents.py): tolerant reading of tabs that may not exist yet, and one consistent
sheet style (dark header, frozen panes, number formats, green/red deltas, wide wrapped text).

Wide tables (more than get_wide_table_threshold() columns — requested 2026-09-15):
  - numeric and otherwise narrow columns get their header label rotated 90°, aligned bottom-left,
    so the column itself can be as narrow as its values;
  - only the identity columns stay frozen on the left: player name, position, NFL team (a
    team-level table freezes just the team) — they're moved to the front for that.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import openpyxl
import pandas as pd
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Color, Font, PatternFill
from openpyxl.utils import get_column_letter

from support_workbook_io import apply_autofilter, ensure_tabs_exist, read_tab


def get_wide_text_columns() -> tuple:
    return ('auto_summary', 'claude_note', 'rule', 'verdict', 'history', 'value', 'role_note', 'focus_note')


def get_wide_table_threshold() -> int:
    return 10


def get_narrow_text_length() -> int:
    """A text column whose longest value is at most this long counts as narrow (rotated header)."""
    return 12


def save_report_workbook(wb, path: Path) -> Path:
    """Save the report; if the file is open in Excel (Windows locks it — happened on both
    2026-09-14 and 2026-09-15, each time after the whole report had been computed), save it next to
    the original as <name>_<timestamp>.xlsx instead of failing, and say so. Returns the path written."""
    path = Path(path)
    try:
        wb.save(path)
        return path
    except PermissionError:
        fallback = path.with_name(f'{path.stem}_{datetime.now():%Y%m%d_%H%M%S}{path.suffix}')
        wb.save(fallback)
        print(f'[warning] {path.name} is open in another program — saved as {fallback.name} instead; close it and re-run to replace the original')
        return fallback
    finally:
        wb.close()


def read_optional_tab(path: Path, workbook: str, tab: str) -> pd.DataFrame:
    """A tab that may legitimately not exist yet (e.g. no lineup log for a week) -> empty frame."""
    if not Path(path).exists():
        return pd.DataFrame()
    ensure_tabs_exist(path, workbook)
    return read_tab(path, tab)


def week_rows(df: pd.DataFrame, week: int) -> pd.DataFrame:
    if len(df) == 0 or 'week' not in df.columns:
        return df
    return df[pd.to_numeric(df['week'], errors='coerce') == week].copy()


def get_anchor_columns(df: pd.DataFrame) -> list:
    """The identity columns a wide table keeps frozen on the left: player name, position and NFL
    team (whichever the table has); a team-level table anchors its team name instead."""
    if 'player_name' in df.columns:
        return [column for column in ('player_name', 'pos', 'nfl_team') if column in df.columns]
    if 'team' in df.columns:
        return ['team']
    return [df.columns[0]] if len(df.columns) else []


def _display_length(value) -> int:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return 0
    if isinstance(value, float):
        return len(f'{value:.1f}')
    return len(str(value))


def is_narrow_column(series: pd.Series, column: str) -> bool:
    """Numbers, booleans, and short text (codes, positions, dates, statuses) are narrow."""
    if column in get_wide_text_columns() or column == 'player_name':
        return False
    values = series.dropna()
    if len(values) == 0 or pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series):
        return True
    if all(isinstance(value, (int, float, bool)) for value in values):
        return True
    return max(_display_length(value) for value in values) <= get_narrow_text_length()


def prepare_wide_layout(df: pd.DataFrame, freeze: str) -> tuple:
    """(reordered df, freeze cell, narrow column names). Tables up to the threshold come back
    untouched with the caller's own freeze cell and no rotated headers."""
    if len(df.columns) <= get_wide_table_threshold():
        return df, freeze, set()
    anchors = get_anchor_columns(df)
    ordered = df[anchors + [column for column in df.columns if column not in anchors]]
    narrow = {column for column in ordered.columns if is_narrow_column(ordered[column], column)}
    return ordered, f'{get_column_letter(len(anchors) + 1)}2', narrow


def write_report_sheet(wb: openpyxl.Workbook, name: str, df: pd.DataFrame, freeze: str, delta_columns: tuple = ()) -> None:
    df, freeze, narrow_columns = prepare_wide_layout(df, freeze)
    sheet = wb.create_sheet(name)
    sheet.append(list(df.columns))
    for record in df.to_dict('records'):
        values = []
        for column in df.columns:
            value = record[column]
            if isinstance(value, float) and pd.isna(value):
                value = None
            elif hasattr(value, 'item') and type(value).__module__ == 'numpy':
                value = value.item()
            values.append(value)
        sheet.append(values)

    header_fill = PatternFill('solid', fgColor='1F3864')
    rotated_label_length = 0
    for index, column in enumerate(df.columns, start=1):
        letter = get_column_letter(index)
        header = sheet[f'{letter}1']
        header.font = Font(bold=True, color='FFFFFF')
        header.fill = header_fill
        content_length = max((_display_length(value) for value in df[column]), default=0)
        if column in narrow_columns:
            header.alignment = Alignment(text_rotation=90, horizontal='left', vertical='bottom')
            rotated_label_length = max(rotated_label_length, len(str(column)))
            sheet.column_dimensions[letter].width = max(5, min(14, content_length + 2))
        elif column in get_wide_text_columns():
            header.alignment = Alignment(wrap_text=True, horizontal='left', vertical='bottom')
            sheet.column_dimensions[letter].width = 90
            for cell in sheet[letter][1:]:
                cell.alignment = Alignment(wrap_text=True, vertical='top')
        else:
            header.alignment = Alignment(wrap_text=True, horizontal='left', vertical='bottom')
            label_length = 0 if narrow_columns else len(str(column))
            sheet.column_dimensions[letter].width = max(9, min(30, max(content_length, label_length) + 2))
        for cell in sheet[letter][1:]:
            if isinstance(cell.value, float):
                cell.number_format = '0%' if str(column).endswith(('_pct', '_share')) else '0.0'
        if column in delta_columns and len(df) > 0:
            cell_range = f'{letter}2:{letter}{len(df) + 1}'
            sheet.conditional_formatting.add(cell_range, CellIsRule(operator='greaterThan', formula=['0'], fill=PatternFill('solid', fgColor='C6EFCE')))
            sheet.conditional_formatting.add(cell_range, CellIsRule(operator='lessThan', formula=['0'], fill=PatternFill('solid', fgColor='FFC7CE')))
    if rotated_label_length:
        # Rotated labels need the header row to be as tall as the longest one (~6.5 pt per character).
        sheet.row_dimensions[1].height = min(230, 6.5 * rotated_label_length + 12)
    sheet.freeze_panes = freeze
    apply_autofilter(sheet)


# ---- "card" style (2026-10-06, taken over from the user's hand-edited A_player_card_05; standard for further
# ---- analytic reports): no dark header fill, bold headers rotated 90° bottom-left, row 1 as tall as the longest
# ---- label, narrow numeric columns, integer columns shown as integers (one decimal on the projection row),
# ---- % columns as 0%, other numbers 0.0, team columns' headers and key player columns' cells tinted with
# ---- THEME colours, autofilter, freeze under the header + right of the first column, zoom 115 %.

def get_card_theme_fills() -> dict:
    """Name -> (theme colour index, tint), or an 'RRGGBB' string for a plain colour: 'team' = dk2 lighter 80 % (team
    column headers), 'share' = accent6 lighter 80 %, 'catch' = accent6 lighter 40 % (rates), 'key' = accent2 lighter
    60 % (highlighted player columns' cells), 'ratio' = plain green 92D050 (player-vs-team/opponent ratio cells)."""
    return {'team': (3, 0.7999816888943144), 'share': (9, 0.7999816888943144), 'catch': (9, 0.3999755851924192),
            'key': (5, 0.5999938962981048), 'ratio': '92D050'}


def _card_fill(name: str | None):
    if name is None:
        return None
    spec = get_card_theme_fills()[name]
    if isinstance(spec, str):
        return PatternFill('solid', fgColor=spec)
    theme, tint = spec
    return PatternFill('solid', fgColor=Color(theme=theme, tint=tint))


def _card_value(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if hasattr(value, 'item') and type(value).__module__ == 'numpy':
        return value.item()
    return value


def write_card_sheet(wb: openpyxl.Workbook, name: str, df: pd.DataFrame, styles: dict, rotate_headers: bool = True) -> None:
    """styles: column -> {'kind': int|dec|ratio|pct|text, 'header_fill': name|None, 'data_fill': name|None, 'width': float|None,
    'rotate_header': bool (default True)}; 'ratio' = 0.00, 'dec' = 0.0.
    A row whose 'state' is 'projection' keeps fractions in its int columns (shown with one decimal)."""
    sheet = wb.create_sheet(name)
    columns = list(df.columns)
    sheet.append(columns)
    for record in df.to_dict('records'):
        projected = record.get('state') == 'projection'
        values = []
        for column in columns:
            value = _card_value(record[column])
            if value is not None and styles.get(column, {}).get('kind') == 'int' and not projected:
                value = int(round(value))
            values.append(value)
        sheet.append(values)

    longest_label = 0
    for index, column in enumerate(columns, start=1):
        style = styles.get(column, {'kind': 'text'})
        letter = get_column_letter(index)
        header = sheet[f'{letter}1']
        header.font = Font(bold=True)
        header.fill = _card_fill(style.get('header_fill')) or PatternFill()
        rotated = rotate_headers and style.get('rotate_header', True)
        if rotated:
            header.alignment = Alignment(text_rotation=90, horizontal='left', vertical='bottom')
            longest_label = max(longest_label, len(str(column)))
        else:
            header.alignment = Alignment(horizontal='left', vertical='bottom', wrap_text=True)
        content_length = max((len(str(_card_value(value))) for value in df[column] if _card_value(value) is not None), default=0)
        if style.get('width'):
            width = style['width']
        elif style['kind'] == 'text':
            width = max(5.7, content_length + 1.5, 0 if rotated else len(str(column)) + 2)
        else:
            width = 6.5
        sheet.column_dimensions[letter].width = width
        data_fill = _card_fill(style.get('data_fill'))
        for row_number in range(2, len(df) + 2):
            cell = sheet[f'{letter}{row_number}']
            projected = df.iloc[row_number - 2].get('state') == 'projection'
            if style['kind'] == 'int':
                cell.number_format = '0.0' if projected else '0'
            elif style['kind'] == 'dec':
                cell.number_format = '0.0'
            elif style['kind'] == 'ratio':
                cell.number_format = '0.00'
            elif style['kind'] == 'pct':
                cell.number_format = '0%'
            if data_fill is not None:
                cell.fill = data_fill
    if rotate_headers and longest_label:
        sheet.row_dimensions[1].height = min(230, 6.5 * longest_label + 12)
    sheet.freeze_panes = 'B2'
    sheet.auto_filter.ref = sheet.dimensions
    sheet.sheet_view.zoomScale = 115




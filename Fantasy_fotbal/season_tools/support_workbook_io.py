"""Read/write helpers for the six core workbooks.

Three write patterns, matching support_schema.get_workbook_schema()[tab]['write_mode']:
- append: new rows are added after the existing ones; existing rows are never touched or
  removed. Rows whose primary_key already exists are skipped (idempotent re-runs). Used for
  genuine event logs (injury_log, transactions_log) and one-time historical loads.
- snapshot: the tab's contents represent CURRENT STATE ONLY — no history kept. Two writers:
  - replace_snapshot: wholesale replace, for a tab with exactly one writer/source
    (current_rosters, league_scoring_rules, a single season's player_stats_weekly).
  - upsert_snapshot: merge-by-key replace, for a tab written piecemeal by more than one script
    (ctp_our_league: offense/D-ST from run_update_ctp.py, K from run_build_kicker_model.py —
    a plain replace_snapshot from either alone would wipe the other's rows).
- append_rows_if_changed: the "changelog" pattern for data that changes over time but shouldn't
  accumulate duplicate-content rows on every refresh (projections_long, league_scoring_rules_log,
  injury_log) — only appends a row when it actually differs from that key's most recent entry.
Everything writes through openpyxl only (the project's allowed Excel library) and always writes
plain values, never formulas — these are a database, not the formula-driven draft dashboard built
by fantasy_2026_v2.1_sources/build.py.
"""
from __future__ import annotations

import math
import warnings
from pathlib import Path

import openpyxl
import pandas as pd
from openpyxl.utils import get_column_letter

from support_schema import get_workbook_schema


def _cell_value(value):
    """numpy scalars (numpy.bool_, numpy.int64, ... — what DataFrame.iterrows hands back for a
    typed column) -> the plain Python value openpyxl knows how to write."""
    return value.item() if hasattr(value, 'item') and type(value).__module__ == 'numpy' else value


def workbook_path(base_dir: Path, workbook: str) -> Path:
    return Path(base_dir) / f'{workbook}.xlsx'


def apply_autofilter(sheet) -> None:
    """Plain Excel Data->Filter (dropdown arrows on the header row) over the sheet's current
    header + data extent — nothing fancier (no Excel Table/ListObject). Called after every write
    so the filter range keeps up as rows are added, since Excel doesn't grow it on its own.
    """
    last_column_letter = get_column_letter(sheet.max_column)
    last_row = max(sheet.max_row, 1)
    sheet.auto_filter.ref = f'A1:{last_column_letter}{last_row}'


def _align_header(sheet, columns: list) -> bool:
    """Make the sheet's header row exactly `columns`, re-laying any existing data rows out by
    their OLD header names (a column the file never had comes back empty). Returns True if the
    header had to change.

    Every writer below lays rows out in the CURRENT schema order, so a file created before its
    schema gained a column would otherwise get new-order values under its old header — the real
    2026-09-14 bug: 4_scoring_calc_league_w_01.xlsx predated 'week_return_pts', so its 'week_ctp'
    header sat above the return points (see test_workbook_io_roundtrip.OutdatedHeaderTests).
    """
    header = [cell.value for cell in sheet[1]] if sheet.max_row >= 1 else []
    while header and header[-1] is None:
        header.pop()
    if header == list(columns):
        return False
    data_rows = list(sheet.iter_rows(min_row=2, values_only=True))
    sheet.delete_rows(1, sheet.max_row)
    sheet.append(list(columns))
    for values in data_rows:
        by_name = {name: value for name, value in zip(header, values) if name is not None}
        sheet.append([by_name.get(col) for col in columns])
    return True


def create_workbook(path: Path, workbook: str) -> None:
    """Create a new workbook file with one sheet per tab, header row only. Overwrites if present."""
    schema = get_workbook_schema(workbook)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for tab_name, tab_schema in schema.items():
        sheet = wb.create_sheet(tab_name)
        sheet.append(tab_schema['columns'])
        apply_autofilter(sheet)
    wb.save(path)
    wb.close()


def ensure_tabs_exist(path: Path, workbook: str) -> list:
    """Add any tab from get_workbook_schema(workbook) that's missing from the file at `path`
    (header row + autofilter, same as create_workbook), leaving existing tabs and their data
    untouched. For when a schema gained a new tab after a workbook was already created — e.g.
    data_hard_stats_2024.xlsx existed before kicker_stats_season was added to the schema; without
    this, append_rows would KeyError on a sheet that was never there to begin with. Returns the
    names of any tabs that were actually added (empty list if the file already had them all).
    Existing tabs whose header drifted from the schema (a column added since the file was
    created) are realigned too — see _align_header — but aren't counted as 'added'.
    """
    schema = get_workbook_schema(workbook)
    with open(path, 'rb') as file_handle:
        wb = openpyxl.load_workbook(file_handle)
    added = []
    realigned = False
    for tab_name, tab_schema in schema.items():
        if tab_name not in wb.sheetnames:
            sheet = wb.create_sheet(tab_name)
            sheet.append(tab_schema['columns'])
            apply_autofilter(sheet)
            added.append(tab_name)
        elif _align_header(wb[tab_name], tab_schema['columns']):
            apply_autofilter(wb[tab_name])
            realigned = True
    if added or realigned:
        wb.save(path)
    wb.close()
    return added


def read_tab(path: Path, tab: str) -> pd.DataFrame:
    # Not read_only=True: these six workbooks are a database (small tabs), not the 26k-formula
    # draft dashboard — a plain load fully reads into memory. Opening through our own `with` (as
    # opposed to passing the path straight to openpyxl) guarantees the raw file handle closes
    # here even though openpyxl itself can keep an internal reference alive past workbook.close()
    # on Windows (a known cosmetic quirk — shows up as a ResourceWarning, not a correctness bug).
    with open(path, 'rb') as file_handle:
        workbook = openpyxl.load_workbook(file_handle)
        sheet = workbook[tab]
        rows = list(sheet.iter_rows(values_only=True))
        workbook.close()

    if len(rows) == 0:
        return pd.DataFrame()
    header, data_rows = rows[0], rows[1:]
    return pd.DataFrame(data_rows, columns=header)


def append_rows(path: Path, workbook: str, tab: str, new_rows: pd.DataFrame) -> int:
    """Append new_rows to tab, skipping rows whose primary_key already exists there.

    Returns the number of rows actually appended.
    """
    tab_schema = get_workbook_schema(workbook)[tab]
    columns = tab_schema['columns']
    primary_key = tab_schema['primary_key']

    ordered = new_rows.reindex(columns=columns).reset_index(drop=True)
    existing = read_tab(path, tab)

    if len(existing) > 0:
        existing_keys = set(zip(*[existing[key_col] for key_col in primary_key]))
        keep_mask = []
        for _, row in ordered.iterrows():
            row_key = tuple(row[key_col] for key_col in primary_key)
            keep_mask.append(row_key not in existing_keys)
        ordered = ordered[keep_mask]

    if len(ordered) == 0:
        return 0

    with open(path, 'rb') as file_handle:
        wb = openpyxl.load_workbook(file_handle)
    sheet = wb[tab]
    _align_header(sheet, columns)
    for _, row in ordered.iterrows():
        sheet.append([_cell_value(row[col]) for col in columns])
    apply_autofilter(sheet)
    wb.save(path)
    wb.close()
    return len(ordered)


def replace_snapshot(path: Path, workbook: str, tab: str, rows: pd.DataFrame) -> int:
    """Replace tab's contents wholesale with rows. Returns the number of rows written."""
    tab_schema = get_workbook_schema(workbook)[tab]
    columns = tab_schema['columns']
    ordered = rows.reindex(columns=columns).reset_index(drop=True)

    with open(path, 'rb') as file_handle:
        wb = openpyxl.load_workbook(file_handle)
    sheet = wb[tab]
    if sheet.max_row > 1:
        sheet.delete_rows(2, sheet.max_row - 1)
    _align_header(sheet, columns)
    for _, row in ordered.iterrows():
        sheet.append([_cell_value(row[col]) for col in columns])
    apply_autofilter(sheet)
    wb.save(path)
    wb.close()
    return len(ordered)


def latest_rows_by_key(df: pd.DataFrame, key_cols: list, order_col: str) -> pd.DataFrame:
    """One row per key_cols combination — the most recent order_col row for that key. General
    form of "what do we currently believe about X" over an append-mode/history table; also the
    building block for reconstructing a past snapshot (filter df to order_col <= some date, or
    to a specific vintage column value, before calling this).
    """
    if len(df) == 0:
        return df
    sorted_df = df.sort_values(order_col)
    return sorted_df.drop_duplicates(subset=key_cols, keep='last')


def upsert_snapshot(path: Path, workbook: str, tab: str, new_rows: pd.DataFrame, key_cols: list) -> int:
    """Merge new_rows into tab's existing snapshot: rows whose key_cols match an incoming row are
    replaced by the new values; existing rows whose key isn't in new_rows are left untouched;
    keys not seen before are added. Use instead of replace_snapshot whenever a tab is written by
    more than one script/source (e.g. ctp_our_league). Returns len(new_rows) written.
    """
    tab_schema = get_workbook_schema(workbook)[tab]
    columns = tab_schema['columns']
    new_ordered = new_rows.reindex(columns=columns).reset_index(drop=True)

    existing = read_tab(path, tab)
    if len(existing) > 0 and len(new_ordered) > 0:
        new_keys = set(zip(*[new_ordered[key_col] for key_col in key_cols]))
        keep_existing_mask = [
            tuple(row[key_col] for key_col in key_cols) not in new_keys
            for _, row in existing.iterrows()
        ]
        # A column that's entirely None/NaN on one side (e.g. D/ST rows' offense-only proj_
        # metrics) makes pandas warn about future dtype-inference changes on concat — cosmetic
        # only, since read_tab/append_rows/replace_snapshot all write per-cell Python values
        # through openpyxl regardless of the DataFrame's own column dtype metadata.
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', FutureWarning)
            merged = pd.concat([existing[keep_existing_mask], new_ordered], ignore_index=True)
    elif len(existing) > 0:
        merged = existing
    else:
        merged = new_ordered

    return replace_snapshot(path, workbook, tab, merged)


def is_missing_value(value) -> bool:
    """True for None or NaN — the two representations of "no value" pandas hands back
    interchangeably (a column that mixes None with real floats gets silently upcast to float64,
    turning every None into NaN — confirmed 2026-09-09 as a real bug source: support_offense_model.py
    and support_week_ctp_model.py both used to test `value or 0.0`, which works for None but NOT
    for NaN (NaN is truthy in Python), so a stat genuinely absent for ~45% of offense players
    (any WR/TE with no rushing line, etc.) was silently poisoning their whole score to NaN instead
    of contributing zero). Shared here rather than reimplemented per caller so this can't drift.
    """
    return value is None or (isinstance(value, float) and math.isnan(value))


def _value_changed(old_value, new_value) -> bool:
    """True if old_value and new_value differ — numeric comparison tolerant of float noise and
    of NaN/None both meaning "no value" (not a change from one another).
    """
    old_is_missing = is_missing_value(old_value)
    new_is_missing = is_missing_value(new_value)
    if old_is_missing and new_is_missing:
        return False
    if old_is_missing != new_is_missing:
        return True
    if isinstance(old_value, (int, float)) and isinstance(new_value, (int, float)):
        return not math.isclose(float(old_value), float(new_value), rel_tol=1e-6, abs_tol=1e-6)
    return old_value != new_value


def append_rows_if_changed(path: Path, workbook: str, tab: str, new_rows: pd.DataFrame, key_cols: list, compare_cols: list, order_col: str) -> int:
    """Like append_rows, but a row is only appended when the tab's most recent existing entry for
    that key doesn't already match it on compare_cols — an unchanged re-confirmation is silently
    skipped, not logged (a key with no prior entry at all is always appended; nothing to compare
    against). This is the "changelog" half of the current-snapshot + changelog pattern.
    """
    existing = read_tab(path, tab)
    if len(existing) == 0:
        return append_rows(path, workbook, tab, new_rows)

    latest_existing = latest_rows_by_key(existing, key_cols, order_col).set_index(key_cols)
    keep_mask = []
    for _, row in new_rows.iterrows():
        key = tuple(row[key_col] for key_col in key_cols)
        lookup_key = key[0] if len(key_cols) == 1 else key
        if lookup_key not in latest_existing.index:
            keep_mask.append(True)
            continue
        prior = latest_existing.loc[lookup_key]
        keep_mask.append(any(_value_changed(prior[col], row[col]) for col in compare_cols))
    filtered = new_rows[keep_mask]
    return append_rows(path, workbook, tab, filtered)


def write_current_and_changelog(path: Path, workbook: str, current_tab: str, log_tab: str, rows: pd.DataFrame, key_cols: list, compare_cols: list, order_col: str = 'pulled_at') -> tuple:
    """The current-snapshot + changelog pattern in one call, for a tab pair with ONE writer:
    current_tab is replaced wholesale by rows, and log_tab gets (rows + log_id) for exactly the
    keys whose compare_cols moved since that key's latest log entry. Creates the workbook (or any
    missing tab) first. Returns (rows written to current_tab, rows appended to log_tab).
    """
    if not Path(path).exists():
        create_workbook(path, workbook)
    else:
        ensure_tabs_exist(path, workbook)
    written = replace_snapshot(path, workbook, current_tab, rows)
    log_rows = rows.reset_index(drop=True).copy()
    start_id = next_log_id(path, log_tab)
    log_rows.insert(0, 'log_id', range(start_id, start_id + len(log_rows)))
    logged = append_rows_if_changed(path, workbook, log_tab, log_rows, key_cols=key_cols, compare_cols=compare_cols, order_col=order_col)
    return written, logged


def next_log_id(path: Path, tab: str) -> int:
    """Next integer log_id for an append-only log tab (max existing + 1, or 1 if empty)."""
    existing = read_tab(path, tab)
    if len(existing) == 0 or 'log_id' not in existing.columns:
        return 1
    ids = pd.to_numeric(existing['log_id'], errors='coerce').dropna()
    if len(ids) == 0:
        return 1
    return int(ids.max()) + 1

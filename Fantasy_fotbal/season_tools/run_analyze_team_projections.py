"""One-off analysis (not part of the recurring ETL): cross-check season-long projected points
per player, several sources side by side, one sheet per fantasy team, plus a league Summary.

Terminology (as agreed 2026-09-08, refined 2026-09-09): "general" for a fantasy POINT TOTAL under
some GENERIC/default scoring ruleset — most likely NOT what this league's own rules would
produce; "our"/"league" for the one source genuinely scored under this league's real rules;
"global" is reserved for raw facts true regardless of any scoring convention (raw stat counts,
injury status — see 2_proj_all_global_y.xlsx, not read directly by this report any more).

Sources:
  1) general_score_engine_json  - 4_scoring_external_general_y.xlsx/external_general_current, the
                                   engine_json source: a FIXED historical snapshot
                                   (source_data_as_of=2026-08-30), never refreshed.
  2) general_score_espn_live    - same tab, the espn_live source: ESPN's own live per-player
                                   raw-stat breakdown (run_fetch_official_models.py --source
                                   espn_live) — refreshes every time it's run.
  3) our_score_pts              - 4_scoring_calc_league_y.xlsx/ctp_our_league (ctp) — latest only,
                                   one row per player (snapshot, see support_schema.py). The only
                                   source computed under this league's actual scoring rules.

Both "general" sources are confirmed (2026-09-08, live-pulled and diffed) to be ESPN's own PPR
default projection, NOT this league's real non-PPR rules — league.settings.scoring_format never
enters their computation. A former 4th source, web_benchmark_pts (espn_api's
player.projected_total_points, pulled straight from the League object), was dropped from this
report on that same date once diffing it against general_score_espn_live for all 150 rostered
players showed 0.0 difference on every single row — both read the exact same underlying field
(espn_api's Player.projected_total_points is LITERALLY `self.stats.get(0, {}).get('projected_points', 0)`,
the same field fetch_espn_player_projections reads), so it added no information, just a second
live API round-trip. Its fetch code (fetch_web_benchmark, below) is kept but unused — genuinely
useful again if espn_api ever changes one path but not the other, or as a fallback if
fetch_espn_player_projections's free-agent pool sweep ever misses a rostered player.

A real per-league-scored number DOES exist in the ESPN API, just not season-long: espn_api's
League.box_scores(week) (the mMatchupScore view) computes each player's weekly projected_points
using the league's OWN actual scoring_format — see run_fetch_week_score.py's own docstring for
the verification. That number lives in 4_scoring_external_league_w_<week>.xlsx, one file per NFL
week (box_scores can only resolve the CURRENT week, so it never fits into this season-long
comparison) — its own counterpart to compare against is 4_scoring_calc_league_w_<week>.xlsx, not
this report.

Every team sheet carries each source's *_source_data_as_of right next to its points column — a
gap between our_score_pts and a general_score column is often partly "different vintage", not
purely a modeling disagreement — but for same-vintage live pulls, a persistent gap on
high-reception players is the PPR-vs-non-PPR issue above, not staleness.

Run run_refresh_all.py before this, not after, so the data being compared is current.

Output: team_projection_check.xlsx at the repo root — Summary sheet + one sheet per team.
Run again any time; this always overwrites the whole file (it's a snapshot report, not a log).

Usage:
    python run_analyze_team_projections.py
"""
from __future__ import annotations

from pathlib import Path

import openpyxl
import pandas as pd
from espn_api.football import League

from run_fetch_official_models import ENGINE_JSON_SOURCE_NAME, ESPN_LIVE_SOURCE_NAME
from support_schema import get_league_config
from support_sources import get_espn_credentials
from support_workbook_io import apply_autofilter, workbook_path
from support_workbook_io import read_tab as read_core_tab

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_PATH = BASE_DIR / 'A_team_projection_check.xlsx'
BENCH_SLOTS = ('BE', 'IR')
SHEET_COLUMNS = [
    'player_id', 'player_name', 'pos', 'roster_slot',
    'general_score_engine_json', 'general_engine_json_source_data_as_of',
    'general_score_espn_live', 'general_espn_live_source_data_as_of',
    'our_score_pts', 'our_source_data_as_of',
]


def _by_player_for_source(external_general_current: pd.DataFrame, source_name: str) -> pd.DataFrame:
    """4_scoring_external_general_y.xlsx/external_general_current filtered to one source, indexed
    by player_id — that tab is already a snapshot (one row per player_id+source, see
    support_schema.py), so no latest-per-player filtering is needed here, just a source filter.
    """
    if len(external_general_current) == 0:
        return pd.DataFrame()
    return external_general_current[external_general_current['source'] == source_name].set_index('player_id')


def fetch_web_benchmark(league_id: int, season: int, swid: str, espn_s2: str, pulled_at: str) -> pd.DataFrame:
    """Kept for a possible future alternative path (see module docstring for why it's not called
    from run() any more: it duplicates general_score_espn_live exactly, field for field)."""
    league = League(league_id=league_id, year=season, espn_s2=espn_s2, swid=swid)
    rows = []
    for team in league.teams:
        for player in team.roster:
            rows.append({
                'team': team.team_name,
                'player_id': str(player.playerId),
                'player_name': player.name,
                'web_benchmark_pts': player.projected_total_points,
                'web_benchmark_pulled_at': pulled_at,
            })
    return pd.DataFrame(rows)


def build_team_sheets(
    rosters: pd.DataFrame, general_engine_json_by_player: pd.DataFrame, general_espn_live_by_player: pd.DataFrame,
    our_score_by_player: pd.DataFrame,
) -> dict:
    """team_name -> DataFrame with SHEET_COLUMNS plus an internal 'team' column (used to build
    the Summary's cross-team highlights; write_team_sheet ignores it — SHEET_COLUMNS doesn't list it).
    """
    empty_f = pd.Series(dtype='float64')
    empty_o = pd.Series(dtype='object')
    sheets = {}
    for team_name, team_rows in rosters.groupby('team'):
        sheet_df = team_rows[['player_id', 'player_name', 'pos', 'roster_slot']].copy()
        sheet_df['general_score_engine_json'] = sheet_df['player_id'].map(general_engine_json_by_player.get('external_general_pts', empty_f))
        sheet_df['general_engine_json_source_data_as_of'] = sheet_df['player_id'].map(general_engine_json_by_player.get('source_data_as_of', empty_o))
        sheet_df['general_score_espn_live'] = sheet_df['player_id'].map(general_espn_live_by_player.get('external_general_pts', empty_f))
        sheet_df['general_espn_live_source_data_as_of'] = sheet_df['player_id'].map(general_espn_live_by_player.get('source_data_as_of', empty_o))
        sheet_df['our_score_pts'] = sheet_df['player_id'].map(our_score_by_player.get('ctp', empty_f))
        sheet_df['our_source_data_as_of'] = sheet_df['player_id'].map(our_score_by_player.get('source_data_as_of', empty_o))
        sheet_df['team'] = team_name
        sheets[team_name] = sheet_df.sort_values('our_score_pts', ascending=False).reset_index(drop=True)
    return sheets


def build_summary_table(sheets: dict) -> pd.DataFrame:
    rows = []
    for team_name, df in sheets.items():
        starters = df[~df['roster_slot'].isin(BENCH_SLOTS)]
        row = {'team': team_name}
        for metric, label in (('general_score_espn_live', 'general'), ('our_score_pts', 'our')):
            row[f'{label}_all'] = round(df[metric].sum(), 1)
            row[f'{label}_starters'] = round(starters[metric].sum(), 1)
        rows.append(row)
    summary = pd.DataFrame(rows)
    for col in ('general_all', 'general_starters', 'our_all', 'our_starters'):
        summary[f'{col}_rank'] = summary[col].rank(ascending=False, method='min').astype(int)
    return summary.sort_values('our_starters', ascending=False).reset_index(drop=True)


def build_coverage_rows(all_players: pd.DataFrame) -> list:
    total = len(all_players)
    rows = [['Data coverage (players with a value, out of ' + str(total) + ' roster spots)']]
    for metric, label in (
        ('general_score_engine_json', f'general score, engine_json ({ENGINE_JSON_SOURCE_NAME}) — offense + D/ST, fixed 2026-08-30 vintage'),
        ('general_score_espn_live', f'general score, espn_live ({ESPN_LIVE_SOURCE_NAME}) — offense + D/ST, live'),
        ('our_score_pts', 'our score / CTP, latest (offense + D/ST + K)'),
    ):
        covered = int(all_players[metric].notna().sum())
        rows.append([f'  {label}', f'{covered} / {total}'])
    return rows


def build_delta_rows(all_players: pd.DataFrame) -> list:
    rows = []
    comparison = all_players.dropna(subset=['our_score_pts', 'general_score_espn_live']).copy()
    comparison['delta_our_vs_general'] = comparison['our_score_pts'] - comparison['general_score_espn_live']

    delta_header = ['player_name', 'team', 'our_score_pts', 'our_source_data_as_of', 'general_score_espn_live', 'general_espn_live_source_data_as_of', 'delta']

    rows.append(['Our score most ABOVE the general (ESPN PPR) score (top 5) — check *_as_of columns before assuming a modeling disagreement'])
    rows.append(delta_header)
    for _, r in comparison.sort_values('delta_our_vs_general', ascending=False).head(5).iterrows():
        rows.append([r['player_name'], r['team'], round(r['our_score_pts'], 1), r['our_source_data_as_of'], round(r['general_score_espn_live'], 1), r['general_espn_live_source_data_as_of'], round(r['delta_our_vs_general'], 1)])

    rows.append([])
    rows.append(['Our score most BELOW the general (ESPN PPR) score (top 5) — check *_as_of columns before assuming a modeling disagreement; high-reception players belong here by design, see module docstring'])
    rows.append(delta_header)
    for _, r in comparison.sort_values('delta_our_vs_general', ascending=True).head(5).iterrows():
        rows.append([r['player_name'], r['team'], round(r['our_score_pts'], 1), r['our_source_data_as_of'], round(r['general_score_espn_live'], 1), r['general_espn_live_source_data_as_of'], round(r['delta_our_vs_general'], 1)])

    general_comparison = all_players.dropna(subset=['general_score_engine_json', 'general_score_espn_live']).copy()
    general_comparison['abs_delta'] = (general_comparison['general_score_espn_live'] - general_comparison['general_score_engine_json']).abs()
    rows.append([])
    rows.append(['general score: espn_live vs engine_json (draft-day, 2026-08-30) — biggest drift (top 5)'])
    rows.append(['player_name', 'team', 'general_score_engine_json', 'general_score_espn_live', 'abs_delta'])
    for _, r in general_comparison.sort_values('abs_delta', ascending=False).head(5).iterrows():
        rows.append([r['player_name'], r['team'], round(r['general_score_engine_json'], 1), round(r['general_score_espn_live'], 1), round(r['abs_delta'], 1)])

    return rows


def write_summary_sheet(wb: openpyxl.Workbook, summary_table: pd.DataFrame, all_players: pd.DataFrame) -> None:
    sheet = wb.create_sheet('Summary', 0)
    sheet.append(['Team Projection Comparison — Summary'])
    sheet.append([])
    sheet.append(list(summary_table.columns))
    for _, row in summary_table.iterrows():
        sheet.append(list(row))
    table_end_row = sheet.max_row
    apply_autofilter(sheet)
    # apply_autofilter covers the whole used range starting row 1; narrow it to the actual table
    # (row 3 header, not row 1 title) so the dropdown arrows land on the right row.
    last_col = openpyxl.utils.get_column_letter(sheet.max_column)
    sheet.auto_filter.ref = f'A3:{last_col}{table_end_row}'

    sheet.append([])
    sheet.append(['Highlights'])
    for row in build_coverage_rows(all_players):
        sheet.append(row)
    sheet.append([])
    for row in build_delta_rows(all_players):
        sheet.append(row)


def write_team_sheet(wb: openpyxl.Workbook, team_name: str, sheet_df: pd.DataFrame) -> None:
    sheet_name = team_name[:31]  # Excel's hard sheet-name limit
    sheet = wb.create_sheet(sheet_name)
    sheet.append(SHEET_COLUMNS)
    for _, row in sheet_df.iterrows():
        sheet.append([row[col] for col in SHEET_COLUMNS])
    apply_autofilter(sheet)


def run() -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    rosters = read_core_tab(workbook_path(BASE_DIR, '5_roster_espn_league_y'), 'current_rosters')
    external_general_current = read_core_tab(workbook_path(BASE_DIR, '4_scoring_external_general_y'), 'external_general_current')
    our_score_by_player = read_core_tab(workbook_path(BASE_DIR, '4_scoring_calc_league_y'), 'ctp_our_league').set_index('player_id')

    general_engine_json_by_player = _by_player_for_source(external_general_current, ENGINE_JSON_SOURCE_NAME)
    general_espn_live_by_player = _by_player_for_source(external_general_current, ESPN_LIVE_SOURCE_NAME)

    sheets = build_team_sheets(rosters, general_engine_json_by_player, general_espn_live_by_player, our_score_by_player)
    all_players = pd.concat(sheets.values(), ignore_index=True)
    summary_table = build_summary_table(sheets)

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    write_summary_sheet(wb, summary_table, all_players)
    for team_name, sheet_df in sheets.items():
        write_team_sheet(wb, team_name, sheet_df)
    wb.save(OUT_PATH)
    wb.close()
    print(f'wrote {OUT_PATH.name}: Summary + {len(sheets)} team sheets')


if __name__ == '__main__':
    run()

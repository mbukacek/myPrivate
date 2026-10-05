"""One-off analysis (not part of the recurring ETL, spans several core workbooks): player-level
scoring comparison, season AND week 1, built ENTIRELY from data already on disk — nothing is
fetched here, every input is a workbook run_refresh_all.py / run_fetch_official_models.py already
populated.

Two independent comparisons:

  1. Season (year), one row per rostered player:
       - our_league_pts        - our own CTP, scored under THIS LEAGUE'S real rules
                                  (4_scoring_calc_league_y.xlsx/ctp_our_league).
       - general_calc_<source> - WE independently recompute each source's OWN generic ruleset,
                                  straight from our own raw stat predictions
                                  (2_proj_all_global_y.xlsx/projections_current). Confirmed
                                  2026-09-09 across the full offense pool that the two sources do
                                  NOT share one ruleset: engine_json is PPR (0.7pt median error),
                                  espn_live is NON-PPR (1.5pt median error; PPR against espn_live
                                  is off by a ~30pt median) — see support_general_scoring_model.py's
                                  own docstring, which corrects an assumption carried in this
                                  project up to 2026-09-09 that both were "generic PPR".
       - general_external_<source> - the SAME kind of total, but published by that source rather
                                  than computed by us (4_scoring_external_general_y.xlsx).
     general_calc vs general_external validates our own methodology end to end (raw stats + the
     right ruleset per source) — the two describe the same thing and should closely agree.
     our_league vs either general_* is the real league-rules-vs-generic gap already established
     2026-09-08/09.

  2. Week 1, one row per player with a week 1 number on either side:
       - our_week_ctp     - our own weekly CTP (4_scoring_calc_league_w_01.xlsx), offense only.
       - external_week_pts - the downloaded per-league box-score total
                             (4_scoring_external_league_w_01.xlsx), all positions.
       - each expressed as a fraction of that player's season-long general_external_espn_live
         (non-PPR) estimate — a plain sanity check: a fraction near a flat ~1/17 share says "this
         week looks like an average week for them"; a fraction near 0 or well above 1/17 is the
         situational signal confirmed 2026-09-08 for Josh Jacobs (exempt list, week fraction 0)
         vs his backup MarShawn Lloyd (elevated role, fraction well above a flat share).

Output: player_scoring_analysis.xlsx at the repo root — Summary (team rollups, both the season
and week 1 totals split all-roster vs starters-only — week 1's starter/bench split uses that
week's own ESPN lineup slot, not the current roster_slot snapshot, since those can differ) +
Season_Players + Week1_Players. Run again any time; always overwrites (a snapshot report, not a log).

Usage:
    python run_analyze_player_scoring.py
"""
from __future__ import annotations

from pathlib import Path

import openpyxl
import pandas as pd

from run_fetch_official_models import ENGINE_JSON_SOURCE_NAME, ESPN_LIVE_SOURCE_NAME
from support_general_scoring_model import score_general_non_ppr, score_general_ppr
from support_workbook_io import apply_autofilter, read_tab, workbook_path

# Which generic ruleset actually matches each source's own published total — confirmed 2026-09-09
# across the full offense pool (see support_general_scoring_model.py's own docstring). NOT the
# same ruleset for both sources.
GENERAL_SCORER_BY_SOURCE = {ENGINE_JSON_SOURCE_NAME: score_general_ppr, ESPN_LIVE_SOURCE_NAME: score_general_non_ppr}

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_PATH = BASE_DIR / 'A_player_scoring_analysis.xlsx'
BENCH_SLOTS = ('BE', 'IR')
WEEK = 1  # 4_scoring_calc_league_w_01.xlsx / 4_scoring_external_league_w_01.xlsx are the only week on disk so far

SEASON_COLUMNS = [
    'team', 'player_id', 'player_name', 'pos', 'roster_slot', 'our_league_pts',
    'general_calc_engine_json', 'general_external_engine_json', 'delta_calc_vs_external_engine_json',
    'general_calc_espn_live', 'general_external_espn_live', 'delta_calc_vs_external_espn_live',
    'delta_our_league_vs_general_espn_live',
]
WEEK1_COLUMNS = [
    'team', 'player_id', 'player_name', 'pos', 'nfl_team', 'slot', 'our_week_ctp', 'external_week_pts',
    'delta_our_vs_external', 'general_annual_pts', 'our_week_fraction_of_annual', 'external_week_fraction_of_annual',
]


def _pivot_by_source(df: pd.DataFrame, value_col: str, prefix: str) -> pd.DataFrame:
    """df: rows carrying a 'source' column with two possible values (ENGINE_JSON_SOURCE_NAME,
    ESPN_LIVE_SOURCE_NAME) -> one row per player_id, columns f'{prefix}_engine_json'/'_espn_live'.
    """
    if len(df) == 0:
        return pd.DataFrame()
    pivoted = df.pivot_table(index='player_id', values=value_col, columns='source', aggfunc='mean')
    return pivoted.rename(columns={ENGINE_JSON_SOURCE_NAME: f'{prefix}_engine_json', ESPN_LIVE_SOURCE_NAME: f'{prefix}_espn_live'})


def build_season_table(rosters: pd.DataFrame, our_league: pd.DataFrame, proj_current: pd.DataFrame, external_general: pd.DataFrame) -> pd.DataFrame:
    proj_current = proj_current.copy()
    # Each row scored under the ruleset that actually matches ITS OWN source — not one formula
    # applied blindly to both (see GENERAL_SCORER_BY_SOURCE's own comment for why that would be
    # wrong for espn_live specifically).
    proj_current['general_calc_pts'] = proj_current.apply(
        lambda row: GENERAL_SCORER_BY_SOURCE.get(row['source'], score_general_non_ppr)(row), axis=1,
    )

    calc_pivot = _pivot_by_source(proj_current, 'general_calc_pts', 'general_calc')
    external_pivot = _pivot_by_source(external_general, 'external_general_pts', 'general_external')
    our_league_by_id = our_league.set_index('player_id')['ctp'].rename('our_league_pts')

    table = rosters[['team', 'player_id', 'player_name', 'pos', 'roster_slot']].set_index('player_id')
    table = table.join(our_league_by_id).join(calc_pivot).join(external_pivot)

    for source_key in ('engine_json', 'espn_live'):
        table[f'delta_calc_vs_external_{source_key}'] = table[f'general_calc_{source_key}'] - table[f'general_external_{source_key}']
    table['delta_our_league_vs_general_espn_live'] = table['our_league_pts'] - table['general_external_espn_live']

    return table.reset_index().reindex(columns=SEASON_COLUMNS)


def build_week1_table(week_ctp: pd.DataFrame, week_score: pd.DataFrame, general_annual_by_player: pd.Series) -> pd.DataFrame:
    week_ctp_slim = week_ctp[['player_id', 'player_name', 'pos', 'team', 'nfl_team', 'week_ctp']].rename(columns={'week_ctp': 'our_week_ctp'})
    # 'slot' (this week's actual ESPN lineup slot — BE/IR for bench, a real starting slot
    # otherwise) only exists on the external/box-score side (support_schema.py's
    # _scoring_external_week_schema); week_ctp_current has no slot of its own, so this is also
    # how bench/starter status reaches week1_table for BOTH our and external week1 numbers.
    week_score_slim = week_score[['player_id', 'player_name', 'pos', 'team', 'nfl_team', 'slot', 'week_score_pts']].rename(columns={'week_score_pts': 'external_week_pts'})

    # outer: our_week_ctp is offense-only (127 of ~150 rows) while external_week_pts covers every
    # roster spot including D/ST and K — an outer join surfaces that coverage gap as NaN rather
    # than silently dropping rows only one side has.
    merged = week_ctp_slim.merge(week_score_slim, on=['player_id', 'player_name', 'pos', 'team', 'nfl_team'], how='outer')
    merged['delta_our_vs_external'] = merged['our_week_ctp'] - merged['external_week_pts']
    merged['general_annual_pts'] = merged['player_id'].map(general_annual_by_player)
    merged['our_week_fraction_of_annual'] = merged['our_week_ctp'] / merged['general_annual_pts']
    merged['external_week_fraction_of_annual'] = merged['external_week_pts'] / merged['general_annual_pts']

    return merged.reindex(columns=WEEK1_COLUMNS)


def build_summary_table(season_table: pd.DataFrame, week1_table: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for team_name, team_rows in season_table.groupby('team'):
        starters = team_rows[~team_rows['roster_slot'].isin(BENCH_SLOTS)]
        week1_rows = week1_table[week1_table['team'] == team_name]
        # week1_table's own 'slot' (this week's actual ESPN lineup slot), not season_table's
        # roster_slot — a player's week-to-week starter/bench status can differ from their
        # current roster_slot snapshot.
        week1_starters = week1_rows[~week1_rows['slot'].isin(BENCH_SLOTS)]
        rows.append({
            'team': team_name,
            'our_league_all': round(team_rows['our_league_pts'].sum(), 1),
            'our_league_starters': round(starters['our_league_pts'].sum(), 1),
            'general_espn_live_all': round(team_rows['general_external_espn_live'].sum(), 1),
            'general_espn_live_starters': round(starters['general_external_espn_live'].sum(), 1),
            'week1_our_ctp_total': round(week1_rows['our_week_ctp'].sum(), 1),
            'week1_our_ctp_starters': round(week1_starters['our_week_ctp'].sum(), 1),
            'week1_external_total': round(week1_rows['external_week_pts'].sum(), 1),
            'week1_external_starters': round(week1_starters['external_week_pts'].sum(), 1),
        })
    summary = pd.DataFrame(rows)
    for col in (
        'our_league_all', 'our_league_starters', 'general_espn_live_all', 'general_espn_live_starters',
        'week1_our_ctp_total', 'week1_our_ctp_starters', 'week1_external_total', 'week1_external_starters',
    ):
        summary[f'{col}_rank'] = summary[col].rank(ascending=False, method='min').astype(int)
    return summary.sort_values('our_league_starters', ascending=False).reset_index(drop=True)


def _write_sheet(wb: openpyxl.Workbook, sheet_name: str, df: pd.DataFrame, round_cols: list) -> None:
    sheet = wb.create_sheet(sheet_name)
    sheet.append(list(df.columns))
    for _, row in df.iterrows():
        values = []
        for col in df.columns:
            value = row[col]
            if col in round_cols and pd.notna(value):
                value = round(float(value), 3 if 'fraction' in col else 1)
            elif pd.isna(value):
                value = None
            values.append(value)
        sheet.append(values)
    apply_autofilter(sheet)


def run() -> None:
    rosters = read_tab(workbook_path(BASE_DIR, '5_roster_espn_league_y'), 'current_rosters')
    our_league = read_tab(workbook_path(BASE_DIR, '4_scoring_calc_league_y'), 'ctp_our_league')
    proj_current = read_tab(workbook_path(BASE_DIR, '2_proj_all_global_y'), 'projections_current')
    external_general = read_tab(workbook_path(BASE_DIR, '4_scoring_external_general_y'), 'external_general_current')

    week_ctp_path = BASE_DIR / f'4_scoring_calc_league_w_{WEEK:02d}.xlsx'
    week_score_path = BASE_DIR / f'4_scoring_external_league_w_{WEEK:02d}.xlsx'
    if not week_ctp_path.exists() or not week_score_path.exists():
        print(f'week {WEEK} files not found ({week_ctp_path.name}, {week_score_path.name}) — run run_refresh_all.py first. Aborting.')
        return
    week_ctp = read_tab(week_ctp_path, 'week_ctp_current')
    week_score = read_tab(week_score_path, 'week_score_current')

    season_table = build_season_table(rosters, our_league, proj_current, external_general)
    general_annual_by_player = external_general[external_general['source'] == ESPN_LIVE_SOURCE_NAME].set_index('player_id')['external_general_pts']
    week1_table = build_week1_table(week_ctp, week_score, general_annual_by_player)
    summary_table = build_summary_table(season_table, week1_table)

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    summary_round_cols = [c for c in summary_table.columns if c != 'team']
    _write_sheet(wb, 'Summary', summary_table, summary_round_cols)
    _write_sheet(wb, 'Season_Players', season_table, [c for c in SEASON_COLUMNS if c not in ('team', 'player_id', 'player_name', 'pos', 'roster_slot')])
    _write_sheet(wb, 'Week1_Players', week1_table, [c for c in WEEK1_COLUMNS if c not in ('team', 'player_id', 'player_name', 'pos', 'nfl_team', 'slot')])
    wb.save(OUT_PATH)
    wb.close()
    print(f'wrote {OUT_PATH.name}: Summary + Season_Players ({len(season_table)} rows) + Week1_Players ({len(week1_table)} rows)')


if __name__ == '__main__':
    run()

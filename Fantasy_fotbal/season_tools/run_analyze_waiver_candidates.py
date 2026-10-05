"""One-off analysis (not part of the recurring ETL): best waiver/free-agent acquisition
candidates, ranked by our own year-long CTP (4_scoring_calc_league_y.xlsx) — the only score here
computed under this league's real rules AND available for the full non-rostered player pool.

Two areas, kept separate per ESPN's own roster status (support_sources.fetch_espn_players_by_status
replicates espn_api's internal filter — League.free_agents() silently combines both statuses into
one list and never exposes which matched which):
  - FREEAGENT: available to add outright, no waiver claim needed.
  - WAIVERS: recently dropped, in this league's waiver period — usually a tiny, fast-changing
    list (3 players as of 2026-09-09: Dallas Goedert, Jake Ferguson, Mark Andrews, all dropped
    from CzechMate's own roster this week).

Six requested columns, three of which are structurally unavailable for a non-rostered player —
shown anyway (blank), not silently dropped, so the gap is visible rather than assumed away:
  - our_week_pts / our_year_pts       - our own model, this league's real rules
                                         (4_scoring_calc_league_w_01.xlsx / _y.xlsx). WEEK is
                                         blank for every candidate here: our weekly model is
                                         built from espn_api's League.box_scores(week), which
                                         only returns players who are actually IN a lineup that
                                         week — a free agent never is.
  - external_league_week_pts / _year_pts - the downloaded per-league box-score total
                                         (4_scoring_external_league_w_01.xlsx). WEEK is blank for
                                         the same box_scores-is-rostered-only reason above. YEAR
                                         is blank for a different reason: no such source exists
                                         anywhere in this project at all — ESPN has never
                                         published a season-long total scored under this
                                         league's actual rules, only the generic ones below.
  - external_general_week_pts / _year_pts - ESPN's own GENERIC (non-league) total. YEAR comes
                                         from the already-saved 4_scoring_external_general_y.xlsx
                                         (espn_live source). WEEK is the one genuinely NEW number
                                         this script adds: confirmed 2026-09-09 that the SAME
                                         live pool fetch behind the season total ALSO carries a
                                         per-week projected total (player.stats[week]) for every
                                         free agent — the one way to get any weekly signal at all
                                         for a non-rostered player. Still ESPN's generic ruleset,
                                         not this league's rules (same 'ESPN non-PPR (public
                                         default)' caveat as the season number).

Ranking: our_year_pts, descending — top 10 overall plus top 3 per position, per area.

Output: waiver_candidates.xlsx at the repo root — Free_Agents + Waivers sheets, each with a
"Top 10 overall" block followed by a "Top 3 by position" block.

Usage:
    python run_analyze_waiver_candidates.py
"""
from __future__ import annotations

from pathlib import Path

import openpyxl
import pandas as pd

from run_fetch_official_models import ESPN_LIVE_SOURCE_NAME
from support_schema import get_league_config
from support_sources import fetch_espn_players_by_status, get_espn_credentials
from support_workbook_io import apply_autofilter, read_tab, workbook_path

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_PATH = BASE_DIR / 'A_waiver_candidates.xlsx'
WEEK = 1

TABLE_COLUMNS = [
    'player_name', 'pos', 'nfl_team',
    'our_week_pts', 'our_year_pts',
    'external_league_week_pts', 'external_league_year_pts',
    'external_general_week_pts', 'external_general_year_pts',
]


def build_candidate_table(
    status_pool: pd.DataFrame, our_league: pd.DataFrame, week_ctp: pd.DataFrame,
    week_score: pd.DataFrame, external_general_espn_live: pd.DataFrame,
) -> pd.DataFrame:
    if len(status_pool) == 0:
        return pd.DataFrame(columns=['player_id'] + TABLE_COLUMNS)
    table = status_pool.rename(columns={
        'espn_id': 'player_id', 'full_name': 'player_name', 'team': 'nfl_team',
        'general_week_pts': 'external_general_week_pts_live',
    })[['player_id', 'player_name', 'pos', 'nfl_team', 'external_general_week_pts_live']].set_index('player_id')

    table['our_week_pts'] = table.index.map(week_ctp.set_index('player_id')['week_ctp']) if len(week_ctp) else None
    table['our_year_pts'] = table.index.map(our_league.set_index('player_id')['ctp']) if len(our_league) else None
    table['external_league_week_pts'] = table.index.map(week_score.set_index('player_id')['week_score_pts']) if len(week_score) else None
    table['external_league_year_pts'] = None  # no such source exists anywhere in this project — see module docstring
    external_general_by_id = external_general_espn_live.set_index('player_id')['external_general_pts'] if len(external_general_espn_live) else pd.Series(dtype='float64')
    table['external_general_year_pts'] = table.index.map(external_general_by_id)
    # Prefer the already-saved season file for consistency with every other report; fall back to
    # this run's own live pull only for a player missing there entirely.
    table['external_general_week_pts'] = table['external_general_week_pts_live']

    return table.reset_index().reindex(columns=['player_id'] + TABLE_COLUMNS)


def top_overall(table: pd.DataFrame, n: int = 10) -> pd.DataFrame:
    return table.dropna(subset=['our_year_pts']).sort_values('our_year_pts', ascending=False).head(n)


def top_by_position(table: pd.DataFrame, n: int = 3) -> pd.DataFrame:
    ranked = table.dropna(subset=['our_year_pts']).sort_values('our_year_pts', ascending=False)
    return ranked.groupby('pos', group_keys=False).head(n).sort_values(['pos', 'our_year_pts'], ascending=[True, False])


NUMERIC_COLUMNS = [c for c in TABLE_COLUMNS if c not in ('player_name', 'pos', 'nfl_team')]


def _write_block(sheet, title: str, df: pd.DataFrame) -> None:
    sheet.append([title])
    sheet.append(TABLE_COLUMNS)
    for _, row in df.iterrows():
        values = []
        for col in TABLE_COLUMNS:
            value = row[col]
            if pd.isna(value):
                values.append(None)
            elif col in NUMERIC_COLUMNS:
                values.append(round(float(value), 1))
            else:
                values.append(value)
        sheet.append(values)
    sheet.append([])


def write_area_sheet(wb: openpyxl.Workbook, sheet_name: str, table: pd.DataFrame) -> None:
    sheet = wb.create_sheet(sheet_name)
    _write_block(sheet, f'Top 10 overall (by our_year_pts) — {len(table)} candidates in pool', top_overall(table))
    _write_block(sheet, 'Top 3 by position (by our_year_pts)', top_by_position(table))
    apply_autofilter(sheet)


def run() -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    league_config = get_league_config()
    free_agents = fetch_espn_players_by_status(league_config['league_id'], league_config['season'], swid, espn_s2, 'FREEAGENT', size=1000)
    waivers = fetch_espn_players_by_status(league_config['league_id'], league_config['season'], swid, espn_s2, 'WAIVERS', size=1000)
    print(f'live pool: {len(free_agents)} free agents, {len(waivers)} on waivers')

    our_league = read_tab(workbook_path(BASE_DIR, '4_scoring_calc_league_y'), 'ctp_our_league')
    external_general = read_tab(workbook_path(BASE_DIR, '4_scoring_external_general_y'), 'external_general_current')
    external_general_espn_live = external_general[external_general['source'] == ESPN_LIVE_SOURCE_NAME]

    week_ctp_path = BASE_DIR / f'4_scoring_calc_league_w_{WEEK:02d}.xlsx'
    week_score_path = BASE_DIR / f'4_scoring_external_league_w_{WEEK:02d}.xlsx'
    week_ctp = read_tab(week_ctp_path, 'week_ctp_current') if week_ctp_path.exists() else pd.DataFrame()
    week_score = read_tab(week_score_path, 'week_score_current') if week_score_path.exists() else pd.DataFrame()

    fa_table = build_candidate_table(free_agents, our_league, week_ctp, week_score, external_general_espn_live)
    waiver_table = build_candidate_table(waivers, our_league, week_ctp, week_score, external_general_espn_live)

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    write_area_sheet(wb, 'Free_Agents', fa_table)
    write_area_sheet(wb, 'Waivers', waiver_table)
    wb.save(OUT_PATH)
    wb.close()
    print(f'wrote {OUT_PATH.name}: Free_Agents ({len(fa_table)} candidates) + Waivers ({len(waiver_table)} candidates)')


if __name__ == '__main__':
    run()

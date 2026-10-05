"""Analytic report (not ETL): one page, one row per CzechMate roster spot (starters AND bench)
for one NFL week — name, fantasy position, real-team role (from actual snap share, not a
projection ESPN doesn't publish), NFL team, jersey number, opponent, kickoff time, injury status,
ESPN's own projected fantasy total, the full projected stat breakdown, and a short automatically
generated Czech note on what's actually worth watching (injury risk, role trend, return-heavy
scoring, matchup environment from this week's betting lines).

Built entirely from data already on disk (run run_refresh_all.py first — this needs
market_lines_current specifically, added 2026-09-24, on top of everything week_review already
needs):
  - 5_roster_espn_league_y.xlsx/starters_by_week: our roster + lineup slot for the week
  - 2_proj_espn_global_w_NN.xlsx/pool_proj_current: projection, injury status, opponent, kickoff,
    raw_proj_json (needed for the yards-doubling workaround, see support_week_focus.py)
  - 1_stats_nflverse_global_y_<season>.xlsx/player_usage_weekly: actual snap share, this week's
    prior TWO completed weeks, for the role note and its trend arrow
  - 2_proj_espn_global_w_NN.xlsx/market_lines_current: this week's betting-line context
  - 4_scoring_calc_league_w_NN.xlsx/week_ctp_current: our own return-points split, for flagging a
    return-heavy scorer
  - one extra live call (fetch_espn_team_jersey_numbers) for jersey numbers only — not persisted,
    see that function's own docstring for why

Output: A_week_focus_w_NN.xlsx at the repo root, one sheet ("Focus"). Always overwritten. The
'A_' prefix (added 2026-09-26) marks every polished analytical report in this project, as opposed
to the raw numbered ETL workbooks (1_/2_/3_/4_/5_) — see FANTASY.md §5.

Usage:
    python run_analyze_week_focus.py              # ESPN's current week
    python run_analyze_week_focus.py --week 3
"""
from __future__ import annotations

import argparse
from pathlib import Path

import openpyxl
from espn_api.football import League
from openpyxl.styles import PatternFill
from openpyxl.utils import get_column_letter

from support_report_excel import read_optional_tab, save_report_workbook, week_rows, write_report_sheet
from support_schema import get_league_config
from support_sources import fetch_espn_team_jersey_numbers, get_espn_credentials
from support_week_focus import build_week_focus_rows
from support_workbook_io import ensure_tabs_exist, read_tab, workbook_path

BASE_DIR = Path(__file__).resolve().parent.parent

# Pale (light) fills for the special non-Sunday NFL slates — Sunday itself (the large majority of
# games) stays unhighlighted, it's the default, not a special case. Same pale Office-theme tones
# support_report_excel.py's own header/delta colors are drawn from, just much lighter.
SLATE_DAY_FILL = {
    'THU': 'FCE4D6',  # pale orange
    'FRI': 'FFF2CC',  # pale yellow
    'SAT': 'E2EFDA',  # pale green
    'MON': 'DDEBF7',  # pale blue
}


def _apply_kickoff_colors(sheet, slate_days) -> None:
    """slate_days is in the SAME row order as the rows originally handed to write_report_sheet —
    write_report_sheet may have reordered COLUMNS (wide-table anchor pull-forward) but never rows,
    so this reads the actual written header to find kickoff_prg's column rather than assuming
    build_week_focus_rows' own column order survived."""
    header = [cell.value for cell in sheet[1]]
    if 'kickoff_prg' not in header:
        return
    letter = get_column_letter(header.index('kickoff_prg') + 1)
    for row_offset, slate_day in enumerate(slate_days, start=2):
        color = SLATE_DAY_FILL.get(slate_day)
        if color:
            sheet[f'{letter}{row_offset}'].fill = PatternFill('solid', fgColor=color)


def run(requested_week: int | None) -> None:
    league_config = get_league_config()
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    league = League(league_id=league_config['league_id'], year=league_config['season'], espn_s2=espn_s2, swid=swid)
    week = requested_week if requested_week is not None else league.current_week

    roster_path = workbook_path(BASE_DIR, '5_roster_espn_league_y')
    ensure_tabs_exist(roster_path, '5_roster_espn_league_y')
    roster_all = week_rows(read_tab(roster_path, 'starters_by_week'), week)
    roster_week = roster_all[roster_all['team'] == league_config['our_team']]
    if len(roster_week) == 0:
        print(f"no starters_by_week rows for {league_config['our_team']}, week {week} — run run_fetch_week_lineups.py --week {week} first")
        return

    proj_path = BASE_DIR / f'2_proj_espn_global_w_{week:02d}.xlsx'
    pool_proj = read_optional_tab(proj_path, 'proj_espn_week', 'pool_proj_current')
    market_lines = read_optional_tab(proj_path, 'proj_espn_week', 'market_lines_current')
    if len(market_lines) == 0:
        print(f'{proj_path.name} has no market_lines_current — run run_fetch_market_lines.py --week {week} first (matchup context will be blank without it)')

    calc_path = BASE_DIR / f'4_scoring_calc_league_w_{week:02d}.xlsx'
    week_ctp = read_optional_tab(calc_path, 'scoring_calc_week', 'week_ctp_current')

    season = league_config['season']
    usage = read_optional_tab(BASE_DIR / f'1_stats_nflverse_global_y_{season}.xlsx', 'stats_nflverse_year', 'player_usage_weekly')
    usage_latest = week_rows(usage, week - 1)
    usage_prev = week_rows(usage, week - 2)

    jersey_by_id = fetch_espn_team_jersey_numbers(league_config['league_id'], season, swid, espn_s2, league_config['our_team'])

    rows = build_week_focus_rows(roster_week, pool_proj, usage_prev, usage_latest, market_lines, week_ctp, jersey_by_id)
    slate_days = rows.pop('slate_day')

    out_path = BASE_DIR / f'A_week_focus_w_{week:02d}.xlsx'
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    write_report_sheet(wb, 'Focus', rows, freeze='E2')
    _apply_kickoff_colors(wb['Focus'], slate_days)
    out_path = save_report_workbook(wb, out_path)

    print(f'wrote {out_path.name}: {len(rows)} roster spot(s) for week {week}')


def main() -> None:
    parser = argparse.ArgumentParser(description='Week focus sheet: our roster, matchup context and what to watch, one week.')
    parser.add_argument('--week', type=int, default=None, help='NFL week (default: ESPN current week)')
    args = parser.parse_args()
    run(args.week)


if __name__ == '__main__':
    main()

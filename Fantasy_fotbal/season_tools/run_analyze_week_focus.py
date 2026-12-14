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
  - 1_stats_nflverse_global_y_<season>.xlsx/injury_report_weekly + depth_chart_current (added
    2026-11-03): practice participation and the KR/PR depth rank (columns practice, returner_depth)
  - 1_nfl_rosters_<season>.xlsx (run_fetch_nfl_rosters.py, by hand): jersey numbers; one extra live
    call (fetch_espn_team_jersey_numbers) only fills players missing there

Since 2026-11-25 also (support_role_check / support_league_table): role-check columns on Focus
(declared role vs real usage, xFP, offense points without TDs, last-6 range, early-lock note) and
sheets Role_Check, Cíl týdne (top-5 cutoff vs our best projected lineup), Tabulka (real standings:
H2H win + top-5 point per week), Top5_hranice, Legenda_role.

Output: A_week_focus_w_NN.xlsx at the repo root ("Focus" + the sheets above). Always overwritten. The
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
import pandas as pd
from espn_api.football import League
from openpyxl.styles import PatternFill
from openpyxl.utils import get_column_letter

from support_report_excel import read_optional_tab, save_report_workbook, week_rows, write_report_sheet
from support_schema import get_league_config
from support_sources import fetch_espn_team_jersey_numbers, get_espn_credentials
from support_league_table import cutoff_target, get_standings_rules, standings_table, top_n_cutoff_history, weekly_team_results
from support_role_check import build_role_check_rows, get_role_flag_legend
from support_role_check_loader import load_role_context
from support_week_focus import build_week_focus_rows, injury_news_by_player, practice_by_player, returner_by_player
from support_week_review import find_optimal_lineup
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


def load_jersey_numbers(league_id: int, season: int, swid: str, espn_s2: str, our_team: str) -> dict:
    """{player_id: jersey} from 1_nfl_rosters_<season>.xlsx (run_fetch_nfl_rosters.py, nflverse); the live ESPN call
    only fills players the file lacks (it returns empty jerseys for most players)."""
    path = BASE_DIR / f'1_nfl_rosters_{season}.xlsx'
    from_file = {}
    if path.exists():
        rosters = pd.read_excel(path, dtype={'player_id': str}).dropna(subset=['jersey_number'])
        from_file = {player_id: str(int(number)) for player_id, number in zip(rosters['player_id'], rosters['jersey_number'])}
    else:
        print(f'{path.name} not found — run run_fetch_nfl_rosters.py for jersey numbers')
    live = fetch_espn_team_jersey_numbers(league_id, season, swid, espn_s2, our_team)
    return {player_id: from_file.get(player_id) or jersey for player_id, jersey in live.items()} | \
        {player_id: jersey for player_id, jersey in from_file.items() if player_id not in live}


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

    jersey_by_id = load_jersey_numbers(league_config['league_id'], season, swid, espn_s2, league_config['our_team'])

    stats_path = BASE_DIR / f'1_stats_nflverse_global_y_{season}.xlsx'
    practice_by_id = practice_by_player(read_optional_tab(stats_path, 'stats_nflverse_year', 'injury_report_weekly'), week)
    returner_by_id = returner_by_player(read_optional_tab(stats_path, 'stats_nflverse_year', 'depth_chart_current'))

    proj_by_id = dict(zip(pool_proj['player_id'].astype(str), pool_proj['proj_fantasy_pts_published'])) if len(pool_proj) else {}
    role_context = load_role_context(BASE_DIR, season)
    role_rows = build_role_check_rows(
        roster_week.assign(player_id=roster_week['player_id'].astype(str)), role_context['history'], role_context['declared'],
        role_context['rates'], role_context['point_values'], week, proj_by_id,
    )
    role_by_id = {str(record['player_id']): record for record in role_rows.to_dict('records')}

    injury_log = read_optional_tab(workbook_path(BASE_DIR, '3_news_espn_global_y'), '3_news_espn_global_y', 'injury_log')
    rows = build_week_focus_rows(roster_week, pool_proj, usage_prev, usage_latest, market_lines, week_ctp, jersey_by_id,
                                 practice_by_id, returner_by_id, role_by_id, injury_news_by_player(injury_log))
    slate_days = rows.pop('slate_day')

    weekly = weekly_team_results(read_tab(roster_path, 'matchup_schedule'))
    standings = standings_table(weekly)
    cutoffs = top_n_cutoff_history(weekly, league_config['our_team'])
    target = cutoff_target(cutoffs)
    projected = roster_week.assign(player_id=roster_week['player_id'].astype(str))
    projected['_proj'] = projected['player_id'].map(proj_by_id)
    best_ids = find_optimal_lineup(projected, '_proj')
    best_proj = round(float(projected.loc[projected['player_id'].isin(best_ids), '_proj'].fillna(0).sum()), 1)
    goal = pd.DataFrame([
        {'item': 'Bodování tabulky', 'value': f"výhra v zápase = 1 bod, top {get_standings_rules()['top_n_bonus']} skóre týdne = 1 bod (2 body za týden)"},
        {'item': 'Hranice top 5 (max. posledních 4 týdnů)', 'value': target},
        {'item': 'Nejlepší sestava podle ESPN projekce', 'value': best_proj},
        {'item': 'Rezerva proti hranici', 'value': None if target is None else round(best_proj - target, 1)},
        {'item': 'Jak číst', 'value': 'cílem je nejvyšší skóre, ne jen porazit soupeře; u vyrovnaných voleb rozhoduje floor_l6/median_l6 a role_flags, ne samotná projekce'},
    ])
    flag_legend = pd.DataFrame([{'flag': code, 'phrase': phrase, 'rule': rule} for code, (phrase, rule) in get_role_flag_legend().items()])

    out_path = BASE_DIR / f'A_week_focus_w_{week:02d}.xlsx'
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    write_report_sheet(wb, 'Focus', rows, freeze='E2')
    _apply_kickoff_colors(wb['Focus'], slate_days)
    write_report_sheet(wb, 'Role_Check', role_rows, freeze='D2')
    write_report_sheet(wb, 'Cíl týdne', goal, freeze='A2')
    write_report_sheet(wb, 'Tabulka', standings, freeze='C2')
    write_report_sheet(wb, 'Top5_hranice', cutoffs, freeze='B2', delta_columns=('our_margin',))
    write_report_sheet(wb, 'Legenda_role', flag_legend, freeze='A2')
    out_path = save_report_workbook(wb, out_path)

    print(f'wrote {out_path.name}: {len(rows)} roster spot(s) for week {week}; best projected lineup {best_proj} vs top-5 cutoff target {target}')


def main() -> None:
    parser = argparse.ArgumentParser(description='Week focus sheet: our roster, matchup context and what to watch, one week.')
    parser.add_argument('--week', type=int, default=None, help='NFL week (default: ESPN current week)')
    args = parser.parse_args()
    run(args.week)


if __name__ == '__main__':
    main()

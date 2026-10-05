"""Analytic report (not ETL): our weekly CTP methodology applied to EVERY player ESPN tracks for
one NFL week — rostered anywhere in the league, on waivers, or a free agent — with the total
broken into six pieces (receiving/rushing TD points, receiving/rushing yardage points, return
points, other — mainly QB passing+turnovers plus fumbles) instead of one opaque number.

Wider population than 4_scoring_calc_league_w_<week>.xlsx/week_ctp_current on purpose (2026-09-26
request): that ETL tab stays scoped to league lineups only (~150 players) because
run_analyze_week_review.py's own CTP computation depends on that scope — this report independently
recomputes the same core methodology over the FULL pool_proj_current population instead (~430+),
see support_scoring_prediction.py's own docstring.

No actuals sheet here by design — this is a PREDICTION-only view (see run_analyze_scoring_analysis.
py for the actuals counterpart, split out 2026-09-26). A second sheet, week_factors, is an
EXPERIMENTAL heuristic attempt at explaining WHY w_ctp differs from a player's season pace
(injury status, opponent strength — overall and position-specific, game-script, teammate role
trend) — see support_week_factors.py's own docstring for the important caveat that its
coefficients are assumed, not fitted to this league's own history.

Built entirely from data already on disk (run run_refresh_all.py first):
  - 2_proj_espn_global_w_NN.xlsx/pool_proj_current + market_lines_current
  - 4_scoring_calc_league_y.xlsx/league_scoring_rules, ctp_our_league (season CTP)
  - 1_stats_nflverse_global_y_<season>.xlsx/team_stats, player_stats_weekly, game_results, player_usage_weekly

Output: A_scoring_prediction_w_NN.xlsx at the repo root — Prediction, week_factors. Always
overwritten. The 'A_' prefix (added 2026-09-26) marks every polished analytical report in this
project, as opposed to the raw numbered ETL workbooks (1_/2_/3_/4_/5_) — see FANTASY.md §5.

Usage:
    python run_analyze_scoring_prediction.py              # ESPN's current week
    python run_analyze_scoring_prediction.py --week 3
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import openpyxl
from espn_api.football import League

from support_report_excel import read_optional_tab, save_report_workbook, week_rows, write_report_sheet
from support_schema import get_league_config
from support_scoring_prediction import build_prediction_rows
from support_sources import get_espn_credentials
from support_week_factors import (
    build_week_factors_rows, compute_position_dvp_zscores, compute_recent_actual_rates, compute_team_defense_zscores,
    compute_team_run_pass_zscores,
)
from support_week_review import scoring_context_from_rules
from support_workbook_io import read_tab, workbook_path

BASE_DIR = Path(__file__).resolve().parent.parent


def weeks_on_disk() -> list:
    weeks = []
    for path in BASE_DIR.glob('2_proj_espn_global_w_*.xlsx'):
        match = re.search(r'_w_(\d+)\.xlsx$', path.name)
        if match:
            weeks.append(int(match.group(1)))
    return sorted(weeks)


def _default_week() -> int | None:
    """ESPN's own current week when credentials are available (matches run_analyze_week_focus.py
    — pool_proj_current holds current+next week, and 'the latest one on disk' would otherwise
    pick next week over the one actually being played, see 2026-09-26). Falls back to the latest
    week on disk so this report still works with no auth at all, if it ever needs to."""
    swid, espn_s2 = get_espn_credentials()
    if swid and espn_s2:
        league_config = get_league_config()
        league = League(league_id=league_config['league_id'], year=league_config['season'], espn_s2=espn_s2, swid=swid)
        return league.current_week
    weeks = weeks_on_disk()
    return max(weeks) if weeks else None


def run(requested_week: int | None) -> None:
    week = requested_week if requested_week is not None else _default_week()
    if week is None:
        print('no 2_proj_espn_global_w_*.xlsx on disk — run run_fetch_week_proj.py first')
        return

    proj_path = BASE_DIR / f'2_proj_espn_global_w_{week:02d}.xlsx'
    pool_proj = read_optional_tab(proj_path, 'proj_espn_week', 'pool_proj_current')
    if len(pool_proj) == 0:
        print(f'{proj_path.name} has no pool_proj_current — run run_fetch_week_proj.py --week {week} first')
        return

    scoring_context = scoring_context_from_rules(read_tab(workbook_path(BASE_DIR, '4_scoring_calc_league_y'), 'league_scoring_rules'))
    rows = build_prediction_rows(pool_proj, scoring_context)
    player_ids = rows.pop('player_id')

    league_config = get_league_config()
    season = league_config['season']
    ctp_season_by_id = dict(zip(
        read_tab(workbook_path(BASE_DIR, '4_scoring_calc_league_y'), 'ctp_our_league')['player_id'].astype(str),
        read_tab(workbook_path(BASE_DIR, '4_scoring_calc_league_y'), 'ctp_our_league')['ctp'],
    ))
    team_stats = read_optional_tab(BASE_DIR / f'1_stats_nflverse_global_y_{season}.xlsx', 'stats_nflverse_year', 'team_stats')
    player_stats_weekly = read_optional_tab(BASE_DIR / f'1_stats_nflverse_global_y_{season}.xlsx', 'stats_nflverse_year', 'player_stats_weekly')
    game_results = read_optional_tab(BASE_DIR / f'1_stats_nflverse_global_y_{season}.xlsx', 'stats_nflverse_year', 'game_results')
    usage = read_optional_tab(BASE_DIR / f'1_stats_nflverse_global_y_{season}.xlsx', 'stats_nflverse_year', 'player_usage_weekly')
    market_lines = read_optional_tab(proj_path, 'proj_espn_week', 'market_lines_current')

    defense_zscores = compute_team_defense_zscores(team_stats)
    dvp_zscores = compute_position_dvp_zscores(player_stats_weekly, game_results)
    run_pass_zscores = compute_team_run_pass_zscores(player_stats_weekly)
    recent_actual_rates = compute_recent_actual_rates(player_stats_weekly)
    factors_rows = build_week_factors_rows(
        rows.assign(player_id=player_ids), ctp_season_by_id, defense_zscores, dvp_zscores,
        market_lines, week_rows(usage, week - 2), week_rows(usage, week - 1),
        run_pass_zscores, recent_actual_rates,
    )

    out_path = BASE_DIR / f'A_scoring_prediction_w_{week:02d}.xlsx'
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    write_report_sheet(wb, 'Prediction', rows, freeze='D2')
    write_report_sheet(wb, 'week_factors', factors_rows, freeze='E2')
    out_path = save_report_workbook(wb, out_path)

    print(f'wrote {out_path.name}: {len(rows)} players predicted, {len(factors_rows)} offense factor rows, for week {week}')


def main() -> None:
    parser = argparse.ArgumentParser(description='Weekly CTP prediction for the whole ESPN player pool, broken down by scoring category, plus an experimental week_factors sheet.')
    parser.add_argument('--week', type=int, default=None, help='NFL week (default: latest week with a proj file on disk)')
    args = parser.parse_args()
    run(args.week)


if __name__ == '__main__':
    main()

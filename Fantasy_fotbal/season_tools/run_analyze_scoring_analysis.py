"""Analytic report (not ETL): the real, already-scored week — split out of A_scoring_prediction_w_
<week>.xlsx (2026-09-26 request) so a "prediction" sheet never also carries actuals. Reads
4_scoring_calc_league_w_<week>.xlsx/week_actual_calc as-is (same category breakdown: pts_yardage/
pts_td/pts_bonus/pts_turnover/pts_return/pts_kicking/pts_dst/pts_other — that ETL tab already had
its own breakdown, unlike week_ctp_current, so there was nothing to re-decompose here) and applies
the same polish as the prediction report: drop player_id/week, add opponent, 'team' moved to the
end with a Free Agent/Waiver label for anyone unowned.

This tab is legitimately EMPTY until that week's games are actually played — not a bug (confirmed
2026-09-26: week 3's games hadn't kicked off yet when this was written). Run run_build_week_actual_
score.py after the week's games finish, then re-run this.

Output: A_scoring_analysis_w_NN.xlsx at the repo root, one sheet ("Analysis"). Always overwritten.

Usage:
    python run_analyze_scoring_analysis.py              # ESPN's current week
    python run_analyze_scoring_analysis.py --week 3
"""
from __future__ import annotations

import argparse
from pathlib import Path

import openpyxl
from espn_api.football import League

from support_report_excel import read_optional_tab, save_report_workbook, write_report_sheet
from support_schema import get_league_config
from support_scoring_analysis import build_analysis_rows
from support_sources import get_espn_credentials

BASE_DIR = Path(__file__).resolve().parent.parent


def _context_by_id(week: int) -> dict:
    stats = read_optional_tab(BASE_DIR / f'1_stats_espn_global_w_{week:02d}.xlsx', 'stats_espn_week', 'week_stats_current')
    if len(stats) == 0:
        return {}
    return {
        str(row['player_id']): {'opponent': row.get('opponent'), 'espn_status': row.get('espn_status')}
        for row in stats.to_dict('records')
    }


def run(requested_week: int | None) -> None:
    league_config = get_league_config()
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return
    week = requested_week
    if week is None:
        league = League(league_id=league_config['league_id'], year=league_config['season'], espn_s2=espn_s2, swid=swid)
        week = league.current_week

    calc_path = BASE_DIR / f'4_scoring_calc_league_w_{week:02d}.xlsx'
    week_actual_calc = read_optional_tab(calc_path, 'scoring_calc_week', 'week_actual_calc')
    if len(week_actual_calc) == 0:
        print(f'{calc_path.name}/week_actual_calc is empty (week {week} not played yet, or run_build_week_actual_score.py not run) — writing an empty report')

    rows = build_analysis_rows(week_actual_calc, _context_by_id(week))

    out_path = BASE_DIR / f'A_scoring_analysis_w_{week:02d}.xlsx'
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    write_report_sheet(wb, 'Analysis', rows, freeze='D2')
    out_path = save_report_workbook(wb, out_path)

    print(f'wrote {out_path.name}: {len(rows)} scored player(s) for week {week}')


def main() -> None:
    parser = argparse.ArgumentParser(description='Real, already-scored week — the actuals counterpart to A_scoring_prediction.')
    parser.add_argument('--week', type=int, default=None, help='NFL week (default: ESPN current week)')
    args = parser.parse_args()
    run(args.week)


if __name__ == '__main__':
    main()

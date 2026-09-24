"""Entry point — level 4 (scoring), 'calc'/'league': OUR score of the real week, into
4_scoring_calc_league_w_<week>.xlsx/week_actual_calc.

Reads 1_stats_espn_global_w_<week>.xlsx/week_stats_current (run_fetch_week_stats.py first),
scores every raw_stats_json line with this league's live scoring items
(support_league_scoring_model.py — exact, bonuses and D/ST bands included) and reconciles each
player against ESPN's own actual total (4_scoring_external_league_w_<week>.xlsx/
week_actual_current). Anything other than MATCHES_ESPN is printed: a genuine mismatch means
either a rule changed or ESPN is scoring something this model doesn't know about.

Default weeks: every week that has a 1_stats_espn_global_w_<week>.xlsx on disk (no network
except the one scoring-rules pull, so recomputing all of them is cheap). --week N for one.

Usage:
    python run_build_week_actual_score.py
    python run_build_week_actual_score.py --week 1
"""
from __future__ import annotations

import argparse
from pathlib import Path

from support_league_scoring_model import build_scoring_table, build_week_actual_calc_rows
from support_schema import get_league_config
from support_sources import fetch_espn_league_scoring_items, get_espn_credentials, pulled_at_timestamp
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import create_workbook, ensure_tabs_exist, read_tab, replace_snapshot

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = 'scoring_calc_week'
CALC_FILE_PREFIX = '4_scoring_calc_league_w'
STATS_FILE_PREFIX = '1_stats_espn_global_w'
EXTERNAL_FILE_PREFIX = '4_scoring_external_league_w'


def weeks_on_disk() -> list:
    weeks = []
    for path in sorted(BASE_DIR.glob(f'{STATS_FILE_PREFIX}_*.xlsx')):
        suffix = path.stem.rsplit('_', 1)[-1]
        if suffix.isdigit():
            weeks.append(int(suffix))
    return weeks


def _espn_actual_pts_by_id(week: int) -> dict:
    path = BASE_DIR / f'{EXTERNAL_FILE_PREFIX}_{week:02d}.xlsx'
    if not path.exists():
        return {}
    ensure_tabs_exist(path, 'scoring_external_week')
    external = read_tab(path, 'week_actual_current')
    if len(external) == 0:
        return {}
    return dict(zip(external['player_id'].astype(str), external['espn_actual_pts']))


def run_week(week: int, scoring_table: dict, as_of_date: str) -> None:
    stats_path = BASE_DIR / f'{STATS_FILE_PREFIX}_{week:02d}.xlsx'
    if not stats_path.exists():
        print(f'{stats_path.name} does not exist — run run_fetch_week_stats.py first')
        return
    week_stats = read_tab(stats_path, 'week_stats_current')
    if len(week_stats) == 0:
        print(f'{stats_path.name}/week_stats_current is empty — nothing to score')
        return

    rows = build_week_actual_calc_rows(week_stats, _espn_actual_pts_by_id(week), scoring_table, as_of_date)
    findings = validate_dataframe(rows, WORKBOOK, 'week_actual_calc')
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    if has_blocking_errors(findings):
        print(f'week {week}: blocking errors found — aborting write')
        return

    calc_path = BASE_DIR / f'{CALC_FILE_PREFIX}_{week:02d}.xlsx'
    if not calc_path.exists():
        create_workbook(calc_path, WORKBOOK)
    else:
        ensure_tabs_exist(calc_path, WORKBOOK)
    written = replace_snapshot(calc_path, WORKBOOK, 'week_actual_calc', rows)

    quality_counts = rows['quality'].value_counts().to_dict()
    print(f'week {week}: wrote {written} scored line(s) to {calc_path.name}/week_actual_calc — {quality_counts}')
    mismatches = rows[rows['quality'] == 'DIFFERS_FROM_ESPN']
    for _, row in mismatches.head(10).iterrows():
        print(f"  DIFFERS: {row['player_name']} ({row['pos']}) ours {row['pts_total']} vs ESPN {row['espn_actual_pts']}")


def run(requested_week: int | None) -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return
    weeks = [requested_week] if requested_week is not None else weeks_on_disk()
    if not weeks:
        print('no 1_stats_espn_global_w_*.xlsx on disk — run run_fetch_week_stats.py first')
        return
    league_config = get_league_config()
    scoring_table = build_scoring_table(fetch_espn_league_scoring_items(league_config['league_id'], league_config['season'], swid, espn_s2))
    as_of_date = pulled_at_timestamp()[:10]
    for week in weeks:
        run_week(week, scoring_table, as_of_date)


def main() -> None:
    parser = argparse.ArgumentParser(description='Score actual week stats under this league rules and reconcile with ESPN.')
    parser.add_argument('--week', type=int, default=None, help='a single NFL week (default: every week on disk)')
    args = parser.parse_args()
    run(args.week)


if __name__ == '__main__':
    main()

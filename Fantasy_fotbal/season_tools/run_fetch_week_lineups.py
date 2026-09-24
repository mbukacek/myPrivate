"""Entry point — level 5 (roster/league meta): who each team started, and the head-to-head
schedule, into 5_roster_espn_league_y.xlsx.

  - starters_by_week: every roster spot of every team for a week (starters AND bench, is_starter
    flag) with ESPN's projected and actual points — from League.box_scores(week). A re-run
    replaces that week's rows only (a lineup can still change until each player's game locks);
    other weeks stay as they were.
  - matchup_schedule: the whole season's schedule in one pull, scores live during a week and
    final once ESPN names a winner.

Both tabs existed in the schema since the season toolchain was set up but were never written
by anything until 2026-09-14 — run_analyze_week_review.py is the first consumer.

Default weeks: current and previous (the previous week's final lineup is the one worth keeping
once ESPN moves on). --week N for one week.

Usage:
    python run_fetch_week_lineups.py
    python run_fetch_week_lineups.py --week 1
"""
from __future__ import annotations

import argparse
import warnings
from pathlib import Path

import pandas as pd
from espn_api.football import League

from support_schema import get_league_config
from support_sources import (
    default_week_window, fetch_espn_matchup_schedule, fetch_espn_week_lineups, get_espn_credentials, pulled_at_timestamp,
)
from support_transform import transform_espn_matchups_to_schedule, transform_espn_week_lineups_to_starters
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import ensure_tabs_exist, read_tab, replace_snapshot, workbook_path

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = '5_roster_espn_league_y'


def _passes_validation(rows, tab: str) -> bool:
    findings = validate_dataframe(rows, WORKBOOK, tab)
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    return not has_blocking_errors(findings)


def run_week(league_config: dict, swid: str, espn_s2: str, week: int, path: Path) -> None:
    raw = fetch_espn_week_lineups(league_config['league_id'], league_config['season'], swid, espn_s2, week)
    new_rows = transform_espn_week_lineups_to_starters(raw, pulled_at_timestamp())
    if len(new_rows) == 0:
        print(f'week {week}: no lineups returned — nothing to load')
        return
    existing = read_tab(path, 'starters_by_week')
    if len(existing) > 0:
        other_weeks = existing[pd.to_numeric(existing['week'], errors='coerce') != week]
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', FutureWarning)
            merged = pd.concat([other_weeks, new_rows], ignore_index=True)
    else:
        merged = new_rows
    if not _passes_validation(merged, 'starters_by_week'):
        print(f'week {week}: blocking errors in lineups — not written')
        return
    replace_snapshot(path, WORKBOOK, 'starters_by_week', merged)
    starters = int(sum(bool(value) for value in new_rows['is_starter']))
    print(f'week {week}: wrote {len(new_rows)} roster spot(s) ({starters} starters) to {path.name}/starters_by_week')


def run(requested_week: int | None) -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return
    league_config = get_league_config()
    league = League(league_id=league_config['league_id'], year=league_config['season'], espn_s2=espn_s2, swid=swid)
    path = workbook_path(BASE_DIR, WORKBOOK)
    ensure_tabs_exist(path, WORKBOOK)

    for week in default_week_window(league.current_week, requested_week, offsets=(-1, 0)):
        run_week(league_config, swid, espn_s2, week, path)

    schedule_rows = transform_espn_matchups_to_schedule(
        fetch_espn_matchup_schedule(league_config['league_id'], league_config['season'], swid, espn_s2), pulled_at_timestamp(),
    )
    if _passes_validation(schedule_rows, 'matchup_schedule'):
        written = replace_snapshot(path, WORKBOOK, 'matchup_schedule', schedule_rows)
        print(f'wrote {written} matchup(s) to {path.name}/matchup_schedule')


def main() -> None:
    parser = argparse.ArgumentParser(description='Fetch weekly lineups (starters + bench) and the matchup schedule.')
    parser.add_argument('--week', type=int, default=None, help='a single NFL week (default: current and previous week)')
    args = parser.parse_args()
    run(args.week)


if __name__ == '__main__':
    main()

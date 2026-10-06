"""Entry point — level 2 (performance predictions): ESPN's weekly projection of the WHOLE player pool for EVERY
remaining NFL week (the current week through week 18), as 2_proj_espn_global_w_<current week>.xlsx/pool_proj_future.

Why: the rest-of-season projection on A_player_card used to be annual CTP / 17 x games left — one number per game,
blind to the opponent. ESPN projects each future week with that week's opponent (0 / no row on a bye), already
scored under this league's rules (proj_fantasy_pts_published), so the sum over the weeks left is schedule-aware.
(ESPN's weekly numbers move only ~±10 % with the matchup — see the notes on A_player_card — but they also carry
near-term injury / role news.)

A full snapshot: every run replaces the tab (one row per player and week; the same columns as pool_proj_current).
The current and next week are ALSO kept, with their estimate history, by run_fetch_week_proj.py. Run by
run_refresh_all.py after that step; one ESPN call per week.

Usage:
    python run_fetch_future_proj.py
    python run_fetch_future_proj.py --last-week 18
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd
from espn_api.football import League

from support_schema import get_league_config
from support_sources import fetch_espn_week_player_pool, get_espn_credentials, pulled_at_timestamp
from support_transform import transform_espn_week_pool_to_proj
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import create_workbook, ensure_tabs_exist, replace_snapshot

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = 'proj_espn_week'
FILE_PREFIX = '2_proj_espn_global_w'
SOURCE_NAME = 'ESPN kona_player_info (statSourceId=1, weekly projection, every remaining week)'


def run(last_week: int) -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    league_config = get_league_config()
    league = League(league_id=league_config['league_id'], year=league_config['season'], espn_s2=espn_s2, swid=swid)
    current_week = league.current_week
    pulled_at = pulled_at_timestamp()
    frames = []
    for week in range(current_week, last_week + 1):
        raw_pool = fetch_espn_week_player_pool(league_config['league_id'], league_config['season'], swid, espn_s2, week)
        rows = transform_espn_week_pool_to_proj(raw_pool, SOURCE_NAME, pulled_at)
        print(f'week {week}: {len(rows)} projected player(s)')
        if len(rows):
            frames.append(rows)
    if not frames:
        print('ESPN has no projections for the remaining weeks — nothing to load')
        return
    future = pd.concat(frames, ignore_index=True)

    findings = validate_dataframe(future, WORKBOOK, 'pool_proj_future')
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    if has_blocking_errors(findings):
        print('blocking errors found — not written')
        return

    path = BASE_DIR / f'{FILE_PREFIX}_{current_week:02d}.xlsx'
    if not path.exists():
        create_workbook(path, WORKBOOK)
    else:
        ensure_tabs_exist(path, WORKBOOK)
    written = replace_snapshot(path, WORKBOOK, 'pool_proj_future', future)
    print(f'wrote {written} row(s) to {path.name}/pool_proj_future (weeks {current_week}-{last_week})')


def main() -> None:
    parser = argparse.ArgumentParser(description='Fetch the whole pool\'s ESPN projection for every remaining NFL week.')
    parser.add_argument('--last-week', type=int, default=18, help='last NFL week to fetch (default 18)')
    args = parser.parse_args()
    run(args.last_week)


if __name__ == '__main__':
    main()

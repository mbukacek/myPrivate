"""Entry point — NFL team-level betting lines (spread, over/under, implied team points) into
2_proj_espn_global_w_<week>.xlsx/market_lines_current + market_lines_log.

Deliberately independent of every other projection source in this project: the odds fetch itself
needs no ESPN fantasy-league auth at all (public site.api.espn.com scoreboard, no SWID/espn_s2),
and the underlying number is a sportsbook's market price (DraftKings, as embedded by ESPN as of
2026-09), not anyone's fantasy projection engine. Exists to cross-check pool_proj_current's own
player-level projections summed to a team total — see support_transform.
transform_espn_week_market_lines_to_current's docstring for the validation that motivated adding
this (2026-09-24 CzechMate session: DAL's player projections summed to 24.14, this source's
market-implied number was 24.5).

The current-week lookup still goes through the authenticated League object, same as every sibling
script, purely to know which week(s) to ask for — not because the odds themselves need it.

Usage:
    python run_fetch_market_lines.py
    python run_fetch_market_lines.py --week 3
"""
from __future__ import annotations

import argparse
from pathlib import Path

from espn_api.football import League

from support_schema import get_league_config
from support_sources import default_week_window, fetch_espn_week_market_lines, get_espn_credentials, pulled_at_timestamp
from support_transform import transform_espn_week_market_lines_to_current
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import write_current_and_changelog

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = 'proj_espn_week'
FILE_PREFIX = '2_proj_espn_global_w'
SOURCE_NAME = 'ESPN public scoreboard (site.api.espn.com, embedded sportsbook odds)'


def _passes_validation(rows, tab: str) -> bool:
    findings = validate_dataframe(rows, WORKBOOK, tab)
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    return not has_blocking_errors(findings)


def run_market_lines(season: int, week: int) -> None:
    raw = fetch_espn_week_market_lines(season, week)
    if len(raw) == 0:
        print(f'week {week}: no scoreboard events returned — nothing to load')
        return

    pulled_at = pulled_at_timestamp()
    rows = transform_espn_week_market_lines_to_current(raw, SOURCE_NAME, pulled_at)
    if not _passes_validation(rows, 'market_lines_current'):
        print(f'week {week}: blocking errors in market lines — not written')
        return

    path = BASE_DIR / f'{FILE_PREFIX}_{week:02d}.xlsx'
    written, logged = write_current_and_changelog(
        path, WORKBOOK, 'market_lines_current', 'market_lines_log', rows,
        key_cols=['nfl_team', 'week'], compare_cols=['team_spread', 'over_under', 'implied_team_points'],
    )
    print(f'week {week}: wrote {written} team line(s) to {path.name}/market_lines_current, logged {logged} changed line(s)')


def run(requested_week: int | None) -> None:
    league_config = get_league_config()
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    league = League(league_id=league_config['league_id'], year=league_config['season'], espn_s2=espn_s2, swid=swid)
    for week in default_week_window(league.current_week, requested_week, offsets=(0, 1)):
        run_market_lines(league_config['season'], week)


def main() -> None:
    parser = argparse.ArgumentParser(description='Fetch NFL team-level betting lines (spread/total/implied points).')
    parser.add_argument('--week', type=int, default=None, help='fetch lines for one week only (default: current + next)')
    args = parser.parse_args()
    run(args.week)


if __name__ == '__main__':
    main()

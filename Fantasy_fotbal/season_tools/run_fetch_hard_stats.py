"""Entry point — level 1 (hard stats): pull nflverse player stats, schedule, derived team stats
and weekly usage (snap shares, target share) into 1_stats_nflverse_global_y_<season>.xlsx.

One workbook per NFL season (1_stats_nflverse_global_y_2024.xlsx, _2025, _2026, ...), created on
first use.
The player_id crosswalk always uses the CURRENT fantasy league season (support_schema.get_league_config)
regardless of which historical --season is being loaded — a player's ESPN id doesn't change
depending on which year of stats we're pulling.

team_stats has no separate external source — it's derived (support_transform.compute_team_stats)
from the same player_stats_weekly this run just fetched plus the season's schedule, so it stays
in sync automatically rather than needing its own fetch/refresh cycle.

player_usage_weekly (added 2026-09-14) is the role context behind a boom/bust for
run_analyze_week_review.py; its player_id comes from nflverse's own players.csv crosswalk
(exact espn_id) before the name resolver. For the CURRENT season this script is re-run every
week by run_refresh_all.py — nflverse republishes the in-progress season's file after each game
day — while past seasons stay a one-time load.

Added 2026-11-03: injury_report_weekly (the official report incl. practice participation) and
depth_chart_current / depth_chart_changes (QB/RB/WR/TE + KR/PR/PK, rank changes since September),
both from nflverse; and a warning naming the team-weeks whose snap counts aren't published yet.

Vrstva 1 (static/historical data): a re-run overwrites each tab wholesale (replace_snapshot), it
does not append+dedup — a completed season's numbers don't change, but if nflverse ever issues a
retroactive correction, this is what actually picks it up (append+dedup would silently keep the
stale value forever, since the primary key would already exist).

Usage:
    python run_fetch_hard_stats.py --season 2024
"""
from __future__ import annotations

import argparse
import urllib.error
from pathlib import Path

from support_ids import build_player_index
from support_schema import get_league_config
import pandas as pd

from support_sources import (
    fetch_espn_player_pool, fetch_nflverse_depth_charts, fetch_nflverse_injuries, fetch_nflverse_player_stats,
    fetch_nflverse_players, fetch_nflverse_schedules, fetch_nflverse_snap_counts, get_espn_credentials, pulled_at_timestamp,
)
from support_transform import (
    compute_team_stats, missing_snap_team_weeks, transform_nflverse_depth_charts_to_changes,
    transform_nflverse_depth_charts_to_current, transform_nflverse_injuries_to_report,
    transform_nflverse_to_player_stats_weekly, transform_nflverse_to_player_usage_weekly, transform_schedules_to_game_results,
)
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import create_workbook, ensure_tabs_exist, replace_snapshot

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = 'stats_nflverse_year'
FILE_PREFIX = '1_stats_nflverse_global_y'
STATS_SOURCE_NAME = 'nflverse stats_player_week_<season>.csv'
SCHEDULE_SOURCE_NAME = 'nflverse schedules/games.csv'
TEAM_STATS_SOURCE_NAME = 'derived from player_stats_weekly + game_results'
USAGE_SOURCE_NAME = 'nflverse stats_player_week + snap_counts, players.csv crosswalk'
INJURIES_SOURCE_NAME = 'nflverse injuries_<season>.csv'
DEPTH_SOURCE_NAME = 'nflverse depth_charts_<season>.csv'


def _write_tab(path: Path, tab: str, normalized) -> None:
    findings = validate_dataframe(normalized, WORKBOOK, tab)
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    if has_blocking_errors(findings):
        print(f'blocking errors found for {tab} — aborting that write')
        return
    written = replace_snapshot(path, WORKBOOK, tab, normalized)
    print(f'wrote {written} row(s) to {path.name}/{tab}')


def _dedupe_player_weeks(rows, tab: str):
    """Two nflverse rows landing on one (player_id, week) — a name-resolver collision, or a
    placeholder id — would block the whole tab on the duplicate-key check; keep the first and
    say so instead."""
    duplicated = rows.duplicated(subset=['player_id', 'week'], keep='first')
    if duplicated.any():
        print(f"[warning] {tab}: dropped {int(duplicated.sum())} duplicate (player_id, week) row(s): {rows.loc[duplicated, 'player_name'].head(5).tolist()}")
    return rows[~duplicated]


def run(season: int) -> None:
    league_config = get_league_config()
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    pulled_at = pulled_at_timestamp()
    player_index = build_player_index(fetch_espn_player_pool(league_config['league_id'], league_config['season'], swid, espn_s2))
    raw_stats = fetch_nflverse_player_stats(season)
    if len(raw_stats) == 0:
        print(f'no nflverse rows for season {season} — nothing to load')
        return

    nflverse_players = fetch_nflverse_players()   # gsis_id -> espn_id crosswalk: exact ids before the name resolver
    player_stats_weekly = _dedupe_player_weeks(
        transform_nflverse_to_player_stats_weekly(raw_stats, player_index, STATS_SOURCE_NAME, pulled_at, nflverse_players), 'player_stats_weekly',
    )
    raw_schedules = fetch_nflverse_schedules(season)
    game_results = transform_schedules_to_game_results(raw_schedules, SCHEDULE_SOURCE_NAME, pulled_at)
    team_stats = compute_team_stats(player_stats_weekly, game_results, TEAM_STATS_SOURCE_NAME, pulled_at)

    path = BASE_DIR / f'{FILE_PREFIX}_{season}.xlsx'
    if not path.exists():
        create_workbook(path, WORKBOOK)
    else:
        ensure_tabs_exist(path, WORKBOOK)
    _write_tab(path, 'player_stats_weekly', player_stats_weekly)
    _write_tab(path, 'game_results', game_results)
    _write_tab(path, 'team_stats', team_stats)
    _write_injury_report(path, season, nflverse_players, pulled_at)
    _write_depth_charts(path, season, pulled_at)

    try:
        raw_snaps = fetch_nflverse_snap_counts(season)
    except urllib.error.HTTPError as error:
        print(f'no nflverse snap counts for {season} ({error}) — player_usage_weekly not written')
        return
    usage = transform_nflverse_to_player_usage_weekly(raw_stats, raw_snaps, nflverse_players, player_index, USAGE_SOURCE_NAME, pulled_at)
    _write_tab(path, 'player_usage_weekly', _dedupe_player_weeks(usage, 'player_usage_weekly'))
    for week, teams in pd.DataFrame(missing_snap_team_weeks(usage), columns=['week', 'team']).groupby('week')['team']:
        print(f"[warning] snap counts not published yet for week {week}: {', '.join(sorted(teams))} — offense_pct / st_pct empty "
              f'for them; re-run run_fetch_hard_stats.py --season {season} in a day or two (Pro Football Reference trails Monday games)')


def _write_injury_report(path: Path, season: int, nflverse_players, pulled_at: str) -> None:
    try:
        raw_injuries = fetch_nflverse_injuries(season)
    except urllib.error.HTTPError as error:
        print(f'no nflverse injury report for {season} ({error}) — injury_report_weekly not written')
        return
    _write_tab(path, 'injury_report_weekly', transform_nflverse_injuries_to_report(raw_injuries, nflverse_players, season, INJURIES_SOURCE_NAME, pulled_at))


def _write_depth_charts(path: Path, season: int, pulled_at: str) -> None:
    try:
        raw_depth = fetch_nflverse_depth_charts(season)
    except urllib.error.HTTPError as error:
        print(f'no nflverse depth charts for {season} ({error}) — depth_chart_current / depth_chart_changes not written')
        return
    if 'dt' not in raw_depth.columns:   # seasons before 2025 use nflverse's older weekly format
        print(f'nflverse depth charts for {season} are in the old weekly format — depth_chart_current / depth_chart_changes not written')
        return
    _write_tab(path, 'depth_chart_current', transform_nflverse_depth_charts_to_current(raw_depth, season, DEPTH_SOURCE_NAME, pulled_at))
    _write_tab(path, 'depth_chart_changes', transform_nflverse_depth_charts_to_changes(raw_depth, season, DEPTH_SOURCE_NAME, pulled_at))


def main() -> None:
    parser = argparse.ArgumentParser(description='Fetch nflverse weekly player stats for one season.')
    parser.add_argument('--season', type=int, required=True)
    args = parser.parse_args()
    run(args.season)


if __name__ == '__main__':
    main()

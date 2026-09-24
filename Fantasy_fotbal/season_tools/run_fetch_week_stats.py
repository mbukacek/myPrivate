"""Entry point — the REAL week: actual game stats (level 1) and ESPN's own league-scored actual
total (level 4, external/league) for every player in ESPN's pool, rostered or not.

Source: support_sources.fetch_espn_week_player_pool (kona_player_info, statSourceId=0). Per week:
  - 1_stats_espn_global_w_<week>.xlsx: week_stats_current (the latest pull) + week_stats_log
    (a row only when a player's raw stat line moved — mid-game pulls, ESPN's stat corrections).
  - 4_scoring_external_league_w_<week>.xlsx: week_actual_current + week_actual_log — ESPN's own
    total, the reference run_build_week_actual_score.py reconciles our score against.

Players whose game hasn't finished are written too, tagged by game_state (not_started /
in_progress / final), so a Sunday-evening run is safe; run again after Monday night (and once
more later in the week for stat corrections).

Default weeks: the league's current week and the one before it (ESPN moves current_week on
before a finished week's corrections stop). --week N fetches just that week.

Usage:
    python run_fetch_week_stats.py
    python run_fetch_week_stats.py --week 1
"""
from __future__ import annotations

import argparse
from pathlib import Path

from espn_api.football import League

from support_schema import get_league_config
from support_sources import default_week_window, fetch_espn_week_player_pool, get_espn_credentials, pulled_at_timestamp
from support_transform import transform_espn_week_pool_to_actual_score, transform_espn_week_pool_to_stats
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import write_current_and_changelog

BASE_DIR = Path(__file__).resolve().parent.parent
STATS_WORKBOOK = 'stats_espn_week'
STATS_FILE_PREFIX = '1_stats_espn_global_w'
SCORE_WORKBOOK = 'scoring_external_week'
SCORE_FILE_PREFIX = '4_scoring_external_league_w'
STATS_SOURCE_NAME = 'ESPN kona_player_info (statSourceId=0, actual stats)'
SCORE_SOURCE_NAME = "ESPN kona_player_info appliedTotal (actual, this league's own scoring)"


def _passes_validation(rows, workbook: str, tab: str) -> bool:
    findings = validate_dataframe(rows, workbook, tab)
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    return not has_blocking_errors(findings)


def run_week(league_config: dict, swid: str, espn_s2: str, week: int) -> None:
    raw_pool = fetch_espn_week_player_pool(league_config['league_id'], league_config['season'], swid, espn_s2, week)
    pulled_at = pulled_at_timestamp()

    stats_rows = transform_espn_week_pool_to_stats(raw_pool, STATS_SOURCE_NAME, pulled_at)
    if len(stats_rows) == 0:
        print(f'week {week}: no actual stats yet — nothing to load')
        return
    if not _passes_validation(stats_rows, STATS_WORKBOOK, 'week_stats_current'):
        print(f'week {week}: blocking errors in stats — aborting this week')
        return
    stats_path = BASE_DIR / f'{STATS_FILE_PREFIX}_{week:02d}.xlsx'
    written, logged = write_current_and_changelog(
        stats_path, STATS_WORKBOOK, 'week_stats_current', 'week_stats_log', stats_rows,
        key_cols=['player_id'], compare_cols=['raw_stats_json'],
    )
    game_states = stats_rows['game_state'].value_counts().to_dict()
    print(f'week {week}: wrote {written} stat line(s) to {stats_path.name} (game states {game_states}), logged {logged} changed')

    score_rows = transform_espn_week_pool_to_actual_score(raw_pool, SCORE_SOURCE_NAME, pulled_at)
    if not _passes_validation(score_rows, SCORE_WORKBOOK, 'week_actual_current'):
        print(f'week {week}: blocking errors in ESPN actual totals — not written')
        return
    score_path = BASE_DIR / f'{SCORE_FILE_PREFIX}_{week:02d}.xlsx'
    written, logged = write_current_and_changelog(
        score_path, SCORE_WORKBOOK, 'week_actual_current', 'week_actual_log', score_rows,
        key_cols=['player_id'], compare_cols=['espn_actual_pts'],
    )
    print(f'week {week}: wrote {written} ESPN actual total(s) to {score_path.name}, logged {logged} changed')


def run(requested_week: int | None) -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return
    league_config = get_league_config()
    league = League(league_id=league_config['league_id'], year=league_config['season'], espn_s2=espn_s2, swid=swid)
    for week in default_week_window(league.current_week, requested_week, offsets=(-1, 0)):
        run_week(league_config, swid, espn_s2, week)


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch actual week stats and ESPN's actual totals for the whole player pool.")
    parser.add_argument('--week', type=int, default=None, help='a single NFL week (default: current and previous week)')
    args = parser.parse_args()
    run(args.week)


if __name__ == '__main__':
    main()

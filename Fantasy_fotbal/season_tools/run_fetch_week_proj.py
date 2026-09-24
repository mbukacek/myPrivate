"""Entry point — weekly raw stat PROJECTIONS (level 2: performance predictions, not yet scored)
into 2_proj_espn_global_w_<week>.xlsx. Two independent parts:

1. Lineups (week_proj_current / week_proj_log) — the CURRENT week's box score breakdown for
   players in this league's lineups. This is the INPUT run_build_week_ctp.py needs for our own
   weekly CTP (4_scoring_calc_league_w_<week>.xlsx) — the same espn_api.League.box_scores(week)
   call run_fetch_week_score.py uses for the published total, keeping the raw categories instead
   of one number. See support_sources.fetch_espn_league_scored_week_projection for why only the
   current week is fetchable this way.

2. Whole pool (pool_proj_current / pool_proj_log, added 2026-09-14) — every rostered, waiver and
   free-agent player's projection (kona_player_info, statSourceId=1) for the current AND the next
   week. pool_proj_log is the ESTIMATE HISTORY: a row whenever a player's projection or injury
   status moved since the last logged pull. ESPN overwrites its projections in place (18 of 151
   rostered players moved >0.5 pt between 2026-09-09 and kickoff), so this log is the only record
   of what the estimate was at any given time — run_analyze_week_review.py reads the last row
   before each player's kickoff as "the last estimate". Running this regularly through the week
   (run_refresh_all.py does) is what makes that history dense enough to be useful.

Usage:
    python run_fetch_week_proj.py
    python run_fetch_week_proj.py --week 2        # whole-pool part for one week only
"""
from __future__ import annotations

import argparse
from pathlib import Path

from espn_api.football import League

from support_schema import get_league_config, get_stat_metric_columns
from support_sources import (
    default_week_window, fetch_espn_league_scored_week_projection, fetch_espn_week_player_pool,
    get_espn_credentials, pulled_at_timestamp,
)
from support_transform import transform_espn_week_pool_to_proj, transform_week_box_score_to_proj, transform_week_box_score_to_proj_log
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import (
    append_rows_if_changed, create_workbook, ensure_tabs_exist, next_log_id, upsert_snapshot, write_current_and_changelog,
)

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = 'proj_espn_week'
FILE_PREFIX = '2_proj_espn_global_w'
SOURCE_NAME = "ESPN league.box_scores (mMatchupScore, raw weekly breakdown)"
POOL_SOURCE_NAME = 'ESPN kona_player_info (statSourceId=1, weekly projection)'


def _passes_validation(rows, tab: str) -> bool:
    findings = validate_dataframe(rows, WORKBOOK, tab)
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    return not has_blocking_errors(findings)


def run_lineup_projection(league_config: dict, swid: str, espn_s2: str, week: int) -> None:
    raw = fetch_espn_league_scored_week_projection(league_config['league_id'], league_config['season'], swid, espn_s2, week)
    if len(raw) == 0:
        print(f'no box score data for week {week} — nothing to load')
        return

    pulled_at = pulled_at_timestamp()
    current_rows = transform_week_box_score_to_proj(raw, week, SOURCE_NAME, pulled_at)
    if not _passes_validation(current_rows, 'week_proj_current'):
        print('blocking errors found — aborting write')
        return

    path = BASE_DIR / f'{FILE_PREFIX}_{week:02d}.xlsx'
    if not path.exists():
        create_workbook(path, WORKBOOK)
    else:
        ensure_tabs_exist(path, WORKBOOK)

    written = upsert_snapshot(path, WORKBOOK, 'week_proj_current', current_rows, key_cols=['team', 'player_id'])
    start_id = next_log_id(path, 'week_proj_log')
    log_rows = transform_week_box_score_to_proj_log(raw, week, start_id, SOURCE_NAME, pulled_at)
    logged = append_rows_if_changed(
        path, WORKBOOK, 'week_proj_log', log_rows,
        key_cols=['team', 'player_id'], compare_cols=[f'proj_{m}' for m in get_stat_metric_columns()],
        order_col='pulled_at',
    )
    print(f'wrote {written} row(s) to {path.name}/week_proj_current, logged {logged} changed row(s) to week_proj_log')


def run_pool_projection(league_config: dict, swid: str, espn_s2: str, week: int) -> None:
    raw_pool = fetch_espn_week_player_pool(league_config['league_id'], league_config['season'], swid, espn_s2, week)
    pulled_at = pulled_at_timestamp()
    rows = transform_espn_week_pool_to_proj(raw_pool, POOL_SOURCE_NAME, pulled_at)
    if len(rows) == 0:
        print(f'week {week}: ESPN has no projections yet — nothing to load')
        return
    if not _passes_validation(rows, 'pool_proj_current'):
        print(f'week {week}: blocking errors in pool projections — not written')
        return
    path = BASE_DIR / f'{FILE_PREFIX}_{week:02d}.xlsx'
    written, logged = write_current_and_changelog(
        path, WORKBOOK, 'pool_proj_current', 'pool_proj_log', rows,
        key_cols=['player_id'], compare_cols=['raw_proj_json', 'proj_fantasy_pts_published', 'injury_status'],
    )
    print(f'week {week}: wrote {written} pool projection(s) to {path.name}/pool_proj_current, logged {logged} changed estimate(s)')


def run(requested_week: int | None) -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    league_config = get_league_config()
    league = League(league_id=league_config['league_id'], year=league_config['season'], espn_s2=espn_s2, swid=swid)
    if requested_week is None:
        run_lineup_projection(league_config, swid, espn_s2, league.current_week)
    for week in default_week_window(league.current_week, requested_week, offsets=(0, 1)):
        run_pool_projection(league_config, swid, espn_s2, week)


def main() -> None:
    parser = argparse.ArgumentParser(description='Fetch weekly raw stat projections (lineups + whole-pool estimate history).')
    parser.add_argument('--week', type=int, default=None, help='whole-pool projection for one week only (skips the lineup part)')
    args = parser.parse_args()
    run(args.week)


if __name__ == '__main__':
    main()

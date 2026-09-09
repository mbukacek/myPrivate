"""Entry point — pull this week's RAW per-player stat breakdown (level 2: performance
predictions, not yet scored) into 2_proj_espn_global_w_<week>.xlsx.

This is the INPUT run_build_week_ctp.py needs to compute our own weekly CTP
(4_scoring_calc_league_w_<week>.xlsx) — the same espn_api.League.box_scores(week) call already
used by run_fetch_week_score.py for the final published total
(4_scoring_external_league_w_<week>.xlsx), just keeping the raw stat categories (yards, TDs,
INTs, fumbles, ...) instead of collapsing them to one number. See support_sources.
fetch_espn_league_scored_week_projection's docstring for why only the CURRENT NFL week is ever
fetchable, and support_transform.transform_week_box_score_to_proj for the no-scaling mapping
(unlike the season version, this breakdown is already a single week's number, not a per-game rate).

One workbook per NFL week (same one-file-per-period split as every other '_w' workbook):
  - week_proj_current: this week's raw stat projection, one row per (team, player_id).
  - week_proj_log: the changelog — append_rows_if_changed, only grows when a re-pull actually
    changes a player's raw stats for the week.

Usage:
    python run_fetch_week_proj.py
"""
from __future__ import annotations

from pathlib import Path

from espn_api.football import League

from support_schema import get_league_config, get_stat_metric_columns
from support_sources import (
    fetch_espn_league_scored_week_projection, get_espn_credentials, pulled_at_timestamp,
)
from support_transform import transform_week_box_score_to_proj, transform_week_box_score_to_proj_log
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import append_rows_if_changed, create_workbook, ensure_tabs_exist, next_log_id, upsert_snapshot

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = 'proj_espn_week'
FILE_PREFIX = '2_proj_espn_global_w'
SOURCE_NAME = "ESPN league.box_scores (mMatchupScore, raw weekly breakdown)"


def run() -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    league_config = get_league_config()
    league = League(league_id=league_config['league_id'], year=league_config['season'], espn_s2=espn_s2, swid=swid)
    week = league.current_week

    raw = fetch_espn_league_scored_week_projection(league_config['league_id'], league_config['season'], swid, espn_s2, week)
    if len(raw) == 0:
        print(f'no box score data for week {week} — nothing to load')
        return

    pulled_at = pulled_at_timestamp()
    current_rows = transform_week_box_score_to_proj(raw, week, SOURCE_NAME, pulled_at)

    findings = validate_dataframe(current_rows, WORKBOOK, 'week_proj_current')
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    if has_blocking_errors(findings):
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


if __name__ == '__main__':
    run()

"""Entry point — pull this league's OWN league-scored weekly projection (not the generic
season-long "general score" everything else in this project reads) into a per-week workbook.

Why this exists: 2026-09-08's team_projection_check.xlsx comparison showed general_score_* (both
engine_json and espn_live) is ESPN's generic PPR default, never actually applying
league.settings.scoring_format — so it can't tell us whether our own weekly CTP
(4_scoring_calc_league_w_<week>.xlsx, run_build_week_ctp.py) is tracking reality or quietly
drifting. espn_api's League.box_scores(week) (the mMatchupScore view) turns out to be genuinely
scored under this league's real rules — verified by hand 2026-09-08 (DeVonta Smith, week 1: box
score 9.71 vs a manual non-PPR + this league's real 100-199-yard-game-bonus recompute of the same
raw breakdown = 9.70; the PPR reading of that same breakdown would have been 14.8). See
support_sources.fetch_espn_league_scored_week_projection's own docstring for the mechanics.

This is level 4 (scoring), 'external' (fetched, not calculated), 'league' (genuinely this
league's rules) — renamed 2026-09-09 from scoring_models_week_<NN>.xlsx once that split from the
old two-way 'calc'/'global' naming (see support_schema.py's module docstring for the full
convention). One workbook per NFL week (4_scoring_external_league_w_01.xlsx, _02, ... — same
one-file-per-period split as 1_stats_nflverse_global_y_<season>.xlsx), each week treated
independently:
  - week_score_current: this week's league-scored points, one row per (team, player_id).
  - week_score_log: the audit trail — append_rows_if_changed, so re-running this mid-week only
    adds a row when the league-scored number for a (team, player_id) actually moved. This is the
    "are we drifting from reality" watch this script exists for: run it repeatedly through the
    week and read week_score_log for the drift, not just week_score_current's latest snapshot.

Only the CURRENT NFL week is fetchable at all (see support_sources' own docstring on why) — this
script reads league.current_week itself rather than trust a caller-supplied --week, so there's no
way to accidentally write a mislabeled week's data.

Usage:
    python run_fetch_week_score.py
"""
from __future__ import annotations

from pathlib import Path

from espn_api.football import League

from support_schema import get_league_config
from support_sources import (
    fetch_espn_league_scored_week_projection, get_espn_credentials, pulled_at_timestamp,
)
from support_transform import transform_week_score_to_current, transform_week_score_to_log
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import append_rows_if_changed, create_workbook, ensure_tabs_exist, next_log_id, upsert_snapshot

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = 'scoring_external_week'
FILE_PREFIX = '4_scoring_external_league_w'
SOURCE_NAME = "ESPN league.box_scores (mMatchupScore, this league's own scoring)"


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
    current_rows = transform_week_score_to_current(raw, week, SOURCE_NAME, pulled_at)

    findings = validate_dataframe(current_rows, WORKBOOK, 'week_score_current')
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

    written = upsert_snapshot(path, WORKBOOK, 'week_score_current', current_rows, key_cols=['team', 'player_id'])
    start_id = next_log_id(path, 'week_score_log')
    log_rows = transform_week_score_to_log(raw, week, start_id, SOURCE_NAME, pulled_at)
    logged = append_rows_if_changed(
        path, WORKBOOK, 'week_score_log', log_rows,
        key_cols=['team', 'player_id'], compare_cols=['week_score_pts'], order_col='pulled_at',
    )
    print(f'wrote {written} row(s) to {path.name}/week_score_current, logged {logged} changed row(s) to week_score_log')


if __name__ == '__main__':
    run()

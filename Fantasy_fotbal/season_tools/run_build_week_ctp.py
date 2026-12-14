"""Entry point — level 4 (scoring), 'calc'/'league': recompute our OWN weekly CTP into
4_scoring_calc_league_w_<week>.xlsx.

Offense (QB/RB/WR/TE) comes from that week's raw stat projection
(2_proj_espn_global_w_<week>.xlsx/week_proj_current — run run_fetch_week_proj.py first),
deliberately simpler than the season model (support_offense_model.py) — see
support_week_ctp_model.py's own docstring for why (no threshold-game/long-TD/return bonus math at
single-game granularity).

K and D/ST (added 2026-09-09, closing a gap player_scoring_analysis.xlsx's Week1 sheet turned up
— both positions were blank) are scored separately, straight from a live box_scores(week) pull —
support_kicker_model.py (K) and support_week_dst_model.py (D/ST), each applying this league's
real point values to ESPN's own per-week raw breakdown. Not read from
2_proj_espn_global_w_<week>.xlsx: that file's schema only carries the 16 offense stat metrics,
none of which apply to a kicker or a defense.

The combined output is the number to compare against 4_scoring_external_league_w_<week>.xlsx (the
real per-league box-score total, run_fetch_week_score.py) to watch whether our methodology is
drifting from what ESPN itself computes under the same rules.

Usage:
    python run_build_week_ctp.py
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from espn_api.football import League

from support_kicker_model import build_points_by_abbr
from support_offense_model import fumble_points_per_lost, return_points_per_unit
from support_schema import get_league_config
from support_sources import (
    fetch_espn_league_scored_week_projection, fetch_espn_league_scoring_settings,
    get_espn_credentials, pulled_at_timestamp,
)
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import create_workbook, ensure_tabs_exist, read_tab, upsert_snapshot
from support_week_ctp_model import build_week_ctp_rows, build_week_kicker_dst_rows

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = 'scoring_calc_week'
PROJ_FILE_PREFIX = '2_proj_espn_global_w'
CTP_FILE_PREFIX = '4_scoring_calc_league_w'


def one_row_per_player(week_proj_current: pd.DataFrame, current_rosters: pd.DataFrame) -> pd.DataFrame:
    """week_proj_current lists a player once per fantasy team that had him in this scoring period — twice when he
    changed teams mid-week (2026-11-06: Jadarian Price dropped by us on waivers, picked up by Champa Bay after the
    Thursday game). The CTP is per player: keep the row of the team that holds him now, else the last one."""
    owner = current_rosters.assign(player_id=current_rosters['player_id'].astype(str)).set_index('player_id')['team']
    rows = week_proj_current.assign(_current=[owner.get(str(pid)) == team for pid, team in zip(week_proj_current['player_id'], week_proj_current['team'])])
    rows = rows.sort_values('_current').drop_duplicates(subset=['player_id'], keep='last')
    return rows.drop(columns='_current').sort_index()


def run() -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    league_config = get_league_config()
    league = League(league_id=league_config['league_id'], year=league_config['season'], espn_s2=espn_s2, swid=swid)
    week = league.current_week

    proj_path = BASE_DIR / f'{PROJ_FILE_PREFIX}_{week:02d}.xlsx'
    if not proj_path.exists():
        print(f'{proj_path.name} does not exist yet — run run_fetch_week_proj.py first. Aborting.')
        return
    week_proj_current = read_tab(proj_path, 'week_proj_current')
    if len(week_proj_current) == 0:
        print(f'{proj_path.name}/week_proj_current is empty — nothing to compute')
        return

    raw_scoring_settings = fetch_espn_league_scoring_settings(league_config['league_id'], league_config['season'], swid, espn_s2)
    fumble_point_value = fumble_points_per_lost(raw_scoring_settings)
    return_point_rates = return_points_per_unit(raw_scoring_settings)
    points_by_abbr = build_points_by_abbr(raw_scoring_settings)
    as_of_date = pulled_at_timestamp()[:10]

    current_rosters = read_tab(BASE_DIR / '5_roster_espn_league_y.xlsx', 'current_rosters')
    offense_rows = build_week_ctp_rows(one_row_per_player(week_proj_current, current_rosters), fumble_point_value, return_point_rates, as_of_date)

    # K/D-ST need the FULL raw breakdown (madeFieldGoalsFromUnder40, defensiveSacks, ...), which
    # 2_proj_espn_global_w_<week>.xlsx's offense-only schema doesn't carry — a second live pull,
    # same underlying box_scores(week) call run_fetch_week_score.py already makes.
    raw_week_scores = fetch_espn_league_scored_week_projection(league_config['league_id'], league_config['season'], swid, espn_s2, week)
    kicker_dst_rows = build_week_kicker_dst_rows(raw_week_scores, week, points_by_abbr, as_of_date, as_of_date)

    ctp_rows = pd.concat([offense_rows, kicker_dst_rows], ignore_index=True)

    findings = validate_dataframe(ctp_rows, WORKBOOK, 'week_ctp_current')
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    if has_blocking_errors(findings):
        print('blocking errors found — aborting write')
        return

    ctp_path = BASE_DIR / f'{CTP_FILE_PREFIX}_{week:02d}.xlsx'
    if not ctp_path.exists():
        create_workbook(ctp_path, WORKBOOK)
    else:
        ensure_tabs_exist(ctp_path, WORKBOOK)

    written = upsert_snapshot(ctp_path, WORKBOOK, 'week_ctp_current', ctp_rows, key_cols=['player_id'])
    print(f'wrote {written} row(s) to {ctp_path.name}/week_ctp_current')


if __name__ == '__main__':
    run()

"""Entry point — build a from-scratch kicker point model (no such model existed anywhere in this
project before). See support_kicker_model.py for the methodology.

Two outputs:
  1. 1_stats_nflverse_global_y_<history-season>.xlsx/kicker_stats_season — the raw historical stat
     line (nflverse), saved as a real file, not just held in memory for the projection step.
  2. 4_scoring_calc_league_y.xlsx/ctp_our_league — one row per K currently in our ESPN player pool
     (rostered or a free agent), quality K_HISTORICAL_MODEL or K_LEAGUE_AVERAGE_ESTIMATE.

Usage:
    python run_build_kicker_model.py
    python run_build_kicker_model.py --history-season 2023
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from support_ids import build_player_index
from support_kicker_model import (
    MIN_GAMES_FOR_PERSONAL_HISTORY, build_league_average_profile, build_points_by_abbr,
    compute_kicker_points, filter_players_with_current_team, project_kicker_season,
)
from support_schema import get_league_config
from support_sources import (
    fetch_espn_league_scoring_settings, fetch_espn_player_pool, fetch_nflverse_kicking_stats,
    get_espn_credentials, pulled_at_timestamp,
)
from support_transform import transform_nflverse_kicking_to_hard_stats
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import create_workbook, ensure_tabs_exist, replace_snapshot, upsert_snapshot, workbook_path

BASE_DIR = Path(__file__).resolve().parent.parent
HARD_STATS_WORKBOOK = 'stats_nflverse_year'
HARD_STATS_FILE_PREFIX = '1_stats_nflverse_global_y'
SCORING_WORKBOOK = '4_scoring_calc_league_y'
KICKING_SOURCE_NAME = 'nflverse player_stats_kicking.csv'


def _write_kicker_hard_stats(kicker_hard_stats: pd.DataFrame, history_season: int) -> None:
    path = BASE_DIR / f'{HARD_STATS_FILE_PREFIX}_{history_season}.xlsx'
    if not path.exists():
        create_workbook(path, HARD_STATS_WORKBOOK)
    else:
        ensure_tabs_exist(path, HARD_STATS_WORKBOOK)  # e.g. kicker_stats_season added after the file already existed
    findings = validate_dataframe(kicker_hard_stats, HARD_STATS_WORKBOOK, 'kicker_stats_season')
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    if has_blocking_errors(findings):
        print('blocking errors found for kicker_stats_season — aborting that write')
        return
    written = replace_snapshot(path, HARD_STATS_WORKBOOK, 'kicker_stats_season', kicker_hard_stats)
    print(f'wrote {written} row(s) to {path.name}/kicker_stats_season')


def _project_pool(kicker_pool: pd.DataFrame, kicker_hard_stats: pd.DataFrame, points_by_abbr: dict, history_season: int, as_of_date: str) -> pd.DataFrame:
    history_by_id = kicker_hard_stats.set_index('player_id')
    league_average = build_league_average_profile(kicker_hard_stats)

    rows = []
    for _, kicker in kicker_pool.iterrows():
        quality = 'K_LEAGUE_AVERAGE_ESTIMATE'
        projected = league_average
        if kicker['player_id'] in history_by_id.index:
            history_row = history_by_id.loc[kicker['player_id']]
            if isinstance(history_row, pd.DataFrame):  # duplicate ids shouldn't happen; guard anyway
                history_row = history_row.iloc[0]
            if history_row['games'] >= MIN_GAMES_FOR_PERSONAL_HISTORY:
                projected = project_kicker_season(history_row)
                quality = 'K_HISTORICAL_MODEL'

        points = round(compute_kicker_points(projected, points_by_abbr), 1)
        rows.append({
            'player_id': kicker['player_id'], 'player_name': kicker['full_name'], 'pos': 'K',
            'team': kicker['team'], 'season': str(get_league_config()['season']),
            'core': points, 'thr_bonus': 0.0, 'mat_bonus': 0.0, 'ctp_base': points,
            'delta_team_pct': 0.0, 'delta_sos_pct': 0.0, 'delta_usage_pct': 0.0, 'delta_manual': 0.0,
            'ctp': points, 'quality': quality,
            'source_data_as_of': f'{history_season} season (nflverse kicking stats)',
            'as_of_date': as_of_date,
        })
    return pd.DataFrame(rows)


def run(history_season: int) -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    league_config = get_league_config()
    pulled_at = pulled_at_timestamp()
    player_index = build_player_index(fetch_espn_player_pool(league_config['league_id'], league_config['season'], swid, espn_s2))

    raw_kicking = fetch_nflverse_kicking_stats(history_season)
    kicker_hard_stats = transform_nflverse_kicking_to_hard_stats(raw_kicking, player_index, KICKING_SOURCE_NAME, pulled_at)
    _write_kicker_hard_stats(kicker_hard_stats, history_season)

    raw_settings = fetch_espn_league_scoring_settings(league_config['league_id'], league_config['season'], swid, espn_s2)
    points_by_abbr = build_points_by_abbr(raw_settings)

    kicker_pool = filter_players_with_current_team(player_index[player_index['position'] == 'K'])
    kicker_pool = kicker_pool.drop_duplicates('player_id')
    ctp_rows = _project_pool(kicker_pool, kicker_hard_stats, points_by_abbr, history_season, pulled_at[:10])

    findings = validate_dataframe(ctp_rows, SCORING_WORKBOOK, 'ctp_our_league')
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    if has_blocking_errors(findings):
        print('blocking errors found for ctp_our_league — aborting that write')
        return
    scoring_path = workbook_path(BASE_DIR, SCORING_WORKBOOK)
    # upsert_snapshot, not replace_snapshot: run_update_ctp.py writes offense/D-ST rows into this
    # same tab separately — a wholesale replace from here would wipe those out.
    written = upsert_snapshot(scoring_path, SCORING_WORKBOOK, 'ctp_our_league', ctp_rows, key_cols=['player_id'])
    print(f'wrote {written} row(s) to {scoring_path.name}/ctp_our_league (kickers)')


def main() -> None:
    parser = argparse.ArgumentParser(description='Build a from-scratch kicker point model.')
    parser.add_argument('--history-season', type=int, default=2024, help='nflverse season to base the projection on')
    args = parser.parse_args()
    run(args.history_season)


if __name__ == '__main__':
    main()

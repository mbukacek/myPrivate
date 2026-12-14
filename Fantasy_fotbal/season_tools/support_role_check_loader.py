"""Reads everything support_role_check.py needs from disk, once, for any report that wants the
'declared vs real role' view (A_week_focus, A_free_agent_analysis, A_week_review). Kept apart from
the pure module so the logic stays testable without workbooks.

Inputs (all produced by run_refresh_all.py):
  - 4_scoring_calc_league_w_NN.xlsx/week_actual_calc, every week on disk: points split by source
  - 1_stats_nflverse_global_y_<season>.xlsx: player_usage_weekly (snaps, targets, WOPR, gsis_id),
    player_stats_weekly (league efficiency rates), depth_chart_current (declared roles)
  - 1_stats_nflverse_pbp_y_<season>.csv: who actually returned kicks/punts
  - 4_scoring_calc_league_y.xlsx/league_scoring_rules: point values for xFP
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from support_report_excel import read_optional_tab
from support_role_check import (
    build_league_rates, build_player_week_history, build_returns_by_player_week, build_team_return_volume, declared_roles,
    opportunity_point_values,
)
from support_workbook_io import read_tab, workbook_path

PBP_COLUMNS = ['week', 'play_type', 'posteam', 'defteam', 'kickoff_returner_player_id', 'punt_returner_player_id', 'return_yards']


def load_points_history(base_dir: Path) -> pd.DataFrame:
    frames = []
    for path in sorted(Path(base_dir).glob('4_scoring_calc_league_w_*.xlsx')):
        if path.stem.count('_') != 5:   # skip '<name>_<timestamp>.xlsx' fallback copies
            continue
        calc = read_optional_tab(path, 'scoring_calc_week', 'week_actual_calc')
        if len(calc):
            frames.append(calc[['player_id', 'week', 'pts_total', 'pts_td', 'pts_return', 'pts_yardage']])
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=['player_id', 'week', 'pts_total', 'pts_td', 'pts_return', 'pts_yardage'])


def load_role_context(base_dir: Path, season: int) -> dict:
    """{'history', 'declared', 'rates', 'point_values', 'cutoff_week'} — history covers every week
    on disk; callers cut it to the weeks before their target week (build_role_check_rows does)."""
    base_dir = Path(base_dir)
    stats_path = base_dir / f'1_stats_nflverse_global_y_{season}.xlsx'
    usage = read_optional_tab(stats_path, 'stats_nflverse_year', 'player_usage_weekly')
    player_stats = read_optional_tab(stats_path, 'stats_nflverse_year', 'player_stats_weekly')
    depth = read_optional_tab(stats_path, 'stats_nflverse_year', 'depth_chart_current')
    pbp_path = base_dir / f'1_stats_nflverse_pbp_y_{season}.csv'
    pbp = pd.read_csv(pbp_path, usecols=lambda c: c in PBP_COLUMNS, low_memory=False) if pbp_path.exists() else pd.DataFrame(columns=PBP_COLUMNS)
    if len(usage):
        usage = usage.assign(player_id=usage['player_id'].astype(str), gsis_id=usage['gsis_id'].astype(str))
    returns = build_returns_by_player_week(pbp)
    history = build_player_week_history(load_points_history(base_dir), usage, returns, build_team_return_volume(pbp))
    if len(player_stats):
        player_stats = player_stats[pd.to_numeric(player_stats['season'], errors='coerce') == season]
    rules = read_tab(workbook_path(base_dir, '4_scoring_calc_league_y'), 'league_scoring_rules')
    return {
        'history': history,
        'declared': declared_roles(depth),
        'rates': build_league_rates(player_stats, returns),
        'point_values': opportunity_point_values(rules),
    }

"""Our own weekly CTP (4_scoring_calc_league_w_<week>.xlsx) — deliberately simpler than the
season model (support_offense_model.py), confirmed 2026-09-09: no threshold-game/long-TD bonus
math here. That prior (fantasy_2026_inputs_v031.json's league_specific_model.
yardage_distribution.cv) was calibrated on SEASON-level variance; reusing that same cv at
single-game granularity would understate real game-to-game swinginess rather than adding a
genuinely better number. So this is fantasy_2026_engine_v031's core scoring
(score_qb_core/score_skill_core — yards/TDs/INTs/sacks, no bonus terms) plus this week's live
projected fumbles-lost AND return production (kickoff/punt return yards+TDs — added 2026-09-09
alongside the same fix in support_offense_model.py, after KaVontae Turpin's season CTP turned up
ignoring his return role entirely), both scored at this league's own real point values.

Input: 2_proj_espn_global_w_<week>.xlsx/week_proj_current rows (support_transform.
transform_week_box_score_to_proj's output — a raw per-category weekly breakdown, NOT scaled to a
season the way the espn_live season source is).

K and D/ST (added 2026-09-09, closing a gap player_scoring_analysis.xlsx's Week1 sheet turned up
— every kicker and D/ST was blank) are NOT offense and don't go through
build_week_ctp_rows/compute_week_core_pts at all: build_week_kicker_dst_rows scores them straight
from espn_api's own raw per-week breakdown (support_kicker_model.map_espn_week_breakdown_to_bands
+ compute_kicker_points for K, support_week_dst_model.compute_week_dst_points for D/ST), both
already using this league's real point values, no offense-style core formula involved.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'fantasy_2026_v2.1_sources'))
from fantasy_2026_engine_v031 import score_qb_core, score_skill_core  # noqa: E402

from support_kicker_model import compute_kicker_points, map_espn_week_breakdown_to_bands
from support_week_dst_model import compute_week_dst_points
from support_workbook_io import is_missing_value

OFFENSE_POSITIONS = ('QB', 'RB', 'WR', 'TE')


def _stat_or_zero(value) -> float:
    """A raw stat that's genuinely absent for this player should score as zero, never as NaN —
    see support_workbook_io.is_missing_value's own docstring for the real bug this guards
    against (confirmed 2026-09-09 via DeVonta Smith's proj_rush_yd)."""
    return 0.0 if is_missing_value(value) else float(value)


def compute_week_core_pts(week_proj_row: pd.Series) -> float:
    """fantasy_2026_engine_v031.score_qb_core/score_skill_core, fed by one week_proj_current row —
    same core formula the season model uses, just none of its bonus terms."""
    if week_proj_row['pos'] == 'QB':
        return score_qb_core({
            'pass_yd': _stat_or_zero(week_proj_row.get('proj_pass_yd')), 'pass_td': _stat_or_zero(week_proj_row.get('proj_pass_td')),
            'int': _stat_or_zero(week_proj_row.get('proj_interceptions')), 'sacks': _stat_or_zero(week_proj_row.get('proj_sacks')),
            'rush_yd': _stat_or_zero(week_proj_row.get('proj_rush_yd')), 'rush_td': _stat_or_zero(week_proj_row.get('proj_rush_td')),
        })
    return score_skill_core({
        'rush_yd': _stat_or_zero(week_proj_row.get('proj_rush_yd')), 'rec_yd': _stat_or_zero(week_proj_row.get('proj_rec_yd')),
        'rush_td': _stat_or_zero(week_proj_row.get('proj_rush_td')), 'rec_td': _stat_or_zero(week_proj_row.get('proj_rec_td')),
    })


def build_week_ctp_rows(week_proj_current: pd.DataFrame, fumble_point_value: float, return_point_rates: tuple, as_of_date: str) -> pd.DataFrame:
    """week_proj_current (offense positions only — D/ST and K aren't part of this model, same
    scope decision as the season live switch, see run_update_ctp.py) -> week_ctp_current rows."""
    offense = week_proj_current[week_proj_current['pos'].isin(OFFENSE_POSITIONS)]
    return_yd_rate, return_td_rate = return_point_rates
    rows = []
    for _, row in offense.iterrows():
        week_core = round(compute_week_core_pts(row), 2)
        fumbles_lost = _stat_or_zero(row.get('proj_fumbles_lost'))
        week_fumble_pts = round(fumbles_lost * fumble_point_value, 2)
        return_yd = _stat_or_zero(row.get('proj_return_yd'))
        return_td = _stat_or_zero(row.get('proj_return_td'))
        week_return_pts = round(return_yd * return_yd_rate + return_td * return_td_rate, 2)
        rows.append({
            'player_id': row['player_id'], 'player_name': row['player_name'], 'pos': row['pos'],
            'team': row['team'], 'nfl_team': row['nfl_team'], 'week': row['week'],
            'week_core': week_core, 'week_fumble_pts': week_fumble_pts, 'week_return_pts': week_return_pts,
            'week_ctp': round(week_core + week_fumble_pts + week_return_pts, 2),
            'quality': 'WEEK_CTP_CORE_ONLY',
            'source_data_as_of': row['source_data_as_of'], 'as_of_date': as_of_date,
        })
    return pd.DataFrame(rows)


def build_week_kicker_dst_rows(raw_week_scores: pd.DataFrame, week: int, points_by_abbr: dict, source_data_as_of: str, as_of_date: str) -> pd.DataFrame:
    """raw_week_scores: support_sources.fetch_espn_league_scored_week_projection's raw output
    (identifying fields plus the FULL flattened weekly projected_breakdown for every position,
    not narrowed to the 16 offense metrics the way 2_proj_espn_global_w_<week>.xlsx's
    transform_week_box_score_to_proj is — that raw shape has no 'week' column of its own, hence
    it's passed in here rather than read off each row) -> week_ctp_current rows for K and D/ST only.
    """
    rows = []
    for _, row in raw_week_scores[raw_week_scores['pos'].isin(('K', 'D/ST'))].iterrows():
        breakdown = row.to_dict()
        if row['pos'] == 'K':
            week_pts = compute_kicker_points(map_espn_week_breakdown_to_bands(breakdown), points_by_abbr)
            quality = 'WEEK_K_ESPN_BREAKDOWN'
        else:
            week_pts = compute_week_dst_points(breakdown, points_by_abbr)
            quality = 'WEEK_DST_ESPN_BREAKDOWN'
        week_pts = round(week_pts, 2)
        rows.append({
            'player_id': row['player_id'], 'player_name': row['player_name'], 'pos': row['pos'],
            'team': row['team'], 'nfl_team': row['nfl_team'], 'week': week,
            'week_core': week_pts, 'week_fumble_pts': 0.0, 'week_return_pts': 0.0, 'week_ctp': week_pts,
            'quality': quality, 'source_data_as_of': source_data_as_of, 'as_of_date': as_of_date,
        })
    return pd.DataFrame(rows)

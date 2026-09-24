"""Exact league scoring of any raw ESPN stat line — real game stats or a projection — computed the
same way ESPN itself computes this league's points.

ESPN's league settings (mSettings view, scoringSettings.scoringItems) are a list of
(statId, points, pointsOverrides) items: a player's total is sum(stat value x points) over every
statId the league scores, with pointsOverrides['16'] replacing `points` for a D/ST (lineup slot
16). Bonuses need no modelling: ESPN already publishes them as their own statIds
(passing300To399YardGame, receiving40PlusYardTD, the D/ST points/yards-allowed bands, ...).

Verified 2026-09-14 against ESPN's own appliedTotal for week 1: 465/465 actual stat lines and
469/469 projections agree within 0.05 once the D/ST override is applied (without it, every D/ST
was off by up to 14.5 — the points/yards-allowed bands are worth 0 to anyone but a D/ST).
espn_api's League.settings.scoring_format can't be used for this: it folds the D/ST override
into one flat per-statId number for every position.

Deliberately NOT a replacement for support_week_ctp_model.py: that module is our own projection
METHODOLOGY (core scoring of a stat projection, no bonuses at single-game granularity). This one
is plain arithmetic on a finished stat line — exact for actuals, and for a projection it simply
reproduces ESPN's own projected total.
"""
from __future__ import annotations

import json

import pandas as pd

from support_workbook_io import is_missing_value

DST_POSITION = 'D/ST'


def get_point_categories() -> list:
    return ['yardage', 'td', 'bonus', 'turnover', 'return', 'kicking', 'dst', 'other']


def stat_category(stat_id: int) -> str:
    """Which point bucket a scored statId belongs to — only explains WHERE a total came from (the
    week review's TD-heavy / return-points flags), never changes the total itself."""
    if stat_id in (3, 24, 42):
        return 'yardage'
    elif stat_id in (4, 25, 43):
        return 'td'
    elif stat_id in (15, 16, 17, 18, 35, 36, 37, 38, 45, 46, 56, 57):
        return 'bonus'
    elif stat_id in (20, 64, 72):
        return 'turnover'
    elif stat_id in (101, 102, 114, 115):
        return 'return'
    elif 74 <= stat_id <= 88 or 198 <= stat_id <= 203:
        return 'kicking'
    elif 89 <= stat_id <= 136:
        return 'dst'
    else:
        return 'other'


def build_scoring_table(scoring_items: pd.DataFrame) -> dict:
    """support_sources.fetch_espn_league_scoring_items rows -> {stat_id: (points, points_dst)}."""
    return {
        int(row['stat_id']): (float(row['points']), float(row['points_dst']))
        for _, row in scoring_items.iterrows()
    }


def score_stat_line(stats_by_id: dict, pos: str, scoring_table: dict) -> dict:
    """One raw stat line ({statId: value}, string or int keys) -> {'pts_total', 'pts_<category>'...}
    under this league's rules. StatIds the league doesn't score are ignored."""
    by_category = {category: 0.0 for category in get_point_categories()}
    for stat_id, value in stats_by_id.items():
        stat_id = int(stat_id)
        if stat_id not in scoring_table or is_missing_value(value):
            continue
        points, points_dst = scoring_table[stat_id]
        rate = points_dst if pos == DST_POSITION else points
        by_category[stat_category(stat_id)] += float(value) * rate
    result = {'pts_total': round(sum(by_category.values()), 2)}
    for category, points in by_category.items():
        result[f'pts_{category}'] = round(points, 2)
    return result


def parse_stat_json(value) -> dict:
    """A raw_stats_json / raw_proj_json cell -> {statId: value}; an empty cell is an empty line."""
    if isinstance(value, str) and value:
        return json.loads(value)
    return {}


def build_week_actual_calc_rows(week_stats_current: pd.DataFrame, espn_actual_pts_by_id: dict, scoring_table: dict, as_of_date: str, tolerance: float = 0.05) -> pd.DataFrame:
    """1_stats_espn_global_w_<week>.xlsx/week_stats_current rows -> week_actual_calc rows, each
    reconciled against ESPN's own actual total for the same player (quality MATCHES_ESPN /
    DIFFERS_FROM_ESPN / NO_ESPN_TOTAL)."""
    rows = []
    for _, stats_row in week_stats_current.iterrows():
        player_id = str(stats_row['player_id'])
        scored = score_stat_line(parse_stat_json(stats_row['raw_stats_json']), stats_row['pos'], scoring_table)
        espn_pts = espn_actual_pts_by_id.get(player_id)
        if is_missing_value(espn_pts):
            diff, quality = None, 'NO_ESPN_TOTAL'
        else:
            diff = round(scored['pts_total'] - float(espn_pts), 2)
            quality = 'MATCHES_ESPN' if abs(diff) <= tolerance else 'DIFFERS_FROM_ESPN'
        rows.append({
            'player_id': player_id, 'player_name': stats_row['player_name'], 'pos': stats_row['pos'],
            'nfl_team': stats_row['nfl_team'], 'fantasy_team': stats_row['fantasy_team'], 'week': stats_row['week'],
            'game_state': stats_row['game_state'], **scored,
            'espn_actual_pts': espn_pts, 'diff_vs_espn': diff, 'quality': quality,
            'source_data_as_of': stats_row['source_data_as_of'], 'as_of_date': as_of_date,
        })
    return pd.DataFrame(rows)

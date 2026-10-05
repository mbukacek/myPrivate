"""Scoring prediction — the pure logic behind run_analyze_scoring_prediction.py: our weekly CTP
methodology applied to the WHOLE ESPN player pool (rostered, waivers and free agents alike, ~430+
players — not just the ~150 in a league lineup that 4_scoring_calc_league_w_<week>.xlsx/
week_ctp_current covers), with the single core/week_ctp total broken out into the six pieces a
2026-09-26 request asked for: rec_TD_pts, run_TD_pts, rec_Y_pts, run_Y_pts, return_pt, other_pts.

Deliberately a SEPARATE computation from support_week_ctp_model.build_week_ctp_rows, not a
reuse of it: that function's caller (run_build_week_ctp.py) is scoped to week_proj_current
(lineup players only) on purpose — run_analyze_week_review.py's compute_our_week_ctp depends on
that scope staying rostered-only. Widening it to the whole pool belongs in this analytical report
instead, not in the core ETL tab other things already depend on.

decompose_offense_core isolates each additive term of fantasy_2026_engine_v031's score_qb_core/
score_skill_core by calling the SAME function with every other term zeroed — exact (both formulas
are linear in their inputs), and never duplicates their point-value constants, so a change to
those two functions can't silently drift out of sync with this breakdown.

Shares the yards-doubling workaround (canonical_yards) with support_week_focus.py rather than
duplicating it — see that module's own docstring for the espn_api PLAYER_STATS_MAP collision this
guards against.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'fantasy_2026_v2.1_sources'))
from fantasy_2026_engine_v031 import score_qb_core, score_skill_core  # noqa: E402

from support_kicker_model import compute_kicker_points, map_espn_week_breakdown_to_bands
from support_league_scoring_model import parse_stat_json
from support_transform import espn_stat_ids_to_names
from support_week_dst_model import compute_week_dst_points
from support_week_focus import RECEIVING_YARDS_CANONICAL_STAT_ID, RUSH_YARDS_CANONICAL_STAT_ID, canonical_yards
from support_workbook_io import is_missing_value

OFFENSE_POSITIONS = ('QB', 'RB', 'WR', 'TE')

_STATUS_LABEL = {'FREEAGENT': 'Free Agent', 'WAIVERS': 'Waiver'}


def get_report_columns() -> list:
    return [
        'player_name', 'pos', 'nfl_team', 'opponent', 'injury_status', 'week_ctp',
        'rec_TD_pts', 'run_TD_pts', 'rec_Y_pts', 'run_Y_pts', 'return_pt', 'other_pts',
        'source_data_as_of', 'team',
    ]


def _num(value) -> float:
    return 0.0 if is_missing_value(value) else float(value)


def team_or_market_label(fantasy_team, espn_status) -> str:
    """The owning fantasy team's name, or — for a player nobody rosters — a friendly label for
    which unowned pool they're sitting in ('Free Agent' / 'Waiver') instead of a blank cell."""
    if not is_missing_value(fantasy_team) and fantasy_team:
        return fantasy_team
    return _STATUS_LABEL.get(espn_status, espn_status or 'N/A')


def decompose_offense_core(pos: str, pass_yd, pass_td, interceptions, sacks, rush_yd, rush_td, rec_yd, rec_td) -> dict:
    """One offense player's projected raw stats -> {rec_TD_pts, run_TD_pts, rec_Y_pts, run_Y_pts,
    other_pts} (return_pt and fumbles are handled by the caller, not part of the core formula).
    QB: rushing shows up in run_Y_pts/run_TD_pts same as any other position (a rushing QB's
    ground game is real signal); passing yards/TDs minus INTs/sacks collapse into other_pts — this
    league's core formula has no separate passing bucket in the requested breakdown, so it's the
    natural catch-all for the one stat category unique to QBs. RB/WR/TE never touch pass_*, so
    other_pts is always 0 for them here (fumbles get added on top by the caller)."""
    if pos == 'QB':
        run_y = score_qb_core({'pass_yd': 0, 'pass_td': 0, 'int': 0, 'sacks': 0, 'rush_yd': rush_yd, 'rush_td': 0})
        run_td = score_qb_core({'pass_yd': 0, 'pass_td': 0, 'int': 0, 'sacks': 0, 'rush_yd': 0, 'rush_td': rush_td})
        other = score_qb_core({'pass_yd': pass_yd, 'pass_td': pass_td, 'int': interceptions, 'sacks': sacks, 'rush_yd': 0, 'rush_td': 0})
        return {'rec_TD_pts': 0.0, 'run_TD_pts': run_td, 'rec_Y_pts': 0.0, 'run_Y_pts': run_y, 'other_pts': other}
    run_y = score_skill_core({'rush_yd': rush_yd, 'rec_yd': 0, 'rush_td': 0, 'rec_td': 0})
    run_td = score_skill_core({'rush_yd': 0, 'rec_yd': 0, 'rush_td': rush_td, 'rec_td': 0})
    rec_y = score_skill_core({'rush_yd': 0, 'rec_yd': rec_yd, 'rush_td': 0, 'rec_td': 0})
    rec_td_pts = score_skill_core({'rush_yd': 0, 'rec_yd': 0, 'rush_td': 0, 'rec_td': rec_td})
    return {'rec_TD_pts': rec_td_pts, 'run_TD_pts': run_td, 'rec_Y_pts': rec_y, 'run_Y_pts': run_y, 'other_pts': 0.0}


def build_offense_row(row: dict, fumble_point_value: float, return_point_rates: tuple) -> dict:
    pos = row['pos']
    rush_yd = canonical_yards(row.get('raw_proj_json'), RUSH_YARDS_CANONICAL_STAT_ID, _num(row.get('proj_rush_yd')))
    rec_yd = canonical_yards(row.get('raw_proj_json'), RECEIVING_YARDS_CANONICAL_STAT_ID, _num(row.get('proj_rec_yd')))
    parts = decompose_offense_core(
        pos, _num(row.get('proj_pass_yd')), _num(row.get('proj_pass_td')),
        _num(row.get('proj_interceptions')), _num(row.get('proj_sacks')),
        rush_yd, _num(row.get('proj_rush_td')), rec_yd, _num(row.get('proj_rec_td')),
    )
    return_yd_rate, return_td_rate = return_point_rates
    fumble_pts = _num(row.get('proj_fumbles_lost')) * fumble_point_value
    parts['other_pts'] = parts['other_pts'] + fumble_pts
    return_pt = _num(row.get('proj_return_yd')) * return_yd_rate + _num(row.get('proj_return_td')) * return_td_rate
    return {**{k: round(v, 2) for k, v in parts.items()}, 'return_pt': round(return_pt, 2)}


def build_kicker_dst_row(row: dict, points_by_abbr: dict) -> dict:
    """K and D/ST don't have rush/rec yardage at all — their whole projected score collapses into
    other_pts (still reconciles: week_ctp = sum of every column exactly like offense rows)."""
    breakdown = espn_stat_ids_to_names(parse_stat_json(row.get('raw_proj_json')))
    if not breakdown:
        score = 0.0
    elif row['pos'] == 'K':
        score = compute_kicker_points(map_espn_week_breakdown_to_bands(breakdown), points_by_abbr)
    else:
        score = compute_week_dst_points(breakdown, points_by_abbr)
    return {'rec_TD_pts': 0.0, 'run_TD_pts': 0.0, 'rec_Y_pts': 0.0, 'run_Y_pts': 0.0, 'other_pts': round(score, 2), 'return_pt': 0.0}


def build_prediction_rows(pool_proj_current: pd.DataFrame, scoring_context: dict) -> pd.DataFrame:
    """pool_proj_current (2_proj_espn_global_w_<week>.xlsx, EVERY player ESPN tracks — rostered,
    waivers and free agents) -> one row per player, sorted by week_ctp descending."""
    fumble_point_value = scoring_context['fumble_point_value']
    return_point_rates = scoring_context['return_point_rates']
    points_by_abbr = scoring_context['points_by_abbr']

    rows = []
    for row in pool_proj_current.to_dict('records'):
        pos = row['pos']
        if pos in OFFENSE_POSITIONS:
            parts = build_offense_row(row, fumble_point_value, return_point_rates)
        elif pos in ('K', 'D/ST'):
            parts = build_kicker_dst_row(row, points_by_abbr)
        else:
            continue
        week_ctp = round(sum(parts.values()), 2)
        rows.append({
            'player_name': row['player_name'], 'pos': pos, 'nfl_team': row['nfl_team'], 'opponent': row.get('opponent'),
            'injury_status': row.get('injury_status'), 'week_ctp': week_ctp,
            **parts,
            'source_data_as_of': row.get('source_data_as_of'),
            'team': team_or_market_label(row.get('fantasy_team'), row.get('espn_status')),
            'player_id': str(row['player_id']),
        })

    # player_id rides along for run_analyze_scoring_prediction.py's own week_factors join (needs it
    # to look up season CTP / usage trend by player) — same "extra column the caller pops before
    # writing the visible sheet" pattern support_week_focus.py's own 'slate_day' column uses.
    table = pd.DataFrame(rows, columns=get_report_columns() + ['player_id'])
    if len(table) == 0:
        return table
    return table.sort_values('week_ctp', ascending=False).reset_index(drop=True)

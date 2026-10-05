"""Scoring analysis — the pure logic behind run_analyze_scoring_analysis.py: the same polish
support_scoring_prediction.py applies for the forward-looking view (drop player_id/week, add
opponent, 'team' moved to the end with a Free Agent/Waiver label for anyone unowned), applied
instead to 4_scoring_calc_league_w_<week>.xlsx/week_actual_calc — the REAL, already-played week
(2026-09-26 request: split out of A_scoring_prediction_w_<week>.xlsx into its own file, since a
"prediction" sheet shouldn't also carry actuals, and week_actual_calc is legitimately empty until
that week's games are actually played — see run_analyze_scoring_analysis.py's own docstring).
"""
from __future__ import annotations

import pandas as pd

from support_scoring_prediction import team_or_market_label


def get_report_columns() -> list:
    return [
        'player_name', 'pos', 'nfl_team', 'opponent', 'game_state', 'pts_total',
        'pts_yardage', 'pts_td', 'pts_bonus', 'pts_turnover', 'pts_return', 'pts_kicking', 'pts_dst', 'pts_other',
        'espn_actual_pts', 'diff_vs_espn', 'quality', 'source_data_as_of', 'team',
    ]


def build_analysis_rows(week_actual_calc: pd.DataFrame, context_by_id: dict) -> pd.DataFrame:
    """week_actual_calc rows (already scored, already reconciled with ESPN) -> the polished report
    shape. context_by_id: {player_id (str): {'opponent', 'espn_status'}} — week_actual_calc's own
    schema carries neither column (only 'fantasy_team', which alone can't tell a free agent from a
    waiver-wire player), so the caller looks both up from that same week's stats file, which does."""
    if len(week_actual_calc) == 0:
        return pd.DataFrame(columns=get_report_columns())

    rows = []
    for row in week_actual_calc.to_dict('records'):
        context = context_by_id.get(str(row['player_id']), {})
        rows.append({
            'player_name': row['player_name'], 'pos': row['pos'], 'nfl_team': row['nfl_team'],
            'opponent': context.get('opponent'), 'game_state': row.get('game_state'),
            'pts_total': row.get('pts_total'), 'pts_yardage': row.get('pts_yardage'), 'pts_td': row.get('pts_td'),
            'pts_bonus': row.get('pts_bonus'), 'pts_turnover': row.get('pts_turnover'), 'pts_return': row.get('pts_return'),
            'pts_kicking': row.get('pts_kicking'), 'pts_dst': row.get('pts_dst'), 'pts_other': row.get('pts_other'),
            'espn_actual_pts': row.get('espn_actual_pts'), 'diff_vs_espn': row.get('diff_vs_espn'), 'quality': row.get('quality'),
            'source_data_as_of': row.get('source_data_as_of'),
            'team': team_or_market_label(row.get('fantasy_team'), context.get('espn_status')),
        })
    table = pd.DataFrame(rows, columns=get_report_columns())
    return table.sort_values('pts_total', ascending=False).reset_index(drop=True)

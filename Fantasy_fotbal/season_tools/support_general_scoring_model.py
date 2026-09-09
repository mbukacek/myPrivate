"""Independently recomputes a fantasy point total under ESPN's well-known PUBLIC DEFAULT scoring
(PPR or non-PPR), straight from our own raw-stat predictions
(2_proj_all_global_y.xlsx/projections_current) — not fetched from anywhere, just this league's
own stat projections scored under a different, generic ruleset. Comparing this computed number
against 4_scoring_external_general_y.xlsx's already-downloaded total for the SAME source
validates both directions at once: that our raw stats agree with ESPN's, and that we have the
'general' ruleset right for that source.

Which ruleset actually matches which source is NOT the same for both, confirmed 2026-09-09 across
the full offense pool (median absolute error against each source's own published total):
  - engine_json (run_fetch_official_models.py --source engine_json): PPR — 0.7pt median error.
    Matches run_verify_official_model_scoring.py's 2026-09-08 finding for this exact source.
  - espn_live (run_fetch_official_models.py --source espn_live): NON-PPR — 1.5pt median error
    (PPR against this same source's stats is off by a 30pt median — not a rounding difference).
    This CORRECTS an assumption carried through this project's own docs/conversation up to
    2026-09-09 that both sources were "ESPN's generic PPR default" — only engine_json is; the
    live API's own generic total is evidently computed under ESPN's *standard* (non-PPR) default
    instead. Both remain "general" in the global/general/league sense (neither uses THIS
    league's actual rules), just under two different generic rulesets.
"""
from __future__ import annotations

import pandas as pd

from support_workbook_io import is_missing_value

# Points per unit for ESPN's public default scoring — deliberately NOT this league's own custom
# scoring (6pt passing TD, -1/sack, threshold bonuses). Metric names as they appear in
# support_schema.get_stat_metric_columns (looked up here with a 'proj_' prefix).
ESPN_DEFAULT_NON_PPR_POINTS_PER_UNIT = {
    'pass_yd': 1 / 25, 'pass_td': 4, 'interceptions': -2,
    'rush_yd': 1 / 10, 'rush_td': 6,
    'rec_yd': 1 / 10, 'rec_td': 6,
}
ESPN_DEFAULT_PPR_POINTS_PER_UNIT = {**ESPN_DEFAULT_NON_PPR_POINTS_PER_UNIT, 'rec': 1}


def _score_with_ruleset(projections_row: pd.Series, points_per_unit: dict) -> float:
    total = 0.0
    for metric, points in points_per_unit.items():
        value = projections_row.get(f'proj_{metric}')
        total += (0.0 if is_missing_value(value) else float(value)) * points
    return total


def score_general_ppr(projections_row: pd.Series) -> float:
    """One 2_proj_all_global_y.xlsx/projections_current row -> ESPN's public default PPR total —
    matches the engine_json source's own published total (see module docstring)."""
    return _score_with_ruleset(projections_row, ESPN_DEFAULT_PPR_POINTS_PER_UNIT)


def score_general_non_ppr(projections_row: pd.Series) -> float:
    """Same input shape, ESPN's public default NON-PPR total — matches the espn_live source's
    own published total (see module docstring)."""
    return _score_with_ruleset(projections_row, ESPN_DEFAULT_NON_PPR_POINTS_PER_UNIT)

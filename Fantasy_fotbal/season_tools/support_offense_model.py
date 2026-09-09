"""Feeds fantasy_2026_engine_v031's own scoring functions (score_qb_core/score_skill_core/
recompute_league_specific) with LIVE per-player raw-stat projections instead of the frozen
2026-08-30 fantasy_2026_inputs_v031.json snapshot — the CTP math itself is untouched (still the
project's tested oracle, see run_update_ctp.py's docstring for why that's reused rather than
re-derived), only its raw-stat inputs change.

Why the engine's 'league_specific' priors are carried forward, not refreshed, for MOST fields:
td40_exp/td50_exp/bonus_pts (long-TD rate) were calibrated once from sources outside ESPN's own
projection (a TD-share regression) — there is genuinely nothing live to refresh those WITH. They
stay pinned to the draft-day snapshot, keyed by player+team (fantasy_2026_engine_v031.player_key,
the same key the engine itself uses) so a traded/dropped/waiver-added player still finds their own
prior; a player outside that draft-day universe (rookie who went undrafted, deep waiver pickup)
gets zero rather than a guess.

Two exceptions, both refreshed live instead of carried forward:
  - fumbles_lost: ESPN's live breakdown publishes a genuine per-player projected lostFumbles
    count (support_sources.fetch_espn_player_projections), strictly better than the JSON's own
    residual-inference estimate — scored here at the league's OWN actual fumble-lost point value
    (never hardcoded).
  - return_bonus_pts (kickoff/punt return yards and TDs): corrects a claim in this module's own
    2026-09-08 version that "ESPN's live per-player projected_breakdown has no per-player
    equivalent for this at all" — WRONG, confirmed 2026-09-09 via KaVontae Turpin (an individual
    return specialist, previously invisible to this whole engine): his own breakdown carries
    kickoffReturnYards≈1808 and puntReturnYards≈238 for the season, worth roughly +208pts under
    this league's real KR/PR/KRTD/PRTD rules — his CTP had been sitting at 45.2 (core offense
    production alone) when it should be closer to 250. Scored here the same way fumbles are: this
    league's own live rates (return_points_per_unit) applied to the live projected return
    yards/TDs (support_transform.py's combined proj_return_yd/proj_return_td), replacing the
    draft-day return_history/return_bonus_pts prior entirely rather than blending with it.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'fantasy_2026_v2.1_sources'))
from fantasy_2026_engine_v031 import player_key  # noqa: E402

from support_workbook_io import is_missing_value


def _stat_or_zero(value) -> float:
    """A raw stat that's genuinely absent for this player (e.g. a WR's passing yards) should
    score as zero, never as NaN — see support_workbook_io.is_missing_value's own docstring for
    the real bug this guards against (`value or 0.0` silently fails once pandas upcasts a mixed
    None/float column to float64, since NaN — unlike None — is truthy in Python)."""
    return 0.0 if is_missing_value(value) else float(value)

CARRY_FORWARD_PRIOR_KEYS = ('td40_exp', 'td50_exp', 'bonus_pts')
OFFENSE_PROJECTION_LISTS = {'QB': 'qb_projections', 'RB': 'rb_projections', 'WR': 'wr_projections', 'TE': 'te_projections'}


def _default_prior() -> dict:
    return {k: 0.0 for k in CARRY_FORWARD_PRIOR_KEYS}


def build_prior_index(engine_payload: dict) -> dict:
    """player_key(name, team) -> the subset of the draft-day 'league_specific' dict worth
    carrying forward (see module docstring) — built once per engine payload."""
    index = {}
    for list_key in OFFENSE_PROJECTION_LISTS.values():
        for row in engine_payload[list_key]:
            ls = row.get('league_specific', {})
            index[player_key(row['player'], row['team'])] = {k: ls.get(k, 0.0) for k in CARRY_FORWARD_PRIOR_KEYS}
    return index


def fumble_points_per_lost(raw_scoring_settings: pd.DataFrame) -> float:
    """This league's actual live points for a lost fumble (ESPN abbr FUML) — never hardcode -2,
    some leagues score fumbles differently."""
    match = raw_scoring_settings[raw_scoring_settings['abbr'] == 'FUML']
    return float(match.iloc[0]['points']) if len(match) else 0.0


def return_points_per_unit(raw_scoring_settings: pd.DataFrame) -> tuple:
    """This league's actual live points for return yards and return TDs (ESPN abbrs KR, KRTD) —
    used as ONE blended rate for both kickoff and punt returns, since support_transform.py
    already combines kickoffReturn*/puntReturn* into single proj_return_yd/proj_return_td
    metrics. That combining is only scoring-correct because THIS league happens to value kickoff
    and punt returns identically (KR==PR at 0.1/yd, KRTD==PRTD at 6.0) — confirmed live
    2026-09-09; would need tracking separately if a league ever didn't score them the same.
    """
    def _rate(abbr):
        match = raw_scoring_settings[raw_scoring_settings['abbr'] == abbr]
        return float(match.iloc[0]['points']) if len(match) else 0.0
    return _rate('KR'), _rate('KRTD')


def build_live_offense_row(source_row: pd.Series, prior_index: dict, fumble_point_value: float, return_point_rates: tuple, games: int) -> dict:
    """One live projections row (support_transform.transform_espn_projections_to_official_model's
    output shape — proj_pass_yd/proj_rush_yd/proj_rec_yd already *17-scaled to a full season) plus
    that player's carried-forward priors -> one row shaped for
    fantasy_2026_engine_v031.score_qb_core/score_skill_core/recompute_league_specific.
    """
    key = player_key(source_row['player_name'], source_row['team'])
    prior = prior_index.get(key, _default_prior())
    fumbles_lost_exp = _stat_or_zero(source_row.get('proj_fumbles_lost'))
    return_yd_exp = _stat_or_zero(source_row.get('proj_return_yd'))
    return_td_exp = _stat_or_zero(source_row.get('proj_return_td'))
    return_yd_rate, return_td_rate = return_point_rates

    return {
        'player': source_row['player_name'], 'team': source_row['team'], 'games': games,
        'player_id': source_row['player_id'],
        'pass_yd': _stat_or_zero(source_row.get('proj_pass_yd')), 'pass_td': _stat_or_zero(source_row.get('proj_pass_td')),
        'int': _stat_or_zero(source_row.get('proj_interceptions')), 'sacks': _stat_or_zero(source_row.get('proj_sacks')),
        'rush_yd': _stat_or_zero(source_row.get('proj_rush_yd')), 'rush_td': _stat_or_zero(source_row.get('proj_rush_td')),
        'rec_yd': _stat_or_zero(source_row.get('proj_rec_yd')), 'rec_td': _stat_or_zero(source_row.get('proj_rec_td')),
        'league_specific': {
            **prior,
            'fumbles_lost_exp': fumbles_lost_exp,
            'fumble_pts': fumbles_lost_exp * fumble_point_value,
            'return_bonus_pts': return_yd_exp * return_yd_rate + return_td_exp * return_td_rate,
        },
    }


def build_live_offense_payload(live_projections: pd.DataFrame, engine_payload: dict, fumble_point_value: float, return_point_rates: tuple, games: int = 17) -> dict:
    """live_projections: offense-only (QB/RB/WR/TE) rows from
    transform_espn_projections_to_official_model. Returns a dict shaped like
    fantasy_2026_inputs_v031.json's own top level (qb_projections/rb_projections/wr_projections/
    te_projections, plus league_specific_model carried through unchanged since that's model
    calibration config, not player data) — ready for fantasy_2026_engine_v031.all_offense().
    """
    prior_index = build_prior_index(engine_payload)
    live_payload = {list_key: [] for list_key in OFFENSE_PROJECTION_LISTS.values()}
    for _, source_row in live_projections.iterrows():
        list_key = OFFENSE_PROJECTION_LISTS.get(source_row['pos'])
        if list_key is None:
            continue
        live_payload[list_key].append(build_live_offense_row(source_row, prior_index, fumble_point_value, return_point_rates, games))
    live_payload['league_specific_model'] = engine_payload['league_specific_model']
    return live_payload

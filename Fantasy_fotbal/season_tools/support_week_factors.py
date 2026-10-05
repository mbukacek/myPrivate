"""Week factors — an EXPERIMENTAL first attempt (2026-09-26 request, "zkusíme") at explaining why
one week's CTP differs from a player's season-long pace, broken into named directional signals:

  w_ctp               this week's CTP (support_scoring_prediction.build_prediction_rows)
  avg_ctp             season CTP / games_target — a season-pace baseline to compare w_ctp against
  status_delta        injury designation (QUESTIONABLE/DOUBTFUL/OUT/...) vs a fully healthy ACTIVE
  oponent_delta_global  opponent's OVERALL defense strength (points allowed per game, z-scored)
  oponent_delta_spec  opponent's defense strength specifically against THIS position (fantasy
                      points allowed to that position per game, z-scored within the position)
  strategy_delta      game-script proxy from this week's betting line (favored/underdog implies
                      more rushing/passing volume — RB benefits from being favored, WR/TE/QB from
                      being an underdog, in the usual "garbage time" sense)
  tym_delta           this player's OWN recent snap-share trend (a proxy for teammates' role
                      changes freeing or absorbing his opportunities — see support_week_focus.py's
                      build_role_note for the same underlying signal used there)
  team_strategy_delta this team's actual season-to-date run/pass SHARE (not the single-game
                      spread-based game-script guess strategy_delta already covers) — a run-heavy
                      team's RB gets a boost, a pass-heavy team's WR/TE/QB do (2026-09-29 addition)
  execution_delta     this player's own recent per-game ACTUAL production (our core formula) vs
                      his season-pace baseline — a hot/cold STREAK signal, independent of the
                      opportunity-volume story tym_delta already covers (same touches, running hot
                      or cold) (2026-09-29 addition)
  other_delta         w_ctp - avg_ctp - (every delta above) — the RESIDUAL: how much of the
                      week-to-week swing these factors do NOT explain. Not a bug fix target, it's
                      the honest admission that this is a heuristic decomposition, not a fitted
                      causal model.

IMPORTANT — every *_delta except other_delta uses an ASSUMED sensitivity coefficient (how many
points a one-standard-deviation matchup or a full-week snap-share swing is "worth"), not one
fitted against this league's own historical results. Treat the numbers as directional/relative
(is this factor pushing the projection up or down, and roughly how hard), not as a validated,
precise point estimate — a genuinely calibrated version would need a season or more of this
league's own actual-vs-predicted history to fit those coefficients against. Revisit once that
history exists (see FANTASY.md's own TODO discipline for exactly this kind of "known
approximation, come back to it" note).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'fantasy_2026_v2.1_sources'))
from fantasy_2026_engine_v031 import score_qb_core, score_skill_core  # noqa: E402

from support_workbook_io import is_missing_value

OFFENSE_POSITIONS = ('QB', 'RB', 'WR', 'TE')
GAMES_TARGET = 17  # this league's season CTP is calibrated to a 17-game season (see fantasy_2026_inputs_v031.json)

# Assumed play probability by ESPN injury designation — a common fantasy-analysis rule of thumb
# (not fitted from this league's own data): PROBABLE/ACTIVE full value, QUESTIONABLE ~3-in-4,
# DOUBTFUL ~1-in-4, anything that keeps a player fully out of the game is 0.
STATUS_PLAY_PROBABILITY = {
    'ACTIVE': 1.0, 'NORMAL': 1.0, 'PROBABLE': 0.95, 'QUESTIONABLE': 0.75, 'DOUBTFUL': 0.25,
    'OUT': 0.0, 'IR': 0.0, 'INJURY_RESERVE': 0.0, 'PUP': 0.0, 'SUSPENSION': 0.0, 'EXEMPT': 0.0,
}

OPPONENT_GLOBAL_SENSITIVITY = 0.15
OPPONENT_POSITION_SENSITIVITY = 0.20
STRATEGY_SENSITIVITY = 0.15
STRATEGY_NORMALIZE_SPREAD = 7.0  # one made-up "score" of spread, for scaling team_spread to [-1, 1]-ish
TEAM_ROLE_SENSITIVITY = 1.0  # a full swing from 0% to 100% snaps is worth a full avg_ctp swing
TEAM_STRATEGY_SENSITIVITY = 0.12
EXECUTION_SENSITIVITY = 0.5


def get_report_columns() -> list:
    return [
        'player_name', 'pos', 'nfl_team', 'opponent', 'team', 'injury_status',
        'w_ctp', 'avg_ctp', 'status_delta', 'oponent_delta_global', 'oponent_delta_spec',
        'strategy_delta', 'tym_delta', 'team_strategy_delta', 'execution_delta', 'other_delta',
    ]


def _num(value) -> float:
    return 0.0 if is_missing_value(value) else float(value)


def _opt(value):
    return None if is_missing_value(value) else float(value)


def compute_status_delta(injury_status, avg_ctp) -> float:
    if avg_ctp is None:
        return 0.0
    probability = STATUS_PLAY_PROBABILITY.get(injury_status, 1.0)
    return round(avg_ctp * (probability - 1.0), 2)


def compute_team_defense_zscores(team_stats: pd.DataFrame) -> dict:
    """{nfl_team: z} from nflverse team_stats' points_against, averaged over whatever weeks have
    actual data so far this season. Positive z = allows MORE points than league average (soft
    matchup for whoever's facing them); 0.0 for every team once there's too little data to have a
    meaningful spread (first week or two of the season) rather than a divide-by-zero crash."""
    if len(team_stats) == 0:
        return {}
    avg = team_stats.dropna(subset=['points_against']).groupby('team')['points_against'].mean()
    if len(avg) < 2:
        return {team: 0.0 for team in avg.index}
    std = avg.std(ddof=0)
    if not std:
        return {team: 0.0 for team in avg.index}
    return ((avg - avg.mean()) / std).round(4).to_dict()


def compute_opponent_global_delta(defense_zscore, avg_ctp) -> float:
    if defense_zscore is None or avg_ctp is None:
        return 0.0
    return round(defense_zscore * OPPONENT_GLOBAL_SENSITIVITY * avg_ctp, 2)


def _opponent_by_team_week(game_results: pd.DataFrame) -> dict:
    mapping = {}
    for row in game_results.to_dict('records'):
        mapping[(row['home_team'], row['week'])] = row['away_team']
        mapping[(row['away_team'], row['week'])] = row['home_team']
    return mapping


def _core_score(pos: str, stats: dict) -> float:
    if pos == 'QB':
        return score_qb_core({
            'pass_yd': _num(stats.get('pass_yd')), 'pass_td': _num(stats.get('pass_td')),
            'int': _num(stats.get('interceptions')), 'sacks': _num(stats.get('sacks')),
            'rush_yd': _num(stats.get('rush_yd')), 'rush_td': _num(stats.get('rush_td')),
        })
    return score_skill_core({
        'rush_yd': _num(stats.get('rush_yd')), 'rec_yd': _num(stats.get('rec_yd')),
        'rush_td': _num(stats.get('rush_td')), 'rec_td': _num(stats.get('rec_td')),
    })


def compute_position_dvp_zscores(player_stats_weekly: pd.DataFrame, game_results: pd.DataFrame) -> dict:
    """{(nfl_team, pos): z} — fantasy points (this project's own core formula, no bonuses) each
    team ALLOWS to each offense position, per game played so far, z-scored within that position
    across the league ("defense vs. position" / DVP). Positive z = allows MORE than average to
    that position specifically = a softer matchup than their overall defense z-score alone would
    suggest (e.g. a good defense that's specifically weak against the pass)."""
    if len(player_stats_weekly) == 0 or len(game_results) == 0:
        return {}
    opponent_by_team_week = _opponent_by_team_week(game_results)
    allowed, games_played = {}, {}
    for row in player_stats_weekly.to_dict('records'):
        pos = row['pos']
        if pos not in OFFENSE_POSITIONS:
            continue
        opponent = opponent_by_team_week.get((row['team'], row['week']))
        if opponent is None:
            continue
        allowed.setdefault((opponent, pos), []).append(_core_score(pos, row))
        games_played.setdefault(opponent, set()).add(row['week'])

    rates_by_pos = {}
    for (opponent, pos), scores in allowed.items():
        games = len(games_played.get(opponent, set())) or 1
        rates_by_pos.setdefault(pos, {})[opponent] = sum(scores) / games

    zscores = {}
    for pos, team_rates in rates_by_pos.items():
        values = pd.Series(team_rates)
        std = values.std(ddof=0)
        for team, rate in team_rates.items():
            zscores[(team, pos)] = round((rate - values.mean()) / std, 4) if std else 0.0
    return zscores


def compute_opponent_position_delta(dvp_zscore, avg_ctp) -> float:
    if dvp_zscore is None or avg_ctp is None:
        return 0.0
    return round(dvp_zscore * OPPONENT_POSITION_SENSITIVITY * avg_ctp, 2)


def compute_strategy_delta(pos: str, team_spread, avg_ctp) -> float:
    """Game-script proxy from this week's betting spread (support_scoring_market_lines'
    team_spread — negative = favored). Being favored implies more rushing/clock control (helps
    RB); being an underdog implies more passing, often in accumulating garbage-time volume (helps
    WR/TE and, to a smaller extent, QB). K/D-ST get 0 — their scoring isn't offense-volume shaped
    the same way."""
    if team_spread is None or avg_ctp is None or pos not in OFFENSE_POSITIONS:
        return 0.0
    favored = -team_spread / STRATEGY_NORMALIZE_SPREAD  # positive when favored, negative when underdog
    if pos == 'RB':
        factor = favored
    elif pos in ('WR', 'TE'):
        factor = -favored * 0.6
    else:  # QB
        factor = -favored * 0.3
    return round(factor * STRATEGY_SENSITIVITY * avg_ctp, 2)


def compute_team_role_delta(offense_pct_prev, offense_pct_latest, avg_ctp) -> float:
    if offense_pct_prev is None or offense_pct_latest is None or avg_ctp is None:
        return 0.0
    return round((offense_pct_latest - offense_pct_prev) * TEAM_ROLE_SENSITIVITY * avg_ctp, 2)


def compute_team_run_pass_zscores(player_stats_weekly: pd.DataFrame) -> dict:
    """{nfl_team: z} of each team's run-play SHARE (rush_att / (rush_att + pass_att)) summed across
    every week played so far this season. Positive z = a more run-heavy team than league average
    — this team's own actual identity, as opposed to compute_strategy_delta's single-game
    spread-based guess at that week's game script."""
    if len(player_stats_weekly) == 0:
        return {}
    totals = player_stats_weekly.groupby('team')[['rush_att', 'pass_att']].sum(numeric_only=True)
    denom = totals['rush_att'] + totals['pass_att']
    ratio = (totals['rush_att'] / denom.replace(0, pd.NA)).dropna()
    if len(ratio) < 2:
        return {team: 0.0 for team in ratio.index}
    std = ratio.std(ddof=0)
    if not std:
        return {team: 0.0 for team in ratio.index}
    return ((ratio - ratio.mean()) / std).round(4).to_dict()


def compute_team_strategy_delta(pos: str, run_pass_zscore, avg_ctp) -> float:
    if run_pass_zscore is None or avg_ctp is None or pos not in OFFENSE_POSITIONS:
        return 0.0
    if pos == 'RB':
        factor = run_pass_zscore
    elif pos in ('WR', 'TE'):
        factor = -run_pass_zscore * 0.6
    else:  # QB
        factor = -run_pass_zscore * 0.3
    return round(factor * TEAM_STRATEGY_SENSITIVITY * avg_ctp, 2)


def compute_recent_actual_rates(player_stats_weekly: pd.DataFrame) -> dict:
    """{player_id: average actual per-game core-formula score over every week played so far} —
    the "hot/cold streak" baseline compute_execution_delta compares against avg_ctp. Offense
    positions only (K/D-ST don't go through score_qb_core/score_skill_core at all)."""
    if len(player_stats_weekly) == 0:
        return {}
    rates = {}
    for player_id, group in player_stats_weekly.groupby('player_id'):
        pos = group.iloc[0]['pos']
        if pos not in OFFENSE_POSITIONS:
            continue
        scores = [_core_score(pos, row) for row in group.to_dict('records')]
        rates[str(player_id)] = sum(scores) / len(scores)
    return rates


def compute_execution_delta(recent_actual_avg, avg_ctp) -> float:
    if recent_actual_avg is None or avg_ctp is None:
        return 0.0
    return round((recent_actual_avg - avg_ctp) * EXECUTION_SENSITIVITY, 2)


def build_week_factors_rows(
    prediction_rows: pd.DataFrame, ctp_season_by_id: dict, defense_zscores: dict, dvp_zscores: dict,
    market_lines: pd.DataFrame, usage_prev: pd.DataFrame, usage_latest: pd.DataFrame,
    run_pass_zscores: dict | None = None, recent_actual_rates: dict | None = None,
) -> pd.DataFrame:
    """prediction_rows: support_scoring_prediction.build_prediction_rows' own output (offense rows
    only get a factors row here — K/D-ST have no season-long per-game CTP baseline or role-share
    story in the same shape, see module docstring). ctp_season_by_id: {player_id: season CTP}
    (4_scoring_calc_league_y.xlsx/ctp_our_league). market_lines/usage_*: same shape
    run_analyze_week_focus.py already reads (market_lines_current, nflverse player_usage_weekly —
    usage_latest/usage_prev are the FULL league-wide tables for their weeks, not our-team-only).
    run_pass_zscores/recent_actual_rates: compute_team_run_pass_zscores/compute_recent_actual_rates
    output (both optional — an empty week 1 report with no actuals yet still works, just with those
    two deltas at 0)."""
    lines_by_team = {r['nfl_team']: r for r in market_lines.to_dict('records')} if len(market_lines) else {}
    usage_prev_by_id = {str(r['player_id']): r for r in usage_prev.to_dict('records')} if len(usage_prev) else {}
    usage_latest_by_id = {str(r['player_id']): r for r in usage_latest.to_dict('records')} if len(usage_latest) else {}
    run_pass_zscores = run_pass_zscores or {}
    recent_actual_rates = recent_actual_rates or {}

    rows = []
    for row in prediction_rows.to_dict('records'):
        pos = row['pos']
        if pos not in OFFENSE_POSITIONS:
            continue
        player_id = str(row['player_id'])
        ctp_season = ctp_season_by_id.get(player_id)
        avg_ctp = round(ctp_season / GAMES_TARGET, 2) if ctp_season is not None else None
        w_ctp = row['week_ctp']

        status_delta = compute_status_delta(row.get('injury_status'), avg_ctp)
        opp_global = compute_opponent_global_delta(defense_zscores.get(row.get('opponent')), avg_ctp)
        opp_spec = compute_opponent_position_delta(dvp_zscores.get((row.get('opponent'), pos)), avg_ctp)
        own_line = lines_by_team.get(row['nfl_team'], {})
        strategy = compute_strategy_delta(pos, _opt(own_line.get('team_spread')), avg_ctp)
        usage_prev_row, usage_latest_row = usage_prev_by_id.get(player_id, {}), usage_latest_by_id.get(player_id, {})
        team_role = compute_team_role_delta(_opt(usage_prev_row.get('offense_pct')), _opt(usage_latest_row.get('offense_pct')), avg_ctp)
        team_strategy = compute_team_strategy_delta(pos, run_pass_zscores.get(row['nfl_team']), avg_ctp)
        execution = compute_execution_delta(recent_actual_rates.get(player_id), avg_ctp)

        other = None
        if avg_ctp is not None:
            other = round(w_ctp - avg_ctp - status_delta - opp_global - opp_spec - strategy - team_role - team_strategy - execution, 2)

        rows.append({
            'player_name': row['player_name'], 'pos': pos, 'nfl_team': row['nfl_team'], 'opponent': row.get('opponent'),
            'team': row['team'], 'injury_status': row.get('injury_status'), 'w_ctp': w_ctp, 'avg_ctp': avg_ctp,
            'status_delta': status_delta, 'oponent_delta_global': opp_global, 'oponent_delta_spec': opp_spec,
            'strategy_delta': strategy, 'tym_delta': team_role, 'team_strategy_delta': team_strategy,
            'execution_delta': execution, 'other_delta': other,
        })

    table = pd.DataFrame(rows, columns=get_report_columns())
    if len(table) == 0:
        return table
    return table.sort_values('w_ctp', ascending=False).reset_index(drop=True)

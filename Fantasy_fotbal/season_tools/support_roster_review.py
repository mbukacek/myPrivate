"""Roster review after a played round: who of OUR roster to keep, who is replaceable, which free agents to buy or watch.
Pure logic, no I/O (run_analyze_roster_review.py reads the data and prints). Untested on purpose for now (user: first the
analysis, tests when it becomes the weekly routine).

The unit of value is a LINEUP-WEEK: for every remaining week the best legal lineup (QB, 2 RB, 2 WR, WR/TE, 2 FLEX,
D/ST, K) from the roster, using each player's expected points of THAT week. Because a player on a bye / IR is worth 0
in that week, summing the best lineups over the weeks left prices starters, bench depth and bye coverage with one number:
  value of a player  = lineup total with him  - lineup total without him      (what he is worth to US)
  value of a free agent = best lineup with him added - without (+ the drop he forces: best swap).

Expected points of a player-week = ESPN's projection of that week (it has the opponent, bye and near-term role news)
x a level factor from our own view (xPPG / ESPN level, clipped 0.8..1.25), where xPPG blends ESPN's next-3-weeks level with
the player's form: points per game ADJUSTED for the strength of the defences he faced (shrunk: after n games only
n/(n+6) of the observed softness counts — 2025 data showed such factors are only weakly persistent) plus a role-trend term
(opportunities of the last two games vs his season level, half of it assumed to persist).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment

from support_ids import normalize_team

OFFENSE_POSITIONS = ('QB', 'RB', 'WR', 'TE')


def get_lineup_slots() -> list:
    return ['QB', 'RB', 'RB', 'WR', 'WR', 'WR/TE', 'FLEX', 'FLEX', 'D/ST', 'K']


def get_slot_eligibility() -> dict:
    return {'QB': {'QB'}, 'RB': {'RB'}, 'WR': {'WR'}, 'WR/TE': {'WR', 'TE'}, 'FLEX': {'RB', 'WR', 'TE'}, 'D/ST': {'D/ST'}, 'K': {'K'}}


def get_defense_shrink_games() -> int:
    """Pseudo-games of league-average behaviour added to a defence's observed games (shrinkage weight n / (n + this))."""
    return 6


def get_trend_thresholds() -> dict:
    """Role trend: share of team opportunities (carries + targets) in percentage points, snap share in points."""
    return {'opportunity_pp': 4.0, 'snap_pp': 10.0}


# ------------------------------------------------------------------ schedule and defence strength

def build_opponent_map(game_results: pd.DataFrame) -> pd.DataFrame:
    """team, week, opponent (normalized team codes), played."""
    games = game_results[game_results['game_type'] == 'REG']
    home = pd.DataFrame({'team': games['home_team'].map(normalize_team), 'week': games['week'], 'opponent': games['away_team'].map(normalize_team),
                         'played': games['home_score'].notna()})
    away = pd.DataFrame({'team': games['away_team'].map(normalize_team), 'week': games['week'], 'opponent': games['home_team'].map(normalize_team),
                         'played': games['away_score'].notna()})
    return pd.concat([home, away], ignore_index=True)


def build_defense_factors(actual: pd.DataFrame, opponents: pd.DataFrame) -> pd.DataFrame:
    """Fantasy points each defence allowed to a position group, relative to the league (>1 = soft, <1 = tough), shrunk
    toward 1. Index (defence, pos); columns allowed, raw, games, factor.
    Points are OUR league points of every QB/RB/WR/TE of the opposing team in that game (week_actual_calc, whole pool)."""
    played = opponents[opponents['played']]
    offense = actual[actual['pos'].isin(OFFENSE_POSITIONS)].groupby(['nfl_team', 'week', 'pos'])['pts_total'].sum()
    rows = []
    for pos in OFFENSE_POSITIONS:
        for _, game in played.iterrows():
            rows.append({'defense': game['opponent'], 'pos': pos, 'week': game['week'], 'pts': float(offense.get((game['team'], game['week'], pos), 0.0))})
    allowed = pd.DataFrame(rows).groupby(['defense', 'pos']).agg(allowed=('pts', 'mean'), games=('pts', 'size'))
    league = pd.DataFrame(rows).groupby('pos')['pts'].mean()
    allowed['raw'] = allowed['allowed'] / allowed.index.get_level_values('pos').map(league).values
    weight = allowed['games'] / (allowed['games'] + get_defense_shrink_games())
    allowed['factor'] = 1 + (allowed['raw'] - 1) * weight
    return allowed


def _factor(factors: pd.DataFrame, defense: str, pos: str) -> float:
    try:
        return float(factors.loc[(defense, pos), 'factor'])
    except KeyError:
        return 1.0


# ------------------------------------------------------------------ per-player form

def build_game_log(actual: pd.DataFrame, usage: pd.DataFrame, opponents: pd.DataFrame, factors: pd.DataFrame) -> pd.DataFrame:
    """One row per QB/RB/WR/TE player-game of the season: pts, whether he was on the field, snap share, opportunities
    (carries + targets) and their share of the team's, the opponent and its (shrunk) factor, schedule-adjusted points."""
    log = actual[actual['pos'].isin(OFFENSE_POSITIONS)][['player_id', 'player_name', 'pos', 'nfl_team', 'week', 'pts_total']].copy()
    log['player_id'] = log['player_id'].astype(str)
    use = usage.assign(player_id=usage['player_id'].astype(str), team=usage['team'].map(normalize_team))
    use['opps'] = pd.to_numeric(use['carries'], errors='coerce').fillna(0) + pd.to_numeric(use['targets'], errors='coerce').fillna(0)
    team_opps = use.groupby(['team', 'week'])['opps'].sum().rename('team_opps')
    use = use.join(team_opps, on=['team', 'week'])
    log = log.merge(use[['player_id', 'week', 'offense_snaps', 'offense_pct', 'opps', 'team_opps']], on=['player_id', 'week'], how='left')
    log['opp_share'] = log['opps'] / log['team_opps']
    log['on_field'] = (pd.to_numeric(log['offense_snaps'], errors='coerce').fillna(0) > 0) | (log['pts_total'] != 0)
    log = log.merge(opponents[['team', 'week', 'opponent']], left_on=['nfl_team', 'week'], right_on=['team', 'week'], how='left')
    log['factor'] = [_factor(factors, row.opponent, row.pos) for row in log.itertuples()]
    log['adj_pts'] = log['pts_total'] / log['factor']
    return log


def summarize_form(log: pd.DataFrame) -> pd.DataFrame:
    """Per player: games, ppg, schedule-adjusted ppg, opportunity per game (season / last two), role trend, pts per opportunity."""
    thresholds = get_trend_thresholds()
    rows = []
    for player_id, games in log[log['on_field']].sort_values('week').groupby('player_id'):
        recent, earlier = games.tail(2), games.iloc[:-2]
        opps_pg = games['opps'].mean()
        pts_per_opp = games['pts_total'].sum() / games['opps'].sum() if games['opps'].sum() > 0 else np.nan
        d_opp = (recent['opp_share'].mean() - earlier['opp_share'].mean()) * 100 if len(earlier) else np.nan
        d_snap = (recent['offense_pct'].mean() - earlier['offense_pct'].mean()) * 100 if len(earlier) else np.nan
        trend = 'n/a'
        if len(earlier):
            up = (d_opp >= thresholds['opportunity_pp']) or (d_snap >= thresholds['snap_pp'])
            down = (d_opp <= -thresholds['opportunity_pp']) or (d_snap <= -thresholds['snap_pp'])
            trend = 'rising' if up and not down else 'falling' if down and not up else 'stable'
        rows.append({
            'player_id': player_id, 'games': len(games), 'ppg': games['pts_total'].mean(), 'adj_ppg': games['adj_pts'].mean(),
            'last2_ppg': recent['pts_total'].mean(), 'snap_pct': games['offense_pct'].mean(), 'snap_pct_last2': recent['offense_pct'].mean(),
            'opps_pg': opps_pg, 'opps_pg_last2': recent['opps'].mean(), 'opp_share': games['opp_share'].mean(),
            'd_opp_share_pp': d_opp, 'd_snap_pp': d_snap, 'trend': trend, 'pts_per_opp': pts_per_opp,
            'last_week_played': int(games['week'].max()),
        })
    return pd.DataFrame(rows).set_index('player_id')


def upcoming_schedule_factor(factors: pd.DataFrame, opponents: pd.DataFrame, team: str, pos: str, after_week: int, count: int = 4) -> float:
    """Mean (shrunk) defence factor of the team's next `count` opponents for a position group (>1 = soft schedule)."""
    games = opponents[(opponents['team'] == team) & (opponents['week'] > after_week)].sort_values('week').head(count)
    values = [_factor(factors, opponent, pos) for opponent in games['opponent']]
    return float(np.mean(values)) if values else 1.0


# ------------------------------------------------------------------ expected points

def get_blend_weights() -> dict:
    return {'form_cap': 0.5, 'form_games_pad': 4, 'role_persistence': 0.5, 'role_cap_pts': 3.0, 'scale_low': 0.8, 'scale_high': 1.25}


def expected_ppg(form: pd.Series | None, espn_next3: float | None) -> dict:
    """xPPG = (1-w) x ESPN next-3-weeks level + w x form, w = min(cap, g / (g + pad)).
    form = schedule-adjusted ppg + role term (half of the opportunity change, valued at his points per opportunity)."""
    cfg = get_blend_weights()
    espn_next3 = None if espn_next3 is None or pd.isna(espn_next3) or espn_next3 <= 0 else float(espn_next3)
    if form is None:
        return {'form_ppg': np.nan, 'role_pts': 0.0, 'weight': 0.0, 'xppg': espn_next3 if espn_next3 is not None else np.nan}
    role_pts = 0.0
    if not pd.isna(form['pts_per_opp']) and not pd.isna(form['opps_pg_last2']) and not pd.isna(form['opps_pg']):
        role_pts = float(np.clip(cfg['role_persistence'] * (form['opps_pg_last2'] - form['opps_pg']) * np.clip(form['pts_per_opp'], 0.3, 1.5),
                                 -cfg['role_cap_pts'], cfg['role_cap_pts']))
    form_ppg = float(form['adj_ppg']) + role_pts
    weight = min(cfg['form_cap'], form['games'] / (form['games'] + cfg['form_games_pad']))
    xppg = form_ppg if espn_next3 is None else (1 - weight) * espn_next3 + weight * form_ppg
    return {'form_ppg': form_ppg, 'role_pts': role_pts, 'weight': weight if espn_next3 is not None else 1.0, 'xppg': xppg}


def build_espn_weekly(future: pd.DataFrame) -> pd.DataFrame:
    """Player x week matrix of ESPN's projected points (this league's rules); a bye / no projection = missing."""
    table = future.assign(player_id=future['player_id'].astype(str))
    return table.pivot_table(index='player_id', columns='week', values='proj_fantasy_pts_published', aggfunc='first')


def espn_next_level(espn_weekly: pd.DataFrame, player_id: str, first_week: int, count: int = 3):
    if player_id not in espn_weekly.index:
        return None
    values = espn_weekly.loc[player_id, [w for w in espn_weekly.columns if w >= first_week]].dropna()
    values = values[values > 0].head(count)
    return float(values.mean()) if len(values) else None


def build_weekly_values(players: pd.DataFrame, espn_weekly: pd.DataFrame, opponents: pd.DataFrame, weeks: list, unavailable: set) -> pd.DataFrame:
    """Expected points per player and week (index player_id, columns weeks). players needs: pos, team, xppg, espn_next3, kind.
    ESPN rows x level scale; a player ESPN has no projection for at all (and who is not flagged unavailable) falls back to
    0.9 x xPPG on the weeks his team plays — but only for a REGULAR (>=3 games and >=50 % snaps in the last two; column egular); a backup ESPN does not project is 0 (one big game must not be extrapolated over the season); byes and unavailable players are 0."""
    cfg = get_blend_weights()
    plays = opponents.groupby('team')['week'].apply(set).to_dict()
    values = {}
    for player_id, player in players.iterrows():
        row = {}
        has_espn = player_id in espn_weekly.index and espn_weekly.loc[player_id].notna().any()
        scale = 1.0
        if player['kind'] == 'offense' and has_espn and not pd.isna(player['xppg']) and player['espn_next3'] and player['espn_next3'] > 0:
            scale = float(np.clip(player['xppg'] / player['espn_next3'], cfg['scale_low'], cfg['scale_high']))
        for week in weeks:
            if has_espn:
                projected = espn_weekly.loc[player_id].get(week, np.nan)
                row[week] = 0.0 if pd.isna(projected) else float(projected) * scale
            elif player_id in unavailable or pd.isna(player['xppg']) or not player.get('regular', False):
                row[week] = 0.0
            else:
                row[week] = float(player['xppg']) * 0.9 if week in plays.get(player['team'], set()) else 0.0
        values[player_id] = row
    return pd.DataFrame.from_dict(values, orient='index')[weeks]


# ------------------------------------------------------------------ lineup optimisation

def get_absence_probability() -> dict:
    """Chance that a player of this position does not play in a given week (injury, inactive, benched) — what a bench is for."""
    return {'QB': 0.08, 'RB': 0.12, 'WR': 0.10, 'TE': 0.10, 'K': 0.02, 'D/ST': 0.0}


def best_lineup(week_values: pd.Series, positions: pd.Series) -> tuple:
    """(total, {player_id: slot}) of the best legal lineup from the players in week_values (assignment problem)."""
    slots, eligibility = get_lineup_slots(), get_slot_eligibility()
    ids = list(week_values.index)
    if not ids:
        return 0.0, {}
    pos = [positions[player_id] for player_id in ids]
    allowed = np.array([[p in eligibility[slot] for slot in slots] for p in pos])
    cost = np.where(allowed, -week_values.to_numpy(dtype=float)[:, None], 1e6)
    rows, cols = linear_sum_assignment(cost)
    total, chosen = 0.0, {}
    for i, j in zip(rows, cols):
        if cost[i, j] < 1e5:
            total += -cost[i, j]
            chosen[ids[i]] = slots[j]
    return total, chosen


def lineup_totals(values: pd.DataFrame, positions: pd.Series, roster: list, weeks: list) -> dict:
    """{week: total} of the best lineup from `roster` in each week (no absences)."""
    return {week: best_lineup(values.loc[roster, week], positions)[0] for week in weeks}


def expected_lineup_value(values: pd.DataFrame, positions: pd.Series, roster: list, weeks: list) -> float:
    """Sum over weeks of the best lineup's total MINUS the expected loss from absences: every player in the best lineup
    is out with get_absence_probability (first-order: one absence at a time), and the loss is what the next best lineup
    gives up. This is what prices a bench — the same player is worth 0 in the plain lineup but covers byes and injuries here."""
    probability = get_absence_probability()
    total = 0.0
    for week in weeks:
        week_values = values.loc[roster, week]
        full, chosen = best_lineup(week_values, positions)
        loss = 0.0
        for player_id in chosen:
            p = probability[positions[player_id]]
            if p > 0:
                loss += p * (full - best_lineup(week_values.drop(player_id), positions)[0])
        total += full - loss
    return float(total)


def roster_value(values: pd.DataFrame, positions: pd.Series, roster: list, weeks: list) -> float:
    return expected_lineup_value(values, positions, roster, weeks)


def player_values_to_us(values: pd.DataFrame, positions: pd.Series, roster: list, weeks: list) -> pd.DataFrame:
    """What every rostered player is worth to the roster: expected lineup value with him minus without him, over `weeks`,
    split into the plain-lineup part (`lineup_value`, what he adds when everybody is healthy) and the rest (`cover_value`,
    bench / bye / injury insurance), plus how many of those weeks he is in the best plain lineup."""
    base_plain = lineup_totals(values, positions, roster, weeks)
    base_expected = expected_lineup_value(values, positions, roster, weeks)
    rows = []
    for player_id in roster:
        without = [p for p in roster if p != player_id]
        plain = sum(base_plain[w] - v for w, v in lineup_totals(values, positions, without, weeks).items())
        expected = base_expected - expected_lineup_value(values, positions, without, weeks)
        started = sum(1 for week in weeks if player_id in best_lineup(values.loc[roster, week], positions)[1])
        rows.append({'player_id': player_id, 'value_to_us': expected, 'lineup_value': plain, 'cover_value': expected - plain,
                     'weeks_started': started, 'weeks': len(weeks)})
    return pd.DataFrame(rows).set_index('player_id')


def best_swap(values: pd.DataFrame, positions: pd.Series, roster: list, candidate: str, weeks: list, droppable: list) -> dict:
    """Add `candidate`, drop the best of `droppable`: the expected-value gain over weeks, who is dropped, and the gain without a drop."""
    base = expected_lineup_value(values, positions, roster, weeks)
    with_candidate = roster + [candidate]
    add_only = expected_lineup_value(values, positions, with_candidate, weeks) - base
    best = {'swap_gain': -1e9, 'drop': None}
    for drop in droppable:
        gain = expected_lineup_value(values, positions, [p for p in with_candidate if p != drop], weeks) - base
        if gain > best['swap_gain']:
            best = {'swap_gain': gain, 'drop': drop}
    return {'add_gain': add_only, **best}


def gain_weeks(values: pd.DataFrame, positions: pd.Series, before: list, after: list, weeks: list, threshold: float = 0.5) -> list:
    """Weeks in which the plain best lineup improves by more than `threshold` between two rosters."""
    return [w for w in weeks if best_lineup(values.loc[after, w], positions)[0] - best_lineup(values.loc[before, w], positions)[0] > threshold]

# ------------------------------------------------------------------ our transactions

def dedupe_transactions(history: pd.DataFrame, team: str) -> pd.DataFrame:
    """Our adds / drops, one row per (time, action, player) — the log repeats every pull of the same activity."""
    ours = history[history['team'] == team]
    return ours.drop_duplicates(subset=['date', 'action', 'player_id']).sort_values('date').reset_index(drop=True)


def effective_week(date: str, game_results: pd.DataFrame) -> int:
    """First NFL week whose last game is on or after the transaction's date (the first week the move can still score in)."""
    day = pd.to_datetime(date, utc=True).tz_localize(None).normalize()
    last_day = game_results[game_results['game_type'] == 'REG'].assign(day=lambda frame: pd.to_datetime(frame['game_date'])).groupby('week')['day'].max()
    later = last_day[last_day >= day]
    return int(later.index.min()) if len(later) else int(last_day.index.max())


"""Pure logic for the per-player analytic card (A_player_card_<version>_<Player_Name>.xlsx) — no I/O, no network.

Sheets: Summary (who), Rushing and Receiving (one row per NFL week, newest on top, built here and in
build_receiving_table), Legend. Sources:
  - 1_stats_nflverse_global_y_<season>.xlsx  (player_stats_weekly, game_results, player_usage_weekly)
  - 1_stats_nflverse_pbp_y_<season>.csv (play-by-play, one row per play — run_fetch_pbp.py)
  - 2_proj_espn_global_w_<NN>.xlsx / pool_proj_current (ESPN projection + ownership for the upcoming week)

Conventions (also on the card's Legend sheet):
  - every player/team column is that ONE WEEK on its own (no accumulation — season views come later);
  - player_ypc_std and the medians are across individual carries (receptions) of that week (play-by-play);
  - team_total_yd is NET yards (rushing + passing with sack yards subtracted) from play-by-play; team
    TDs are offensive (rushing + passing) from player_stats_weekly;
  - snaps = plays by the offense from play-by-play (pass incl. sacks, run; plays wiped out by a penalty are
    not counted);
  - QB kneel-downs and spikes are left out of EVERYTHING (snaps, yards, carries, medians, std, opponent
    allowed): kneels are subtracted from the nflverse weekly stats (which count them as carries), spikes
    are simply not counted as plays;
  - opp_* columns are what the week's opponent allowed over ALL played games (the same value whichever
    week that opponent is faced);
  - ratios are always player / team;
  - the upcoming week (state=projection) is ESPN's projection: player_* straight from it, team_* is the
    sum of the projections of the team's players in the ESPN pool (team_total_yd is gross passing +
    rushing there — no sack data); snaps, air yards, medians and std are blank.

Known data limits: player_stats_weekly holds QB/RB/WR/TE only, so team carries/targets/TDs are the sum of those.
NOTE: team_stats.yards_for in the nflverse workbook is NOT used — it looks inflated (see FANTASY.md TODO).
"""
from __future__ import annotations

import pandas as pd

from support_ids import normalize_team

PBP_PASS_RUN_TYPES = ('pass', 'run')


# ---------------------------------------------------------------- column layouts and styles

def get_rushing_columns() -> list:
    return [
        'week', 'opponent', 'team_total_yd', 'team_snap_total', 'team_rush_yd', 'team_snap_rush', 'team_carries',
        'player_rush_yd', 'player_rush_yd_share', 'player_carries', 'player_carry_share', 'player_ypc', 'team_ypc',
        'player_vs_team_ypc', 'player_vs_opp_ypc', 'player_median_yd', 'team_median_yd', 'player_vs_team_median',
        'player_ypc_std', 'team_total_td', 'team_rush_td', 'player_rush_td', 'opp_rush_yd_allowed_per_game',
        'team_vs_opp_rush_yd', 'opp_ypc_allowed', 'state', 'soft comment',
    ]


def get_receiving_columns() -> list:
    return [
        'week', 'opponent', 'team_total_yd', 'team_snap_total', 'team_rec_yd', 'team_snap_pass', 'team_targets',
        'team_receptions',
        'player_snap_pct', 'player_rec_yd', 'player_yac', 'player_rec_yd_share', 'player_targets', 'player_target_share',
        'player_receptions', 'player_catch_rate', 'player_adot',
        'player_wopr',
        'player_ypr', 'team_ypr', 'player_vs_team_ypr', 'player_vs_opp_ypr', 'player_ypt', 'team_ypt',
        'player_vs_team_ypt', 'player_vs_opp_ypt',
        'player_median_yd', 'team_median_yd', 'player_vs_team_median', 'player_ypr_std',
        'team_total_td', 'team_rec_td', 'player_rec_td',
        'opp_rec_yd_allowed_per_game', 'team_vs_opp_rec_yd', 'opp_ypt_allowed', 'opp_ypr_allowed', 'state', 'soft comment',
    ]


def _style(kind: str, header_fill: str | None = None, data_fill: str | None = None, width: float | None = None,
           rotate_header: bool = True) -> dict:
    return {'kind': kind, 'header_fill': header_fill, 'data_fill': data_fill, 'width': width, 'rotate_header': rotate_header}


def _add_text_column_styles(styles: dict) -> dict:
    """Week / opponent stay narrow and rotated; state and the free-text soft comment keep a flat, readable header
    (the user un-rotated them by hand in A_player_card_06)."""
    styles['week'] = _style('text', width=5.7)
    styles['opponent'] = _style('text', width=7.1)
    styles['state'] = _style('text', width=12.7, rotate_header=False)
    styles['soft comment'] = _style('text', width=43.7, rotate_header=False)
    return styles


def get_rushing_styles() -> dict:
    """kind: int (0 / 0.0 on the projection row) | dec (0.0) | ratio (0.00) | pct (0%) | text. header_fill 'team' = team
    column; data_fill 'share' / 'key' = the highlighted player columns (layout taken from the user's A_player_card_05/06)."""
    styles = {column: _style('dec') for column in get_rushing_columns()}
    for column in ('team_total_yd', 'team_snap_total', 'team_rush_yd', 'team_snap_rush', 'team_carries'):
        styles[column] = _style('int', header_fill='team')
    for column in ('player_rush_yd', 'player_carries', 'team_total_td', 'team_rush_td'):
        styles[column] = _style('int')
    for column in ('team_ypc', 'team_median_yd'):
        styles[column] = _style('dec', header_fill='team')
    for column in ('player_vs_team_ypc', 'player_vs_opp_ypc', 'team_vs_opp_rush_yd'):
        styles[column] = _style('ratio')
    styles['player_rush_yd_share'] = _style('pct')
    styles['player_carry_share'] = _style('pct', data_fill='share')
    styles['player_ypc'] = _style('dec', data_fill='key')
    styles['player_rush_td'] = _style('int', data_fill='key')
    return _add_text_column_styles(styles)


def get_receiving_styles() -> dict:
    styles = {column: _style('dec') for column in get_receiving_columns()}
    for column in ('team_total_yd', 'team_snap_total', 'team_rec_yd', 'team_snap_pass', 'team_targets', 'team_receptions'):
        styles[column] = _style('int', header_fill='team')
    for column in ('player_rec_yd', 'player_targets', 'player_receptions', 'player_yac', 'team_total_td', 'team_rec_td'):
        styles[column] = _style('int')
    for column in ('team_ypr', 'team_ypt', 'team_median_yd'):
        styles[column] = _style('dec', header_fill='team')
    styles['team_vs_opp_rec_yd'] = _style('ratio')
    for column in ('player_vs_team_ypr', 'player_vs_opp_ypr', 'player_vs_team_ypt', 'player_vs_opp_ypt'):
        styles[column] = _style('ratio', data_fill='ratio')
    for column in ('player_snap_pct', 'player_rec_yd_share'):
        styles[column] = _style('pct')
    styles['player_catch_rate'] = _style('pct', data_fill='catch')
    styles['player_target_share'] = _style('pct', data_fill='share')
    styles['player_ypr'] = _style('dec', data_fill='key')
    styles['player_rec_td'] = _style('int', data_fill='key')
    return _add_text_column_styles(styles)


def get_identity_columns() -> list:
    return ['player_name', 'nfl_team', 'fantasy_team', 'fantasy_position', 'roster_rank']


# ---------------------------------------------------------------- small helpers

def _ratio(numerator, denominator):
    if denominator is None or pd.isna(denominator) or denominator == 0 or numerator is None or pd.isna(numerator):
        return None
    return numerator / denominator


def _sum(series) -> float:
    return float(pd.to_numeric(series, errors='coerce').fillna(0).sum())


def find_player_ids(player_weekly: pd.DataFrame, player_name: str) -> list:
    """Distinct player_ids whose name matches exactly (case-insensitive); more than one = ambiguous."""
    names = player_weekly['player_name'].astype(str).str.strip().str.lower()
    return sorted(player_weekly.loc[names == player_name.strip().lower(), 'player_id'].astype(str).unique())


def find_gsis_id(player_usage: pd.DataFrame, player_id: str):
    ids = player_usage.loc[player_usage['player_id'].astype(str) == str(player_id), 'gsis_id'].dropna().unique()
    return str(ids[0]) if len(ids) else None


def team_last_played_weeks(game_results: pd.DataFrame, team: str, last_played: int, count: int = 3) -> list:
    """The team's last `count` PLAYED weeks (byes skipped), oldest first."""
    games = build_team_games(game_results)
    weeks = sorted(games.loc[(games['team'] == team) & (games['week'] <= last_played) & games['played'], 'week'].astype(int))
    return weeks[-count:]


def compute_roster_rank(player_weekly: pd.DataFrame, player_usage: pd.DataFrame, game_results: pd.DataFrame, player_id: str) -> str:
    """The player's rank within his NFL team at his position by offensive snaps over the team's last 3 played games,
    e.g. 'WR3' (ties: more carries + targets, then lower id); 'WR-' when he had no snaps in them. The nflverse
    depth-chart tab is empty, so the rank is derived from snaps, not taken from a depth chart."""
    rows = player_weekly[player_weekly['player_id'].astype(str) == str(player_id)].sort_values('week')
    if len(rows) == 0:
        return ''
    team, pos = rows['team'].iloc[-1], rows['pos'].iloc[-1]
    weeks = team_last_played_weeks(game_results, team, int(player_weekly['week'].max()))
    usage = player_usage[(player_usage['team'] == team) & (player_usage['pos'] == pos) & player_usage['week'].isin(weeks)].copy()
    usage['offense_snaps'] = pd.to_numeric(usage['offense_snaps'], errors='coerce').fillna(0)
    usage['player_id'] = usage['player_id'].astype(str)
    snaps = usage.groupby('player_id')['offense_snaps'].sum()
    stats = player_weekly[(player_weekly['team'] == team) & (player_weekly['pos'] == pos) & player_weekly['week'].isin(weeks)].copy()
    stats['player_id'] = stats['player_id'].astype(str)
    stats['touches'] = pd.to_numeric(stats['rush_att'], errors='coerce').fillna(0) + pd.to_numeric(stats['targets'], errors='coerce').fillna(0)
    touches = stats.groupby('player_id')['touches'].sum()
    ranking = pd.DataFrame({'snaps': snaps}).join(touches).fillna(0).reset_index().rename(columns={'index': 'player_id'})
    ranking = ranking.sort_values(['snaps', 'touches', 'player_id'], ascending=[False, False, True]).reset_index(drop=True)
    ranking = ranking[ranking['snaps'] > 0]
    mine = ranking.index[ranking['player_id'] == str(player_id)]
    return f'{pos}{mine[0] + 1}' if len(mine) else f'{pos}-'


FREE_NO_PROJECTION = 'Free (no ESPN projection)'


def build_identity_table(player_name: str, player_weekly: pd.DataFrame, player_id: str, pool: pd.DataFrame | None,
                         roster_rank: str = '', rosters: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row: name, the player's latest NFL team, the league owner, the fantasy position (ESPN's, else nflverse's) and
    the snap-based roster rank (compute_roster_rank).
    Owner: the league ROSTERS (5_roster_espn_league_y / current_rosters, every team) are the authority — the ESPN pool
    (pool_proj_current) lists only players ESPN projects for the upcoming week, so a player on a bye or on IR (e.g.
    Tetairoa McMillan, CAR bye in week 5) is missing from it. Not on a roster: the pool says Free Agent / Waivers;
    with rosters known but no pool row he is 'Free (no ESPN projection)'; without rosters 'unknown (not in ESPN pool)'."""
    rows = player_weekly[player_weekly['player_id'].astype(str) == str(player_id)].sort_values('week')
    nfl_team = normalize_team(rows['team'].iloc[-1]) if len(rows) else None
    position = rows['pos'].iloc[-1] if len(rows) else None
    owner = 'unknown (not in ESPN pool)'
    if pool is not None and len(pool):
        match = pool[pool['player_id'].astype(str) == str(player_id)]
        if len(match):
            if isinstance(match.iloc[0].get('pos'), str):
                position = match.iloc[0]['pos']
            status = str(match.iloc[0].get('espn_status'))
            fantasy_team = match.iloc[0].get('fantasy_team')
            if status == 'FREEAGENT':
                owner = 'Free Agent'
            elif status == 'WAIVERS':
                owner = 'Waivers'
            else:
                owner = fantasy_team if isinstance(fantasy_team, str) and fantasy_team else status
        elif rosters is not None:
            owner = FREE_NO_PROJECTION
    elif rosters is not None:
        owner = FREE_NO_PROJECTION
    if rosters is not None and len(rosters):
        on_team = rosters[rosters['player_id'].astype(str) == str(player_id)]
        if len(on_team):
            owner = on_team.iloc[0]['team']   # the roster is the authority: the pool lacks players ESPN has no projection for
    return pd.DataFrame([{'player_name': player_name, 'nfl_team': nfl_team, 'fantasy_team': owner,
                          'fantasy_position': position, 'roster_rank': roster_rank}], columns=get_identity_columns())


# ---------------------------------------------------------------- schedule and team totals

def build_team_games(game_results: pd.DataFrame) -> pd.DataFrame:
    """One row per team per scheduled game: week, team, opponent, is_home, played."""
    games = game_results[game_results['game_type'] == 'REG']
    home = pd.DataFrame({'week': games['week'], 'team': games['home_team'], 'opponent': games['away_team'], 'is_home': True,
                         'played': games['home_score'].notna()})
    away = pd.DataFrame({'week': games['week'], 'team': games['away_team'], 'opponent': games['home_team'], 'is_home': False,
                         'played': games['away_score'].notna()})
    return pd.concat([home, away], ignore_index=True)


def get_team_total_columns() -> list:
    return ['rush_att', 'rush_yd', 'rush_td', 'pass_td', 'targets', 'rec', 'rec_yd', 'rec_td']


def build_team_totals(player_weekly: pd.DataFrame, kneels: pd.DataFrame | None = None) -> pd.DataFrame:
    """Team totals per week = sum of every listed player's rushing/receiving numbers on that team that week, minus
    the team's QB kneel-downs (nflverse counts them as carries) when `kneels` (extract_kneels) is given."""
    stats = player_weekly.copy()
    columns = get_team_total_columns()
    for column in columns:
        stats[column] = pd.to_numeric(stats[column], errors='coerce').fillna(0)
    totals = stats.groupby(['team', 'week'], as_index=False)[columns].sum()
    if kneels is not None and len(kneels):
        per_team = kneels.groupby(['posteam', 'week']).agg(kneel_att=('yards_gained', 'size'), kneel_yd=('yards_gained', 'sum')).reset_index()
        totals = totals.merge(per_team, left_on=['team', 'week'], right_on=['posteam', 'week'], how='left')
        totals['rush_att'] -= totals['kneel_att'].fillna(0)
        totals['rush_yd'] -= totals['kneel_yd'].fillna(0)
        totals = totals.drop(columns=['posteam', 'kneel_att', 'kneel_yd'])
    return totals


def remove_own_kneels(player_rows: pd.DataFrame, kneels: pd.DataFrame | None, gsis_id) -> pd.DataFrame:
    """The player's own weekly rush_att / rush_yd without his kneel-downs (a QB's kneels are in his nflverse carries)."""
    if kneels is None or len(kneels) == 0 or gsis_id is None:
        return player_rows
    own = kneels[kneels['rusher_gsis_id'].astype(str) == str(gsis_id)].groupby('week')['yards_gained'].agg(['size', 'sum'])
    adjusted = player_rows.copy()
    adjusted['rush_att'] = adjusted['rush_att'] - adjusted['week'].map(own['size']).fillna(0)
    adjusted['rush_yd'] = adjusted['rush_yd'] - adjusted['week'].map(own['sum']).fillna(0)
    return adjusted


def _player_team_by_week(player_rows: pd.DataFrame, weeks: list) -> dict:
    """Team in each week: the team on that week's row, else the nearest known one (bye / inactive)."""
    known = player_rows.set_index('week')['team'].to_dict()
    series = pd.Series({week: known.get(week) for week in weeks}).ffill().bfill()
    return series.to_dict()


def get_team_by_week(player_weekly: pd.DataFrame, player_id: str) -> dict:
    """week -> the player's NFL team for weeks 1..last played + 1 (nearest known team on bye / inactive weeks)."""
    rows = player_weekly[player_weekly['player_id'].astype(str) == str(player_id)]
    return _player_team_by_week(rows, list(range(1, int(player_weekly['week'].max()) + 2)))


def count_remaining_games(game_results: pd.DataFrame, team: str, after_week: int, until_week: int) -> int:
    """The team's scheduled regular-season games in weeks after_week+1 .. until_week."""
    games = build_team_games(game_results)
    return int(((games['team'] == team) & (games['week'] > after_week) & (games['week'] <= until_week)).sum())


def build_week_contexts(player_weekly: pd.DataFrame, game_results: pd.DataFrame, player_rows: pd.DataFrame,
                        kneels: pd.DataFrame | None = None) -> tuple:
    """(contexts, team_totals): one context per week 1..last played+1 — week, team, state (played / bye /
    projection), opponent label and `faced` = every PLAYED game of that opponent with the totals of the offense
    that faced it (what the opponent allowed)."""
    last_played = int(player_weekly['week'].max())
    weeks = list(range(1, last_played + 2))
    team_by_week = _player_team_by_week(player_rows, weeks)
    team_games = build_team_games(game_results)
    team_totals = build_team_totals(player_weekly, kneels)
    games_with_totals = team_games.merge(team_totals, on=['team', 'week'], how='left')
    games_with_totals = games_with_totals[games_with_totals['week'] <= last_played]
    contexts = []
    for week in weeks:
        team = team_by_week[week]
        schedule = team_games[(team_games['team'] == team) & (team_games['week'] == week)]
        if len(schedule) == 0:
            contexts.append({'week': week, 'team': team, 'state': 'bye', 'opponent': 'BYE', 'faced': None})
            continue
        game = schedule.iloc[0]
        contexts.append({
            'week': week, 'team': team, 'state': 'played' if week <= last_played else 'projection',
            'opponent': ('' if game['is_home'] else '@') + game['opponent'],
            'faced': games_with_totals[games_with_totals['opponent'] == game['opponent']],
        })
    return contexts, team_totals


def _projection_row(projections: pd.DataFrame | None, player_id: str):
    if projections is None or len(projections) == 0:
        return None
    matches = projections[projections['player_id'].astype(str) == str(player_id)]
    return matches.iloc[0] if len(matches) else None


def _team_projection_sum(projections: pd.DataFrame, team: str, column: str):
    """Sum of a projected stat over the team's players in the ESPN pool (ESPN says LAR/WSH, nflverse LA/WAS, so
    compared normalized); None when the pool has no player of that team (a missing team shows blank, not 0)."""
    same_team = projections['nfl_team'].map(lambda value: normalize_team(value) if isinstance(value, str) else '') == normalize_team(team)
    return _sum(projections.loc[same_team, column]) if same_team.any() else None


def _add(*values):
    return None if any(value is None for value in values) else sum(values)


# ---------------------------------------------------------------- play-by-play

def get_pbp_columns() -> list:
    """The only pbp columns the card reads (usecols for the big CSV)."""
    return ['week', 'season_type', 'play_type', 'posteam', 'yards_gained', 'rush_attempt', 'rusher_player_id',
            'pass_attempt', 'complete_pass', 'receiver_player_id', 'air_yards', 'yards_after_catch',
            'return_team', 'return_yards', 'kickoff_returner_player_id', 'punt_returner_player_id', 'touchback',
            'kickoff_fair_catch', 'punt_fair_catch', 'kickoff_out_of_bounds', 'punt_out_of_bounds']


def extract_returns(pbp: pd.DataFrame | None) -> pd.DataFrame | None:
    """Regular-season kick and punt RETURNS -> week, return_team, returner_gsis_id, return_yards. A return is a
    kickoff / punt with a returner who actually ran it back: touchbacks, fair catches and out-of-bounds kicks are
    not returns (a tackled-at-the-spot return of 0 yards is). None without pbp."""
    if pbp is None or len(pbp) == 0:
        return None
    plays = pbp[(pbp['season_type'] == 'REG') & pbp['play_type'].isin(['kickoff', 'punt'])].copy()
    kick = plays['play_type'] == 'kickoff'
    plays['returner_gsis_id'] = plays['kickoff_returner_player_id'].where(kick, plays['punt_returner_player_id'])
    dead = (plays['touchback'].fillna(0) == 1) | (plays['kickoff_fair_catch'].fillna(0) == 1) | (plays['punt_fair_catch'].fillna(0) == 1) \
        | (plays['kickoff_out_of_bounds'].fillna(0) == 1) | (plays['punt_out_of_bounds'].fillna(0) == 1)
    plays = plays[plays['returner_gsis_id'].notna() & ~dead]
    return plays[['week', 'return_team', 'returner_gsis_id', 'return_yards']].fillna({'return_yards': 0}).reset_index(drop=True)


def return_counts(returns: pd.DataFrame | None, weeks: list, team: str | None = None, gsis_id=None) -> tuple:
    """(number of returns, return yards) in the given weeks by one team (return_team) or one returner; (None, None)
    without play-by-play."""
    if returns is None:
        return None, None
    mask = returns['week'].isin(weeks)
    mask &= (returns['return_team'] == team) if gsis_id is None else (returns['returner_gsis_id'].astype(str) == str(gsis_id))
    chosen = returns[mask]
    return int(len(chosen)), float(chosen['return_yards'].sum())


def reconcile_returns(returns: pd.DataFrame | None, player_weekly: pd.DataFrame, player_id: str, gsis_id) -> list:
    """Weeks where the player's play-level return yards differ from player_stats_weekly.return_yd: (week, plays, stats)."""
    if returns is None or gsis_id is None:
        return []
    mine = returns[returns['returner_gsis_id'].astype(str) == str(gsis_id)].groupby('week')['return_yards'].sum()
    stats = player_weekly[player_weekly['player_id'].astype(str) == str(player_id)].set_index('week')['return_yd']
    differences = []
    for week in sorted(set(mine.index) | set(stats.index)):
        plays = int(mine.get(week, 0))
        recorded = int(stats.get(week, 0)) if not pd.isna(stats.get(week, 0)) else 0
        if plays != recorded:
            differences.append((int(week), plays, recorded))
    return differences


def extract_rush_plays(pbp: pd.DataFrame, include_kneels: bool = False) -> pd.DataFrame:
    """Regular-season carries (rush_attempt == 1, QB scrambles included, QB kneel-downs excluded unless include_kneels)
    -> week, posteam, rusher_gsis_id, yards_gained."""
    plays = pbp[(pbp['rush_attempt'] == 1) & (pbp['season_type'] == 'REG')].dropna(subset=['rusher_player_id'])
    if not include_kneels:
        plays = plays[plays['play_type'] != 'qb_kneel']
    return plays.rename(columns={'rusher_player_id': 'rusher_gsis_id'})[['week', 'posteam', 'rusher_gsis_id', 'yards_gained']].reset_index(drop=True)


def extract_kneels(pbp: pd.DataFrame | None) -> pd.DataFrame | None:
    """Regular-season QB kneel-downs -> week, posteam, rusher_gsis_id, yards_gained (None without pbp)."""
    if pbp is None or len(pbp) == 0:
        return None
    plays = pbp[(pbp['play_type'] == 'qb_kneel') & (pbp['season_type'] == 'REG')]
    return plays.rename(columns={'rusher_player_id': 'rusher_gsis_id'})[['week', 'posteam', 'rusher_gsis_id', 'yards_gained']].reset_index(drop=True)


def extract_targets(pbp: pd.DataFrame) -> pd.DataFrame:
    """Regular-season pass attempts aimed at a receiver -> week, posteam, receiver_gsis_id, complete, rec_yd (yards of
    a completion, 0 for an incompletion), air_yards, yac (completions only)."""
    plays = pbp[(pbp['pass_attempt'] == 1) & (pbp['season_type'] == 'REG')].dropna(subset=['receiver_player_id']).copy()
    complete = plays['complete_pass'] == 1
    result = pd.DataFrame({
        'week': plays['week'], 'posteam': plays['posteam'], 'receiver_gsis_id': plays['receiver_player_id'],
        'complete': complete, 'rec_yd': plays['yards_gained'].where(complete, 0),
        'air_yards': plays['air_yards'], 'yac': plays['yards_after_catch'].where(complete, 0),
    })
    return result.reset_index(drop=True)


def _team_plays(pbp: pd.DataFrame | None, team: str, week: int, play_types: tuple):
    if pbp is None or len(pbp) == 0:
        return None
    return pbp[(pbp['season_type'] == 'REG') & (pbp['posteam'] == team) & (pbp['week'] == week) & pbp['play_type'].isin(play_types)]


def team_total_yards(pbp: pd.DataFrame | None, team: str, week: int):
    """Net offensive yards of a team in a week: yards_gained of its pass and run plays — kneel-downs and spikes left
    out (a sack is a pass play with negative yards, so this is rushing + NET passing). None without pbp."""
    plays = _team_plays(pbp, team, week, PBP_PASS_RUN_TYPES)
    return float(plays['yards_gained'].sum()) if plays is not None and len(plays) else None


def team_snaps(pbp: pd.DataFrame | None, team: str, week: int, kind: str):
    """Offensive snaps of a team in a week: kind 'total' (pass+run), 'rush' (run), 'pass' (pass, sacks included);
    kneel-downs and spikes are not counted. None without pbp / plays."""
    play_types = {'total': PBP_PASS_RUN_TYPES, 'rush': ('run',), 'pass': ('pass',)}[kind]
    plays = _team_plays(pbp, team, week, play_types)
    return int(len(plays)) if plays is not None and len(plays) else None


def _carry_yards(rush_plays: pd.DataFrame | None, week: int, gsis_id=None, team=None) -> pd.Series:
    """Yards of every carry in one week, by one rusher (gsis_id) or by a whole team (posteam)."""
    if rush_plays is None or len(rush_plays) == 0 or (gsis_id is None and team is None):
        return pd.Series(dtype=float)
    mask = rush_plays['week'] == week
    if gsis_id is not None:
        mask &= rush_plays['rusher_gsis_id'].astype(str) == str(gsis_id)
    else:
        mask &= rush_plays['posteam'] == team
    return rush_plays.loc[mask, 'yards_gained']


def carry_std(rush_plays: pd.DataFrame | None, gsis_id, week: int):
    """Sample standard deviation (n-1) of the yards of the player's individual carries in one week; None under 2 carries."""
    carries = _carry_yards(rush_plays, week, gsis_id=gsis_id)
    return float(carries.std(ddof=1)) if len(carries) >= 2 else None


def carry_median(rush_plays: pd.DataFrame | None, week: int, gsis_id=None, team=None):
    """Median yards of one carry in one week — of a player (gsis_id) or of a whole team (team); None without carries."""
    carries = _carry_yards(rush_plays, week, gsis_id=gsis_id, team=team)
    return float(carries.median()) if len(carries) else None


def _target_rows(targets: pd.DataFrame | None, week: int, gsis_id=None, team=None) -> pd.DataFrame:
    """Every targeted pass in one week, aimed at one receiver (gsis_id) or thrown by a whole team (posteam)."""
    if targets is None or len(targets) == 0 or (gsis_id is None and team is None):
        return pd.DataFrame(columns=['complete', 'rec_yd', 'air_yards', 'yac'])
    mask = targets['week'] == week
    if gsis_id is not None:
        mask &= targets['receiver_gsis_id'].astype(str) == str(gsis_id)
    else:
        mask &= targets['posteam'] == team
    return targets[mask]


def _reception_yards(targets: pd.DataFrame | None, week: int, gsis_id=None, team=None) -> pd.Series:
    rows = _target_rows(targets, week, gsis_id=gsis_id, team=team)
    return rows.loc[rows['complete'] == True, 'rec_yd']  # noqa: E712 (boolean column, may hold NaN-free bools)


def reception_median(targets, week: int, gsis_id=None, team=None):
    yards = _reception_yards(targets, week, gsis_id=gsis_id, team=team)
    return float(yards.median()) if len(yards) else None


def reception_std(targets, gsis_id, week: int):
    yards = _reception_yards(targets, week, gsis_id=gsis_id)
    return float(yards.std(ddof=1)) if len(yards) >= 2 else None


def reconcile_rush_plays(rush_plays: pd.DataFrame | None, player_weekly: pd.DataFrame, player_id: str, gsis_id) -> list:
    """Weeks where play-level carries/yards of the player differ from player_stats_weekly: (week, plays_att, plays_yd, stats_att, stats_yd)."""
    if rush_plays is None or len(rush_plays) == 0 or gsis_id is None:
        return []
    mine = rush_plays[rush_plays['rusher_gsis_id'].astype(str) == str(gsis_id)].groupby('week')['yards_gained'].agg(['count', 'sum'])
    stats = player_weekly[player_weekly['player_id'].astype(str) == str(player_id)].set_index('week')
    differences = []
    for week in sorted(set(mine.index) | set(stats.index)):
        plays_att, plays_yd = (int(mine.loc[week, 'count']), int(mine.loc[week, 'sum'])) if week in mine.index else (0, 0)
        stats_att, stats_yd = (int(stats.loc[week, 'rush_att']), int(stats.loc[week, 'rush_yd'])) if week in stats.index else (0, 0)
        if (plays_att, plays_yd) != (stats_att, stats_yd):
            differences.append((int(week), plays_att, plays_yd, stats_att, stats_yd))
    return differences


def reconcile_targets(targets: pd.DataFrame | None, player_weekly: pd.DataFrame, player_id: str, gsis_id) -> list:
    """Weeks where play-level targets/receptions/yards differ from player_stats_weekly:
    (week, (plays targets, rec, yd), (stats targets, rec, yd))."""
    if targets is None or len(targets) == 0 or gsis_id is None:
        return []
    mine = targets[targets['receiver_gsis_id'].astype(str) == str(gsis_id)].groupby('week').agg(
        targets=('complete', 'size'), rec=('complete', 'sum'), rec_yd=('rec_yd', 'sum'))
    stats = player_weekly[player_weekly['player_id'].astype(str) == str(player_id)].set_index('week')
    differences = []
    for week in sorted(set(mine.index) | set(stats.index)):
        plays = tuple(int(mine.loc[week, key]) for key in ('targets', 'rec', 'rec_yd')) if week in mine.index else (0, 0, 0)
        recorded = tuple(int(stats.loc[week, key]) for key in ('targets', 'rec', 'rec_yd')) if week in stats.index else (0, 0, 0)
        if plays != recorded:
            differences.append((int(week), plays, recorded))
    return differences


# ---------------------------------------------------------------- tables

def _prepare_player_rows(player_weekly: pd.DataFrame, player_id: str) -> tuple:
    player_weekly = player_weekly.copy()
    player_weekly['player_id'] = player_weekly['player_id'].astype(str)
    player_rows = player_weekly[player_weekly['player_id'] == str(player_id)].copy()
    for column in ('rush_att', 'rush_yd', 'rush_td', 'targets', 'rec', 'rec_yd', 'rec_td'):
        player_rows[column] = pd.to_numeric(player_rows[column], errors='coerce').fillna(0)
    return player_weekly, player_rows


def _finish(rows: list, columns: list) -> pd.DataFrame:
    table = pd.DataFrame(rows).reindex(columns=columns)
    return table.sort_values('week', ascending=False).reset_index(drop=True)


def build_rushing_table(player_weekly: pd.DataFrame, game_results: pd.DataFrame, player_id: str,
                        projections: pd.DataFrame | None = None, pbp: pd.DataFrame | None = None,
                        gsis_id=None) -> pd.DataFrame:
    """The rushing table for one player, newest week first (see module docstring for conventions).
    pbp = play-by-play with get_pbp_columns() (None -> every pbp-based column stays blank)."""
    player_weekly, player_rows = _prepare_player_rows(player_weekly, player_id)
    if len(player_rows) == 0:
        return pd.DataFrame(columns=get_rushing_columns())
    kneels = extract_kneels(pbp)
    contexts, team_totals = build_week_contexts(player_weekly, game_results, player_rows, kneels)
    player_rows = remove_own_kneels(player_rows, kneels, gsis_id)
    rush_plays = extract_rush_plays(pbp) if pbp is not None and len(pbp) else None
    by_week = player_rows.set_index('week').to_dict('index')
    team_by_key = team_totals.set_index(['team', 'week']).to_dict('index')
    projection = _projection_row(projections, player_id)

    rows = []
    for context in contexts:
        week, team, state = context['week'], context['team'], context['state']
        row = {'week': week, 'opponent': context['opponent'], 'state': state}
        if state == 'bye':
            rows.append(row)
            continue
        faced = context['faced']
        opp_per_game = _ratio(_sum(faced['rush_yd']), len(faced))
        row['opp_rush_yd_allowed_per_game'] = opp_per_game
        row['opp_ypc_allowed'] = _ratio(_sum(faced['rush_yd']), _sum(faced['rush_att']))
        if state == 'played':
            mine = by_week.get(week, {'rush_att': 0, 'rush_yd': 0, 'rush_td': 0})
            att, yd, td = mine['rush_att'], mine['rush_yd'], mine['rush_td']
            theirs = team_by_key.get((team, week), {key: 0 for key in get_team_total_columns()})
            team_att, team_yd, team_rush_td = theirs['rush_att'], theirs['rush_yd'], theirs['rush_td']
            row['team_total_td'] = theirs['rush_td'] + theirs['pass_td']
            row['team_total_yd'] = team_total_yards(pbp, team, week)
            row['team_snap_total'] = team_snaps(pbp, team, week, 'total')
            row['team_snap_rush'] = team_snaps(pbp, team, week, 'rush')
            row['player_ypc_std'] = carry_std(rush_plays, gsis_id, week)
            row['player_median_yd'] = carry_median(rush_plays, week, gsis_id=gsis_id)
            row['team_median_yd'] = carry_median(rush_plays, week, team=team)
            row['player_vs_team_median'] = _ratio(row['player_median_yd'], row['team_median_yd'])
        else:
            if projection is None or pd.isna(projection.get('proj_rush_att')):
                rows.append(row)
                continue
            att, yd, td = float(projection['proj_rush_att']), float(projection['proj_rush_yd']), float(projection['proj_rush_td'])
            team_att = _team_projection_sum(projections, team, 'proj_rush_att')
            team_yd = _team_projection_sum(projections, team, 'proj_rush_yd')
            team_rush_td = _team_projection_sum(projections, team, 'proj_rush_td')
            row['team_total_td'] = _add(team_rush_td, _team_projection_sum(projections, team, 'proj_pass_td'))
            row['team_total_yd'] = _add(team_yd, _team_projection_sum(projections, team, 'proj_pass_yd'))
        player_ypc, team_ypc = _ratio(yd, att), _ratio(team_yd, team_att)
        row.update({
            'player_rush_yd': yd, 'player_carries': att, 'player_ypc': player_ypc, 'player_rush_td': td,
            'team_rush_yd': team_yd, 'team_carries': team_att, 'team_ypc': team_ypc, 'team_rush_td': team_rush_td,
            'player_rush_yd_share': _ratio(yd, team_yd), 'player_carry_share': _ratio(att, team_att),
            'player_vs_team_ypc': _ratio(player_ypc, team_ypc),
            'player_vs_opp_ypc': _ratio(player_ypc, row['opp_ypc_allowed']),
            'team_vs_opp_rush_yd': _ratio(team_yd, opp_per_game),
        })
        rows.append(row)
    return _finish(rows, get_rushing_columns())


def build_receiving_table(player_weekly: pd.DataFrame, game_results: pd.DataFrame, player_id: str,
                          projections: pd.DataFrame | None = None, pbp: pd.DataFrame | None = None,
                          gsis_id=None, player_usage: pd.DataFrame | None = None) -> pd.DataFrame:
    """The receiving table for one player, newest week first — the mirror of build_rushing_table (targets and
    receptions both; air yards / YAC from play-by-play; snap share and WOPR from player_usage_weekly)."""
    player_weekly, player_rows = _prepare_player_rows(player_weekly, player_id)
    if len(player_rows) == 0:
        return pd.DataFrame(columns=get_receiving_columns())
    contexts, team_totals = build_week_contexts(player_weekly, game_results, player_rows, extract_kneels(pbp))
    targets = extract_targets(pbp) if pbp is not None and len(pbp) else None
    by_week = player_rows.set_index('week').to_dict('index')
    team_by_key = team_totals.set_index(['team', 'week']).to_dict('index')
    projection = _projection_row(projections, player_id)
    usage_by_week = {}
    if player_usage is not None and len(player_usage):
        usage = player_usage[player_usage['player_id'].astype(str) == str(player_id)]
        usage_by_week = usage.set_index('week').to_dict('index')

    rows = []
    for context in contexts:
        week, team, state = context['week'], context['team'], context['state']
        row = {'week': week, 'opponent': context['opponent'], 'state': state}
        if state == 'bye':
            rows.append(row)
            continue
        faced = context['faced']
        opp_per_game = _ratio(_sum(faced['rec_yd']), len(faced))
        row['opp_rec_yd_allowed_per_game'] = opp_per_game
        row['opp_ypt_allowed'] = _ratio(_sum(faced['rec_yd']), _sum(faced['targets']))
        row['opp_ypr_allowed'] = _ratio(_sum(faced['rec_yd']), _sum(faced['rec']))
        if state == 'played':
            mine = by_week.get(week, {'targets': 0, 'rec': 0, 'rec_yd': 0, 'rec_td': 0})
            tgt, rec, yd, td = mine['targets'], mine['rec'], mine['rec_yd'], mine['rec_td']
            theirs = team_by_key.get((team, week), {key: 0 for key in get_team_total_columns()})
            team_tgt, team_rec, team_yd, team_rec_td = theirs['targets'], theirs['rec'], theirs['rec_yd'], theirs['rec_td']
            row['team_total_td'] = theirs['rush_td'] + theirs['pass_td']
            row['team_total_yd'] = team_total_yards(pbp, team, week)
            row['team_snap_total'] = team_snaps(pbp, team, week, 'total')
            row['team_snap_pass'] = team_snaps(pbp, team, week, 'pass')
            own = _target_rows(targets, week, gsis_id=gsis_id)
            if len(own):
                row['player_adot'] = _ratio(_sum(own['air_yards']), len(own))   # air yards of ALL targets / targets
                row['player_yac'] = _sum(own['yac'])
            row['player_median_yd'] = reception_median(targets, week, gsis_id=gsis_id)
            row['team_median_yd'] = reception_median(targets, week, team=team)
            row['player_vs_team_median'] = _ratio(row['player_median_yd'], row['team_median_yd'])
            row['player_ypr_std'] = reception_std(targets, gsis_id, week)
            usage_row = usage_by_week.get(week)
            if usage_row:
                row['player_snap_pct'] = usage_row.get('offense_pct')
                row['player_wopr'] = usage_row.get('wopr')
        else:
            if projection is None or pd.isna(projection.get('proj_targets')):
                rows.append(row)
                continue
            tgt, rec, yd, td = (float(projection[key]) for key in ('proj_targets', 'proj_rec', 'proj_rec_yd', 'proj_rec_td'))
            team_tgt = _team_projection_sum(projections, team, 'proj_targets')
            team_rec = _team_projection_sum(projections, team, 'proj_rec')
            team_yd = _team_projection_sum(projections, team, 'proj_rec_yd')
            team_rec_td = _team_projection_sum(projections, team, 'proj_rec_td')
            row['team_total_td'] = _add(_team_projection_sum(projections, team, 'proj_pass_td'), _team_projection_sum(projections, team, 'proj_rush_td'))
            row['team_total_yd'] = _add(_team_projection_sum(projections, team, 'proj_pass_yd'), _team_projection_sum(projections, team, 'proj_rush_yd'))
        player_ypr, team_ypr = _ratio(yd, rec), _ratio(team_yd, team_rec)
        player_ypt, team_ypt = _ratio(yd, tgt), _ratio(team_yd, team_tgt)
        row.update({
            'player_targets': tgt, 'player_receptions': rec, 'player_rec_yd': yd, 'player_rec_td': td,
            'team_targets': team_tgt, 'team_receptions': team_rec, 'team_rec_yd': team_yd, 'team_rec_td': team_rec_td,
            'player_target_share': _ratio(tgt, team_tgt), 'player_rec_yd_share': _ratio(yd, team_yd),
            'player_catch_rate': _ratio(rec, tgt),
            'player_ypr': player_ypr, 'team_ypr': team_ypr, 'player_vs_team_ypr': _ratio(player_ypr, team_ypr),
            'player_vs_opp_ypr': _ratio(player_ypr, row['opp_ypr_allowed']),
            'player_ypt': player_ypt, 'team_ypt': team_ypt, 'player_vs_team_ypt': _ratio(player_ypt, team_ypt),
            'player_vs_opp_ypt': _ratio(player_ypt, row['opp_ypt_allowed']),
            'team_vs_opp_rec_yd': _ratio(team_yd, opp_per_game),
        })
        rows.append(row)
    return _finish(rows, get_receiving_columns())


# ---------------------------------------------------------------- legend

def get_legend_rows() -> pd.DataFrame:
    return pd.DataFrame([
        ('week', 'NFL week; newest on top. The top row is the UPCOMING week (state=projection) when ESPN has a projection for the player.'),
        ('opponent', 'Opponent that week; @ = away game; BYE = player\'s team off.'),
        ('RUSHING: player_rush_yd / player_carries / player_ypc / player_rush_td', 'The player\'s rushing yards, carries, yards per carry and rushing TDs in THAT week only. Projection row: ESPN projection for the week.'),
        ('RUSHING: team_rush_yd / team_carries / team_ypc / team_rush_td', 'The player\'s team in THAT week only: QB/RB/WR/TE rushing yards, carries (includes the player), yards per carry and rushing TDs. Projection row: sum of ESPN projections of the team\'s players in the ESPN pool.'),
        ('RUSHING: player_rush_yd_share / player_carry_share', 'player yards / team rushing yards, player carries / team carries (same week).'),
        ('RUSHING: player_median_yd / team_median_yd', 'Median yards of ONE carry in that week (play-by-play) — of the player, and of all carries of his team (QB scrambles included); blank without carries and in the projection row.'),
        ('RUSHING: player_ypc_std', 'Sample standard deviation (n-1) of yards of the player\'s individual carries that week (play-by-play); blank under 2 carries and in the projection row.'),
        ('RUSHING: opp_rush_yd_allowed_per_game / opp_ypc_allowed', 'Rushing yards per game (total allowed / games played) and yards per carry the week\'s opponent has allowed over ALL played games to date (all rushers of the teams it faced) — the same number whichever week it is faced; blank on bye.'),
        ('RUSHING: player_vs_opp_ypc / team_vs_opp_rush_yd', 'player_ypc / opp_ypc_allowed (the player\'s ypc against what the opponent normally allows; above 1 = better than that) and team_rush_yd / opp_rush_yd_allowed_per_game (the team\'s rushing yards that week against what the opponent normally allows per game).'),
        ('RECEIVING: player_targets / player_receptions / player_catch_rate', 'Targets (passes aimed at the player), receptions, receptions / targets in THAT week.'),
        ('RECEIVING: player_rec_yd / player_rec_td / player_ypr / player_ypt', 'Receiving yards, TDs, yards per reception and yards per target. Projection row: ESPN projection.'),
        ('RECEIVING: team_targets / team_receptions / team_rec_yd / team_rec_td / team_ypr / team_ypt', 'Same for the whole team (QB/RB/WR/TE players) that week. Projection row: sum of ESPN projections of the team\'s players in the ESPN pool.'),
        ('RECEIVING: player_target_share / player_rec_yd_share', 'player targets / team targets, player receiving yards / team receiving yards.'),
        ('RECEIVING: player_adot', 'Average depth of target: air yards of ALL passes aimed at the player (incompletions included, can be negative) / his targets (play-by-play).'),
        ('RECEIVING: player_yac', 'Yards after the catch on the player\'s receptions (play-by-play). It is PART of player_rec_yd: receiving yards = air yards of the completed passes + YAC.'),
        ('RECEIVING: player_snap_pct / player_wopr', 'Share of the team\'s offensive snaps the player was on the field, and nflverse WOPR (weighted opportunity rating) — from player_usage_weekly; blank when the week has no usage row.'),
        ('RECEIVING: player_median_yd / team_median_yd / player_ypr_std', 'Median yards of ONE reception in that week (the player\'s, and all receptions of his team), and sample standard deviation (n-1) of the player\'s receptions; blank without receptions / under 2 and in the projection row.'),
        ('RECEIVING: opp_rec_yd_allowed_per_game / opp_ypt_allowed / opp_ypr_allowed', 'Receiving yards per game, yards per target and yards per reception the opponent has allowed over ALL played games to date (QB/RB/WR/TE players of the teams it faced).'),
        ('RECEIVING: player_vs_opp_ypr / player_vs_opp_ypt / team_vs_opp_rec_yd', 'player_ypr / opp_ypr_allowed, player_ypt / opp_ypt_allowed, team_rec_yd / opp_rec_yd_allowed_per_game (above 1 = better than the opponent normally allows).'),
        ('soft comment', 'Automatic, fact-based note on unusual circumstances of that week — own and teammates\' injury status / absence (injury log, snap data), lopsided score, low snap share; projection row: current injury statuses and betting line. Built from the data only, so "reason unknown" is said when the data has none.'),
        ('team_total_yd', 'Team NET offensive yards that week = rushing + passing minus sack yards (play-by-play: pass and run plays; QB kneel-downs and spikes left out). Projection row: gross projected passing + rushing yards of the team\'s players in the ESPN pool.'),
        ('team_snap_total / team_snap_rush / team_snap_pass', 'Offensive snaps of the team (play-by-play): all plays (pass incl. sacks + run) / run plays / pass plays incl. sacks. QB kneel-downs and spikes are not counted anywhere on the card (kneels are also taken out of carries, yards, medians, std and what opponents allowed); plays wiped out by a penalty are not counted either. Blank in the projection row.'),
        ('team_total_td', 'Team offensive TDs = rushing + passing (return/defensive TDs excluded), QB/RB/WR/TE players.'),
        ('player_vs_team_*', 'ALWAYS player / team (yards per carry, per reception, per target, median per carry/reception); above 1 = the player gains more per play than his team; blank when the team value is 0.'),
        ('state', 'played / bye / projection.'),
    ], columns=['column', 'meaning'])


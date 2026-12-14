"""Reads every input of A_player_card once and builds one player's tables from them — shared by
run_analyze_player_card.py (one player, all sheets) and run_analyze_players_summary.py (many players, Summary only).
This is the I/O side; the maths lives in support_player_card*.py.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from support_player_card import (
    build_identity_table, build_receiving_table, build_rushing_table, compute_roster_rank, count_remaining_games,
    extract_returns, extract_rush_plays, extract_targets, find_gsis_id, get_pbp_columns, get_team_by_week,
    reconcile_returns, reconcile_rush_plays, reconcile_targets,
)
from support_player_card_notes import build_soft_comments
from support_player_card_summary import build_summary_table, get_league_phases
from support_transform import missing_snap_team_weeks


def _read_optional(path: Path, sheet: str, missing_note: str) -> pd.DataFrame | None:
    if not path.exists():
        print(f'{path.name} not found — {missing_note}')
        return None
    try:
        return pd.read_excel(path, sheet_name=sheet)
    except ValueError:   # the file exists but has no such tab (e.g. an older file)
        print(f'{path.name} has no tab {sheet} — {missing_note}')
        return None


def future_points_by_player(future: pd.DataFrame | None) -> dict | None:
    """pool_proj_future -> {player_id: {week: ESPN's projected points under this league's rules}}; None without the tab."""
    if future is None or len(future) == 0:
        return None
    future = future.assign(player_id=future['player_id'].astype(str))
    return {player_id: {int(week): float(points) for week, points in zip(rows['week'], rows['proj_fantasy_pts_published']) if not pd.isna(points)}
            for player_id, rows in future.groupby('player_id')}


def find_future_table(base_dir: Path, last_played: int) -> pd.DataFrame | None:
    """The newest filled pool_proj_future. run_fetch_future_proj.py writes it only into the file of ESPN's CURRENT week,
    which lags the last played week until the week rolls over (e.g. Monday night still to play): the next week's file
    then exists with an empty tab (schema placeholder). An older file is fine — the summary only sums weeks after
    last_played."""
    for week in range(last_played + 1, 0, -1):
        path = base_dir / f'2_proj_espn_global_w_{week:02d}.xlsx'
        if not path.exists():
            continue
        try:
            table = pd.read_excel(path, sheet_name='pool_proj_future')
        except ValueError:   # an older file without the tab
            continue
        if len(table):
            return table
    print('no filled pool_proj_future in any 2_proj_espn_global_w_NN.xlsx — rest-of-season projection falls back to CTP only (run run_fetch_future_proj.py)')
    return None


def load_card_inputs(base_dir: Path, season: int) -> dict:
    """Every dataframe the card needs, read once. Optional sources are None when their file is missing."""
    stats_path = base_dir / f'1_stats_nflverse_global_y_{season}.xlsx'
    player_weekly = pd.read_excel(stats_path, sheet_name='player_stats_weekly')
    last_played = int(player_weekly['week'].max())
    upcoming_file = base_dir / f'2_proj_espn_global_w_{last_played + 1:02d}.xlsx'
    pbp_path = base_dir / f'1_stats_nflverse_pbp_y_{season}.csv'
    pbp = None
    if pbp_path.exists():
        pbp = pd.read_csv(pbp_path, usecols=get_pbp_columns(), low_memory=False)
    else:
        print(f'{pbp_path.name} not found (run run_fetch_pbp.py) — play-by-play columns will be blank')

    future_table = find_future_table(base_dir, last_played)
    player_usage = pd.read_excel(stats_path, sheet_name='player_usage_weekly')
    points = []
    for week in range(1, last_played + 1):
        table = _read_optional(base_dir / f'4_scoring_calc_league_w_{week:02d}.xlsx', 'week_actual_calc', f'week {week} fantasy points missing')
        if table is not None:
            points.append(table[['player_id', 'week', 'pts_total']].assign(player_id=lambda frame: frame['player_id'].astype(str)))
    return {
        'last_played': last_played,
        'player_weekly': player_weekly,
        'game_results': pd.read_excel(stats_path, sheet_name='game_results'),
        'player_usage': player_usage,
        'missing_snaps': set(missing_snap_team_weeks(player_usage)),
        'pbp': pbp,
        'returns': extract_returns(pbp),
        'rush_plays_with_kneels': extract_rush_plays(pbp, include_kneels=True) if pbp is not None else None,
        'targets': extract_targets(pbp) if pbp is not None else None,
        'projections': _read_optional(upcoming_file, 'pool_proj_current', 'no projection row, owners unknown'),
        'future_table': future_table,
        'future_points': future_points_by_player(future_table),
        'rosters': _read_optional(base_dir / '5_roster_espn_league_y.xlsx', 'current_rosters', 'owners come from the ESPN pool only (bye / IR players show as unknown)'),
        'market_lines': _read_optional(upcoming_file, 'market_lines_current', 'no betting line in soft comments'),
        'injury_log': _read_optional(base_dir / '3_news_espn_global_y.xlsx', 'injury_log', 'soft comments lose the injury log'),
        'ctp': _read_optional(base_dir / '4_scoring_calc_league_y.xlsx', 'ctp_our_league', 'no rest-of-season projection'),
        'weekly_points': pd.concat(points, ignore_index=True) if points else pd.DataFrame(columns=['player_id', 'week', 'pts_total']),
    }


def select_players(player_weekly: pd.DataFrame, pool: pd.DataFrame | None, scope: str, our_team: str,
                   rosters: pd.DataFrame | None = None) -> list:
    """[(player_id, player_name)] for a scope, only players with nflverse stats this season: 'all' = every one;
    'my_team' = our fantasy team's players; 'free' = everybody on no fantasy team (free agents + waivers).
    With `rosters` (current_rosters, the authority — the ESPN pool omits players ESPN has no projection for, e.g. bye
    weeks or IR) both are decided from them; without, from the ESPN pool alone."""
    stats = player_weekly.assign(player_id=player_weekly['player_id'].astype(str)).sort_values('week')
    names = stats.groupby('player_id')['player_name'].last()
    if scope == 'all':
        ids = list(names.index)
    elif rosters is not None and len(rosters):
        rostered = rosters.assign(player_id=rosters['player_id'].astype(str))
        if scope == 'my_team':
            ids = [player_id for player_id in rostered.loc[rostered['team'] == our_team, 'player_id'] if player_id in names.index]
        elif scope == 'free':
            ids = [player_id for player_id in names.index if player_id not in set(rostered['player_id'])]
        else:
            raise ValueError(f'unknown scope: {scope}')
    elif pool is None or len(pool) == 0:
        print(f'no ESPN pool file — scope "{scope}" cannot be resolved')
        return []
    else:
        pool = pool.assign(player_id=pool['player_id'].astype(str))
        if scope == 'my_team':
            chosen = pool[(pool['espn_status'] == 'ONTEAM') & (pool['fantasy_team'] == our_team)]
        elif scope == 'free':
            chosen = pool[pool['espn_status'].isin(['FREEAGENT', 'WAIVERS'])]
        else:
            raise ValueError(f'unknown scope: {scope}')
        ids = [player_id for player_id in chosen['player_id'] if player_id in names.index]
    return sorted(((player_id, names[player_id]) for player_id in dict.fromkeys(ids)), key=lambda item: item[1])


def remaining_games_by_phase(game_results: pd.DataFrame, team: str, last_played: int) -> dict:
    """The team's games left in each league phase (support_player_card_summary.get_league_phases)."""
    return {
        phase: count_remaining_games(game_results, team, last_played if previous_end is None else max(last_played, previous_end), end)
        for phase, (previous_end, end) in get_league_phases().items()
    }


def _weekly_points(inputs: dict, player_id: str) -> dict:
    points = inputs['weekly_points']
    mine = points[points['player_id'] == str(player_id)]
    return {int(row['week']): float(row['pts_total']) for _, row in mine.iterrows()}


def _ctp(inputs: dict, player_id: str):
    table = inputs['ctp']
    if table is None:
        return None
    match = table[table['player_id'].astype(str) == str(player_id)]
    return float(match.iloc[0]['ctp']) if len(match) else None


def build_player_card(inputs: dict, player_id: str, player_name: str, with_comments: bool = True, warn: bool = True) -> dict:
    """{'rushing', 'receiving', 'summary'} dataframes for one player. with_comments=False skips the soft-comment column
    (the many-players summary does not need it)."""
    player_weekly, game_results = inputs['player_weekly'], inputs['game_results']
    gsis_id = find_gsis_id(inputs['player_usage'], player_id)
    if warn:
        for week, plays_att, plays_yd, stats_att, stats_yd in reconcile_rush_plays(inputs['rush_plays_with_kneels'], player_weekly, player_id, gsis_id):
            print(f'[warning] {player_name} rushing week {week}: play-by-play {plays_att} carries / {plays_yd} yd vs player_stats_weekly {stats_att} / {stats_yd}')
        for week, plays, recorded in reconcile_targets(inputs['targets'], player_weekly, player_id, gsis_id):
            print(f'[warning] {player_name} receiving week {week}: play-by-play targets/rec/yd {plays} vs player_stats_weekly {recorded}')
        for week, plays, recorded in reconcile_returns(inputs['returns'], player_weekly, player_id, gsis_id):
            print(f'[warning] {player_name} return yards week {week}: play-by-play {plays} vs player_stats_weekly {recorded}')

    rushing = build_rushing_table(player_weekly, game_results, player_id, inputs['projections'], inputs['pbp'], gsis_id)
    receiving = build_receiving_table(player_weekly, game_results, player_id, inputs['projections'], inputs['pbp'], gsis_id, inputs['player_usage'])
    if with_comments:
        for table, mode in ((rushing, 'rushing'), (receiving, 'receiving')):
            comments = build_soft_comments(player_id, mode, player_weekly, inputs['player_usage'], inputs['injury_log'], game_results,
                                           inputs['projections'], inputs['market_lines'])
            table['soft comment'] = table['week'].map(comments)

    last_played = inputs['last_played']
    team_by_week = get_team_by_week(player_weekly, player_id)
    identity = build_identity_table(player_name, player_weekly, player_id, inputs['projections'],
                                    compute_roster_rank(player_weekly, inputs['player_usage'], game_results, player_id), inputs['rosters'])
    snaps_unknown_weeks = {week for week, team in team_by_week.items() if (week, team) in inputs.get('missing_snaps', set())}
    summary = build_summary_table(identity, rushing, receiving, inputs['returns'], gsis_id, team_by_week, _weekly_points(inputs, player_id),
                                  _ctp(inputs, player_id), remaining_games_by_phase(game_results, team_by_week[last_played], last_played),
                                  (inputs['future_points'] or {}).get(str(player_id)) if inputs['future_points'] is not None else None,
                                  snaps_unknown_weeks)
    return {'rushing': rushing, 'receiving': receiving, 'summary': summary}

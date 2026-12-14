"""The Summary sheet of A_player_card: one row that aggregates the Rushing / Receiving tables (team per-game levels,
the player's last-3-games form), kick/punt return activity and league fantasy points. Pure logic, no I/O.

Rules (also on the Legend sheet):
  - "last 3 games" = the team's last three PLAYED games (byes skipped), whether or not the player was on the field;
  - volume columns (yards, TDs, shares, snap share, return count/yards, fantasy points) count a game the player did not
    play as 0; rate/ratio columns (ypc ratios, catch rate, ypt ratios) are averaged over the games where they exist;
  - player_games_last3 says in how many of those games the player was on the field;
  - team per-game columns are season to date over all played games;
  - ROS fantasy points are split by league phase: rest of the regular season (to week 13), playoffs (weeks 14-16) and the
    final (weeks 17-18). Main columns = the SUM OF ESPN's week-by-week projections (2_proj_espn_global_w_<NN>.xlsx /
    pool_proj_future, already under our league rules; each week has its own opponent, a bye adds nothing). The old rate
    estimate stays beside them as *_ctp = our annual CTP / 17 x games left (one number for every game, blind to the
    opponent). Playoff / final points assume the player's team plays those weeks and the fantasy team qualifies.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from support_player_card import _style, _ratio, return_counts

SEASON_GAMES = 17


def get_league_phases() -> dict:
    """The league calendar (user, 2026-10-06): 13 regular-season weeks, playoff weeks 14-16, final weeks 17-18.
    phase -> (last week of the previous phase, last week of this phase)."""
    return {'regular': (None, 13), 'playoff': (13, 16), 'final': (16, 18)}


def get_summary_columns() -> list:
    return [
        'player_name', 'nfl_team', 'fantasy_team', 'fantasy_position', 'roster_role', 'player_games_last3',
        'team_total_yd_per_game', 'team_rush_yd_per_game', 'team_pass_yd_per_game', 'team_rush_vs_pass_yd',
        'team_carries_per_game', 'team_targets_per_game', 'team_carries_vs_targets',
        'player_snap_pct_avg_last3', 'player_rush_yd_avg_last3', 'player_rush_td_sum_last3', 'player_carry_share_avg_last3',
        'player_vs_team_ypc_avg_last3', 'player_vs_opp_ypc_avg_last3',
        'player_rec_yd_avg_last3', 'player_rec_td_sum_last3', 'player_target_share_avg_last3', 'player_catch_rate_avg_last3',
        'player_vs_team_ypt_avg_last3', 'player_vs_opp_ypt_avg_last3',
        'team_returns_sum_last3', 'player_returns_sum_last3', 'player_return_yd_avg_last3',
        'fantasy_pts_total', 'fantasy_pts_avg_last3', 'fantasy_ctp_season',
        'fantasy_ros_games_regular', 'fantasy_pts_ros_regular', 'fantasy_ros_games_playoff', 'fantasy_pts_ros_playoff',
        'fantasy_ros_games_final', 'fantasy_pts_ros_final',
        'fantasy_pts_ros_regular_ctp', 'fantasy_pts_ros_playoff_ctp', 'fantasy_pts_ros_final_ctp',
    ]


def get_summary_styles() -> dict:
    styles = {column: _style('dec') for column in get_summary_columns()}
    for column in ('player_name', 'nfl_team', 'fantasy_team', 'fantasy_position', 'roster_role'):
        styles[column] = _style('text', rotate_header=False)
    styles['player_name']['width'] = 20
    styles['nfl_team']['width'] = 10
    styles['fantasy_team']['width'] = 14
    styles['fantasy_position']['width'] = 10
    styles['roster_role']['width'] = 11
    for column in ('team_total_yd_per_game', 'team_rush_yd_per_game', 'team_pass_yd_per_game', 'team_carries_per_game',
                   'team_targets_per_game'):
        styles[column] = _style('dec', header_fill='team')
    for column in ('team_rush_vs_pass_yd', 'team_carries_vs_targets', 'player_vs_team_ypc_avg_last3', 'player_vs_opp_ypc_avg_last3',
                   'player_vs_team_ypt_avg_last3', 'player_vs_opp_ypt_avg_last3'):
        styles[column] = _style('ratio')
    for column in ('player_snap_pct_avg_last3', 'player_carry_share_avg_last3', 'player_target_share_avg_last3',
                   'player_catch_rate_avg_last3'):
        styles[column] = _style('pct')
    for column in ('player_games_last3', 'player_rush_td_sum_last3', 'player_rec_td_sum_last3', 'team_returns_sum_last3',
                   'player_returns_sum_last3', 'fantasy_ros_games_regular', 'fantasy_ros_games_playoff', 'fantasy_ros_games_final'):
        styles[column] = _style('int')
    return styles


def _values(table: pd.DataFrame, column: str, weeks: list, zero_fill: bool) -> pd.Series:
    values = pd.to_numeric(table.set_index('week').reindex(weeks)[column], errors='coerce')
    return values.fillna(0) if zero_fill else values


def _mean(series: pd.Series):
    series = series.dropna()
    return float(series.mean()) if len(series) else None


def build_summary_table(identity: pd.DataFrame, rushing: pd.DataFrame, receiving: pd.DataFrame, returns: pd.DataFrame | None,
                        gsis_id, team_by_week: dict, weekly_points: dict, ctp, remaining_games: dict,
                        future_points: dict | None = None, snaps_unknown_weeks: set | None = None) -> pd.DataFrame:
    """identity = the one-row player_name / nfl_team / fantasy_team frame; weekly_points = {week: our league points};
    ctp = our annual CTP of the player (None when unknown); remaining_games = {'regular': n, 'playoff': n, 'final': n}
    (the team's games left in each league phase, see get_league_phases); future_points = {week: ESPN's projected points
    for the player} for the weeks still to play (None when ESPN's per-week projections were not fetched);
    snaps_unknown_weeks = weeks whose snap counts for the player's team are not published yet (a Monday game) — left
    out of the snap average instead of counting as 0 %."""
    played = rushing[rushing['state'] == 'played'].sort_values('week')
    played_weeks = played['week'].astype(int).tolist()
    last3 = played_weeks[-3:]
    row = identity.iloc[0].to_dict()

    def season_mean(table: pd.DataFrame, column: str):
        return _mean(_values(table, column, played_weeks, zero_fill=False))

    total_yd, rush_yd = season_mean(rushing, 'team_total_yd'), season_mean(rushing, 'team_rush_yd')
    pass_yd = total_yd - rush_yd if total_yd is not None and rush_yd is not None else None
    carries, targets = season_mean(rushing, 'team_carries'), season_mean(receiving, 'team_targets')
    row.update({
        'team_total_yd_per_game': total_yd, 'team_rush_yd_per_game': rush_yd, 'team_pass_yd_per_game': pass_yd,
        'team_rush_vs_pass_yd': _ratio(rush_yd, pass_yd),
        'team_carries_per_game': carries, 'team_targets_per_game': targets, 'team_carries_vs_targets': _ratio(carries, targets),
    })

    snaps = _values(receiving, 'player_snap_pct', last3, zero_fill=True)
    snaps[snaps.index.isin(snaps_unknown_weeks or ())] = np.nan   # not published yet ≠ 0 % snaps
    on_field = ((_values(receiving, 'player_snap_pct', last3, False).notna())
                | (_values(rushing, 'player_carries', last3, True) > 0) | (_values(receiving, 'player_targets', last3, True) > 0))
    row.update({
        'player_games_last3': int(on_field.sum()),
        'player_snap_pct_avg_last3': _mean(snaps),
        'player_rush_yd_avg_last3': _mean(_values(rushing, 'player_rush_yd', last3, True)),
        'player_rush_td_sum_last3': float(_values(rushing, 'player_rush_td', last3, True).sum()),
        'player_carry_share_avg_last3': _mean(_values(rushing, 'player_carry_share', last3, True)),
        'player_vs_team_ypc_avg_last3': _mean(_values(rushing, 'player_vs_team_ypc', last3, False)),
        'player_vs_opp_ypc_avg_last3': _mean(_values(rushing, 'player_vs_opp_ypc', last3, False)),
        'player_rec_yd_avg_last3': _mean(_values(receiving, 'player_rec_yd', last3, True)),
        'player_rec_td_sum_last3': float(_values(receiving, 'player_rec_td', last3, True).sum()),
        'player_target_share_avg_last3': _mean(_values(receiving, 'player_target_share', last3, True)),
        'player_catch_rate_avg_last3': _mean(_values(receiving, 'player_catch_rate', last3, False)),
        'player_vs_team_ypt_avg_last3': _mean(_values(receiving, 'player_vs_team_ypt', last3, False)),
        'player_vs_opp_ypt_avg_last3': _mean(_values(receiving, 'player_vs_opp_ypt', last3, False)),
    })

    # returns: team count = returns by the player's team in its last 3 games (the team that week), player = his own
    team_returns = [return_counts(returns, [week], team=team_by_week[week])[0] for week in last3]
    row['team_returns_sum_last3'] = None if returns is None else sum(team_returns)
    player_count, player_yards = return_counts(returns, last3, gsis_id=gsis_id)
    row['player_returns_sum_last3'] = player_count
    row['player_return_yd_avg_last3'] = player_yards / len(last3) if player_yards is not None and last3 else None
    rank = row.get('roster_rank') or ''
    row['roster_role'] = f'{rank} - Ret' if rank and player_count else rank

    points = [float(weekly_points.get(week, 0.0)) for week in played_weeks]
    row['fantasy_pts_total'] = sum(points)
    row['fantasy_pts_avg_last3'] = float(sum(points[-3:]) / len(points[-3:])) if points else None
    row['fantasy_ctp_season'] = ctp
    last_played = played_weeks[-1] if played_weeks else 0
    for phase, (previous_end, end) in get_league_phases().items():
        row[f'fantasy_ros_games_{phase}'] = remaining_games[phase]
        row[f'fantasy_pts_ros_{phase}_ctp'] = ctp / SEASON_GAMES * remaining_games[phase] if ctp is not None and not pd.isna(ctp) else None
        weeks_left = range(last_played if previous_end is None else max(last_played, previous_end), end)
        row[f'fantasy_pts_ros_{phase}'] = None if future_points is None else sum(future_points.get(week + 1, 0.0) for week in weeks_left)
    return pd.DataFrame([row], columns=get_summary_columns())


def get_summary_legend_rows() -> list:
    return [
        ('SUMMARY: last 3 games', 'The team\'s last three played games (byes skipped), whether or not the player was on the field. Volume columns (yards, TDs, shares, snap share, returns, fantasy points) count a game he did not play as 0; rate/ratio columns (vs_team / vs_opp, catch rate) are averaged over the games where they exist. player_games_last3 = in how many of them he was on the field.'),
        ('SUMMARY: team_*_per_game', 'Season to date over all played games: net total yards, rushing yards, passing yards (= total - rushing, net of sacks), carries and targets per game; team_rush_vs_pass_yd = rush yards / pass yards, team_carries_vs_targets = carries / targets.'),
        ('SUMMARY: *_avg_last3 / *_sum_last3', 'Average (or sum for TDs) of the matching Rushing / Receiving column over the last 3 games.'),
        ('SUMMARY: fantasy_position / roster_role', 'fantasy_position = ESPN position. roster_role = the player\'s rank among his NFL team\'s players at that position by offensive snaps over the team\'s last 3 played games (e.g. WR3; WR- = no snaps in them) — derived from snap counts because the depth-chart data is empty — plus " - Ret" when he made at least one kick/punt return in those games.'),
        ('SUMMARY: returns', 'Kick + punt returns (touchbacks, fair catches and out-of-bounds kicks are not returns) from play-by-play: team_returns_sum_last3 = returns made by the player\'s team, player_returns_sum_last3 = returns by the player, player_return_yd_avg_last3 = his return yards per game over the last 3 games.'),
        ('SUMMARY: fantasy_*', 'Our league scoring (4_scoring_calc_league_w_NN / week_actual_calc, matches ESPN): total so far and average of the last 3 games (a missed game = 0). fantasy_ros_games_<phase> = the team\'s remaining games in that part of the league calendar: regular = rest of the weeks to 13, playoff = weeks 14-16, final = weeks 17-18 (assumes the team plays those weeks and the fantasy team qualifies). fantasy_pts_ros_<phase> = SUM of ESPN\'s week-by-week projections for those weeks (pool_proj_future, under our league rules; every week has its own opponent, a bye adds 0) — blank when run_fetch_future_proj.py has not been run. fantasy_pts_ros_<phase>_ctp = the old rate estimate: our annual CTP (fantasy_ctp_season, full-season basis, ctp_our_league) / 17 x games left — the same number for every game, blind to the opponent; kept for comparison.'),
    ]


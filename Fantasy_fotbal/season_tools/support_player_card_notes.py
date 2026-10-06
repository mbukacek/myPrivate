"""The "soft comment" column of A_player_card: a short, fact-based note on the unusual circumstances of each week —
the player's own injury status or absence, relevant teammates missing (injury log + snap data), a lopsided score,
a low snap share; on the projection row: current injury statuses of the player and relevant teammates plus the
betting line. Pure logic, no I/O.

Only what the data says is written. A teammate who did not play with no injury entry is reported as such
("důvod v datech není"), never guessed. Injury-log statuses: IR and suspension persist until a newer entry;
QUESTIONABLE / DOUBTFUL / OUT only count for 10 days after the report (older ones are stale).
"""
from __future__ import annotations

import pandas as pd

from support_ids import normalize_team
from support_player_card import _player_team_by_week

PERSISTENT_STATUSES = ('INJURED RESERVE', 'SUSPENSION')
FLAGGED_STATUSES = ('INJURED RESERVE', 'SUSPENSION', 'OUT', 'DOUBTFUL', 'QUESTIONABLE')
STATUS_LABELS = {'INJURED RESERVE': 'IR', 'SUSPENSION': 'suspenze', 'OUT': 'OUT', 'DOUBTFUL': 'DOUBTFUL', 'QUESTIONABLE': 'QUESTIONABLE'}


def get_stale_days() -> int:
    return 10


def get_role_thresholds() -> dict:
    """A teammate counts as relevant to a sheet when, in ANY played week, he had at least this many carries (rushing)
    or targets (receiving)."""
    return {'rushing': ('rush_att', 5), 'receiving': ('targets', 4)}


def get_qb_role_attempts() -> int:
    """A quarterback is relevant when he threw at least this many passes in any played week."""
    return 15


def get_blowout_margin() -> int:
    return 14


def prepare_injury_log(injury_log: pd.DataFrame | None) -> pd.DataFrame:
    if injury_log is None or len(injury_log) == 0:
        return pd.DataFrame(columns=['player_id', 'ts', 'status'])
    log = injury_log.copy()
    log['player_id'] = log['player_id'].astype(str)
    log['ts'] = pd.to_datetime(log['report_date'], utc=True, errors='coerce')
    return log.dropna(subset=['ts']).sort_values('ts')[['player_id', 'ts', 'status']]


def status_at(log: pd.DataFrame, player_id: str, cutoff: pd.Timestamp):
    """Flagged injury status of a player in force at `cutoff` (latest entry at or before it), else None."""
    entries = log[(log['player_id'] == str(player_id)) & (log['ts'] <= cutoff)]
    if len(entries) == 0:
        return None
    latest = entries.iloc[-1]
    status = str(latest['status'])
    if status not in FLAGGED_STATUSES:
        return None
    if status not in PERSISTENT_STATUSES and (cutoff - latest['ts']).days > get_stale_days():
        return None
    return status


def _label(status) -> str:
    return STATUS_LABELS.get(status, str(status))


def _game_info(game_results: pd.DataFrame, team: str, week: int):
    """(game date as UTC timestamp, score margin of `team`) of its played game, else (None, None)."""
    games = game_results[(game_results['game_type'] == 'REG') & (game_results['week'] == week)]
    for _, game in games.iterrows():
        if team in (game['home_team'], game['away_team']):
            date = pd.to_datetime(game['game_date'], utc=True, errors='coerce')
            if pd.isna(game['home_score']) or pd.isna(game['away_score']):
                return date, None
            margin = game['home_score'] - game['away_score'] if team == game['home_team'] else game['away_score'] - game['home_score']
            return date, float(margin)
    return None, None


def _role_players(player_weekly: pd.DataFrame, team_by_week: dict, player_id: str, mode: str) -> pd.DataFrame:
    """Teammates (same team in some week) whose best week reached the role threshold, strongest first:
    player_id, player_name, pos, best."""
    column, threshold = get_role_thresholds()[mode]
    stats = player_weekly.copy()
    stats['player_id'] = stats['player_id'].astype(str)
    for name in (column, 'pass_att'):
        stats[name] = pd.to_numeric(stats[name], errors='coerce').fillna(0)
    # a quarterback's role is passing (a QB change moves both sheets), everyone else's the sheet's own touches
    stats['role_value'] = stats[column].where(stats['pos'] != 'QB', stats['pass_att'] * threshold / get_qb_role_attempts())
    teams = set(team_by_week.values())
    stats = stats[stats['team'].isin(teams) & (stats['player_id'] != str(player_id))]
    best = stats.groupby(['player_id', 'player_name', 'pos'], as_index=False)['role_value'].max().rename(columns={'role_value': 'best'})
    return best[best['best'] >= threshold].sort_values('best', ascending=False)


def _played_weeks(player_weekly: pd.DataFrame, player_usage: pd.DataFrame | None) -> set:
    """(player_id, week) pairs with any stats or usage row — the player was on the field."""
    keys = set(zip(player_weekly['player_id'].astype(str), player_weekly['week']))
    if player_usage is not None and len(player_usage):
        keys |= set(zip(player_usage['player_id'].astype(str), player_usage['week']))
    return keys


def _betting_line(market_lines: pd.DataFrame | None, team: str, week: int):
    if market_lines is None or len(market_lines) == 0:
        return None
    lines = market_lines[(market_lines['week'] == week) & (market_lines['nfl_team'].map(normalize_team) == normalize_team(team))]
    if len(lines) == 0:
        return None
    line = lines.iloc[0]
    return f"kurzy: spread {line['team_spread']:+g}, O/U {line['over_under']:g}, implied body týmu {line['implied_team_points']:g}"


def build_soft_comments(player_id: str, mode: str, player_weekly: pd.DataFrame, player_usage: pd.DataFrame | None,
                        injury_log: pd.DataFrame | None, game_results: pd.DataFrame,
                        projections: pd.DataFrame | None = None, market_lines: pd.DataFrame | None = None) -> dict:
    """week -> comment text (weeks without anything unusual are left out). mode: 'rushing' | 'receiving'."""
    player_weekly = player_weekly.copy()
    player_weekly['player_id'] = player_weekly['player_id'].astype(str)
    rows = player_weekly[player_weekly['player_id'] == str(player_id)]
    if len(rows) == 0:
        return {}
    last_played = int(player_weekly['week'].max())
    weeks = list(range(1, last_played + 2))
    team_by_week = _player_team_by_week(rows, weeks)
    log = prepare_injury_log(injury_log)
    roles = _role_players(player_weekly, team_by_week, player_id, mode)
    on_field = _played_weeks(player_weekly, player_usage)
    usage_by_week = {}
    if player_usage is not None and len(player_usage):
        usage = player_usage[player_usage['player_id'].astype(str) == str(player_id)]
        usage_by_week = usage.set_index('week').to_dict('index')
    team_of = player_weekly.groupby('player_id')['team'].agg(lambda teams: set(teams)).to_dict()
    now = log['ts'].max() if len(log) else pd.Timestamp.now(tz='UTC')

    comments = {}
    for week in weeks:
        team = team_by_week[week]
        date, margin = _game_info(game_results, team, week)
        parts = []
        if week <= last_played:
            if date is None:
                continue
            cutoff = date + pd.Timedelta(1, 'D')
            own_status = status_at(log, player_id, cutoff)
            played = (str(player_id), week) in on_field
            if not played:
                parts.append(f'nehrál ({_label(own_status)})' if own_status else 'nehrál (důvod v datech není)')
            else:
                if own_status:
                    parts.append(f'hráč {_label(own_status)} před zápasem')
                pct = usage_by_week.get(week, {}).get('offense_pct')
                if pct is not None and not pd.isna(pct) and pct < 0.5:
                    parts.append(f'nízký podíl snapů ({pct:.0%})')
            absent = []
            for _, mate in roles.iterrows():
                if team not in team_of.get(mate['player_id'], set()) or (mate['player_id'], week) in on_field:
                    continue
                status = status_at(log, mate['player_id'], cutoff)
                absent.append(f"{mate['player_name']} ({mate['pos']}, {_label(status) if status else 'důvod v datech není'})")
            if absent:
                parts.append('spoluhráč nehrál: ' + ', '.join(absent[:3]))
            if margin is not None and abs(margin) >= get_blowout_margin():
                parts.append(f"rozhodnutý zápas ({'výhra' if margin > 0 else 'porážka'} o {abs(margin):g})")
        else:
            if date is None:   # bye week
                continue
            own_status = status_at(log, player_id, now)
            if projections is not None and len(projections):
                own = projections[projections['player_id'].astype(str) == str(player_id)]
                if len(own) and str(own.iloc[0].get('injury_status')) in FLAGGED_STATUSES:
                    own_status = str(own.iloc[0]['injury_status'])
            if own_status:
                parts.append(f'hráč {_label(own_status)}')
            flagged = []
            for _, mate in roles.iterrows():
                if team not in team_of.get(mate['player_id'], set()):
                    continue
                status = status_at(log, mate['player_id'], now)
                if projections is not None and len(projections):
                    pool = projections[projections['player_id'].astype(str) == mate['player_id']]
                    if len(pool) and str(pool.iloc[0].get('injury_status')) in FLAGGED_STATUSES:
                        status = str(pool.iloc[0]['injury_status'])
                if status:
                    flagged.append(f"{mate['player_name']} ({mate['pos']}, {_label(status)})")
            if flagged:
                parts.append('spoluhráči ve zdravotním seznamu: ' + ', '.join(flagged[:4]))
            line = _betting_line(market_lines, team, week)
            if line:
                parts.append(line)
        if parts:
            comments[week] = '; '.join(parts)
    return comments


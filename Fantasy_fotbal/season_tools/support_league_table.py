"""League table — the real standings of ESPN league 725845 (added 2026-11-25).

This league does NOT rank by head-to-head record alone: every week each team earns one "win" for
beating its opponent AND one more for finishing among the week's top-5 scores (one "loss" for
each it misses), so a week is worth 2 decisions and the ESPN table shows e.g. 15–7 after 11 weeks.
Computing standings from matchup results only (as was done by hand on 2026-11-25: "8–3, safely
in the playoffs, chasing 1st") gets both the order and the stakes of each week wrong — a narrow
H2H loss in a low-scoring week can still be a 1–1 week, a big score in a loss still earns a point.

Pure functions over 5_roster_espn_league_y.xlsx/matchup_schedule; nothing here fetches or writes.
Ties at the top-N cutoff: every team scoring at least the N-th best score gets the point (ESPN's
own tie rule is not documented; it has not happened yet this season).
"""
from __future__ import annotations

import pandas as pd

from support_workbook_io import is_missing_value


def get_standings_rules() -> dict:
    return {'top_n_bonus': 5}


def weekly_team_results(matchups: pd.DataFrame, top_n: int | None = None, only_locked: bool = True) -> pd.DataFrame:
    """matchup_schedule -> one row per (week, team): score, opponent, H2H result, the week's score
    rank, top-N point, the N-th best score that week (cutoff) and the margin to it."""
    top_n = top_n or get_standings_rules()['top_n_bonus']
    columns = ['week', 'team', 'score', 'opponent', 'opponent_score', 'h2h_w', 'h2h_l', 'h2h_t', 'score_rank', 'top_n_w', 'top_n_l',
               'top_n_cutoff', 'margin_to_cutoff', 'week_w', 'week_l']
    if matchups is None or len(matchups) == 0:
        return pd.DataFrame(columns=columns)
    m = matchups.copy()
    if only_locked and 'result_locked' in m.columns:
        m = m[m['result_locked'].astype(str).str.lower().isin(['true', '1'])]
    m = m.dropna(subset=['score_home', 'score_away'])
    rows = []
    for record in m.to_dict('records'):
        for side, other in (('home', 'away'), ('away', 'home')):
            score, opp = float(record[f'score_{side}']), float(record[f'score_{other}'])
            winner = record.get('winner')
            if winner in ('HOME', 'AWAY'):
                won = (winner == 'HOME') == (side == 'home')
                tie = False
            else:
                won, tie = score > opp, score == opp
            rows.append({'week': int(record['week']), 'team': record[f'team_{side}'], 'score': score, 'opponent': record[f'team_{other}'],
                         'opponent_score': opp, 'h2h_w': int(won and not tie), 'h2h_l': int(not won and not tie), 'h2h_t': int(tie)})
    table = pd.DataFrame(rows)
    if len(table) == 0:
        return pd.DataFrame(columns=columns)
    table['score_rank'] = table.groupby('week')['score'].rank(method='min', ascending=False).astype(int)
    cutoff = table.groupby('week')['score'].apply(lambda s: s.sort_values(ascending=False).iloc[min(top_n, len(s)) - 1])
    table['top_n_cutoff'] = table['week'].map(cutoff)
    table['top_n_w'] = (table['score'] >= table['top_n_cutoff']).astype(int)
    table['top_n_l'] = 1 - table['top_n_w']
    table['margin_to_cutoff'] = (table['score'] - table['top_n_cutoff']).round(2)
    table['week_w'] = table['h2h_w'] + table['top_n_w']
    table['week_l'] = table['h2h_l'] + table['top_n_l']
    return table.reindex(columns=columns).sort_values(['week', 'score'], ascending=[True, False]).reset_index(drop=True)


def standings_table(weekly: pd.DataFrame) -> pd.DataFrame:
    """weekly_team_results -> the ESPN-style table: W/L/T over both point kinds, PCT, games back,
    plus the split (h2h_w, top_n_w), points for/against and the last 3 weeks' form."""
    columns = ['rank', 'team', 'W', 'L', 'T', 'PCT', 'GB', 'h2h_w', 'h2h_l', 'top_n_w', 'PF', 'PA', 'form_last3']
    if weekly is None or len(weekly) == 0:
        return pd.DataFrame(columns=columns)
    agg = weekly.groupby('team').agg(
        W=('week_w', 'sum'), L=('week_l', 'sum'), T=('h2h_t', 'sum'), h2h_w=('h2h_w', 'sum'), h2h_l=('h2h_l', 'sum'),
        top_n_w=('top_n_w', 'sum'), PF=('score', 'sum'), PA=('opponent_score', 'sum'),
    ).reset_index()
    games = agg['W'] + agg['L'] + agg['T']
    agg['PCT'] = ((agg['W'] + 0.5 * agg['T']) / games.where(games > 0)).round(3)
    agg = agg.sort_values(['W', 'PF'], ascending=False).reset_index(drop=True)
    leader = agg.iloc[0]
    agg['GB'] = (((leader['W'] - agg['W']) + (agg['L'] - leader['L'])) / 2).round(1)
    agg['rank'] = range(1, len(agg) + 1)
    last_weeks = sorted(weekly['week'].unique())[-3:]
    form = weekly[weekly['week'].isin(last_weeks)].sort_values('week').groupby('team').apply(
        lambda g: ' '.join(f"{int(w)}–{int(l)}" for w, l in zip(g['week_w'], g['week_l'])), include_groups=False)
    agg['form_last3'] = agg['team'].map(form)
    agg['PF'] = agg['PF'].round(1)
    agg['PA'] = agg['PA'].round(1)
    return agg.reindex(columns=columns)


def top_n_cutoff_history(weekly: pd.DataFrame, our_team: str | None = None) -> pd.DataFrame:
    """Per week: the N-th best score (what it took to earn the top-N point), the (N+1)-th, the
    week's best, and — when our_team is given — our score, rank and margin to the cutoff."""
    columns = ['week', 'top_n_cutoff', 'first_out_score', 'best_score', 'median_score', 'our_score', 'our_rank', 'our_margin']
    if weekly is None or len(weekly) == 0:
        return pd.DataFrame(columns=columns)
    top_n = get_standings_rules()['top_n_bonus']
    rows = []
    for week, group in weekly.groupby('week'):
        scores = group['score'].sort_values(ascending=False).tolist()
        ours = group[group['team'] == our_team] if our_team else group.iloc[0:0]
        rows.append({
            'week': int(week), 'top_n_cutoff': scores[min(top_n, len(scores)) - 1],
            'first_out_score': scores[top_n] if len(scores) > top_n else None, 'best_score': scores[0],
            'median_score': round(float(pd.Series(scores).median()), 2),
            'our_score': float(ours['score'].iloc[0]) if len(ours) else None,
            'our_rank': int(ours['score_rank'].iloc[0]) if len(ours) else None,
            'our_margin': float(ours['margin_to_cutoff'].iloc[0]) if len(ours) else None,
        })
    return pd.DataFrame(rows).reindex(columns=columns)


def cutoff_target(history: pd.DataFrame, last_weeks: int = 4) -> float | None:
    """A planning number for the coming week: the highest top-N cutoff of the last `last_weeks`
    weeks (a lineup aiming at the average cutoff misses the point half the time)."""
    if history is None or len(history) == 0:
        return None
    values = [v for v in history.sort_values('week')['top_n_cutoff'].tail(last_weeks) if not is_missing_value(v)]
    return round(max(values), 1) if values else None

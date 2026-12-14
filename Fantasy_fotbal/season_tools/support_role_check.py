"""Role check — the pure logic behind the 'declared vs real role' columns of A_week_focus,
A_free_agent_analysis and A_week_review (added 2026-11-25 after the week 11 loss).

Why it exists: on 2026-11-19 Xavier Hutchinson was started over KaVontae Turpin because he was
'WR2 with 76–82 % snaps' — but three straight TDs were carrying him (5–6 pts a game without them,
3 targets in week 11 → 1.3 pts), while Turpin was dismissed on '17 % snaps', which says nothing
about a returner. 22 points lost, and with them both standings points of the week. This module
puts the numbers that would have caught both mistakes next to every RB/WR/TE:

  - DECLARED role: depth_chart_current rank at the player's own position and as KR/PR.
  - REAL role over the last 3 games played: snap share, target share, WOPR, carries and the
    player's share of his team's RB carries, kick/punt returns actually made (play-by-play) and
    his share of the kickoffs his team returned.
  - SCORING SHAPE over the last 4 games: TD share of OFFENSE points (returns excluded — with them
    Hutchinson's 59 % read as 39 %), offense points without TDs, average without TDs, share from
    returns; floor/median/ceiling (20th/50th/80th percentile) over the last 6.
  - xFP: points the player's opportunities are worth at league-average efficiency, under this
    league's own point values — targets × yards/target, carries × yards/carry, TD rate per
    opportunity, returns × yards/return. Unlike last week's points, it doesn't follow lucky TDs.
  - flags (get_role_flag_legend) and a short Czech verdict.

Works only on DataFrames already read from disk (support_role_check_loader.py does the reading);
nothing here fetches or writes.
"""
from __future__ import annotations

import pandas as pd

from support_workbook_io import is_missing_value

SKILL_POSITIONS = ('RB', 'WR', 'TE')


def get_role_check_thresholds() -> dict:
    """Tuning knobs, one place. Chosen against the 2026 weeks 5–11 cases that motivated them
    (Hutchinson, Turpin, Barion Brown, Rachaad White, Anthony Tyus III) — see FANTASY.md §11."""
    return {
        'usage_games': 3,            # real-role window (games played)
        'scoring_games': 4,          # TD-share / no-TD average window
        'range_games': 6,            # floor/median/ceiling window
        'wr_low_target_share': 0.15,  # declared WR1/WR2/TE1 below this = ROLE_MISMATCH
        'rb_low_carry_share': 0.45,   # declared RB1 below this share of team RB carries = ROLE_MISMATCH
        'td_dependent_share': 0.45,   # TD points / OFFENSE points (returns excluded) over scoring_games
        'td_dependent_max_no_td': 6.0,  # ... and offense points without TDs per game below this
        'returner_share': 0.50,       # return points / all points -> RETURNER (ignore offense snaps)
        'return_role_min_team_returns': 2,  # team returned at least this many kickoffs in the last game
        'return_role_back_min': 3,    # returns in the last game after 0 the game before -> RETURN_ROLE_BACK
        'undeclared_returns_per_game': 2.5,  # real returner not listed as KR1/PR1
        'targets_falling_ratio': 0.6,  # last game targets < this × average of the 2 before
        'targets_falling_min_avg': 5.0,
        'xfp_gap': 3.0,               # |ESPN projection − xFP| at least this -> XFP_GAP
        'small_sample_games': 2,      # fewer games played with the current team in the usage window
    }


def get_role_flag_legend() -> dict:
    """flag -> (short Czech phrase, rule)."""
    return {
        'ROLE_MISMATCH': ('deklarovaná role nesedí s realitou', 'na depth chartu WR1/WR2/TE1, ale podíl na targetech za poslední 3 zápasy < 15 %; nebo RB1 s < 45 % běhů RB svého týmu'),
        'TD_DEPENDENT': ('body z útoku drží touchdowny', 'za poslední 4 zápasy tvoří TD ≥ 45 % bodů z útoku (bez returnů) a útok bez TD dává < 6 b. na zápas'),
        'BACK_FROM_ABSENCE': ('první zápas po absenci — role se teprve ustaluje', 'v týdnu před posledním zápasem jeho tým hrál, on ne (zranění, neaktivní); poslední zápas proto málo vypovídá'),
        'TARGETS_FALLING': ('ubývají targety', 'targety v posledním zápase < 60 % průměru dvou předchozích (průměr ≥ 5)'),
        'RETURNER': ('body z returnů — snapy v útoku nehodnotit', 'returny tvoří ≥ 50 % bodů za poslední 4 zápasy; rozhoduje počet returnů, ne podíl útočných snapů'),
        'RETURN_ROLE_LOST': ('na papíře returner, v posledním zápase nevracel', 'KR1 na depth chartu, ale 0 kick returnů v posledním zápase, přestože tým vracel ≥ 2 kickoffy'),
        'RETURN_ROLE_BACK': ('returny se vrátily', 'v posledním zápase ≥ 3 returny, v předchozím odehraném 0'),
        'RETURN_ROLE_UNDECLARED': ('skutečný returner mimo KR1/PR1', 'za poslední 3 zápasy ≥ 2,5 returnu na zápas, ale na depth chartu není KR1 ani PR1'),
        'XFP_GAP': ('ESPN a objem příležitostí se rozcházejí', '|projekce ESPN − xFP| ≥ 3 b. (xFP = body za příležitosti při ligově průměrné efektivitě)'),
        'SMALL_SAMPLE': ('málo dat o roli', 'za okno posledních 3 zápasů odehrál < 2 zápasy (nový v týmu, návrat ze zranění)'),
    }


def _opt(value):
    return None if is_missing_value(value) else float(value)


def _num(value) -> float:
    return 0.0 if is_missing_value(value) else float(value)


def _round(value, digits: int = 2):
    return None if value is None else round(float(value), digits)


def opportunity_point_values(league_scoring_rules: pd.DataFrame) -> dict:
    """4_scoring_calc_league_y.xlsx/league_scoring_rules ('ABBR — label', value) -> the per-unit
    points xFP needs. Missing rules count 0 (a league without return scoring gets no return xFP)."""
    by_abbr = {}
    for name, value in zip(league_scoring_rules['rule_name'], league_scoring_rules['value']):
        by_abbr[str(name).split()[0]] = _num(value)
    return {
        'rush_yd': by_abbr.get('RY', 0.0), 'rec_yd': by_abbr.get('REY', 0.0),
        'rush_td': by_abbr.get('RTD', 0.0), 'rec_td': by_abbr.get('RETD', 0.0),
        'kr_yd': by_abbr.get('KR', 0.0), 'pr_yd': by_abbr.get('PR', 0.0),
        'kr_td': by_abbr.get('KRTD', 0.0), 'pr_td': by_abbr.get('PRTD', 0.0),
    }


def build_returns_by_player_week(pbp: pd.DataFrame) -> pd.DataFrame:
    """Play-by-play -> one row per (returner gsis_id, week): kr_n, kr_yds, pr_n, pr_yds. Counts only
    plays with a named returner (a touchback or fair catch has none)."""
    columns = ['gsis_id', 'week', 'kr_n', 'kr_yds', 'pr_n', 'pr_yds']
    if pbp is None or len(pbp) == 0:
        return pd.DataFrame(columns=columns)
    yards = pd.to_numeric(pbp.get('return_yards'), errors='coerce').fillna(0.0)
    kicks = pbp[(pbp['play_type'] == 'kickoff') & pbp['kickoff_returner_player_id'].notna()]
    punts = pbp[(pbp['play_type'] == 'punt') & pbp['punt_returner_player_id'].notna()]
    kr = kicks.assign(_y=yards[kicks.index]).groupby(['kickoff_returner_player_id', 'week']).agg(kr_n=('_y', 'size'), kr_yds=('_y', 'sum'))
    pr = punts.assign(_y=yards[punts.index]).groupby(['punt_returner_player_id', 'week']).agg(pr_n=('_y', 'size'), pr_yds=('_y', 'sum'))
    kr.index.names = ['gsis_id', 'week']
    pr.index.names = ['gsis_id', 'week']
    merged = kr.join(pr, how='outer').fillna(0.0).reset_index()
    return merged.reindex(columns=columns)


def build_team_return_volume(pbp: pd.DataFrame) -> pd.DataFrame:
    """Play-by-play -> one row per (team, week): kickoffs the team RETURNED (named returner) and
    punts it returned. nflverse convention: on a kickoff posteam is the RECEIVING team, on a punt
    posteam is the PUNTING team (so the returning team is defteam)."""
    columns = ['team', 'week', 'team_kr_n', 'team_pr_n']
    if pbp is None or len(pbp) == 0:
        return pd.DataFrame(columns=columns)
    kicks = pbp[(pbp['play_type'] == 'kickoff') & pbp['kickoff_returner_player_id'].notna()]
    punts = pbp[(pbp['play_type'] == 'punt') & pbp['punt_returner_player_id'].notna()]
    kr = kicks.groupby(['posteam', 'week']).size().rename('team_kr_n')
    pr = punts.groupby(['defteam', 'week']).size().rename('team_pr_n')
    kr.index.names = ['team', 'week']
    pr.index.names = ['team', 'week']
    return pd.concat([kr, pr], axis=1).fillna(0.0).reset_index().reindex(columns=columns)


def build_league_rates(player_stats: pd.DataFrame, returns: pd.DataFrame) -> dict:
    """League-average efficiency per opportunity, this season so far: {pos: {rec_ypt, rec_tdpt,
    rush_ypc, rush_tdpc}} for RB/WR/TE plus kr_ypr / pr_ypr (yards per return, every returner).
    Pooled sums (not means of per-player ratios), so low-volume outliers don't move them."""
    rates = {}
    for pos in SKILL_POSITIONS:
        rows = player_stats[player_stats['pos'] == pos] if len(player_stats) else player_stats
        targets = _num(pd.to_numeric(rows.get('targets'), errors='coerce').sum()) if len(rows) else 0.0
        carries = _num(pd.to_numeric(rows.get('rush_att'), errors='coerce').sum()) if len(rows) else 0.0
        def total(col):
            return _num(pd.to_numeric(rows.get(col), errors='coerce').sum()) if len(rows) else 0.0
        rates[pos] = {
            'rec_ypt': total('rec_yd') / targets if targets else 0.0,
            'rec_tdpt': total('rec_td') / targets if targets else 0.0,
            'rush_ypc': total('rush_yd') / carries if carries else 0.0,
            'rush_tdpc': total('rush_td') / carries if carries else 0.0,
        }
    kr_n = _num(returns['kr_n'].sum()) if len(returns) else 0.0
    pr_n = _num(returns['pr_n'].sum()) if len(returns) else 0.0
    rates['kr_ypr'] = _num(returns['kr_yds'].sum()) / kr_n if kr_n else 0.0
    rates['pr_ypr'] = _num(returns['pr_yds'].sum()) / pr_n if pr_n else 0.0
    return rates


def expected_points(pos: str, targets, carries, kr_n, pr_n, rates: dict, point_values: dict) -> float:
    """xFP of one game's opportunities at league-average efficiency (return TDs left out — too rare
    to price per return, and the same for every returner)."""
    pos_rates = rates.get(pos) or {'rec_ypt': 0.0, 'rec_tdpt': 0.0, 'rush_ypc': 0.0, 'rush_tdpc': 0.0}
    t, c = _num(targets), _num(carries)
    return (
        t * pos_rates['rec_ypt'] * point_values['rec_yd'] + t * pos_rates['rec_tdpt'] * point_values['rec_td']
        + c * pos_rates['rush_ypc'] * point_values['rush_yd'] + c * pos_rates['rush_tdpc'] * point_values['rush_td']
        + _num(kr_n) * rates.get('kr_ypr', 0.0) * point_values['kr_yd'] + _num(pr_n) * rates.get('pr_ypr', 0.0) * point_values['pr_yd']
    )


def build_player_week_history(points: pd.DataFrame, usage: pd.DataFrame, returns: pd.DataFrame, team_returns: pd.DataFrame) -> pd.DataFrame:
    """One row per (player_id, week) the player PLAYED (any offense or special-teams snap, or a
    return, or non-zero points): points split (pts_total/pts_td/pts_return/pts_yardage) from
    week_actual_calc, usage (offense_pct, target_share, wopr, targets, carries, team) from nflverse,
    returns made and the team's returned kickoffs, and the player's share of team RB carries."""
    columns = ['player_id', 'week', 'team', 'pts_total', 'pts_td', 'pts_return', 'pts_yardage', 'offense_pct', 'target_share', 'wopr',
               'targets', 'carries', 'rb_carry_share', 'kr_n', 'kr_yds', 'pr_n', 'pr_yds', 'team_kr_n', 'team_pr_n']
    if usage is None or len(usage) == 0:
        return pd.DataFrame(columns=columns)
    u = usage.copy()
    u['player_id'] = u['player_id'].astype(str)
    u['week'] = pd.to_numeric(u['week'], errors='coerce')
    snaps = pd.to_numeric(u.get('offense_snaps'), errors='coerce').fillna(0) + pd.to_numeric(u.get('st_snaps'), errors='coerce').fillna(0)
    u = u[snaps > 0]
    rb = u[u['pos'] == 'RB']
    team_rb_carries = rb.groupby(['team', 'week'])['carries'].sum().rename('_team_rb_carries')
    u = u.merge(team_rb_carries, left_on=['team', 'week'], right_index=True, how='left')
    u['rb_carry_share'] = [(_num(c) / t) if (pos == 'RB' and _num(t) > 0) else None
                           for c, t, pos in zip(u['carries'], u['_team_rb_carries'], u['pos'])]
    if len(returns):
        u = u.merge(returns, on=['gsis_id', 'week'], how='left')
    if len(team_returns):
        u = u.merge(team_returns, on=['team', 'week'], how='left')
    if points is not None and len(points):
        p = points.copy()
        p['player_id'] = p['player_id'].astype(str)
        p['week'] = pd.to_numeric(p['week'], errors='coerce')
        p = p.drop_duplicates(['player_id', 'week'], keep='last')
        u = u.merge(p[['player_id', 'week', 'pts_total', 'pts_td', 'pts_return', 'pts_yardage']], on=['player_id', 'week'], how='left')
    for col in ('kr_n', 'kr_yds', 'pr_n', 'pr_yds', 'team_kr_n', 'team_pr_n'):
        u[col] = pd.to_numeric(u.get(col), errors='coerce').fillna(0.0) if col in u.columns else 0.0
    team_weeks = set(zip(u['team'], u['week']))
    player_weeks = set(zip(u['player_id'], u['week']))
    u['missed_prev_week'] = [((team, week - 1) in team_weeks) and ((pid, week - 1) not in player_weeks)
                             for pid, team, week in zip(u['player_id'], u['team'], u['week'])]
    return u.reindex(columns=columns + ['missed_prev_week']).sort_values(['player_id', 'week']).reset_index(drop=True)


def declared_roles(depth_chart: pd.DataFrame) -> dict:
    """{player_id: {'pos_rank': 'WR2', 'kr_rank': 1, 'pr_rank': None}} from depth_chart_current
    (best rank per position code)."""
    result = {}
    if depth_chart is None or len(depth_chart) == 0:
        return result
    chart = depth_chart.dropna(subset=['player_id', 'pos_rank'])
    for row in chart.sort_values('pos_rank').to_dict('records'):
        player_id = str(row['player_id']).split('.')[0]
        entry = result.setdefault(player_id, {'pos_rank': None, 'kr_rank': None, 'pr_rank': None})
        code, rank = row['pos_abb'], int(row['pos_rank'])
        if code == 'KR':
            entry['kr_rank'] = entry['kr_rank'] or rank
        elif code == 'PR':
            entry['pr_rank'] = entry['pr_rank'] or rank
        elif code in SKILL_POSITIONS and entry['pos_rank'] is None:
            entry['pos_rank'] = f'{code}{rank}'
    return result


def _declared_label(declared: dict) -> str:
    parts = [declared.get('pos_rank')] if declared.get('pos_rank') else []
    if declared.get('kr_rank'):
        parts.append(f"KR{declared['kr_rank']}")
    if declared.get('pr_rank'):
        parts.append(f"PR{declared['pr_rank']}")
    return ' '.join(parts) if parts else '–'


def _mean(values) -> float | None:
    clean = [float(v) for v in values if not is_missing_value(v)]
    return sum(clean) / len(clean) if clean else None


def summarize_player(pos: str, games: pd.DataFrame, declared: dict, rates: dict, point_values: dict, espn_proj=None) -> dict:
    """games: this player's build_player_week_history rows up to (not including) the target week,
    any order. Returns the role-check row fields (without player identity)."""
    th = get_role_check_thresholds()
    games = games.sort_values('week')
    usage_games = games.tail(th['usage_games'])
    scoring_games = games[games['pts_total'].notna()].tail(th['scoring_games'])
    range_games = games[games['pts_total'].notna()].tail(th['range_games'])
    last = games.iloc[-1].to_dict() if len(games) else {}
    before = games.iloc[-2].to_dict() if len(games) >= 2 else {}

    xfp_values = [expected_points(pos, r['targets'], r['carries'], r['kr_n'], r['pr_n'], rates, point_values) for r in usage_games.to_dict('records')]
    pts_sum = _num(scoring_games['pts_total'].sum()) if len(scoring_games) else 0.0
    td_sum = _num(scoring_games['pts_td'].sum()) if len(scoring_games) else 0.0
    ret_sum = _num(scoring_games['pts_return'].sum()) if len(scoring_games) else 0.0
    offense_sum = pts_sum - ret_sum
    n_scoring = len(scoring_games)
    quantiles = range_games['pts_total'].astype(float).quantile([0.2, 0.5, 0.8]).tolist() if len(range_games) else [None, None, None]

    team_kr_last = _num(last.get('team_kr_n'))
    kr_share_l3 = (_num(usage_games['kr_n'].sum()) / _num(usage_games['team_kr_n'].sum())) if len(usage_games) and _num(usage_games['team_kr_n'].sum()) else None
    summary = {
        'declared_role': _declared_label(declared),
        'games_in_window': len(usage_games),
        'last_game_week': int(last['week']) if last else None,
        'snap_pct_l3': _round(_mean(usage_games['offense_pct']), 2) if len(usage_games) else None,
        'target_share_l3': _round(_mean(usage_games['target_share']), 3) if len(usage_games) else None,
        'wopr_l3': _round(_mean(usage_games['wopr']), 2) if len(usage_games) else None,
        'targets_by_game': '-'.join(str(int(_num(v))) for v in usage_games['targets']) if len(usage_games) else '',
        'carries_l3': _round(_mean(usage_games['carries']), 1) if len(usage_games) else None,
        'rb_carry_share_l3': _round(_mean(usage_games['rb_carry_share']), 2) if pos == 'RB' and len(usage_games) else None,
        'kr_by_game': '-'.join(str(int(_num(v))) for v in usage_games['kr_n']) if len(usage_games) else '',
        'pr_by_game': '-'.join(str(int(_num(v))) for v in usage_games['pr_n']) if len(usage_games) else '',
        'kr_share_l3': _round(kr_share_l3, 2),
        'pts_l4': _round(pts_sum / n_scoring, 1) if n_scoring else None,
        'td_share_l4': _round(td_sum / offense_sum, 2) if offense_sum > 0 else None,
        'pts_no_td_l4': _round((pts_sum - td_sum) / n_scoring, 1) if n_scoring else None,
        'offense_no_td_l4': _round((offense_sum - td_sum) / n_scoring, 1) if n_scoring else None,
        'return_share_l4': _round(ret_sum / pts_sum, 2) if pts_sum > 0 else None,
        'floor_l6': _round(quantiles[0], 1), 'median_l6': _round(quantiles[1], 1), 'ceiling_l6': _round(quantiles[2], 1),
        'xfp_l3': _round(_mean(xfp_values), 1) if xfp_values else None,
        'espn_proj': _opt(espn_proj),
    }

    flags = []
    is_returner = summary['return_share_l4'] is not None and summary['return_share_l4'] >= th['returner_share']
    pos_rank = declared.get('pos_rank') or ''
    share = summary['target_share_l3']
    # A returner listed WR2 without targets is no surprise — his points never depended on them.
    if not is_returner and pos in ('WR', 'TE') and pos_rank in ('WR1', 'WR2', 'TE1') and share is not None and share < th['wr_low_target_share']:
        flags.append('ROLE_MISMATCH')
    if pos == 'RB' and pos_rank == 'RB1' and summary['rb_carry_share_l3'] is not None and summary['rb_carry_share_l3'] < th['rb_low_carry_share']:
        flags.append('ROLE_MISMATCH')
    # Returners are judged by return volume; a return TD lands in pts_td and would fake an 'offense' TD share.
    if not is_returner and summary['td_share_l4'] is not None and summary['td_share_l4'] >= th['td_dependent_share'] \
            and _num(summary['offense_no_td_l4']) < th['td_dependent_max_no_td']:
        flags.append('TD_DEPENDENT')
    if before and len(games) >= 3:
        prior_avg = _mean(games['targets'].iloc[-3:-1])
        if prior_avg is not None and prior_avg >= th['targets_falling_min_avg'] and _num(last.get('targets')) < th['targets_falling_ratio'] * prior_avg:
            flags.append('TARGETS_FALLING')
    if is_returner:
        flags.append('RETURNER')
    if last and bool(last.get('missed_prev_week')):
        flags.append('BACK_FROM_ABSENCE')
    if declared.get('kr_rank') == 1 and last and _num(last.get('kr_n')) == 0 and team_kr_last >= th['return_role_min_team_returns']:
        flags.append('RETURN_ROLE_LOST')
    last_returns = _num(last.get('kr_n')) + _num(last.get('pr_n'))
    before_returns = _num(before.get('kr_n')) + _num(before.get('pr_n')) if before else None
    if before and last_returns >= th['return_role_back_min'] and before_returns == 0:
        flags.append('RETURN_ROLE_BACK')
    returns_per_game = (_num(usage_games['kr_n'].sum()) + _num(usage_games['pr_n'].sum())) / len(usage_games) if len(usage_games) else 0.0
    if returns_per_game >= th['undeclared_returns_per_game'] and declared.get('kr_rank') != 1 and declared.get('pr_rank') != 1:
        flags.append('RETURN_ROLE_UNDECLARED')
    if summary['espn_proj'] is not None and summary['xfp_l3'] is not None and abs(summary['espn_proj'] - summary['xfp_l3']) >= th['xfp_gap']:
        flags.append('XFP_GAP')
    if len(usage_games) < th['small_sample_games']:
        flags.append('SMALL_SAMPLE')
    summary['role_flags'] = ', '.join(flags)
    summary['role_verdict'] = build_role_verdict(pos, summary, flags)
    return summary


def _fmt(value, digits: int = 1) -> str:
    return '–' if value is None else f'{value:.{digits}f}'.replace('.', ',')


def build_role_verdict(pos: str, summary: dict, flags: list) -> str:
    """Rule-based Czech one-liner: the real role first, then what the flags change about it."""
    parts = []
    if 'RETURNER' in flags or _num(summary.get('return_share_l4')) >= 0.3:
        parts.append(f"Returner: kick returny {summary.get('kr_by_game') or '–'}, punty {summary.get('pr_by_game') or '–'} (poslední zápasy).")
    if pos in ('WR', 'TE'):
        parts.append(f"Targety {summary.get('targets_by_game') or '–'} ({_fmt(_num(summary.get('target_share_l3')) * 100, 0)} % podíl).")
    elif pos == 'RB':
        share = summary.get('rb_carry_share_l3')
        parts.append(f"Běhy ~{_fmt(summary.get('carries_l3'))}/zápas" + (f" ({_fmt(share * 100, 0)} % běhů RB týmu)." if share is not None else '.'))
    parts.append(f"Body bez TD {_fmt(summary.get('pts_no_td_l4'))} (útok bez TD {_fmt(summary.get('offense_no_td_l4'))}), xFP {_fmt(summary.get('xfp_l3'))}, "
                 f"rozpětí {_fmt(summary.get('floor_l6'))}–{_fmt(summary.get('ceiling_l6'))}.")
    legend = get_role_flag_legend()
    warnings = [legend[f][0] for f in flags if f not in ('RETURNER',)]
    if warnings:
        parts.append('Pozor: ' + '; '.join(warnings) + '.')
    if 'RETURNER' in flags:
        parts.append('Podíl útočných snapů pro něj nic neznamená.')
    return ' '.join(parts)


def build_role_check_rows(players: pd.DataFrame, history: pd.DataFrame, declared_by_id: dict, rates: dict, point_values: dict,
                          target_week: int, espn_proj_by_id: dict | None = None) -> pd.DataFrame:
    """players: player_id, player_name, pos, nfl_team (+ any extra identity columns, kept in front).
    Only RB/WR/TE get a role check; other positions are skipped. history is cut to weeks before
    target_week so a re-run after the games doesn't leak the result into the pre-game view."""
    columns = get_role_check_columns()
    if players is None or len(players) == 0:
        return pd.DataFrame(columns=columns)
    hist = history[pd.to_numeric(history['week'], errors='coerce') < target_week] if len(history) else history
    by_id = {pid: grp for pid, grp in hist.groupby('player_id')} if len(hist) else {}
    rows = []
    for player in players.to_dict('records'):
        if player.get('pos') not in SKILL_POSITIONS:
            continue
        pid = str(player['player_id'])
        games = by_id.get(pid, pd.DataFrame(columns=hist.columns if len(hist) else ['week']))
        summary = summarize_player(player['pos'], games, declared_by_id.get(pid, {}), rates, point_values,
                                   (espn_proj_by_id or {}).get(pid))
        rows.append({**{k: player.get(k) for k in ('player_id', 'player_name', 'pos', 'nfl_team')}, **summary})
    return pd.DataFrame(rows).reindex(columns=columns)


def get_role_check_columns() -> list:
    return ['player_name', 'pos', 'nfl_team', 'declared_role', 'role_flags', 'espn_proj', 'xfp_l3', 'pts_l4', 'pts_no_td_l4', 'offense_no_td_l4', 'td_share_l4',
            'return_share_l4', 'floor_l6', 'median_l6', 'ceiling_l6', 'snap_pct_l3', 'target_share_l3', 'wopr_l3', 'targets_by_game',
            'carries_l3', 'rb_carry_share_l3', 'kr_by_game', 'pr_by_game', 'kr_share_l3', 'games_in_window', 'last_game_week',
            'role_verdict', 'player_id']

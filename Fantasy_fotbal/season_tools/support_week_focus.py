"""Week focus — the pure logic behind run_analyze_week_focus.py: one row per CzechMate roster
spot (starters and bench alike) with this week's matchup context, ESPN's own projection, and a
short automatically-generated Czech note on what to watch.

Works only on DataFrames/dicts already read from the workbooks or fetched by the caller; nothing
here fetches or writes (kickoff cell coloring is the one exception left to run_analyze_week_focus.
py itself, since it's openpyxl presentation, not business logic — classify_kickoff_slate_day is
the pure piece it's built on).

Known upstream data-quality issue this module works around: ESPN's espn_api-library stat-name
mapping (PLAYER_STATS_MAP) maps TWO different statIds to the same name for rushing/receiving
yards (24 AND 40 -> 'rushingYards'; 42 AND 61 -> 'receivingYards') — when both are present (seen
so far only on QUESTIONABLE-tagged players' weekly projections), the higher statId silently wins
and is exactly 2x the real value (diagnosed 2026-09-24, Nacua/A.Jones/Price/Barkley/Evans and 12
more across the league that week). canonical_yards() reads the raw per-statId JSON directly and
prefers the lower/canonical id (24, 42) instead of trusting pool_proj_current's own named
proj_rush_yd/proj_rec_yd columns, which still carry the collision unfixed at the pipeline level.
"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from support_league_scoring_model import parse_stat_json
from support_schema import get_stat_metric_columns
from support_workbook_io import is_missing_value

RUSH_YARDS_CANONICAL_STAT_ID = '24'
RECEIVING_YARDS_CANONICAL_STAT_ID = '42'

# Columns this report deliberately drops from the canonical 16-metric set (2026-09-24, user
# request): pass_att/pass_cmp/interceptions/sacks are QB-plumbing noise for a lineup-glance sheet,
# return_td is redundant next to return_yd (a projected fraction of a TD reads as clutter here).
_EXCLUDED_STAT_METRICS = {'pass_att', 'pass_cmp', 'interceptions', 'sacks', 'return_td'}

_CZECH_WEEKDAY_ABBR = ['Po', 'Út', 'St', 'Čt', 'Pá', 'So', 'Ne']
_ET_WEEKDAY_TO_SLATE = {3: 'THU', 4: 'FRI', 5: 'SAT', 0: 'MON'}  # Tue/Wed/Sun stay unhighlighted


def get_report_columns() -> list:
    stat_columns = [f'proj_{metric}' for metric in get_stat_metric_columns() if metric not in _EXCLUDED_STAT_METRICS]
    return (
        ['player_name', 'pos', 'lineup_slot', 'role_note', 'nfl_team', 'jersey', 'opponent', 'kickoff_prg', 'injury_status', 'injury_detail', 'practice',
         'returner_depth', 'proj_fantasy_pts']
        + get_role_columns()
        + stat_columns
        + ['last_wk_snap_pct', 'focus_note', 'lock_note', 'role_verdict']
    )


def get_role_columns() -> list:
    """support_role_check fields copied onto the Focus sheet next to ESPN's projection (2026-11-25):
    declared role vs flags, opportunity-based xFP, offense points without TDs and the last-6 range —
    what to compare BEFORE trusting a projection or a depth chart."""
    return ['declared_role', 'role_flags', 'xfp_l3', 'offense_no_td_l4', 'floor_l6', 'median_l6', 'ceiling_l6']


_RISKY_ROLE_FLAGS = ('TD_DEPENDENT', 'ROLE_MISMATCH', 'RETURN_ROLE_LOST', 'TARGETS_FALLING', 'SMALL_SAMPLE', 'BACK_FROM_ABSENCE')


def build_lock_note(slate_day, kickoff_prg, role_flags) -> str | None:
    """Early-lock warning (2026-11-25): a Thursday/Friday/Saturday player locks at his own kickoff
    (rosterLocktimeType INDIVIDUAL_GAME) — start/sit and drop decisions for him are due days earlier
    than for the Sunday slate, with less information. Paired with a risky role, prefer the proven
    role (Hutchinson, Thu 2026-11-19, over the returner Turpin cost 22 points)."""
    if slate_day not in ('THU', 'FRI', 'SAT'):
        return None
    note = f'Uzávěrka už {kickoff_prg}: sestavu i případné puštění rozhodnout předem, po výkopu nejde změnit.'
    risky = [flag for flag in str(role_flags or '').split(', ') if flag in _RISKY_ROLE_FLAGS]
    if risky:
        note += f" Riziková role ({', '.join(risky)}) — při pochybnosti přednost hráči s ověřenou rolí z nedělních zápasů."
    return note


def _num(value) -> float:
    return 0.0 if is_missing_value(value) else float(value)


def _opt(value):
    return None if is_missing_value(value) else float(value)


def _first_present(*values):
    for value in values:
        if not is_missing_value(value) and value != '':
            return value
    return None


def canonical_yards(raw_proj_json, stat_id: str, fallback):
    """The real (non-doubled) yardage value straight off the raw statId JSON — see module
    docstring. Falls back to whatever the caller already had (e.g. pool_proj_current's own
    proj_rush_yd) when raw_proj_json is missing or doesn't carry that statId at all."""
    parsed = parse_stat_json(raw_proj_json)
    value = parsed.get(stat_id)
    return float(value) if value is not None else fallback


def format_lineup_slot(raw_slot) -> str | None:
    """ESPN's own roster_slot -> the short label used on this sheet. Only BE and the true 2-slot
    flex get renamed (BENCH, FLEX); every other slot (QB, RB, WR, WR/TE, D/ST, K, IR) already
    reads fine as-is."""
    if is_missing_value(raw_slot):
        return None
    return {'BE': 'BENCH', 'RB/WR/TE': 'FLEX'}.get(raw_slot, raw_slot)


def compute_depth_ranks(usage_week: pd.DataFrame) -> dict:
    """{player_id: 'WR1'/'RB2'/'TE1'} for every RB/WR/TE row in one week's FULL nflverse usage
    table (every NFL player, not just our roster — ranking within a real team needs its
    teammates too). Ranked within (team, pos) by the volume metric that best proxies real-team
    pecking order: carries for RB (touches, not just receiving work), target_share for WR/TE. A
    player missing from usage_week entirely (bye, inactive, no snaps yet) just has no entry."""
    if len(usage_week) == 0:
        return {}
    ranks = {}
    for (_, pos), group in usage_week.groupby(['team', 'pos']):
        if pos not in ('RB', 'WR', 'TE'):
            continue
        metric = 'carries' if pos == 'RB' else 'target_share'
        ordered = group.sort_values(metric, ascending=False, na_position='last')
        for rank, (_, row) in enumerate(ordered.iterrows(), start=1):
            ranks[str(row['player_id'])] = f'{pos}{rank}'
    return ranks


def format_kickoff_prague(kickoff_utc) -> str | None:
    """kickoff_utc (ISO 'Z' string) -> Czech-weekday-labelled local Prague time, e.g. 'Ne 28.9.
    02:20' — handles CET/CEST (NFL season straddles the DST change) via zoneinfo, not a fixed
    offset."""
    if is_missing_value(kickoff_utc) or not kickoff_utc:
        return None
    dt_utc = datetime.fromisoformat(str(kickoff_utc).replace('Z', '+00:00'))
    dt_prg = dt_utc.astimezone(ZoneInfo('Europe/Prague'))
    return f'{_CZECH_WEEKDAY_ABBR[dt_prg.weekday()]} {dt_prg.day}.{dt_prg.month}. {dt_prg.strftime("%H:%M")}'


def classify_kickoff_slate_day(kickoff_utc) -> str | None:
    """The NFL SCHEDULE's own slate label (Thursday/Friday/Saturday/Monday night football), from
    the US EASTERN calendar day — deliberately not the Prague day, which for a late kickoff is
    already the next calendar date (an MNF game airs Monday in the US but can show as Tuesday
    morning in format_kickoff_prague's output). Only these four non-Sunday slates are classified;
    a regular Sunday game (the large majority) comes back None — no highlight, that's the default
    slate, not a special one."""
    if is_missing_value(kickoff_utc) or not kickoff_utc:
        return None
    dt_utc = datetime.fromisoformat(str(kickoff_utc).replace('Z', '+00:00'))
    dt_et = dt_utc.astimezone(ZoneInfo('America/New_York'))
    return _ET_WEEKDAY_TO_SLATE.get(dt_et.weekday())


def build_role_note(pos: str, offense_pct_prev, offense_pct_latest, target_share_latest, depth_rank: str | None, is_returner: bool) -> str:
    """Short role label from actual usage (nflverse player_usage_weekly) — not from ESPN's
    projection, which doesn't publish a projected snap count at all. Leads with the real-team
    depth-chart tag (WR1, RB2, Returner, ...) before the snap-share detail, per 2026-09-24 request.
    QB/K/D-ST get a fixed label since offense_pct/depth rank don't mean the same thing for them."""
    if pos == 'QB':
        return 'QB1 (starter)'
    if pos == 'K':
        return 'Kicker'
    if pos == 'D/ST':
        return 'Týmová obrana'

    tags = []
    if depth_rank:
        tags.append(depth_rank)
    if is_returner:
        tags.append('Returner')
    prefix = ', '.join(tags) if tags else None

    latest = _opt(offense_pct_latest)
    if latest is None:
        return prefix or 'bez dat o snapech'
    if latest >= 0.65:
        band = 'lead/starter'
    elif latest >= 0.35:
        band = 'rotační/komitét'
    else:
        band = 'záloha/hloubka'
    detail = f'{band} ({round(latest * 100)} % snapů'
    prev = _opt(offense_pct_prev)
    if prev is not None and abs(latest - prev) >= 0.15:
        arrow = '↑' if latest > prev else '↓'
        detail += f', {arrow} z {round(prev * 100)} %'
    detail += ')'
    share = _opt(target_share_latest)
    if share is not None and share >= 0.20:
        detail += f', target share {round(share * 100)} %'
    return f'{prefix} — {detail}' if prefix else detail


_PRACTICE_SHORT = {
    'Did Not Participate In Practice': 'DNP',
    'Limited Participation in Practice': 'Limited',
    'Full Participation in Practice': 'Full',
}


def practice_by_player(injury_report: pd.DataFrame, week: int) -> dict:
    """{player_id: 'Limited' / 'DNP (T8)' ...} — the player's practice status in the injury report of `week`, else of
    the week before (marked with that week — early in the week, before the first report). Older reports are stale and
    left out; players not on the report are absent (a healthy player is not listed)."""
    if injury_report is None or len(injury_report) == 0:
        return {}
    reports = injury_report[injury_report['week'].between(week - 1, week) & injury_report['player_id'].notna()
                            & injury_report['practice_status'].notna()]
    latest = reports.sort_values('week').drop_duplicates('player_id', keep='last')
    result = {}
    for row in latest.to_dict('records'):
        label = _PRACTICE_SHORT.get(row['practice_status'], row['practice_status'])
        result[str(row['player_id']).split('.')[0]] = label if int(row['week']) == week else f"{label} (T{int(row['week'])})"
    return result


def get_fantasy_season_end() -> str:
    """Last day of this league's fantasy season (final = NFL weeks 17-18; week 18 ends 2027-01-10/11)."""
    return '2027-01-11'


def injury_news_by_player(injury_log: pd.DataFrame) -> dict:
    """{player_id: {'injury_detail': 'IR · Knee - MCL (Surgery) · návrat ~2027-02-15 (17.12.)',
    'expected_return': '2027-02-15', 'status': 'INJURED RESERVE'}} from the latest injury_log row per
    player (2026-12-08: the Focus sheet used to show only ESPN's fantasy injury_status, which for a
    player on IR is often blank — Puka Nacua's season-ending surgery never showed up there)."""
    if injury_log is None or len(injury_log) == 0:
        return {}
    log = injury_log.dropna(subset=['player_id']).assign(player_id=lambda f: f['player_id'].astype(str).str.split('.').str[0])
    latest = log.sort_values('report_date').drop_duplicates('player_id', keep='last')
    result = {}
    for row in latest.to_dict('records'):
        status = str(row.get('status') or '')
        if status.upper() == 'ACTIVE':
            continue
        parts = [status]
        if not is_missing_value(row.get('injury_type')):
            parts.append(str(row['injury_type']))
        expected = None if is_missing_value(row.get('expected_return')) else str(row['expected_return'])[:10]
        if expected:
            parts.append(f'návrat ~{expected}')
        report = str(row.get('report_date') or '')[:10]
        result[row['player_id']] = {'injury_detail': ' · '.join(parts) + (f' (zpráva {report})' if report else ''),
                                    'expected_return': expected, 'status': status}
    return result


def returner_by_player(depth_chart: pd.DataFrame) -> dict:
    """{player_id: 'KR1 · PR2'} from depth_chart_current — only players listed as kick or punt returners."""
    if depth_chart is None or len(depth_chart) == 0:
        return {}
    returners = depth_chart[depth_chart['pos_abb'].isin(['KR', 'PR']) & depth_chart['player_id'].notna()].sort_values(['pos_abb'])
    result = {}
    for row in returners.to_dict('records'):
        player_id = str(row['player_id']).split('.')[0]
        label = f"{row['pos_abb']}{int(row['pos_rank'])}"
        result[player_id] = f'{result[player_id]} · {label}' if player_id in result else label
    return result


def build_focus_note(player: dict) -> str:
    """Deterministic, rule-based Czech note: what's actually worth watching about this player this
    week, in priority order (injury > role trend > usage-shape hints > return-heavy scoring >
    matchup environment). Falls back to a neutral line when nothing notable triggered, rather than
    leaving it blank."""
    parts = []
    expected = player.get('expected_return')
    if expected and str(expected) > get_fantasy_season_end():
        parts.append(f'Podle ESPN návrat až ~{expected} — po konci fantasy sezóny, s hráčem už nepočítat (uvolnit IR slot / soupisku).')
    injury = player.get('injury_status')
    if injury == 'QUESTIONABLE':
        parts.append('Questionable — sledovat status do výkopu, kalkulované riziko.')
    elif injury == 'DOUBTFUL':
        parts.append('Doubtful — spíš nenasazovat, mít připravenou náhradu.')
    elif injury == 'OUT':
        parts.append('Out — nenasazovat.')
    elif injury in ('INJURY_RESERVE', 'IR'):
        parts.append('Na IR, mimo hru.')
    practice = player.get('practice') or ''
    if injury in ('QUESTIONABLE', 'DOUBTFUL') and '(' not in practice:
        if practice == 'Full':
            parts.append('Ale trénoval naplno (Full) — spíš hraje, nevyřazovat jen kvůli statusu.')
        elif practice == 'DNP':
            parts.append('Netrénoval (DNP) — vysoké riziko, připravit náhradu z pozdějšího zápasu.')

    returner = player.get('returner_depth') or ''
    if player.get('pos') in ('RB', 'WR', 'TE') and _num(player.get('proj_return_yd')) >= 20:   # D/ST return yards are the unit's
        if not returner:
            parts.append('ESPN počítá s returny, ale na depth chartu returnerů chybí — role nejistá.')
        elif 'KR1' not in returner and 'PR1' not in returner:
            parts.append(f'ESPN počítá s returny, ale na depth chartu je jen {returner} — role returnera nejistá.')

    prev, latest = _opt(player.get('offense_pct_prev')), _opt(player.get('offense_pct_latest'))
    if prev is not None and latest is not None:
        delta = latest - prev
        if delta >= 0.15:
            parts.append(f'Role roste ({round(prev * 100)} %→{round(latest * 100)} % snapů) — možný breakout.')
        elif delta <= -0.15:
            parts.append(f'Role klesá ({round(prev * 100)} %→{round(latest * 100)} % snapů) — sledovat depth chart.')

    pos = player.get('pos')
    proj_rec, proj_rec_yd = _opt(player.get('proj_rec')), _opt(player.get('proj_rec_yd'))
    if pos in ('WR', 'TE') and proj_rec and proj_rec_yd and proj_rec < 4 and (proj_rec_yd / proj_rec) >= 13:
        parts.append(f'Nízký objem ({proj_rec:.1f} catche), ale vysoký yard/catch (~{proj_rec_yd / proj_rec:.0f}) — sleduj big-play catche.')
    if pos == 'RB' and latest is not None and 0.35 <= latest < 0.65:
        parts.append('Rozdělený backfield — sleduj běhové snapy (kdo bere první série).')

    week_ctp = _opt(player.get('week_ctp'))
    return_pts = _opt(player.get('week_return_pts'))
    if week_ctp and return_pts and week_ctp > 0 and return_pts / week_ctp >= 0.5:
        parts.append(f'Většina bodů z returnů (~{round(return_pts / week_ctp * 100)} %) — volatilní zdroj, ne z ofenzivní role.')

    own_implied = _opt(player.get('team_implied_points'))
    opp_implied = _opt(player.get('opponent_implied_points'))
    if own_implied is not None:
        if own_implied >= 26:
            parts.append(f'Vysoko skórující prostředí (implikováno {own_implied:.1f} b. pro {player.get("nfl_team")}).')
        elif own_implied <= 19:
            parts.append(f'Nízko skórující/obranný zápas (implikováno jen {own_implied:.1f} b. pro {player.get("nfl_team")}).')
    if opp_implied is not None and opp_implied - (own_implied or 0) >= 7:
        parts.append(f'Tým je výrazný underdog (soupeř implikován na {opp_implied:.1f} b.) — pozor na game script.')

    flags = str(player.get('role_flags') or '')
    if 'TD_DEPENDENT' in flags:
        no_td = f"{_num(player.get('offense_no_td_l4')):.1f}".replace('.', ',')
        parts.append(f'Body z útoku drží TD — bez nich jen ~{no_td} b./zápas; projekci nevěřit naslepo.')
    if 'RETURNER' in flags:
        parts.append('Body hlavně z returnů — rozhoduje počet returnů v posledních zápasech, ne podíl útočných snapů.')
    if 'RETURN_ROLE_LOST' in flags:
        parts.append('Na depth chartu KR1, ale v posledním zápase nevracel' + (' (první zápas po absenci — role se může vrátit).' if 'BACK_FROM_ABSENCE' in flags else '.'))
    if 'ROLE_MISMATCH' in flags:
        parts.append(f"Deklarovaná role ({player.get('declared_role')}) nesedí s reálným využitím.")

    if not parts:
        parts.append('Bez zvláštních signálů, sledovat běžně.')
    return ' '.join(parts)


def build_week_focus_rows(
    roster_week: pd.DataFrame, pool_proj_current: pd.DataFrame, usage_prev: pd.DataFrame, usage_latest: pd.DataFrame,
    market_lines: pd.DataFrame, week_ctp_current: pd.DataFrame, jersey_by_id: dict,
    practice_by_id: dict | None = None, returner_by_id: dict | None = None, role_by_id: dict | None = None,
    injury_news_by_id: dict | None = None,
) -> pd.DataFrame:
    """roster_week: 5_roster_espn_league_y.xlsx/starters_by_week filtered to our team/week (one row
    per roster spot, starters AND bench). usage_prev/usage_latest are the FULL league-wide nflverse
    usage tables for their respective weeks (not pre-filtered to our roster) — needed whole for
    compute_depth_ranks. Returns get_report_columns() plus one extra 'slate_day' column (THU/FRI/
    SAT/MON/None) for the caller's own cell-coloring pass — not part of get_report_columns() itself,
    so a straight write of this frame would show it; the caller is expected to pop it first."""
    pool_by_id = {str(r['player_id']): r for r in pool_proj_current.to_dict('records')}
    usage_prev_by_id = {str(r['player_id']): r for r in usage_prev.to_dict('records')} if len(usage_prev) else {}
    usage_latest_by_id = {str(r['player_id']): r for r in usage_latest.to_dict('records')} if len(usage_latest) else {}
    ctp_by_id = {str(r['player_id']): r for r in week_ctp_current.to_dict('records')} if len(week_ctp_current) else {}
    lines_by_team = {r['nfl_team']: r for r in market_lines.to_dict('records')} if len(market_lines) else {}
    depth_ranks = compute_depth_ranks(usage_latest)

    rows = []
    for roster_row in roster_week.to_dict('records'):
        player_id = str(roster_row['player_id'])
        pool = pool_by_id.get(player_id, {})
        u_prev, u_latest = usage_prev_by_id.get(player_id, {}), usage_latest_by_id.get(player_id, {})
        ctp = ctp_by_id.get(player_id, {})
        own_line = lines_by_team.get(roster_row['nfl_team'], {})
        opp_team = pool.get('opponent')
        opp_line = lines_by_team.get(opp_team, {}) if opp_team else {}
        kickoff_utc = pool.get('kickoff_utc')

        pos = roster_row['pos']
        player = {
            'player_name': roster_row['player_name'], 'pos': pos, 'lineup_slot': format_lineup_slot(roster_row.get('slot')),
            'nfl_team': roster_row['nfl_team'], 'jersey': jersey_by_id.get(player_id), 'opponent': opp_team,
            'injury_status': pool.get('injury_status'),
            'practice': (practice_by_id or {}).get(player_id), 'returner_depth': (returner_by_id or {}).get(player_id),
            'proj_fantasy_pts': _opt(_first_present(pool.get('proj_fantasy_pts_published'), roster_row.get('projected_points'))),
            'last_wk_snap_pct': _opt(u_latest.get('offense_pct')),
            'offense_pct_prev': _opt(u_prev.get('offense_pct')), 'offense_pct_latest': _opt(u_latest.get('offense_pct')),
            'target_share_latest': _opt(u_latest.get('target_share')),
            'week_ctp': _opt(ctp.get('week_ctp')), 'week_return_pts': _opt(ctp.get('week_return_pts')),
            'team_implied_points': _opt(own_line.get('implied_team_points')), 'opponent_implied_points': _opt(opp_line.get('implied_team_points')),
            'kickoff_prg': format_kickoff_prague(kickoff_utc), 'slate_day': classify_kickoff_slate_day(kickoff_utc),
        }
        for metric in get_stat_metric_columns():
            if metric in _EXCLUDED_STAT_METRICS:
                continue
            key = f'proj_{metric}'
            value = _opt(pool.get(key))
            if metric == 'rush_yd':
                value = _opt(canonical_yards(pool.get('raw_proj_json'), RUSH_YARDS_CANONICAL_STAT_ID, value))
            elif metric == 'rec_yd':
                value = _opt(canonical_yards(pool.get('raw_proj_json'), RECEIVING_YARDS_CANONICAL_STAT_ID, value))
            player[key] = value
        is_returner = _num(player.get('proj_return_yd')) >= 5
        player['role_note'] = build_role_note(
            pos, player['offense_pct_prev'], player['offense_pct_latest'], player['target_share_latest'],
            depth_ranks.get(player_id), is_returner,
        )
        news = (injury_news_by_id or {}).get(player_id, {})
        player['injury_detail'] = news.get('injury_detail')
        player['expected_return'] = news.get('expected_return')
        if not player.get('injury_status') and news.get('status'):
            # IR players are often missing from the projection pool; same vocabulary as ESPN's fantasy status
            player['injury_status'] = {'INJURED RESERVE': 'INJURY_RESERVE'}.get(news['status'].upper(), news['status'].upper())
        role = (role_by_id or {}).get(player_id, {})
        for key in get_role_columns() + ['role_verdict']:
            player[key] = role.get(key)
        player['focus_note'] = build_focus_note(player)
        player['lock_note'] = build_lock_note(player['slate_day'], player['kickoff_prg'], player.get('role_flags'))
        rows.append(player)

    table = pd.DataFrame(rows)
    if len(table) == 0:
        return pd.DataFrame(columns=get_report_columns() + ['slate_day'])
    return table.reindex(columns=get_report_columns() + ['slate_day'])

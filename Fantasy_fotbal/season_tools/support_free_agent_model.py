"""Free agents and waivers — the pure logic behind run_analyze_free_agents.py: each available
player's outlook (next week's projection, season projection, this season's history) and what he
would actually change for OUR team: who he'd replace at his position, and how much the best
possible lineup gains if he's added for the best possible drop.

Two values per player, both scored exactly under this league's rules
(support_league_scoring_model — identical to ESPN's own league-scored totals, 727/727 season
projections checked 2026-09-14):
  - week value   = ESPN's projection for the target week.
  - season value = ESPN's season projection per game (/17) — what the roster spot is worth week
                   to week for the rest of the season. (ESPN only publishes a full-season
                   projection, updated in season; per game is the like-for-like unit.)
Lineup gain = best legal lineup (support_week_review.get_lineup_slot_rules) with the candidate in
and one active player out, minus today's best lineup — computed on each value separately. The
roster is full and IR spots don't free a roster spot, so every gain is quoted together with the
drop that achieves it, and IR players are never offered as the drop.

A pickup is judged on TWO things, not one (corrected 2026-09-17): the lineup gain above, and
what he does for the ROSTER as a whole — bench_upgrade compares him with our weakest player at any
position, because a bench spot exists to be the next starter. An empty roster spot is always worth
less than any player: a player can break out, an empty spot cannot, so "hold the spot open" is
never scored as an option here.

Statuses and locks come from the league's TRANSACTION scoring period, never from the target
week's pull (apply_transaction_status): ESPN scopes FREEAGENT/WAIVERS and rosterLocked to the
period requested, and the first version of this report read them for week 2 — it advertised
Deebo Samuel as a free agent and Jordan Addison as droppable while ESPN, still in week 1, had
Samuel on waivers and Addison locked (his game had been played). A locked roster player can't be
dropped until ESPN moves to the next period, so every move is also evaluated with only the
players droppable right now (best_drop_now).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from support_league_scoring_model import score_stat_line
from support_transform import espn_stat_line_to_metrics
from support_week_review import compute_our_week_ctp, get_lineup_slot_rules, select_last_estimate
from support_workbook_io import is_missing_value

AVAILABLE_STATUSES = ('FREEAGENT', 'WAIVERS')
IR_STATUSES = ('INJURY_RESERVE',)
IR_SLOTS = 2


def get_season_games() -> int:
    return 17


def get_candidate_columns() -> list:
    return [
        'pos_rank', 'player_name', 'pos', 'nfl_team', 'bye_week', 'espn_status', 'roster_locked', 'availability', 'decision_deadline', 'injury_status',
        'pct_owned', 'pct_owned_change', 'pct_started',
        'next_opponent', 'next_kickoff', 'week_proj_pts', 'week_our_ctp', 'proj_opp_prev', 'proj_opp_target', 'proj_opp_trend', 'proj_yards', 'proj_tds',
        'proj_return_share', 'season_proj_pts', 'season_proj_per_game', 'offense_per_game', 'our_season_ctp', 'prev_season_pts', 'season_actual_pts',
        'history', 'last_week_pts', 'last_week_exp', 'last_week_delta', 'offense_pct', 'target_share',
        'worst_roster_player', 'bench_upgrade', 'replaces_same_pos', 'same_pos_week_delta', 'same_pos_ros_delta',
        'lineup_gain_week', 'best_drop_week', 'lineup_gain_ros_per_game', 'best_drop_ros', 'week_gain_with_ros_drop',
        'best_drop_now', 'lineup_gain_ros_now', 'lineup_gain_week_now', 'best_drop_same_pos', 'lineup_gain_ros_same_pos',
        'rank_score', 'fit_score', 'fit_reason', 'bye_v_playoff', 'verdict', 'claude_note', 'player_id',
    ]


def get_roster_columns() -> list:
    return [
        'player_name', 'pos', 'bye_week', 'bye_v_playoff', 'roster_slot', 'roster_locked', 'in_best_week_lineup', 'in_best_season_lineup', 'weakest_at_pos_rank',
        'injury_status', 'next_opponent', 'next_kickoff', 'week_proj_pts', 'week_our_ctp', 'proj_opp_prev', 'proj_opp_target', 'proj_opp_trend',
        'season_proj_pts', 'season_proj_per_game', 'our_season_ctp', 'prev_season_pts', 'season_actual_pts',
        'history', 'last_week_pts', 'last_week_exp', 'last_week_delta', 'offense_pct', 'target_share',
        'best_available_upgrade', 'claude_note', 'player_id',
    ]


def _opt(value):
    return None if is_missing_value(value) else float(value)


def fmt_cz(value, digits: int = 1, signed: bool = False) -> str:
    if value is None:
        return '–'
    text = f'{value:+.{digits}f}' if signed else f'{value:.{digits}f}'
    return text.replace('.', ',')


def _parse_utc(timestamp: str) -> datetime:
    return datetime.strptime(timestamp, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)


def choose_target_week(current_week: int, current_week_first_kickoff_utc, now_utc: str, last_week: int = 18) -> int:
    """The week an add/drop now is FOR: the league's current week while none of its games has
    kicked off yet, otherwise the next one (mid-week and after, a pickup is for next week)."""
    if current_week_first_kickoff_utc and now_utc < current_week_first_kickoff_utc:
        return current_week
    return min(current_week + 1, last_week)


def format_prague_time(timestamp_utc) -> str | None:
    """'2026-09-16T07:00:00Z' -> 'st 16. 9. 09:00' (Europe/Prague, DST-aware)."""
    if is_missing_value(timestamp_utc) or not timestamp_utc:
        return None
    local = _parse_utc(timestamp_utc).astimezone(ZoneInfo('Europe/Prague'))
    weekday = ['po', 'út', 'st', 'čt', 'pá', 'so', 'ne'][local.weekday()]
    return f'{weekday} {local.day}. {local.month}. {local:%H:%M}'


def lineup_with_slots(players: list) -> tuple:
    """players: (player_id, pos, value) tuples, IR already excluded -> (chosen ids, total value,
    {slot: (filled, required)}). Same greedy fill as support_week_review.find_optimal_lineup (exact
    for this league's nested slots), on plain tuples because this analysis runs it thousands of
    times. The per-slot fill is what tells a bye week apart from a week we simply cannot field."""
    ordered = sorted(players, key=lambda player: player[2], reverse=True)
    chosen, total, fills = set(), 0.0, {}
    for slot, positions, count in get_lineup_slot_rules():
        taken = 0
        for player_id, pos, value in ordered:
            if taken == count:
                break
            if player_id in chosen or pos not in positions:
                continue
            chosen.add(player_id)
            total += value
            taken += 1
        fills[slot] = (taken, count)
    return chosen, round(total, 2), fills


def optimal_lineup(players: list) -> tuple:
    chosen, total, _ = lineup_with_slots(players)
    return chosen, total


def _score(stats, pos: str, scoring_table: dict):
    if not isinstance(stats, dict) or not stats:
        return None
    return score_stat_line(stats, pos, scoring_table)['pts_total']


def _sum_present(metrics: dict, keys: tuple):
    values = [metrics.get(key) for key in keys if not is_missing_value(metrics.get(key))]
    return round(sum(float(value) for value in values), 1) if values else None


def build_player_outlook(pool: pd.DataFrame, scoring_table: dict, our_season_ctp_by_id: dict, scoring_context: dict, week: int) -> pd.DataFrame:
    """support_sources.fetch_espn_week_player_pool (with season lines) -> one outlook row per player."""
    rows = []
    for record in pool.to_dict('records'):
        pos = record['pos']
        proj_stats = record.get('proj_stats') if isinstance(record.get('proj_stats'), dict) else None
        metrics = espn_stat_line_to_metrics(proj_stats, 'proj_') if proj_stats else {}
        week_our_ctp = None
        if proj_stats:
            estimate = {**metrics, 'raw_proj_json': json.dumps(proj_stats), 'pulled_at': None}
            player = {
                'player_id': record['player_id'], 'player_name': record['player_name'], 'pos': pos,
                'team': record.get('fantasy_team'), 'nfl_team': record.get('nfl_team'), 'week': week,
            }
            week_our_ctp = compute_our_week_ctp(estimate, player, scoring_context)
        if pos == 'QB':
            opportunities = _sum_present(metrics, ('proj_pass_att', 'proj_rush_att'))
            yards = _sum_present(metrics, ('proj_pass_yd', 'proj_rush_yd'))
            tds = _sum_present(metrics, ('proj_pass_td', 'proj_rush_td'))
        elif pos in ('RB', 'WR', 'TE'):
            opportunities = _sum_present(metrics, ('proj_rush_att', 'proj_targets'))
            yards = _sum_present(metrics, ('proj_rush_yd', 'proj_rec_yd'))
            tds = _sum_present(metrics, ('proj_rush_td', 'proj_rec_td'))
        else:
            opportunities = yards = tds = None
        week_proj = _score(proj_stats, pos, scoring_table)
        # Share of the projection that is kick/punt return yardage/TDs — legitimately worth points in
        # this league, but the most volatile source there is (one fumbled return, Chimere Dike W1).
        return_share = None
        if proj_stats and week_proj and pos != 'D/ST':
            return_share = round(score_stat_line(proj_stats, pos, scoring_table)['pts_return'] / week_proj, 2)
        season_proj = _score(record.get('season_proj_stats'), pos, scoring_table)
        per_game = round(season_proj / get_season_games(), 2) if season_proj is not None else None
        rows.append({
            'player_id': str(record['player_id']), 'player_name': record['player_name'], 'pos': pos,
            'nfl_team': record.get('nfl_team'), 'fantasy_team': record.get('fantasy_team'),
            'espn_status': record.get('espn_status'), 'injury_status': record.get('injury_status'),
            'waiver_process_utc': record.get('waiver_process_utc'), 'roster_locked': bool(record.get('roster_locked')),
            'pct_owned': _opt(record.get('pct_owned')), 'pct_owned_change': _opt(record.get('pct_owned_change')),
            'pct_started': _opt(record.get('pct_started')),
            'next_opponent': record.get('opponent'), 'next_kickoff_utc': record.get('kickoff_utc'),
            'week_proj_pts': week_proj, 'week_our_ctp': week_our_ctp,
            'proj_opportunities': opportunities, 'proj_yards': yards, 'proj_tds': tds, 'proj_return_share': return_share,
            'season_proj_pts': season_proj, 'season_proj_per_game': per_game,
            # The part of the per-game value that does NOT come from kick/punt returns: a returner's
            # projection can be league-legal and still vanish the moment the return job moves, so
            # this is the number that says whether a pickup can grow into a starter. The return
            # share is measured on the target week's projection and applied to the season rate.
            'offense_per_game': None if per_game is None or return_share is None else round(per_game * (1 - return_share), 2),
            'our_season_ctp': _opt(our_season_ctp_by_id.get(str(record['player_id']))),
            'season_actual_pts': _score(record.get('season_actual_stats'), pos, scoring_table),
            'prev_season_pts': _score(record.get('prev_season_actual_stats'), pos, scoring_table),
            'week_value': week_proj or 0.0, 'ros_value': per_game or 0.0,
        })
    outlook = pd.DataFrame(rows)
    if len(outlook):
        outlook['rank_score'] = (outlook['week_value'] + outlook['ros_value']).round(2)
    return outlook


def apply_transaction_status(outlook: pd.DataFrame, transaction_pool: pd.DataFrame) -> pd.DataFrame:
    """Overwrite espn_status, waiver_process_utc, roster_locked and fantasy_team with the values
    ESPN reports for the league's transaction scoring period (see module docstring). Players the
    transaction-period pull doesn't list keep what they had."""
    if len(transaction_pool) == 0:
        return outlook
    by_id = {str(record['player_id']): record for record in transaction_pool.to_dict('records')}
    updated = outlook.copy()
    for column in ('espn_status', 'waiver_process_utc', 'roster_locked', 'fantasy_team'):
        current = updated[column] if column in updated.columns else [None] * len(updated)
        updated[column] = [
            by_id[player_id].get(column) if player_id in by_id else value
            for player_id, value in zip(updated['player_id'], current)
        ]
    updated['roster_locked'] = updated['roster_locked'].fillna(False).astype(bool)
    return updated


def build_week_history(week_inputs: dict) -> dict:
    """{week: {'calc': week_actual_calc, 'stats': week_stats_current, 'estimates': estimate history}}
    -> {player_id: history dict}: a short per-week text ('W1 20,2 (odhad* 6,8)' — '*' marks an
    estimate only logged after kickoff), and the latest week's points, estimate and difference."""
    weeks_by_player = {}
    for week in sorted(week_inputs):
        data = week_inputs[week]
        calc, stats, estimates = data['calc'], data['stats'], data['estimates']
        if len(calc) == 0:
            continue
        kickoff_by_id = dict(zip(stats['player_id'].astype(str), stats['kickoff_utc'])) if len(stats) else {}
        estimates_by_id = {player_id: group for player_id, group in estimates.groupby('player_id')} if len(estimates) else {}
        empty = pd.DataFrame(columns=['pulled_at', 'estimate_source', 'proj_pts'])
        for record in calc.to_dict('records'):
            player_id = str(record['player_id'])
            estimate, timing = select_last_estimate(estimates_by_id.get(player_id, empty), kickoff_by_id.get(player_id))
            expected = _opt(estimate.get('proj_pts')) if estimate else None
            weeks_by_player.setdefault(player_id, []).append((week, float(record['pts_total']), expected, timing))

    history = {}
    for player_id, weeks in weeks_by_player.items():
        parts = []
        for week, points, expected, timing in weeks:
            marker = '*' if timing == 'after_kickoff' else ''
            parts.append(f'W{week} {fmt_cz(points)}' + (f' (odhad{marker} {fmt_cz(expected)})' if expected is not None else ''))
        _, last_points, last_expected, _ = weeks[-1]
        history[player_id] = {
            'history': '; '.join(parts), 'last_week_pts': last_points, 'last_week_exp': last_expected,
            'last_week_delta': round(last_points - last_expected, 2) if last_expected is not None else None,
        }
    return history


def attach_history_and_usage(outlook: pd.DataFrame, history: dict, usage_by_id: dict) -> pd.DataFrame:
    enriched = outlook.copy()
    for column in ('history', 'last_week_pts', 'last_week_exp', 'last_week_delta'):
        enriched[column] = [history.get(player_id, {}).get(column) for player_id in enriched['player_id']]
    enriched['history'] = enriched['history'].fillna('bez letošních statistik')
    for column in ('offense_pct', 'target_share'):
        enriched[column] = [_opt((usage_by_id.get(player_id) or {}).get(column)) for player_id in enriched['player_id']]
    return enriched


def _lineup_players(records: list, value_key: str) -> list:
    return [(record['player_id'], record['pos'], float(record[value_key] or 0.0)) for record in records]


def _best_moves(candidate: dict, active: list, droppable: list) -> tuple:
    """Best (week, season) add-drop options for `candidate` choosing the drop from `droppable`."""
    _, base_week = optimal_lineup(_lineup_players(active, 'week_value'))
    _, base_ros = optimal_lineup(_lineup_players(active, 'ros_value'))
    best_week = best_ros = None
    for drop in droppable:
        trial = [record for record in active if record['player_id'] != drop['player_id']] + [candidate]
        _, week_total = optimal_lineup(_lineup_players(trial, 'week_value'))
        _, ros_total = optimal_lineup(_lineup_players(trial, 'ros_value'))
        option = {
            'drop': drop['player_name'], 'gain_week': round(week_total - base_week, 2), 'gain_ros': round(ros_total - base_ros, 2),
            'drop_value': float(drop['ros_value'] or 0.0) + float(drop['week_value'] or 0.0),
        }
        if best_week is None or (option['gain_week'], option['gain_ros'], -option['drop_value']) > (best_week['gain_week'], best_week['gain_ros'], -best_week['drop_value']):
            best_week = option
        if best_ros is None or (option['gain_ros'], option['gain_week'], -option['drop_value']) > (best_ros['gain_ros'], best_ros['gain_week'], -best_ros['drop_value']):
            best_ros = option
    return best_week, best_ros


def build_position_summary(our_roster: pd.DataFrame, position_limits: dict) -> pd.DataFrame:
    """How many players we hold at each position against this league's stated limit (see
    support_sources.parse_espn_position_limits — advisory, ESPN's own numbers don't match our
    roster). at_limit marks a position where a pickup most likely has to be paid for by dropping
    someone from that same position."""
    active = our_roster[our_roster['roster_slot'] != 'IR']
    rows = []
    for pos, count in active['pos'].value_counts().items():
        limit = position_limits.get(pos)
        rows.append({
            'pos': pos, 'na_soupisce': int(count), 'limit_espn': int(limit) if limit else None,
            'at_limit': bool(limit and count >= limit),
        })
    for pos, limit in position_limits.items():
        if pos not in set(active['pos']):
            rows.append({'pos': pos, 'na_soupisce': 0, 'limit_espn': int(limit) if limit else None, 'at_limit': False})
    table = pd.DataFrame(rows).sort_values('na_soupisce', ascending=False).reset_index(drop=True)
    table['limit_espn'] = table['limit_espn'].astype('Int64')  # keep it 5, not 5.0, next to the count
    return table


def evaluate_candidate(candidate: dict, our_roster: pd.DataFrame) -> dict:
    """What adding `candidate` does for our team: the weakest active player at his position (and the
    difference), the best drop for next week's lineup and for the season-long lineup, and the best
    season-long drop among players NOT roster-locked right now (best_drop_now)."""
    active = [record for record in our_roster.to_dict('records') if record.get('roster_slot') != 'IR']
    # An IR-status player belongs on a free IR slot, not on the scrap heap: parking him there frees
    # the same roster spot without losing him, so he is never offered as the drop (2026-09-17:
    # Jordan Mason went on IR and the report wanted him dropped ahead of a far weaker Addison).
    droppable = [record for record in active if record.get('injury_status') not in IR_STATUSES] or active
    best_week, best_ros = _best_moves(candidate, active, droppable)
    unlocked = [record for record in droppable if not record.get('roster_locked')]
    week_now, ros_now = _best_moves(candidate, active, unlocked) if unlocked else (None, None)
    # Same-position drop: what the move costs if the position is full and the spot has to come
    # from that position (this league states WR 5 / RB 6 / D/ST 2, see parse_espn_position_limits).
    same_position = [record for record in droppable if record['pos'] == candidate['pos']]
    _, ros_same_pos = _best_moves(candidate, active, same_position) if same_position else (None, None)

    # Bench value: the roster's weakest man at ANY position, since a bench spot is not tied to a
    # position — this is what an add/drop actually competes with when the newcomer doesn't start.
    weakest_overall = min(droppable, key=lambda record: (record['ros_value'] or 0.0, record['week_value'] or 0.0)) if droppable else None
    same_pos = [record for record in active if record['pos'] == candidate['pos']]
    weakest = min(same_pos, key=lambda record: (record['ros_value'] or 0.0, record['week_value'] or 0.0)) if same_pos else None
    gain_week = best_week['gain_week'] if best_week else 0.0
    gain_ros = best_ros['gain_ros'] if best_ros else 0.0
    return {
        'worst_roster_player': weakest_overall['player_name'] if weakest_overall else None,
        'bench_upgrade': round(candidate['ros_value'] - weakest_overall['ros_value'], 2) if weakest_overall else None,
        'replaces_same_pos': weakest['player_name'] if weakest else None,
        'same_pos_week_delta': round(candidate['week_value'] - weakest['week_value'], 2) if weakest else None,
        'same_pos_ros_delta': round(candidate['ros_value'] - weakest['ros_value'], 2) if weakest else None,
        # A drop is only named when the move actually gains something — otherwise "the best drop"
        # is just whoever happens to be least valuable, which reads like advice to cut him.
        'lineup_gain_week': gain_week,
        'best_drop_week': best_week['drop'] if best_week and gain_week > 0 else None,
        'lineup_gain_ros_per_game': gain_ros,
        'best_drop_ros': best_ros['drop'] if best_ros and gain_ros > 0 else None,
        'week_gain_with_ros_drop': best_ros['gain_week'] if best_ros and gain_ros > 0 else None,
        'best_drop_same_pos': ros_same_pos['drop'] if ros_same_pos and ros_same_pos['gain_ros'] > 0 else None,
        'lineup_gain_ros_same_pos': ros_same_pos['gain_ros'] if ros_same_pos else 0.0,
        'best_drop_now': ros_now['drop'] if ros_now and ros_now['gain_ros'] > 0 else None,
        'lineup_gain_ros_now': ros_now['gain_ros'] if ros_now else 0.0,
        'lineup_gain_week_now': ros_now['gain_week'] if ros_now and ros_now['gain_ros'] > 0 else None,
    }


def decision_deadline(candidate: dict, now_utc: str):
    """(availability text, deadline text): a waiver claim must be in before ESPN processes it; a
    free agent can be added right away, but only helps this week if added before his own kickoff."""
    kickoff = candidate.get('next_kickoff_utc')
    kickoff = None if is_missing_value(kickoff) else kickoff
    if candidate.get('espn_status') == 'WAIVERS':
        clears = candidate.get('waiver_process_utc')
        clears = None if is_missing_value(clears) else clears
        if not clears:
            return 'waiver', 'termín zpracování ESPN neuvádí'
        text = f'claim do {format_prague_time(clears)}'
        if candidate.get('roster_locked'):
            text += ' (na waiveru, protože jeho zápas v aktuálním týdnu už začal)'
        if clears < now_utc:
            text += ' (termín už minul — ověřit v aplikaci)'
        elif kickoff and clears >= kickoff:
            text += f'; uvolní se až po výkopu ({format_prague_time(kickoff)})'
        return 'waiver', text
    if kickoff:
        return 'volný – přidat ihned', f'před výkopem {format_prague_time(kickoff)}'
    return 'volný – přidat ihned', 'tento týden nehraje'


def build_verdict(candidate: dict, evaluation: dict, week: int, waiver_rank, team_count: int, position_summary: dict = None) -> str:
    gain_ros, gain_week = evaluation['lineup_gain_ros_per_game'], evaluation['lineup_gain_week']
    if gain_ros >= 1.0:
        text = (f"Dlouhodobé zlepšení sestavy: za {evaluation['best_drop_ros']} {fmt_cz(gain_ros, signed=True)} b./zápas "
                f"(v týdnu {week} {fmt_cz(evaluation['week_gain_with_ros_drop'], signed=True)} b.).")
    elif gain_week >= 3.0:
        text = (f"Streamovací tip na týden {week}: za {evaluation['best_drop_week']} {fmt_cz(gain_week, signed=True)} b. v sestavě; "
                f"dlouhodobě přínos {fmt_cz(gain_ros, signed=True)} b./zápas.")
    elif gain_ros > 0.2 or gain_week > 0.5:
        parts = []
        if gain_week > 0:
            parts.append(f"týden {week} {fmt_cz(gain_week, signed=True)} b. (za {evaluation['best_drop_week']})")
        if gain_ros > 0:
            parts.append(f"sezóna {fmt_cz(gain_ros, signed=True)} b./zápas (za {evaluation['best_drop_ros']})")
        text = 'Okrajové zlepšení: ' + ', '.join(parts) + '.'
    elif (evaluation['same_pos_ros_delta'] or 0.0) > 0:
        text = (f"Do nejlepší sestavy se nevejde, ale je lepší než {evaluation['replaces_same_pos']} "
                f"({fmt_cz(evaluation['same_pos_ros_delta'], signed=True)} b./zápas) — pojistka na lavičku.")
    else:
        text = 'Pro naši soupisku teď bez přínosu.'
    best_drop, drop_now = evaluation.get('best_drop_ros'), evaluation.get('best_drop_now')
    if gain_ros > 0 and best_drop and drop_now != best_drop:
        if drop_now:
            text += (f" {best_drop} je teď zamčený (jeho zápas v aktuálním týdnu už začal) — hned jde uvolnit jen {drop_now} "
                     f"({fmt_cz(evaluation.get('lineup_gain_ros_now'), signed=True)} b./zápas), {best_drop} až po přechodu ESPN na další týden.")
        else:
            text += f' {best_drop} je teď zamčený — uvolnit ho půjde až po přechodu ESPN na další týden.'
    at_limit = (position_summary or {}).get(candidate['pos'])
    if at_limit and evaluation.get('best_drop_ros') and at_limit.get('at_limit'):
        same_pos_drop = evaluation.get('best_drop_same_pos')
        text += (f" Na pozici {candidate['pos']} máme plný stav ({at_limit['na_soupisce']}/{at_limit['limit_espn']} podle ESPN)"
                 + (f", takže místo nejspíš musí uvolnit hráč ze stejné pozice: {same_pos_drop} ({fmt_cz(evaluation.get('lineup_gain_ros_same_pos'), signed=True)} b./zápas)."
                    if same_pos_drop else ' — přidání by znamenalo pustit jiného hráče téže pozice.'))
    return_share = candidate.get('proj_return_share')
    if not is_missing_value(return_share) and return_share is not None and return_share >= 0.4:
        text += f' Pozor: {round(return_share * 100):d} % projekce tvoří returny — volatilní zdroj bodů.'
    if candidate.get('espn_status') == 'WAIVERS' and waiver_rank:
        text += f' Waiver: naše pořadí {waiver_rank}/{team_count} (klasické pořadí, po úspěšném claimu jdeme na konec).'
    injury = candidate.get('injury_status')
    if injury and injury not in ('ACTIVE', 'NORMAL'):
        text += f' Zdravotní stav: {injury}.'
    return text


def evaluate_candidates(candidates: pd.DataFrame, our_roster: pd.DataFrame, week: int, waiver_rank, team_count: int, now_utc: str, position_summary: dict = None) -> pd.DataFrame:
    rows = []
    for record in candidates.to_dict('records'):
        evaluation = evaluate_candidate(record, our_roster)
        availability, deadline = decision_deadline(record, now_utc)
        rows.append({
            **record, **evaluation, 'availability': availability, 'decision_deadline': deadline,
            'next_kickoff': format_prague_time(record.get('next_kickoff_utc')),
            'verdict': build_verdict(record, evaluation, week, waiver_rank, team_count, position_summary),
        })
    return pd.DataFrame(rows)


def top_by_position(evaluated: pd.DataFrame, pos: str, top_n: int) -> pd.DataFrame:
    ranked = evaluated[evaluated['pos'] == pos].sort_values(['rank_score', 'season_proj_per_game'], ascending=False).head(top_n).copy()
    ranked['pos_rank'] = range(1, len(ranked) + 1)
    return ranked.reindex(columns=get_candidate_columns())


def build_recommendations(evaluated: pd.DataFrame, limit: int = 25) -> pd.DataFrame:
    """Every candidate that improves the best week OR season lineup, season-long gain first."""
    useful = evaluated[(evaluated['lineup_gain_ros_per_game'] > 0) | (evaluated['lineup_gain_week'] > 0)]
    ranked = useful.sort_values(['lineup_gain_ros_per_game', 'lineup_gain_week'], ascending=False).head(limit).copy()
    ranked['pos_rank'] = range(1, len(ranked) + 1)
    return ranked.reindex(columns=get_candidate_columns())


def build_roster_rows(our_roster: pd.DataFrame, evaluated: pd.DataFrame, playoff_weeks: tuple = ()) -> pd.DataFrame:
    """Our roster with next week's and the season's value, whether each player makes the best
    lineup, how weak he is within his position, and the best available upgrade at his position."""
    active = [record for record in our_roster.to_dict('records') if record.get('roster_slot') != 'IR']
    week_ids, _ = optimal_lineup(_lineup_players(active, 'week_value'))
    ros_ids, _ = optimal_lineup(_lineup_players(active, 'ros_value'))
    roster = our_roster.copy()
    roster['in_best_week_lineup'] = roster['player_id'].isin(week_ids)
    roster['in_best_season_lineup'] = roster['player_id'].isin(ros_ids)
    roster['weakest_at_pos_rank'] = roster.groupby('pos')['ros_value'].rank(method='first', ascending=True).astype(int)
    roster['next_kickoff'] = [format_prague_time(value) for value in roster['next_kickoff_utc']]
    roster['bye_v_playoff'] = [not is_missing_value(bye) and int(bye) in set(playoff_weeks) for bye in roster['bye_week']]
    upgrades = []
    for record in roster.to_dict('records'):
        better = evaluated[(evaluated['pos'] == record['pos']) & (evaluated['ros_value'] > record['ros_value'])]
        if len(better):
            best = better.sort_values('ros_value', ascending=False).iloc[0]
            upgrades.append(f"{best['player_name']} ({best['espn_status']}, {fmt_cz(best['ros_value'] - record['ros_value'], signed=True)} b./zápas)")
        else:
            upgrades.append('–')
    roster['best_available_upgrade'] = upgrades
    return roster.sort_values(['pos', 'ros_value'], ascending=[True, False]).reindex(columns=get_roster_columns())


def build_prior_week_usage(pool_proj_prior: pd.DataFrame) -> dict:
    """{player_id: projected opportunities} out of an earlier week's whole-pool projection
    (2_proj_espn_global_w_<week>.xlsx/pool_proj_current). Opportunities = carries + targets, or
    pass attempts for a QB — ESPN publishes no snap projection, so this is the closest thing to
    "how big a role do they expect", and next to the same number for the target week it shows
    whether that role is growing."""
    if len(pool_proj_prior) == 0:
        return {}
    usage = {}
    for record in pool_proj_prior.to_dict('records'):
        if record.get('pos') == 'QB':
            opportunities = _sum_present(record, ('proj_pass_att', 'proj_rush_att'))
        elif record.get('pos') in ('RB', 'WR', 'TE'):
            opportunities = _sum_present(record, ('proj_rush_att', 'proj_targets'))
        else:
            opportunities = None
        usage[str(record['player_id'])] = opportunities
    return usage


def attach_prior_week_usage(outlook: pd.DataFrame, prior_usage: dict) -> pd.DataFrame:
    """proj_opp_prev (last week's projected volume), proj_opp_target (this week's) and the trend."""
    enriched = outlook.copy()
    enriched['proj_opp_prev'] = [prior_usage.get(player_id) for player_id in enriched['player_id']]
    enriched['proj_opp_target'] = enriched['proj_opportunities']
    enriched['proj_opp_trend'] = [
        None if is_missing_value(prev) or is_missing_value(target) else round(float(target) - float(prev), 1)
        for prev, target in zip(enriched['proj_opp_prev'], enriched['proj_opp_target'])
    ]
    return enriched


def attach_bye_weeks(outlook: pd.DataFrame, bye_week_by_team: dict) -> pd.DataFrame:
    """Add each player's own bye week (support_sources.fetch_espn_bye_weeks) — the week a roster
    spot produces nothing, which is half of whether a free agent actually FITS this roster."""
    enriched = outlook.copy()
    enriched['bye_week'] = [bye_week_by_team.get(team) for team in enriched['nfl_team']]
    return enriched


def build_bye_gaps(our_roster: pd.DataFrame) -> dict:
    """{position: [weeks where EVERY active player of ours at that position is on bye]} — the holes
    a free agent can plug even when he never cracks the best lineup."""
    gaps = {}
    active = our_roster[our_roster['roster_slot'] != 'IR']
    for pos, rows in active.groupby('pos'):
        counts = {}
        for bye in rows['bye_week']:
            if not is_missing_value(bye):
                counts[int(bye)] = counts.get(int(bye), 0) + 1
        weeks = sorted(week for week, count in counts.items() if count == len(rows))
        if weeks:
            gaps[pos] = weeks
    return gaps


def classify_fit(candidate: dict, roster_counts: dict, bye_gaps: dict, week: int, startable_per_game: float = 5.0, playoff_weeks: tuple = ()) -> tuple:
    """(fit score, Czech reason) for one available player — how well he fits OUR roster rather than
    how good he is in the abstract: lineup gain first, then a position we cannot field, then a bye
    week hole, then simply being better than our weakest man there."""
    pos = candidate['pos']
    gain_ros = candidate.get('lineup_gain_ros_per_game') or 0.0
    gain_week = candidate.get('lineup_gain_week') or 0.0
    same_pos_delta = candidate.get('same_pos_ros_delta') or 0.0
    per_game = candidate.get('season_proj_per_game') or 0.0
    bye = candidate.get('bye_week')
    score, reasons = 0.0, []

    if gain_ros >= 0.5:
        score = max(score, 100 + gain_ros * 10)
        reasons.append(f"zlepší sezónní sestavu o {fmt_cz(gain_ros, signed=True)} b./zápas (za {candidate.get('best_drop_ros')})")
    if gain_week >= 2.0:
        score = max(score, 60 + gain_week)
        reasons.append(f"v týdnu {week} přidá do sestavy {fmt_cz(gain_week, signed=True)} b. (za {candidate.get('best_drop_week')})")
    count = roster_counts.get(pos, 0)
    if count == 0:
        score = max(score, 70 + per_game)
        reasons.append(f'na pozici {pos} nemáme nikoho')
    elif count == 1 and per_game >= startable_per_game:
        score = max(score, 45 + per_game)
        reasons.append(f'na pozici {pos} máme jen jednoho hráče')
    if not is_missing_value(bye) and pos in bye_gaps and int(bye) not in bye_gaps[pos] and per_game >= startable_per_game:
        score = max(score, 35 + per_game)
        reasons.append(f'pokryje bye týden {bye_gaps[pos][0]}, kdy na pozici {pos} nemáme nikoho')
    bench_upgrade = candidate.get('bench_upgrade') or 0.0
    if bench_upgrade > 0:
        score = max(score, 20 + bench_upgrade * 2)
        reasons.append(f"zlepší lavičku o {fmt_cz(bench_upgrade, signed=True)} b./zápas proti {candidate.get('worst_roster_player')}")
    if same_pos_delta > 0:
        score = max(score, 10 + same_pos_delta)
        reasons.append(f"je o {fmt_cz(same_pos_delta, signed=True)} b./zápas lepší než {candidate.get('replaces_same_pos')}")

    # Play off (weeks 14-18 here, 9 of 10 teams qualify) is what the season is actually decided in:
    # a bye there costs a whole playoff round, and plugging a playoff hole is worth more than a
    # regular-season one.
    playoff = set(playoff_weeks)
    playoff_gaps = {pos_name: [w for w in weeks if w in playoff] for pos_name, weeks in bye_gaps.items()}
    playoff_gaps = {pos_name: weeks for pos_name, weeks in playoff_gaps.items() if weeks}
    if not is_missing_value(bye) and int(bye) in playoff:
        score = max(0.0, score - 15)
        reasons.append(f'POZOR: bye v play off týdnu {int(bye)}')
    if pos in playoff_gaps and (is_missing_value(bye) or int(bye) not in playoff_gaps[pos]) and per_game >= startable_per_game:
        score += 25
        reasons.append(f'pokryje play off bye v týdnu {playoff_gaps[pos][0]}, kdy na pozici {pos} nemáme nikoho')
    return round(score, 2), '; '.join(reasons) if reasons else 'pro naši soupisku bez přínosu'


def attach_fit(evaluated: pd.DataFrame, our_roster: pd.DataFrame, week: int, playoff_weeks: tuple = ()) -> pd.DataFrame:
    """fit_score / fit_reason for every candidate (see classify_fit)."""
    if len(evaluated) == 0:
        return evaluated
    active = our_roster[our_roster['roster_slot'] != 'IR']
    roster_counts = active['pos'].value_counts().to_dict()
    bye_gaps = build_bye_gaps(our_roster)
    scored = []
    playoff = set(playoff_weeks)
    for record in evaluated.to_dict('records'):
        score, reason = classify_fit(record, roster_counts, bye_gaps, week, playoff_weeks=playoff_weeks)
        bye = record.get('bye_week')
        scored.append({**record, 'fit_score': score, 'fit_reason': reason,
                       'bye_v_playoff': not is_missing_value(bye) and int(bye) in playoff})
    return pd.DataFrame(scored)


def build_bye_calendar(our_roster: pd.DataFrame, playoff_weeks: tuple = ()) -> pd.DataFrame:
    """Week by week: who of ours is on bye, what is left per position, whether a legal lineup can be
    filled at all, and what the best lineup is worth against a week with nobody off. Bye weeks are
    the other half of "does this free agent fit": a pickup whose bye lands on an already thin week
    helps less than the raw projection suggests."""
    active = our_roster[our_roster['roster_slot'] != 'IR']

    def available_for(week):
        return [
            (row['player_name'], row['pos'], float(row['ros_value'] or 0.0))
            for _, row in active.iterrows()
            if is_missing_value(row['bye_week']) or int(row['bye_week']) != week
        ]

    _, full_value, _ = lineup_with_slots(available_for(0))
    rows = []
    for week in sorted({int(bye) for bye in active['bye_week'] if not is_missing_value(bye)}):
        out = active[active['bye_week'] == week]
        available = available_for(week)
        _, value, fills = lineup_with_slots(available)
        unfilled = [slot for slot, (taken, count) in fills.items() if taken < count]
        counts = {pos: sum(1 for _, player_pos, _ in available if player_pos == pos) for pos in ('QB', 'RB', 'WR', 'TE', 'K', 'D/ST')}
        rows.append({
            'week': week, 'je_playoff': week in set(playoff_weeks), 'out_count': len(out), 'players_out': ', '.join(out['player_name']),
            'left_QB': counts['QB'], 'left_RB': counts['RB'], 'left_WR': counts['WR'],
            'left_TE': counts['TE'], 'left_K': counts['K'], 'left_DST': counts['D/ST'],
            'lineup_value': value, 'delta_vs_full': round(value - full_value, 2),
            'can_fill_lineup': not unfilled, 'unfilled_slots': ', '.join(unfilled) or '–',
        })
    return pd.DataFrame(rows)


def build_entry_thresholds(our_roster: pd.DataFrame, positions: tuple = ('QB', 'RB', 'WR', 'TE', 'K', 'D/ST'), step: float = 0.1, ceiling: float = 40.0) -> dict:
    """{position: points per game a newcomer needs before he improves our best lineup at all}.

    This is the number that decides whether a pickup is a starter or just bench depth: below it he
    can only ever cover a bye or an injury, however good his week 1 looked (asked 2026-09-17 about
    Dallas Goedert, whose 20.2 in week 1 came from two touchdowns).
    """
    active = our_roster[our_roster['roster_slot'] != 'IR']
    players = [(row['player_name'], row['pos'], float(row['ros_value'] or 0.0)) for _, row in active.iterrows()]
    _, base_value, _ = lineup_with_slots(players)
    thresholds = {}
    for pos in positions:
        value = step
        while value <= ceiling:
            _, total, _ = lineup_with_slots(players + [('KANDIDÁT', pos, value)])
            if total > base_value + 1e-9:
                thresholds[pos] = round(value, 1)
                break
            value = round(value + step, 2)
        else:
            thresholds[pos] = None
    return thresholds


def build_ir_options(our_roster: pd.DataFrame) -> dict:
    """{free IR slots, players we could park there} — an IR-status player moved to a free IR slot
    frees a roster spot, so a pickup need not cost anyone."""
    used = int((our_roster['roster_slot'] == 'IR').sum())
    eligible = our_roster[(our_roster['roster_slot'] != 'IR') & (our_roster['injury_status'].isin(IR_STATUSES))]
    return {'free_slots': max(0, IR_SLOTS - used), 'players': list(eligible['player_name'])}


def build_free_agent_focus(evaluated: pd.DataFrame, top_n: int = 20, max_per_pos: int = 3) -> pd.DataFrame:
    """Only players addable without a waiver claim (FREEAGENT), ranked by how well they fit us and
    capped per position, so one thin position (14 free TEs when we roster none) can't crowd the
    list out."""
    if len(evaluated) == 0 or 'fit_score' not in evaluated.columns:
        return pd.DataFrame(columns=get_candidate_columns())
    free = evaluated[(evaluated['espn_status'] == 'FREEAGENT') & (evaluated['fit_score'] > 0)].copy()
    if len(free) == 0:
        return pd.DataFrame(columns=get_candidate_columns())
    ranked = free.sort_values(['fit_score', 'rank_score'], ascending=False)
    ranked = ranked.groupby('pos', group_keys=False).head(max_per_pos).sort_values(['fit_score', 'rank_score'], ascending=False).head(top_n)
    ranked['pos_rank'] = range(1, len(ranked) + 1)
    return ranked.reindex(columns=get_candidate_columns())

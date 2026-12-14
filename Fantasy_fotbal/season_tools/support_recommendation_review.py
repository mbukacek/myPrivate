"""Recommendation review — did Claude's lineup advice hold up? (added 2026-11-25)

Input: claude_recommendations_w_NN.csv in the repo root, written when the lineup advice is given
(before the week's first relevant kickoff): columns player_name, recommendation (START / BENCH),
reason (why, in a few words), post_mortem (optional, filled in after the week). Players of our
roster missing from the file count as 'not covered'.

The review compares the advice with what was actually started and with the best possible lineup
in hindsight (support_week_review.find_optimal_lineup), and for every miss names the probable
cause from the role-check flags the player had BEFORE the week (support_role_check run with the
week as target, i.e. only earlier games) — so repeated causes become visible across weeks.

Pure functions; nothing here reads or writes files.
"""
from __future__ import annotations

import pandas as pd

from support_workbook_io import is_missing_value


def get_recommendation_columns() -> list:
    return ['player_name', 'pos', 'recommendation', 'reason', 'actual_slot', 'started', 'in_optimal_lineup', 'actual_pts',
            'outcome', 'pre_week_flags', 'probable_cause', 'post_mortem']


def _cause_for_bad_start(flags: str) -> str:
    causes = []
    if 'TD_DEPENDENT' in flags:
        causes.append('TD výkyv — body z útoku stály na touchdownech')
    if 'ROLE_MISMATCH' in flags:
        causes.append('deklarovaná role bez reálného využití')
    if 'TARGETS_FALLING' in flags:
        causes.append('klesající targety přehlédnuty')
    if 'RETURN_ROLE_LOST' in flags:
        causes.append('returner bez returnů')
    if 'SMALL_SAMPLE' in flags or 'BACK_FROM_ABSENCE' in flags:
        causes.append('rozhodnuto na málo datech')
    return '; '.join(causes) or 'rozptyl — před týdnem bez varovného signálu'


def _cause_for_bad_bench(flags: str) -> str:
    causes = []
    if 'RETURN_ROLE_BACK' in flags or 'BACK_FROM_ABSENCE' in flags:
        causes.append('návrat role po absenci podceněn')
    if 'RETURNER' in flags:
        causes.append('returner hodnocen podle útočných snapů místo počtu returnů')
    if 'RETURN_ROLE_UNDECLARED' in flags:
        causes.append('skutečný returner mimo depth chart')
    return '; '.join(causes) or 'rozptyl — před týdnem bez signálu pro start'


def build_recommendation_review(our_players: pd.DataFrame, recommendations: pd.DataFrame, pre_week_flags_by_id: dict) -> tuple:
    """our_players: our team's rows of the week review Players sheet (player_id, player_name, pos,
    slot, is_starter, in_optimal_lineup, actual_pts). recommendations: the CSV (see module doc).
    pre_week_flags_by_id: {player_id: 'FLAG, FLAG'} from support_role_check with target = this week.
    Returns (rows DataFrame, summary dict with recommended/actual/optimal points and the loss)."""
    columns = get_recommendation_columns()
    if our_players is None or len(our_players) == 0:
        return pd.DataFrame(columns=columns), {}
    recs = recommendations.copy() if recommendations is not None else pd.DataFrame(columns=['player_name', 'recommendation'])
    for col in ('player_name', 'recommendation', 'reason', 'post_mortem'):
        if col not in recs.columns:
            recs[col] = ''
    recs['recommendation'] = recs['recommendation'].fillna('').astype(str).str.upper().str.strip()
    by_name = {str(r['player_name']).strip(): r for r in recs.to_dict('records')}

    rows, rec_pts, actual_pts, optimal_pts = [], 0.0, 0.0, 0.0
    for player in our_players.to_dict('records'):
        if player.get('slot') == 'IR':
            continue
        pts = 0.0 if is_missing_value(player.get('actual_pts')) else float(player['actual_pts'])
        started, optimal = bool(player.get('is_starter')), bool(player.get('in_optimal_lineup'))
        rec = by_name.get(str(player['player_name']).strip(), {})
        advice = rec.get('recommendation') or ''
        flags = str(pre_week_flags_by_id.get(str(player['player_id']), '') or '')
        actual_pts += pts if started else 0.0
        optimal_pts += pts if optimal else 0.0
        rec_pts += pts if advice == 'START' else 0.0
        if advice == 'START':
            outcome, cause = ('OK', '') if optimal else ('CHYBA: doporučen start, nepatřil do nejlepší sestavy', _cause_for_bad_start(flags))
        elif advice == 'BENCH':
            outcome, cause = ('OK', '') if not optimal else ('CHYBA: doporučena lavička, patřil do nejlepší sestavy', _cause_for_bad_bench(flags))
        else:
            outcome, cause = 'nepokryto doporučením', ''
        rows.append({
            'player_name': player['player_name'], 'pos': player.get('pos'), 'recommendation': advice or None, 'reason': rec.get('reason') or None,
            'actual_slot': player.get('slot'), 'started': started, 'in_optimal_lineup': optimal, 'actual_pts': pts,
            'outcome': outcome, 'pre_week_flags': flags or None, 'probable_cause': cause or None, 'post_mortem': rec.get('post_mortem') or None,
        })
    table = pd.DataFrame(rows).reindex(columns=columns)
    covered = bool(len(recs) and (recs['recommendation'] == 'START').any())
    summary = {
        'recommended_pts': round(rec_pts, 2) if covered else None,
        'actual_pts': round(actual_pts, 2),
        'optimal_pts': round(optimal_pts, 2),
        'recommendation_loss': round(optimal_pts - rec_pts, 2) if covered else None,
        'errors': int(table['outcome'].astype(str).str.startswith('CHYBA').sum()),
    }
    return table, summary

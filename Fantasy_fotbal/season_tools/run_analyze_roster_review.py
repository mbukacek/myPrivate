"""Analytic report (not ETL), SCREEN OUTPUT ONLY: review of OUR roster after a played round, for the coming round.

Part 1 prints the methodology (support_roster_review.py has the maths), part 2 the analysis: our roster (who to keep /
who is replaceable / bench value / bye coverage), the moves we made and what they produced, and free agents to buy or to
watch. Nothing is written to disk. Reads what run_refresh_all.py has already loaded.

Usage:
    python run_analyze_roster_review.py
    python run_analyze_roster_review.py --team CzechMate --top 8
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from support_ids import normalize_team
from support_player_card_loader import load_card_inputs
from support_roster_review import (
    best_lineup, best_swap, build_defense_factors, gain_weeks, build_espn_weekly, build_game_log, build_opponent_map, build_weekly_values,
    dedupe_transactions, effective_week, espn_next_level, expected_ppg, get_blend_weights, get_defense_shrink_games, get_lineup_slots,
    get_trend_thresholds, lineup_totals, player_values_to_us, roster_value, summarize_form, upcoming_schedule_factor,
)
from support_schema import get_league_config

BASE_DIR = Path(__file__).resolve().parent.parent
UNAVAILABLE_STATUSES = ('INJURED RESERVE', 'OUT', 'SUSPENSION')


def safe_team(value) -> str:
    return normalize_team(value) if isinstance(value, str) else ''


def read_actual(last_played: int) -> pd.DataFrame:
    frames = []
    for week in range(1, last_played + 1):
        table = pd.read_excel(BASE_DIR / f'4_scoring_calc_league_w_{week:02d}.xlsx', sheet_name='week_actual_calc')
        frames.append(table[['player_id', 'player_name', 'pos', 'nfl_team', 'week', 'pts_total']])
    actual = pd.concat(frames, ignore_index=True)
    actual['player_id'] = actual['player_id'].astype(str)
    actual['nfl_team'] = actual['nfl_team'].map(safe_team)
    return actual


def build_players(inputs: dict, actual: pd.DataFrame, rosters: pd.DataFrame, form: pd.DataFrame, espn: pd.DataFrame, first_week: int,
                  unavailable_by_status: set, ours: str) -> pd.DataFrame:
    """One row per player in play: name, pos, team, kind, owner, our slot, form, ESPN level and xPPG."""
    stats = inputs['player_weekly'].assign(player_id=lambda frame: frame['player_id'].astype(str)).sort_values('week')
    latest = stats.groupby('player_id').last()
    future = inputs['future_table'].assign(player_id=lambda frame: frame['player_id'].astype(str))
    pool = future.groupby('player_id').last()
    rostered = rosters.assign(player_id=rosters['player_id'].astype(str)).set_index('player_id')
    ids = set(latest.index[latest['pos'].isin(('QB', 'RB', 'WR', 'TE'))]) | set(pool.index[pool['pos'].isin(('K', 'D/ST', 'QB', 'RB', 'WR', 'TE'))]) | set(rostered.index)
    rows = []
    for player_id in ids:
        pos = (rostered['pos'].get(player_id) if player_id in rostered.index else None) or (pool['pos'].get(player_id) if player_id in pool.index else None) \
            or (latest['pos'].get(player_id) if player_id in latest.index else None)
        if pos not in ('QB', 'RB', 'WR', 'TE', 'K', 'D/ST'):
            continue
        name = (rostered['player_name'].get(player_id) if player_id in rostered.index else None) or (pool['player_name'].get(player_id) if player_id in pool.index else None) \
            or (latest['player_name'].get(player_id) if player_id in latest.index else None)
        team = safe_team(pool['nfl_team'].get(player_id) if player_id in pool.index else None) or safe_team(latest['team'].get(player_id) if player_id in latest.index else None)
        kind = 'offense' if pos in ('QB', 'RB', 'WR', 'TE') else 'special'
        form_row = form.loc[player_id] if kind == 'offense' and player_id in form.index else None
        next3 = espn_next_level(espn, player_id, first_week)
        estimate = expected_ppg(form_row, next3)
        rows.append({
            'player_id': player_id, 'name': name, 'pos': pos, 'team': team, 'kind': kind,
            'owner': rostered['team'].get(player_id) if player_id in rostered.index else None,
            'slot': rostered['roster_slot'].get(player_id) if player_id in rostered.index else None,
            'espn_next3': next3, 'espn_w5': float(espn.loc[player_id].get(first_week)) if player_id in espn.index and not pd.isna(espn.loc[player_id].get(first_week)) else np.nan,
            **estimate, 'unavailable': player_id in unavailable_by_status or (rostered['roster_slot'].get(player_id) == 'IR' if player_id in rostered.index else False),
            'injury': pool['injury_status'].get(player_id) if player_id in pool.index else None,
        })
    players = pd.DataFrame(rows).set_index('player_id')
    players = players.join(form[['games', 'ppg', 'adj_ppg', 'last2_ppg', 'snap_pct', 'snap_pct_last2', 'opps_pg', 'opps_pg_last2', 'opp_share', 'd_opp_share_pp', 'd_snap_pp', 'trend']], how='left')
    scored = actual.groupby('player_id')['pts_total'].sum()
    players['pts_total'] = players.index.map(scored).fillna(0.0)
    players['regular'] = ((players['games'] >= 3) & (players['snap_pct_last2'] >= 0.5)).fillna(False)
    return players


def fmt(value, digits: int = 1, plus: bool = False) -> str:
    if value is None or pd.isna(value):
        return '–'
    return f'{value:+.{digits}f}' if plus else f'{value:.{digits}f}'


def print_table(rows: list, headers: list, align: list | None = None) -> None:
    widths = [max(len(str(h)), *(len(str(r[i])) for r in rows)) if rows else len(str(h)) for i, h in enumerate(headers)]
    align = align or ['<'] * len(headers)
    print('  ' + '  '.join(f'{h:{a}{w}}' for h, a, w in zip(headers, align, widths)))
    print('  ' + '  '.join('-' * w for w in widths))
    for row in rows:
        print('  ' + '  '.join(f'{str(c):{a}{w}}' for c, a, w in zip(row, align, widths)))


def print_methodology(last_played: int, first_week: int) -> None:
    cfg, thresholds = get_blend_weights(), get_trend_thresholds()
    print('=' * 100)
    print(f'ČÁST 1 — METODIKA  (po {last_played}. kole, pro {first_week}. kolo)')
    print('=' * 100)
    print(f'''
Cíl: u každého hráče odpovědět na „kolik bodů mi ve zbývajících kolech reálně přinese“ — ne za samostatně, ale PRO NAŠI SOUPISKU.
Proto se nehodnotí hráči po jednom, ale sestavy.

1) Jednotka hodnoty = sestava v daném týdnu.
   Pro každý zbývající týden se vybere nejlepší legální sestava (QB, 2 RB, 2 WR, WR/TE, 2 FLEX, D/ST, K — algoritmus přiřazení)
   z hráčů, které máme, podle očekávaných bodů v TOM týdnu. Hráč na bye, na IR nebo bez projekce má v týdnu 0.
   Součet nejlepších sestav přes týdny je „hodnota soupisky“ (základní část = týdny {first_week}–13, play off = 14–16, finále = 17–18).
   • hodnota hráče pro nás = hodnota soupisky s ním − bez něj (platí pro startéry, lavičku i krytí bye týdnů zároveň);
   • hodnota volného hráče = hodnota soupisky po jeho přidání (a nejlepším vyhazovu) − před.
   Lavička tak dostane cenu přesně tam, kde se používá (bye, zranění), a ne podle „kdo je lepší na papíře“.

2) Očekávané body hráče v týdnu = projekce ESPN toho týdne × korekce úrovně.
   ESPN projekce už zná soupeře, bye a krátkodobé zprávy o roli/zranění (stahujeme je pro všech zbývajících týdnů). Naše korekce mění jen
   ÚROVEŇ (násobek {cfg['scale_low']}–{cfg['scale_high']}), ne tvar týdnů, a vychází z xPPG:
      xPPG = (1−w) × ESPN úroveň (průměr příštích 3 zápasů) + w × forma,     w = min({cfg['form_cap']}, g/(g+{cfg['form_games_pad']}))  (g = odehrané zápasy)
   Forma = body na zápas upravené o sílu soupeřů + člen za změnu role.

3) Nová optika A — „soupeř“ (podhodnocení kvůli těžkému rozpisu).
   Pro každou obranu a pozici se spočítá, kolik našich ligových bodů dostávala soupeřovy hráči na zápas oproti lize (faktor >1 = měkká, <1 = tvrdá).
   Pozorování z 2024–2025: po 4 zápasech mají tyto faktory s pozdějším zbytkem sezóny korelaci jen 0,2–0,4, proto je faktor ZMENŠEN k 1
   (váha n/(n+{get_defense_shrink_games()}), tj. po 4 zápasech asi 40 % pozorované tvrdosti). Body hráče v každém zápase se dělí faktorem soupeře → „adj ppg“.
   Hráč, jehož adj ppg je výrazně nad skutečným ppg, hrál proti tvrdým obranám a je podhodnocený (a naopak). Faktor následujících 4 soupeřů
   ukazuje, jestli se rozpis zlehčuje (>1).

4) Nová optika B — „rostoucí role“.
   Příležitosti = náběhy + targety; sleduje se jejich podíl na týmových příležitostech a podíl snapů. Posledních 2 zápasy vs. předchozí:
   „rising“ při +{thresholds['opportunity_pp']:.0f} p.b. podílu příležitostí nebo +{thresholds['snap_pp']:.0f} p.b. snapů (opačně „falling“; se 3 a méně zápasy se trend nehodnotí smysluplně, bere se jako orientační).
   Do xPPG vstupuje jako bonus/malus: polovina změny příležitostí na zápas × body na příležitost hráče (strop ±{cfg['role_cap_pts']:.0f} b.).

5) Ostatní pravidla.
   • zápas bez nasazení = 0 v ppg (dostupnost je součást hodnoty), ale ve formě (adj ppg) se počítají jen odehrané zápasy;
   • hráči na IR / se statusem OUT mají hodnotu 0 po celé období, dokud ESPN neukáže projekci (rozhodnutí o nich je zvlášť);
   • K a D/ST se berou čistě z ESPN projekcí (bez formy);
   • pozice QB/RB/WR/TE s ≤2 odehranými zápasy mají forma-váhu nízkou — verdikt je tam hlavně ESPN a role.

6) Rozhodovací pravidla (základní část, týdny {first_week}–13, body = rozdíl hodnoty soupisky):
   CORE = ve sestavě ≥7 z 9 týdnů; STARTER = ≥4 týdny; DEPTH = lavička, ale odebrání stojí ≥6 b. (bye/zranění krytí); EXPENDABLE = <6 b.
   Volný hráč je CÍL, pokud po nejlepším vyhazovu přidá ≥2 b. v základní části (nebo ≥1 b. v týdnu {first_week} a ≥2 v play off);
   SLEDOVAT = pod touto hranicí, ale roste mu role, je podhodnocený soupeři nebo je to nejlepší krytí slabé pozice.
   Pozor: 4 kola je málo dat — všechny „forma“ signály jsou zmenšené a doplňují ESPN, nenahrazují ho.
''')


def main() -> None:
    parser = argparse.ArgumentParser(description='Screen-only roster review after a played round.')
    parser.add_argument('--team', default=get_league_config()['our_team'])
    parser.add_argument('--season', type=int, default=2026)
    parser.add_argument('--top', type=int, default=8, help='rows in the buy / watch lists')
    args = parser.parse_args()
    ours = args.team

    inputs = load_card_inputs(BASE_DIR, args.season)
    last_played, first_week = inputs['last_played'], inputs['last_played'] + 1
    actual = read_actual(last_played)
    rosters = inputs['rosters']
    history = pd.read_excel(BASE_DIR / '5_roster_espn_league_y.xlsx', sheet_name='roster_history_log')
    starters = pd.read_excel(BASE_DIR / '5_roster_espn_league_y.xlsx', sheet_name='starters_by_week')
    game_results = inputs['game_results']

    opponents = build_opponent_map(game_results)
    factors = build_defense_factors(actual, opponents)
    log = build_game_log(actual, inputs['player_usage'], opponents, factors)
    form = summarize_form(log)
    espn = build_espn_weekly(inputs['future_table'])
    injury = inputs['injury_log'].assign(player_id=lambda f: f['player_id'].astype(str)).sort_values('report_date').groupby('player_id').last()
    unavailable = set(injury.index[injury['status'].isin(UNAVAILABLE_STATUSES)])
    players = build_players(inputs, actual, rosters, form, espn, first_week, unavailable, ours)
    weeks_all = list(range(first_week, 19))
    values = build_weekly_values(players, espn, opponents, weeks_all, set(players.index[players['unavailable']]))
    positions = players['pos']
    reg, playoff, final = [w for w in weeks_all if w <= 13], [14, 15, 16], [17, 18]

    print_methodology(last_played, first_week)
    print('=' * 100)
    print('ČÁST 2 — ANALÝZA')
    print('=' * 100)

    roster = [pid for pid in players.index if players.loc[pid, 'owner'] == ours]
    mine = players.loc[roster]
    worth = player_values_to_us(values, positions, roster, reg)
    worth_playoff = player_values_to_us(values, positions, roster, playoff)
    worth_w5 = player_values_to_us(values, positions, roster, [first_week])
    lineup_w5_total, lineup_w5 = best_lineup(values.loc[roster, first_week], positions)
    lineup_w5_ids = list(lineup_w5)

    # ---- A. our roster
    print(f'\n[A] NAŠE SOUPISKA ({ours}) — hodnota pro nás a verdikty')
    rows = []
    soft = {pid: upcoming_schedule_factor(factors, opponents, players.loc[pid, 'team'], players.loc[pid, 'pos'], last_played) for pid in roster if players.loc[pid, 'kind'] == 'offense'}
    for pid in sorted(roster, key=lambda p: -worth.loc[p, 'value_to_us']):
        p, w = players.loc[pid], worth.loc[pid]
        if p['unavailable']:
            verdict = 'IR/OUT – rozhodnout'
        elif w['weeks_started'] >= 7:
            verdict = 'CORE'
        elif w['weeks_started'] >= 4:
            verdict = 'STARTER'
        elif w['value_to_us'] >= 6:
            verdict = 'DEPTH'
        else:
            verdict = 'EXPENDABLE'
        rows.append([
            p['name'], p['pos'], p['team'], p['slot'], fmt(p['pts_total']), int(p['games']) if not pd.isna(p['games']) else 0, fmt(p['ppg']), fmt(p['adj_ppg']),
            p['trend'] if p['kind'] == 'offense' else '–', f"{fmt(p['opp_share'] * 100, 0)}%" if not pd.isna(p['opp_share']) else '–',
            fmt(p['espn_w5']), fmt(p['espn_next3']), fmt(p['xppg']), f"{w['weeks_started']}/{w['weeks']}", fmt(w['value_to_us']), fmt(worth_playoff.loc[pid, 'value_to_us']),
            f"{(soft[pid] - 1) * 100:+.0f}%" if pid in soft else '–', verdict,
        ])
    print_table(rows, ['hráč', 'poz', 'tým', 'slot', 'body', 'zápasů', 'ppg', 'adj ppg', 'role', 'podíl příl.', 'ESPN t5', 'ESPN 3t', 'xPPG', 've sest.', 'hodnota z.č.', 'hodn. PO', 'rozpis 4', 'verdikt'],
                 ['<', '<', '<', '<', '>', '>', '>', '>', '<', '>', '>', '>', '>', '>', '>', '>', '>', '<'])
    print('  (body = naše ligové body za 4 kola; ppg jen za odehrané zápasy; „hodnota z.č.“ = očekávané body, které soupisce přidá v týdnech 5–13 '
          'včetně pojištění proti absencím (lavička/bye/zranění); „ve sest.“ = v kolika z 9 týdnů je v nejlepší sestavě; „hodn. PO“ = totéž pro play off 14–16; '
          '„rozpis 4“ = měkkost příštích 4 soupeřů pro pozici, + = měkčí)')
    print('\n  Zranění na IR (poslední záznam v injury logu):')
    for pid in roster:
        if players.loc[pid, 'slot'] == 'IR':
            latest = inputs['injury_log'].assign(player_id=lambda f: f['player_id'].astype(str))
            latest = latest[latest['player_id'] == pid].sort_values('report_date').tail(1)
            note = str(latest['note'].iloc[0])[:150] if len(latest) else ''
            print(f"    {players.loc[pid, 'name']} ({players.loc[pid, 'pos']}, {players.loc[pid, 'team']}): {latest['status'].iloc[0] if len(latest) else '?'} od {str(latest['report_date'].iloc[0])[:10] if len(latest) else '?'} — {note}")

    # ---- B. lineup, bench, byes
    print(f'\n[B] SESTAVA NA {first_week}. KOLO A KRYTÍ BYE TÝDNŮ')
    print('  Nejlepší sestava podle očekávaných bodů (ESPN projekce týdne × naše korekce): celkem', fmt(lineup_w5_total))
    for slot in get_lineup_slots():
        for pid, assigned in list(lineup_w5.items()):
            if assigned == slot:
                print(f"    {slot:<6} {players.loc[pid, 'name']:<22} {fmt(values.loc[pid, first_week])}")
                del lineup_w5[pid]
                break
    current = starters[(starters['team'] == ours) & (starters['week'] == first_week) & starters['is_starter']]
    current_ids = [str(p) for p in current['player_id']]
    current_total = float(sum(values.loc[pid, first_week] for pid in current_ids if pid in values.index))
    benched_best = sorted(set(lineup_w5_ids) - set(current_ids)), sorted(set(current_ids) - set(lineup_w5_ids))
    print(f"  Sestava, kterou máme v ESPN teď: {fmt(current_total)} b. → rozdíl proti nejlepší {fmt(lineup_w5_total - current_total, 1, True)} "
          f"(dovnitř: {', '.join(players.loc[p, 'name'] for p in benched_best[0]) or '–'}; ven: {', '.join(players.loc[p, 'name'] for p in benched_best[1]) or '–'})")
    totals = lineup_totals(values, positions, roster, [w for w in weeks_all if w <= 16])
    print('  Hodnota nejlepší sestavy po týdnech (propady = bye / chybějící krytí):')
    print('   ' + '  '.join(f'T{w}:{totals[w]:.0f}' for w in sorted(totals)))
    avg = np.mean(list(totals.values()))
    holes = [w for w in sorted(totals) if totals[w] < avg - 8]
    for w in holes:
        out = [players.loc[pid, 'name'] for pid in roster if values.loc[pid, w] == 0 and not players.loc[pid, 'unavailable'] and w in values.columns]
        print(f'   ! týden {w}: sestava {totals[w]:.0f} b. (průměr {avg:.0f}) — mimo: {", ".join(out) if out else "–"}')
    print('  Pozice na soupisce:', ', '.join(f"{pos} {int((mine['pos'] == pos).sum())}" for pos in ('QB', 'RB', 'WR', 'TE', 'K', 'D/ST')))

    # ---- C. moves
    print('\n[C] NAŠE POHYBY A CO PŘINESLY')
    tx = dedupe_transactions(history, ours)
    tx['day'] = tx['date'].str[:10]
    rows, net_total = [], 0.0
    for day, group in tx.groupby('day'):
        week = effective_week(group['date'].iloc[0], game_results)
        # the log shows chains (a player added, dropped and added again within minutes): keep the NET change of the day
        balance = {}
        for r in group.itertuples():
            balance.setdefault((str(r.player_id), r.player_name), 0)
            balance[(str(r.player_id), r.player_name)] += 1 if 'ADDED' in r.action else -1
        kinds = {(str(r.player_id)): r.action.replace(' ADDED', '').replace('FA', 'FA').strip() for r in group.itertuples() if 'ADDED' in r.action}

        def pts_since(pid):
            return float(actual.loc[(actual['player_id'] == pid) & (actual['week'] >= week), 'pts_total'].sum())

        def started(pid):
            hit = starters[(starters['team'] == ours) & (starters['player_id'].astype(str) == pid) & (starters['week'] >= week) & starters['is_starter']]
            return len(hit), float(hit['actual_points'].sum())

        added = [(pid, name) for (pid, name), n in balance.items() if n > 0]
        dropped = [(pid, name) for (pid, name), n in balance.items() if n < 0]
        played = week <= last_played
        sum_added = sum(pts_since(pid) for pid, _ in added)
        sum_dropped = sum(pts_since(pid) for pid, _ in dropped)
        for pid, name in added:
            n_start, start_pts = started(pid)
            rows.append([day, f'od T{week}', f'+ {name}', kinds.get(pid, ''), fmt(pts_since(pid)) if played else '–', f'{n_start}x / {fmt(start_pts)}' if played else 'ještě nehráno'])
        for pid, name in dropped:
            rows.append([day, f'od T{week}', f'− {name}', 'pustili', fmt(pts_since(pid)) if played else '–', '–'])
        if played and added and dropped:
            net = sum_added - sum_dropped
            net_total += net
            rows.append(['', '', '   čistý efekt dne (přidaní − pustění, jejich body)', '', fmt(net, 1, True), ''])
    print_table(rows, ['datum', 'platí', 'hráč', 'typ', 'body od pohybu', 've sestavě (kolikrát / body)'], ['<', '<', '<', '<', '>', '>'])
    print('  (body = naše ligové body hráče od prvního kola, kdy mohl skórovat; u přidaných navíc kolikrát a s kolika body nastoupil v naší sestavě; '
          'čistý efekt je jen hrubý rozdíl produkce, ne rozdíl sestavy)')

    # ---- D. free agents
    print('\n[D] VOLNÍ HRÁČI')
    free = [pid for pid in players.index if players.loc[pid, 'owner'] is None and values.loc[pid, reg].sum() > 0 and not players.loc[pid, 'unavailable']]
    droppable = [pid for pid in roster if not players.loc[pid, 'unavailable']]
    base_reg, base_w5, base_po = roster_value(values, positions, roster, reg), roster_value(values, positions, roster, [first_week]), roster_value(values, positions, roster, playoff)
    # pre-filter: top per position by season expectation + anyone with a signal, to keep the loop small
    pre = []
    for pos, group in players.loc[free].groupby('pos'):
        pre += list(values.loc[group.index, reg].sum(axis=1).sort_values(ascending=False).head(14).index)
    pre += [pid for pid in free if players.loc[pid, 'trend'] == 'rising' or (players.loc[pid, 'adj_ppg'] - players.loc[pid, 'ppg'] >= 1.5 and players.loc[pid, 'games'] >= 2)]
    results = []
    for pid in dict.fromkeys(pre):
        swap = best_swap(values, positions, roster, pid, reg, droppable)
        if swap['drop'] is None:
            continue
        kept = [p for p in roster + [pid] if p != swap['drop']]
        weeks_better = gain_weeks(values, positions, roster, kept, reg)
        plain_w5 = best_lineup(values.loc[kept, first_week], positions)[0] - best_lineup(values.loc[roster, first_week], positions)[0]
        plain_reg = sum(best_lineup(values.loc[kept, w], positions)[0] - best_lineup(values.loc[roster, w], positions)[0] for w in reg)
        results.append({
            'plain_w5': plain_w5, 'plain_reg': plain_reg,
            'pid': pid, 'name': players.loc[pid, 'name'], 'pos': players.loc[pid, 'pos'], 'team': players.loc[pid, 'team'],
            'drop': players.loc[swap['drop'], 'name'], 'swap_gain': swap['swap_gain'], 'add_gain': swap['add_gain'],
            'when': ('hned' if first_week in weeks_better else 'později') + (' · T' + ','.join(str(w) for w in weeks_better[:6]) if weeks_better else ' · jen krytí/lavička'),
            'w5_gain': roster_value(values, positions, kept, [first_week]) - base_w5,
            'po_gain': roster_value(values, positions, kept, playoff) - base_po,
        })
    ranking = pd.DataFrame(results).set_index('pid')
    ranking = ranking.join(players[['espn_w5', 'espn_next3', 'xppg', 'ppg', 'adj_ppg', 'trend', 'games', 'snap_pct_last2', 'd_opp_share_pp', 'd_snap_pp', 'espn_next3', 'injury']].rename(columns={'espn_next3': 'espn3'}), how='left', rsuffix='_p')
    ranking = ranking.loc[:, ~ranking.columns.duplicated()]
    status = rosters  # noqa: F841 (waiver status comes from the pool)
    pool_status = inputs['projections'].assign(player_id=lambda f: f['player_id'].astype(str)).set_index('player_id')['espn_status'] if inputs['projections'] is not None else pd.Series(dtype=str)
    ranking['status'] = [pool_status.get(pid, 'FREEAGENT') for pid in ranking.index]
    ranking['soft'] = [(upcoming_schedule_factor(factors, opponents, players.loc[pid, 'team'], players.loc[pid, 'pos'], last_played) - 1) * 100 if players.loc[pid, 'kind'] == 'offense' else np.nan for pid in ranking.index]

    def row_of(pid, r):
        return [r['name'], r['pos'], r['team'], r['status'].replace('FREEAGENT', 'FA').replace('WAIVERS', 'waiver'), fmt(r['espn_w5']), fmt(r['xppg']), fmt(r['ppg']), fmt(r['adj_ppg']),
                r['trend'] if isinstance(r['trend'], str) else '–', f"{r['soft']:+.0f}%" if not pd.isna(r['soft']) else '–', f"za {r['drop']}",
                fmt(r['w5_gain'], 1, True), fmt(r['swap_gain'], 1, True), fmt(r['po_gain'], 1, True), r['when']]
    headers = ['hráč', 'poz', 'tým', 'stav', 'ESPN t5', 'xPPG', 'ppg', 'adj ppg', 'role', 'rozpis 4', 'vyhodit', f'Δ T{first_week}', 'Δ z.č.', 'Δ PO', 'zisk kdy']
    aligns = ['<', '<', '<', '<', '>', '>', '>', '>', '<', '>', '<', '>', '>', '>', '<']
    ranking['adj_gap'] = ranking['adj_ppg'] - ranking['ppg']
    now = ranking[ranking['plain_w5'] >= 0.5].sort_values('plain_w5', ascending=False)
    cover = ranking.drop(index=now.index)
    cover = cover[(cover['swap_gain'] >= 4.0)].sort_values('swap_gain', ascending=False)
    cover = pd.concat([group.head(2) for _, group in cover.groupby('pos')]).sort_values('swap_gain', ascending=False)
    print(f'\n  D1. KOUPIT / CLAIMNOUT HNED — zlepšují sestavu {first_week}. kola (plná sestava bez absencí +≥0,5 b.)')
    if len(now):
        print_table([row_of(pid, r) for pid, r in now.head(args.top).iterrows()], headers, aligns)
    else:
        print('  žádný volný hráč nezlepší sestavu příštího kola')
    print(f'\n  D2. NAPLÁNOVAT — krytí bye týdnů a pojištění (zisk plyne hlavně z pozdějších týdnů; nakoupit až před daným bye / podle zranění)')
    print_table([row_of(pid, r) for pid, r in cover.head(args.top).iterrows()], headers, aligns)
    taken = set(now.index) | set(cover.index)
    watch = ranking.drop(index=list(taken & set(ranking.index)), errors='ignore')
    watch = watch[watch['pos'].isin(['RB', 'WR', 'TE']) & (watch['xppg'] >= 6.5) & (watch['games'] >= 2)].copy()
    watch['score'] = watch['xppg'] + 1.5 * (watch['trend'] == 'rising') + 4 * watch['adj_gap'].clip(lower=0) + 0.05 * watch['soft'].fillna(0)
    watch['why'] = ['; '.join(filter(None, [
        'roste role (podíl příl. ' + fmt(r['d_opp_share_pp'], 0, True) + ' p.b., snapy ' + fmt(r['d_snap_pp'], 0, True) + ' p.b.)' if r['trend'] == 'rising' else '',
        'hrál proti tvrdým obranám (adj +' + fmt(r['adj_gap']) + ')' if r['adj_gap'] >= 0.4 else '',
        'měkký rozpis (+' + fmt(r['soft'], 0) + '%)' if not pd.isna(r['soft']) and r['soft'] >= 8 else '',
        'ESPN t5 nad xPPG' if not pd.isna(r['espn_w5']) and r['espn_w5'] >= r['xppg'] + 1.5 else ''])) for _, r in watch.iterrows()]
    watch = watch[watch['why'] != ''].sort_values('score', ascending=False)
    print('\n  D3. NA HRANĚ — SLEDOVAT (RB/WR/TE s xPPG ≥ 6,5; mají signál růstu role, těžkého dosavadního rozpisu nebo měkkého rozpisu)')
    print_table([row_of(pid, r) + [r['why']] for pid, r in watch.head(args.top + 2).iterrows()], headers + ['proč'], aligns + ['<'])
    lowest = mine[~mine['unavailable']].join(worth[['value_to_us']]).sort_values('value_to_us').head(3)
    print('\n  Nejméně hodnotní aktivní hráči na naší soupisce (kandidáti na vyhození):', ', '.join(f"{r['name']} ({fmt(r['value_to_us'])})" for _, r in lowest.iterrows()))
    print('  Poznámky: waiver claim se zpracovává podle pořadí (naše pořadí 10/10 – poslední), proto u waiver hráčů počítej s tím, že ho můžeš nezískat; '
          'volní hráči jdou hned, pokud není zamčený jejich zápas. Δ = změna očekávané hodnoty soupisky (součet nejlepších sestav s pojištěním proti absencím) po nejlepším vyhazovu.')


if __name__ == '__main__':
    main()



"""Analytic report: free agents AND waivers, seen from OUR team (get_league_config()['our_team']).

For the target week (the current week until its first kickoff, then the next one — see
support_free_agent_model.choose_target_week; --week overrides), every available player gets:
  - projection for the target week (ESPN, scored exactly under this league's rules) and our own
    weekly CTP methodology on the same projection;
  - season projection (total and per game), our season CTP (4_scoring_calc_league_y.xlsx), last
    season's points and this season's points so far;
  - this season's week-by-week history from the files on disk (points vs last estimate), snap and
    target share from nflverse;
  - what he'd do for us: the weakest active player at his position, and the lineup gain for the
    target week and per game over the season with the best possible drop
    (support_free_agent_model.evaluate_candidate);
  - availability and decision deadline: waiver claim cut-off (ESPN's waiverProcessDate, Prague
    time) with our waiver priority, or for a free agent his own kickoff.

Live pulls (one pool request for the target week, rosters, scoring items, add/drop rules) plus
data already on disk. Notes: free_agent_notes_w_NN.csv at the repo root (columns scope
'summary' | 'player', player_id, player_name, note), merged into claude_note / the overview.

Output: free_agent_analysis_w_NN.xlsx — Přehled, Doporučení, Naše soupiska, QB, RB, WR, TE, K,
DST, Waivers, Legenda. Supersedes the older waiver_candidates.xlsx (season CTP only).

Usage:
    python run_analyze_free_agents.py
    python run_analyze_free_agents.py --week 2 --top 15
"""
from __future__ import annotations

import argparse
from pathlib import Path

import openpyxl
import pandas as pd
from espn_api.football import League

from run_build_week_actual_score import weeks_on_disk
from support_free_agent_model import (
    AVAILABLE_STATUSES, apply_transaction_status, attach_bye_weeks, attach_fit, attach_history_and_usage, attach_prior_week_usage, build_bye_calendar, build_entry_thresholds, build_free_agent_focus, build_ir_options, build_position_summary, build_prior_week_usage, build_player_outlook, build_recommendations, build_roster_rows,
    build_week_history, choose_target_week, evaluate_candidates, fmt_cz, format_prague_time, top_by_position,
)
from support_league_scoring_model import build_scoring_table
from support_report_excel import read_optional_tab, save_report_workbook, write_report_sheet
from support_role_check import build_role_check_rows, get_role_flag_legend
from support_role_check_loader import load_role_context
from support_schema import get_league_config
from support_sources import (
    fetch_espn_bye_weeks, fetch_espn_league_scoring_items, fetch_espn_transaction_rules, fetch_espn_team_rosters, fetch_espn_week_player_pool,
    get_espn_credentials, parse_espn_pro_schedule, pulled_at_timestamp,
)
from support_week_review import build_estimate_history, scoring_context_from_rules
from support_workbook_io import read_tab, workbook_path

BASE_DIR = Path(__file__).resolve().parent.parent
POSITION_SHEETS = [('QB', 'QB'), ('RB', 'RB'), ('WR', 'WR'), ('TE', 'TE'), ('K', 'K'), ('D/ST', 'DST')]
DELTA_COLUMNS = ('pct_owned_change', 'last_week_delta', 'same_pos_week_delta', 'same_pos_ros_delta', 'lineup_gain_week', 'lineup_gain_ros_per_game', 'week_gain_with_ros_drop')


def _our_season_ctp_by_id() -> dict:
    ctp = read_optional_tab(workbook_path(BASE_DIR, '4_scoring_calc_league_y'), '4_scoring_calc_league_y', 'ctp_our_league')
    return dict(zip(ctp['player_id'].astype(str), ctp['ctp'])) if len(ctp) else {}


def _history_inputs(target_week: int) -> dict:
    inputs = {}
    for week in weeks_on_disk():
        if week >= target_week:
            continue
        proj_path = BASE_DIR / f'2_proj_espn_global_w_{week:02d}.xlsx'
        inputs[week] = {
            'calc': read_optional_tab(BASE_DIR / f'4_scoring_calc_league_w_{week:02d}.xlsx', 'scoring_calc_week', 'week_actual_calc'),
            'stats': read_optional_tab(BASE_DIR / f'1_stats_espn_global_w_{week:02d}.xlsx', 'stats_espn_week', 'week_stats_current'),
            'estimates': build_estimate_history(
                read_optional_tab(proj_path, 'proj_espn_week', 'pool_proj_log'),
                read_optional_tab(proj_path, 'proj_espn_week', 'week_proj_log'),
                read_optional_tab(BASE_DIR / f'4_scoring_external_league_w_{week:02d}.xlsx', 'scoring_external_week', 'week_score_log'),
            ),
        }
    return inputs


def _latest_usage_by_id(season: int) -> dict:
    usage = read_optional_tab(BASE_DIR / f'1_stats_nflverse_global_y_{season}.xlsx', 'stats_nflverse_year', 'player_usage_weekly')
    if len(usage) == 0:
        return {}
    usage = usage.assign(_week=pd.to_numeric(usage['week'], errors='coerce')).sort_values('_week')
    usage = usage[usage['offense_pct'].notna() | usage['target_share'].notna()]
    latest = usage.drop_duplicates('player_id', keep='last')
    return {str(record['player_id']): record for record in latest.to_dict('records')}


ROLE_COLUMNS = ['declared_role', 'role_flags', 'xfp_l3', 'offense_no_td_l4', 'floor_l6', 'median_l6', 'ceiling_l6', 'kr_by_game', 'pr_by_game', 'targets_by_game']


def _role_check(our_roster: pd.DataFrame, evaluated: pd.DataFrame, week: int, season: int) -> pd.DataFrame:
    """support_role_check rows for our RB/WR/TE and every evaluated candidate (2026-11-25): the
    declared-vs-real role, xFP and TD dependence next to ESPN's projection of the target week."""
    players = pd.concat([our_roster.assign(_ours=True), evaluated.assign(_ours=False)], ignore_index=True)
    players = players.assign(player_id=players['player_id'].astype(str)).drop_duplicates('player_id')
    context = load_role_context(BASE_DIR, season)
    rows = build_role_check_rows(players[['player_id', 'player_name', 'pos', 'nfl_team']], context['history'], context['declared'],
                                 context['rates'], context['point_values'], week, dict(zip(players['player_id'], players['week_proj_pts'])))
    ours = dict(zip(players['player_id'], players['_ours']))
    rows.insert(3, 'our_player', rows['player_id'].map(ours).fillna(False))
    value = dict(zip(evaluated['player_id'].astype(str), evaluated['rank_score']))
    rows['_value'] = rows['player_id'].map(value).fillna(rows['espn_proj']).fillna(0)
    return rows.sort_values(['our_player', '_value'], ascending=False).drop(columns='_value').reset_index(drop=True)


def _with_role(df: pd.DataFrame, role_rows: pd.DataFrame) -> pd.DataFrame:
    if 'player_id' not in df.columns or len(role_rows) == 0:
        return df
    extra = role_rows[['player_id'] + ROLE_COLUMNS]
    return df.assign(player_id=df['player_id'].astype(str)).merge(extra, on='player_id', how='left')


def _load_notes(week: int) -> pd.DataFrame:
    path = BASE_DIR / f'free_agent_notes_w_{week:02d}.csv'
    if not path.exists():
        return pd.DataFrame(columns=['scope', 'player_id', 'player_name', 'note'])
    return pd.read_csv(path, dtype=str, encoding='utf-8-sig').fillna('')


def _apply_player_notes(df: pd.DataFrame, notes: pd.DataFrame) -> pd.DataFrame:
    player_notes = notes[notes['scope'] == 'player']
    by_id = {row['player_id']: row['note'] for _, row in player_notes.iterrows() if row['player_id']}
    by_name = {row['player_name']: row['note'] for _, row in player_notes.iterrows() if not row['player_id']}
    df = df.copy()
    df['claude_note'] = [by_id.get(player_id) or by_name.get(name) for player_id, name in zip(df['player_id'], df['player_name'])]
    return df


def _legend() -> pd.DataFrame:
    rows = [
        ('week_proj_pts', 'projekce ESPN na cílový týden, přepočtená přesně podle pravidel naší ligy'),
        ('week_our_ctp', 'naše týdenní metodika (jádro + fumbly + returny, bez bonusů) na stejné projekci'),
        ('season_proj_pts / _per_game', 'sezónní projekce ESPN 2026 podle pravidel ligy; na zápas = /17'),
        ('our_season_ctp', 'naše roční CTP (4_scoring_calc_league_y.xlsx)'),
        ('prev_season_pts / season_actual_pts', 'skutečné body loni / letos zatím, podle pravidel ligy'),
        ('history', 'letošní týdny: skutečné body (poslední odhad před výkopem; * = odhad zalogovaný až po výkopu)'),
        ('offense_pct / target_share', 'podíl útočných snapů / targetů v posledním týdnu, kde je nflverse má'),
        ('replaces_same_pos', 'nejslabší aktivní hráč naší soupisky na stejné pozici (podle hodnoty na zápas); delta = kandidát minus on'),
        ('lineup_gain_week', 'o kolik bodů se zlepší nejlepší možná sestava v cílovém týdnu, když kandidáta přidáme a vyhodíme best_drop_week'),
        ('lineup_gain_ros_per_game', 'totéž pro sezónní hodnotu na zápas; best_drop_ros = koho vyhodit; week_gain_with_ros_drop = dopad téhož tahu na cílový týden'),
        ('rank_score', 'řazení na pozici: projekce cílového týdne + sezónní projekce na zápas'),
        ('proj_return_share', 'podíl projekce cílového týdne tvořený kick/punt returny (liga je boduje, ale jsou nejvolatilnější)'),
        ('proj_opp_prev / proj_opp_target / proj_opp_trend', 'projektovaný objem (běhy + targety, u QB přihrávky) v minulém a v cílovém týdnu a jeho změna — ESPN snapy neprojektuje, tohle je nejbližší ukazatel toho, jak roste role; offense_pct vedle toho je SKUTEČNÝ podíl snapů z posledního odehraného týdne'),
        ('worst_roster_player / bench_upgrade', 'nejslabší hráč naší soupisky bez ohledu na pozici a o kolik je kandidát lepší — takhle se posuzuje posila na lavičku, která se do sestavy hned nedostane. Porovnává hrubou hodnotu na zápas bez ohledu na to, jestli má hráč kde nastoupit: u QB, K a D/ST se přínos projeví jen při zranění nebo bye našeho startéra, proto je u nich číslo opticky vysoké'),
        ('offense_per_game', 'sezónní hodnota na zápas BEZ returnů — kolik hráč dává z běžné útočné role; nízké číslo u vysoké projekce = návratář, který se do základu sám neposune'),
        ('decision_deadline', 'waiver: do kdy podat claim (zpracování ESPN, pražský čas); volný hráč: přidat před jeho výkopem, jinak pomůže až další týden'),
        ('pct_owned / change / started', 'vlastnictví a nasazení napříč ESPN ligami (trend = kdo „hoří“)'),
        ('fit_score / fit_reason', 'jak hráč sedí NAŠÍ soupisce: zlepšení sestavy > pozice, kterou nemáme čím obsadit > pokrytí bye týdne > lepší než náš nejslabší na pozici; list Volní hráči je podle toho seřazený'),
        ('bye_week', 'bye týden hráčova NFL týmu — v tom týdnu nedá nic'),
        ('best_drop_same_pos / lineup_gain_ros_same_pos', 'varianta tahu, kdy místo uvolní hráč ze STEJNÉ pozice — použitelné, když je pozice plná (list Pozice)'),
        ('bye_v_playoff / je_playoff', 'bye padne do play off týdnů (tady 14–18): stojí celé play off kolo, proto fit_score klesá a naopak roste za pokrytí play off díry'),
        ('Vstup do naší sestavy', 'kolik musí hráč na dané pozici dávat, aby vůbec zlepšil naši nejlepší sestavu (počítáno na sezónní hodnotě na zápas)'),
        ('list Bye týdny', 'kdo nám v kterém týdnu chybí, co zbyde na pozicích, hodnota nejlepší sestavy proti týdnu bez volna a jestli vůbec jde sestavu obsadit (unfilled_slots)'),
        ('IR sloty', 'hráč se statusem INJURY_RESERVE se nenabízí k vyhození: patří na volný IR slot, který uvolní místo na soupisce bez ztráty hráče'),
        ('roster_locked', 'hráč je v transakčním týdnu zamčený (jeho zápas už začal): náš hráč nejde pustit, volný hráč je na waiveru'),
        ('best_drop_now / lineup_gain_ros_now', 'nejlepší tah jen s hráči, které jde pustit HNED (nezamčení); best_drop_ros ukazuje ideální tah bez ohledu na zámky'),
        ('verdict', 'automatický závěr: dlouhodobé zlepšení (≥ +1 b./zápas), streamovací tip (≥ +3 b. v týdnu), okrajové zlepšení, pojistka, bez přínosu'),
        ('declared_role / role_flags (od 25. 11.)', 'role podle depth chartu proti realitě posledních 3 zápasů; flagy viz list Role_Check a níže'),
        ('xfp_l3', 'body za příležitosti (targety, běhy, returny) při ligově průměrné efektivitě, průměr posledních 3 zápasů — nezávislé na štěstí s TD'),
        ('offense_no_td_l4', 'body z útoku bez TD a bez returnů za poslední 4 zápasy na zápas — „kolik dá, když nedá TD“'),
        ('floor_l6 / median_l6 / ceiling_l6', '20. / 50. / 80. percentil bodů za posledních 6 zápasů'),
        ('kr_by_game / pr_by_game / targets_by_game', 'skutečné kick returny / punt returny / targety v posledních 3 zápasech (play-by-play), starší vlevo'),
    ] + [(code, f'{phrase} — {rule}') for code, (phrase, rule) in get_role_flag_legend().items()]
    return pd.DataFrame([{'column': column, 'rule': rule} for column, rule in rows])


def run(requested_week: int | None, top_n: int) -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return
    config = get_league_config()
    league = League(league_id=config['league_id'], year=config['season'], espn_s2=espn_s2, swid=swid)
    now_utc = pulled_at_timestamp()
    current_schedule = parse_espn_pro_schedule(league.espn_request.get_pro_schedule(), league.current_week)
    first_kickoff = min((game['kickoff_utc'] for game in current_schedule.values()), default=None)
    week = requested_week if requested_week is not None else choose_target_week(league.current_week, first_kickoff, now_utc)

    rules = fetch_espn_transaction_rules(config['league_id'], config['season'], swid, espn_s2)
    acquisition = rules['acquisition']
    transaction_period = rules['transaction_scoring_period'] or league.current_week
    playoff_weeks = tuple(rules['playoff_weeks'])
    # Projections for the target week, but statuses and locks only from the period transactions run
    # in (see fetch_espn_transaction_rules) — two pulls whenever the two differ.
    pool = fetch_espn_week_player_pool(config['league_id'], config['season'], swid, espn_s2, week)
    transaction_pool = pool if transaction_period == week else fetch_espn_week_player_pool(config['league_id'], config['season'], swid, espn_s2, transaction_period)
    rosters = fetch_espn_team_rosters(config['league_id'], config['season'], swid, espn_s2)
    scoring_table = build_scoring_table(fetch_espn_league_scoring_items(config['league_id'], config['season'], swid, espn_s2))
    scoring_context = scoring_context_from_rules(read_tab(workbook_path(BASE_DIR, '4_scoring_calc_league_y'), 'league_scoring_rules'))

    outlook = build_player_outlook(pool, scoring_table, _our_season_ctp_by_id(), scoring_context, week)
    outlook = apply_transaction_status(outlook, transaction_pool[['player_id', 'espn_status', 'waiver_process_utc', 'roster_locked', 'fantasy_team']])
    outlook = attach_history_and_usage(outlook, build_week_history(_history_inputs(week)), _latest_usage_by_id(config['season']))
    outlook = attach_bye_weeks(outlook, fetch_espn_bye_weeks(config['league_id'], config['season'], swid, espn_s2))
    prior_proj = read_optional_tab(BASE_DIR / f'2_proj_espn_global_w_{week - 1:02d}.xlsx', 'proj_espn_week', 'pool_proj_current')
    outlook = attach_prior_week_usage(outlook, build_prior_week_usage(prior_proj))

    our_slots = rosters[rosters['team'] == config['our_team']]
    our_roster = outlook.merge(our_slots[['player_id', 'roster_slot']], on='player_id', how='inner')
    waiver_rank = int(our_slots['waiver_rank'].iloc[0]) if len(our_slots) else None
    team_count = rosters['team'].nunique()

    candidates = outlook[outlook['espn_status'].isin(AVAILABLE_STATUSES)]
    # Only players ESPN projects at all — in a transaction week most of the pool sits on waivers
    # (everyone whose game has started), almost all of it with no fantasy value.
    candidates = candidates[candidates['rank_score'] > 0]
    position_summary = build_position_summary(our_roster, rules['position_limits'])
    summary_by_pos = {record['pos']: record for record in position_summary.to_dict('records')}
    evaluated = evaluate_candidates(candidates, our_roster, week, waiver_rank, team_count, now_utc, summary_by_pos)
    evaluated = attach_fit(evaluated, our_roster, week, playoff_weeks)

    role_rows = _role_check(our_roster, evaluated, week, config['season'])
    notes = _load_notes(week)
    recommendations = _with_role(_apply_player_notes(build_recommendations(evaluated), notes), role_rows)
    free_agent_focus = _with_role(_apply_player_notes(build_free_agent_focus(evaluated), notes), role_rows)
    roster_rows = _with_role(_apply_player_notes(build_roster_rows(our_roster, evaluated, playoff_weeks), notes), role_rows)
    ir_options = build_ir_options(our_roster)
    bye_calendar = build_bye_calendar(our_roster, playoff_weeks)
    entry_thresholds = build_entry_thresholds(our_roster)
    waivers = evaluated[evaluated['espn_status'] == 'WAIVERS'].sort_values('rank_score', ascending=False).copy()
    waivers['pos_rank'] = range(1, len(waivers) + 1)
    waivers = _apply_player_notes(waivers.reindex(columns=recommendations.columns), notes)

    upcoming_waivers = sorted(value for value in waivers['decision_deadline'].dropna().unique())
    best_long = recommendations[recommendations['lineup_gain_ros_per_game'] >= 1.0].head(1)
    best_week = evaluated.sort_values('lineup_gain_week', ascending=False).head(1)
    overview = [
        ('Tým', config['our_team']),
        ('Cílový týden', f'{week} (vygenerováno {format_prague_time(now_utc)})'),
        ('Pravidla akvizic', f"{acquisition.get('acquisitionType')}, waiver {acquisition.get('waiverHours')} h, zpracování {', '.join(acquisition.get('waiverProcessDays') or [])}; pořadí se resetuje: {acquisition.get('waiverOrderReset')}"),
        ('Naše pořadí na waiveru', f'{waiver_rank}/{team_count}'),
        ('Transakční týden ESPN', (
            f"{transaction_period} — stav volný/waiver i zámky platí pro tento týden. Zámek soupisky {rules['roster_lock_type']}: "
            f"jakmile hráčův zápas v transakčním týdnu začne, nejde ho pustit a volný hráč přejde na waiver do dalšího zpracování. "
            f"Odemkne se až po přechodu ESPN na další týden."
        )),
        ('Obsazení pozic', ', '.join(
            f"{record['pos']} {record['na_soupisce']}" + (f"/{int(record['limit_espn'])}" if pd.notna(record['limit_espn']) else '')
            + (' (plno)' if record['at_limit'] else '') for _, record in position_summary.iterrows()
        ) + f" — aktivních míst {int((our_roster['roster_slot'] != 'IR').sum())}/15; limit ESPN vynucuje (17. 9. odmítlo 7. WR), ale nepočítá prostý počet — hlásí WR 5 a držíme 6"),
        ('Play off', (
            f"týdny {playoff_weeks[0]}–{playoff_weeks[-1]} (postupuje {rules['playoff_team_count']} z 10 týmů), základní část končí týdnem {rules['regular_season_weeks']}"
            if playoff_weeks else 'nastavení play off se nepodařilo načíst'
        )),
        ('Bye v play off u nás', ', '.join(
            f"{row['player_name']} ({row['pos']}, týden {int(row['bye_week'])})"
            for _, row in our_roster.iterrows()
            if not pd.isna(row.get('bye_week')) and int(row['bye_week']) in set(playoff_weeks)
        ) or 'nikdo — všechny bye máme v základní části'),
        ('Vstup do naší sestavy', ', '.join(
            f"{pos} {fmt_cz(value)}" for pos, value in entry_thresholds.items() if value is not None
        ) + ' b./zápas — pod touhle hranicí je hráč jen lavička (krytí bye a zranění), ať měl jakýkoli první týden'),
        ('Volné IR sloty', (
            f"{ir_options['free_slots']} — hráče se statusem IR ({', '.join(ir_options['players'])}) lze přesunout na IR slot, "
            f"tím se uvolní místo na soupisce a nikoho není nutné pouštět"
            if ir_options['free_slots'] and ir_options['players'] else f"{ir_options['free_slots']} (nikdo se statusem IR)"
        )),
        ('Bye týdny bez sestavy', (
            '; '.join(f"{int(row['week'])} (chybí {row['unfilled_slots']})" for _, row in bye_calendar.iterrows() if not row['can_fill_lineup'])
            or 'žádný — sestavu složíme v každém týdnu'
        )),
        ('Nejtěžší bye týden', (
            f"{int(bye_calendar.sort_values('delta_vs_full').iloc[0]['week'])}: "
            f"{bye_calendar.sort_values('delta_vs_full').iloc[0]['out_count']} hráčů mimo, sestava {fmt_cz(bye_calendar.sort_values('delta_vs_full').iloc[0]['delta_vs_full'], signed=True)} b./zápas"
            if len(bye_calendar) else '–'
        )),
        ('Zamčení u nás teď', ', '.join(our_roster.loc[our_roster['roster_locked'], 'player_name']) or 'nikdo'),
        ('Lze pustit hned', ', '.join(our_roster.loc[~our_roster['roster_locked'] & (our_roster['roster_slot'] != 'IR'), 'player_name']) or 'nikoho'),
        ('Pravidla obchodů', (
            f"trade deadline {format_prague_time(rules['trade_deadline_utc'])}, schvalovací lhůta {rules['trade'].get('revisionHours')} h, "
            f"k zablokování obchodu {rules['trade'].get('vetoVotesRequired')} hlasy; obchod se zamčeným hráčem zřejmě také až po odemčení"
        )),
        ('Dostupní hráči', f"{int((candidates['espn_status'] == 'FREEAGENT').sum())} volných s projekcí, {int((candidates['espn_status'] == 'WAIVERS').sum())} na waiveru"),
        ('Termíny waiverů', '; '.join(upcoming_waivers) if upcoming_waivers else '–'),
        ('Nejlepší dlouhodobý tah', best_long.iloc[0]['verdict'] if len(best_long) else 'žádný kandidát nezlepší sezónní sestavu o ≥ 1 b./zápas'),
        ('Nejlepší volný hráč (bez waiveru)', (
            f"{free_agent_focus.iloc[0]['player_name']} ({free_agent_focus.iloc[0]['pos']}, {free_agent_focus.iloc[0]['nfl_team']}): {free_agent_focus.iloc[0]['fit_reason']}"
            if len(free_agent_focus) else 'žádný volný hráč se do týmu nehodí — vše zajímavé je na waiveru'
        )),
        ('Nejlepší tah na týden', (
            f"{best_week.iloc[0]['player_name']} ({best_week.iloc[0]['pos']}, {best_week.iloc[0]['espn_status']}): "
            f"{fmt_cz(best_week.iloc[0]['lineup_gain_week'], signed=True)} b. v sestavě týdne {week} za {best_week.iloc[0]['best_drop_week']}"
            if len(best_week) and best_week.iloc[0]['lineup_gain_week'] > 0 else 'žádný volný hráč nezlepší sestavu týdne'
        )),
    ]
    overview += [('Poznámka', note) for note in notes[notes['scope'] == 'summary']['note']]
    overview_df = pd.DataFrame([{'item': item, 'value': value} for item, value in overview])

    out_path = BASE_DIR / f'A_free_agent_analysis_w_{week:02d}.xlsx'
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    write_report_sheet(wb, 'Přehled', overview_df, freeze='A2')
    write_report_sheet(wb, 'Doporučení', recommendations, freeze='C2', delta_columns=DELTA_COLUMNS)
    write_report_sheet(wb, 'Volní hráči', free_agent_focus, freeze='C2', delta_columns=DELTA_COLUMNS)
    write_report_sheet(wb, 'Naše soupiska', roster_rows, freeze='B2', delta_columns=('last_week_delta',))
    write_report_sheet(wb, 'Role_Check', role_rows.head(80), freeze='D2')
    write_report_sheet(wb, 'Bye týdny', bye_calendar, freeze='B2', delta_columns=('delta_vs_full',))
    write_report_sheet(wb, 'Pozice', position_summary, freeze='A2')
    for pos, sheet_name in POSITION_SHEETS:
        write_report_sheet(wb, sheet_name, _apply_player_notes(top_by_position(evaluated, pos, top_n), notes), freeze='C2', delta_columns=DELTA_COLUMNS)
    write_report_sheet(wb, 'Waivers', waivers, freeze='C2', delta_columns=DELTA_COLUMNS)
    write_report_sheet(wb, 'Legenda', _legend(), freeze='A2')
    out_path = save_report_workbook(wb, out_path)
    print(f'wrote {out_path.name}: week {week}, {len(evaluated)} candidates evaluated, {len(recommendations)} lineup-improving, '
          f'{len(waivers)} on waivers, our waiver rank {waiver_rank}/{team_count}')


def main() -> None:
    parser = argparse.ArgumentParser(description='Free agent + waiver analysis for our team.')
    parser.add_argument('--week', type=int, default=None, help='target NFL week (default: current week before its first kickoff, else next week)')
    parser.add_argument('--top', type=int, default=15, help='players per position sheet (default 15)')
    args = parser.parse_args()
    run(args.week, args.top)


if __name__ == '__main__':
    main()

"""Analytic report (not ETL): the week review for every team in the league — how each player really
did (points AND the stat line behind them), what the last estimate before kickoff was (ESPN's
league-scored projection and our own weekly CTP methodology), and a short note on why.

Built entirely from data already on disk (run run_refresh_all.py first, or at least
run_fetch_week_stats.py, run_build_week_actual_score.py, run_fetch_week_lineups.py and
run_fetch_week_proj.py; run_fetch_hard_stats.py --season <season> adds snap shares):
  - 5_roster_espn_league_y.xlsx: starters_by_week (who started) + matchup_schedule (results)
  - 1_stats_espn_global_w_NN.xlsx: real stat lines;  4_scoring_calc_league_w_NN.xlsx/week_actual_calc:
    our exact score of them (reconciled with ESPN)
  - 2_proj_espn_global_w_NN.xlsx (pool_proj_log, week_proj_log) + 4_scoring_external_league_w_NN.xlsx
    (week_score_log): the estimate history — see support_week_review.py for how "last estimate
    before kickoff" is chosen
  - 4_scoring_calc_league_y.xlsx/league_scoring_rules: point values for our own CTP methodology
  - 1_stats_nflverse_global_y_<season>.xlsx/player_usage_weekly: snap share / target share (optional)
  - week_review_notes_w_NN.csv (optional, repo root): hand-written notes — columns scope
    ('team' | 'player'), team, player_id, player_name, note — merged into the claude_note columns.

  - claude_recommendations_w_NN.csv (optional, repo root, since 2026-11-25): Claude's lineup advice
    for the week (player_name, recommendation START/BENCH, reason, post_mortem) — reviewed against
    the actual and the best possible lineup (sheets Doporučení_kontrola / Doporučení_souhrn).

Output: A_week_review_w_NN.xlsx at the repo root — Teams (now with the week's standings points),
Tabulka (real standings: H2H win + top-5 score point per week), Top5_hranice, Doporučení_kontrola,
Doporučení_souhrn, Players, Estimate_History, Free_Agents, Legend. Always overwritten (a snapshot
report, not a log); safe to re-run as games finish.

Usage:
    python run_analyze_week_review.py              # the latest week with actual stats on disk
    python run_analyze_week_review.py --week 1
"""
from __future__ import annotations

import argparse
from pathlib import Path

import openpyxl
import pandas as pd

from run_build_week_actual_score import weeks_on_disk
from support_league_table import standings_table, top_n_cutoff_history, weekly_team_results
from support_recommendation_review import build_recommendation_review
from support_report_excel import read_optional_tab, save_report_workbook, week_rows, write_report_sheet
from support_role_check import build_role_check_rows, get_role_flag_legend
from support_role_check_loader import load_role_context
from support_schema import get_league_config
from support_sources import pulled_at_timestamp
from support_week_review import (
    build_estimate_history, build_estimate_history_rows, build_free_agent_rows, build_player_rows, build_team_rows,
    get_flag_legend, scoring_context_from_rules,
)
from support_workbook_io import ensure_tabs_exist, read_tab, workbook_path

BASE_DIR = Path(__file__).resolve().parent.parent


def _latest_injury_status_by_id() -> dict:
    injuries = read_optional_tab(workbook_path(BASE_DIR, '3_news_espn_global_y'), '3_news_espn_global_y', 'injury_log')
    if len(injuries) == 0:
        return {}
    latest = injuries.dropna(subset=['player_id', 'status']).sort_values('report_date').drop_duplicates('player_id', keep='last')
    return dict(zip(latest['player_id'].astype(str), latest['status']))


def _load_notes(week: int) -> pd.DataFrame:
    path = BASE_DIR / f'week_review_notes_w_{week:02d}.csv'
    if not path.exists():
        return pd.DataFrame(columns=['scope', 'team', 'player_id', 'player_name', 'note'])
    return pd.read_csv(path, dtype=str, encoding='utf-8-sig').fillna('')


def _load_recommendations(week: int) -> pd.DataFrame:
    """claude_recommendations_w_NN.csv (repo root) — see support_recommendation_review.py."""
    path = BASE_DIR / f'claude_recommendations_w_{week:02d}.csv'
    if not path.exists():
        return pd.DataFrame(columns=['player_name', 'recommendation', 'reason', 'post_mortem'])
    try:
        return pd.read_csv(path, dtype=str, encoding='utf-8-sig').fillna('')
    except pd.errors.ParserError as error:
        # Typical cause (2026-12-01): an unquoted Czech decimal comma ("ESPN 8,2") in the reason column.
        print(f'{path.name} is not valid CSV ({error}) — quote text containing commas; recommendation review skipped')
        return pd.DataFrame(columns=['player_name', 'recommendation', 'reason', 'post_mortem'])


def _apply_notes(players: pd.DataFrame, teams: pd.DataFrame, notes: pd.DataFrame) -> None:
    """Player notes match by player_id when the CSV has one, otherwise by (team, player_name) —
    so notes can be written straight off the report without looking ids up."""
    player_notes = notes[notes['scope'] == 'player']
    by_id = {row['player_id']: row['note'] for _, row in player_notes.iterrows() if row['player_id']}
    by_name = {(row['team'], row['player_name']): row['note'] for _, row in player_notes.iterrows() if not row['player_id']}
    players['claude_note'] = [
        by_id.get(player_id) or by_name.get((team, name))
        for player_id, team, name in zip(players['player_id'], players['team'], players['player_name'])
    ]
    team_notes = notes[notes['scope'] == 'team']
    teams['claude_note'] = teams['team'].map(dict(zip(team_notes['team'], team_notes['note'])))


def run(requested_week: int | None) -> None:
    weeks = weeks_on_disk()
    week = requested_week if requested_week is not None else (max(weeks) if weeks else None)
    if week is None:
        print('no 1_stats_espn_global_w_*.xlsx on disk — run run_fetch_week_stats.py first')
        return

    roster_path = workbook_path(BASE_DIR, '5_roster_espn_league_y')
    ensure_tabs_exist(roster_path, '5_roster_espn_league_y')
    roster_week = week_rows(read_tab(roster_path, 'starters_by_week'), week)
    if len(roster_week) == 0:
        print(f'no starters_by_week rows for week {week} — run run_fetch_week_lineups.py --week {week} first')
        return
    matchups_week = week_rows(read_tab(roster_path, 'matchup_schedule'), week)

    stats_path = BASE_DIR / f'1_stats_espn_global_w_{week:02d}.xlsx'
    calc_path = BASE_DIR / f'4_scoring_calc_league_w_{week:02d}.xlsx'
    proj_path = BASE_DIR / f'2_proj_espn_global_w_{week:02d}.xlsx'
    external_path = BASE_DIR / f'4_scoring_external_league_w_{week:02d}.xlsx'
    week_stats = read_optional_tab(stats_path, 'stats_espn_week', 'week_stats_current')
    week_actual_calc = read_optional_tab(calc_path, 'scoring_calc_week', 'week_actual_calc')
    if len(week_actual_calc) == 0:
        print(f'{calc_path.name}/week_actual_calc is empty — run run_build_week_actual_score.py --week {week} first')
        return
    pool_proj_current = read_optional_tab(proj_path, 'proj_espn_week', 'pool_proj_current')
    estimate_history = build_estimate_history(
        read_optional_tab(proj_path, 'proj_espn_week', 'pool_proj_log'),
        read_optional_tab(proj_path, 'proj_espn_week', 'week_proj_log'),
        read_optional_tab(external_path, 'scoring_external_week', 'week_score_log'),
    )
    season = get_league_config()['season']
    usage_week = week_rows(read_optional_tab(BASE_DIR / f'1_stats_nflverse_global_y_{season}.xlsx', 'stats_nflverse_year', 'player_usage_weekly'), week)
    scoring_context = scoring_context_from_rules(read_tab(workbook_path(BASE_DIR, '4_scoring_calc_league_y'), 'league_scoring_rules'))

    now_utc = pulled_at_timestamp()
    players = build_player_rows(
        roster_week, week_stats, week_actual_calc, pool_proj_current, estimate_history, usage_week, scoring_context, now_utc,
        injury_status_by_id=_latest_injury_status_by_id(),
    )
    teams = build_team_rows(players, matchups_week)
    teams['claude_note'] = None
    _apply_notes(players, teams, _load_notes(week))
    history_rows = build_estimate_history_rows(players, estimate_history)
    free_agents = build_free_agent_rows(week_actual_calc, week_stats, estimate_history, set(players['player_id']))
    legend = pd.DataFrame(
        [{'flag': code, 'phrase': phrase, 'rule': rule} for code, (phrase, rule) in get_flag_legend().items()]
        + [
            {'flag': 'exp_espn_pts', 'phrase': 'odhad ESPN', 'rule': "poslední ESPN projekce bodů PODLE PRAVIDEL NAŠÍ LIGY zalogovaná před výkopem hráčova zápasu (viz estimate_timing/estimate_source)"},
            {'flag': 'exp_our_ctp', 'phrase': 'naše CTP', 'rule': 'naše týdenní metodika (jádro + fumbly + returny, bez bonusů) aplikovaná na tentýž odhad statistik; K a D/ST potřebují úplný rozpad projekce, který má jen pool log — pokud vybraný odhad pochází z lineup logu, bere se nejstarší pool odhad'},
            {'flag': 'actual_pts', 'phrase': 'skutečné body', 'rule': 'naše přesné skórování skutečných statistik podle pravidel ligy (ověřeno proti ESPN, calc_quality)'},
            {'flag': 'pts_left_on_bench', 'phrase': 'body na lavičce', 'rule': 'nejlepší možná sestava ze soupisky (bez IR) minus skutečně nasazená sestava'},
            {'flag': 'week_w / h2h_w / top_n_w', 'phrase': 'body do tabulky', 'rule': 'každý týden 1 bod za výhru v zápase + 1 bod za skóre v top 5 ligy (list Tabulka = skutečné pořadí ESPN)'},
            {'flag': 'margin_to_cutoff', 'phrase': 'odstup od top 5', 'rule': 'skóre týmu minus 5. nejlepší skóre týdne (záporné = bod za top 5 nezískán)'},
            {'flag': 'Doporučení_kontrola', 'phrase': 'kontrola doporučení', 'rule': 'claude_recommendations_w_NN.csv proti skutečné a nejlepší sestavě; pre_week_flags = signály role z dat PŘED týdnem, probable_cause = pravděpodobná příčina chyby'},
        ]
        + [{'flag': code, 'phrase': phrase, 'rule': rule} for code, (phrase, rule) in get_role_flag_legend().items()]
    )

    config = get_league_config()
    weekly = weekly_team_results(read_tab(roster_path, 'matchup_schedule'))
    weekly = weekly[weekly['week'] <= week]
    standings = standings_table(weekly)
    cutoffs = top_n_cutoff_history(weekly, config['our_team'])
    week_points = weekly[weekly['week'] == week].reindex(columns=['team', 'score_rank', 'h2h_w', 'top_n_w', 'week_w', 'margin_to_cutoff'])
    teams = teams.merge(week_points, on='team', how='left')

    ours = players[players['team'] == config['our_team']]
    role_context = load_role_context(BASE_DIR, season)
    pre_week = build_role_check_rows(ours[['player_id', 'player_name', 'pos', 'nfl_team']], role_context['history'], role_context['declared'],
                                     role_context['rates'], role_context['point_values'], week)
    pre_flags = dict(zip(pre_week['player_id'].astype(str), pre_week['role_flags']))
    rec_rows, rec_summary = build_recommendation_review(ours, _load_recommendations(week), pre_flags)
    rec_overview = pd.DataFrame([
        {'item': 'Doporučená sestava (skutečné body)', 'value': rec_summary.get('recommended_pts')},
        {'item': 'Skutečně nasazená sestava', 'value': rec_summary.get('actual_pts')},
        {'item': 'Nejlepší možná sestava', 'value': rec_summary.get('optimal_pts')},
        {'item': 'Ztráta doporučení proti optimu', 'value': rec_summary.get('recommendation_loss')},
        {'item': 'Počet chyb doporučení', 'value': rec_summary.get('errors')},
        {'item': 'Hranice top 5 tento týden', 'value': cutoffs[cutoffs['week'] == week]['top_n_cutoff'].iloc[0] if len(cutoffs[cutoffs['week'] == week]) else None},
        {'item': 'Náš odstup od hranice top 5', 'value': cutoffs[cutoffs['week'] == week]['our_margin'].iloc[0] if len(cutoffs[cutoffs['week'] == week]) else None},
    ]) if len(rec_rows) else pd.DataFrame(columns=['item', 'value'])
    if len(rec_rows) and rec_summary.get('recommended_pts') is None:
        print(f'no claude_recommendations_w_{week:02d}.csv (or no START rows) — recommendation review shows the roster only')

    out_path = BASE_DIR / f'A_week_review_w_{week:02d}.xlsx'
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    write_report_sheet(wb, 'Teams', teams, freeze='B2', delta_columns=('delta_vs_espn_exp', 'pts_left_on_bench', 'margin_to_cutoff'))
    write_report_sheet(wb, 'Tabulka', standings, freeze='C2')
    write_report_sheet(wb, 'Top5_hranice', cutoffs, freeze='B2', delta_columns=('our_margin',))
    write_report_sheet(wb, 'Doporučení_kontrola', rec_rows, freeze='C2')
    write_report_sheet(wb, 'Doporučení_souhrn', rec_overview, freeze='A2')
    write_report_sheet(wb, 'Players', players, freeze='H2', delta_columns=('delta_vs_espn_exp', 'delta_vs_our_ctp'))
    write_report_sheet(wb, 'Estimate_History', history_rows, freeze='C2', delta_columns=('change_vs_previous',))
    write_report_sheet(wb, 'Free_Agents', free_agents, freeze='B2', delta_columns=('delta_vs_espn_exp',))
    write_report_sheet(wb, 'Legend', legend, freeze='A2')
    out_path = save_report_workbook(wb, out_path)

    timing_counts = players['estimate_timing'].value_counts().to_dict()
    pending = int(players['game_state'].isin(['not_started', 'in_progress']).sum())
    print(f'wrote {out_path.name}: {len(teams)} teams, {len(players)} roster spots (estimate timing {timing_counts}, {pending} still to play), '
          f'{len(history_rows)} estimate rows, {len(free_agents)} free agents')


def main() -> None:
    parser = argparse.ArgumentParser(description='Week review per league team: actual vs last estimate, flags, notes.')
    parser.add_argument('--week', type=int, default=None, help='NFL week (default: latest week with actual stats on disk)')
    args = parser.parse_args()
    run(args.week)


if __name__ == '__main__':
    main()

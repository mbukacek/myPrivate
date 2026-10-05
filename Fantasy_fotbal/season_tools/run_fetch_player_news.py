"""Entry point — narrative fantasy blurbs (News / Spin / ESPN Fantasy Projection) scraped from
each player's ESPN player-card page, into 3_news_espn_global_w_<week>.xlsx.

Confirmed live 2026-09-29: this content is server-rendered HTML (plain `requests` gets it, no
browser/JS needed) — see support_sources.fetch_espn_player_card_news's own docstring. It was
explored as an alternative/supplementary data source for the week_factors decomposition in
A_scoring_prediction_w_<week>.xlsx (injury nuance, role commentary, matchup narrative that pure
stats don't capture) — nothing consumes it automatically yet, this just gets the data on disk.

Deliberately scoped to our own roster by default (~16 players, one HTTP request each) rather than
the whole ~430-player pool every other weekly source in this project covers in a single bulk API
call — hundreds of individual page requests against espn.com every week is a materially different
cost/politeness profile, so widening scope is opt-in (--all), not the default. NOT part of
run_refresh_all.py for the same reason — run this by hand.

A small delay between requests (REQUEST_DELAY_SECONDS) is deliberate, not a performance bug.

Usage:
    python run_fetch_player_news.py                        # our own current roster, current week
    python run_fetch_player_news.py --week 4
    python run_fetch_player_news.py --player-id 4360310 --player-id 3918298
    python run_fetch_player_news.py --all                  # whole pool_proj_current population — slow!
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import pandas as pd
from espn_api.football import League

from support_report_excel import read_optional_tab
from support_schema import get_league_config
from support_sources import fetch_espn_player_card_news, get_espn_credentials, pulled_at_timestamp
from support_transform import transform_espn_player_card_news_to_current
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import write_current_and_changelog

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = 'news_espn_week'
FILE_PREFIX = '3_news_espn_global_w'
SOURCE_NAME = 'ESPN player card (server-rendered HTML, FantasyNews block)'
REQUEST_DELAY_SECONDS = 0.75


def _our_roster(league_config: dict, swid: str, espn_s2: str) -> list:
    league = League(league_id=league_config['league_id'], year=league_config['season'], espn_s2=espn_s2, swid=swid)
    team = next((t for t in league.teams if t.team_name == league_config['our_team']), None)
    return [(str(player.playerId), player.name) for player in team.roster] if team else []


def _whole_pool(week: int) -> list:
    proj_path = BASE_DIR / f'2_proj_espn_global_w_{week:02d}.xlsx'
    pool = read_optional_tab(proj_path, 'proj_espn_week', 'pool_proj_current')
    if len(pool) == 0:
        print(f'{proj_path.name} has no pool_proj_current — run run_fetch_week_proj.py --week {week} first')
        return []
    return list(zip(pool['player_id'].astype(str), pool['player_name']))


def run(week: int, players: list) -> None:
    print(f'fetching player-card news for {len(players)} player(s), week {week} (~{len(players) * REQUEST_DELAY_SECONDS:.0f}s minimum)...')
    frames = []
    for player_id, player_name in players:
        try:
            raw = fetch_espn_player_card_news(player_id, player_name)
        except Exception as exc:  # a single dead/renamed player id shouldn't abort the whole batch
            print(f'  [warning] {player_name} ({player_id}): {exc}')
            continue
        if len(raw):
            frames.append(raw)
        time.sleep(REQUEST_DELAY_SECONDS)

    if not frames:
        print('no player-card blurbs fetched — nothing to load')
        return
    combined = pd.concat(frames, ignore_index=True)

    pulled_at = pulled_at_timestamp()
    rows = transform_espn_player_card_news_to_current(combined, week, SOURCE_NAME, pulled_at)
    findings = validate_dataframe(rows, WORKBOOK, 'player_news_current')
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    if has_blocking_errors(findings):
        print('blocking errors found — aborting write')
        return

    path = BASE_DIR / f'{FILE_PREFIX}_{week:02d}.xlsx'
    written, logged = write_current_and_changelog(
        path, WORKBOOK, 'player_news_current', 'player_news_log', rows,
        key_cols=['player_id', 'category'], compare_cols=['text'],
    )
    print(f'wrote {written} blurb(s) to {path.name}/player_news_current, logged {logged} changed blurb(s)')


def main() -> None:
    parser = argparse.ArgumentParser(description='ESPN player-card fantasy blurbs (News/Spin/Projection) for one NFL week.')
    parser.add_argument('--week', type=int, default=None, help='NFL week (default: ESPN current week)')
    parser.add_argument('--player-id', action='append', default=None, help='fetch just this player id (repeatable, skips roster/--all lookup)')
    parser.add_argument('--all', action='store_true', help='fetch the WHOLE pool_proj_current population instead of our own roster (slow — hundreds of requests)')
    args = parser.parse_args()

    league_config = get_league_config()
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    league = League(league_id=league_config['league_id'], year=league_config['season'], espn_s2=espn_s2, swid=swid)
    week = args.week if args.week is not None else league.current_week

    if args.player_id:
        players = [(player_id, player_id) for player_id in args.player_id]
    elif args.all:
        players = _whole_pool(week)
    else:
        players = _our_roster(league_config, swid, espn_s2)

    if not players:
        print('no players to fetch — nothing to do')
        return
    run(week, players)


if __name__ == '__main__':
    main()

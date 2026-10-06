"""Analytic report (not ETL): the Summary row of A_player_card for MANY players in one workbook — one row per player,
identical to the Summary sheet of the single-player card (support_player_card_summary), sorted by position and then by
the average fantasy points of the last 3 games. Same inputs and rules as the card (support_player_card_loader).

Scopes (the one positional parameter):
    all      every QB/RB/WR/TE with nflverse stats this season
    my_team  the players on our fantasy team (league_config our_team) per the league rosters (5_roster_espn_league_y)
    free     everybody on no fantasy team — free agents and waivers (the owner column says Free Agent / Waivers when
             the ESPN pool lists him, 'Free (no ESPN projection)' when it does not, e.g. on a bye)

Output: A_players_summary_<scope>_w_<NN>.xlsx at the repo root (NN = last played NFL week; sheets Summary + Legend).
An existing file is never overwritten — pass --overwrite on purpose.

Usage:
    python run_analyze_players_summary.py all
    python run_analyze_players_summary.py my_team
    python run_analyze_players_summary.py free
"""
from __future__ import annotations

import argparse
from pathlib import Path

import openpyxl
import pandas as pd

from run_analyze_player_card import write_legend_sheet
from support_player_card_loader import build_player_card, load_card_inputs, select_players
from support_player_card_summary import get_summary_columns, get_summary_styles
from support_report_excel import save_report_workbook, write_card_sheet
from support_schema import get_league_config

BASE_DIR = Path(__file__).resolve().parent.parent


def get_output_path(scope: str, last_played: int) -> Path:
    return BASE_DIR / f'A_players_summary_{scope}_w_{last_played:02d}.xlsx'


def sort_summary(summary: pd.DataFrame) -> pd.DataFrame:
    order = {'QB': 0, 'RB': 1, 'WR': 2, 'TE': 3}
    ranked = summary.assign(_position=summary['fantasy_position'].map(order).fillna(9))
    ranked = ranked.sort_values(['_position', 'fantasy_pts_avg_last3'], ascending=[True, False], na_position='last')
    return ranked.drop(columns='_position').reset_index(drop=True)


def run(scope: str, season: int, overwrite: bool) -> None:
    inputs = load_card_inputs(BASE_DIR, season)
    out_path = get_output_path(scope, inputs['last_played'])
    if out_path.exists() and not overwrite:
        print(f'{out_path.name} already exists — pass --overwrite to replace it. Nothing written.')
        return

    players = select_players(inputs['player_weekly'], inputs['projections'], scope, get_league_config()['our_team'], inputs['rosters'])
    if len(players) == 0:
        print(f'scope "{scope}": no players found — nothing written')
        return
    print(f'scope "{scope}": {len(players)} player(s)')
    rows = []
    for index, (player_id, player_name) in enumerate(players, start=1):
        rows.append(build_player_card(inputs, player_id, player_name, with_comments=False, warn=False)['summary'].iloc[0].to_dict())
        if index % 50 == 0:
            print(f'  {index}/{len(players)}')
    summary = sort_summary(pd.DataFrame(rows, columns=get_summary_columns()))

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    write_card_sheet(wb, 'Summary', summary, get_summary_styles())
    write_legend_sheet(wb)
    out_path = save_report_workbook(wb, out_path)
    print(f'wrote {out_path.name}: {len(summary)} player(s), season {season}')


def main() -> None:
    parser = argparse.ArgumentParser(description='Summary rows of the player card for many players in one workbook.')
    parser.add_argument('scope', choices=['all', 'my_team', 'free'], help='all players / our fantasy team / free agents + waivers')
    parser.add_argument('--season', type=int, default=2026)
    parser.add_argument('--overwrite', action='store_true', help='replace an existing file of the same scope and week')
    args = parser.parse_args()
    run(args.scope, args.season, args.overwrite)


if __name__ == '__main__':
    main()

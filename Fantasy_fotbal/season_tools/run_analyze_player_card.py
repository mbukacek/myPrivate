"""Analytic report (not ETL): per-player analytic card, built iteratively — each version is its own file.

Sheets: Summary (one row: identity, team levels, last-3-games form, returns, fantasy points), Rushing, Receiving (one
row per NFL week, newest on top, every week on its own; the upcoming week is ESPN's projection) and Legend. Inputs
are read by support_player_card_loader.load_card_inputs; the column definitions and known data limits are in
support_player_card*.py. Layout/format: support_report_excel.write_card_sheet. For many players at once (Summary
rows only) see run_analyze_players_summary.py.

Output: A_player_card_<version>_<Player_Name>.xlsx at the repo root. An existing file is never overwritten —
bump --version, or pass --overwrite on purpose.

Usage:
    python run_analyze_player_card.py --player "Aaron Jones" --version 12
    python run_analyze_player_card.py --player "Puka Nacua" --version 12
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import openpyxl
import pandas as pd
from openpyxl.styles import Alignment

from support_player_card import find_player_ids, get_legend_rows, get_receiving_styles, get_rushing_styles
from support_player_card_loader import build_player_card, load_card_inputs
from support_player_card_summary import get_summary_legend_rows, get_summary_styles
from support_report_excel import save_report_workbook, write_card_sheet, write_report_sheet

BASE_DIR = Path(__file__).resolve().parent.parent


def get_output_path(version: str, player_name: str) -> Path:
    slug = re.sub(r'[^A-Za-z0-9]+', '_', player_name).strip('_')
    return BASE_DIR / f'A_player_card_{version}_{slug}.xlsx'


def write_legend_sheet(wb: openpyxl.Workbook) -> None:
    legend_rows = pd.concat([get_legend_rows(), pd.DataFrame(get_summary_legend_rows(), columns=['column', 'meaning'])], ignore_index=True)
    write_report_sheet(wb, 'Legend', legend_rows, freeze='A2')
    legend = wb['Legend']
    legend.column_dimensions['A'].width = 70
    legend.column_dimensions['B'].width = 120
    for cell in legend['B'][1:]:
        cell.alignment = Alignment(wrap_text=True, vertical='top')


def run(player_name: str, season: int, version: str, overwrite: bool) -> None:
    out_path = get_output_path(version, player_name)
    if out_path.exists() and not overwrite:
        print(f'{out_path.name} already exists — bump --version or pass --overwrite. Nothing written.')
        return

    inputs = load_card_inputs(BASE_DIR, season)
    player_ids = find_player_ids(inputs['player_weekly'], player_name)
    if len(player_ids) != 1:
        print(f'"{player_name}": {len(player_ids)} matching player_ids in the {season} nflverse stats ({player_ids}) — need exactly one. Nothing written.')
        return
    card = build_player_card(inputs, player_ids[0], player_name)

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    write_card_sheet(wb, 'Summary', card['summary'], get_summary_styles())
    write_card_sheet(wb, 'Rushing', card['rushing'], get_rushing_styles())
    write_card_sheet(wb, 'Receiving', card['receiving'], get_receiving_styles())
    write_legend_sheet(wb)
    out_path = save_report_workbook(wb, out_path)
    print(f'wrote {out_path.name}: {player_name} (id {player_ids[0]}), {len(card["rushing"])} week row(s), season {season}')


def main() -> None:
    parser = argparse.ArgumentParser(description='Per-player analytic card (versioned).')
    parser.add_argument('--player', required=True, help='exact player name as in player_stats_weekly')
    parser.add_argument('--season', type=int, default=2026)
    parser.add_argument('--version', default='12', help='card version, becomes part of the file name')
    parser.add_argument('--overwrite', action='store_true', help='replace an existing file of this version')
    args = parser.parse_args()
    run(args.player, args.season, args.version, args.overwrite)


if __name__ == '__main__':
    main()

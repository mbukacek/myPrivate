"""Manual, occasional entry point (2026-09-26 request) — NOT part of run_refresh_all.py and NOT
tracked in the core workbook schema (support_schema.py): jersey numbers and basic bio (height,
weight, college, draft info) for every current NFL player, from nflverse's public players.csv
(no auth). espn_api's own Player.jersey came back empty for every player when tried live
2026-09-24 (see support_sources.fetch_espn_team_jersey_numbers's docstring) — this is the
alternative source that actually has the number.

Deliberately outside the normal current-snapshot+changelog pattern: no _log tab, no history —
"nebudeme verzovat" (2026-09-26). A re-run wholesale REPLACES 1_nfl_rosters_2026.xlsx; nothing
reads or writes it automatically, so run it by hand whenever the roster/jersey data looks stale
(a trade, a jersey-number change, a new season).

Usage:
    python run_fetch_nfl_rosters.py
    python run_fetch_nfl_rosters.py --season 2026
"""
from __future__ import annotations

import argparse
from pathlib import Path

import openpyxl
import pandas as pd

from support_sources import pulled_at_timestamp

BASE_DIR = Path(__file__).resolve().parent.parent
NFLVERSE_PLAYERS_URL = 'https://github.com/nflverse/nflverse-data/releases/download/players/players.csv'
COLUMNS = [
    'player_id', 'player_name', 'pos', 'nfl_team', 'jersey_number', 'height', 'weight', 'college_name',
    'years_of_experience', 'status', 'draft_year', 'draft_round', 'draft_pick', 'source', 'pulled_at',
]


def fetch_nfl_rosters(season: int) -> pd.DataFrame:
    raw = pd.read_csv(NFLVERSE_PLAYERS_URL, low_memory=False)
    current = raw[(raw['last_season'] >= season) & raw['espn_id'].notna()].copy()
    pulled_at = pulled_at_timestamp()
    return pd.DataFrame({
        'player_id': current['espn_id'].astype('Int64').astype(str),
        'player_name': current['display_name'],
        'pos': current['position'],
        'nfl_team': current['latest_team'],
        'jersey_number': current['jersey_number'],
        'height': current['height'],
        'weight': current['weight'],
        'college_name': current['college_name'],
        'years_of_experience': current['years_of_experience'],
        'status': current['status'],
        'draft_year': current['draft_year'],
        'draft_round': current['draft_round'],
        'draft_pick': current['draft_pick'],
        'source': 'nflverse players.csv',
        'pulled_at': pulled_at,
    })[COLUMNS]


def run(season: int) -> None:
    rows = fetch_nfl_rosters(season)
    out_path = BASE_DIR / '1_nfl_rosters_2026.xlsx'
    wb = openpyxl.Workbook()
    sheet = wb.active
    sheet.title = 'rosters'
    sheet.append(COLUMNS)
    for record in rows.to_dict('records'):
        sheet.append([record[col] for col in COLUMNS])
    wb.save(out_path)
    print(f'wrote {out_path.name}: {len(rows)} players (wholesale replace, no history kept)')


def main() -> None:
    parser = argparse.ArgumentParser(description='Manual/occasional: NFL jersey numbers + bio from nflverse players.csv.')
    parser.add_argument('--season', type=int, default=2026, help='keep players active in this season or later (default: 2026)')
    args = parser.parse_args()
    run(args.season)


if __name__ == '__main__':
    main()

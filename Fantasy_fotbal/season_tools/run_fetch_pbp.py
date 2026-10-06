"""Entry point — level 1 (hard stats): nflverse play-by-play of one season, every play and every
nflverse column, as 1_stats_nflverse_pbp_y_<season>.csv.

A plain CSV on purpose (an xlsx of ~50k plays x ~370 columns would be huge and slow, and we don't know
yet which columns the analyses will need — rushing carries, air yards, returns, kicks...). The file is
a full snapshot, completely replaced on every run: nflverse republishes the in-progress season after
each game day, and a retroactive correction replaces the old play instead of piling up beside it.
It is written to a temp file first, so a failed download or a file open in another program never
leaves a half-written snapshot behind. Run by run_refresh_all.py for the current season.

Usage:
    python run_fetch_pbp.py --season 2026
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from support_sources import fetch_nflverse_play_by_play

BASE_DIR = Path(__file__).resolve().parent.parent
FILE_PREFIX = '1_stats_nflverse_pbp_y'


def run(season: int) -> None:
    plays = fetch_nflverse_play_by_play(season)
    if len(plays) == 0:
        print(f'no nflverse play-by-play rows for season {season} — nothing written')
        return
    path = BASE_DIR / f'{FILE_PREFIX}_{season}.csv'
    temp_path = path.with_name(path.name + '.tmp')
    plays.to_csv(temp_path, index=False)
    try:
        os.replace(temp_path, path)
    except PermissionError:
        print(f'[error] {path.name} is open in another program — close it and re-run (the new download is kept as {temp_path.name})')
        return
    weeks = plays['week']
    print(f'wrote {path.name}: {len(plays)} plays x {len(plays.columns)} columns, weeks {int(weeks.min())}-{int(weeks.max())}')


def main() -> None:
    parser = argparse.ArgumentParser(description='Fetch nflverse play-by-play for one season (full CSV snapshot).')
    parser.add_argument('--season', type=int, required=True)
    args = parser.parse_args()
    run(args.season)


if __name__ == '__main__':
    main()

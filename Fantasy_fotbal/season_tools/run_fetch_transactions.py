"""Entry point — daily league activity (adds/drops/waivers/trades) into
5_roster_espn_league_y.xlsx/roster_history_log.

Usage:
    python run_fetch_transactions.py
    python run_fetch_transactions.py --size 200
"""
from __future__ import annotations

import argparse
from pathlib import Path

from support_schema import get_league_config
from support_sources import fetch_espn_transactions, get_espn_credentials
from support_transform import transform_espn_transactions_to_roster_history_log
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import append_rows, next_log_id, workbook_path

BASE_DIR = Path(__file__).resolve().parent.parent
WORKBOOK = '5_roster_espn_league_y'
SOURCE_NAME = 'ESPN league recent_activity'


def run(size: int) -> None:
    swid, espn_s2 = get_espn_credentials()
    if not swid or not espn_s2:
        print('ESPN_SWID / ESPN_S2 not set (env or season_tools/.env) — aborting.')
        return

    league_config = get_league_config()
    raw = fetch_espn_transactions(league_config['league_id'], league_config['season'], swid, espn_s2, size=size)
    if len(raw) == 0:
        print('no transactions found')
        return

    path = workbook_path(BASE_DIR, WORKBOOK)
    start_id = next_log_id(path, 'roster_history_log')
    normalized = transform_espn_transactions_to_roster_history_log(raw, start_id, SOURCE_NAME)

    findings = validate_dataframe(normalized, WORKBOOK, 'roster_history_log')
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    if has_blocking_errors(findings):
        print('blocking errors found — aborting write')
        return

    written = append_rows(path, WORKBOOK, 'roster_history_log', normalized)
    print(f'appended {written} row(s) to {path.name}/roster_history_log')


def main() -> None:
    parser = argparse.ArgumentParser(description='Fetch recent ESPN league transactions (adds/drops/waivers/trades).')
    parser.add_argument('--size', type=int, default=100, help='how many recent activity entries to fetch')
    args = parser.parse_args()
    run(args.size)


if __name__ == '__main__':
    main()

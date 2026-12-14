"""Entry point — daily league activity (adds/drops/waivers/trades) into
5_roster_espn_league_y.xlsx/roster_history_log.

Only transactions not logged yet are appended (date + team + action + player_id —
support_transform.drop_logged_transactions); before 2026-11-03 every run re-appended ESPN's whole
recent-activity window under new log_ids (910 of 1086 rows were repeats). --dedupe-existing is
the one-off clean-up of those: it rewrites the tab keeping each transaction's earliest log_id.

Usage:
    python run_fetch_transactions.py
    python run_fetch_transactions.py --size 200
    python run_fetch_transactions.py --dedupe-existing
"""
from __future__ import annotations

import argparse
from pathlib import Path

from support_schema import get_league_config
from support_sources import fetch_espn_transactions, get_espn_credentials
from support_transform import dedupe_transaction_log, drop_logged_transactions, transform_espn_transactions_to_roster_history_log
from support_validate import has_blocking_errors, validate_dataframe
from support_workbook_io import append_rows, next_log_id, read_tab, replace_snapshot, workbook_path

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
    fetched = transform_espn_transactions_to_roster_history_log(raw, start_id, SOURCE_NAME)
    normalized = drop_logged_transactions(fetched, read_tab(path, 'roster_history_log'))
    if len(normalized) == 0:
        print(f'all {len(fetched)} fetched transaction(s) already logged')
        return
    normalized = normalized.assign(log_id=range(start_id, start_id + len(normalized)))

    findings = validate_dataframe(normalized, WORKBOOK, 'roster_history_log')
    for finding in findings:
        print(f"[{finding['severity']}] {finding['check']}: {finding['detail']}")
    if has_blocking_errors(findings):
        print('blocking errors found — aborting write')
        return

    written = append_rows(path, WORKBOOK, 'roster_history_log', normalized)
    print(f'appended {written} new transaction(s) to {path.name}/roster_history_log (of {len(fetched)} fetched)')


def dedupe_existing() -> None:
    path = workbook_path(BASE_DIR, WORKBOOK)
    logged = read_tab(path, 'roster_history_log')
    kept = dedupe_transaction_log(logged)
    if len(kept) == len(logged):
        print(f'{path.name}/roster_history_log has no repeated transactions ({len(logged)} rows)')
        return
    replace_snapshot(path, WORKBOOK, 'roster_history_log', kept)
    print(f'{path.name}/roster_history_log: removed {len(logged) - len(kept)} repeated row(s), kept {len(kept)}')


def main() -> None:
    parser = argparse.ArgumentParser(description='Fetch recent ESPN league transactions (adds/drops/waivers/trades).')
    parser.add_argument('--size', type=int, default=100, help='how many recent activity entries to fetch')
    parser.add_argument('--dedupe-existing', action='store_true', help='one-off: drop repeated transactions already in the log, then stop')
    args = parser.parse_args()
    if args.dedupe_existing:
        dedupe_existing()
    else:
        run(args.size)


if __name__ == '__main__':
    main()
